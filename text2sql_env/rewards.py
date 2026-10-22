"""Execution-based rewards for text-to-SQL RL."""
import itertools
from dataclasses import dataclass

from .execution import results_match


def relaxed_match(pred_rows, gold_rows, max_cols: int = 8, max_rows: int = 5000) -> bool:
    """BIRD EX, plus: ignore column order, and accept a result whose columns are a superset/subset of gold's
    with the same rows (e.g. an extra name column, or a missing helper column in the label)."""
    if results_match(pred_rows, gold_rows):
        return True
    if not pred_rows or not gold_rows or len(pred_rows) > max_rows or len(gold_rows) > max_rows:
        return False
    pw, gw = len(pred_rows[0]), len(gold_rows[0])
    if pw > max_cols or gw > max_cols:
        return False
    small, big = (pred_rows, gold_rows) if pw <= gw else (gold_rows, pred_rows)
    target = {tuple(r) for r in small}
    w = len(small[0])
    for cols in itertools.permutations(range(len(big[0])), w):
        if {tuple(r[i] for i in cols) for r in big} == target:
            return True
    return False


@dataclass(frozen=True)
class RewardConfig:
    relaxed_columns: bool = True  # count column superset/subset/order matches as correct
    format_coef: float = 0.1  # penalty for no ```sql block
    exec_error_penalty: float = 0.0  # extra penalty when the SQL fails to run
    overlong_start: int = 1536  # DAPO-style soft overlong penalty starts here (tokens)
    overlong_penalty: float = 0.5  # penalty reached at max_tokens


def overlong_penalty(n_tokens: int, max_tokens: int, cfg: RewardConfig) -> float:
    if n_tokens <= cfg.overlong_start or max_tokens <= cfg.overlong_start:
        return 0.0
    frac = min(1.0, (n_tokens - cfg.overlong_start) / (max_tokens - cfg.overlong_start))
    return cfg.overlong_penalty * frac
