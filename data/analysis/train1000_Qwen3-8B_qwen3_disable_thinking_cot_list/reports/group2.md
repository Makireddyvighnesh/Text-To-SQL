# Group 2 failure analysis (82 failures, Qwen3-8B, thinking off, CoT prompt, list schema)

DBs: legislator 13, hockey 9, car_retails 8, bike_share_1 7, talkingdata 6, movie_platform 5,
book_publishing_company 5, app_store 5, image_and_language 4, law_episode 4, retails 4, olympics 3,
authors 3, movie_3 2, social_media 2, cars 2.

## 1. Category counts (primary category)

| category | count | % of 82 |
|---|---|---|
| sql_execution_error (15 unquoted identifiers, 2 MySQL `YEAR()`) | 17 | 20.7% |
| schema_linking_wrong_table | 10 | 12.2% |
| output_columns_extra_or_missing (incl. full-name format) | 10 | 12.2% |
| join_error (composite key, wrong path, fan-out) | 7 | 8.5% |
| date_time_handling | 6 | 7.3% |
| arithmetic_casting | 5 | 6.1% |
| question_ambiguous_or_gold_questionable (as primary) | 5 | 6.1% |
| null_handling | 4 | 4.9% |
| aggregation_grouping | 4 | 4.9% |
| distinct_duplicates | 3 | 3.7% |
| evidence_ignored | 3 | 3.7% |
| ordering_limit_ties | 3 | 3.7% |
| value_literal_mismatch | 2 | 2.4% |
| schema_linking_wrong_column | 1 | 1.2% |
| evidence_misread | 1 | 1.2% |
| other (bad code fence, no SQL extracted) | 1 | 1.2% |
| **total** | **82** | 100% |

Common secondary tags: null_handling (+3: 1084, 1237, 2569), join_error (+3: 1131, 7709, 9086 filter),
output_columns (+6: 1224, 2569 col order, 4982, 194, 9019, 3130), distinct (+2: 6886, 3130).

## 2. Categories, examples, root causes

### sql_execution_error (17)
- 4823, 4790, 4892, 4822, 4753, 4761, 4765: `JOIN current-terms` / `social-media` unquoted -> `near "-": syntax error`.
- 4817, 4796, 4895, 4876, 4840: model "normalised" the name to `current_terms` / `social_media` / `historical_terms` -> no such table.
- 1084, 1131, 1237 (talkingdata): column `group` (reserved word) unquoted -> `near "group"`.
- 230, 181: `YEAR(hire_date)` copied from the evidence pseudo-code; SQLite has no YEAR().
- Root cause: the schema prints `### Table Name: current-terms` and `* group (TEXT)` bare, and the
  prompt never says identifiers need quoting. Verified: just quoting the identifiers in the 12 legislator
  and 3 talkingdata predictions makes **7 of them match gold** (4823, 4790, 4817, 4892, 4876, 4840, 4765).
  The other 8 have a second bug: extra `type IN ('rep','sen')` drops 6 NULL-type rows (4895); made-up
  exact date `'2005-01-03'` (real value is `2005-01-04`, 4761); wrong columns (4796, 4753); `type != 'sen'`
  used even though the evidence says `class` (4822); NULL group counted as the top group (1084, 1237);
  `app_id = device_id` join (1131).

### schema_linking_wrong_table (10)
- 7799: `shootCatch` taken from Goalies (it is in Master). 7644: `Min` taken from Scoring (it is in Goalies).
  7698: `Pts` from TeamsPost (it is in Teams). 7701: Scoring+SeriesPost used instead of `ScoringSC`.
- 3622: Conference used instead of Journal. 3669: `Author.Name` used, but 'Zuliang Du' exists only in `PaperAuthor.Name` (0 vs 6 rows).
- 1348: `role='teleplay'` put on Credit (Credit has 'teleplay writer'); the value is in `Award.role`.
- 1169: `events_relevant` used instead of `events`. 1284: `Vote.votes` used instead of `Episode.votes`. 4814: `class` looked up in current, but it is in current-terms.
- Root cause: tables with near-duplicate columns or names (Scoring/ScoringSC/Goalies, Author/PaperAuthor,
  Conference/Journal, events/events_relevant, Vote/Episode) and the model picks the first plausible table.
  It never checks which table actually holds the question literal or the hinted column.

### output_columns_extra_or_missing (10)
- 1612, 2542, 823: helper aggregate (`totalValue`, `SUM(...)`, `tweet_count`) added next to the answer.
- 1648: `customerNumber` returned for "which customer" (gold returns customerName). 185: only `fname` given for "Name the CEO".
- 1581, 9132 (gold joins `first||' '||last`) vs 7715 (gold has 2 columns, model joined them): "full name" handled inconsistently by the labels.
- 9019: column order differs and gold also returns duration. 2565: gold also returns App.
- Root cause: step 2 of the prompt says "no extra columns", but the model still adds the column used for
  ORDER BY. It also returns IDs where a name is asked for, and nothing fixes the column order. Several of
  these are label conventions rather than real model errors (see section 5).

