"""Label-cleaning pipeline v2 (docs/label_pipeline_v2.md), calibrated on BIRD-Platinum.

Two model families: DeepSeek V4.1 Flash (high reasoning) and Inkling-2-Small (effort 0.9 = high).
Sampling runs in WSL through scripts/wsl_sampler.py (Inkling's renderer has no Windows wheels);
everything else (prompts, SQL execution, analysis) runs on Windows.

  .venv/Scripts/python -X utf8 -u scripts/label_v2.py split
  .venv/Scripts/python -X utf8 -u scripts/label_v2.py requests --set pilot     # writes data/label_v2/req/<job>_<set>.jsonl
  (WSL) ~/ttsql_venv/bin/python scripts/wsl_sampler.py data/label_v2/req/<job>_<set>.jsonl data/label_v2/resp/<job>.jsonl --model ...
  .venv/Scripts/python -X utf8 -u scripts/label_v2.py score --set pilot        # executes every SQL once
  .venv/Scripts/python -X utf8 -u scripts/label_v2.py analyze --set pilot      # features, rules, metrics vs Platinum
  .venv/Scripts/python -X utf8 -u scripts/label_v2.py cost --set pilot

Jobs: ink_ev / ink_noev / ds_noev (4 solver rollouts each, with or without evidence),
      audit_ink / audit_ds (one blind audit of the gold SQL each).
DeepSeek-with-evidence rollouts are reused from v1 (data/audit/deepseek_solve.jsonl, 4 per question).
Sets: cal (1,500 Platinum questions for tuning), test (963, scored once with --final), pilot (first 100 of cal).
"""
import argparse
import collections
import hashlib
import json
import pickle
import random
import re
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from text2sql_env.execution import execute, results_match  # noqa: E402
from text2sql_env.prompts import extract_sql, user_prompt_md  # noqa: E402

TRAIN = ROOT / "data" / "train"
OUT = ROOT / "data" / "label_v2"
PLAT = ROOT / "data" / "external" / "bird_platinum" / "bird-plat-2.5k-v1.json"

MODELS = {"ink": "thinkingmachines/Inkling-2-Small", "ds": "deepseek-ai/DeepSeek-V4.1-Flash-1017:peft:262144"}
RENDERERS = {"ink": "tml_v0", "ds": "deepseekv4_1"}
PRICE = {  # $ per 1M tokens: prefill, sample
    "ink": (0.30, 1.00),
    "ds": (0.60, 3.60),
}
JOBS = {
    "ink_ev": ("ink", "solve", True), "ink_noev": ("ink", "solve", False), "ds_noev": ("ds", "solve", False),
    "audit_ink": ("ink", "audit", True), "audit_ds": ("ds", "audit", True),
}
SOLVERS = ["ds_ev", "ds_noev", "ink_ev", "ink_noev"]

SOLVER_SYSTEM_PROMPT = (
    "You are an expert SQLite engineer. Given a database schema, an optional hint (evidence) and a question, "
    "write one SQLite query that answers the question. Think it through, then return only the final query "
    "inside a ```sql code block."
)

AUDIT_SYSTEM_PROMPT = """You audit a text-to-SQL dataset written by crowd workers. Many items contain mistakes. You see one item: a question, a hint (evidence), the database schema, and the item's SQL query with its execution result.

Check the item for these problems:
1. sql_wrong: the SQL does not answer the question as literally asked (wrong column, wrong filter or literal, wrong join, wrong aggregation, missing DISTINCT, wrong tie handling, extra or missing output columns that the question clearly specifies, wrong formula).
2. evidence_wrong: the evidence is incorrect, contradicts the schema or the data, or leads to a wrong answer.
3. question_ambiguous: the question can reasonably be read in more than one way that gives different results.
4. unanswerable: the question cannot be answered from this database.

Be strict but fair: do not flag harmless differences (column aliases, row order when the question asks no order, an extra identifying column) and do not flag an item only because you would have written the query differently. Verify values against the schema profile before calling a literal wrong.

If the SQL is wrong, write the correct SQLite query. Keep your reasoning concise. Finish with:
1. Only if the SQL is wrong: a line "CORRECTED_SQL:" followed by the query in a ```sql code block.
2. A single JSON object on its own final line:
{"sql_wrong": true | false, "evidence_wrong": true | false, "question_ambiguous": true | false, "unanswerable": true | false, "confidence": "high" | "medium" | "low", "reason": "<one sentence>"}"""


