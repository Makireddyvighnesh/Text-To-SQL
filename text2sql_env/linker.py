"""Schema linking: choose the tables a question needs (recall-first), then prune the schema to them.

Signals (unioned), inspired by Shkapenyuk et al. 2025 (arXiv 2505.19988) and JoyDataAgent's TableRAG:
  1. value hits: question/evidence literals matched against an FTS5 index of every distinct text value
  2. mentions: table/column names (or their descriptive full names) that appear in the question or evidence
  3. description search: BM25 over column names + descriptions
  4. optional LLM table filter (see scripts/link_schema.py)
Then join-path closure over foreign keys, so the kept tables can always be joined.
"""
import collections
import json
import re
import sqlite3
from pathlib import Path

from .execution import connect_ro
from .schema import _read_description_rows

STOP = set("""a an the of in on at to for from by with and or not no is are was were be been being what which who whom whose
how many much list give show name names find tell me please all each every any some that this these those there their
its it as than then more most less least among between per total number average percentage percent ratio count
does do did has have had having into over under about after before during while when where why than also only both
calculate state describe provide identify indicate mention among value values""".split())
_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_\-\.']*")
_QUOTED = re.compile(r"'([^']{1,80})'|\"([^\"]{1,80})\"|`([^`]{1,80})`")


def _norm(s: str) -> str:
    return re.sub(r"[\s_]+", " ", s.lower()).strip()


def _fts_quote(s: str) -> str:
    return '"' + s.replace('"', '""') + '"'


class DBIndex:
    """Per-database FTS5 index of distinct text values and of column descriptions, plus the FK graph."""

    def __init__(self, db_dir: Path, cache_dir: Path, max_values_per_col: int = 20000, max_len: int = 80):
        self.db_id = db_dir.name
        self.path = cache_dir / f"{self.db_id}.fts.sqlite"
        con = connect_ro(db_dir / f"{self.db_id}.sqlite")
        self.tables = [r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()]
        self.columns = {t: [(c[1], (c[2] or "").upper()) for c in con.execute(f'PRAGMA table_info("{t}")')] for t in self.tables}
        self.fk = collections.defaultdict(set)
        for t in self.tables:
            for _, _, ref, *_ in con.execute(f'PRAGMA foreign_key_list("{t}")'):
                ref_t = next((x for x in self.tables if x.lower() == ref.lower()), None)
                if ref_t and ref_t != t:
                    self.fk[t].add(ref_t)
                    self.fk[ref_t].add(t)
        descs = _read_description_rows(db_dir)
        self.col_text = {}
        for t in self.tables:
            for col, _ in self.columns[t]:
                d = descs.get(t.lower(), {}).get(col.lower(), {})
                self.col_text[(t, col)] = " ".join(filter(None, [col, d.get("column_name", ""), d.get("column_description", "")]))
        if not self.path.exists():
            self._build(con, max_values_per_col, max_len)
        con.close()
        self.idx = sqlite3.connect(self.path)

    def _build(self, con, max_values: int, max_len: int):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.unlink(missing_ok=True)
        out = sqlite3.connect(tmp)
        out.execute("CREATE VIRTUAL TABLE vals USING fts5(tbl UNINDEXED, col UNINDEXED, val, tokenize='unicode61')")
        out.execute("CREATE VIRTUAL TABLE cols USING fts5(tbl UNINDEXED, col UNINDEXED, txt, tokenize='porter unicode61')")
        for t in self.tables:
            for col, ctype in self.columns[t]:
                out.execute("INSERT INTO cols VALUES (?,?,?)", (t, col, self.col_text[(t, col)]))
                if any(k in ctype for k in ("INT", "REAL", "FLOAT", "DOUBLE", "NUM", "DEC", "DATE", "TIME", "BLOB")):
                    continue
                try:
                    rows = con.execute(f'SELECT DISTINCT "{col}" FROM "{t}" WHERE typeof("{col}")=\'text\' '
                                       f'AND length("{col}") <= {max_len} LIMIT {max_values}').fetchall()
                except sqlite3.Error:
                    continue
                out.executemany("INSERT INTO vals VALUES (?,?,?)", [(t, col, r[0]) for r in rows if r[0] and r[0].strip()])
        out.commit()
        out.close()
        tmp.replace(self.path)

    # --- signals -----------------------------------------------------------------------------------------
    def value_hits(self, phrases: list[str], limit: int = 50) -> dict[tuple[str, str], str]:
        """(table, column) -> matched value, for phrases that equal a stored value (case-insensitive)."""
        hits = {}
        for ph in phrases:
            ph = ph.strip()
            if len(ph) < 2:
                continue
            try:
                rows = self.idx.execute("SELECT tbl, col, val FROM vals WHERE vals MATCH ? LIMIT ?",
                                        (f"val:{_fts_quote(ph)}", limit)).fetchall()
            except sqlite3.Error:
                continue
            for t, c, v in rows:
                if _norm(v) == _norm(ph) or (len(ph) >= 6 and _norm(ph) in _norm(v) and len(v) <= 2 * len(ph)):
                    hits.setdefault((t, c), v)
        return hits

    def mention_hits(self, text: str) -> set[str]:
        """Tables whose name, or one of whose column names/full names, appears in the text."""
        nt = " " + _norm(text) + " "
        found = set()
        for t in self.tables:
            if f" {_norm(t)} " in nt:
                found.add(t)
            for col, _ in self.columns[t]:
                n = _norm(col)
                if len(n) >= 4 and f" {n} " in nt:
                    found.add(t)
        return found

    def bm25_tables(self, keywords: list[str], k: int = 8) -> list[str]:
        if not keywords:
            return []
        q = " OR ".join(_fts_quote(w) for w in keywords[:30])
        try:
            rows = self.idx.execute("SELECT tbl FROM cols WHERE cols MATCH ? ORDER BY bm25(cols) LIMIT ?", (q, k)).fetchall()
        except sqlite3.Error:
            return []
        return [r[0] for r in rows]

    def closure(self, keep: set[str]) -> set[str]:
        """Add tables on shortest FK paths between kept tables so they stay joinable."""
        keep = set(keep)
        if len(keep) < 2:
            return keep
        base = list(keep)
        for i, a in enumerate(base):
            for b in base[i + 1:]:
                prev, frontier, seen = {}, [a], {a}
                while frontier and b not in seen:
                    nxt = []
                    for u in frontier:
                        for v in self.fk[u]:
                            if v not in seen:
                                seen.add(v)
                                prev[v] = u
                                nxt.append(v)
                    frontier = nxt
                if b in seen:
                    x = b
                    while x != a:
                        keep.add(x)
                        x = prev[x]
        return keep