### join_error (7)
- 7572, 7534: IMG_OBJ joined to IMG_OBJ_ATT on `OBJ_SAMPLE_ID` only (the composite key also needs `IMG_ID`) -> attributes from other images.
- 6721: lineitem->partsupp joined on partkey only (needs partkey+suppkey) -> 4 rows instead of 1. 6886: path through partsupp instead of `l_suppkey` (fan-out 252058 vs 20292).
- 4961, 4969: `games_competitor.event_id` does not exist / `event.id = games_competitor.games_id`; the bridge `competitor_event` was skipped.
- 1596: `employeeNumber = orderNumber` joined in a derived table (nonsense key).
- Root cause: composite keys and bridge tables are not shown as join paths. The model guesses the
  join from column names.

### date_time_handling (6)
- 9007: `start_date = '8/29/2013'`, but the values are `'8/29/2013 9:08'` (the examples even show this).
- 9015, 9095, 9038: `trip.start_date = weather.date` joins datetime to date -> 0 rows / NULL.
- 9020: `BETWEEN '8/5/2013' AND '12/31/2013'` on M/D/YYYY text (string order) -> 0 rows.
- 148: seconds (`strftime('%s')`) vs days (julianday). The unit is ambiguous.
- Root cause: no rule that the literal or join must match the stored format, and nothing flags
  non-ISO text dates as not sortable.

### arithmetic_casting (5)
- 9086, 3523: integer division (`SUM(duration)/3600`, `(a-b)/c*100`) -> 7981 / 700.
- 136, 6726: `ROUND(...,1/2)` added without being asked -> 17.0 vs 17.0114...
- 2555: `Sentiment_Polarity > '0.5'` compared as text (the column is TEXT holding numbers).

### null_handling (4)
- 1224: NULL gender is the largest group -> returned None (plus an extra count column).
- 126: `COUNT(*)` vs `COUNT(critic)` (41494 vs 545). 781: NULL city included.
- 2569: `NOT IN ('', 'nan', NULL)` is never true -> NULL result.

### aggregation_grouping (4)
- 1569: `GROUP BY ... HAVING COUNT(*)=2` with an outer COUNT missing -> empty set instead of 0.
- 156: AVG over all the director's movies (no GROUP BY) then `ORDER BY popularity LIMIT 1`.
- 1343: `AVG(stars) ... ORDER BY percent LIMIT 1` (ORDER BY applied after the aggregate). 194: per-author argmax done with an always-true HAVING.

### Smaller categories
- ordering_limit_ties (3): 7695 "youngest" sorted ascending on a string-concatenated birth date; 1556 and
  4982 "highest and lowest" written as `ORDER BY DESC LIMIT 2` (gives the top two).
- distinct_duplicates (3): 9406 and 3108 `COUNT(*)` over a 1-to-many join (should be COUNT(DISTINCT film_id/ID));
  2523 `GROUP BY App` collapses apps that have several Installs values (805 vs 809).
- evidence_ignored (3): 7763 hint "wins refer to W" but used COUNT(*) (1 vs 2); 3130 evidence literal
  `'ford maverick'` written as 'Ford Maverick'; 7594 hint says OBJ_CLASS, model used ATT_CLASS and nested aggregates.
- value_literal_mismatch (2): 1611 'Foon Yue Tseng' split as firstName='Foon'; 1600 the evidence's
  `'cancelled'` used as written, but the stored value is 'Cancelled'.
- wrong_column (1): 12 `critic_comments` (a count) used for "critic comments", though the hint says `critic`.
- evidence_misread (1): 6784. other (1): 7709, the final answer opened the code fence twice
  (```` ```sql\n```sql ````), so no SQL was extracted. That draft also joined `Master.playerID` instead
  of `Master.coachID`.