def s(x):
    return x.strip() if isinstance(x, str) else ""


def db_path(db):
    return TRAIN / "train_databases" / db / f"{db}.sqlite"


def load_schemas():
    """Profiled list_v2 schema, falling back to the shorter list / DDL forms when a DB is too long."""
    v2 = json.loads((ROOT / "data" / "cache" / "train_schemas_list_v2.json").read_text(encoding="utf-8"))
    lst = json.loads((ROOT / "data" / "cache" / "train_schemas_list.json").read_text(encoding="utf-8"))
    ddl = json.loads((ROOT / "data" / "cache" / "train_schemas.json").read_text(encoding="utf-8"))
    out = {}
    for db in ddl:
        for cand in (v2.get(db), lst.get(db), ddl[db]):
            if cand and len(cand) <= 90_000:
                out[db] = cand
                break
        else:
            out[db] = ddl[db]
    return out


def load_split():
    return json.loads((OUT / "split.json").read_text(encoding="utf-8"))


def qids_for(set_name):
    sp = load_split()
    return {"cal": sp["cal"], "test": sp["test"], "pilot": sp["cal"][:100]}[set_name]


def fmt_result(rows, err, k=15):
    if err:
        return f"ERROR: {err}"
    shown = [[str(v)[:80] for v in r] for r in rows[:k]]
    more = f" (showing first {k})" if len(rows) > k else ""
    return f"{len(rows)} rows{more}: {json.dumps(shown, ensure_ascii=False)}"


def key(db, sql):
    return hashlib.sha1(f"{db}\n{sql}".encode()).hexdigest()


# ---------------- phases ----------------

def phase_split(_):
    plat = json.loads(PLAT.read_text(encoding="utf-8"))
    qids = sorted(int(p["question_id"]) for p in plat)
    random.Random(0).shuffle(qids)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "split.json").write_text(json.dumps({"cal": qids[:1500], "test": qids[1500:]}), encoding="utf-8")
    print(f"split: {len(qids[:1500])} calibration, {len(qids[1500:])} test")


def phase_requests(args):
    train = json.loads((TRAIN / "train.json").read_text(encoding="utf-8"))
    gold = pickle.loads((ROOT / "data" / "audit" / "train_gold_full.pkl").read_bytes())
    gold_by_sql = pickle.loads((ROOT / "data" / "cache" / "gold_by_sql.pkl").read_bytes())
    schemas = load_schemas()
    qids = qids_for(args.set)
    (OUT / "req").mkdir(parents=True, exist_ok=True)
    for job, (fam, kind, with_ev) in JOBS.items():
        if args.jobs and job not in args.jobs.split(","):
            continue
        lines = []
        for q in qids:
            d = train[q]
            ev = d["evidence"] if with_ev else ""
            if kind == "solve":
                msgs = [{"role": "system", "content": SOLVER_SYSTEM_PROMPT},
                        {"role": "user", "content": user_prompt_md(schemas[d["db_id"]], d["question"], ev)}]
                lines.append({"id": str(q), "messages": msgs, "n": 4, "temperature": 1.0, "max_tokens": 8192})
            else:
                rows, err = gold.get(q) or gold_by_sql.get(key(d["db_id"], d["SQL"]), (None, "not executed"))
                user = (f"## Database Schema\n\n{schemas[d['db_id']]}\n\n## Evidence\n\n{d['evidence'] or 'None'}\n\n"
                        f"## Question\n\n{d['question']}\n\n## SQL\n\n```sql\n{d['SQL']}\n```\n\n"
                        f"## Execution result\n\n{fmt_result(rows, err)}")
                msgs = [{"role": "system", "content": AUDIT_SYSTEM_PROMPT}, {"role": "user", "content": user}]
                lines.append({"id": str(q), "messages": msgs, "n": 1, "temperature": 0.6, "max_tokens": 12000})
        path = OUT / "req" / f"{job}_{args.set}.jsonl"
        path.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in lines) + "\n", encoding="utf-8")
        print(f"{job}: {len(lines)} requests -> {path.relative_to(ROOT)}  (model {MODELS[fam]})")


