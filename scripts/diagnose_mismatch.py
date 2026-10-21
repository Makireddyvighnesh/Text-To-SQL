"""Classify why DeepSeek's majority answer differs from gold on 'suspect' questions (format vs real disagreement).

.venv/Scripts/python -u scripts/diagnose_mismatch.py --n 300
"""
import argparse
import collections
import itertools
import json
import pickle
import random
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from text2sql_env.execution import execute  # noqa: E402

AUDIT = ROOT / "data" / "audit"
TRAIN = ROOT / "data" / "train"


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _close(a, b):
    """Values equal up to rounding, int/float, or percent scaling."""
    if a == b:
        return True
    x, y = _num(a), _num(b)
    if x is None or y is None:
        return isinstance(a, str) and isinstance(b, str) and a.strip().lower() == b.strip().lower()
    for s in (1, 100, 0.01):
        if abs(x * s - y) <= 1e-2 * max(1.0, abs(y)):
            return True
    return False


def _rows_close(p, g):
    return len(p) == len(g) and all(_close(a, b) for a, b in zip(p, g))


def classify(pred, gold):
    if not gold:
        return "gold_empty"
    gset, pset = set(gold), set(pred)
    gw, pw = len(gold[0]), len(pred[0]) if pred else 0
    if not pred:
        return "pred_empty"
    if gw == pw and pw <= 6:
        for perm in itertools.permutations(range(pw)):
            if {tuple(r[i] for i in perm) for r in pset} == gset:
                return "column_order"
    if pw > gw:
        for cols in itertools.combinations(range(pw), gw):
            if len(cols) and {tuple(r[i] for i in cols) for r in pset} == gset:
                return "extra_columns_in_pred"
    if gw > pw and pw:
        for cols in itertools.combinations(range(gw), pw):
            if {tuple(r[i] for i in cols) for r in gset} == pset:
                return "missing_columns_in_pred"
    if gw == pw and len(pset) == len(gset):
        if _rows_close(sorted(pset, key=repr), sorted(gset, key=repr)) or all(
            any(_rows_close(p, g) for g in gset) for p in pset
        ):
            return "numeric_rounding_or_scale"
    if gw == pw and (pset < gset or gset < pset):
        return "subset_rows (limit/filter/ties)"
    if len(gset) == 1 and len(pset) == 1 and gw == pw == 1:
        return "different_single_value"
    return "different_result"


def work(task):
    qid, db, sqls, matches, gold_rows = task
    path = TRAIN / "train_databases" / db / f"{db}.sqlite"
    runs = {s: execute(path, s, timeout_s=30)[0] for s in set(sqls) if s}
    counts = collections.Counter()
    key_to_sql = {}
    for s, m in zip(sqls, matches):
        rows = runs.get(s)
        if rows is not None and not m:
            k = frozenset(rows)
            counts[k] += 1
            key_to_sql[k] = s
    if not counts:
        return qid, "no_valid_pred", None
    k = counts.most_common(1)[0][0]
    pred = runs[key_to_sql[k]]
    return qid, classify(pred, gold_rows), key_to_sql[k]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--n", type=int, default=300)
    p.add_argument("--bucket", default="suspect")
    p.add_argument("--seed", type=int, default=0)
    args = p.parse_args()
    scores = [json.loads(line) for line in (AUDIT / "deepseek_scores.jsonl").read_text(encoding="utf-8").splitlines()]
    solves = {json.loads(line)["qid"]: json.loads(line) for line in (AUDIT / "deepseek_solve.jsonl").read_text(encoding="utf-8").splitlines()}
    gold = pickle.loads((AUDIT / "train_gold_full.pkl").read_bytes())
    pool = [s for s in scores if s["bucket"] == args.bucket]
    random.Random(args.seed).shuffle(pool)
    pool = pool[: args.n]
    tasks = [(s["qid"], s["db_id"], solves[s["qid"]]["sqls"], s["matches"], gold[s["qid"]][0]) for s in pool]
    with ProcessPoolExecutor(8) as ex:
        out = list(ex.map(work, tasks))
    cats = collections.Counter(c for _, c, _ in out)
    print(f"{args.bucket} sample n={len(out)}")
    for c, n in cats.most_common():
        print(f"  {c}: {n} ({100 * n / len(out):.0f}%)")
    (AUDIT / f"mismatch_{args.bucket}.json").write_text(
        json.dumps([{"qid": q, "category": c, "pred_sql": s} for q, c, s in out], indent=1), encoding="utf-8"
    )


if __name__ == "__main__":
    main()
