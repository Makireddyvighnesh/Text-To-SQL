# Group 3 failure analysis (82 failures, Qwen3-8B, thinking off, CoT prompt, list schema)

DBs in this group: donor, world_development_indicators (wdi), movielens, retail_complains, genes, beer_factory,
restaurant, food_inspection_2, soccer_2016, codebase_comments, shakespeare, european_football_1, food_inspection,
movies_4, shipping, cookbook. Root causes were checked with read-only queries where it mattered (value case, CAST
behaviour, ties, timings).

## 1. Category counts (primary category)

| category | count | % of 82 |
|---|---|---|
| schema_linking_wrong_table (column taken from the wrong table/alias, or a table that does not exist) | 11 | 13.4 |
| value_literal_mismatch (case, missing value, format) | 10 | 12.2 |
| output_columns_extra_or_missing (incl. concat vs separate name columns) | 9 | 11.0 |
| join_error (fan-out, extra join, missing join, FK-id column used as a name) | 7 | 8.5 |
| distinct_duplicates (COUNT(*) where COUNT(DISTINCT entity) was needed, or the reverse) | 7 | 8.5 |
| filter_condition_wrong (dropped/misplaced condition, broken anti-join, global vs per-entity subquery) | 7 | 8.5 |
| identifier_quoting (new: unquoted `transaction`, spaces turned into `_`) | 6 | 7.3 |
| ordering_limit_ties | 4 | 4.9 |
| date_time_handling (CAST AS DATE, DATE() built from unpadded parts) | 4 | 4.9 |
| aggregation_grouping | 3 | 3.7 |
| evidence_misread | 3 | 3.7 |
| question_ambiguous_or_gold_questionable (primary) | 3 | 3.7 |
| schema_linking_wrong_column | 2 | 2.4 |
| arithmetic_casting | 2 | 2.4 |
| eval_timeout_false_negative (new: pred is correct, timed out under load) | 2 | 2.4 |
| evidence_ignored | 1 | 1.2 |
| sql_execution_error (syntax) | 1 | 1.2 |
| **total** | **82** | 100 |

Execution errors in total: 19 failures raised an OperationalError (11 wrong table/alias, 6 quoting, 1 syntax, 1 missing join)
and 8 timed out. About a third of the group never produced a result set.

## 2. Per-category examples and root causes

### schema_linking_wrong_table (11): qids 3267, 3237, 3158, 2211, 2184, 2095, 2340, 6208, 6213, 6214, 611
- 3237 / 3158 (donor): `projects.title`, but `title` exists only in `essays`. The model assumes "project title" belongs to `projects`.
- 3267 (donor): joins a made-up `teachers` table. Its reasoning says "(not explicitly listed, but inferred from the schema)", while `teacher_prefix` is in `projects`.
- 6208 / 6214 / 6213 (food_inspection_2): alias collision. `e` = employee, `e2` = establishment, then `e.dba_name` / `e.risk_level`. 6213 also puts 'Bob Benson' into `first_name`.
- 2184 `Country.CountryName` (the column is in Indicators), 2340 `movies.genre` (it is in movies2directors), 611 `Repo.RepoId` (it is in Solution), 2095 SeriesNotes instead of CountryNotes, 2211 Indicators instead of CountryNotes.
- Root cause: the model picks the table by what the entity is "about", not by which table block actually lists the column. Step 6 "Re-check" does not catch it. Single-letter aliases that share a first letter make it worse.

### value_literal_mismatch (10): qids 2130, 2502, 2508, 1736, 1673, 1716, 1675, 1727, 2743, 8838
- restaurant (5 failures): every value is stored lowercase ('northern california', 'sonoma county', 'el dorado county',
  'lake tahoe', 'peking duck restaurant'), and the schema examples are lowercase, but the model title-cases them. In 1727 the evidence
  itself gave `label = 'peking duck restaurant'` and the model capitalised it anyway.