- question_ambiguous/gold as primary (5): 7751 (gold divides by 2), 1058 (gold maps to 'YES'/'NO'),
  209 ("more detailed info" -> gold returns `t.*`), 7593 (image-level vs object-level), 1338 ("for each
  episode" but gold returns one average).

## 3. Would profiling metadata have helped?

Likely yes (**18**): 4761 (real start dates), 1611 (firstName holds 'Foon Yue'), 1600 (full distinct
status list + "case-sensitive"), 9007/9015/9095/9038 (explicit pattern "M/D/YYYY H:MM" vs "M/D/YYYY"),
9020 (flag "text date, not ISO, not sortable"), 1084/1237/1224 (gender/group null rate: 112k NULL group
rows), 126 & 781 (null rates of critic/City), 2555 (flag "numeric values stored as TEXT"), 2523 (App
not unique: distinct count < row count), 3669/3622/1348 ("literal found in PaperAuthor.Name / Journal.FullName / Award.role").
Possibly (**4**): 1169 (row counts events vs events_relevant), 9406/3108 (key cardinality, fan-out), 2569.
No (**60**): quoting, dialect, join-path, output-shape, aggregation logic and label issues. Note that
for the 4 datetime/date join failures, the example values already showed the format; profiling only
helps if paired with an instruction to check formats before comparing.

## 4. Top 5 generic fixes (ranked by plausible fixes in this group)

1. **Quote identifiers in the schema and tell the model to copy them as printed** (~15 errors removed, ~8-9 full fixes; 7 verified).
   Schema: print every table/column name the way it must appear in SQL: `### Table Name: "current-terms"`,
   `* "group" (TEXT)` (quote any name that has characters other than [A-Za-z0-9_] or is a SQL keyword).
   Prompt: "Copy table and column names exactly as shown, quotes included. Never replace `-` with `_`
   or rename identifiers. SQLite dialect only: no YEAR()/MONTH()/DATEDIFF/TOP; use strftime('%Y', col),
   substr(), julianday(). Treat functions written in the evidence (YEAR, DIVIDE, SUBTRACT) as pseudo-code."
2. **Show join paths and add a fan-out rule** (~9: 7572, 7534, 6721, 6886, 4961, 4969, 1596, 9406, 3108).
   Schema: add a "Join keys" block per DB listing every FK as `A.(x,y) = B.(x,y)`, with composite
   keys written as one unit and bridge tables named (`person -> games_competitor -> competitor_event -> event`).
   Prompt: "Join only on the listed key pairs, and use every column of a composite key. When you count
   entities after a one-to-many join, use COUNT(DISTINCT <entity key>)."
3. **Output-shape rules** (~8: 1612, 2542, 823, 1648, 185, 1224, 1556, 4982).
   "Do not output columns used only for sorting or filtering. If the question asks 'which/who X', return X's
   name or title, not its ID, unless the ID is asked for. Return columns in the order the question
   mentions them. 'Highest and lowest' needs two separate subqueries (ORDER BY DESC LIMIT 1 and
   ORDER BY ASC LIMIT 1), not LIMIT 2." Also pick one full-name convention (concat vs separate columns) and
   apply it consistently in labels and prompt.
4. **Value-format discipline for dates and literals** (~8: 9007, 9015, 9095, 9038, 9020, 4761, 1600, 3130).
   Schema: add a detected `format:` per text date column (e.g. `format: M/D/YYYY H:MM (text, not ISO)`).
   Prompt: "Before comparing or joining two columns, check their example formats. If one holds datetimes and
   the other dates, compare on the date part (`a LIKE b || ' %'` or substr). Never use BETWEEN or </>
   on non-ISO text dates. Do not invent exact dates; use LIKE 'YYYY%' when only a year is given. String
   literals must match the stored case and spelling, even when the evidence writes them differently."
5. **Profiling: NULL rates, numeric-as-text flags and a literal locator** (~9: 1084/1237 together with fix 1, 1224, 126, 781, 2555, 3669, 3622, 1348).
   Schema: add `nulls: 37%` for nullable columns, a `numeric stored as TEXT -> CAST(col AS REAL)` flag,
   and a "Question literals found in:" line (e.g. `'Zuliang Du' -> PaperAuthor.Name`). Prompt: "Exclude
   NULLs when ranking or listing categories. COUNT(col) skips NULLs and COUNT(*) does not. Never put NULL
   inside NOT IN."

Close runner-up, arithmetic (5: 9086, 3523, 136, 6726, 2555): "Multiply by 1.0 before any division.
Never ROUND or format unless the question asks for it. Percentage = x * 100.0 / y."
Small one: make SQL extraction tolerate a doubled code fence (7709).

## 5. Gold wrong or question genuinely ambiguous (19)

7751 (gold /2, unexplained), 7715 and 1581, 9132 (inconsistent full-name convention), 1556 (gold picks the max-quantity
row and adds columns), 9019 (gold adds duration and a different column order), 1058 (YES/NO mapping not
asked), 148 (time unit unspecified), 209 ("more detailed information" -> t.*), 230 (gold adds the middle
initial), 194 (gold adds author columns), 2565 (gold adds App), 2569 (gold column order is the reverse of the question),
7593 (image vs object level), 7594 (AVG(IMG_ID) does not answer the question), 1338 ("for each episode" vs
one value), 1343 (odd interpretation), 6784 (odd evidence and gold), 4982 (one-row vs two-row shape).
Excluding these, about 63 of the 82 are real model errors.
