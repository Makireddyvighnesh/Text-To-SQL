# BIRD text-to-SQL with small models on Tinker: results so far

**Status (2026-10-22):** baselines, BIRD train-label cleaning, failure analysis, prompt/schema optimization, schema linking and one full epoch of RL (Dr. GRPO, 227 steps) are done. The plan for further RL runs is in `docs/rl_plan.md`.

## Headline results: BIRD dev (1,534 questions, execution accuracy)

Dev was never used for tuning: prompt choices were made on train samples and each row below was run once on dev.

| Model (Tinker) | Prompt / schema | Decoding | Dev EX |
|---|---|---|---|
| Qwen3.5-4B, thinking off | direct SQL, DDL schema | greedy | 46.48 |
| Qwen3.5-4B, thinking off | 7-step CoT, DDL schema | greedy | 53.98 |
| Qwen3.5-4B, thinking off | GEPA-optimized CoT (tuned on train) | greedy | 53.98 |
| Qwen3-8B, thinking off | CoT, list schema | greedy | 52.93 / 53.13 (two scoring runs) |
| Qwen3-8B, thinking off | CoT, list schema | pass@4, T=1.0 | 65.71 (oracle, not a real score) |
| **Qwen3-8B, thinking off** | **CoT, schema v2 (quoted + profiled)** | **greedy** | **54.82** |
| Qwen3-8B, thinking off | CoT, schema v2 | self-consistency, 4 samples (T=0.7) | 59.65 |
| **Qwen3-8B, thinking off** | **CoT, schema v2** | **self-consistency, 8 samples (T=0.7)** | **61.54** |
| Qwen3-8B, thinking off | CoT, schema v2 | pass@8, T=0.7 | 70.53 (oracle, not a real score) |
| **Qwen3-8B + RL pilot (50 steps Dr. GRPO, final)** | **CoT, schema v2** | **greedy** | **56.65** |
| Qwen3-8B + RL pilot (step 30) | CoT, schema v2 | greedy | 57.17 |
| **Qwen3-8B + RL, 1 epoch (227 steps, Dr. GRPO)** | **CoT, schema v2** | **greedy** | **59.84** |
| Qwen3-8B + RL, 1 epoch | CoT, schema v2 + schema linking | greedy | 59.32 |
| Qwen3-8B + RL, 1 epoch | CoT, schema v2 | self-consistency, 8 samples (T=0.7) | 61.21 |
| Qwen3-8B + RL, 1 epoch | CoT, schema v2 | pass@8, T=0.7 | 69.75 (oracle) |
| Qwen3-8B (base) | CoT + execution-feedback fixer, schema v2 | greedy + 1 repair round | 58.41 |
| **Qwen3-8B + RL, 1 epoch** | **CoT + execution-feedback fixer, schema v2** | **greedy + 1 repair round** | **60.69** |
| Qwen3.6-35B-A3B (base, thinking off) | CoT, schema v2 | greedy | 65.06 |
| **Qwen3.6-35B-A3B (base, thinking off)** | **CoT + fixer, schema v2** | **greedy + 1 repair round** | **67.14** |
| Qwen3.6-35B-A3B (base) | CoT, schema v2 | self-consistency 8 (T=0.7) / pass@8 | 66.36 / 75.62 (oracle) |
| **Qwen3.6-35B-A3B (base)** | **CoT + fixer, 5 schema views (LLM descriptions), majority vote** | **5 greedy + repairs** | **68.06** |
| Qwen3.8-27B (base, thinking off) | CoT, schema v2 | greedy | 67.73 |
| **Qwen3.8-27B (base, thinking off)** | **CoT + fixer, schema v2** | **greedy + 1 repair round** | **69.36** |
| Qwen3.8-27B (base) | CoT, schema v2 | self-consistency 8 (T=0.7) / pass@8 | 68.84 / 75.49 (oracle) |
| DeepSeek V4.1 Flash (thinking on, reference) | CoT, schema v2 | 1 rollout, greedy | 66.49 |

For reference, the BIRD leaderboard top is about 77% with much larger models and multi-candidate pipelines.

