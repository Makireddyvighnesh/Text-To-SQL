# TextToSQL_RL_ENV

A reinforcement-learning environment and experiment log for text-to-SQL on the [BIRD benchmark](https://bird-bench.github.io/), using models hosted on [Tinker](https://thinkingmachines.ai/tinker/).

The repo contains:
- `text2sql_env/`: SQLite execution sandbox, BIRD EX scoring, schema renderers, prompts, schema linker, RL environment and reward.
- `scripts/`: evaluation, label cleaning, RL training, monitoring and analysis scripts.
- `labels/`: the cleaned BIRD train set.
- `docs/`: prompts, failure analysis, manual label reviews, RL plan and example rollouts.
- [PROGRESS.md](PROGRESS.md): the full, dated log of every experiment.

## Results on BIRD dev

All numbers are execution accuracy (EX) on the full BIRD dev set (1,534 questions). Dev was never used for tuning: prompt and method choices were made on train samples, and each row was run on dev once. "Oracle" rows count a question as solved if any sample is right, so they are upper bounds, not real scores.

### Best result per approach

| Model (Tinker) | Method | Dev EX |
|---|---|---|
| Qwen3.5-4B, thinking off | direct SQL, greedy | 46.48 |
| Qwen3.5-4B, thinking off | 7-step chain-of-thought (CoT), greedy | 53.98 |
| Qwen3-8B, thinking off | CoT + profiled schema (schema v2), greedy | 54.82 |
| Qwen3-8B, thinking off | CoT + schema v2, self-consistency over 8 samples | 61.54 |
| Qwen3-8B + RL (1 epoch Dr. GRPO, 227 steps) | CoT + schema v2, greedy | 59.84 |
| Qwen3-8B + RL | CoT + schema v2 + execution-feedback fixer | 60.69 |
| Inkling-2-Mini (thinking effort 0.9) | CoT + schema v2, greedy | 56.06 |
| Inkling-2-Mini | CoT + schema v2, T=0.6, pass@1 / pass@4 (oracle) | 58.60 / 65.91 |
| DeepSeek V4.1 Flash, thinking on (reference) | CoT + schema v2, greedy | 66.49 |
| Qwen3.6-35B-A3B, thinking off | CoT + schema v2 + fixer | 67.14 |
| Qwen3.6-35B-A3B | 5 schema views with LLM-written column descriptions, majority vote | 68.06 |
| **Qwen3.8-27B, thinking off** | **CoT + schema v2 + fixer** | **69.36** |
| Qwen3.8-27B | pass@8, T=0.7 (oracle) | 75.49 |

The BIRD leaderboard top is about 77%, with much larger models and multi-candidate pipelines.

## Experiments

### 1. Baselines and prompting
- **Direct SQL vs CoT** (Qwen3.5-4B): a 7-step plain-text CoT prompt (understand, intent, relevant schema, plan, draft, re-check, final SQL) raised dev EX from 46.48 to 53.98 (+7.5) and cut non-executing SQL from 196 to 121.
- **GEPA prompt optimization**: tuned on 150 train questions with Qwen3.5-397B as the reflector. Validation went from 54.7 to 59.3, but dev stayed at 53.98, so the prompt overfit the small validation set.
- **Prompts from papers** (Qwen3-8B, 1,000 fresh train questions): CHASE-SQL divide-and-conquer and query-plan CoT, DIN-SQL, E-SQL, DAIL-SQL few-shot and a structured table/join/duplicates prompt all scored lower than our CoT prompt. The only clear win was an **execution-feedback fixer** (one repair call for SQL that errors or returns nothing): +2.5 on train, +2.9 on dev for the base model and +1.1 for the RL model.

### 2. Cleaning the BIRD train labels
- 393 questions excluded for broken schema or gold SQL, including the whole `retail_world` database (88% of its gold queries reference tables or columns that don't exist).
- DeepSeek V4.1 Flash solved every question 4 times. Where it disagreed with gold, DeepSeek and then GLM-5.3-Flash judged blind with execution results. A label changed only if both judges agreed and the execution checks passed.
- Result: **7,488 clean questions** (`labels/train_clean.json`) and 1,547 set aside for review. 1,713 SQL labels and 394 evidence hints were corrected.
- 100 hand-reviewed labels: 88 correct, 7 ambiguous, 5 wrong (4 fixed). Total cost about $175.
- **Compared with BIRD-Platinum** (2,463 expert-audited train questions): our pipeline caught 82% of the labels the experts found wrong, 81% of what we changed or dropped was also wrong per the experts, and 72% of our relabels give the same result as their corrected SQL.
- A v2 label pipeline (two model families, DeepSeek V4.1 Flash and Inkling-2-Small, with audits of every question) is designed in `docs/label_pipeline_v2.md` and was piloted on 100 calibration questions.

### 3. Failure analysis and schema v2
- Qwen3-8B failures on 1,000 train questions, grouped by type (`docs/failure_analysis/`): identifier quoting or SQL that won't run 19%, value/format mismatch 13%, wrong table/column 13%, output shape 11%, joins 10%. About 17% involved a questionable gold label.
- **Schema v2** (after Shkapenyuk et al. 2025, arXiv 2505.19988): every identifier quoted as SQL needs it, join paths spelled out, exact value lists for low-cardinality columns, numbers-stored-as-text flags, date formats, null rates and ranges. +4.2 EX on train and +1.7 on dev. Extra SQL rules in the prompt didn't help and were dropped.
- **Schema views**: LLM-written short and long column descriptions are as good as the hand-built metadata. Voting across 5 schema views gave 68.06 with Qwen3.6-35B-A3B, about +1 over the best single view.

### 4. Schema linking
- `text2sql_env/linker.py`: full-text index of stored values and column names, name mentions, BM25 and an optional LLM table filter, joined over the foreign-key graph.
- Table recall 99.4% on train and 98.6% on dev, while cutting schema size by about 38% on train.
- The oracle (gold tables only) gives +2.9 on train. The real linker gave +2.1 on train and no change on dev, so linking is mainly a cost saving for RL training.

### 5. Reinforcement learning (Qwen3-8B, Dr. GRPO)
- Environment: `text2sql_env/rl_env.py` (single turn, CoT + schema v2, SQL executed with a timeout). Reward: correct result (column order, superset and subset accepted), a small format penalty and a soft overlong penalty (`text2sql_env/rewards.py`).
- Training: 32 questions x 8 rollouts per step, LR 4e-5, LoRA rank 32, no KL. Steps 1 to 50 used the full schema; steps 51 to 227 used linked schemas and dropped groups where every rollout got the same reward. Runs resume from checkpoints after network drops.
- **Dev: 55.80 to 59.84 after one epoch** (+4.0; challenging 35.9 to 42.8). Non-executing SQL fell from 168 to 40 (-76%). With the fixer: 60.69.
- Self-consistency on the RL model: single-sample accuracy went up 5 points, but voting over 8 samples stayed about the same (61.5 vs 61.2). RL mostly moved the voting gain into one answer, so further gains need questions the model never solves today.
- Cost about $73 for the epoch. A live dashboard (`scripts/dashboard.py`) shows reward, holdout accuracy, cost, entropy and KL.

### 6. Larger and newer models
- **Qwen3.6-35B-A3B**: 65.06 greedy, 67.14 with the fixer, pass@8 75.62.
- **Qwen3.8-27B**: 67.73 greedy, **69.36 with the fixer** (best single answer so far), pass@8 75.49, and 58.6 on challenging questions.
- **DeepSeek V4.1 Flash** (reference): 66.49.
- **Inkling-2-Mini** (26B-A5B MoE, thinking effort 0.9): 56.06 greedy. 137 answers hit the 16k-token cap because greedy decoding falls into repetition loops. At T=0.6 with 4 rollouts per question: **pass@1 58.60, pass@4 65.91**, and only 2.9% of samples hit the cap. It stays well below Qwen3.8-27B and Qwen3.6-35B-A3B.

### Key findings
1. Chain-of-thought beats direct SQL by about 7.5 points for small models, and longer CoT beats the shorter or more structured prompts from papers.
2. Showing the model what the data looks like (profiling) helps more than adding instructions.
3. Execution feedback (one repair round) is the most reliable add-on.
4. BIRD train labels are noisy. Two-model blind judging with execution checks finds most of what experts find.
5. RL on a cleaned train set gives +4 EX on an 8B model, mostly by removing SQL that doesn't run. Prompt search on small validation sets overfits.
6. Greedy runs on Tinker are not bit-for-bit deterministic, so differences of about 1 point between single runs are noise.

## Data

`data/` is tracked in git **except** the SQLite databases, zips, pickled gold-result caches (`*.pkl`), the value search indexes in `data/cache/value_index/` and `data/external/` (BIRD-Platinum). The cleaned labels, schema caches and schema-linker output (`data/link/`) are included. The RL run's Tinker checkpoint paths are in `runs/rl/pilot-drgrpo/checkpoints.jsonl`. After cloning, download the databases from BIRD (unzip train into `data/train/train_databases/`); the `.pkl` gold-result caches and value indexes are regenerated by the scripts that build them (`eval_dev.py` writes `data/cache/dev_gold.pkl`, `compare_prompts.py` writes `data/cache/gold_by_sql.pkl`, `prepare_rl_data.py` writes `data/rl/gold.pkl`, `link_schema.py` builds the value indexes).

| Split | Source | Size |
|---|---|---|
| dev (dev_20240627) | https://bird-bench.oss-cn-beijing.aliyuncs.com/dev.zip | 330 MB zip, 1.4 GB of DBs |
| train | https://bird-bench.oss-cn-beijing.aliyuncs.com/train.zip | 8.5 GB zip, 31 GB of DBs |

Re-create the dev databases:

```bash
cd data
curl -L -o dev.zip https://bird-bench.oss-cn-beijing.aliyuncs.com/dev.zip
unzip dev.zip && cd dev_20240627 && unzip dev_databases.zip
python -I ../../scripts/verify_bird_dev.py .
```

Dev set: 1,534 questions with `question`, `evidence`, gold `SQL`, `db_id` and `difficulty`; 11 databases. Train: 9,428 questions over 69 databases.

## Python environment

Use the project venv, not the global Python:

```bash
python -m venv .venv
git clone --depth 1 https://github.com/thinking-machines-lab/tinker-cookbook.git third_party/tinker-cookbook
.venv/Scripts/python -m pip install tinker -e third_party/tinker-cookbook gepa
```

Put `TINKER_API_KEY=...` in `.env` (see `.env.example`). Run scripts as `.venv/Scripts/python scripts/<script>.py`. Inkling models need the `tml_v0` renderer, whose dependency only ships Linux/macOS wheels, so they run in WSL (`scripts/run_inkling.sh`).

## Reproduce

```bash
# Greedy dev eval
.venv/Scripts/python scripts/eval_dev.py --model Qwen/Qwen3-8B --renderer qwen3_disable_thinking --prompt cot --schema-style list_v2 --max-tokens 4096
# Compare prompt/schema variants on a train sample (add +fix for the fixer)
.venv/Scripts/python scripts/compare_prompts.py --split train --seed 1 --variants cot:list_v2 cot+fix:list_v2
# Self-consistency
.venv/Scripts/python scripts/eval_self_consistency.py --k 8 --temperature 0.7
# RL training (Dr. GRPO)
.venv/Scripts/python scripts/train_rl.py max_steps=227 run_name=pilot-drgrpo
```

See [PROGRESS.md](PROGRESS.md) for the full log, costs and every command.