def read_resp(job):
    path = OUT / "resp" / f"{job}.jsonl"
    if not path.exists():
        return {}
    return {int(r["id"]): r for r in map(json.loads, path.read_text(encoding="utf-8").splitlines()) if r}


_JSON_LINE = re.compile(r"\{[^{}]*\"sql_wrong\"[^{}]*\}", re.S)


def parse_audit(text):
    m = _JSON_LINE.findall(text or "")
    verdict = None
    if m:
        try:
            verdict = json.loads(m[-1])
        except json.JSONDecodeError:
            verdict = None
    fix = ""
    if "CORRECTED_SQL:" in (text or ""):
        fix = extract_sql(text.split("CORRECTED_SQL:", 1)[1])
    return verdict, fix


def collect(qids):
    """Per question: every SQL we have (solver rollouts, audit fixes) plus parsed audit verdicts."""
    ds_ev = {}
    for line in (ROOT / "data" / "audit" / "deepseek_solve.jsonl").read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        ds_ev[r["qid"]] = r["sqls"]
    resp = {job: read_resp(job) for job in JOBS}
    out = {}
    for q in qids:
        rec = {"sqls": {"ds_ev": ds_ev.get(q, [])}, "audit": {}, "missing": []}
        for job in ("ds_noev", "ink_ev", "ink_noev"):
            r = resp[job].get(q)
            rec["sqls"][job] = [extract_sql(t) if t else "" for t in r["texts"]] if r else []
            if not r:
                rec["missing"].append(job)
        for job in ("audit_ds", "audit_ink"):
            r = resp[job].get(q)
            if not r:
                rec["missing"].append(job)
                continue
            verdict, fix = parse_audit(r["texts"][0])
            rec["audit"][job] = {"verdict": verdict, "fix": fix, "truncated": r["truncated"][0]}
        out[q] = rec
    return out


def exec_question(task):
    """Worker: execute all distinct SQL of one question; cluster by result set (hash keys are per-process)."""
    q, db, gold_sql, tm_sql, sqls = task
    path = db_path(db)
    runs = {}
    for sql in {gold_sql, tm_sql, *sqls}:
        if sql:
            runs[sql] = execute(path, sql, timeout_s=30)
    gold_rows, gold_err = runs[gold_sql]
    tm_rows, _ = runs.get(tm_sql, (None, "none"))
    reps = []  # cluster representatives: list of rows
    info = {}
    for sql in sqls:
        if not sql or sql in info:
            continue
        rows, err = runs[sql]
        if rows is None:
            info[sql] = {"cluster": -1, "gold": False, "tm": False, "err": err, "empty": False}
            continue
        cid = next((i for i, r in enumerate(reps) if results_match(rows, r)), None)
        if cid is None:
            reps.append(rows)
            cid = len(reps) - 1
        info[sql] = {"cluster": cid, "gold": results_match(rows, gold_rows), "tm": results_match(rows, tm_rows),
                     "err": None, "empty": not rows}
    return q, {"gold_err": gold_err, "gold_empty": gold_rows == [] if gold_rows is not None else None,
               "gold_equals_tm": results_match(gold_rows, tm_rows), "sql": info}


