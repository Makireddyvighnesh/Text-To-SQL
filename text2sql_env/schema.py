"""Build a compact schema description (DDL + column notes + example values) for prompts."""
import csv
import io
import json
import re
from pathlib import Path

from .execution import connect_ro


def _read_descriptions(db_dir: Path) -> dict[str, dict[str, str]]:
    """table -> {column(lower) -> description} from BIRD database_description CSVs."""
    out: dict[str, dict[str, str]] = {}
    desc_dir = db_dir / "database_description"
    if not desc_dir.exists():
        return out
    for f in desc_dir.glob("*.csv"):
        raw = f.read_bytes()
        for enc in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        cols = {}
        for row in csv.DictReader(io.StringIO(text)):
            row = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
            name = row.get("original_column_name", "")
            parts = [p for p in (row.get("column_description", ""), row.get("value_description", "")) if p]
            note = "; ".join(parts).replace("\n", " ")
            if name and note:
                cols[name.lower()] = note[:200]
        out[f.stem.lower()] = cols
    return out


def _read_description_rows(db_dir: Path) -> dict[str, dict[str, dict[str, str]]]:
    """table -> {column(lower) -> all BIRD description CSV fields}."""
    out: dict[str, dict[str, dict[str, str]]] = {}
    desc_dir = db_dir / "database_description"
    if not desc_dir.exists():
        return out
    for f in desc_dir.glob("*.csv"):
        raw = f.read_bytes()
        for enc in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        cols = {}
        for row in csv.DictReader(io.StringIO(text)):
            row = {(k or "").strip().lower(): " ".join((v or "").split()) for k, v in row.items()}
            if row.get("original_column_name"):
                cols[row["original_column_name"].lower()] = row
        out[f.stem.lower()] = cols
    return out


def _fmt_value(v, max_len: int = 40) -> str:
    v = repr(v) if isinstance(v, str) else str(v)
    return v if len(v) <= max_len else v[:max_len] + "...'"


def build_schema_list(db_dir: Path, n_examples: int = 3, max_note: int = 250) -> str:
    """List-style schema: one block per table, one bullet per column with type, keys, descriptions, examples."""
    db_id = db_dir.name
    con = connect_ro(db_dir / f"{db_id}.sqlite")
    descs = _read_description_rows(db_dir)
    blocks = []
    tables = [r[0] for r in con.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall()]
    for table in tables:
        fks = {}
        for _, _, ref_table, col, ref_col, *_ in con.execute(f'PRAGMA foreign_key_list("{table}")').fetchall():
            fks[col.lower()] = f"{ref_table}.{ref_col}" if ref_col else ref_table
        lines = [f"### Table Name: {table}"]
        tdesc = descs.get(table.lower(), {})
        for _, col, ctype, _, _, pk in con.execute(f'PRAGMA table_info("{table}")').fetchall():
            tags = [ctype or "UNKNOWN"]
            if pk:
                tags.append("primary key")
            if col.lower() in fks:
                tags.append(f"foreign key -> {fks[col.lower()]}")
            d = tdesc.get(col.lower(), {})
            parts = []
            full = d.get("column_name", "")
            if full and full.lower() != col.lower():
                parts.append(f"full name: {full}")
            desc = d.get("column_description", "")
            if desc and desc.lower() not in (col.lower(), full.lower()):
                parts.append(desc[:max_note])
            values = d.get("value_description", "")
            for noise in ("commonsense evidence:", "commonsense reasoning:", "Commonsense evidence:"):
                values = values.replace(noise, "")
            if values.strip():
                parts.append(f"values: {values.strip()[:max_note]}")
            try:
                vals = [r[0] for r in con.execute(
                    f'SELECT DISTINCT "{col}" FROM "{table}" WHERE "{col}" IS NOT NULL LIMIT {n_examples}').fetchall()]
            except Exception:  # noqa: BLE001
                vals = []
            if vals:
                parts.append("examples: " + ", ".join(_fmt_value(v) for v in vals))
            name = f"`{col}`" if not col.replace("_", "").isalnum() else col
            lines.append(f"* {name} ({', '.join(tags)})" + (": " + "; ".join(parts) if parts else ""))
        blocks.append("\n".join(lines))
    con.close()
    return "\n\n".join(blocks)


