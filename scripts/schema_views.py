"""Multiple schema views + LLM-summarized column metadata, then majority vote (Shkapenyuk et al. 2025, arXiv 2505.19988).

One model does everything (descriptions, table linking, SQL, repair):
  1. per table, the model turns each column's profile (schema v2 line) into a SHORT description (meaning + format)
     and a LONG one (short + values/ranges), cached in data/cache/llm_desc/<split>_<model>.json
  2. five schema views per question: focused/full schema x minimal(short)/maximal(long) descriptions,
     plus focused schema with the original v2 metadata (BIRD descriptions + profile)
  3. one greedy CoT SQL per view (+ optional execution-feedback repair), executed, majority vote over result sets

.venv/Scripts/python -X utf8 -u scripts/schema_views.py --split dev --model Qwen/Qwen3.6-35B-A3B --renderer qwen3_5_disable_thinking
"""
import argparse
import collections
import json
import pickle
import re
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from text2sql_env.execution import execute, results_match  # noqa: E402
from text2sql_env.prompts import FIX_PROMPT, PROMPTS, extract_sql, user_prompt_md  # noqa: E402
from text2sql_env.schema import load_schemas, prune_schema, split_tables  # noqa: E402
from text2sql_env.secrets import load_dotenv  # noqa: E402

DEV = ROOT / "data" / "dev_20240627"
DESC_PROMPT = """Below is one table of a SQLite database, with every column's type, keys, documentation and a profile of its actual values.
For each column write:
- "short": one sentence saying what the column means and the exact format of its values.
- "long": the short sentence plus the details needed to write correct SQL literals and filters (exact codes or common values with their exact case, units, ranges, date format, NULLs, numbers stored as text).
Do not invent facts that are not supported by the information given.

Database: {db}
{block}

Answer with only a JSON object mapping each column name exactly as written to {{"short": "...", "long": "..."}}."""

VIEWS = ["focused_min", "focused_max", "full_min", "full_max", "focused_v2"]


def col_name(line: str) -> str | None:
    m = re.match(r"\* (`[^`]+`|[^\s(]+) \(", line)
    return m.group(1).strip("`") if m else None


def render(schema_v2: str, descs: dict, kind: str) -> str:
    """Rewrite a schema v2 text so each column line carries the LLM short/long description instead of raw metadata."""
    out = []
    for line in schema_v2.split("\n"):
        name = col_name(line)
        if name is None:
            out.append(line)
            continue
        head = line.split("): ", 1)[0] + ")" if "): " in line else line
        d = descs.get(name)
        if isinstance(d, dict) and d.get("short"):
            # maximal = short (meaning + format) + long (values, literals, casts); the model writes them separately
            text = d["short"] if kind == "short" else f"{d['short']} {d.get('long', '')}".strip()
            out.append(f"{head}: {text}")
        else:
            out.append(line)  # no description generated: keep the original metadata
    return "\n".join(out)


def gen_descriptions(sampler, schemas: dict, cache: Path) -> dict:
    """db -> table -> column -> {short, long}."""
    have = json.loads(cache.read_text(encoding="utf-8")) if cache.exists() else {}
    jobs = []
    for db, s in schemas.items():
        for t, block in split_tables(s).items():
            if t not in have.get(db, {}):
                jobs.append((db, t, block))
    print(f"descriptions: {len(jobs)} tables to describe", flush=True)
    if jobs:
        outs = sampler.chat_many([[{"role": "user", "content": DESC_PROMPT.format(db=db, block=b)}] for db, _, b in jobs])
        for (db, t, _), o in zip(jobs, outs):
            m = re.search(r"\{.*\}", o["text"], re.S)
            try:
                have.setdefault(db, {})[t] = json.loads(m.group(0)) if m else {}
            except json.JSONDecodeError:
                have.setdefault(db, {})[t] = {}
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(have, ensure_ascii=False, indent=1), encoding="utf-8")
    got = sum(1 for db in have for t in have[db] for c in have[db][t])
    print(f"descriptions ready: {got} columns", flush=True)
    return have


def view_schema(view: str, schema_v2: str, db_desc: dict, keep) -> str:
    focused = prune_schema(schema_v2, keep) if keep else schema_v2
    base = focused if view.startswith("focused") else schema_v2
    if view == "focused_v2":
        return base
    kind = "short" if view.endswith("_min") else "long"
    blocks = []
    for t, block in split_tables(base).items():
        blocks.append(render(block, db_desc.get(t, {}), kind))
    return "\n\n".join(blocks)


def run_sqls(task):
    qid, path, sqls, gold_rows = task
    runs = {s: execute(path, s, timeout_s=30) if s else (None, "no sql") for s in set(sqls)}
    keys, correct, errs = [], [], []
    for s in sqls:
        rows, err = runs[s]
        keys.append(None if rows is None else hash(frozenset(rows)))
        correct.append(results_match(rows, gold_rows))
        errs.append(err)
    return qid, keys, correct, errs


