"""Train label cleaning, stage 2: DeepSeek judges suspect/uncertain questions (see docs/label_cleaning_prompts.md).

  .venv/Scripts/python -u scripts/label_judge.py --phase prepare   # pick candidate SQL, execute it (process pool)
  .venv/Scripts/python -u scripts/label_judge.py --phase judge     # one judge call per question, resumable
  .venv/Scripts/python -u scripts/label_judge.py --phase finalize  # keep/drop list + summary

The judge sees "Query 1" / "Query 2" in random order and is never told which one is gold.
"""
import argparse
import collections
import json
import pickle
import random
import re
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from text2sql_env.execution import execute  # noqa: E402
from text2sql_env.schema import load_schemas  # noqa: E402
from text2sql_env.secrets import load_dotenv  # noqa: E402

AUDIT = ROOT / "data" / "audit"
TRAIN = ROOT / "data" / "train"

JUDGE_SYSTEM_PROMPT = """You audit a text-to-SQL dataset. Some reference SQL queries and hints (evidence) in it are wrong. You are shown a question, the database schema, the evidence, and two candidate SQL queries with their execution results. One of them may be the dataset's reference query; you are not told which.

Decide which query correctly answers the question as literally asked, given the schema and the evidence. Be strict: judge what the question asks, not what an author probably intended. Treat differences in column aliases, extra identifying columns, or rounding as acceptable only if the question does not specify the output. If the question can reasonably be read in more than one way, say so.

Also report whether the evidence itself is wrong or contradicts the schema or the question.

If neither query is fully correct, write the correct SQLite query. If the evidence is wrong, write corrected evidence in the same style (short hints mapping phrases in the question to columns, values or formulas).

Be concise in your reasoning. Then finish with:
1. Only if you wrote a corrected query: a line "CORRECTED_SQL:" followed by the query in a ```sql code block.
2. A single JSON object on its own final line:
{"verdict": "query1_correct" | "query2_correct" | "both_acceptable" | "neither_correct" | "ambiguous_question", "confidence": "high" | "medium" | "low", "evidence_problem": true | false, "corrected_evidence": "<new evidence, or empty string if it is fine>", "reason": "<one sentence>"}"""


def db_path(db):
    return TRAIN / "train_databases" / db / f"{db}.sqlite"


def fmt_result(rows, err, k=10):
    if err:
        return f"ERROR: {err}"
    shown = [[str(v)[:80] for v in r] for r in rows[:k]]
    return f"{len(rows)} rows; first rows: {json.dumps(shown, ensure_ascii=False)}"


def run_candidate(task):
    qid, db, sqls, matches = task
    # only the rollouts that disagreed with gold can be the alternative; 10 s cap since slow wrong SQL burns CPU
    runs = {s: execute(db_path(db), s, timeout_s=10) for s in {s for s, m in zip(sqls, matches) if s and not m}}
    counts, rep = collections.Counter(), {}
    for s, m in zip(sqls, matches):
        rows, err = runs.get(s, (None, "no sql"))
        if rows is not None and not m:
            k = frozenset(rows)
            counts[k] += 1
            rep[k] = s
    if not counts:
        return {"qid": qid, "cand_sql": None, "cand_rows": None, "cand_err": "no executable non-gold rollout"}
    k = counts.most_common(1)[0][0]
    rows, err = runs[rep[k]]
    return {"qid": qid, "cand_sql": rep[k], "cand_rows": rows[:10], "cand_n": len(rows), "cand_err": err,
            "cand_votes": counts[k]}


