"""GRPO-family RL on cleaned BIRD train with Tinker (tinker_cookbook.rl.train).

Prepare data once:  .venv/Scripts/python -u scripts/prepare_rl_data.py
Smoke test:         .venv/Scripts/python -u scripts/train_rl.py groups_per_batch=4 group_size=4 max_steps=2 eval_every=0 save_every=0 run_name=smoke behavior_if_log_dir_exists=delete
Pilot (Dr. GRPO):   .venv/Scripts/python -u scripts/train_rl.py max_steps=50 run_name=pilot-drgrpo
Resume after a crash: run the exact same command again (resume is the default; checkpoints every 5 steps).
Monitor:            .venv/Scripts/python scripts/monitor_rl.py runs/rl/pilot-drgrpo

Defaults are the Dr. GRPO baseline from docs/rl_plan.md: Tinker's importance_sampling loss (token-sum, on-policy),
advantages centered by the group mean with no std normalization, no KL. Ablations are flags:
  std-normalised GRPO is not a flag (needs a custom advantage); dynamic sampling: remove_constant_reward_groups=True
  DAPO clip-higher: loss_fn=ppo loss_fn_config='{"clip_low_threshold":0.8,"clip_high_threshold":1.28}' num_substeps=2
  CISPO: loss_fn=cispo num_substeps=2;  GSPO: loss_fn=gspo
  label-cleaning ablation: sources=gold;  thinking on: renderer_name=qwen3
"""
import asyncio
import sys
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
    link_file: str | None = None  # e.g. data/link/train_links_llm.json (schema linking)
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
    # RL LR: cookbook RL recipes use 1e-5..4e-5 for LoRA. (hyperparam_utils.get_lr is the SFT LR, ~10x higher.)
    learning_rate: float = 4e-5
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
    save_every: int = 10
    rolling_save_every: int = 5  # extra resumable checkpoints so a crash loses at most this many steps
    log_path: str | None = None
    run_name: str | None = None
    wandb_project: str | None = None
    # Resumable by default: re-running the same command (same run_name) continues from the last checkpoint,
    # including optimizer state and the position in the (seeded) data order. Use "delete" to start over.
    behavior_if_log_dir_exists: str = "resume"


async def cli_main(cfg: CLIConfig):
    from tinker_cookbook import cli_utils
    from tinker_cookbook.rl.train import Config, main

    lr = cfg.learning_rate
    # stable name (no timestamp) so re-running the same command resumes the same run
    name = cfg.run_name or (f"bird-{cfg.model_name.split('/')[-1]}-{cfg.loss_fn}-g{cfg.group_size}b{cfg.groups_per_batch}"
                            f"-lr{lr:.0e}-{cfg.sources}-seed{cfg.seed}")
    log_path = cfg.log_path or str(ROOT / "runs" / "rl" / name)
    builder = BirdSQLDatasetBuilder(
        batch_size=cfg.groups_per_batch, group_size=cfg.group_size, model_name_for_tokenizer=cfg.model_name,
        renderer_name=cfg.renderer_name, max_tokens=cfg.max_tokens, schema_style=cfg.schema_style, prompt=cfg.prompt,
        seed=cfg.seed, n_epochs=cfg.n_epochs, holdout_n=cfg.holdout_n, sources=cfg.sources, link_file=cfg.link_file,
        relaxed_columns=cfg.relaxed_columns, format_coef=cfg.format_coef, exec_error_penalty=cfg.exec_error_penalty,
        overlong_start=cfg.overlong_start, overlong_penalty=cfg.overlong_penalty, sql_timeout=cfg.sql_timeout,
    )
    config = Config(
        learning_rate=lr, dataset_builder=builder, model_name=cfg.model_name, recipe_name="bird_text2sql",
        renderer_name=cfg.renderer_name, lora_rank=cfg.lora_rank, max_tokens=cfg.max_tokens,
        temperature=cfg.temperature, log_path=log_path, wandb_project=cfg.wandb_project, wandb_name=name,
        load_checkpoint_path=cfg.load_checkpoint_path, kl_penalty_coef=cfg.kl_penalty_coef,
        num_substeps=cfg.num_substeps, eval_every=cfg.eval_every, save_every=cfg.save_every,
        rolling_save_every=cfg.rolling_save_every,
        loss_fn=cfg.loss_fn, loss_fn_config=cfg.loss_fn_config,
        remove_constant_reward_groups=cfg.remove_constant_reward_groups, max_steps=cfg.max_steps,
    )
    last = Path(log_path) / "checkpoints.jsonl"
    print(f"run {name}: lr={lr:.2e}, log_path={log_path}, "
          f"{'resuming from last checkpoint' if last.exists() and cfg.behavior_if_log_dir_exists == 'resume' else 'fresh start'}",
          flush=True)
    cli_utils.check_log_dir(log_path, behavior_if_exists=cfg.behavior_if_log_dir_exists)
    await main(config)


if __name__ == "__main__":
    # The cookbook writes HTML rollout traces with the platform default encoding; on Windows (cp1252) a single
    # non-Latin character in a model answer crashes training. Re-run under Python's UTF-8 mode if needed.
    if not sys.flags.utf8_mode:
        import subprocess

        sys.exit(subprocess.call([sys.executable, "-X", "utf8", *sys.argv]))
    load_dotenv()
    asyncio.run(cli_main(chz.entrypoint(CLIConfig)))