SQLITE_KEYWORDS = {
    "abort", "action", "add", "after", "all", "alter", "analyze", "and", "as", "asc", "attach", "autoincrement",
    "before", "begin", "between", "by", "cascade", "case", "cast", "check", "collate", "column", "commit",
    "conflict", "constraint", "create", "cross", "current", "current_date", "current_time", "current_timestamp",
    "database", "default", "deferrable", "deferred", "delete", "desc", "detach", "distinct", "drop", "each", "else",
    "end", "escape", "except", "exclusive", "exists", "explain", "fail", "filter", "for", "foreign", "from", "full",
    "glob", "group", "groups", "having", "if", "ignore", "immediate", "in", "index", "indexed", "initially", "inner",
    "insert", "instead", "intersect", "into", "is", "isnull", "join", "key", "left", "like", "limit", "match",
    "natural", "no", "not", "notnull", "null", "of", "offset", "on", "or", "order", "outer", "over", "partition",
    "plan", "pragma", "primary", "query", "range", "recursive", "references", "regexp", "reindex", "release",
    "rename", "replace", "restrict", "right", "rollback", "row", "rows", "savepoint", "select", "set", "table",
    "temp", "temporary", "then", "to", "transaction", "trigger", "union", "unique", "update", "using", "vacuum",
    "values", "view", "virtual", "when", "where", "window", "with", "without",
}
_PLAIN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_NUM_TEXT = re.compile(r"^\s*(US)?\$?\s*-?[\d,]*\.?\d+\s*%?\s*$")
_DATE_PATTERNS = [
    (re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}(\.\d+)?$"), "YYYY-MM-DD HH:MM:SS"),
    (re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}"), "ISO YYYY-MM-DDTHH:MM"),
    (re.compile(r"^\d{4}-\d{2}-\d{2}$"), "YYYY-MM-DD"),
    (re.compile(r"^\d{4}-\d{2}$"), "YYYY-MM"),
    (re.compile(r"^\d{1,2}/\d{1,2}/\d{4}( \d{1,2}:\d{2}.*)?$"), "M/D/YYYY (not sortable as text)"),
    (re.compile(r"^\d{1,2}/\d{1,2}/\d{2}$"), "M/D/YY (not sortable as text)"),
]


def quote_ident(name: str) -> str:
    """How an identifier must be written in SQLite: backticks unless plain and not a keyword."""
    return name if _PLAIN.fullmatch(name) and name.lower() not in SQLITE_KEYWORDS else f"`{name}`"


