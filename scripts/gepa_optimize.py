"""Optimize the text-to-SQL system prompt with GEPA on BIRD *train* questions.

python scripts/gepa_optimize.py --budget 2500
The best prompt is written to runs/<run>/best_system_prompt.txt; evaluate it on dev with
python scripts/eval_dev.py --system-prompt-file runs/<run>/best_system_prompt.txt
"""
import argparse
import json
import pickle
import random
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from text2sql_env.execution import execute, results_match  # noqa: E402
from text2sql_env.prompts import COT_SYSTEM_PROMPT, extract_sql, user_prompt  # noqa: E402
from text2sql_env.schema import build_schema  # noqa: E402
from text2sql_env.secrets import load_dotenv  # noqa: E402

TRAIN = ROOT / "data" / "train"
CACHE = ROOT / "data" / "cache"


def db_path(d):
    return TRAIN / "train_databases" / d["db_id"] / f"{d['db_id']}.sqlite"


def stratified_sample(items, n, rng):
    """Round-robin over databases so every DB is represented."""
    by_db = defaultdict(list)
    for d in items:
        by_db[d["db_id"]].append(d)
    for v in by_db.values():
        rng.shuffle(v)
    dbs = sorted(by_db)
    rng.shuffle(dbs)
    out, i = [], 0
    while len(out) < n:
        bucket = by_db[dbs[i % len(dbs)]]
        if bucket:
            out.append(bucket.pop())
        i += 1
    return out


def preview(rows, k=5):
    if rows is None:
        return None
    return {"num_rows": len(rows), "first_rows": [[str(v)[:60] for v in r] for r in rows[:k]]}