## What we built
- **BIRD environment pieces** (`text2sql_env/`): read-only, time-limited SQLite execution; BIRD EX scoring with cached gold results; three schema renderers (DDL, list, list_v2 with value profiling); prompt templates; a Tinker sampler with batching, timeouts, retries and multi-sample requests.
- **A cleaned BIRD train set** (`labels/train_clean.json`, 7,488 questions; `labels/train_review.json`, 1,547 set aside):
  - Excluded retail_world (88% of its gold SQL references tables/columns the DB doesn't have) and 20 other broken gold queries.
  - DeepSeek V4.1 Flash solved every question 4 times. Disagreements with gold were judged blind (with execution results) by DeepSeek, then re-judged by GLM-5.3-Flash; a change was kept only if both models agreed and execution checks passed.
  - 1,713 SQL labels and 394 evidence hints corrected; empty/NULL/erroring gold, ambiguous questions, low-confidence verdicts and `LIMIT`-without-`ORDER BY` labels moved to review.
  - 100 hand-reviewed labels: 88 correct, 7 ambiguous, 5 wrong (4 fixed). Corrected labels are about as reliable as untouched BIRD gold (~95%).
- **Failure analysis** of Qwen3-8B on 1,000 clean train questions by 4 parallel Opus 5.5 subagents (`docs/failure_analysis/`). Main error types: identifier quoting / SQL that won't run 19%, value/format mismatch 13% (incl. numbers stored as text), wrong table/column 13%, output shape 11%, joins 10%. About 17% of failures involve a questionable gold label.
- **Schema v2** (`build_schema_list_v2`), following the profiling idea of Shkapenyuk et al. 2025 (arXiv 2505.19988):
  - every identifier quoted as it must appear in SQL
  - composite keys and join paths spelled out
  - exact value lists for low-cardinality text columns, numbers-stored-as-text flags, date formats, null %, numeric ranges

  Results: **+4.2 EX on a fresh train sample and +1.7 on dev.** A 9-rule SQLite instruction block didn't help (+0.4 alone, −2.3 when combined with schema v2) and was dropped.

## Key findings
1. Chain-of-thought (thinking off) beats direct SQL by about 7.5 points on the 4B model.
2. Prompt search can overfit small validation sets: GEPA gained +4.6 on its 150-question val set and +0.0 on dev.
3. BIRD train labels are noisy. DeepSeek disagreed with gold on 3,483 of 9,035 questions, and in about half of those (1,713) both judges confirmed the gold SQL was wrong. Two-model blind judging plus execution checks gives labels about as reliable as untouched gold.
4. Showing the model what the data actually looks like (profiling) helps more than adding instructions; extra rules can hurt an 8B model.
5. Qwen3-8B has large headroom: pass@8 is 70.5% vs 54.8% greedy. Self-consistency (execute 8 samples, keep the most common result) already turns part of it into +6.7 EX (61.5%), at 8x the sampling cost and no training. RL aims to move this into a single greedy answer.

## Cost (Tinker, estimated from token counts × price list)
About $175 total: DeepSeek label solve ~$89, DeepSeek judge ~$40, GLM judge ~$23, Qwen evals/GEPA/prompt comparisons ~$20. Prices are in `docs/tinker_pricing.md`.

## Reproduce
```bash
.venv/Scripts/python scripts/eval_dev.py --model Qwen/Qwen3-8B --renderer qwen3_disable_thinking --prompt cot --schema-style list_v2 --max-tokens 4096
.venv/Scripts/python scripts/compare_prompts.py --split train --seed 1 --variants cot:list cot:list_v2
.venv/Scripts/python scripts/eval_self_consistency.py --k 8 --temperature 0.7
```

## Detailed log

### 2026-10-21: setup
- Created repo, `.gitignore` keeps all data out of git.
- Downloaded BIRD dev (dev_20240627): 1,534 questions (925 simple, 464 moderate, 145 challenging), 11 SQLite DBs, 1.4 GB.
- Verified: `PRAGMA quick_check` ok on all 11 DBs; all 1,534 gold SQL queries execute (148 s total, sequential).
- Train set downloaded later the same day (8.5 GB zip, 9,428 questions, 69 DBs, 31 GB).

### Baseline: Qwen/Qwen3.5-4B on BIRD dev (thinking off)
- Run: `python scripts/eval_dev.py --model Qwen/Qwen3.5-4B --renderer qwen3_5_disable_thinking` (greedy, max 1024 tokens, 64 concurrent requests on Tinker).
- Prompt: system instruction + DDL per table with 3 example values and BIRD column descriptions per column (~600-5,900 tokens per DB) + evidence + question; SQL taken from the last ```sql block.
- **EX 46.48%** (713/1534): simple 55.68%, moderate 33.62%, challenging 28.97%.
- Per DB: superhero 82.2, toxicology 57.2, codebase_community 53.2, student_club 51.3, card_games 45.0, debit_card 39.1, financial 38.7, european_football_2 37.2, california_schools 34.8, formula_1 34.5, thrombosis 31.9.
- 195 predictions fail to execute (mostly OperationalError: bad column/table names), so ~13% of the dev set is lost to invalid SQL.
- Sampling took ~75 s, scoring ~95 s. Row cap raised to 1M after 2 gold queries in card_games returned >100k rows.
- Summary: `runs/dev_Qwen3.5-4B_qwen3_5_disable_thinking/summary.json`.

### Prompted CoT: Qwen/Qwen3.5-4B on BIRD dev (thinking off, `--prompt cot`)
- Run: `python scripts/eval_dev.py --prompt cot --max-tokens 4096` (greedy).
- System prompt asks for 7 sections in plain text: Understanding, Intent and expected output, Relevant schema, Plan, Draft SQL, Re-check, Final SQL in a ```sql block; stop right after it.
- **EX 53.98%** (828/1534), +7.5 points over direct SQL: simple 61.73% (+6.1), moderate 43.53% (+9.9), challenging 37.93% (+9.0).
- Non-executing predictions down from 196 to 121.
- Output length: median 681 tokens, p90 1,499. 97 answers (6%) hit the 4,096 limit by repeating the final SQL in a loop; 21 of those are still correct, 7 never wrote a SQL block.
- Scoring now caches gold results (`data/cache/dev_gold.pkl`, 600 s timeout) so slow model queries can't make gold queries time out. Rescored direct baseline unchanged at 46.48%.

### GEPA prompt optimization (Qwen3.5-4B task model, thinking off)
- Run: `python -u scripts/gepa_optimize.py --budget 2500`. Reflector: Qwen/Qwen3.5-397B-A17B (thinking on). Seed: CoT prompt.
- Data: BIRD **train** only, 150 train + 150 val questions stratified across all 69 train DBs (dev untouched).
- Val EX: seed 54.7% -> best 59.3% (candidate 12 of 15, 14 accepted mutations).
- **Dev EX with best prompt: 53.98% (828/1534), identical to the hand-written CoT prompt.** simple 61.19 (-0.5), moderate 45.26 (+1.7), challenging 35.86 (-2.1).
- Worse on side metrics: non-executing SQL 121 -> 161, truncated answers 97 -> 128; median output 739 tokens.
- Takeaway: +4.6 pts on a 150-question val set is within noise (1 question = 0.67 pts) and the prompt overfit it. A retry would need a much larger val set (500+).
- First attempt hung on a Tinker request with no timeout; sampler now has a 300 s per-request timeout and retries.
- Best prompt: `docs/gepa_best_system_prompt.txt`.

### Project-local environment
- Moved off the global Python (which used an old tinker-cookbook 0.3.1 from Documents\Text-to-SQL). New `.venv` with tinker 0.34.0 and latest tinker-cookbook (ad3b5c5) cloned into `third_party/`.
- Verified sampling: GLM-5.3, GLM-5.3-Flash, DeepSeek-V4.1-Flash-1017 (all `:peft:262144` names), Qwen3.5-4B.
- Pricing and AA Intelligence Index notes: `docs/tinker_pricing.md`.

### Train label audit, step 0: schema vs gold SQL
- SQLite schemas match `train_tables.json` for all 69 train DBs (only gap: missing description CSVs for app_store.playstore/user_reviews and student_loan.filed_for_bankrupcy).
- Compiled all 9,428 train gold queries with `EXPLAIN`: 350 fail with "no such table/column".
- **retail_world is broken: 330/373 (88%) gold queries fail.** Gold SQL targets the full Northwind schema (`Order Details`, `Territories`, `EmployeeTerritories`, `CompanyName`, `Title`, `Salary`, `UnitPrice`...) but the DB is the reduced w3schools Northwind (`OrderDetails`, `CustomerName`, `Price`, no territories). Whole DB excluded from training, including its 43 queries that happen to compile.
- 20 more failing gold queries elsewhere: works_cycles 10 (`PersonPhone` table missing), app_store 6, shooting 4. Excluded per question.
- Exclusions recorded in `configs/train_exclusions.json`. Remaining: 9,428 - 373 - 20 = 9,035 questions over 68 DBs.

### Train label audit, step 1: DeepSeek V4.1 Flash solve
- `scripts/label_solve.py` phases: gold (execute every gold query once, 120 s timeout, cached in `data/audit/train_gold_full.pkl`), sample (4 rollouts, temperature 1.0, thinking on), score (execute rollouts, compare result sets with cached gold).
- Gold results on 9,035 kept questions: 8,671 ok, 280 empty, 53 all-NULL, 17 timeout, 14 error (`data/audit/gold_flags.json`).
- Sampling: 9,035 x 4 rollouts in 40 min, 20.0M output tokens (~560 per rollout), about $72 sampling + prefill.
- Scoring was slow (~1.6 questions/s): normal queries on big train DBs take ~1.3 s from disk and timeouts eat a third of the time. Now uses worker processes, unique SQL per question, mmap + 64 MB page cache, groups work by DB and saves after each question.
- **Solve results (9,035 questions):** keep 5,521 (61%), suspect 2,443 (27%), uncertain 1,040 (12%), gold_failed 31. DeepSeek pass@4 vs gold 67.2%, mean rollout EX 62.2%. Rollouts matching gold: 0/4 2,966, 1/4 298, 2/4 250, 3/4 389, 4/4 5,132.
- Suspect rate is high in some DBs, e.g. works_cycles 173/464, hockey 88/207.
- `scripts/diagnose_mismatch.py` on 300 random suspects: only ~9% are format differences (rounding/scale 5%, extra/missing columns 3%, column order 1%). The rest are real disagreements: different single value 43%, different result 25%, subset rows (LIMIT/ties/filters) 11%, gold empty 6%, pred empty 4%.
- Spot-read 6 single-value suspects: gold clearly wrong in at least 3 (SUM vs COUNT for "how many stores", 'comedy' vs 'Comedy' so gold returns NULL, gold ignores the 'Maybe' in its own evidence). The others are ambiguous (per-station vs per-store max, COUNT rows vs COUNT DISTINCT schools). So "suspect" mostly means bad or ambiguous labels, not formatting.

### Train label cleaning, result (2026-10-22)
- Judge: DeepSeek V4.1 Flash, full reasoning, 8k cap, on 3,483 suspect + uncertain. 8.4M output tokens (~$40). Verdicts: candidate_correct 2,231, neither_correct 416, gold_correct 360, both_acceptable 213, ambiguous 48, no verdict 215 (236 hit the cap).
- Final (`scripts/label_judge.py --phase finalize`): **8,102 clean / 933 review** of 9,035.
  - clean: gold 5,360; gold confirmed by judge 351 (+208 with fixed evidence); relabeled to DeepSeek majority SQL 1,488 (+569 with fixed evidence); judge-written SQL verified by execution 126 (149/394 corrections verified).
  - review (out of train, `labels/train_review.json`): gold empty 280, correction unverified 233, no verdict 202, evidence problem unfixed 69, gold all-NULL 53, ambiguous 48, relabel not confident 17, gold timeout 17, gold error 14.
- Files: `labels/train_clean.json` (fixed rows keep `original_SQL` / `original_evidence`), `labels/train_review.json` (reason + judge notes).
- Caveat: DeepSeek judged DeepSeek's own answers (identity hidden). 2,231 vs 360 for gold suggests possible self-preference; needs spot check (`docs/spot_check_labels.md`) and ideally a second judge model on a sample.

### Second-opinion judge: GLM-5.3-Flash on the 2,391 changed labels (2026-10-22)
- Same blind prompt, max reasoning, 8k cap. 5.9M output tokens, ~36 min, ~$23. Verdicts: candidate_correct 1,721, gold_correct 220, both_acceptable 176, neither_correct 29, no verdict 245 (262 hit the cap).
- Rule (`--phase crosscheck`): a changed label stays only if GLM confirms the SQL decision; if GLM confirms the SQL but not the evidence edit, keep the original evidence (244 reverted).
- Moved to review: 517 (GLM no verdict 245, GLM disagrees with relabel 239, GLM disagrees gold is right 33).
- **Final: 7,585 clean / 1,450 review** of 9,035 (plus 393 excluded earlier for broken schema/gold).
  - clean: gold 5,360; gold confirmed by both judges 378 (+134 with evidence fixed); relabeled to DeepSeek SQL 1,403 (+244 with evidence fixed); judge-written SQL verified by execution 50 (+16).
  - 1,713 relabeled SQL and 394 fixed evidence, all confirmed by two different models (DeepSeek V4.1 Flash + GLM-5.3-Flash), with execution results shown.
- Manual review of 20 random changed labels (`docs/manual_review_20.md`): 16 clear fixes, 3 ambiguous, 1 questionable, 0 regressions. Some relabels add extra columns, so the RL reward should probably accept column superset/subset matches.
- Manual review of 30 more, risky groups (`docs/manual_review_30_risky.md`): 25 correct, 3 ambiguous, 2 problems fixed by hand (q1466 evidence rewrite reverted, q6767 SQL aligned with evidence). Across 50 reviewed: 41 correct, 6 ambiguous, 3 problems, 1 regression. Estimated ~5% wrong + ~12% ambiguous among changed labels, vs the original gold being wrong in nearly all reviewed rows.
- Final review of 50 uniformly random clean labels (`docs/manual_review_50_random.md`): 47 correct, 1 ambiguous, 2 wrong (both untouched gold, fixed: q5129 `> 40`, q1293 DESC). All 13 changed labels in the sample were correct or defensible.
- Moved 97 labels with LIMIT but no ORDER BY to review (`nondeterministic_limit`): the execution match is arbitrary for them.
- Across all 100 reviewed: 88 correct, 7 ambiguous, 5 wrong (4 fixed). **Clean set now 7,488; review 1,547.**

### RL plan (2026-10-22, planning only)
- `docs/rl_plan.md`: plain Tinker env first, then OpenEnv server (shareable + cloud SQL execution), Harbor only for later agent eval. Tinker default (mean-centered advantages, token-sum IS loss) is already Dr. GRPO. Ablations: std-norm, dynamic sampling, DAPO clip-higher, CISPO, gold-only vs clean, thinking on/off. About $1/step at 32x8; schema prompt length is the main cost lever. OPAL not applicable to Tinker (needs a local PyTorch optimizer).

### Qwen3-8B on BIRD dev (thinking off, CoT, list-style schema with markdown headers)
- Run: `scripts/eval_dev.py --model Qwen/Qwen3-8B --renderer qwen3_disable_thinking --prompt cot --schema-style list --max-tokens 4096`.
- **EX 52.93%** (812/1534): simple 60.97, moderate 42.03, challenging 36.55. Qwen3.5-4B with the DDL schema: 53.98.
- Much more concise: median 450 output tokens (4B: 681); only 2 truncated (4B: 97). Non-executing SQL 182 (4B: 121).
- Both models right on 661, only 8B 151, only 4B 167; either right 979 (63.8%).
- Cost of the run about $1.55 (5.75M prefill, 0.70M output). Estimated RL cost ~$0.57/step at 32x8 vs ~$1.25 for the 4B.
- Caveat: model and schema format changed together; the 4B needs a list-schema run to separate the two effects.
- **Qwen3-8B pass@4** (T=1.0, CoT, list schema; `scripts/eval_pass_k.py`): **pass@4 65.71%** (simple 73.08, moderate 57.33, challenging 45.52); mean per-sample EX at T=1 51.99%. Correct-of-4 histogram: 0: 526, 1: 144, 2: 127, 3: 156, 4: 581, so 427 questions (27.8%) have mixed outcomes (a GRPO signal at group size 4). 0 truncated, ~440 output tokens. About $3.

### Failure analysis setup (2026-10-22)
- Analysis set = 1,000 clean TRAIN questions, stratified over 68 DBs (`scripts/eval_train_sample.py`, seed 0); dev stays held out for measuring prompt changes only.
- Qwen3-8B (thinking off, CoT, list schema): **67.2% EX on the train analysis set** (vs 52.9% on dev), 328 failures, 103 non-executing.
- 4 Opus 5.5 (medium) subagents categorize the failures by DB group -> `data/analysis/train1000_Qwen3-8B_qwen3_disable_thinking_cot_list/reports/group{1..4}.md`.
- Reference: Shkapenyuk et al. 2025, "Automatic Metadata Extraction for Text-to-SQL" (arXiv 2505.19988): column profiling (null/distinct counts, min/max, length/char shape, top-k values, minhash) summarized by an LLM into short and long descriptions, plus literal-aware schema linking via LSH indexes on values.
- **Failure analysis merged** (`docs/failure_analysis/summary.md`, per-group reports alongside): of 328 train failures, identifier quoting / non-running SQL 63 (19%), value/format mismatch 43 (13%, incl. numbers stored as TEXT and dates), wrong table/column 42 (13%), output shape 37 (11%), joins 32 (10%), the rest smaller. Profiling metadata would likely fix ~19%. 17% of failures involve a questionable gold label. Found our schema bug: unquoted table names with spaces/hyphens (4 train DBs, 0 dev DBs). Prompt v2 proposal: quoting + profiling in the schema, plus generic SQL rules; measure on a fresh train sample (seed 1), then dev once.

### Prompt v2 comparison on a fresh train sample (1,000 clean, seed 1, no overlap with the analysed set)
- `scripts/compare_prompts.py`: variants sampled in parallel on Tinker (4,000 answers in 81 s), gold cached once (`data/cache/gold_by_sql.pkl`), distinct SQL executed once (3,875 instead of 5,000 queries). Fixes: tokenizer lock for threads; works_cycles falls back to the v1 schema (v2 is 33.8k tokens, over the 32k context).
- Qwen3-8B greedy EX: baseline cot+list **68.2**, A cot+list_v2 **72.4** (+4.2; 91 gained / 49 lost), B cot_v2+list 68.6 (+0.4; 67/63), A+B 70.1 (A+B vs A: 66 gained / 89 lost). About 15 of A's +42 net come from the quoting bug DBs (not present in dev).
- Decision: keep schema v2 (A); drop the rules prompt (B) for now.
- **Dev (1,534, measured once): baseline cot+list 53.13 -> schema v2 54.82 (+1.69)**; 126 gained / 100 lost (modest, borderline significant). Simple 60.6 -> 63.1, moderate 43.5 -> 44.6, challenging 35.9 -> 34.5. Big gains on financial (+14.1), european_football_2 (+4.6), california_schools (+4.5); losses on thrombosis_prediction (-4.9), formula_1 (-2.3). Non-executing SQL is unchanged (183 -> 180). About $3.

### Self-consistency (Qwen3-8B, CoT, schema v2, dev, measured once)
- `scripts/eval_self_consistency.py --k 8 --temperature 0.7`: 8 samples per question (12,272 SQLs, 8,094 distinct), executed; the majority result set wins, failed SQL never wins, ties go to the earliest sample. Sampling took 57 s, execution 206 s. About $5.
- **Majority vote: k=1 54.50, k=2 56.91, k=4 59.65, k=8 61.54** (pass@8 70.53). By difficulty at k=8: simple 68.22, moderate 54.74, challenging 40.69 (vs greedy 63.1 / 44.6 / 34.5).
- Gains are still rising at k=8, so larger k may help a bit more; challenging plateaus at k=4.

### RL training scripts (2026-10-22, written, not yet run)
- `text2sql_env/rl_env.py`: `BirdSQLEnv` (tinker_cookbook `ProblemEnv`; single turn; CoT + schema v2 prompt; SQL executed in a thread with a 15 s timeout), `BirdSQLDataset`, `BirdSQLDatasetBuilder` (train + 200-question holdout as the test set; `sources=gold` for the label-cleaning ablation). Logged metrics: format, strict/relaxed correctness, exec errors, output tokens, overlong penalty, correctness per label source.
- `text2sql_env/rewards.py`: reward = correct (relaxed: column order/superset/subset accepted; strict BIRD EX also logged) + 0.1 x (format - 1) - optional exec-error penalty - DAPO-style soft overlong penalty (0 up to 1,536 tokens, rising to 0.5 at max_tokens 2,048). Unit-tested.
- `scripts/prepare_rl_data.py`: holdout 200 (stratified, seed 7), gold executed once per label (cached), labels with failing/empty gold dropped, schemas fitted to 32k context (works_cycles falls back to v1).
- `scripts/train_rl.py` (chz CLI): Dr. GRPO defaults (Qwen3-8B, thinking off, group 8 x 32 questions, cookbook LR, importance_sampling loss, no KL, temperature 1.0). Ablation flags: `remove_constant_reward_groups`, `loss_fn=ppo|cispo|gspo` + `num_substeps`, `sources=gold`, `renderer_name=qwen3` (thinking on).
- Rule from here on: every step and experiment gets logged in this file and committed.
- Rendered the exact RL training prompt for one example (train q2345, superstore, 4,131 prompt tokens) to `docs/training_prompt.md`: CoT system prompt + schema v2 user message, Qwen3-8B with thinking off, plus the reward definition.
- RL data prepared (`scripts/prepare_rl_data.py`): 7,288 / 200 split, 24 labels dropped for failing or empty gold, giving **7,266 train / 198 holdout**. works_cycles uses the v1 schema to fit the 32k context.
- **Smoke test passed** (`train_rl.py groups_per_batch=4 group_size=4 max_steps=2`): rollouts, SQL reward, a Tinker train step and a checkpoint save all work. About 19 s/step at this tiny size; mean reward 0.69 on 16 episodes; prompt about 4.7k tokens, about 450 output tokens; cookbook LR for Qwen3-8B LoRA r32 = 4.73e-4; sampler/learner KL about 2e-4. Cost: cents.
- Estimated pilot cost at 32 x 8 with schema v2: about $0.68/step (training on prompt + completion tokens dominates), so about $35 for 50 steps.

### RL pilot: Dr. GRPO, 50 steps (2026-10-22, started)
- Pre-launch script review fixed one real bug: the default LR came from `hyperparam_utils.get_lr()` (4.7e-4), which is the cookbook's SFT LoRA LR. The cookbook's RL recipes use 1e-5 to 4e-5, so the default is now **4e-5**.
- Made runs resumable: stable run names (no timestamp), `behavior_if_log_dir_exists=resume` by default, checkpoints every 10 steps plus rolling ones every 5. The cookbook restores optimizer state and the batch index, and the data order is seeded, so re-running the same command continues exactly where it stopped.
- Added `scripts/monitor_rl.py`: per-step reward, relaxed/strict accuracy, format, exec errors, output length, mixed/all-bad/all-good group fractions, entropy, KL, step time, holdout evals, and a first-vs-last trend with entropy-collapse and high-KL warnings.
- Command: `scripts/train_rl.py max_steps=50 run_name=pilot-drgrpo` (Qwen3-8B, thinking off, CoT + schema v2, 32 questions x 8 rollouts, LR 4e-5, LoRA r32, importance_sampling loss, no KL, T=1.0, max 2,048 tokens, holdout of 198 every 10 steps). Estimated cost about $35.
- Pilot, steps 0 to 20: holdout (198, sampled at T=1) **68.7% relaxed / 65.7% strict at step 0 -> 71.2% / 67.2% at step 10**. Train accuracy +2.7 pts (first 5 vs last 5 steps), exec errors -3 pts, entropy 0.215 -> 0.186 (no collapse), KL ~6e-4. About 1 min/step.
- At step 20 the laptop's connection to Tinker dropped (request timeouts, failed session heartbeats for 200+ s) and the run stalled. **Resume worked:** killed the process and re-ran the same command, which picked up from the step-20 checkpoint with optimizer state (`Resumed training from .../weights/000020`). The log of the first part is saved as `runs/rl_pilot_part1.log`.
- Second network drop at about step 26 (laptop went offline; 13 failed heartbeats, no steps for 15 min). Resumed again from the step-25 checkpoint (`Resumed training from .../weights/000025`); the earlier log is in `runs/rl_pilot_part2.log`. Holdout at step 20: 70.7% relaxed / 66.7% strict.
- Pilot holdout at step 30: **76.3% relaxed / 73.2% strict** (step 0: 68.7 / 65.7). Train accuracy +4.5 pts (first 9 vs last 9 steps), exec errors -4.3 pts, entropy 0.202 -> 0.161, KL ~5.7e-4. `monitor_rl.py` now dedupes steps that were re-logged after a resume.
- **Pilot finished 50/50 steps.** Holdout (198, T=1): 68.7 (step 0), 71.2 (10), 70.7 (20), 76.3 (30), 70.7 (40); it's noisy at this size and temperature, so the greedy dev eval decides. Train accuracy +2.3 pts (first 12 vs last 12 steps), exec errors -1.1, entropy 0.201 -> 0.167, KL ~5.5e-4. Checkpoints: sampler weights at steps 10/20/30/40/50 (`runs/rl/pilot-drgrpo/checkpoints.jsonl`).
- **Actual cost per step** (from logged tokens): 256 episodes/step, 1.24M prompt + 0.114M completion tokens. Prefill $0.03 + sampling $0.07 + training $0.60 = **$0.69/step, about $35 for the pilot**; 65 s/step on average. Training on the long schema prompt is 85% of the cost.
- **RL pilot on dev (greedy, measured once per checkpoint): 54.82 -> 56.65 at step 50 (+1.83), 57.17 at step 30 (+2.35).** Step 50 vs base, paired: 100 gained / 72 lost (sign test p ~0.04). Non-executing SQL 180 -> 125 (-31%). By difficulty at step 50: simple 63.1 -> 64.5, moderate 44.6 -> 46.8, challenging 34.5 -> 37.9. The final checkpoint is the reported number; step 30 is shown for reference only (picking it by dev would be tuning on dev).

### Oracle schema-linking test (eval only, 2026-10-22)
- `compare_prompts.py` variant `list_v2_oracle`: schema v2 pruned to the tables the gold SQL references (`tables_in_sql` + `prune_schema` in `text2sql_env/schema.py`). Fresh 1,000 train questions (seed 1), Qwen3-8B greedy, CoT.
- **Full schema v2: 71.2% -> oracle-pruned: 74.1% (+2.9)**; paired 87 gained / 58 lost. Schema text 9.6k -> 3.3k chars per question (**-65%**). Non-executing SQL 81 -> 75.
- This is the **upper bound** for table-level schema linking. A real linker gets less, because any missed table is a guaranteed failure.
- Noise finding: re-running the identical full-schema v2 variant gave 71.2% vs 72.4% earlier, and 50/1000 questions flipped. Tinker greedy decoding isn't bit-for-bit deterministic, so differences of about 1 pt between single runs are noise; use paired gained/lost counts.
- About $1.

### Schema linker (2026-10-22)
- `text2sql_env/linker.py` + `scripts/link_schema.py`. Per-DB SQLite FTS5 index of every distinct text value (up to 20k per column, length 80 or less) and of column names/descriptions (porter stemming); FK graph. Signals, unioned: (1) value hits, where question/evidence literals (quoted strings, 1-4-grams) exactly equal a stored value; (2) table/column name mentions in question/evidence; (3) BM25 top-6 columns' tables; (4) optional Qwen3-8B table filter (recall-first prompt, JSON list). Then shortest-path FK closure. DBs with fewer than 5 tables keep everything. Index build for 68 train DBs: 218 s.
- **Rule-based only, all 7,464 train+holdout questions: table recall 97.04%** (gold tables taken from the gold SQL), keeping 67% of tables and **60% of schema characters** (oracle: 35%). Single-signal recall on linked questions: BM25 67.9%, mentions 65.5%, values 33.4%, so the union matters. 1,821 questions are on small DBs (kept whole).
- **+ Qwen3-8B table filter (5,643 calls, ~1 min, ~$2): train table recall 99.42%**, keeping 69% of tables and 62% of schema characters. The LLM filter alone reaches 89.7% recall, so the union is what gets to 99%.
- Accuracy, fresh 1,000 train (seed 1): full schema v2 71.2% -> **linked 73.3% (+2.1; 49 gained / 28 lost)**, schema 9.6k -> 6.9k chars. Oracle ceiling was +2.9.
- **Dev (measured once): table recall 98.57%. Full v2 55.80% -> linked 56.13% (+0.3; 67 gained / 62 lost), i.e. neutral on accuracy**, schema -21% (13.2k -> 10.5k chars). Dev DBs are fewer and smaller (397 of 1,534 questions are on DBs with fewer than 5 tables, kept whole), so there's less to prune than in train. Challenging 35.9 -> 37.9, simple/moderate flat.
- Takeaway: schema linking is mainly a **cost** win (about -38% schema tokens on train), which matters for RL training cost, with a small accuracy gain on train and none on dev. Linked files: `data/link/{train,dev}_links_llm.json`.

### RL run continued to a full epoch (2026-10-22)
- The RL env now takes an optional `link_file` (per-question pruned schema from the linker). Mean prompt at batch 50: 4,185 -> 2,632 tokens (-37%).
- Resumed `pilot-drgrpo` from its step-50 checkpoint (`.../weights/final`, optimizer state restored, data order unchanged) with `max_steps=227` (one epoch), `link_file=data/link/train_links_llm.json`, `remove_constant_reward_groups=True` (dynamic sampling: all-right / all-wrong groups are dropped before the training pass). So steps 1-50 used the full schema and no filtering, and steps 51-227 use the linked schema plus filtering. Expected cost about $0.20-0.25/step, about $40 for the remaining 177 steps.
- Caveat for reading metrics: with `remove_constant_reward_groups=True` the cookbook computes `env/all/*` only on the kept (mixed) groups, so train reward/accuracy from step 50 onward isn't comparable to steps 0-49 (`frac_mixed` reads 1.00). The comparable signal is the holdout eval every 10 steps; `env/all/total_episodes` shows how many episodes were actually trained on.
- **Live dashboard:** `scripts/dashboard.py runs/rl/pilot-drgrpo --port 8765` serves http://localhost:8765 (stdlib HTTP server + Chart.js from cdnjs; reads metrics.jsonl read-only and refreshes every 15 s). It shows KPIs (step, holdout relaxed/strict, cost so far, cost/step, sec/step, ETA, trained episodes) and charts for holdout accuracy, train reward/accuracy, cumulative cost, cost per step, exec errors, entropy, KL, group outcomes, output tokens and step time. Cost = groups x prompt x prefill price + all rollouts' output x sample price + trained tokens x train price (Tinker list prices). Screenshot: `docs/img/dashboard.jpg`.
- At step 86: holdout 75.8% relaxed / 71.7% strict (step 80), estimated cost so far $42.8, $0.22/step since the resume, about 42 s/step.
- Holdout climbing during the epoch: 75.3 (step 100), 75.8 (110), 75.8 (120), 76.8 (130), 78.3 (140), **81.3 (150)**, 75.8 (160) relaxed; 74.7 strict at step 130, 77.8 at step 150.
- **Crash at step 163 (fixed):** the cookbook writes its HTML rollout trace with the platform default encoding. On Windows that's cp1252, so one non-Latin character in a model answer raised `UnicodeEncodeError` and stopped training. `train_rl.py` now re-launches itself under Python UTF-8 mode (`-X utf8`) when needed. Resumed from the step-160 checkpoint; log of that part in `runs/rl_pilot_part4.log`.
- **Epoch complete (227 steps).** Holdout relaxed: 79.8 (170), 76.3 (180), 75.8 (190), 80.3 (200), 79.3 (210), 80.3 (220).
- **Dev, final checkpoint (greedy, measured once): 59.84% with the full schema v2** (base model in the same pipeline: 55.80; +4.0; 146 gained / 84 lost) and **59.32% with linked schemas** (base 56.13; +3.2). By difficulty (full schema): simple 63.8 -> 67.4, moderate 46.1 -> 50.2, **challenging 35.9 -> 42.8**. **Non-executing SQL 168 -> 40 (-76%).** Mean output grew 458 -> 535 tokens.
- Total estimated RL cost for the run: about **$73** (steps 1-50 about $35 at $0.69/step; steps 51-227 about $38 at about $0.22/step with linked schema + dynamic sampling).
- **Dev EX over training (greedy, full dev, full schema v2; monitoring only, the reported number is the final checkpoint):** step 0 (base) 55.80, 30: 57.17, 50: 56.65, 100: 58.41, 150: 59.13, 200: 58.15, **227 (final): 59.84**. `scripts/eval_checkpoints.py` scores saved sampler checkpoints greedy on dev (about $1.80 each; `--watch --every 50` follows a live run) and appends to `<run>/dev_evals.jsonl`. The dashboard now plots it and shows the latest value as a KPI.
- Input/speed: steps 0-49 averaged 4,834 prompt + 445 output tokens per rollout, 65 s/step (median 55). Steps 50-226 (linked schema, trained episodes only) averaged 3,557 prompt + 541 output tokens, 63 of 256 episodes trained per step, 48 s/step (median 46).
- Example rollout group from the final checkpoint (holdout q5216, mixed 3 correct / 1 wrong, with Dr. GRPO advantages): `docs/example_rollout.md`.

### Self-consistency on the RL model (dev, measured once, about $5)
- Epoch-1 checkpoint, 8 samples at T=0.7, majority vote: **k=1 59.45, k=2 59.71, k=4 60.95, k=8 61.21**, pass@8 69.75. Base model with the same setup: k=1 54.50, k=8 61.54, pass@8 70.53.
- **RL moved most of the voting gain into a single answer:** single-sample accuracy +5.0 (54.5 -> 59.5) while SC@8 is unchanged (61.5 -> 61.2) and pass@8 is slightly lower (70.5 -> 69.8). This is the usual RL "sharpening": the policy concentrates on answers it already could produce, with less diversity, so voting adds only +1.8 on top of RL (vs +7.0 for the base model).
- Implication: further gains need the model to solve questions it currently never gets right (pass@8 ~70%), e.g. more epochs on mixed/hard questions, better schema linking/values, or thinking mode, not only sharpening.

### DeepSeek V4.1 Flash on dev (reference, 1 rollout, about $12)
- `compare_prompts.py --model deepseek-ai/DeepSeek-V4.1-Flash-1017:peft:262144 --renderer deepseekv4_1 --max-tokens 16384`, CoT + schema v2, greedy, thinking on: **66.49%** (simple 72.2, moderate 58.4, challenging 55.9). Only 5 non-executing queries; mean output 1,500 tokens.
- Versus Qwen3-8B after 1 RL epoch (59.84%): DeepSeek alone solves 196 questions the RL 8B misses, the RL 8B alone solves 94; either is right on 1,114 (72.6%). The gap is biggest on challenging questions (55.9 vs 42.8), so DeepSeek traces are a good distillation source for exactly the questions the 8B can't reach.

### Prompting strategies from papers (fresh 1,000 train, Qwen3-8B base, schema v2, greedy; 2026-10-22)
- Variants (`text2sql_env/prompts.py`, `compare_prompts.py` modifiers `_fs`, `+fix`): CHASE-SQL divide-and-conquer (`dc`) and query-plan CoT (`qp`), DIN-SQL stages (`din`), E-SQL question enrichment (`esql`), DAIL-SQL few-shot with 3 cross-DB examples (`cot_fs`), CHASE-SQL/DIN-SQL execution-feedback query fixer (`cot+fix`, one repair round for erroring/empty SQL).
- EX (paired vs `cot`): **cot 71.7**; dc 69.4 (+99/-122); qp 63.7 (+68/-148; only 119 output tokens); din 67.2 (+76/-121); esql 65.8 (+68/-127); cot_fs 69.1 (+76/-102); **cot+fix 74.2 (+41/-16)**, repairing 128 answers and cutting non-executing SQL 77 -> 39.
- Takeaways: for this 8B model the paper prompts that shorten or restructure the reasoning all hurt; our longer 7-step CoT is best. Cross-DB few-shot hurts (Bala: drop few-shot). **Execution feedback is the only clear win (+2.5).** Next: Bala's requested prompt (relevant tables -> join keys and fan-out duplicates -> re-check/modify) built on top of `cot`, combined with the fixer.
- **Bala's structured prompt `cot_v3`** (relevant tables -> join keys + one-to-many duplicates (DISTINCT/EXISTS) -> plan -> draft -> re-check & modify -> final), same fresh 1,000 train: cot 70.7; **cot+fix 74.8 (+45/-4)**; cot_v3 66.6 (+62/-103); cot_v3+fix 71.0. Making the table/join/duplicate steps explicit hurts this 8B model (shorter, less careful outputs: 389 vs 446 tokens; more failing SQL 99 vs 85). The execution-feedback fixer is again the clear win.
- Running cot vs cot+fix once on dev for both the base model and the RL epoch-1 model.
- **Dev (measured once), execution-feedback fixer:** base Qwen3-8B cot 55.48 -> **cot+fix 58.41 (+2.9; +66/-21)**, repairing 227 answers, non-executing SQL 171 -> 63. RL epoch-1 model cot 59.58 -> **cot+fix 60.69 (+1.1; +35/-18)**, 107 repaired, non-executing 41 -> 15. RL already removed most errors, so the fixer helps it less, but they still stack: **60.69% is the best single-answer result so far** (one generation + one repair call only for failing/empty SQL).

### Bigger single model: Qwen3.6-35B-A3B (base, thinking off; dev measured once; 2026-10-23)
- Bala: use only one model (no DeepSeek in the pipeline). Tested the MoE Qwen3.6-35B-A3B (`qwen3_5_disable_thinking`), with the same CoT + schema v2.
- Greedy **65.06%** (simple 71.0, moderate 58.6, challenging 47.6), 27 non-executing, about 790 output tokens. **+ fixer: 67.14%** (77 repaired, 5 non-executing). Self-consistency (T=0.7): k=1 65.06, k=4 66.36, k=8 66.36; **pass@8 75.62%**.
- Before any RL, it already beats the RL-trained Qwen3-8B (60.7 with fixer) and matches DeepSeek V4.1 Flash. pass@8 is above 75, so 75% is inside its reach if RL and selection can convert coverage into first answers.
- Price (per 1M): prefill 0.45, sample 1.335, train 1.177. Estimated RL cost with linked schema + dynamic sampling about $0.6-0.7/step, so about $150/epoch (MoE is priced by active params). About $8 for these evals.

### Qwen3.8-27B (dense, base, thinking off; dev measured once; 2026-10-23)
- Greedy **67.73%** (simple 73.0, moderate 60.1, **challenging 58.6**), 17 non-executing; **+ fixer 69.36%** (58 repaired, 2 non-executing). Self-consistency T=0.7: k=1 66.75, k=4 68.45, k=8 68.84; **pass@8 75.49%**.
- Best base model so far: +2.7 greedy over Qwen3.6-35B-A3B, and +11 on challenging. Same 248k tokenizer as Qwen3.6-35B-A3B and Qwen3.5-4B (verified identical vocab), so it can serve as an OPD teacher for the 4B. Price per 1M: prefill 0.70, sample 5.60, train 4.10, which makes RL roughly 3-4x the 35B-A3B's cost.

### Schema views + LLM-summarized metadata (arXiv 2505.19988), single model Qwen3.6-35B-A3B (dev, measured once; 2026-11-11)
- Bala: try the paper's ideas with the cheap 35B (Tinker's "Qwen3.5-35B" options are Qwen3.6-35B-A3B and a base-only Qwen3.5-35B-A3B-Base, so I used Qwen3.6-35B-A3B). Everything uses that one model: table linking re-run with it (`dev_links_llm.json`, recall 98.5%; the old Qwen3-8B links are saved as `dev_links_llm_qwen3-8b.json`), column descriptions, SQL and repair.
- `scripts/schema_views.py`: (1) per table, the model turns each column's v2 metadata + profile into a short description (meaning + format) and a long one (literals, casts, values), covering 609 columns in 73 of 75 tables, cached in `data/cache/llm_desc/`; (2) five views: focused/full schema x minimal (short) / maximal (short + long), plus focused + original v2 metadata; (3) one greedy CoT SQL per view + one execution-feedback repair; (4) majority vote over result sets (ties: focused_v2, full_max, focused_max, full_min, focused_min).
- Per view (with repair): focused_min 65.51, **focused_max 66.88**, full_min 65.19, **full_max 66.88**, focused_v2 66.56 (single-view full v2 + fixer earlier: 67.14, noise about 1 pt). **5-view vote: 68.06%** (simple 73.5, moderate 61.0, challenging 55.9). Any view correct: 73.92%.
- Takeaways: LLM-written descriptions are as good as our hand-built v2 metadata, with minimal (short) descriptions about 1.4 pts worse than maximal. Voting across schema views (5 calls) beats temperature self-consistency (66.36 with 8 calls), but adds only about +1 over the best single view; the gap to 75% is still about 7 pts. One long pause during `full_min` sampling (Tinker or network) didn't affect results.