- 1675: 'northern california' is not among the three shown examples (the column has 9 distinct values), so the model guessed 'bay area'.
- 2502 'metabolism' vs stored 'METABOLISM'. 2508 'transcription factors' vs 'Transcription factors'.
- 2130: the evidence paraphrases the value ("European & Central Asian is the name of the region"); the model copies it
  although the schema example shows 'Europe & Central Asia'. 2743: the evidence writes '2005/07/30', the schema says YYYY-MM-DD.
- 8838: `city` holds 'San Francisco', 'S.F.' and 'SAN FRANCISCO'; the target row uses 'SAN FRANCISCO'.
- Root cause: literals are taken from the question or evidence wording instead of being matched to stored values. The model
  ignores the case pattern in the examples, and with only 3 examples per column the needed value is often not visible.

### output_columns_extra_or_missing (9): 2137, 1963, 433 (extra ORDER BY metric), 6160, 5268, 349 (name concat vs separate), 2220, 2093, 2494
- 2137 / 1963 / 433: the model returns the value it ranked by (MaxValue, Age, popularity) next to the asked-for name.
- 6160: the model concatenates `first_name || ' ' || last_name`; the gold and the evidence want two columns. 5268 / 349 are the reverse (the relabeled gold concatenates).
- 2093 / 2494 / 2220: the gold adds or reshapes columns that the question barely implies (see section 5).
- Root cause: "Return only what is asked" is in the prompt, but the model still treats the ranking metric as part of the answer.
  The full-name convention is inconsistent across labels.

### join_error (7): 3304, 310, 8800, 8779 (fan-out / extra join), 1796, 2008 (FK id column named like a value), 461 (missing join)
- 1796 / 2008 (soccer_2016): `Player.Country_Name` and `Player.Batting_hand` are INTEGER FKs, but the model compares them to 'Australia' and 'Left-hand bat'.
  The schema already says `INTEGER, foreign key -> Country.Country_Id`, so the model is misled by the column name.
- 8779: joins `inspections` on business_id only and puts the date filter on inspections, so rows multiply (5 vs 2). 3304: the join to donations duplicates students_reached.
- 461: filters on `gender.gender` without joining `gender`.
- Root cause: no habit of checking join cardinality, and the model trusts column names over declared types and FKs.

### distinct_duplicates (7): 2248, 2282, 2313, 6167, 8930, 2133 (missing DISTINCT); 2977 (wrong DISTINCT)
- 2248 "how many users": COUNT(*) over u2base gives 166871 rating rows, but there are 4309 users. 2282 / 2313 / 6167 / 8930 are the same pattern.
- 2977: COUNT(DISTINCT Scene) gives 7, but scene numbers restart in each act, so the right count is 16.
- Root cause: the model counts rows of the joined fact table instead of distinct entity keys.

### filter_condition_wrong (7): 2338, 2258, 2505, 2509, 2044, 1940, 8929
- 2258: drops "among the most rated" entirely. 2044: "won by wickets" never checks that the team was Match_Winner.
- 2509: an anti-join written as `LEFT JOIN ... WHERE i.Type != 'Physical'`, where NOT EXISTS was needed (also 'Motorprotein' vs 'Motorproteins').
- 8929: puts `cook_min < 20` in WHERE, so the percentage denominator shrinks, although the evidence counts all recipes.
- 1940: `Match_Id = (first match overall)` instead of that player's first match.
- 2338: "greatest ratings" should be `rating = 5`; the model wrote ORDER BY instead.

### identifier_quoting (6): 5242, 5285, 5301, 5307 (`transaction` unquoted), 284, 258 (`Date_received`, `Complaint_ID`)
- The schema lists the table as `### Table Name: transaction` without quotes. Columns with spaces are back-quoted in the schema,
  but the model rewrote them with underscores. The SQL is otherwise correct in at least 4 of the 6.

