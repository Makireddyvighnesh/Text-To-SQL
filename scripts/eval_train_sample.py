"""Greedy eval on a fixed, stratified sample of the clean train set (the analysis set; dev stays held out).

.venv/Scripts/python -u scripts/eval_train_sample.py --model Qwen/Qwen3-8B --renderer qwen3_disable_thinking --n 1000
Writes runs/<run>/summary.json and data/analysis/<run>/failures.jsonl (full context per failure).
"""
import argparse
import collections
import json
import random
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from text2sql_env.execution import execute, results_match  # noqa: E402
from text2sql_env.prompts import PROMPTS, extract_sql, user_prompt_md  # noqa: E402
from text2sql_env.schema import load_schemas  # noqa: E402
from text2sql_env.secrets import load_dotenv  # noqa: E402

TRAIN_DBS = ROOT / "data" / "train" / "train_databases"


def preview(rows, k=5):
    return None if rows is None else {"num_rows": len(rows), "first_rows": [[str(v)[:80] for v in r] for r in rows[:k]]}


def judge(task):
    qid, db, gold_sql, pred_sql = task
    path = TRAIN_DBS / db / f"{db}.sqlite"
    gold, gerr = execute(path, gold_sql, timeout_s=120)
    pred, perr = execute(path, pred_sql, timeout_s=30) if pred_sql else (None, "no sql")
    return {"qid": qid, "correct": results_match(pred, gold), "pred_error": perr, "gold_error": gerr,
            "gold_result": preview(gold), "pred_result": preview(pred)}


def stratified(items, n, seed):
    rng = random.Random(seed)
    by_db = collections.defaultdict(list)
    for d in items:
        by_db[d["db_id"]].append(d)
    for v in by_db.values():
        rng.shuffle(v)
    dbs = sorted(by_db)
    out, i = [], 0
    while len(out) < n:
        if by_db[dbs[i % len(dbs)]]:
            out.append(by_db[dbs[i % len(dbs)]].pop())
        i += 1
    return out


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--model", default="Qwen/Qwen3-8B")
    p.add_argument("--renderer", default="qwen3_disable_thinking")
    p.add_argument("--prompt", default="cot")
    p.add_argument("--system-prompt-file", default=None)
    p.add_argument("--schema-style", choices=["list", "list_v2"], default="list")
    p.add_argument("--n", type=int, default=1000)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--max-tokens", type=int, default=4096)
    p.add_argument("--run-name", default=None)
    p.add_argument("--workers", type=int, default=8)
    args = p.parse_args()
    load_dotenv()
    from text2sql_env.tinker_sampler import ChatSampler

    system = Path(args.system_prompt_file).read_text(encoding="utf-8") if args.system_prompt_file else PROMPTS[args.prompt]
    clean = json.loads((ROOT / "labels" / "train_clean.json").read_text(encoding="utf-8"))
    if args.seed:  # validation samples never overlap the analysed seed-0 set
        analysed = ROOT / "data" / "analysis" / "train1000_Qwen3-8B_qwen3_disable_thinking_cot_list" / "all.jsonl"
        seen = {json.loads(line)["qid"] for line in analysed.read_text(encoding="utf-8").splitlines()}
        clean = [d for d in clean if d["qid"] not in seen]
    sample = stratified(clean, args.n, args.seed)
    print(f"analysis set: {len(sample)} questions over {len({d['db_id'] for d in sample})} databases", flush=True)
    t0 = time.time()
    cache = "train_schemas_list.json" if args.schema_style == "list" else f"train_schemas_{args.schema_style}.json"
    schemas = load_schemas(TRAIN_DBS, ROOT / "data" / "cache" / cache, style=args.schema_style)
    print(f"schemas ready ({time.time() - t0:.0f}s)", flush=True)

    run = args.run_name or (f"train{args.n}_s{args.seed}_{args.model.split('/')[-1]}_{args.renderer}_{args.prompt}_{args.schema_style}"
                            if args.seed else f"train{args.n}_{args.model.split('/')[-1]}_{args.renderer}_{args.prompt}_list")
    sampler = ChatSampler(args.model, args.renderer, max_tokens=args.max_tokens, temperature=0.0)
    gens = []
    for start in range(0, len(sample), 256):
        chunk = sample[start : start + 256]
        convs = [[{"role": "system", "content": system},
                  {"role": "user", "content": user_prompt_md(schemas[d["db_id"]], d["question"], d["evidence"])}] for d in chunk]
        gens.extend(sampler.chat_many(convs))
        print(f"  sampled {start + len(chunk)}/{len(sample)}", flush=True)

    tasks = [(d["qid"], d["db_id"], d["SQL"], extract_sql(g["text"])) for d, g in zip(sample, gens)]
    print(f"scoring {len(tasks)}", flush=True)
    with ProcessPoolExecutor(args.workers) as ex:
        res = list(ex.map(judge, tasks, chunksize=2))

    out_dir = ROOT / "data" / "analysis" / run
    out_dir.mkdir(parents=True, exist_ok=True)
    n_ok = 0
    per_db = collections.defaultdict(lambda: [0, 0])
    with (out_dir / "failures.jsonl").open("w", encoding="utf-8") as f, (out_dir / "all.jsonl").open("w", encoding="utf-8") as fa:
        for d, g, (_, _, _, pred_sql), r in zip(sample, gens, tasks, res):
            per_db[d["db_id"]][0] += r["correct"]
            per_db[d["db_id"]][1] += 1
            n_ok += r["correct"]
            rec = {"qid": d["qid"], "db_id": d["db_id"], "question": d["question"], "evidence": d["evidence"],
                   "gold_sql": d["SQL"], "label_source": d["label_source"], "pred_sql": pred_sql,
                   "correct": r["correct"], "pred_error": r["pred_error"], "gold_result": r["gold_result"],
                   "pred_result": r["pred_result"], "model_output": g["text"], "output_tokens": g["output_tokens"]}
            fa.write(json.dumps(rec, ensure_ascii=False) + "\n")
            if not r["correct"]:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    summary = {"model": args.model, "renderer": args.renderer, "prompt": args.system_prompt_file or args.prompt, "schema_style": args.schema_style, "seed": args.seed,
               "n": len(sample), "ex": round(100 * n_ok / len(sample), 2), "failures": len(sample) - n_ok,
               "pred_errors": sum(r["pred_error"] is not None for r in res),
               "per_db_ex": {db: round(100 * c / n, 1) for db, (c, n) in sorted(per_db.items())}}
    run_dir = ROOT / "runs" / run
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in summary.items() if k != "per_db_ex"}, indent=2))


if __name__ == "__main__":
    main()
