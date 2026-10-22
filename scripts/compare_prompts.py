"""Compare several prompt variants on the same fixed question set, fast:
- all variants are sampled in parallel on Tinker (one thread per variant, all requests submitted at once)
- each gold query runs once and is cached on disk across runs (keyed by question id + SQL)
- each distinct predicted SQL runs once, even when several variants produce the same query

.venv/Scripts/python -u scripts/compare_prompts.py --split train --seed 1 --variants cot:list cot:list_v2 cot_v2:list cot_v2:list_v2
"""
import argparse
import collections
import hashlib
import json
import pickle
import sys
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from text2sql_env.execution import execute, results_match  # noqa: E402
from text2sql_env.prompts import FIX_PROMPT, PROMPTS, extract_sql, user_prompt_md  # noqa: E402
from text2sql_env.fewshot import FewShotIndex, format_examples, load_pool  # noqa: E402
from text2sql_env.schema import fit_schemas, load_schemas, prune_schema, split_tables, tables_in_sql  # noqa: E402
from text2sql_env.secrets import load_dotenv  # noqa: E402

SPLITS = {
    "train": (ROOT / "data" / "train" / "train_databases", "train"),
    "dev": (ROOT / "data" / "dev_20240627" / "dev_databases", "dev"),
}
GOLD_CACHE = ROOT / "data" / "cache" / "gold_by_sql.pkl"


def _key(db, sql):
    return hashlib.sha1(f"{db}\n{sql}".encode()).hexdigest()


def _run(task):
    key, path, sql, timeout = task
    rows, err = execute(path, sql, timeout_s=timeout)
    return key, rows, err


