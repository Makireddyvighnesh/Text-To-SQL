"""Bucket failed dev predictions by cause (shape of the result vs gold, error type).

  .venv/Scripts/python -X utf8 -u scripts/analyze_failures.py data/inkling_mini/dev_t06_resp.scored.json --sample 0
Writes <scored>.failures.json with a category per failed question.
"""
import argparse
import collections
import json
import pickle
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from text2sql_env.execution import execute  # noqa: E402
from text2sql_env.rewards import relaxed_match  # noqa: E402

DEV = ROOT / "data" / "dev_20240627"


def nums(rows):
    out = []
    for r in rows or []:
        for v in r:
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                out.append(float(v))
    return out


def category(pred, gold_rows, err, truncated):
    if truncated:
        return "truncated (loop, no SQL)"
    if err:
        e = err.lower()
        if "no such column" in e:
            return "error: no such column"
        if "no such table" in e:
            return "error: no such table"
        if "timeout" in e or "interrupted" in e:
            return "error: timeout"
        if "syntax" in e:
            return "error: syntax"
        return "error: other"
    if not pred:
        return "empty result (gold not empty)" if gold_rows else "other"
    if relaxed_match(pred, gold_rows):
        return "extra/missing columns (same rows)"
    if set(map(tuple, pred)) == set(map(tuple, gold_rows)):
        return "duplicates (DISTINCT)"
    pw, gw = len(pred[0]), len(gold_rows[0]) if gold_rows else 0
    if len(pred) == 1 and len(gold_rows) == 1 and pw == gw:
        a, b = nums(pred), nums(gold_rows)
        if a and b and len(a) == len(b):
            if all(abs(x - y) <= 1e-2 * max(1, abs(y)) for x, y in zip(a, b)):
                return "numeric: rounding/precision"
            if all(y and (abs(x / y - 100) < 1e-6 or abs(x / y - 0.01) < 1e-6) for x, y in zip(a, b)):
                return "numeric: percent x100"
            return "single value, different (filter/formula/aggregation)"
    if gold_rows and set(map(tuple, pred)) < set(map(tuple, gold_rows)):
        return "too few rows (subset of gold)"
    if gold_rows and set(map(tuple, pred)) > set(map(tuple, gold_rows)):
        return "too many rows (superset of gold)"
    if len(pred) == len(gold_rows):
        return "same row count, different values"
    return "different rows (filter/join/logic)"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("scored")
    p.add_argument("--sample", type=int, default=0)
    args = p.parse_args()
    dev = {str(d["question_id"]): d for d in json.loads((DEV / "dev.json").read_text(encoding="utf-8"))}
    gold = pickle.loads((ROOT / "data" / "cache" / "dev_gold.pkl").read_bytes())
    pq = json.loads(Path(args.scored).read_text(encoding="utf-8"))["per_question"]
    cats = collections.Counter()
    by_diff = collections.defaultdict(collections.Counter)
    by_db = collections.defaultdict(collections.Counter)
    out = {}
    for q, v in pq.items():
        s = v[args.sample]
        d = dev[q]
        by_db[d["db_id"]]["n"] += 1
        if s["correct"]:
            continue
        gold_rows = gold[int(q)][0]
        pred = None
        if s["sql"] and not s["error"]:
            path = DEV / "dev_databases" / d["db_id"] / f"{d['db_id']}.sqlite"
            pred, _ = execute(path, s["sql"], timeout_s=30)
        c = category(pred, gold_rows, s["error"], s["truncated"])
        cats[c] += 1
        by_diff[d["difficulty"]][c] += 1
        by_db[d["db_id"]]["fail"] += 1
        out[q] = {"category": c, "db_id": d["db_id"], "difficulty": d["difficulty"], "question": d["question"],
                  "evidence": d["evidence"], "gold_sql": d["SQL"], "pred_sql": s["sql"], "error": s["error"],
                  "pred_rows": (pred or [])[:5], "gold_rows": (gold_rows or [])[:5],
                  "n_pred": len(pred or []), "n_gold": len(gold_rows or [])}
    n = sum(cats.values())
    print(f"failures: {n} / {len(pq)}")
    for c, k in cats.most_common():
        print(f"  {k:4d}  {100 * k / n:5.1f}%  {c}")
    print("fail rate by DB:", {db: f"{c['fail']}/{c['n']}" for db, c in sorted(by_db.items(), key=lambda kv: -kv[1]['fail'] / kv[1]['n'])})
    Path(args.scored).with_suffix(".failures.json").write_text(json.dumps(out, indent=1, ensure_ascii=False, default=str),
                                                              encoding="utf-8")


if __name__ == "__main__":
    main()