def phase_score(args):
    train = json.loads((TRAIN / "train.json").read_text(encoding="utf-8"))
    plat = {int(p["question_id"]): p for p in json.loads(PLAT.read_text(encoding="utf-8"))}
    qids = qids_for(args.set)
    rec = collect(qids)
    tasks = []
    for q in qids:
        sqls = [x for v in rec[q]["sqls"].values() for x in v] + [a["fix"] for a in rec[q]["audit"].values() if a["fix"]]
        tasks.append((q, train[q]["db_id"], train[q]["SQL"], s(plat[q]["SQL"]), sqls))
    tasks.sort(key=lambda t: t[1])
    path = OUT / "exec.pkl"
    cache = pickle.loads(path.read_bytes()) if path.exists() else {}
    todo = [t for t in tasks if t[0] not in cache or set(t[4]) - set(cache[t[0]]["sql"]) - {""}]
    print(f"score: {len(tasks) - len(todo)} cached, {len(todo)} to execute", flush=True)
    with ProcessPoolExecutor(args.workers) as ex:
        for k, (q, res) in enumerate(ex.map(exec_question, todo, chunksize=2)):
            cache[q] = res
            if (k + 1) % 100 == 0:
                print(f"  executed {k + 1}/{len(todo)}", flush=True)
                path.write_bytes(pickle.dumps(cache))
    path.write_bytes(pickle.dumps(cache))
    print("score: done", flush=True)


def features(q, rec, ex):
    """Signals for one question. Never looks at the Platinum label (the 'tm' fields are for evaluation only)."""
    f = {"gold_err": ex["gold_err"] is not None, "gold_empty": bool(ex["gold_empty"]), "missing": rec["missing"]}
    clusters = collections.defaultdict(lambda: collections.Counter())  # cluster -> family -> votes
    for solver, sqls in rec["sqls"].items():
        fam = solver.split("_")[0]
        f[f"{solver}_match"] = sum(ex["sql"].get(x, {}).get("gold", False) for x in sqls if x)
        f[f"{solver}_n"] = len(sqls)
        for x in sqls:
            i = ex["sql"].get(x)
            if i and i["cluster"] >= 0 and not i["gold"]:
                clusters[i["cluster"]][fam] += 1
                clusters[i["cluster"]][solver] += 1
    f["ds_match"] = f["ds_ev_match"] + f["ds_noev_match"]
    f["ink_match"] = f["ink_ev_match"] + f["ink_noev_match"]
    f["ev_match"] = f["ds_ev_match"] + f["ink_ev_match"]
    # strongest alternative result (non-gold): votes per family
    best = max(clusters.items(), key=lambda kv: (min(kv[1]["ds"], kv[1]["ink"]), kv[1]["ds"] + kv[1]["ink"]), default=None)
    f["alt_ds"], f["alt_ink"] = (best[1]["ds"], best[1]["ink"]) if best else (0, 0)
    f["alt_ev"] = (best[1]["ds_ev"] + best[1]["ink_ev"]) if best else 0
    f["alt_cluster"] = best[0] if best else None
    for job in ("audit_ds", "audit_ink"):
        a = rec["audit"].get(job)
        v = (a or {}).get("verdict") or {}
        f[f"{job}_wrong"] = bool(v.get("sql_wrong")) or bool(v.get("evidence_wrong"))
        f[f"{job}_conf"] = v.get("confidence")
        f[f"{job}_ambig"] = bool(v.get("question_ambiguous"))
        f[f"{job}_unans"] = bool(v.get("unanswerable"))
        f[f"{job}_parsed"] = bool(v)
        fix = (a or {}).get("fix")
        fi = ex["sql"].get(fix) if fix else None
        f[f"{job}_fix_cluster"] = fi["cluster"] if fi and fi["cluster"] >= 0 and not fi["gold"] else None
    return f


def candidate_fix(f, rec, ex):
    """SQL for a relabel: the alternative cluster's most common SQL text, preferring with-evidence rollouts."""
    if f["alt_cluster"] is None:
        return None
    pool = collections.Counter()
    for solver in ("ds_ev", "ink_ev", "ds_noev", "ink_noev"):
        for x in rec["sqls"][solver]:
            i = ex["sql"].get(x)
            if i and i["cluster"] == f["alt_cluster"]:
                pool[x] += 2 if solver.endswith("_ev") else 1
    return pool.most_common(1)[0][0] if pool else None