class BirdAdapter:
    propose_new_texts = None  # use GEPA's default reflective proposer with reflection_lm

    def __init__(self, sampler, schemas, gold, workers=8, pred_timeout=15.0):
        self.sampler, self.schemas, self.gold = sampler, schemas, gold
        self.workers, self.pred_timeout = workers, pred_timeout

    def evaluate(self, batch, candidate, capture_traces=False):
        from gepa import EvaluationBatch

        convs = [
            [
                {"role": "system", "content": candidate["system_prompt"]},
                {"role": "user", "content": user_prompt(self.schemas[d["db_id"]], d["question"], d["evidence"])},
            ]
            for d in batch
        ]
        gens = self.sampler.chat_many(convs)

        def judge(pair):
            d, g = pair
            sql = extract_sql(g["text"])
            pred, err = execute(db_path(d), sql, timeout_s=self.pred_timeout)
            gold_rows, _ = self.gold[d["qid"]]
            return {"sql": sql, "pred": pred, "error": err, "correct": results_match(pred, gold_rows)}

        with ThreadPoolExecutor(self.workers) as ex:
            judged = list(ex.map(judge, zip(batch, gens)))
        scores = [1.0 if j["correct"] else 0.0 for j in judged]
        outputs = [{"sql": j["sql"], "correct": j["correct"]} for j in judged]
        trajs = [{"item": d, "gen": g, "judged": j} for d, g, j in zip(batch, gens, judged)] if capture_traces else None
        return EvaluationBatch(outputs=outputs, scores=scores, trajectories=trajs)

    def make_reflective_dataset(self, candidate, eval_batch, components_to_update):
        records = []
        for t in eval_batch.trajectories:
            d, g, j = t["item"], t["gen"], t["judged"]
            gold_rows, _ = self.gold[d["qid"]]
            if j["correct"]:
                verdict = "Correct: the query result matches the gold result."
            elif j["error"]:
                verdict = f"Wrong: the predicted SQL failed to execute ({j['error']})."
            else:
                verdict = "Wrong: the predicted SQL ran but its result differs from the gold result."
            if g["truncated"]:
                verdict += " The response hit the token limit (it kept writing after the answer)."
            records.append(
                {
                    "Inputs": {"database": d["db_id"], "question": d["question"], "evidence": d["evidence"]},
                    "Generated Outputs": g["text"][-3000:],
                    "Feedback": {
                        "verdict": verdict,
                        "predicted_sql": j["sql"],
                        "predicted_result": preview(j["pred"]),
                        "gold_sql": d["SQL"],
                        "gold_result": preview(gold_rows),
                    },
                }
            )
        return {"system_prompt": records}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--task-model", default="Qwen/Qwen3.5-4B")
    p.add_argument("--task-renderer", default="qwen3_5_disable_thinking")
    p.add_argument("--reflection-model", default="Qwen/Qwen3.5-397B-A17B")
    p.add_argument("--reflection-renderer", default="qwen3_5")
    p.add_argument("--n-train", type=int, default=150)
    p.add_argument("--n-val", type=int, default=150)
    p.add_argument("--budget", type=int, default=2500, help="max metric calls (rollouts)")
    p.add_argument("--minibatch", type=int, default=5)
    p.add_argument("--max-tokens", type=int, default=4096)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--run-name", default="gepa_qwen3.5-4b")
    p.add_argument("--prepare-only", action="store_true")
    args = p.parse_args()

    load_dotenv()
    rng = random.Random(args.seed)
    items = json.loads((TRAIN / "train.json").read_text(encoding="utf-8"))
    for i, d in enumerate(items):
        d["qid"] = i
    picked = stratified_sample(items, args.n_train + args.n_val + 60, rng)

    CACHE.mkdir(parents=True, exist_ok=True)
    gold_path = CACHE / "train_gold.pkl"
    gold = pickle.loads(gold_path.read_bytes()) if gold_path.exists() else {}
    todo = [d for d in picked if d["qid"] not in gold]
    with ThreadPoolExecutor(8) as ex:
        for d, res in zip(todo, ex.map(lambda d: execute(db_path(d), d["SQL"], timeout_s=120), todo)):
            gold[d["qid"]] = res
    gold_path.write_bytes(pickle.dumps(gold))
    usable = [d for d in picked if gold[d["qid"]][1] is None]
    trainset, valset = usable[: args.n_train], usable[args.n_train : args.n_train + args.n_val]

    schema_path = CACHE / "train_schemas.json"
    schemas = json.loads(schema_path.read_text(encoding="utf-8")) if schema_path.exists() else {}
    for db in sorted({d["db_id"] for d in trainset + valset} - set(schemas)):
        schemas[db] = build_schema(TRAIN / "train_databases" / db)
    schema_path.write_text(json.dumps(schemas, ensure_ascii=False), encoding="utf-8")
    print(f"picked {len(picked)}, gold ok {len(usable)}; train {len(trainset)} / val {len(valset)} "
          f"over {len({d['db_id'] for d in trainset + valset})} databases", flush=True)
    if args.prepare_only:
        return

    import gepa

    from text2sql_env.tinker_sampler import ChatSampler

    task = ChatSampler(args.task_model, args.task_renderer, max_tokens=args.max_tokens)
    reflector = ChatSampler(args.reflection_model, args.reflection_renderer, max_tokens=16384, temperature=1.0)
    run_dir = ROOT / "runs" / args.run_name
    run_dir.mkdir(parents=True, exist_ok=True)
    split = {"train": [d["qid"] for d in trainset], "val": [d["qid"] for d in valset]}
    (run_dir / "split.json").write_text(json.dumps(split))

    result = gepa.optimize(
        seed_candidate={"system_prompt": COT_SYSTEM_PROMPT},
        trainset=trainset,
        valset=valset,
        adapter=BirdAdapter(task, schemas, gold),
        reflection_lm=reflector,
        reflection_minibatch_size=args.minibatch,
        max_metric_calls=args.budget,
        run_dir=str(run_dir / "gepa_state"),
        seed=args.seed,
    )
    best = result.best_candidate["system_prompt"]
    (run_dir / "best_system_prompt.txt").write_text(best, encoding="utf-8")
    scores = list(result.val_aggregate_scores)
    summary = {
        "seed_val_score": scores[0],
        "best_val_score": max(scores),
        "num_candidates": len(scores),
        "val_scores": scores,
        "best_idx": result.best_idx,
        "args": vars(args),
    }
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in summary.items() if k != "args"}, indent=2))
    print("BEST PROMPT:\n" + best)


if __name__ == "__main__":
    main()
