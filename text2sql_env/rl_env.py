"""BIRD text-to-SQL environment for tinker_cookbook RL (single turn: question -> SQL -> execution reward).

Data comes from scripts/prepare_rl_data.py: data/rl/{train,holdout}.jsonl plus gold results in data/rl/gold.pkl.
"""
import asyncio
import json
import pickle
import random
from collections.abc import Sequence
from functools import partial
from pathlib import Path

import chz
import tinker
from tinker_cookbook import renderers
from tinker_cookbook.rl.problem_env import ProblemEnv, ProblemGroupBuilder
from tinker_cookbook.rl.types import Action, ActionExtra, EnvGroupBuilder, RLDataset, RLDatasetBuilder, StepResult
from tinker_cookbook.tokenizer_utils import get_tokenizer
from tinker_cookbook.utils import logtree

from .execution import execute, results_match
from .prompts import PROMPTS, extract_sql, user_prompt_md
from .rewards import RewardConfig, overlong_penalty, relaxed_match
from .schema import prune_schema

ROOT = Path(__file__).resolve().parent.parent


class BirdSQLEnv(ProblemEnv):
    def __init__(self, renderer: renderers.Renderer, item: dict, schema: str, system_prompt: str,
                 gold_rows, db_path: str, max_tokens: int, reward_cfg: RewardConfig, sql_timeout: float = 15.0):
        super().__init__(renderer, convo_prefix=[{"role": "system", "content": system_prompt}],
                         format_coef=reward_cfg.format_coef)
        self.item, self.schema, self.gold_rows, self.db_path = item, schema, gold_rows, db_path
        self.max_tokens, self.cfg, self.sql_timeout = max_tokens, reward_cfg, sql_timeout

    def get_question(self) -> str:
        return user_prompt_md(self.schema, self.item["question"], self.item["evidence"])

    def check_format(self, sample_str: str) -> bool:
        return "```" in sample_str and bool(extract_sql(sample_str))

    def check_answer(self, sample_str: str) -> bool:  # sync path, unused by step() below
        rows, _ = execute(self.db_path, extract_sql(sample_str), timeout_s=self.sql_timeout)
        return results_match(rows, self.gold_rows)

    def get_reference_answer(self) -> str:
        return self.item["SQL"]

    async def step(self, action: Action, *, extra: ActionExtra | None = None) -> StepResult:
        message, termination = self.renderer.parse_response(action)
        content = renderers.get_text_content(message)
        fmt = float(termination.is_stop_sequence and self.check_format(content))
        sql = extract_sql(content) if fmt else ""
        # SQLite releases the GIL, so threads keep the event loop free while queries run
        if sql:
            rows, err = await asyncio.to_thread(execute, self.db_path, sql, self.sql_timeout)
        else:
            rows, err = None, "no sql"
        strict = float(results_match(rows, self.gold_rows))
        relaxed = float(strict or (self.cfg.relaxed_columns and relaxed_match(rows, self.gold_rows)))
        correct = relaxed if self.cfg.relaxed_columns else strict
        long_pen = overlong_penalty(len(action), self.max_tokens, self.cfg)
        err_pen = self.cfg.exec_error_penalty if (sql and err) else 0.0
        reward = correct + self.format_coef * (fmt - 1) - err_pen - long_pen
        with logtree.scope_header("Reward"):
            logtree.table_from_dict({"qid": self.item["qid"], "db": self.item["db_id"], "pred_sql": sql[:400],
                                     "gold_sql": self.item["SQL"][:400], "error": err or "", "strict": strict,
                                     "relaxed": relaxed, "reward": f"{reward:.3f}"}, caption="SQL reward")
        return StepResult(
            reward=reward, episode_done=True, next_observation=tinker.ModelInput.empty(),
            next_stop_condition=self.stop_condition,
            metrics={"format": fmt, "correct_strict": strict, "correct_relaxed": relaxed,
                     "exec_error": float(bool(sql and err)), "output_tokens": float(len(action)),
                     "overlong_penalty": long_pen, f"src/{self.item.get('label_source', 'gold').split('+')[0]}": correct},
        )