def vote(keys, correct, order):
    """Majority over result sets; failed SQL never wins; ties go to the earliest view in `order`."""
    counts = collections.Counter(k for k in keys if k is not None)
    if not counts:
        return correct[order[0]]
    best = max(counts.values())
    for i in order:
        if keys[i] is not None and counts[keys[i]] == best:
            return correct[i]
    return False


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--split", default="dev")
    p.add_argument("--model", default="Qwen/Qwen3.6-35B-A3B")
    p.add_argument("--renderer", default="qwen3_5_disable_thinking")
    p.add_argument("--max-tokens", type=int, default=4096)
    p.add_argument("--no-fix", action="store_true")
    p.add_argument("--workers", type=int, default=8)
    args = p.parse_args()
    load_dotenv()
    from text2sql_env.tinker_sampler import ChatSampler

    items = json.loads((DEV / "dev.json").read_text(encoding="utf-8"))
    schemas = load_schemas(DEV / "dev_databases", ROOT / "data" / "cache" / "dev_schemas_list_v2.json", style="list_v2")
    links = json.loads((ROOT / "data" / "link" / "dev_links_llm.json").read_text(encoding="utf-8"))
    tag = args.model.split("/")[-1]
    sampler = ChatSampler(args.model, args.renderer, max_tokens=args.max_tokens, temperature=0.0)
    desc = gen_descriptions(ChatSampler(args.model, args.renderer, max_tokens=6000, temperature=0.0), schemas,
                            ROOT / "data" / "cache" / "llm_desc" / f"dev_{tag}.json")

    path_of = {d["db_id"]: str(DEV / "dev_databases" / d["db_id"] / f"{d['db_id']}.sqlite") for d in items}
    sys_prompt = PROMPTS["cot"]
    gens = {}
    sizes = collections.defaultdict(list)
    t0 = time.time()
    for v in VIEWS:
        convs = []
        for d in items:
            sch = view_schema(v, schemas[d["db_id"]], desc.get(d["db_id"], {}), links.get(str(d["question_id"])))
            sizes[v].append(len(sch))
            convs.append([{"role": "system", "content": sys_prompt},
                          {"role": "user", "content": user_prompt_md(sch, d["question"], d["evidence"])}])
        outs = sampler.chat_many(convs)
        if not args.no_fix:
            todo = []
            for i, (d, o) in enumerate(zip(items, outs)):
                sql = extract_sql(o["text"])
                rows, err = execute(path_of[d["db_id"]], sql, timeout_s=15) if sql else (None, "no SQL block was found")
                if err or not rows:
                    problem = f"failed with: {err}" if err else "returned no rows."
                    todo.append((i, convs[i] + [{"role": "assistant", "content": o["text"]},
                                                {"role": "user", "content": FIX_PROMPT.format(problem=problem)}]))
            fixed = sampler.chat_many([c for _, c in todo]) if todo else []
            for (i, _), o in zip(todo, fixed):
                if extract_sql(o["text"]):
                    outs[i] = o
            print(f"  {v}: repaired {len(todo)}", flush=True)
        gens[v] = [extract_sql(o["text"]) for o in outs]
        print(f"  view {v} sampled ({time.time() - t0:.0f}s), mean schema chars {sum(sizes[v]) / len(sizes[v]):.0f}", flush=True)

    gold = pickle.loads((ROOT / "data" / "cache" / "dev_gold.pkl").read_bytes())
    tasks = [(d["question_id"], path_of[d["db_id"]], [gens[v][i] for v in VIEWS], gold[d["question_id"]][0])
             for i, d in enumerate(items)]
    with ProcessPoolExecutor(args.workers) as ex:
        res = {q: (k, c, e) for q, k, c, e in ex.map(run_sqls, tasks, chunksize=4)}

    diff = {d["question_id"]: d["difficulty"] for d in items}
    order = [VIEWS.index("focused_v2"), VIEWS.index("full_max"), VIEWS.index("focused_max"),
             VIEWS.index("full_min"), VIEWS.index("focused_min")]
    by = collections.defaultdict(lambda: collections.Counter())
    for q, (keys, correct, errs) in res.items():
        for key in ("all", diff[q]):
            by[key]["n"] += 1
            for i, v in enumerate(VIEWS):
                by[key][v] += correct[i]
                by[key][f"err_{v}"] += errs[i] is not None
            by[key]["vote5"] += vote(keys, correct, order)
            by[key]["any5"] += any(correct)
    summary = {"model": args.model, "fix": not args.no_fix,
               "mean_schema_chars": {v: round(sum(sizes[v]) / len(sizes[v])) for v in VIEWS},
               "results": {k: {m: round(100 * x / c["n"], 2) for m, x in c.items() if m != "n" and not m.startswith("err_")}
                           for k, c in by.items()},
               "non_executing": {v: by["all"][f"err_{v}"] for v in VIEWS}}
    out = ROOT / "runs" / f"schema_views_dev_{tag}{'' if args.no_fix else '_fix'}"
    out.mkdir(parents=True, exist_ok=True)
    (out / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    (out / "sqls.json").write_text(json.dumps(gens), encoding="utf-8")
    (out / "per_question.json").write_text(json.dumps({q: {"correct": c, "keys": k} for q, (k, c, e) in res.items()}),
                                           encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