def load_questions(split, n, seed):
    if split == "dev":
        items = json.loads((ROOT / "data" / "dev_20240627" / "dev.json").read_text(encoding="utf-8"))
        return [{"qid": d["question_id"], "db_id": d["db_id"], "question": d["question"], "evidence": d["evidence"],
                 "SQL": d["SQL"], "difficulty": d["difficulty"]} for d in items]
    import eval_train_sample as ets  # same stratified sampler and exclusion rule as the analysis runs

    clean = json.loads((ROOT / "labels" / "train_clean.json").read_text(encoding="utf-8"))
    if seed:
        analysed = ROOT / "data" / "analysis" / "train1000_Qwen3-8B_qwen3_disable_thinking_cot_list" / "all.jsonl"
        seen = {json.loads(line)["qid"] for line in analysed.read_text(encoding="utf-8").splitlines()}
        clean = [d for d in clean if d["qid"] not in seen]
    return ets.stratified(clean, n, seed)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--split", choices=["train", "dev"], default="train")
    p.add_argument("--n", type=int, default=1000)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--variants", nargs="+", required=True, help="prompt:schema_style pairs, e.g. cot_v2:list_v2")
    p.add_argument("--model", default="Qwen/Qwen3-8B")
    p.add_argument("--renderer", default="qwen3_disable_thinking")
    p.add_argument("--model-path", default=None, help="trained checkpoint (tinker://.../sampler_weights/...)")
    p.add_argument("--max-tokens", type=int, default=4096)
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--name", default=None)
    args = p.parse_args()
    load_dotenv()
    sys.path.insert(0, str(ROOT / "scripts"))
    from text2sql_env.tinker_sampler import ChatSampler

    db_root, prefix = SPLITS[args.split]
    qs = load_questions(args.split, args.n, args.seed)
    print(f"{len(qs)} {args.split} questions; variants: {args.variants}", flush=True)

    # "<style>_oracle" = that schema pruned to the tables the gold SQL uses (upper bound for schema linking)
    styles = {v.split(":")[1].removesuffix("_oracle").removesuffix("_linked") for v in args.variants}
    # "<style>_linked" = pruned to the tables chosen by the schema linker (scripts/link_schema.py --llm)
    link_file = ROOT / "data" / "link" / f"{args.split}_links_llm.json"
    links = json.loads(link_file.read_text(encoding="utf-8")) if link_file.exists() else {}
    schemas = {}
    for st in styles:
        cache = ROOT / "data" / "cache" / (f"{prefix}_schemas_list.json" if st == "list" else f"{prefix}_schemas_{st}.json")
        schemas[st] = load_schemas(db_root, cache, style=st)
    if "list_v2" in schemas:  # a few huge DBs (works_cycles) overflow a 32k context once profiled
        v1 = schemas.get("list") or load_schemas(db_root, ROOT / "data" / "cache" / f"{prefix}_schemas_list.json", style="list")
        from tinker_cookbook.tokenizer_utils import get_tokenizer

        tok = get_tokenizer(args.model)
        fitted = fit_schemas(schemas["list_v2"], v1, lambda s: len(tok.encode(s)))
        print("list_v2 falls back to list for:", [db for db in fitted if fitted[db] is not schemas["list_v2"][db]], flush=True)
        schemas["list_v2"] = fitted

    sampler = ChatSampler(args.model, args.renderer, max_tokens=args.max_tokens, temperature=0.0, model_path=args.model_path)

    def schema_for(st, d):
        if st.endswith("_linked"):
            full = schemas[st.removesuffix("_linked")][d["db_id"]]
            keep = links.get(str(d["qid"]))
            return prune_schema(full, keep) if keep else full
        if st.endswith("_oracle"):
            full = schemas[st.removesuffix("_oracle")][d["db_id"]]
            return prune_schema(full, tables_in_sql(d["SQL"], split_tables(full)))
        return schemas[st][d["db_id"]]

    # prompt modifiers: "<name>_fs" = + 3 retrieved examples from other databases (DAIL-SQL);
    #                   "<name>+fix" = one execution-feedback repair round for failing/empty SQL (CHASE-SQL/DIN-SQL)
    fs_index = FewShotIndex(load_pool(ROOT)) if any("_fs" in v.split(":")[0] for v in args.variants) else None

    def user_msg(prompt, st, d):
        msg = user_prompt_md(schema_for(st, d), d["question"], d["evidence"])
        if "_fs" in prompt:
            ex = fs_index.top_k(d["question"], d["evidence"], 3, exclude_db=d["db_id"], exclude_qid=d.get("qid"))
            msg = "## Examples from other databases\n\n" + format_examples(ex) + "\n\n" + msg
        return msg

    def sample_variant(v):
        prompt, st = v.split(":")
        base = prompt.replace("+fix", "").replace("_fs", "")
        convs = [[{"role": "system", "content": PROMPTS[base]}, {"role": "user", "content": user_msg(prompt, st, d)}]
                 for d in qs]
        t = time.time()
        gens = sampler.chat_many(convs)  # every request submitted at once
        if "+fix" in prompt:
            todo = []
            for i, (d, g) in enumerate(zip(qs, gens)):
                sql = extract_sql(g["text"])
                rows, err = execute(path_of[d["db_id"]], sql, timeout_s=15) if sql else (None, "no SQL block was found")
                if err or not rows:
                    problem = f"failed with: {err}" if err else "returned no rows."
                    todo.append((i, convs[i] + [{"role": "assistant", "content": g["text"]},
                                                {"role": "user", "content": FIX_PROMPT.format(problem=problem)}]))
            fixed = sampler.chat_many([c for _, c in todo]) if todo else []
            for (i, _), g in zip(todo, fixed):
                if extract_sql(g["text"]):
                    gens[i] = {**g, "output_tokens": gens[i]["output_tokens"] + g["output_tokens"]}
            print(f"  {v}: repaired {len(todo)} failing/empty answers", flush=True)
        print(f"  sampled {v} in {time.time() - t:.0f}s", flush=True)
        return v, gens

    path_of = {d["db_id"]: str(db_root / d["db_id"] / f"{d['db_id']}.sqlite") for d in qs}
    t0 = time.time()
    with ThreadPoolExecutor(len(args.variants)) as ex:
        gens = dict(ex.map(sample_variant, args.variants))
    print(f"sampling done in {time.time() - t0:.0f}s", flush=True)

    gold_cache = pickle.loads(GOLD_CACHE.read_bytes()) if GOLD_CACHE.exists() else {}
    path_of = {d["db_id"]: str(db_root / d["db_id"] / f"{d['db_id']}.sqlite") for d in qs}
    gold_tasks = {_key(d["db_id"], d["SQL"]): (path_of[d["db_id"]], d["SQL"]) for d in qs}
    gold_todo = [(k, pth, sql, 120) for k, (pth, sql) in gold_tasks.items() if k not in gold_cache]
    pred_tasks = {}
    for v in args.variants:
        for d, g in zip(qs, gens[v]):
            sql = extract_sql(g["text"])
            if sql:
                pred_tasks.setdefault(_key(d["db_id"], sql), (path_of[d["db_id"]], sql))
    print(f"executing {len(gold_todo)} uncached gold + {len(pred_tasks)} distinct predicted queries "
          f"(instead of {len(qs) * (len(args.variants) + 1)})", flush=True)
    t0 = time.time()
    results = {}
    todo = gold_todo + [(k, pth, sql, 30) for k, (pth, sql) in pred_tasks.items()]
    todo.sort(key=lambda x: x[1])  # group by database
    with ProcessPoolExecutor(args.workers) as ex:
        for i, (k, rows, err) in enumerate(ex.map(_run, todo, chunksize=4)):
            results[k] = (rows, err)
            if (i + 1) % 500 == 0:
                print(f"  executed {i + 1}/{len(todo)} ({time.time() - t0:.0f}s)", flush=True)
    for k, *_ in gold_todo:
        gold_cache[k] = results[k]
    GOLD_CACHE.write_bytes(pickle.dumps(gold_cache))
    print(f"execution done in {time.time() - t0:.0f}s", flush=True)

    name = args.name or f"compare_{args.split}{len(qs)}_s{args.seed}_{args.model.split('/')[-1]}"
    run_dir = ROOT / "runs" / name
    run_dir.mkdir(parents=True, exist_ok=True)
    table = {}
    per_q = collections.defaultdict(dict)
    for v in args.variants:
        ok = err_n = 0
        toks = []
        for d, g in zip(qs, gens[v]):
            sql = extract_sql(g["text"])
            gold_rows, _ = gold_cache[_key(d["db_id"], d["SQL"])]
            rows, err = results.get(_key(d["db_id"], sql), (None, "no sql")) if sql else (None, "no sql")
            hit = results_match(rows, gold_rows)
            ok += hit
            err_n += err is not None
            toks.append(g["output_tokens"])
            per_q[d["qid"]][v] = {"correct": hit, "sql": sql, "error": err}
        st = v.split(":")[1]
        sch_chars = sum(len(schema_for(st, d)) for d in qs) / len(qs)
        table[v] = {"ex": round(100 * ok / len(qs), 2), "correct": ok, "pred_errors": err_n,
                    "mean_schema_chars": round(sch_chars),
                    "mean_output_tokens": round(sum(toks) / len(toks), 1),
                    "truncated": sum(g["truncated"] for g in gens[v])}
    (run_dir / "summary.json").write_text(json.dumps({"split": args.split, "n": len(qs), "seed": args.seed,
                                                      "model": args.model, "variants": table}, indent=2), encoding="utf-8")
    (run_dir / "per_question.json").write_text(json.dumps(per_q), encoding="utf-8")
    print(json.dumps(table, indent=2))


if __name__ == "__main__":
    main()
