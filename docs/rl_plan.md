# RL plan: BIRD text-to-SQL on Tinker (draft, 2026-10-22, nothing implemented yet)

**Goal:** turn Qwen3.5-4B (thinking off, 54.0% EX on BIRD dev with the CoT prompt) into a stronger text-to-SQL model with RL, trained on the cleaned train set (`labels/train_clean.json`, 7,488 questions) and evaluated on the untouched BIRD dev set (1,534).

## 1. Environment framework: OpenEnv vs Harbor vs plain Tinker env

| | Plain Tinker cookbook `Env` | [OpenEnv](https://huggingface.co/docs/openenv/index) (Meta-PyTorch + HF) | [Harbor](https://github.com/laude-institute/harbor) (Terminal-Bench team) |
|---|---|---|---|
| What it is | Python `Env` / `EnvGroupBuilder` / `RLDataset` classes used directly by `tinker_cookbook.rl.train` | Gym-style `reset()/step()/state()` env served over HTTP/WebSocket from a Docker container; optional MCP tools; HF Hub for sharing; TRL integration | Task-directory format (`instruction.md`, `environment/Dockerfile`, `tests/test.sh`); runs agents in sandboxes (Docker, Modal, Daytona) and grades by test scripts |
| Tinker support | Native | **No adapter in the cookbook yet**, so we'd write a thin client wrapper | **Native recipe** (`tinker_cookbook/recipes/harbor_rl`), built for agentic bash-tool tasks |
| Fit for single-turn SQL | Best: in-process SQLite, no network hop | Good: one container holds the DBs, env API matches ours | Poor: designed for per-task containers and test scripts; 7.5k tasks × a 31 GB DB folder is heavy |
| Fit for multi-turn "explore the DB" agent | Possible (MessageEnv) | Good: expose `run_sql` / `describe_table` as MCP tools | Good for agent *evaluation*, overkill for training |
| Sharing / reuse | Our repo only | Publish to the HF Hub; usable from TRL, other trainers and other people | Usable by any Harbor-compatible agent harness |
| Maturity | Stable | Experimental, APIs may change (v0.4.x) | Stable for evaluation |

**Recommendation:** write the core once as plain Python with no framework in it: `make_prompt(question)` and `score(sql, question) -> reward`. Use it in three thin layers, in order:
1. **Tinker cookbook `Env` (first):** fastest path to training, no network hop, and it reuses `remove_constant_reward_groups`, metrics and checkpointing.
2. **OpenEnv server (second):** the same core behind `reset/step` in a Docker container. This is also the fix for the main bottleneck: SQL execution can run on a bigger cloud box instead of the laptop, with Tinker training calling it over HTTP. It also makes the env shareable on the HF Hub, and a multi-turn mode can expose `run_sql` / `list_tables` as MCP tools.
3. **Harbor (optional, later):** only to evaluate a multi-turn SQL agent against other agent harnesses. Not needed for training.

**The real bottleneck is SQL execution, not the framework.** Each RL step runs batch × group queries (for example 32 × 8 = 256). On this laptop, wrong model SQL on the big train DBs ran at about 2 to 3 questions per second, so a step could spend minutes in execution. Mitigations, all independent of framework:
- Gold results are already cached.
- Use a 5 s timeout for rollouts (the dev eval keeps 30 s).
- Run queries in a process pool, mmap the DBs, and group work by database.
- Optionally move execution to a cloud worker through OpenEnv.

## 2. Reward design
- **Main reward:** execution match, 1 or 0. Compare *result sets* (order-insensitive, as BIRD EX does), plus a **relaxed column match**: accept when the gold columns are a subset of the predicted columns (or the reverse) with the same rows, and ignore column order. The manual review showed several clean labels with extra or missing columns, so strict EX would punish correct answers.
- **Format:** no ```sql block gives 0. Don't add a negative reward for SQL errors at first (Dr. GRPO argues for simple rewards); try a small -0.1 only if invalid SQL stays high.
- **Length:** the CoT prompt loops in about 6% of answers. Use a soft overlong penalty (DAPO): no penalty below 2k tokens, linearly down to -0.5 at the 3k cap, and 0 reward if truncated.
- **Report both** strict BIRD EX and relaxed EX on dev; the official number is strict.

## 3. Algorithm: which GRPO

| Variant | Key change vs GRPO | In Tinker? | Expected value here |
|---|---|---|---|
| **GRPO** (DeepSeekMath) | Group-mean baseline / group std; per-sequence `1/|o|` length norm; clipped ratio; KL | Partially. Std normalization and length norm would need a custom loss | Baseline reference |
| **Dr. GRPO** ([Liu et al. 2025](https://arxiv.org/abs/2503.20783)) | Drop the std normalization (difficulty bias) and the `1/|o|` length norm (it rewards long wrong answers); no KL | **Already the default.** Cookbook advantages are `r - mean(r)` with no std, and the `importance_sampling` loss sums over tokens | Start here |
| **DAPO** ([Yu et al. 2025](https://arxiv.org/abs/2503.14476)) | Clip-higher (ε_low 0.2, ε_high 0.28), dynamic sampling (drop all-same groups and refill), token-level loss, overlong shaping | Mostly: `ppo` with `clip_high_threshold`, `remove_constant_reward_groups=True`, our length reward | Dynamic sampling matters most for us |
| **CISPO** (MiniMax-M1) | Clip the IS *weight*, never zero a token's gradient | Built in (`cispo`) | Useful if updates go off-policy (`num_substeps > 1`) |
| **GSPO** (Qwen 2025) | Sequence-level importance ratio | Built in (`gspo`) | Mainly helps MoE stability; low priority for a dense 4B |
| RLOO / leave-one-out | Baseline excludes the sample itself | Small custom change to advantages | Marginal at group 8 |

On-policy Tinker training (one optimizer step per batch) makes the ratio about 1, so IS, PPO, CISPO and GSPO behave almost the same. **The levers that actually move results here are advantage normalization, dynamic sampling, the reward, group size and data selection.** The loss choice only starts to matter with `num_substeps > 1` or async off-policy sampling.

**Plan:** treat Dr. GRPO (the Tinker default) as the baseline and run controlled ablations rather than picking a winner up front.

## 4. Data
- **Train:** `labels/train_clean.json` (7,488). Every row keeps `label_source`, which enables the gold-only vs full-clean ablation.
- **Difficulty filter:** before RL, sample Qwen3.5-4B 8× on the train set (about $10 to $15) and store each question's pass@8. Drop 0/8 and 8/8 questions (no GRPO signal), or keep them for a later curriculum. Dynamic sampling then handles drift during training.
- **Monitor:** 200 held-out train questions every 10 steps (cheap). **Final eval:** full BIRD dev, strict and relaxed EX, pass@1 greedy, plus pass@8.

## 5. Prompt length = cost
Training is billed on prompt + completion tokens, and the schema prompt averages about 3.5k tokens. Rough cost per step at 32 questions × 8 rollouts, about 3.5k prompt + 0.7k completion tokens:

| Item | Tokens/step | Price (Qwen3.5-4B) | $/step |
|---|---|---|---|
| Sampling prefill (shared within a group) | ~0.11M | $0.33/M | ~$0.04 |
| Sampling output | ~0.18M | $1.005/M | ~$0.18 |
| Training forward/backward (prompt + completion) | ~1.08M | $0.737/M | ~$0.80 |
| **Total** | | | **~$1/step** |

So a 100-step pilot run costs about $100, and a 6-run ablation grid about $600. **Shrinking the schema prompt is the biggest cost lever.** Options include dropping column descriptions for obvious columns, using 2 example values instead of 3, and schema linking that keeps only relevant tables (predicted, never from gold). Halving the prompt roughly halves the cost.

## 6. Experiment plan
1. **Env + reward sanity** (no training): reward = 1 on gold SQL for all 7,488; the relaxed-match unit tests pass; execution time per 256 queries is measured.
2. **Pass@8 sweep** of the 4B model on train, which gives the difficulty filter and a baseline train reward.
3. **Pilot run A (Dr. GRPO default):** 32 × 8, LoRA r=32, LR about 4e-5, temperature 1.0, 50 steps, CoT prompt. Check that the train reward rises and dev EX doesn't collapse.
4. **Ablations, each 50 to 100 steps, one change at a time:**
   - B: + std normalization (vanilla GRPO, to confirm Dr. GRPO is better here)
   - C: + dynamic sampling (`remove_constant_reward_groups`, refill batch)
   - D: DAPO clip-higher with `num_substeps=2` (PPO, ε_high 0.28)
   - E: CISPO with `num_substeps=2`
   - F: gold-only data vs full clean (does label cleaning help?)
   - G: thinking on (native reasoning) vs CoT-in-text with thinking off
5. **Scale the winner** for longer (300+ steps), then do the final dev eval and push the LoRA checkpoint.

## 7. OPAL ([xingjian-bai/opal](https://github.com/xingjian-bai/opal))
OPAL wraps a PyTorch optimizer so a coding agent (Claude Code) can rewrite the update rule, learning-rate schedule, clipping and similar settings *during* training. It was evaluated on ImageNet diffusion and language-model pretraining, not RL, and it needs direct access to gradients and optimizer state in your own PyTorch loop. **Tinker doesn't expose those** (it only exposes `optim_step` with Adam params), so OPAL can't attach as is.

The one transferable idea is an agent that adjusts LR or clip thresholds between Tinker steps based on metrics. That's interesting later, but low priority and risky for reproducibility. **Verdict: not useful for this project now.**

## Open decisions for Bala
1. Budget for the ablation grid (about $1/step at 32 × 8; is 50-step pilots × 6, about $300, OK?).
2. Thinking on vs CoT-in-text: both are worth an ablation; which is the target deployment mode?
3. OpenEnv cloud execution worker now, or only if laptop execution is too slow in step 1?
