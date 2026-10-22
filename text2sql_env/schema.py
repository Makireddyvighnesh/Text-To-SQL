"""Build a compact schema description (DDL + column notes + example values) for prompts."""
import csv
import io
import json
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
    """style: "ddl" (CREATE TABLE + comment notes) or "list" (Table Name: / * col (type): ...)."""
    if cache_path.exists():
        return json.loads(cache_path.read_text(encoding="utf-8"))
    build = build_schema_list if style == "list" else build_schema
    schemas = {d.name: build(d) for d in sorted(db_root.iterdir()) if (d / f"{d.name}.sqlite").exists()}
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(schemas, ensure_ascii=False), encoding="utf-8")
    return schemas
