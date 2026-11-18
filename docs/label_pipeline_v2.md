# Label-cleaning pipeline v2 (design, 2026-11-18)

## Why v1 fell short (measured against BIRD-Platinum, 2,463 expert-audited train questions)
| v1 failure | Count | Root cause |
|---|---|---|
| Wrong gold kept | 166 | "Keep" if DeepSeek matched gold on 3-4 of 4 rollouts, but DeepSeek often makes the **same mistake** as gold (same reading of the evidence or question), so the agreement isn't independent evidence. Nothing audited the kept 61%. |
| Relabeled a correct gold | 59 | One model family proposed the new SQL, so a confident judge plus a majority of one model wasn't enough to justify a change. |
| Relabel differs from expert fix | 99 | Mostly questions the experts **rewrote** (ambiguous or flawed wording). We only ever changed SQL or evidence, never the question. |
| Good question dropped | 121 | Judge hit the token cap or gave low confidence; the GLM cross-check removed anything it didn't confirm. |

## Key change: calibrate on ground truth
BIRD-Platinum gives expert labels for 2,463 train questions (`question_id` = our qid). Split it **1,500 calibration / 963 held-out test**. Every stage and threshold below is tuned on calibration only, and the final pipeline is scored once on the test split (precision and recall of "label is wrong", plus EX agreement of corrected SQL). The 2,463 then get the expert labels directly in the training set; v2 is applied to the other ~5k.

## Pipeline v2
**Stage 0: programmatic checks (free, all questions).** These flag questions; they don't drop them.
- Gold result empty, all-NULL, errors or times out; `LIMIT` without `ORDER BY` (from v1).
- Evidence-SQL consistency: literals and formulas in the evidence that don't appear in the gold SQL (e.g. evidence `'Maybe'` missing from the SQL); columns named in the evidence but unused.
- Question-shape vs result-shape: "how many" but no COUNT/SUM or more than 1 row; "percentage" without `* 100`; "list the names" but the result is numeric ids; "which/who" returning more than 1 column of ids; "the most/highest" with no ORDER BY/MAX.
- Literal existence: every string literal in the gold SQL must exist in the DB column (FTS5 value index), else a likely case or spelling error (e.g. `'comedy'` vs `'Comedy'`).

**Stage 1: independent solvers, decorrelated (all questions).**
- Two model families (e.g. DeepSeek V4.1 Flash + GLM-5.3-Flash), 4 rollouts each.
- Each also solves **without the evidence**: if no-evidence answers agree among themselves but differ from gold, the evidence is a suspect.
- A question is "agreed" only if **both families** match gold. One family agreeing no longer keeps it, which targets the 166 misses.

**Stage 2: audit every question, not just disagreements.** A blind auditor prompt, modeled on the BIRD-Platinum categories. Given question, evidence, schema, gold SQL and gold result, it answers each of:
(a) does the SQL answer the question as literally asked, (b) is the question ambiguous or flawed, (c) is the evidence wrong, (d) is it unanswerable from the schema.
It runs with two families. The Platinum post reports o3 alone had 90.6% precision but only 24.5% recall, so the audit is one *signal* combined with Stages 0-1, never the only gate.

**Stage 3: correction by consensus.** For anything flagged by Stages 0-2:
- Candidate fixes = clusters of execution results across both families' rollouts + the judge's own SQL.
- **Relabel only if two families independently produce the same result** and a judge confirms it against the gold. Single-family fixes go to review, which targets the 59 bad relabels.
- If the auditor says the question is ambiguous: **rewrite the question minimally** so it unambiguously matches the verified SQL, instead of dropping it (this is how the experts fixed 26% of questions). Re-verify by solving the rewritten question blind; keep it only if solvers now agree. This targets the 99 + 121.

**Stage 4: decision rule, tuned on calibration.**
- Combine all signals (programmatic flags, solver agreement per family, audit verdicts and confidence) in a small logistic or rule model, with thresholds chosen to hit, for example, **≥95% precision on "keep"** while maximizing recall of wrong labels.
- Outputs: keep / relabel (with SQL and optionally a rewritten question) / review.

## Targets (on the Platinum test split)
- Wrong-label recall ≥90% (v1: 82%), flag precision ≥90% (v1: 81%).
- Corrected-SQL EX agreement with experts ≥85% (v1: 72%).
- Clean-set agreement with experts ≥92% (v1: 82.8%; raw BIRD: 70.9%).

## Cost (rough)
Two families × 4 rollouts × (with and without evidence) on ~9k questions, plus two audits per question: about **$150-250** at Flash-tier prices. Calibrate first on the 1,500 (~$40) to see whether the targets are reachable before running everything.