def phase_prepare(workers):
    scores = [json.loads(line) for line in (AUDIT / "deepseek_scores.jsonl").read_text(encoding="utf-8").splitlines()]
    solves = {json.loads(line)["qid"]: json.loads(line) for line in (AUDIT / "deepseek_solve.jsonl").read_text(encoding="utf-8").splitlines()}
    pool = sorted((s for s in scores if s["bucket"] in ("suspect", "uncertain")), key=lambda s: s["db_id"])
    part_path = AUDIT / "judge_candidates.partial.pkl"  # appended one pickle per question, so a restart resumes
    cands = {}
    if part_path.exists():
        with part_path.open("rb") as f:
            while True:
                try:
                    c = pickle.load(f)
                except (EOFError, pickle.UnpicklingError):
                    break
                cands[c["qid"]] = c
    todo = [s for s in pool if s["qid"] not in cands]
    tasks = [(s["qid"], s["db_id"], solves[s["qid"]]["sqls"], s["matches"]) for s in todo]
    print(f"prepare: {len(cands)} cached, executing candidate SQL for {len(tasks)} questions", flush=True)
    t0 = time.time()
    with part_path.open("ab") as f, ProcessPoolExecutor(workers) as ex:
        for k, (c, s) in enumerate(zip(ex.map(run_candidate, tasks, chunksize=2), todo)):
            c["bucket"], c["db_id"] = s["bucket"], s["db_id"]
            cands[c["qid"]] = c
            pickle.dump(c, f)
            f.flush()
            if (k + 1) % 100 == 0:
                print(f"  prepared {k + 1}/{len(tasks)} ({time.time() - t0:.0f}s)", flush=True)
    ordered = [cands[s["qid"]] for s in pool]
    (AUDIT / "judge_candidates.pkl").write_bytes(pickle.dumps(ordered))
    print(f"prepared {len(ordered)} in {time.time() - t0:.0f}s; no candidate: {sum(c['cand_sql'] is None for c in ordered)}")


def parse_verdict(text):
    for m in reversed(list(re.finditer(r"\{[^{}]*\"verdict\"[^{}]*\}", text, re.S))):
        try:
            return json.loads(m.group(0))
        except json.JSONDecodeError:
            continue
    return None


def parse_corrected_sql(text):
    i = text.rfind("CORRECTED_SQL:")
    if i < 0:
        return None
    m = re.search(r"```(?:sql|sqlite)?\s*(.*?)```", text[i:], re.S | re.I)
    return m.group(1).strip().rstrip(";").strip() if m else None


def phase_judge(args):
    from text2sql_env.tinker_sampler import ChatSampler

    full = AUDIT / "judge_candidates.pkl"
    if full.exists():
        cands = pickle.loads(full.read_bytes())
    else:  # smoke tests while prepare is still running
        cands = []
        with (AUDIT / "judge_candidates.partial.pkl").open("rb") as fh:
            while True:
                try:
                    cands.append(pickle.load(fh))
                except (EOFError, pickle.UnpicklingError):
                    break
    if args.limit:
        cands = cands[: args.limit]
    out_name = "judge_smoke.jsonl" if args.limit else "judge.jsonl"
    gold = pickle.loads((AUDIT / "train_gold_full.pkl").read_bytes())
    items = json.loads((TRAIN / "train.json").read_text(encoding="utf-8"))
    schemas = load_schemas(TRAIN / "train_databases", ROOT / "data" / "cache" / "train_schemas.json")
    out_path = AUDIT / out_name
    done = set()
    if out_path.exists():
        done = {json.loads(line)["qid"] for line in out_path.read_text(encoding="utf-8").splitlines()}
    todo = [c for c in cands if c["qid"] not in done]
    print(f"judge: {len(done)} done, {len(todo)} to judge", flush=True)
    sampler = ChatSampler(args.model, args.renderer, max_tokens=args.max_tokens, temperature=0.0, request_timeout=900)
    rng = random.Random(0)
    t0 = time.time()
    with out_path.open("a", encoding="utf-8") as f:
        for start in range(0, len(todo), args.chunk):
            chunk = todo[start : start + args.chunk]
            convs, metas = [], []
            for c in chunk:
                d = items[c["qid"]]
                g_rows, g_err = gold[c["qid"]]
                gold_side = {"sql": d["SQL"], "res": fmt_result(g_rows, g_err)}
                if c["cand_sql"] is None:
                    cand_side = {"sql": "(no alternative query available)", "res": "n/a"}
                else:
                    cand_side = {"sql": c["cand_sql"], "res": fmt_result(c["cand_rows"], c["cand_err"]).replace(
                        f"{len(c['cand_rows'])} rows", f"{c['cand_n']} rows", 1)}
                gold_first = rng.random() < 0.5
                q1, q2 = (gold_side, cand_side) if gold_first else (cand_side, gold_side)
                user = (
                    f"Database schema:\n{schemas[d['db_id']]}\n\nEvidence: {d['evidence'] or 'None'}\n\n"
                    f"Question: {d['question']}\n\n"
                    f"Query 1:\n```sql\n{q1['sql']}\n```\nResult 1: {q1['res']}\n\n"
                    f"Query 2:\n```sql\n{q2['sql']}\n```\nResult 2: {q2['res']}"
                )
                convs.append([{"role": "system", "content": JUDGE_SYSTEM_PROMPT}, {"role": "user", "content": user}])
                metas.append(gold_first)
            for c, gold_first, res in zip(chunk, metas, sampler.chat_many(convs)):
                v = parse_verdict(res["text"]) or {}
                raw = v.get("verdict")
                mapping = {
                    "query1_correct": "gold_correct" if gold_first else "candidate_correct",
                    "query2_correct": "candidate_correct" if gold_first else "gold_correct",
                }
                verdict = mapping.get(raw, raw or "parse_failed")
                rec = {"qid": c["qid"], "db_id": c["db_id"], "bucket": c["bucket"], "verdict": verdict,
                       "confidence": v.get("confidence", "low"),
                       "evidence_problem": bool(v.get("evidence_problem", False)),
                       "corrected_evidence": (v.get("corrected_evidence") or "").strip(),
                       "corrected_sql": parse_corrected_sql(res["text"]),
                       "truncated": res["truncated"], "reason": v.get("reason", ""),
                       "gold_first": gold_first, "cand_sql": c["cand_sql"], "output_tokens": res["output_tokens"],
                       "tail": res["text"][-800:]}
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
            print(f"  judged {start + len(chunk)}/{len(todo)} ({time.time() - t0:.0f}s)", flush=True)


