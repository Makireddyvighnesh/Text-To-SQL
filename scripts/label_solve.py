"""Train label cleaning, stage 0 + stage 1 (see docs/label_cleaning_prompts.md).

  .venv/Scripts/python -u scripts/label_solve.py --phase gold     # execute all gold SQL once, cache results
  .venv/Scripts/python -u scripts/label_solve.py --phase sample   # DeepSeek V4.1 Flash, n rollouts per question
  .venv/Scripts/python -u scripts/label_solve.py --phase score    # execute rollouts, compare result sets with gold

All phases resume from their outputs in data/audit/. --limit N restricts to the first N questions (smoke tests).
"""
import argparse
import collections
import json
import pickle
import sys
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from text2sql_env.execution import execute, results_match  # noqa: E402
from text2sql_env.prompts import extract_sql, user_prompt  # noqa: E402
from text2sql_env.schema import load_schemas  # noqa: E402
from text2sql_env.secrets import load_dotenv  # noqa: E402

TRAIN = ROOT / "data" / "train"
AUDIT = ROOT / "data" / "audit"
SOLVER_SYSTEM_PROMPT = (
    "You are an expert SQLite engineer. Given a database schema, an optional hint (evidence) and a question, "
    "write one SQLite query that answers the question. Think it through, then return only the final query "
    "inside a ```sql code block."
)


def db_path(d):
    return TRAIN / "train_databases" / d["db_id"] / f"{d['db_id']}.sqlite"


def load_items(limit: int = 0):
    items = json.loads((TRAIN / "train.json").read_text(encoding="utf-8"))
    excl = json.loads((ROOT / "configs" / "train_exclusions.json").read_text(encoding="utf-8"))
    bad_ids = {i for ids in excl["exclude_question_ids"].values() for i in ids}
    out = []
    for i, d in enumerate(items):
        if d["db_id"] in excl["exclude_databases"] or i in bad_ids:
            continue
        out.append({**d, "qid": i})
    return out[:limit] if limit else out


def phase_gold(items, workers):
    path = AUDIT / "train_gold_full.pkl"
    gold = pickle.loads(path.read_bytes()) if path.exists() else {}
    todo = [d for d in items if d["qid"] not in gold]
    print(f"gold: {len(gold)} cached, {len(todo)} to execute", flush=True)
    t0 = time.time()
    with ThreadPoolExecutor(workers) as ex:
        for k, (d, res) in enumerate(zip(todo, ex.map(lambda d: execute(db_path(d), d["SQL"], timeout_s=120), todo))):
            gold[d["qid"]] = res
            if (k + 1) % 500 == 0:
                print(f"  executed {k + 1}/{len(todo)} ({time.time() - t0:.0f}s)", flush=True)
                path.write_bytes(pickle.dumps(gold))
    path.write_bytes(pickle.dumps(gold))

    stats = collections.Counter()
    flags = {}
    for d in items:
        rows, err = gold[d["qid"]]
        if err:
            flag = "timeout" if "timeout" in err else "error"
        elif not rows:
            flag = "empty"
        elif all(v is None for r in rows for v in r):
            flag = "all_null"
        else:
            flag = "ok"
        stats[flag] += 1
        if flag != "ok":
            flags[d["qid"]] = {"db_id": d["db_id"], "flag": flag, "error": err}
    (AUDIT / "gold_flags.json").write_text(json.dumps(flags, indent=1), encoding="utf-8")
    print("gold result flags:", dict(stats), flush=True)


def phase_sample(items, args):
    from text2sql_env.tinker_sampler import ChatSampler

    out_path = AUDIT / "deepseek_solve.jsonl"
    done = set()
    if out_path.exists():
        done = {json.loads(line)["qid"] for line in out_path.read_text(encoding="utf-8").splitlines()}
    todo = [d for d in items if d["qid"] not in done]
    print(f"sample: {len(done)} done, {len(todo)} to sample", flush=True)
    if not todo:
        return
    schemas = load_schemas(TRAIN / "train_databases", ROOT / "data" / "cache" / "train_schemas.json")
    sampler = ChatSampler(args.model, args.renderer, max_tokens=args.max_tokens, temperature=1.0, request_timeout=900)
    t0, n_out = time.time(), 0
    with out_path.open("a", encoding="utf-8") as f:
        for start in range(0, len(todo), args.chunk):
            chunk = todo[start : start + args.chunk]
            convs = [
                [
                    {"role": "system", "content": SOLVER_SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt(schemas[d["db_id"]], d["question"], d["evidence"])},
                ]
                for d in chunk
            ]
            for d, samples in zip(chunk, sampler.sample_many(convs, n=args.n)):
                rec = {
                    "qid": d["qid"],
                    "db_id": d["db_id"],
                    "sqls": [extract_sql(s["text"]) if s["text"] else "" for s in samples],
                    "output_tokens": [s["output_tokens"] for s in samples],
                    "truncated": [s["truncated"] for s in samples],
                    "error": any(s.get("error") for s in samples),
                    "final_text": [s["text"][-1500:] for s in samples],
                }
                n_out += sum(rec["output_tokens"])
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
            done_n = start + len(chunk)
            print(f"  sampled {done_n}/{len(todo)} ({time.time() - t0:.0f}s, {n_out / 1e6:.2f}M output tokens)", flush=True)