### ordering_limit_ties (4): 645 (LIMIT 1 where 2 rows tie on max), 2775 (5-way tie at count 1, so the gold is arbitrary), 2272 (LIMIT 5 applied to movies rather than to actors), 5294 (LIMIT 2 on the max side; the min side is never computed)

### date_time_handling (4): 5628, 5656, 247 (`CAST(x AS DATE)`), 326 (`DATE(year||'-'||month||'-'||day)` returns NULL because the parts are unpadded)
- Verified: in SQLite, `CAST('2016-01-08' AS DATE)` gives the integer 2016. Then `BETWEEN '2016-01-01' AND '2016-12-31'` is always false,
  which explains the 0/NULL results. In two of these the evidence itself says `CAST(ship_date AS DATE) = 2016`.

### aggregation_grouping (3), evidence_misread (3), arithmetic (2), others
- 3244: per-row tip ratios instead of SUM/SUM. 297: GROUP BY client.year instead of client. 3010: SUM(Scene) with a fan-out denominator.
- 3205: "Max(item_quantity)" turned into SUM per item. 3026: count(act) turned into COUNT(DISTINCT Act). 3291: the model adds `WHERE title='ABC Read'`, which makes the evidence formula 100%.
- 626: integer division, `(a-b)/b*100` gives 300 vs 300.15. 2984: an unrequested ROUND(...,2).
- 3279 (evidence_ignored): drops the `for_honoree = 't'` condition and the donations join. 2751: `CROSS JOIN` placed after GROUP BY (syntax error).
- eval_timeout_false_negative: 3254 and 2219 return exactly the gold rows when re-run (5.2 s and 2.4 s; gold 2219 itself takes 32 s).
  The 30 s timeout under parallel load marked them wrong. Six other donor/wdi "timeouts" were wrong anyway (3218, 3205, 3244, 2211 checked).

## 3. Would profiling metadata have helped?