def _profile(con, table: str, col: str, ctype: str, sample: int = 100_000, max_enum: int = 30) -> list[str]:
    """Cheap per-column profile on the first `sample` rows (arXiv 2505.19988-style metadata)."""
    q = f'(SELECT "{col}" AS v FROM "{table}" LIMIT {sample})'
    notes = []
    n, nn, nd = con.execute(f"SELECT COUNT(*), COUNT(v), COUNT(DISTINCT v) FROM {q}").fetchone()
    if not n:
        return ["table is empty"]
    if nn < n:
        notes.append(f"{100 * (n - nn) / n:.0f}% NULL")
    vals = [r[0] for r in con.execute(f"SELECT DISTINCT v FROM {q} WHERE v IS NOT NULL LIMIT 200").fetchall()]
    texts = [v for v in vals if isinstance(v, str)]
    if texts and len(texts) == len(vals):
        if all(_NUM_TEXT.match(v) for v in texts) and any(c in "".join(texts) for c in "$,%"):
            notes.append("numbers stored as TEXT with symbols, e.g. "
                         f"{texts[0]!r}: strip them and CAST AS REAL before comparing, sorting or summing")
        elif all(_NUM_TEXT.match(v) for v in texts) and "INT" not in (ctype or "").upper():
            notes.append("numbers stored as TEXT: CAST AS REAL before numeric comparison or sorting")
        is_date = False
        for pat, label in _DATE_PATTERNS:
            if all(pat.match(v) for v in texts[:50]):
                notes.append(f"date format {label}")
                is_date = True
                break
        if nd <= max_enum and not is_date:
            allv = [r[0] for r in con.execute(f"SELECT DISTINCT v FROM {q} WHERE v IS NOT NULL ORDER BY v").fetchall()]
            if sum(len(str(v)) for v in allv) < 600:
                # only claim completeness when the whole table fit in the sample
                label = "all values (exact case)" if n < sample else "common values (exact case)"
                notes.append(f"{label}: " + ", ".join(_fmt_value(v, 60) for v in allv))
    elif vals and all(isinstance(v, (int, float)) for v in vals):
        lo, hi = con.execute(f"SELECT MIN(v), MAX(v) FROM {q}").fetchone()
        notes.append(f"range {lo} to {hi}")
    return notes


def build_schema_list_v2(db_dir: Path, n_examples: int = 3, max_note: int = 250) -> str:
    """List-style schema v2: every identifier quoted as it must appear in SQL, composite keys and join paths
    spelled out, plus value profiling (formats, enumerations, numbers-as-text, null rates, ranges)."""
    db_id = db_dir.name
    con = connect_ro(db_dir / f"{db_id}.sqlite")
    descs = _read_description_rows(db_dir)
    blocks = []
    tables = [r[0] for r in con.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall()]
    for table in tables:
        fks, joins = {}, []
        for _, _, ref_table, col, ref_col, *_ in con.execute(f'PRAGMA foreign_key_list("{table}")').fetchall():
            target = f"{quote_ident(ref_table)}.{quote_ident(ref_col)}" if ref_col else quote_ident(ref_table)
            fks[col.lower()] = target
            joins.append(f"{quote_ident(table)}.{quote_ident(col)} = {target}")
        info = con.execute(f'PRAGMA table_info("{table}")').fetchall()
        pk_cols = [c[1] for c in sorted(info, key=lambda c: c[5]) if c[5]]
        lines = [f"### Table Name: {quote_ident(table)}"]
        if len(pk_cols) > 1:
            lines.append(f"Composite primary key: ({', '.join(quote_ident(c) for c in pk_cols)}). "
                         "Join on all of these columns together.")
        tdesc = descs.get(table.lower(), {})
        for _, col, ctype, _, _, pk in info:
            tags = [ctype or "UNKNOWN"]
            if pk and len(pk_cols) == 1:
                tags.append("primary key")
            if col.lower() in fks:
                tags.append(f"foreign key -> {fks[col.lower()]}")
            d = tdesc.get(col.lower(), {})
            parts = []
            full = d.get("column_name", "")
            if full and full.lower() != col.lower():
                parts.append(f"full name: {full}")
            desc = d.get("column_description", "")
            if desc and desc.lower() not in (col.lower(), full.lower()):
                parts.append(desc[:max_note])
            values = d.get("value_description", "")
            for noise in ("commonsense evidence:", "commonsense reasoning:", "Commonsense evidence:"):
                values = values.replace(noise, "")
            if values.strip():
                parts.append(f"values: {values.strip()[:max_note]}")
            try:
                prof = _profile(con, table, col, ctype)
            except Exception:  # noqa: BLE001
                prof = []
            if not any(p.startswith(("all values", "common values")) for p in prof):
                try:
                    vals = [r[0] for r in con.execute(
                        f'SELECT DISTINCT "{col}" FROM "{table}" WHERE "{col}" IS NOT NULL LIMIT {n_examples}').fetchall()]
                except Exception:  # noqa: BLE001
                    vals = []
                if vals:
                    parts.append("examples: " + ", ".join(_fmt_value(v) for v in vals))
            parts.extend(prof)
            lines.append(f"* {quote_ident(col)} ({', '.join(tags)})" + (": " + "; ".join(parts) if parts else ""))
        if joins:
            lines.append("Join paths: " + "; ".join(joins))
        blocks.append("\n".join(lines))
    con.close()
    return "\n\n".join(blocks)


