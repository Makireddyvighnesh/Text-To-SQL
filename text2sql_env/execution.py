"""Read-only, time-limited SQLite execution and BIRD execution-accuracy scoring."""
import sqlite3
import time
from pathlib import Path


class SQLTimeout(Exception):
    pass


def connect_ro(db_path: str | Path) -> sqlite3.Connection:
    con = sqlite3.connect(Path(db_path).resolve().as_uri() + "?mode=ro", uri=True, check_same_thread=False)
    # read-only tuning: memory-map the file and keep a larger page cache; temp B-trees (ORDER BY/DISTINCT) in RAM
    con.execute("PRAGMA mmap_size=2147483648")
    con.execute("PRAGMA cache_size=-65536")
    con.execute("PRAGMA temp_store=MEMORY")
    return con


def execute(db_path: str | Path, sql: str, timeout_s: float = 30.0, max_rows: int = 1_000_000):
    """Run sql read-only. Returns (rows, error). error is None on success."""
    con = connect_ro(db_path)
    deadline = time.monotonic() + timeout_s
    con.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 10_000)
    try:
        cur = con.execute(sql)
        rows = cur.fetchmany(max_rows + 1)
        if len(rows) > max_rows:
            return None, f"too many rows (> {max_rows})"
        return rows, None
    except sqlite3.OperationalError as e:
        if time.monotonic() > deadline:
            return None, f"timeout after {timeout_s}s"
        return None, f"{type(e).__name__}: {e}"
    except Exception as e:  # noqa: BLE001 - any failure of model SQL is a zero reward
        return None, f"{type(e).__name__}: {e}"
    finally:
        con.close()


def results_match(pred_rows, gold_rows) -> bool:
    """BIRD official EX: set(pred) == set(gold)."""
    if pred_rows is None or gold_rows is None:
        return False
    return set(pred_rows) == set(gold_rows)
