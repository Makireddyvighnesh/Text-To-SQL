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


def load_schemas(db_root: Path, cache_path: Path) -> dict[str, str]:
    if cache_path.exists():
        return json.loads(cache_path.read_text(encoding="utf-8"))
    schemas = {d.name: build_schema(d) for d in sorted(db_root.iterdir()) if (d / f"{d.name}.sqlite").exists()}
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(schemas, ensure_ascii=False), encoding="utf-8")
    return schemas