### Our label cleaning vs BIRD-Platinum (2026-11-18, analysis only)
- BIRD-Platinum (Thinking Machines / UIUC Kang lab, `uiuc-kang-lab/ReViSQL`, `data/bird-plat-2.5k-v1.json`): 2,463 BIRD-train questions audited by o3 + experts. `question_id` = index into BIRD `train.json` (so it equals our qid); 631 questions and 470 evidence entries were rewritten. Downloaded to `data/external/bird_platinum/` (gitignored). Script: `scripts/compare_bird_platinum.py`, compared by execution: "TM: original gold wrong" means their gold SQL returns a different result than the original BIRD gold.
- Their labels change the original result on **926 / 2,463 (37.6%)**.

| | we kept original gold | we relabeled | we sent to review | we excluded (broken DB/gold) |
|---|---|---|---|---|
| TM: original gold OK (1,537) | **1,353** | 59 | 121 | 4 |
| TM: original gold wrong (926) | 166 | **413** | **305** | **42** |

- **Recall of their errors: 760 / 926 = 82%** caught (relabeled, reviewed or excluded); 166 wrong golds slipped through as "kept". **Precision of our flags: 760 / 944 = 81%** of what we changed or dropped was also wrong per TM. Kept labels agree with TM 89% of the time (1,353 / 1,519).
- **Our relabels vs their corrected SQL (EX): 296 / 413 identical results (72%), +18 relaxed (column-subset) matches**; 87.5% of our relabels (413 / 472) are on questions TM also found wrong.
- On the cleaner subset where TM didn't rewrite question or evidence: kept-original agrees 1,100 / 1,151 (95.6%); relabels hit TM-wrong 259 / 275 (94%) and match TM's SQL by EX 233 / 259 (90%).
- Takeaway: our two-judge pipeline finds most of what experts find, and when it relabels it usually lands on the same answer. Its main misses are subtle errors where DeepSeek agreed with the wrong gold (166), and many disagreements involve TM rewriting the question itself, which we never did.
- Designed label-cleaning pipeline v2 (`docs/label_pipeline_v2.md`): BIRD-Platinum as ground truth (1,500 calibration / 963 test), programmatic checks (evidence-SQL consistency, question-shape vs result-shape, literal existence), two decorrelated solver families with and without evidence, audit of every question (not just disagreements), relabel only on cross-family consensus, minimal question rewrites for ambiguous items, thresholds tuned for high keep-precision. Targets: recall >= 90%, precision >= 90%, clean-set agreement >= 92%.

