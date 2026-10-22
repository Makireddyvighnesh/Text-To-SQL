"""Evaluate a Tinker-hosted model on BIRD dev with execution accuracy.

python scripts/eval_dev.py --model Qwen/Qwen3.5-4B --renderer qwen3_5_disable_thinking
"""
import argparse
import asyncio
import collections
import json
import pickle
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from text2sql_env.execution import execute, results_match  # noqa: E402
from text2sql_env.prompts import PROMPTS, extract_sql, user_prompt, user_prompt_md  # noqa: E402
from text2sql_env.schema import load_schemas  # noqa: E402
from text2sql_env.secrets import load_dotenv  # noqa: E402

DEV = ROOT / "data" / "dev_20240627"


async def generate(args, items, schemas, out_path: Path):
    import tinker
    from tinker_cookbook import renderers
    from tinker_cookbook.tokenizer_utils import get_tokenizer

    done = {}
    if out_path.exists():
        for line in out_path.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            done[r["question_id"]] = r
    todo = [d for d in items if d["question_id"] not in done]
    print(f"generation: {len(done)} cached, {len(todo)} to sample", flush=True)
    if not todo:
        return done

    renderer = renderers.get_renderer(args.renderer, get_tokenizer(args.model), model_name=args.model)
    client = tinker.ServiceClient().create_sampling_client(base_model=args.model)
    params = tinker.SamplingParams(
        max_tokens=args.max_tokens, temperature=args.temperature, stop=renderer.get_stop_sequences()
    )
    sem = asyncio.Semaphore(args.concurrency)
    t0 = time.time()

    async def one(d, f):
        msgs = [
            renderers.Message(role="system", content=args.system_prompt),
            renderers.Message(role="user", content=args.user_fn(schemas[d["db_id"]], d["question"], d["evidence"])),
        ]
        prompt = renderer.build_generation_prompt(msgs)
        async with sem:
            for attempt in range(4):
                try:
                    resp = await client.sample_async(prompt=prompt, num_samples=1, sampling_params=params)
                    break
                except Exception as e:  # noqa: BLE001
                    if attempt == 3:
                        raise
                    print(f"retry {d['question_id']}: {type(e).__name__}", flush=True)
                    await asyncio.sleep(2 ** attempt)
        text = renderers.get_text_content(renderer.parse_response(resp.sequences[0].tokens)[0])
        rec = {"question_id": d["question_id"], "prompt_tokens": prompt.length, "output_tokens": len(resp.sequences[0].tokens),
               "stop_reason": str(getattr(resp.sequences[0], "stop_reason", "")), "output": text, "pred_sql": extract_sql(text)}
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        f.flush()
        done[d["question_id"]] = rec
        if len(done) % 100 == 0:
            print(f"  sampled {len(done)}/{len(items)} ({time.time() - t0:.0f}s)", flush=True)

    with out_path.open("a", encoding="utf-8") as f:
        await asyncio.gather(*(one(d, f) for d in todo))
    return done


def db_path(d):
    return DEV / "dev_databases" / d["db_id"] / f"{d['db_id']}.sqlite"


def gold_results(items, workers: int, cache: Path = ROOT / "data" / "cache" / "dev_gold.pkl"):
    """Gold results are computed once with a long timeout so scoring load never fails a gold query."""
    gold = pickle.loads(cache.read_bytes()) if cache.exists() else {}
    todo = [d for d in items if d["question_id"] not in gold]
    if todo:
        with ThreadPoolExecutor(workers) as ex:
            for d, res in zip(todo, ex.map(lambda d: execute(db_path(d), d["SQL"], timeout_s=600), todo)):
                gold[d["question_id"]] = res
        cache.write_bytes(pickle.dumps(gold))
    return gold


def score(items, preds, workers: int):
    gold_cache = gold_results(items, workers)

    def judge(d):
        db = db_path(d)
        gold, gerr = gold_cache[d["question_id"]]
        pred, perr = execute(db, preds[d["question_id"]]["pred_sql"])
        return {"question_id": d["question_id"], "db_id": d["db_id"], "difficulty": d["difficulty"],
                "correct": results_match(pred, gold), "pred_error": perr, "gold_error": gerr}

    with ThreadPoolExecutor(workers) as ex:
        return list(ex.map(judge, items))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--model", default="Qwen/Qwen3.5-4B")
    p.add_argument("--renderer", default="qwen3_5_disable_thinking")
    p.add_argument("--prompt", choices=["direct", "cot", "cot_v2"], default="direct")
    p.add_argument("--system-prompt-file", default=None, help="overrides --prompt, e.g. a GEPA-optimized prompt")
    p.add_argument("--schema-style", choices=["ddl", "list", "list_v2"], default="ddl")
    p.add_argument("--max-tokens", type=int, default=1024)
    p.add_argument("--temperature", type=float, default=0.0)
    p.add_argument("--concurrency", type=int, default=64)
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--run-name", default=None)
    args = p.parse_args()

    args.system_prompt = PROMPTS[args.prompt]
    if args.system_prompt_file:
        args.system_prompt = Path(args.system_prompt_file).read_text(encoding="utf-8")
        args.prompt = Path(args.system_prompt_file).parent.name
    load_dotenv()
    items = json.loads((DEV / "dev.json").read_text(encoding="utf-8"))
    if args.limit:
        items = items[: args.limit]
    if args.schema_style in ("list", "list_v2"):
        cache = "dev_schemas_list.json" if args.schema_style == "list" else f"dev_schemas_{args.schema_style}.json"
        schemas = load_schemas(DEV / "dev_databases", ROOT / "data" / "cache" / cache, style=args.schema_style)
        args.user_fn = user_prompt_md
    else:
        schemas = load_schemas(DEV / "dev_databases", ROOT / "data" / "cache" / "dev_schemas.json")
        args.user_fn = user_prompt
    run = args.run_name or f"dev_{args.model.split('/')[-1]}_{args.renderer}" + ("" if args.prompt == "direct" else f"_{args.prompt}") + ("" if args.schema_style == "ddl" else f"_{args.schema_style}")
    run_dir = ROOT / "runs" / run
    run_dir.mkdir(parents=True, exist_ok=True)

    preds = asyncio.run(generate(args, items, schemas, run_dir / "generations.jsonl"))
    t0 = time.time()
    results = score(items, preds, args.workers)
    print(f"scoring took {time.time() - t0:.0f}s")

    by = collections.defaultdict(lambda: [0, 0])
    for r in results:
        for k in ("all", r["difficulty"]):
            by[k][0] += r["correct"]
            by[k][1] += 1
    summary = {
        "model": args.model, "renderer": args.renderer, "prompt": args.prompt, "schema_style": args.schema_style, "max_tokens": args.max_tokens, "temperature": args.temperature, "n": len(results),
        "ex": {k: round(100 * c / n, 2) for k, (c, n) in by.items()},
        "counts": {k: f"{c}/{n}" for k, (c, n) in by.items()},
        "pred_errors": sum(r["pred_error"] is not None for r in results),
        "gold_errors": sum(r["gold_error"] is not None for r in results),
    }
    (run_dir / "results.jsonl").write_text("\n".join(json.dumps(r) for r in results) + "\n", encoding="utf-8")
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