def build_schema(db_dir: Path, n_examples: int = 3) -> str:
    db_id = db_dir.name
    con = connect_ro(db_dir / f"{db_id}.sqlite")
    descs = _read_descriptions(db_dir)
    blocks = []
    tables = con.execute(
        "SELECT name, sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    ).fetchall()
    for table, ddl in tables:
        lines = [f"-- Table: {table}", ddl.strip() + ";"]
        tdesc = descs.get(table.lower(), {})
        for _, col, ctype, *_ in con.execute(f'PRAGMA table_info("{table}")').fetchall():
            try:
                vals = [r[0] for r in con.execute(
                    f'SELECT DISTINCT "{col}" FROM "{table}" WHERE "{col}" IS NOT NULL LIMIT {n_examples}'
                ).fetchall()]
            except Exception:  # noqa: BLE001
                vals = []
            vals = [v if not isinstance(v, str) or len(v) <= 40 else v[:40] + "..." for v in vals]
            note = tdesc.get(col.lower(), "")
            lines.append(f"--   {col}: examples {vals}" + (f"; {note}" if note else ""))
        blocks.append("\n".join(lines))
    con.close()
    return "\n\n".join(blocks)


def load_schemas(db_root: Path, cache_path: Path, style: str = "ddl") -> dict[str, str]:
    """style: "ddl" (CREATE TABLE + comments), "list" (### Table Name: / * col ...), "list_v2" (quoted + profiled)."""
    if cache_path.exists():
        return json.loads(cache_path.read_text(encoding="utf-8"))
    build = {"list": build_schema_list, "list_v2": build_schema_list_v2}.get(style, build_schema)
    schemas = {d.name: build(d) for d in sorted(db_root.iterdir()) if (d / f"{d.name}.sqlite").exists()}
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(schemas, ensure_ascii=False), encoding="utf-8")
    return schemas


def fit_schemas(primary: dict[str, str], fallback: dict[str, str], count_tokens, max_tokens: int = 26_000) -> dict[str, str]:
    """Use `primary` (e.g. profiled list_v2) unless a DB's schema is too long for a 32k context; then `fallback`."""
    return {db: (s if count_tokens(s) <= max_tokens or db not in fallback else fallback[db]) for db, s in primary.items()}


def split_tables(schema_text: str) -> dict[str, str]:
    """list/list_v2 schema text -> {table name (unquoted): block}."""
    out = {}
    for block in schema_text.split("\n\n"):
        first = block.split("\n", 1)[0]
        if first.startswith("### Table Name: "):
            out[first[len("### Table Name: "):].strip("`")] = block
    return out


def tables_in_sql(sql: str, tables) -> list[str]:
    """Tables of the schema that an SQL query references (identifier match, quoted or bare, case-insensitive)."""
    low = sql.lower()
    hits = []
    for t in tables:
        tl = t.lower()
        if re.search(r"(?<![\w`\"])" + re.escape(tl) + r"(?![\w`\"])", low) or f"`{tl}`" in low or f'"{tl}"' in low:
            hits.append(t)
    return hits


def prune_schema(schema_text: str, keep_tables) -> str:
    """Keep only the given tables' blocks (order preserved). Falls back to the full schema if nothing matches."""
    blocks = split_tables(schema_text)
    keep = [b for t, b in blocks.items() if t in set(keep_tables)]
    return "\n\n".join(keep) if keep else schema_text