class BirdSQLDataset(RLDataset):
    def __init__(self, items: list[dict], batch_size: int, group_size: int, env_factory, seed: int, n_epochs: int = 1):
        self.items, self.batch_size, self.group_size = items, batch_size, group_size
        self.env_factory = env_factory
        self.order = []
        rng = random.Random(seed)
        for _ in range(n_epochs):
            idx = list(range(len(items)))
            rng.shuffle(idx)
            self.order.extend(idx)

    def get_batch(self, index: int) -> Sequence[EnvGroupBuilder]:
        rows = self.order[index * self.batch_size : (index + 1) * self.batch_size]
        return [ProblemGroupBuilder(env_thunk=partial(self.env_factory, self.items[i]), num_envs=self.group_size,
                                    dataset_name="bird") for i in rows]

    def __len__(self) -> int:
        return len(self.order) // self.batch_size


@chz.chz
class BirdSQLDatasetBuilder(RLDatasetBuilder):
    batch_size: int
    group_size: int
    model_name_for_tokenizer: str
    renderer_name: str
    max_tokens: int
    data_dir: str = str(ROOT / "data" / "rl")
    schema_style: str = "list_v2"
    prompt: str = "cot"
    seed: int = 0
    n_epochs: int = 1
    holdout_n: int = 200
    sources: str = "all"  # "all" or "gold" (only original BIRD labels, for the label-cleaning ablation)
    relaxed_columns: bool = True
    format_coef: float = 0.1
    exec_error_penalty: float = 0.0
    overlong_start: int = 1536
    overlong_penalty: float = 0.5
    sql_timeout: float = 15.0
    # per-question table selection from scripts/link_schema.py (qid -> tables); None = full schema
    link_file: str | None = None

    async def __call__(self) -> tuple[RLDataset, RLDataset | None]:
        data_dir = Path(self.data_dir)
        meta = json.loads((data_dir / "meta.json").read_text(encoding="utf-8"))
        schemas = json.loads(Path(meta["schemas"][self.schema_style]).read_text(encoding="utf-8"))
        gold = pickle.loads((data_dir / "gold.pkl").read_bytes())
        db_root = Path(meta["db_root"])
        renderer = renderers.get_renderer(self.renderer_name, get_tokenizer(self.model_name_for_tokenizer),
                                          model_name=self.model_name_for_tokenizer)
        cfg = RewardConfig(relaxed_columns=self.relaxed_columns, format_coef=self.format_coef,
                           exec_error_penalty=self.exec_error_penalty, overlong_start=self.overlong_start,
                           overlong_penalty=self.overlong_penalty)
        system = PROMPTS[self.prompt]
        links = json.loads(Path(self.link_file).read_text(encoding="utf-8")) if self.link_file else {}

        def schema_of(item: dict) -> str:
            keep = links.get(str(item["qid"]))
            return prune_schema(schemas[item["db_id"]], keep) if keep else schemas[item["db_id"]]

        def make_env(item: dict) -> BirdSQLEnv:
            return BirdSQLEnv(renderer, item, schema_of(item), system, gold[item["qid"]],
                              str(db_root / item["db_id"] / f"{item['db_id']}.sqlite"), self.max_tokens, cfg,
                              self.sql_timeout)

        def load(name):
            items = [json.loads(line) for line in (data_dir / name).read_text(encoding="utf-8").splitlines()]
            return [d for d in items if d["db_id"] in schemas]

        train = load("train.jsonl")
        if self.sources == "gold":
            train = [d for d in train if d["label_source"] in ("gold", "gold_judged")]
        holdout = load("holdout.jsonl")[: self.holdout_n]
        train_ds = BirdSQLDataset(train, self.batch_size, self.group_size, make_env, self.seed, self.n_epochs)
        test_ds = BirdSQLDataset(holdout, len(holdout), 1, make_env, seed=0) if holdout else None
        return train_ds, test_ds
