"""Compare our BIRD-train label cleaning with BIRD-Platinum (Thinking Machines / UIUC Kang lab, expert-audited ~2.5k).

Data: data/external/bird_platinum/bird-plat-2.5k-v1.json  (question_id = index into BIRD train.json)
.venv/Scripts/python -X utf8 -u scripts/compare_bird_platinum.py
Everything is compared by execution (BIRD EX: result sets equal), not by SQL text.
"""
import collections
import hashlib
import json
import pickle
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from text2sql_env.execution import execute, results_match  # noqa: E402
from text2sql_env.rewards import relaxed_match  # noqa: E402

DBS = ROOT / "data" / "train" / "train_databases"
CACHE = ROOT / "data" / "cache" / "gold_by_sql.pkl"


def s(x):
    return x.strip() if isinstance(x, str) else ""


def key(db, sql):
    return hashlib.sha1(f"{db}\n{sql}".encode()).hexdigest()


def run(task):
    k, db, sql = task
    return k, execute(DBS / db / f"{db}.sqlite", sql, timeout_s=120)


def main():
    plat = json.loads((ROOT / "data" / "external" / "bird_platinum" / "bird-plat-2.5k-v1.json").read_text(encoding="utf-8"))
    train = json.loads((ROOT / "data" / "train" / "train.json").read_text(encoding="utf-8"))
    clean = {d["qid"]: d for d in json.loads((ROOT / "labels" / "train_clean.json").read_text(encoding="utf-8"))}
    review = {d["qid"]: d for d in json.loads((ROOT / "labels" / "train_review.json").read_text(encoding="utf-8"))}
    excl = json.loads((ROOT / "configs" / "train_exclusions.json").read_text(encoding="utf-8"))
    broken = {i for ids in excl["exclude_question_ids"].values() for i in ids}

    # SQL to execute: original gold, BIRD-Platinum gold, our final label
    cache = pickle.loads(CACHE.read_bytes()) if CACHE.exists() else {}
    want = {}
    for p in plat:
        q, db = p["question_id"], p["db_id"]
        for sql in (train[q]["SQL"], s(p["SQL"]), clean[q]["SQL"] if q in clean else None):
            if sql and key(db, sql) not in cache:
                want[key(db, sql)] = (db, sql)
    print(f"executing {len(want)} uncached queries", flush=True)
    with ProcessPoolExecutor(8) as ex:
        for k, res in ex.map(run, [(k, db, sql) for k, (db, sql) in sorted(want.items(), key=lambda kv: kv[1][0])],
                             chunksize=4):
            cache[k] = res
    CACHE.write_bytes(pickle.dumps(cache))

    def rows(db, sql):
        return cache.get(key(db, sql), (None, "missing"))

    table = collections.Counter()
    detail = collections.Counter()
    q_unchanged = collections.Counter()
    records = []
    for p in plat:
        q, db = p["question_id"], p["db_id"]
        orig_rows, orig_err = rows(db, train[q]["SQL"])
        tm_rows, tm_err = rows(db, s(p["SQL"]))
        tm_changed = not results_match(orig_rows, tm_rows)  # their label gives a different result than the original
        tm = "TM: original gold wrong" if tm_changed else "TM: original gold OK"
        if db in excl["exclude_databases"] or q in broken:
            ours = "excluded (broken schema/gold)"
        elif q in review:
            ours = "review (dropped)"
        elif q in clean and clean[q]["SQL"] != train[q]["SQL"]:
            ours = "relabeled"
        elif q in clean:
            ours = "kept original gold"
        else:
            ours = "not in clean set"
        table[(tm, ours)] += 1
        if s(p["question"]) == s(train[q]["question"]) and s(p["evidence"]) == s(train[q]["evidence"]):
            q_unchanged[(tm, ours)] += 1
        ours_match_tm = None
        if ours == "relabeled":
            our_rows, _ = rows(db, clean[q]["SQL"])
            ours_match_tm = results_match(our_rows, tm_rows)
            detail[("relabeled", tm, "our SQL == TM SQL" if ours_match_tm else
                    ("relaxed match" if relaxed_match(our_rows, tm_rows) else "differs"))] += 1
        records.append({"qid": q, "db_id": db, "tm": tm, "ours": ours, "tm_err": tm_err, "orig_err": orig_err,
                        "question_changed": s(p["question"]) != s(train[q]["question"]),
                        "evidence_changed": s(p["evidence"]) != s(train[q]["evidence"]),
                        "ours_matches_tm": ours_match_tm})

    out = ROOT / "runs" / "bird_platinum_compare"
    out.mkdir(parents=True, exist_ok=True)
    (out / "per_question.jsonl").write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")
    cols = ["kept original gold", "relabeled", "review (dropped)", "excluded (broken schema/gold)", "not in clean set"]
    rows_ = ["TM: original gold OK", "TM: original gold wrong"]
    summary = {
        "n": len(plat),
        "confusion": {r: {c: table[(r, c)] for c in cols} for r in rows_},
        "confusion_question_and_evidence_unchanged": {r: {c: q_unchanged[(r, c)] for c in cols} for r in rows_},
        "relabeled_vs_tm": {f"{tm} / {m}": n for (_, tm, m), n in sorted(detail.items())},
        "tm_sql_errors": sum(1 for r in records if r["tm_err"]),
        "question_changed": sum(r["question_changed"] for r in records),
        "evidence_changed": sum(r["evidence_changed"] for r in records),
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
