"""Score wsl_sampler responses on BIRD dev against the cached gold results (EX).

  .venv/Scripts/python -X utf8 -u scripts/score_resampled.py data/inkling_mini/failed_t06_resp.jsonl --base runs/dev_inkling2_mini
--base: the original 1-rollout run, so we can report how the totals change.
"""
import argparse
import collections
import json
import pickle
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from text2sql_env.execution import execute, results_match  # noqa: E402
from text2sql_env.prompts import extract_sql  # noqa: E402

DEV = ROOT / "data" / "dev_20240627"


def score(task):
    qid, db, texts, truncated, gold_rows = task
    path = DEV / "dev_databases" / db / f"{db}.sqlite"
    out = []
    for t, tr in zip(texts, truncated):
        sql = "" if tr else extract_sql(t or "")
        rows, err = execute(path, sql, timeout_s=30) if sql else (None, "truncated" if tr else "no sql")
        out.append({"correct": results_match(rows, gold_rows), "error": err, "truncated": tr, "sql": sql})
    return qid, out


def main():
    p = argparse.ArgumentParser()
    p.add_argument("responses")
    p.add_argument("--base", required=True)
    args = p.parse_args()
    dev = {d["question_id"]: d for d in json.loads((DEV / "dev.json").read_text(encoding="utf-8"))}
    gold = pickle.loads((ROOT / "data" / "cache" / "dev_gold.pkl").read_bytes())
    base = json.loads((Path(args.base) / "per_question.json").read_text(encoding="utf-8"))
    base_ok = {int(q): next(iter(v.values()))["correct"] for q, v in base.items()}
    resp = [json.loads(line) for line in Path(args.responses).read_text(encoding="utf-8").splitlines() if line.strip()]
    tasks = [(int(r["id"]), dev[int(r["id"])]["db_id"], r["texts"], r["truncated"], gold[int(r["id"])][0]) for r in resp]
    with ProcessPoolExecutor(8) as ex:
        res = dict(ex.map(score, tasks, chunksize=4))

    n_fail = len(res)
    k = len(next(iter(res.values())))
    per_sample = sum(s["correct"] for v in res.values() for s in v)
    any_ok = sum(any(s["correct"] for s in v) for v in res.values())
    first_ok = sum(v[0]["correct"] for v in res.values())
    trunc = sum(s["truncated"] for v in res.values() for s in v)
    errs = sum(1 for v in res.values() for s in v if s["error"] and not s["truncated"])
    by_diff = collections.defaultdict(lambda: [0, 0])
    for q, v in res.items():
        by_diff[dev[q]["difficulty"]][0] += 1
        by_diff[dev[q]["difficulty"]][1] += any(s["correct"] for s in v)
    n_all, base_correct = len(base_ok), sum(base_ok.values())
    summary = {
        "failed_questions": n_fail, "samples_each": k,
        "per_sample_correct": f"{per_sample}/{n_fail * k} ({100 * per_sample / (n_fail * k):.1f}%)",
        "solved_by_any_sample": f"{any_ok}/{n_fail} ({100 * any_ok / n_fail:.1f}%)",
        "solved_by_first_sample": f"{first_ok}/{n_fail}",
        "truncated_samples": f"{trunc}/{n_fail * k}", "other_error_samples": f"{errs}/{n_fail * k}",
        "solved_by_any_per_difficulty": {d: f"{c}/{n}" for d, (n, c) in by_diff.items()},
        "dev_greedy": round(100 * base_correct / n_all, 2),
        "dev_greedy_plus_first_retry": round(100 * (base_correct + first_ok) / n_all, 2),
        "dev_greedy_or_any_of_4": round(100 * (base_correct + any_ok) / n_all, 2),
    }
    out = Path(args.responses).with_suffix(".scored.json")
    out.write_text(json.dumps({"summary": summary, "per_question": {str(q): v for q, v in res.items()}}, indent=1),
                   encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