def extract_phrases(question: str, evidence: str) -> tuple[list[str], list[str]]:
    """Literal candidates (for value lookup) and keywords (for BM25)."""
    text = f"{question} {evidence or ''}"
    quoted = [next(g for g in m if g) for m in _QUOTED.findall(text)]
    toks = _TOKEN.findall(question)
    words = [w.strip(".'") for w in toks]
    keywords = [w for w in dict.fromkeys(w.lower() for w in words) if w not in STOP and len(w) > 1]
    grams = []
    for n in (4, 3, 2, 1):
        for i in range(len(words) - n + 1):
            g = words[i:i + n]
            if all(w.lower() in STOP for w in g) or g[0].lower() in STOP or g[-1].lower() in STOP:
                continue
            if n == 1 and not (g[0][:1].isupper() or any(ch.isdigit() for ch in g[0]) or len(g[0]) >= 5):
                continue
            grams.append(" ".join(g))
    return list(dict.fromkeys(quoted + grams)), keywords


class SchemaLinker:
    def __init__(self, db_root: Path, cache_dir: Path, keep_all_below: int = 5, bm25_k: int = 6):
        self.db_root, self.cache_dir = Path(db_root), Path(cache_dir)
        self.keep_all_below, self.bm25_k = keep_all_below, bm25_k
        self._idx = {}

    def index(self, db_id: str) -> DBIndex:
        if db_id not in self._idx:
            self._idx[db_id] = DBIndex(self.db_root / db_id, self.cache_dir)
        return self._idx[db_id]

    def link(self, db_id: str, question: str, evidence: str, extra_tables=()) -> dict:
        ix = self.index(db_id)
        if len(ix.tables) < self.keep_all_below:
            return {"tables": list(ix.tables), "reason": "small_db", "values": {}}
        phrases, keywords = extract_phrases(question, evidence)
        vals = ix.value_hits(phrases)
        sig = {
            "value": {t for t, _ in vals},
            "mention": ix.mention_hits(f"{question} {evidence or ''}"),
            "bm25": set(ix.bm25_tables(keywords, self.bm25_k)),
            "llm": {t for t in extra_tables if t in ix.tables},
        }
        keep = set().union(*sig.values())
        if not keep:
            return {"tables": list(ix.tables), "reason": "no_signal", "values": {}}
        keep = ix.closure(keep)
        return {"tables": [t for t in ix.tables if t in keep], "signals": {k: sorted(v) for k, v in sig.items()},
                "values": {f"{t}.{c}": v for (t, c), v in vals.items()}}
