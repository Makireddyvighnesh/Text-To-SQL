# Qwen3-8B failure analysis (2026-10-22)

**Setup:** Qwen3-8B, thinking off, 7-step CoT prompt, list-style schema, greedy decoding. The analysis set is 1,000 clean **train** questions stratified over 68 DBs (dev stays held out). Result: **67.2% EX, 328 failures.** The failures were split by DB into 4 groups of 82 and analyzed by 4 Opus 5.5 (medium) subagents, who verified root causes with read-only queries. Per-group reports: `group1.md` to `group4.md`.

## Taxonomy (primary category, all 328)

| Category | Count | % | Main patterns |
|---|---:|---:|---|
| **Identifier quoting / SQL won't run** | 63 | 19% | Table names with spaces or hyphens unquoted in our schema text (`Sales Orders`, `voice-actors`, `current-terms`), keyword names (`group`, `transaction`), MySQL functions (`YEAR()`), unescaped `'`, two statements, ambiguous columns |
| **Value / format mismatch** | 43 | 13% | Literal case or spelling (`'METABOLISM'`, all-lowercase restaurant values), **numbers stored as TEXT** (`'$1,234'`, `'US$57,500.00'`) compared or sorted raw, date formats (`CAST(x AS DATE)` returns the year as an integer in SQLite, unpadded `DATE()`) |
| **Schema linking: wrong table or column** | 42 | 13% | `alias.column` on a table that doesn't have it, made-up tables, alias mix-ups |
| **Output shape** | 37 | 11% | Extra helper columns (the ORDER BY or COUNT column), ID instead of name, concatenated vs separate name columns, wrong column order, per-group rows instead of one total |
| **Joins** | 32 | 10% | Joining on one half of a composite key (fan-out), missing bridge table, extra hops |
| Aggregation / grouping | 18 | 5% | Aggregated when a list was asked for, or the reverse |
| Distinct / duplicates | 16 | 5% | `COUNT(*)` where `COUNT(DISTINCT entity)` was needed after a one-to-many join |
| Arithmetic / casting | 15 | 5% | Integer division, ROUND nobody asked for |
| Gold questionable (as primary) | 14 | 4% | See below |
| Filter wrong | 13 | 4% | Dropped condition, subtotal rows not filtered |
| Ordering / ties | 13 | 4% | `LIMIT 1` with ties |
| Evidence ignored / misread | 13 | 4% | Evidence formulas are pseudo-code, not SQL |
| NULL handling | 6 | 2% | |
| Eval timeout false negative | 2 | 1% | Correct SQL that timed out at 30 s under parallel load |
| Other | 1 | 0% | Code fence opened twice |

- **Profiling metadata would likely have fixed 62 of 328 (19%), plus about 12 partial:** value formats, top or all values for low-cardinality TEXT columns, numbers-as-TEXT flags, date patterns, null rates, and which column contains a question literal.
- **Gold wrong or question ambiguous: 55 of 328 (17%)** across groups, as primary or secondary. These are mostly relabels with columns nobody asked for or arbitrary ROUND and tie handling, plus an inconsistent "full name" convention (one concatenated string vs two columns). That is a label-cleaning follow-up, not a prompt problem.
- **A schema-format bug of ours:** table names with spaces or hyphens weren't quoted in `### Table Name:` headers or FK targets (column names were). This affects 4 train DBs (airline, disney, legislator, regional_sales) and **0 dev DBs**. Quoting alone turned 18 of 22 group-1 failures and 7 of 15 group-2 failures into matches.

## Proposed prompt v2 (generic, nothing question-specific)

**Schema-format changes**
1. Quote every non-plain identifier everywhere (table headers, FK targets, keyword-named columns) exactly as it must appear in SQL.
2. Profiling per column, following arXiv 2505.19988:
   - all values for TEXT columns with 30 or fewer distinct values (exact case)
   - a "numeric stored as TEXT" flag with the stored pattern (e.g. `'$1,234'`)
   - the date/time pattern (e.g. `YYYY-MM-DD HH:MM:SS`, `m/d/yy`)
   - null %, and min/max for numbers and dates
3. Mark composite primary keys as one unit and list FK join paths per table.

**System-prompt rules (added to the Re-check step)**
- Copy table and column names exactly as shown, quotes included; never turn `-` or spaces into `_`.
- Use SQLite only: `strftime`, never `YEAR()`; no `CAST(... AS DATE)`; one statement; escape `'` as `''`.
- Every `alias.column` must be listed under that exact table.
- Match literal values to the stored case and format shown in the schema; if unsure, use `LIKE` or `LOWER()`.
- Clean numbers stored as TEXT (`REPLACE` `$` and `,`, then `CAST AS REAL`) before comparing, sorting or aggregating.
- Return exactly the columns asked for, in the question's order. No helper or sort columns. A name rather than an ID for who/which questions. One row for a single total or average.
- "How many X" after a one-to-many join means `COUNT(DISTINCT X key)`. Use `EXISTS`/`IN` for tables used only as filters. Join on every column of a composite key.
- Use real division (`* 1.0`) and don't round unless asked.
- Evidence formulas are pseudo-code: follow their meaning, not their syntax.

**Deliberately left out:** "return all tied rows instead of LIMIT 1". BIRD's gold mostly uses `ORDER BY ... LIMIT 1`, so this rule would likely lower the score.

## Measurement plan (avoids overfitting dev)
1. Build v2 in two parts, A = schema changes and B = rule changes, so each is measured separately.
2. Choose among variants on a **fresh** 1,000-question train sample (seed 1), not the analyzed one.
3. Run each finalist once on dev. Report dev, never tune on it.
4. Raise the gold timeout used for scoring; rollouts stay at 30 s.