RULES = {
    # flag = "gold label is wrong"
    "v1_like (ds_ev<=2)": lambda f: f["ds_ev_match"] <= 2,
    "any family disagrees (ds_ev<=2 or ink_ev<=2)": lambda f: f["ds_ev_match"] <= 2 or f["ink_ev_match"] <= 2,
    "with-ev match <=5 of 8": lambda f: f["ev_match"] <= 5,
    "with-ev match <=4 of 8": lambda f: f["ev_match"] <= 4,
    "all match <=8 of 16": lambda f: f["ds_match"] + f["ink_match"] <= 8,
    "either audit wrong": lambda f: f["audit_ds_wrong"] or f["audit_ink_wrong"],
    "both audits wrong": lambda f: f["audit_ds_wrong"] and f["audit_ink_wrong"],
    "ev_match<=5 or both audits wrong": lambda f: f["ev_match"] <= 5 or (f["audit_ds_wrong"] and f["audit_ink_wrong"]),
    "ev_match<=4 or either audit wrong (high)": lambda f: f["ev_match"] <= 4 or any(
        f[f"{j}_wrong"] and f[f"{j}_conf"] == "high" for j in ("audit_ds", "audit_ink")),
    "ev_match<=6 and either audit wrong": lambda f: f["ev_match"] <= 6 and (f["audit_ds_wrong"] or f["audit_ink_wrong"]),
    "ev_match<=4 or (ev_match<=6 and either audit wrong)": lambda f: f["ev_match"] <= 4 or (
        f["ev_match"] <= 6 and (f["audit_ds_wrong"] or f["audit_ink_wrong"])),
}
RELABEL = {
    "both families >=2 on alt": lambda f: f["alt_ds"] >= 2 and f["alt_ink"] >= 2,
    "both families >=3 on alt": lambda f: f["alt_ds"] >= 3 and f["alt_ink"] >= 3,
    "both families >=2 + audit wrong": lambda f: f["alt_ds"] >= 2 and f["alt_ink"] >= 2 and (
        f["audit_ds_wrong"] or f["audit_ink_wrong"]),
}


def metrics(rows, rule):
    tp = sum(1 for r in rows if rule(r["f"]) and r["wrong"])
    fp = sum(1 for r in rows if rule(r["f"]) and not r["wrong"])
    fn = sum(1 for r in rows if not rule(r["f"]) and r["wrong"])
    kept = [r for r in rows if not rule(r["f"])]
    return {"flagged": tp + fp, "precision": round(tp / max(tp + fp, 1), 3), "recall": round(tp / max(tp + fn, 1), 3),
            "kept": len(kept), "kept_correct": round(sum(not r["wrong"] for r in kept) / max(len(kept), 1), 3)}


