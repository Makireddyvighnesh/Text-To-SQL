# Inkling-2-Mini failures on BIRD dev (T=0.6, first sample; 2026-11-21)

Run: `data/inkling_mini/dev_t06_resp.jsonl` (CoT + schema v2, effort 0.9, 16k cap). Pass@1 58.60%, so **635 of 1,534 failed**.
Buckets come from `scripts/analyze_failures.py` (result shape vs gold, error message); per-question detail in
`data/inkling_mini/dev_t06_resp.scored.failures.json`.

## 1. Where the 635 failures fall

| Bucket | Count | Share |
|---|---|---|
| Single value, different (filter / formula / aggregation) | 142 | 22.4% |
| Same row count, different values (wrong column, grouping, tie-break) | 126 | 19.8% |
| Different rows (filter / join logic) | 71 | 11.2% |
| Empty result where gold has rows (mostly literal case or wrong date source) | 51 | 8.0% |
| Too many rows (superset of gold: ties, no LIMIT, broader filter) | 48 | 7.6% |
| SQL error: non-SQLite function copied from evidence (`DIVIDE` 25, `YEAR`/`year` 13, `MULTIPLY` 2, `MONTH` 1), misused aggregate 4, ambiguous column 2 | 48 | 7.6% |
| Extra or missing output columns, same rows | 47 | 7.4% |
| Truncated: reasoning loop, no SQL | 42 | 6.6% |
| Too few rows (subset of gold) | 24 | 3.8% |
| Numeric rounding / precision | 19 | 3.0% |
| Timeout 7, syntax 6, no such column 3, percent x100 1 | 17 | 2.7% |

Fail rate by database: thrombosis_prediction 60%, formula_1 54%, card_games 46%, toxicology 42%, california_schools 42%,
debit_card_specializing 39%, financial 39%, codebase_community 36%, student_club 35%, european_football_2 33%, superhero 20%.

## 2. Reading 12 random failures from the four largest buckets

**Gold label wrong or question ambiguous (5-7 of 12):**
- 1222: "how many male patients" — gold counts Laboratory rows (320); pred counts patients (7). Pred is the literal answer.
- 389: question asks for card *names*; gold returns `id`.
- 515: question asks for the *formats* (plural); gold's `LIMIT 1` keeps one.
- 832: "tallest superhero" — two heroes tie at the max height; gold's `LIMIT 1` keeps one, pred returns both.
- 118: pred follows the evidence's amount-weighted formula; gold counts accounts instead.
- 1496, 927: debatable (group by segment vs by customer; casting the TEXT lap speed before sorting).

**Real model errors (5-7 of 12):**
- 817: literal case, `'blue'`/`'male'` where the data has `'Blue'`/`'Male'` (the schema profile shows the values).
- 1501: ignored the evidence (date from `yearmonth`) and filtered `transactions_1k.Date` instead.
- 617: filtered the post's creation date instead of the comment's.
- 1264: `LIKE '%APS%'` broadened an exact diagnosis filter.
- 447: misread "expansion commander type" and queried the wrong table.

## 3. Main causes

1. **Semantic mistakes in filters, joins, aggregations (about 60% of failures).** Wrong column or table, ignoring the evidence, wrong grouping or tie handling. A sizable share of these are disagreements with a questionable gold label (5-7 of 12 in the sample above), which no model can fix.
2. **Copying evidence pseudo-functions into SQL (about 7%).** BIRD evidence writes formulas like `DIVIDE(...)` and `YEAR(...)`; Mini pastes them literally. An execution-feedback fixer, or one prompt line, should recover most of these.
3. **Reasoning loops (6.6%).** Still present at T=0.6; mostly on wide tables.
4. **Literal-value case and format (part of the 8% empty results).**
5. **Output-shape differences (about 11%):** extra or missing columns (7.4%) and rounding (3%). Some of these would pass a relaxed grader.
