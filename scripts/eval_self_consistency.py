"""Self-consistency on BIRD dev: sample k SQLs per question, execute them, return the most common result set.

.venv/Scripts/python -u scripts/eval_self_consistency.py --k 8 --temperature 0.7
Reports majority-vote EX for k = 1, 2, 4, 8 (prefixes of the same samples) plus pass@k.
"""
import argparse
import collections
import json
import pickle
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

DEV = ROOT / "data" / "dev_20240627"


def run_question(task):
    """Execute each distinct SQL once; return per-sample result fingerprints and correctness."""
    qid, path, sqls, gold_rows = task
    runs = {s: execute(path, s, timeout_s=30) if s else (None, "no sql") for s in set(sqls)}
    keys, correct = [], []
    for s in sqls:
        rows, err = runs[s]
        keys.append(None if rows is None else hash(frozenset(rows)))
        correct.append(results_match(rows, gold_rows))
    return qid, keys, correct


def vote(keys, correct, k):
    """Majority over the first k samples' result sets (failed SQL never wins); ties go to the earliest sample."""
    ks, cs = keys[:k], correct[:k]
    counts = collections.Counter(x for x in ks if x is not None)
    if not counts:
        return cs[0]
    best = max(counts.values())
    winner = next(x for x in ks if x is not None and counts[x] == best)
    return cs[ks.index(winner)]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--model", default="Qwen/Qwen3-8B")
    p.add_argument("--renderer", default="qwen3_disable_thinking")
    p.add_argument("--model-path", default=None, help="trained checkpoint (tinker://.../sampler_weights/...)")
    p.add_argument("--tag", default="")
    p.add_argument("--prompt", default="cot")
    p.add_argument("--schema-style", default="list_v2")
    p.add_argument("--k", type=int, default=8)
    p.add_argument("--temperature", type=float, default=0.7)
    p.add_argument("--max-tokens", type=int, default=4096)
    p.add_argument("--workers", type=int, default=8)
    args = p.parse_args()
    load_dotenv()
    from text2sql_env.tinker_sampler import ChatSampler

    items = json.loads((DEV / "dev.json").read_text(encoding="utf-8"))
    cache = "dev_schemas_list.json" if args.schema_style == "list" else f"dev_schemas_{args.schema_style}.json"
    schemas = load_schemas(DEV / "dev_databases", ROOT / "data" / "cache" / cache, style=args.schema_style)
    run_dir = ROOT / "runs" / f"sc{args.k}_{args.model.split('/')[-1]}{args.tag}_{args.prompt}_{args.schema_style}_t{args.temperature}"
    run_dir.mkdir(parents=True, exist_ok=True)

    sampler = ChatSampler(args.model, args.renderer, max_tokens=args.max_tokens, temperature=args.temperature,
                          model_path=args.model_path)
    convs = [[{"role": "system", "content": PROMPTS[args.prompt]},
              {"role": "user", "content": user_prompt_md(schemas[d["db_id"]], d["question"], d["evidence"])}] for d in items]
    t0 = time.time()
    samples = sampler.sample_many(convs, n=args.k)
    print(f"sampled {len(items)} x {args.k} in {time.time() - t0:.0f}s", flush=True)
    sqls = {d["question_id"]: [extract_sql(s["text"]) if s["text"] else "" for s in ss] for d, ss in zip(items, samples)}
    (run_dir / "samples.json").write_text(json.dumps(sqls), encoding="utf-8")

    gold = pickle.loads((ROOT / "data" / "cache" / "dev_gold.pkl").read_bytes())
    tasks = sorted(((d["question_id"], str(DEV / "dev_databases" / d["db_id"] / f"{d['db_id']}.sqlite"),
                     sqls[d["question_id"]], gold[d["question_id"]][0]) for d in items), key=lambda t: t[1])
    n_distinct = sum(len(set(t[2])) for t in tasks)
    print(f"executing {n_distinct} distinct SQLs (of {len(tasks) * args.k})", flush=True)
    t0 = time.time()
    res = {}
    with ProcessPoolExecutor(args.workers) as ex:
        for i, (qid, keys, correct) in enumerate(ex.map(run_question, tasks, chunksize=2)):
            res[qid] = (keys, correct)
            if (i + 1) % 250 == 0:
                print(f"  executed questions {i + 1}/{len(tasks)} ({time.time() - t0:.0f}s)", flush=True)
    print(f"execution done in {time.time() - t0:.0f}s", flush=True)

    ks = [k for k in (1, 2, 4, 8, 16) if k <= args.k]
    by = collections.defaultdict(lambda: collections.defaultdict(int))
    for d in items:
        keys, correct = res[d["question_id"]]
        for key in ("all", d["difficulty"]):
            by[key]["n"] += 1
            by[key][f"pass@{args.k}"] += any(correct)
            for k in ks:
                by[key][f"sc@{k}"] += vote(keys, correct, k)
    summary = {"model": args.model, "prompt": args.prompt, "schema_style": args.schema_style,
               "k": args.k, "temperature": args.temperature,
               "results": {key: {m: round(100 * v / c["n"], 2) for m, v in c.items() if m != "n"} for key, c in by.items()}}
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