Likely fixed with richer column info (full value lists for low-cardinality columns, a case pattern, or "which column contains this question literal"):
- 1673, 1675, 1716, 1727, 1736 (restaurant: lowercase values, 'northern california' not shown)
- 2502, 2508 (case of Function/Class values); 2130 (full Region list shows 'Europe & Central Asia')
- 8838 (literal-to-column lookup: the address row's city is 'SAN FRANCISCO')
- 3237, 3158 (literal lookup: the project title is found only in `essays.title`)
- 2505 (Phenotype top values show 'Conditional phenotypes', so "not conditional" is not `!= '?'`)

**Total likely: 12 / 82 (15%).** Partial: 2509 ('Motorproteins'), 326 (month/day min-max showing unpadded ints): 2 more.
Not helped: the other 68. The information was already in the schema (2743's date format, the FK types in 1796/2008), or the error is structural
(joins, DISTINCT, quoting, output shape, superlatives).

## 4. Top 5 generic fixes (ranked by plausible fixes in this group)

1. **Column-ownership check + no invented tables (approx. 11-12 fixed: 3237, 3158, 3267, 2184, 2340, 611, 6208, 6213, 6214, 2095, possibly 2211).**
   Prompt: "In Re-check, for every `alias.column` confirm that the column is listed under that exact table's block. If it is not, find the table that
   lists it and join through the declared foreign keys. Never use a table that is not in the schema. Use distinct multi-letter aliases
   (emp, est, insp), never two aliases that start with the same letter."
   Schema format: add a compact "column -> tables" index for non-key columns at the top.
2. **Literal matching to stored values (approx. 10-11 fixed: 1673, 1675, 1716, 1727, 1736, 2502, 2508, 2130, 8838, 2743, +2509).**
   Prompt: "Copy string literals in the exact case and format of the column's example values, even if the question or evidence spells them differently.
   If examples are all lowercase or all uppercase, write the literal the same way. If the value you need is not among the examples, do not substitute a
   different example; use `LOWER(col) = LOWER('x')` or `LIKE`."
   Schema format: list all distinct values for TEXT columns with 30 or fewer distinct values, and add a case tag (e.g. `case: lower`).
3. **Entity counting and fan-out (approx. 9-10 fixed: 2248, 2282, 2313, 6167, 8930, 2133, 3218, 3304, 8779, 8800).**
   Prompt: "'How many X' means `COUNT(DISTINCT <X's key>)`, never COUNT(*) over a joined fact table. If a join to a one-to-many table is only
   used as a filter, use `EXISTS`/`IN` instead of JOIN so sums and counts are not multiplied. Only use COUNT(DISTINCT col) on a column that
   identifies the entity (not on per-parent numbering like scene/act numbers)."
4. **Identifier quoting (6 fixed: 5242, 5285, 5301, 5307, 284, 258).**
   Prompt: "Wrap in double quotes any identifier that contains spaces or punctuation, or that is an SQL keyword (transaction, order, group, match,
   date, ...), exactly as written in the schema, e.g. `"transaction"`, `"Date received"`. Never replace spaces with underscores."
   Schema format: print names already quoted (`### Table Name: "transaction"`).
5. **SQLite date and arithmetic rules (approx. 6 fixed: 5628, 5656, 247, 326, 626, 2984).**
   Prompt: "SQLite has no DATE type: never `CAST(x AS DATE)`. Filter years with `strftime('%Y', col) = '2016'` or `col LIKE '2016%'`. Compute day
   differences with `julianday(a) - julianday(b)`. Do not build dates by concatenating unpadded parts. Multiply by 1.0 or CAST AS REAL before
   dividing. Do not ROUND unless asked. These rules override evidence that suggests CAST AS DATE."

Runner-up rules: (6) "Do not output the value you ORDER BY or aggregate unless asked; for 'which/who' return only the identifying column"
(about 3-4: 2137, 1963, 433, 8800). (7) "An INTEGER FK column named like a value (Country_Name, Batting_hand) holds ids; join to the referenced
table to filter by text" (3: 1796, 2008, 461). (8) "Superlatives ('most rated', 'highest', 'least') must be implemented, with ties kept
via `= (SELECT MAX(...))` instead of LIMIT 1" (4: 2258, 645, 5294, 2272). Separately from the prompt, raise or serialize the eval timeout for donor/wdi:
2 correct predictions (3254, 2219) were scored wrong.

## 5. Gold wrong or question genuinely ambiguous: 14 / 82

- 3291: the gold percentage (ABC Read rows / all project rows) does not measure "% of counties"; the metric is odd.
- 2211: "series of Austria" can mean CountryNotes (gold) or Indicators (pred); both are reasonable.
- 2220: the gold uses UNION ALL to stack a count on top of names; the answer shape cannot be inferred.
- 2093: "list the countries ... with a note": the gold also returns the note Description.
- 2323: "got the least ratings" can mean rating = 1 (gold) or the fewest ratings (pred).
- 349 (relabel): the evidence says full name = first, middle, last; the gold concatenates them into one column.
- 5268 (relabel): "full name = First Last": concatenated vs two columns is ambiguous, and the convention is inconsistent with 6160.
- 2504 (relabel): the gold invents 4 output columns (total, positive, negative, pct).
- 2494 (relabel): the question asks for functions; the gold adds both gene IDs and the correlation.
- 2505 (relabel): the gold applies an arbitrary ROUND(...,2), so an exact-precision answer cannot match.
- 1940: the gold ignores "first match" (ORDER BY DOB DESC LIMIT 1 over all of that player's matches).
- 594: the gold returns the made-up string 'SolutionID18' instead of the id.
- 2775 (relabel): a 5-way tie at count 1, so LIMIT 1 is arbitrary and the gold depends on GROUP BY order.
- 2751 (relabel): the gold's 5-column output (code, name, count, pct, total) is not specified by the question.

Also note 3254 and 2219: the predictions are correct, and the failure is a timeout artifact, not a label issue.
