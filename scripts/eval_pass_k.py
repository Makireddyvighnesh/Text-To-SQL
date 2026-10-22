"""pass@k on BIRD dev: k samples per question at temperature T (RL-style sampling), scored by execution.

.venv/Scripts/python -u scripts/eval_pass_k.py --model Qwen/Qwen3-8B --renderer qwen3_disable_thinking --k 4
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
from text2sql_env.prompts import PROMPTS, extract_sql, user_prompt, user_prompt_md  # noqa: E402
from text2sql_env.schema import load_schemas  # noqa: E402
from text2sql_env.secrets import load_dotenv  # noqa: E402

DEV = ROOT / "data" / "dev_20240627"


def score_question(task):
    qid, path, sqls, gold_rows = task
    runs = {s: execute(path, s, timeout_s=30)[0] if s else None for s in set(sqls)}
    return qid, [results_match(runs[s], gold_rows) for s in sqls]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--model", default="Qwen/Qwen3-8B")
    p.add_argument("--renderer", default="qwen3_disable_thinking")
    p.add_argument("--prompt", choices=["direct", "cot"], default="cot")
    p.add_argument("--schema-style", choices=["ddl", "list"], default="list")
    p.add_argument("--k", type=int, default=4)
    p.add_argument("--temperature", type=float, default=1.0)
    p.add_argument("--max-tokens", type=int, default=4096)
    p.add_argument("--chunk", type=int, default=256)
    p.add_argument("--workers", type=int, default=8)
    args = p.parse_args()
    load_dotenv()
    from text2sql_env.tinker_sampler import ChatSampler

    items = json.loads((DEV / "dev.json").read_text(encoding="utf-8"))
    if args.schema_style == "list":
        schemas = load_schemas(DEV / "dev_databases", ROOT / "data" / "cache" / "dev_schemas_list.json", style="list")
        user_fn = user_prompt_md
    else:
        schemas = load_schemas(DEV / "dev_databases", ROOT / "data" / "cache" / "dev_schemas.json")
        user_fn = user_prompt
    run_dir = ROOT / "runs" / f"passk{args.k}_{args.model.split('/')[-1]}_{args.renderer}_{args.prompt}_{args.schema_style}_t{args.temperature}"
    run_dir.mkdir(parents=True, exist_ok=True)
    gen_path = run_dir / "generations.jsonl"
    done = {}
    if gen_path.exists():
        done = {json.loads(line)["question_id"]: json.loads(line) for line in gen_path.read_text(encoding="utf-8").splitlines()}
    todo = [d for d in items if d["question_id"] not in done]
    print(f"sampling: {len(done)} cached, {len(todo)} to sample (k={args.k}, T={args.temperature})", flush=True)

    sampler = ChatSampler(args.model, args.renderer, max_tokens=args.max_tokens, temperature=args.temperature)
    t0 = time.time()
    with gen_path.open("a", encoding="utf-8") as f:
        for start in range(0, len(todo), args.chunk):
            chunk = todo[start : start + args.chunk]
            convs = [[{"role": "system", "content": PROMPTS[args.prompt]},
                      {"role": "user", "content": user_fn(schemas[d["db_id"]], d["question"], d["evidence"])}] for d in chunk]
            for d, samples in zip(chunk, sampler.sample_many(convs, n=args.k)):
                rec = {"question_id": d["question_id"], "sqls": [extract_sql(s["text"]) if s["text"] else "" for s in samples],
                       "output_tokens": [s["output_tokens"] for s in samples], "truncated": [s["truncated"] for s in samples]}
                done[d["question_id"]] = rec
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
            print(f"  sampled {start + len(chunk)}/{len(todo)} ({time.time() - t0:.0f}s)", flush=True)

    gold = pickle.loads((ROOT / "data" / "cache" / "dev_gold.pkl").read_bytes())
    tasks = [(d["question_id"], str(DEV / "dev_databases" / d["db_id"] / f"{d['db_id']}.sqlite"),
              done[d["question_id"]]["sqls"], gold[d["question_id"]][0]) for d in items]
    print(f"scoring {len(tasks)} questions x {args.k}", flush=True)
    t0 = time.time()
    with ProcessPoolExecutor(args.workers) as ex:
        matches = dict(ex.map(score_question, tasks, chunksize=4))
    print(f"scoring took {time.time() - t0:.0f}s", flush=True)

    by = collections.defaultdict(lambda: [0, 0, 0])  # pass@k hits, sample hits, questions
    hist = collections.Counter()
    for d in items:
        m = matches[d["question_id"]]
        hist[sum(m)] += 1
        for key in ("all", d["difficulty"]):
            by[key][0] += any(m)
            by[key][1] += sum(m)
            by[key][2] += 1
    toks = [t for r in done.values() for t in r["output_tokens"]]
    summary = {
        "model": args.model, "renderer": args.renderer, "prompt": args.prompt, "schema_style": args.schema_style,
        "k": args.k, "temperature": args.temperature,
        f"pass@{args.k}": {key: round(100 * a / n, 2) for key, (a, _, n) in by.items()},
        "mean_sample_ex": {key: round(100 * s / (args.k * n), 2) for key, (_, s, n) in by.items()},
        "n_correct_histogram": {str(i): hist[i] for i in range(args.k + 1)},
        "mean_output_tokens": round(sum(toks) / len(toks), 1),
        "truncated": sum(t for r in done.values() for t in r["truncated"]),
    }
    (run_dir / "matches.json").write_text(json.dumps(matches), encoding="utf-8")
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
