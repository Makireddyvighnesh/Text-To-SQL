"""Run the schema linker and measure table recall against the tables the gold SQL uses.

.venv/Scripts/python -u scripts/link_schema.py --split train            # rule-based signals only
.venv/Scripts/python -u scripts/link_schema.py --split train --llm      # + Qwen3-8B table filter
Writes data/link/<split>_links.json (qid -> tables) and prints recall / kept-table stats.
"""
import argparse
import collections
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from text2sql_env.linker import SchemaLinker  # noqa: E402
from text2sql_env.schema import split_tables, tables_in_sql  # noqa: E402
from text2sql_env.secrets import load_dotenv  # noqa: E402

SPLITS = {"train": ROOT / "data" / "train" / "train_databases", "dev": ROOT / "data" / "dev_20240627" / "dev_databases"}

LLM_PROMPT = """You select the database tables needed to answer a question with SQL.
Rule: when in doubt, include the table. Missing a needed table is much worse than including an extra one.
Include tables needed for filters, joins and output columns.

Tables:
{tables}

Evidence: {evidence}
Question: {question}

Answer with only a JSON list of table names, e.g. ["t1", "t2"]."""


def load_items(split):
    if split == "dev":
        items = json.loads((ROOT / "data" / "dev_20240627" / "dev.json").read_text(encoding="utf-8"))
        return [{"qid": d["question_id"], "db_id": d["db_id"], "question": d["question"], "evidence": d["evidence"],
                 "SQL": d["SQL"]} for d in items]
    rows = [json.loads(line) for line in (ROOT / "data" / "rl" / "train.jsonl").read_text(encoding="utf-8").splitlines()]
    rows += [json.loads(line) for line in (ROOT / "data" / "rl" / "holdout.jsonl").read_text(encoding="utf-8").splitlines()]
    return rows


def compact_tables(ix, max_cols: int = 25) -> str:
    lines = []
    for t in ix.tables:
        cols = [c for c, _ in ix.columns[t]]
        more = f", ... (+{len(cols) - max_cols})" if len(cols) > max_cols else ""
        lines.append(f"- {t}: {', '.join(cols[:max_cols])}{more}")
    return "\n".join(lines)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--split", choices=["train", "dev"], default="train")
    p.add_argument("--llm", action="store_true", help="add the Qwen3-8B table filter")
    p.add_argument("--model", default="Qwen/Qwen3-8B")
    p.add_argument("--renderer", default="qwen3_disable_thinking")
    p.add_argument("--limit", type=int, default=0)
    args = p.parse_args()
    load_dotenv()
    items = load_items(args.split)
    if args.limit:
        items = items[: args.limit]
    linker = SchemaLinker(SPLITS[args.split], ROOT / "data" / "cache" / "value_index" / args.split)
    t0 = time.time()
    for db in sorted({d["db_id"] for d in items}):
        linker.index(db)
    print(f"indexes ready for {len({d['db_id'] for d in items})} DBs ({time.time() - t0:.0f}s)", flush=True)

    llm_tables = {}
    if args.llm:
        from text2sql_env.tinker_sampler import ChatSampler

        sampler = ChatSampler(args.model, args.renderer, max_tokens=200, temperature=0.0)
        big = [d for d in items if len(linker.index(d["db_id"]).tables) >= linker.keep_all_below]
        convs = [[{"role": "user", "content": LLM_PROMPT.format(tables=compact_tables(linker.index(d["db_id"])),
                                                                 evidence=d["evidence"] or "None", question=d["question"])}]
                 for d in big]
        t0 = time.time()
        outs = []
        for i in range(0, len(convs), 1000):
            outs += sampler.chat_many(convs[i:i + 1000])
            print(f"  llm filter {min(i + 1000, len(convs))}/{len(convs)} ({time.time() - t0:.0f}s)", flush=True)
        for d, o in zip(big, outs):
            m = re.search(r"\[.*?\]", o["text"], re.S)
            try:
                llm_tables[d["qid"]] = json.loads(m.group(0)) if m else []
            except json.JSONDecodeError:
                llm_tables[d["qid"]] = re.findall(r'"([^"]+)"', m.group(0)) if m else []

    links, stats = {}, collections.Counter()
    miss_by_signal = collections.Counter()
    kept_frac = []
    for d in items:
        ix = linker.index(d["db_id"])
        res = linker.link(d["db_id"], d["question"], d["evidence"], llm_tables.get(d["qid"], ()))
        gold = set(tables_in_sql(d["SQL"], {t: None for t in ix.tables}))
        kept = set(res["tables"])
        links[d["qid"]] = res["tables"]
        stats["n"] += 1
        stats["recall_ok"] += gold <= kept
        stats["small_db"] += res.get("reason") == "small_db"
        stats["no_signal"] += res.get("reason") == "no_signal"
        kept_frac.append(len(kept) / max(1, len(ix.tables)))
        if res.get("signals"):
            for name, tabs in res["signals"].items():
                miss_by_signal[name] += not gold <= ix.closure(set(tabs))
    out = ROOT / "data" / "link"
    out.mkdir(parents=True, exist_ok=True)
    name = f"{args.split}_links{'_llm' if args.llm else ''}.json"
    (out / name).write_text(json.dumps(links), encoding="utf-8")
    n = stats["n"]
    linked = n - stats["small_db"] - stats["no_signal"]
    summary = {"split": args.split, "llm": args.llm, "n": n, "table_recall": round(100 * stats["recall_ok"] / n, 2),
               "small_db_keep_all": stats["small_db"], "no_signal_keep_all": stats["no_signal"],
               "mean_fraction_of_tables_kept": round(sum(kept_frac) / n, 3),
               "single_signal_recall_on_linked": {k: round(100 * (1 - v / max(1, linked)), 1) for k, v in miss_by_signal.items()}}
    (out / name.replace(".json", "_summary.json")).write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
