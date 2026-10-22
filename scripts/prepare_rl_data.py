"""Prepare RL data: split the clean train set into train / holdout, execute every gold query once, fit schemas.

.venv/Scripts/python -u scripts/prepare_rl_data.py
Writes data/rl/{train,holdout}.jsonl, data/rl/gold.pkl (qid -> gold rows), data/rl/schemas_*.json, data/rl/meta.json.
"""
import argparse
import hashlib
import json
import pickle
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from text2sql_env.execution import execute  # noqa: E402
from text2sql_env.schema import fit_schemas, load_schemas  # noqa: E402

TRAIN_DBS = ROOT / "data" / "train" / "train_databases"
OUT = ROOT / "data" / "rl"
GOLD_CACHE = ROOT / "data" / "cache" / "gold_by_sql.pkl"


def _run(task):
    key, path, sql = task
    return key, execute(path, sql, timeout_s=120)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--holdout", type=int, default=200)
    p.add_argument("--seed", type=int, default=7)
    p.add_argument("--model", default="Qwen/Qwen3-8B", help="tokenizer used to keep schemas inside the context")
    p.add_argument("--workers", type=int, default=8)
    args = p.parse_args()
    import eval_train_sample as ets

    OUT.mkdir(parents=True, exist_ok=True)
    clean = json.loads((ROOT / "labels" / "train_clean.json").read_text(encoding="utf-8"))
    holdout = ets.stratified(clean, args.holdout, args.seed)
    hold_ids = {d["qid"] for d in holdout}
    train = [d for d in clean if d["qid"] not in hold_ids]
    print(f"train {len(train)}, holdout {len(holdout)}", flush=True)

    cache = pickle.loads(GOLD_CACHE.read_bytes()) if GOLD_CACHE.exists() else {}
    key = lambda d: hashlib.sha1(f"{d['db_id']}\n{d['SQL']}".encode()).hexdigest()  # noqa: E731
    todo = sorted({key(d): (str(TRAIN_DBS / d["db_id"] / f"{d['db_id']}.sqlite"), d["SQL"]) for d in clean
                   if key(d) not in cache}.items(), key=lambda kv: kv[1][0])
    print(f"gold: {len(clean) - len(todo)} cached, executing {len(todo)}", flush=True)
    t0 = time.time()
    with ProcessPoolExecutor(args.workers) as ex:
        for i, (k, res) in enumerate(ex.map(_run, [(k, pth, sql) for k, (pth, sql) in todo], chunksize=2)):
            cache[k] = res
            if (i + 1) % 500 == 0:
                print(f"  executed {i + 1}/{len(todo)} ({time.time() - t0:.0f}s)", flush=True)
                GOLD_CACHE.write_bytes(pickle.dumps(cache))
    GOLD_CACHE.write_bytes(pickle.dumps(cache))

    gold, bad = {}, []
    for d in clean:
        rows, err = cache[key(d)]
        if err or not rows:
            bad.append(d["qid"])
        else:
            gold[d["qid"]] = rows
    train = [d for d in train if d["qid"] in gold]
    holdout = [d for d in holdout if d["qid"] in gold]
    print(f"dropped {len(bad)} with failing/empty gold; train {len(train)}, holdout {len(holdout)}", flush=True)
    (OUT / "gold.pkl").write_bytes(pickle.dumps(gold))
    for name, rows in (("train.jsonl", train), ("holdout.jsonl", holdout)):
        with (OUT / name).open("w", encoding="utf-8") as f:
            for d in rows:
                f.write(json.dumps({k: d[k] for k in ("qid", "db_id", "question", "evidence", "SQL", "label_source")},
                                   ensure_ascii=False) + "\n")

    from tinker_cookbook.tokenizer_utils import get_tokenizer

    tok = get_tokenizer(args.model)
    v1 = load_schemas(TRAIN_DBS, ROOT / "data" / "cache" / "train_schemas_list.json", style="list")
    v2 = load_schemas(TRAIN_DBS, ROOT / "data" / "cache" / "train_schemas_list_v2.json", style="list_v2")
    fitted = fit_schemas(v2, v1, lambda s: len(tok.encode(s)))
    paths = {}
    for style, sch in (("list", v1), ("list_v2", fitted)):
        path = OUT / f"schemas_{style}.json"
        path.write_text(json.dumps(sch, ensure_ascii=False), encoding="utf-8")
        paths[style] = str(path)
    meta = {"db_root": str(TRAIN_DBS), "schemas": paths, "n_train": len(train), "n_holdout": len(holdout),
            "holdout_seed": args.seed, "schema_fallback_to_list": [db for db in fitted if fitted[db] is not v2[db]]}
    (OUT / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print(json.dumps(meta, indent=2))


if __name__ == "__main__":
    main()