### Label pipeline v2: build + pilot with DeepSeek V4.1 Flash + Inkling-2-Small (2026-11-18, in progress)
- Bala: use two families, DeepSeek V4.1 Flash (renderer `deepseekv4_1`, high reasoning) and Inkling-2-Small at high effort (cookbook renderer `tml_v0`, effort 0.9 = the cookbook's "high" default).
- Updated `third_party/tinker-cookbook` to 28de41e (Release 2026-11-17), which adds `tml_v0`. It needs `tml-renderers>=0.4.1`, which only ships Linux/macOS wheels, so Inkling sampling runs in WSL (`~/ttsql_venv`); everything else stays on Windows.
- `scripts/wsl_sampler.py`: generic resumable batch sampler (request jsonl in, response jsonl out, records prompt/output tokens). Works on Windows too for non-Inkling models.
- `scripts/label_v2.py`: phases split / requests / score / analyze / cost. Platinum split by seed 0: 1,500 calibration, 963 test (test scored once, `--final`). Jobs per question: DeepSeek with evidence (reused v1 rollouts, 4), DeepSeek without evidence (4), Inkling with/without evidence (4 + 4), and one blind audit of the gold SQL per family (prompt modeled on the Platinum error categories; returns sql_wrong / evidence_wrong / question_ambiguous / unanswerable + corrected SQL). Solvers use the profiled list_v2 schema. All SQL is executed and clustered by result set; flag and relabel rules are measured against Platinum (precision, recall, keep-correctness, fix EX agreement).
- Pilot: first 100 calibration questions, to measure real token cost before asking for the full calibration run.
- Setup notes: the first WSL install pulled CUDA torch (multi-GB, very slow), so I stopped it and installed CPU-only torch first (`torch 2.15.0+cpu`, `tinker 0.39.1`, `tml-renderers 0.4.2`, cookbook editable). Verified the Inkling prompt carries "Thinking effort level: 0.9". `scripts/run_inkling.sh <set>` runs the three Inkling jobs in WSL.
- **Pilot (100 calibration questions), cost $3.66** (DeepSeek no-evidence solve $1.18, DeepSeek audit $0.95, Inkling with/without-evidence solves $0.55 + $0.58, Inkling audit $0.40). Inkling at high effort writes short answers (about 1.1k output tokens per 4 rollouts); 3-5 of 400 rollouts hit the 8k cap. Projected: 1,500 calibration about $55, all 2,463 Platinum about $90.
- Pilot vs Platinum (40 of 100 labels wrong; 35 questions had question or evidence rewritten by the experts, 19 of them among the wrong ones). Small sample, so only directional:
  - Per-rollout agreement with Platinum is about 60% for all four solver configs (with evidence: DeepSeek 61.2, Inkling 60.0; without: 62.0, 58.5).
  - Flag rules: v1-like (DeepSeek with evidence <= 2 of 4) precision 0.68 / recall 0.85; **all 16 rollouts match gold <= 8: precision 0.70 / recall 0.93, kept labels 93.6% correct**; either audit says wrong: 0.73 / 0.83; both audits: 0.78 / 0.73.
  - Relabel from the cross-family alternative cluster alone matches Platinum's SQL only 37-47% (50-68% when the question wasn't rewritten). So a judge step that picks between candidates (incl. audit fixes) is still needed, and rewritten questions need their own path.

