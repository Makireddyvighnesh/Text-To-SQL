"""GRPO-family RL on cleaned BIRD train with Tinker (tinker_cookbook.rl.train).

Prepare data once:  .venv/Scripts/python -u scripts/prepare_rl_data.py
Smoke test:         .venv/Scripts/python -u scripts/train_rl.py groups_per_batch=4 group_size=4 max_steps=2 eval_every=0 save_every=0
Pilot (Dr. GRPO):   .venv/Scripts/python -u scripts/train_rl.py max_steps=50

Defaults are the Dr. GRPO baseline from docs/rl_plan.md: Tinker's importance_sampling loss (token-sum, on-policy),
advantages centered by the group mean with no std normalization, no KL. Ablations are flags:
  std-normalised GRPO is not a flag (needs a custom advantage); dynamic sampling: remove_constant_reward_groups=True
  DAPO clip-higher: loss_fn=ppo loss_fn_config='{"clip_low_threshold":0.8,"clip_high_threshold":1.28}' num_substeps=2
  CISPO: loss_fn=cispo num_substeps=2;  GSPO: loss_fn=gspo
  label-cleaning ablation: sources=gold;  thinking on: renderer_name=qwen3
"""
import asyncio
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import chz

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from text2sql_env.rl_env import BirdSQLDatasetBuilder  # noqa: E402
from text2sql_env.secrets import load_dotenv  # noqa: E402


@chz.chz
class CLIConfig:
    # model
    model_name: str = "Qwen/Qwen3-8B"
    renderer_name: str = "qwen3_disable_thinking"
    lora_rank: int = 32
    load_checkpoint_path: str | None = None
    # data / env
    schema_style: str = "list_v2"
    prompt: str = "cot"
    sources: str = "all"
    holdout_n: int = 200
    n_epochs: int = 1
    seed: int = 0
    # reward
    relaxed_columns: bool = True
    format_coef: float = 0.1
    exec_error_penalty: float = 0.0
    overlong_start: int = 1536
    overlong_penalty: float = 0.5
    sql_timeout: float = 15.0
    # optimisation (Dr. GRPO defaults)
    group_size: int = 8
    groups_per_batch: int = 32
    learning_rate: float | None = None  # None -> tinker_cookbook.hyperparam_utils.get_lr(model)
    max_tokens: int = 2048
    temperature: float = 1.0
    loss_fn: str = "importance_sampling"
    loss_fn_config: dict[str, Any] | None = None
    num_substeps: int = 1
    kl_penalty_coef: float = 0.0
    remove_constant_reward_groups: bool = False
    max_steps: int | None = None
    # logging / checkpoints
    eval_every: int = 10
    save_every: int = 25
    log_path: str | None = None
    run_name: str | None = None
    wandb_project: str | None = None
    behavior_if_log_dir_exists: str = "ask"


async def cli_main(cfg: CLIConfig):
    from tinker_cookbook import cli_utils
    from tinker_cookbook.hyperparam_utils import get_lr
    from tinker_cookbook.rl.train import Config, main

    lr = cfg.learning_rate if cfg.learning_rate is not None else get_lr(cfg.model_name)
    name = cfg.run_name or (f"bird-{cfg.model_name.split('/')[-1]}-{cfg.loss_fn}-g{cfg.group_size}b{cfg.groups_per_batch}"
                            f"-lr{lr:.0e}-{cfg.sources}-{datetime.now():%Y%m%d-%H%M}")
    log_path = cfg.log_path or str(ROOT / "runs" / "rl" / name)
    builder = BirdSQLDatasetBuilder(
        batch_size=cfg.groups_per_batch, group_size=cfg.group_size, model_name_for_tokenizer=cfg.model_name,
        renderer_name=cfg.renderer_name, max_tokens=cfg.max_tokens, schema_style=cfg.schema_style, prompt=cfg.prompt,
        seed=cfg.seed, n_epochs=cfg.n_epochs, holdout_n=cfg.holdout_n, sources=cfg.sources,
        relaxed_columns=cfg.relaxed_columns, format_coef=cfg.format_coef, exec_error_penalty=cfg.exec_error_penalty,
        overlong_start=cfg.overlong_start, overlong_penalty=cfg.overlong_penalty, sql_timeout=cfg.sql_timeout,
    )
    config = Config(
        learning_rate=lr, dataset_builder=builder, model_name=cfg.model_name, recipe_name="bird_text2sql",
        renderer_name=cfg.renderer_name, lora_rank=cfg.lora_rank, max_tokens=cfg.max_tokens,
        temperature=cfg.temperature, log_path=log_path, wandb_project=cfg.wandb_project, wandb_name=name,
        load_checkpoint_path=cfg.load_checkpoint_path, kl_penalty_coef=cfg.kl_penalty_coef,
        num_substeps=cfg.num_substeps, eval_every=cfg.eval_every, save_every=cfg.save_every,
        loss_fn=cfg.loss_fn, loss_fn_config=cfg.loss_fn_config,
        remove_constant_reward_groups=cfg.remove_constant_reward_groups, max_steps=cfg.max_steps,
    )
    print(f"run {name}: lr={lr:.2e}, log_path={log_path}", flush=True)
    cli_utils.check_log_dir(log_path, behavior_if_exists=cfg.behavior_if_log_dir_exists)
    await main(config)


if __name__ == "__main__":
    load_dotenv()
    asyncio.run(cli_main(chz.entrypoint(CLIConfig)))