def phase_analyze(args):
    if args.set == "test" and not args.final:
        sys.exit("the test split is scored once, with --final and a fixed rule")
    train = json.loads((TRAIN / "train.json").read_text(encoding="utf-8"))
    plat = {int(p["question_id"]): p for p in json.loads(PLAT.read_text(encoding="utf-8"))}
    qids = qids_for(args.set)
    rec = collect(qids)
    ex = pickle.loads((OUT / "exec.pkl").read_bytes())
    rows = []
    for q in qids:
        if q not in ex:
            continue
        f = features(q, rec[q], ex[q])
        same_q = s(plat[q]["question"]) == s(train[q]["question"]) and s(plat[q]["evidence"]) == s(train[q]["evidence"])
        rows.append({"qid": q, "db": train[q]["db_id"], "wrong": not ex[q]["gold_equals_tm"], "same_q": same_q, "f": f})
    complete = [r for r in rows if not r["f"]["missing"]]
    print(f"{args.set}: {len(rows)} executed, {len(complete)} with all jobs; "
          f"{sum(r['wrong'] for r in complete)} labels wrong per Platinum ({100 * sum(r['wrong'] for r in complete) / max(len(complete), 1):.1f}%)")
    report = {"n": len(complete), "wrong": sum(r["wrong"] for r in complete),
              "question_or_evidence_rewritten_by_platinum": sum(not r["same_q"] for r in complete),
              "wrong_and_rewritten": sum(r["wrong"] and not r["same_q"] for r in complete),
              "flag_rules": {}, "relabel_rules": {}}
    for name, rule in RULES.items():
        report["flag_rules"][name] = metrics(complete, rule)
    # solver quality vs gold and vs Platinum
    sq = {}
    for solver in SOLVERS:
        n = sum(r["f"][f"{solver}_n"] for r in complete)
        m = sum(r["f"][f"{solver}_match"] for r in complete)
        tm = sum(sum(ex[r["qid"]]["sql"].get(x, {}).get("tm", False) for x in rec[r["qid"]]["sqls"][solver] if x)
                 for r in complete)
        sq[solver] = {"rollouts": n, "match_original_gold": round(m / max(n, 1), 3), "match_platinum": round(tm / max(n, 1), 3)}
    for job in ("audit_ds", "audit_ink"):
        parsed = sum(r["f"][f"{job}_parsed"] for r in complete)
        sq[job] = {"parsed": parsed, **metrics(complete, lambda f, j=job: f[f"{j}_wrong"])}
    report["signals"] = sq
    for name, rule in RELABEL.items():
        sel = [r for r in complete if rule(r["f"])]
        agree = agree_same = 0
        for r in sel:
            fix = candidate_fix(r["f"], rec[r["qid"]], ex[r["qid"]])
            hit = bool(fix and ex[r["qid"]]["sql"][fix]["tm"])
            agree += hit
            agree_same += hit and r["same_q"]
        n_same = sum(r["same_q"] for r in sel)
        report["relabel_rules"][name] = {"relabeled": len(sel), "label_was_wrong": sum(r["wrong"] for r in sel),
                                         "fix_matches_platinum": agree,
                                         "fix_accuracy": round(agree / max(len(sel), 1), 3),
                                         "relabeled_question_unchanged": n_same,
                                         "fix_accuracy_question_unchanged": round(agree_same / max(n_same, 1), 3)}
    out = ROOT / "runs" / "label_v2"
    out.mkdir(parents=True, exist_ok=True)
    (out / f"analysis_{args.set}.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    with (out / f"features_{args.set}.jsonl").open("w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, default=str) + "\n")
    print(json.dumps(report, indent=2))


def phase_cost(args):
    qids = set(qids_for(args.set))
    total = 0.0
    for job, (fam, _, _) in JOBS.items():
        resp = [r for q, r in read_resp(job).items() if q in qids]
        if not resp:
            continue
        pin = sum(r["prompt_tokens"] for r in resp)
        pout = sum(sum(r["output_tokens"]) for r in resp)
        trunc = sum(sum(r["truncated"]) for r in resp)
        cost = pin / 1e6 * PRICE[fam][0] + pout / 1e6 * PRICE[fam][1]
        total += cost
        print(f"{job:10s} {len(resp):5d} q  prompt {pin / 1e6:7.2f}M  output {pout / 1e6:6.2f}M  "
              f"truncated {trunc:4d}  ${cost:7.2f}  (${cost / len(resp):.4f}/q)")
    print(f"total ${total:.2f}")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("phase", choices=["split", "requests", "score", "analyze", "cost"])
    p.add_argument("--set", default="pilot", choices=["cal", "test", "pilot"])
    p.add_argument("--jobs", default="")
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--final", action="store_true")
    args = p.parse_args()
    {"split": phase_split, "requests": phase_requests, "score": phase_score, "analyze": phase_analyze,
     "cost": phase_cost}[args.phase](args)


if __name__ == "__main__":
    main()