### Inkling-2-Mini on BIRD dev (1 rollout, measured once; 2026-11-21)
- Bala: evaluate Thinking Machines' new Inkling-2-Mini (26B-A5B MoE) on dev, one rollout per question. Same setup as the DeepSeek reference: `compare_prompts.py --split dev --variants cot:list_v2 --model thinkingmachines/Inkling-2-Mini --renderer tml_v0 --max-tokens 16384`, greedy, thinking effort 0.9 (high), run in WSL.
- First run scored 0%: the 2026-11-17 cookbook mapped Inkling-2-Mini to the Inkling-1 tokenizer (o200k) and the model produced garbage. Updated `third_party/tinker-cookbook` to 8bf7dd6 (after Release 2026-11-20), which maps it to h200k; re-ran.
- **EX 56.06%** (860 / 1,534; simple 63.6, moderate 45.9, challenging 40.7). 175 non-executing, mostly the 137 answers that hit the 16k-token cap (greedy reasoning loops); mean output 3,264 tokens.
- Context: Qwen3-8B base 55.5, Qwen3-8B + RL 59.84, Qwen3.6-35B-A3B 65.06, Qwen3.8-27B 67.73, DeepSeek V4.1 Flash 66.49. Inkling-2-Mini is about level with the base Qwen3-8B, and its truncations cost about 9 points of coverage.
- Why the 137 truncations: not prompt length (truncated prompts average 5.2k tokens, same as correct ones; max 11k). 120 of 123 truncated outputs end in a repetition loop (e.g. "Need maybe mention 'No X filter'. Good." for every column of a wide table), worst on formula_1 and card_games. Example: `docs/inkling2_mini_truncated_rollout.md` (dev q3, loop starts 8% in). Re-sampling q3: greedy loops; T=0.6 8/8 correct, T=1.0 8/8 correct, so greedy decoding causes the loops.
- **Retry of the 674 failed questions at T=0.6, 4 samples each** (Bala's request; `scripts/score_resampled.py`, outputs in `data/inkling_mini/`): 370 / 2,696 samples correct (13.7%); **158 / 674 solved by at least one sample** (simple 85/337, moderate 54/251, challenging 19/86). Of the 175 greedy errors, 72 now solved (104 of 700 samples still hit the cap); of the 499 greedy wrong answers, 86 solved. Truncation drops from 137/1,534 (greedy) to 124/2,696 samples.
- Dev with retries (not a clean 1-rollout number, since only failures were resampled): greedy 56.06 -> **62.78 with the first retry sample** -> **66.36 if any of the 4 retries counts** (an oracle pick, like pass@k).
- **Full dev at T=0.6, 4 rollouts per question** (Bala's request; `data/inkling_mini/dev_t06_resp.jsonl`, scored with `score_resampled.py`): **pass@1 58.60%** (first sample; mean over the 4 samples 58.49), **pass@4 65.91%**. By difficulty pass@1 / pass@4: simple 65.84 / 72.54, moderate 48.49 / 56.68, challenging 44.83 / 53.10. 175 of 6,136 samples still hit the 16k cap (2.9%, vs 8.9% greedy), 250 other SQL errors; mean output 2,677 tokens. So T=0.6 is +2.5 over greedy (56.06), but Inkling-2-Mini stays well below Qwen3.8-27B (67.73 greedy, pass@8 75.49) and Qwen3.6-35B-A3B (65.06).