def phase_finalize():
    scores = [json.loads(line) for line in (AUDIT / "deepseek_scores.jsonl").read_text(encoding="utf-8").splitlines()]
    judged = {json.loads(line)["qid"]: json.loads(line) for line in (AUDIT / "judge.jsonl").read_text(encoding="utf-8").splitlines()}
    flags = json.loads((AUDIT / "gold_flags.json").read_text(encoding="utf-8"))
    keep, drop = [], collections.Counter()
    for s in scores:
        q = s["qid"]
        if str(q) in flags and flags[str(q)]["flag"] in ("error", "timeout", "empty", "all_null"):
            drop[f"gold_{flags[str(q)]['flag']}"] += 1
            continue
        if s["bucket"] == "keep":
            keep.append(q)
            continue
        j = judged.get(q)
        if j is None:
            drop["not_judged"] += 1
        elif j["verdict"] in ("gold_correct", "both_acceptable") and not j["evidence_problem"]:
            keep.append(q)
        else:
            drop[j["verdict"] + ("+evidence_problem" if j["evidence_problem"] else "")] += 1
    verdicts = collections.Counter(j["verdict"] for j in judged.values())
    per_bucket = {b: dict(collections.Counter(j["verdict"] for j in judged.values() if j["bucket"] == b))
                  for b in ("suspect", "uncertain")}
    summary = {"kept": len(keep), "dropped": sum(drop.values()), "drop_reasons": dict(drop.most_common()),
               "judge_verdicts": dict(verdicts), "judge_verdicts_by_bucket": per_bucket,
               "evidence_problems": sum(j["evidence_problem"] for j in judged.values())}
    (AUDIT / "train_clean_qids.json").write_text(json.dumps(sorted(keep)), encoding="utf-8")
    run_dir = ROOT / "runs" / "label_clean"
    (run_dir / "judge_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--phase", choices=["prepare", "judge", "finalize"], required=True)
    p.add_argument("--model", default="deepseek-ai/DeepSeek-V4.1-Flash-1017:peft:262144")
    p.add_argument("--renderer", default="deepseekv4_1")
    p.add_argument("--max-tokens", type=int, default=8192)
    p.add_argument("--chunk", type=int, default=256)
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--limit", type=int, default=0, help="judge only the first N (writes judge_smoke.jsonl)")
    args = p.parse_args()
    load_dotenv()
    if args.phase == "prepare":
        phase_prepare(args.workers)
    elif args.phase == "judge":
        phase_judge(args)
    else:
        phase_finalize()


if __name__ == "__main__":
    main()