def judge_rollouts(task):
    """Runs in a worker process: execute each unique rollout SQL once and compare with the cached gold result."""
    qid, db_id, path, sqls, (gold_rows, gold_err) = task
    runs = {sql: execute(path, sql, timeout_s=30) if sql else (None, "no sql") for sql in set(sqls)}
    matches, keys = [], []
    for sql in sqls:
        rows, _ = runs[sql]
        matches.append(results_match(rows, gold_rows))
        # fingerprint of the result set, so we can tell whether wrong samples agree with each other
        keys.append(None if rows is None else hash(frozenset(rows)))
    n_match = sum(matches)
    wrong = collections.Counter(k for k, m in zip(keys, matches) if k is not None and not m)
    agree_other = max(wrong.values(), default=0)  # how many samples agree on the same non-gold result
    if gold_err:
        bucket = "gold_failed"
    elif n_match >= 3:
        bucket = "keep"
    elif n_match == 0 and agree_other >= 3:
        bucket = "suspect"
    else:
        bucket = "uncertain"
    errors = sorted({e for _, e in runs.values() if e})
    return {"qid": qid, "db_id": db_id, "n_match": n_match, "matches": matches,
            "agree_other": agree_other, "bucket": bucket, "pred_errors": errors}


def phase_score(items, workers):
    gold = pickle.loads((AUDIT / "train_gold_full.pkl").read_bytes())
    by_qid = {d["qid"]: d for d in items}
    recs = [json.loads(line) for line in (AUDIT / "deepseek_solve.jsonl").read_text(encoding="utf-8").splitlines()]
    recs = [r for r in recs if r["qid"] in by_qid]
    out_path = AUDIT / "deepseek_scores.jsonl"
    scored = {}
    if out_path.exists():
        scored = {json.loads(line)["qid"]: json.loads(line) for line in out_path.read_text(encoding="utf-8").splitlines()}
    todo = [r for r in recs if r["qid"] not in scored]
    print(f"score: {len(scored)} cached, {len(todo)} to execute", flush=True)

    # gold results come from the cache; group by database so each DB's pages stay hot in the OS cache
    todo.sort(key=lambda r: r["db_id"])
    tasks = [(r["qid"], r["db_id"], str(db_path(by_qid[r["qid"]])), r["sqls"], gold[r["qid"]]) for r in todo]
    t0 = time.time()
    with out_path.open("a", encoding="utf-8") as f, ProcessPoolExecutor(workers) as ex:
        for k, res in enumerate(ex.map(judge_rollouts, tasks, chunksize=2)):
            scored[res["qid"]] = res
            f.write(json.dumps(res) + "\n")
            f.flush()  # every question is saved as soon as it is scored
            if (k + 1) % 250 == 0:
                print(f"  scored {k + 1}/{len(todo)} ({time.time() - t0:.0f}s)", flush=True)

    res = [scored[r["qid"]] for r in recs]
    buckets = collections.Counter(r["bucket"] for r in res)
    hist = collections.Counter(r["n_match"] for r in res)
    per_db = collections.defaultdict(collections.Counter)
    for r in res:
        per_db[r["db_id"]][r["bucket"]] += 1
    worst = sorted(per_db.items(), key=lambda kv: -(kv[1]["suspect"] / sum(kv[1].values())))[:10]
    summary = {
        "n": len(res),
        "buckets": dict(buckets),
        "n_match_histogram": {str(k): hist[k] for k in sorted(hist)},
        "pass_at_4": round(sum(r["n_match"] > 0 for r in res) / len(res), 4),
        "mean_acc": round(sum(r["n_match"] for r in res) / (4 * len(res)), 4),
        "highest_suspect_rate_dbs": {db: dict(c) for db, c in worst},
    }
    run_dir = ROOT / "runs" / "label_clean"
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "solve_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--phase", choices=["gold", "sample", "score"], required=True)
    p.add_argument("--model", default="deepseek-ai/DeepSeek-V4.1-Flash-1017:peft:262144")
    p.add_argument("--renderer", default="deepseekv4_1")
    p.add_argument("--n", type=int, default=4)
    p.add_argument("--max-tokens", type=int, default=16384)
    p.add_argument("--chunk", type=int, default=256)
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--limit", type=int, default=0)
    args = p.parse_args()
    load_dotenv()
    AUDIT.mkdir(parents=True, exist_ok=True)
    items = load_items(args.limit)
    if args.phase == "gold":
        phase_gold(items, args.workers)
    elif args.phase == "sample":
        phase_sample(items, args)
    else:
        phase_score(items, args.workers)


if __name__ == "__main__":
    main()
