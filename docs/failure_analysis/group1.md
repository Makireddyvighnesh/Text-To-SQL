# Group 1 failure analysis: Qwen3-8B, thinking off, CoT prompt, list schema (82 failures)

Method: I read every question, evidence, gold and pred SQL. Where it helped, I re-ran queries read-only against the
train DBs. The main check: I took each of the 22 identifier syntax errors, put quotes around the table names that
contain spaces, and re-ran the pred. 18 of the 22 then matched gold exactly.

## 1. Category counts

| Primary category | Count | % of 82 |
|---|---:|---:|
| sql_execution_error | 25 | 30.5% |
|   - of which: unquoted table names with spaces (`Sales Orders`, `Air Carriers`, ...) | 22 | 26.8% |
|   - of which: ambiguous unqualified column / invalid window function | 3 | 3.7% |
| join_error (missing bridge table, partial composite key, fan-out, ignored FK) | 9 | 11.0% |
| output_columns_extra_or_missing (code instead of name, extra helper column, wrong shape) | 7 | 8.5% |
| ordering_limit_ties (ORDER BY ... LIMIT 1 when there is a tie for the max/min) | 6 | 7.3% |
| schema_linking_wrong_column | 6 | 7.3% |
| aggregation_grouping (aggregated when the question asked for a list, or the reverse) | 5 | 6.1% |
| filter_condition_wrong (filter made up, or question misread) | 4 | 4.9% |
| schema_linking_wrong_table | 3 | 3.7% |
| value_literal_mismatch (letter case) | 3 | 3.7% |
| distinct_duplicates | 3 | 3.7% |
| arithmetic_casting (integer division, comparing TEXT to a number) | 3 | 3.7% |
| evidence_ignored | 2 | 2.4% |
| null_handling | 2 | 2.4% |
| question_ambiguous_or_gold_questionable (primary) | 2 | 2.4% |
| evidence_misread | 1 | 1.2% |
| date_time_handling | 1 | 1.2% |
| **Total** | **82** | 100% |

## 2. Categories, examples, root causes

### sql_execution_error (25): the schema text drops the quotes the model needs
- 2618, 2682, 2637, 2610, 2644, 2661, 2710, 2670, 2720, 2635, 2715 (regional_sales) and 5868, 5902, 5895, 5894,
  5829, 5841 (airline): the model wrote `FROM Sales Orders`, `JOIN Air Carriers ON ...`, `Sales Team.Region`, and
  got `near "Orders": syntax error`. With the names quoted, **all 17 match gold**.
- 2660: the model made up the alias `StoreLocations."City Name"` by removing the space from the table name. Quoted,
  it matches.
- 2580, 2703, 2584, 5880: same syntax error, but each pred has a second bug:
  - 2580: compares the date as BETWEEN '01-01-2020' AND '31-12-2020', but the data is stored as m/d/yy. It also
    adds an extra MaxDiscount column and uses LIMIT 1.
  - 2703: CAST('1,963.10' AS REAL) gives 1, because of the comma.
  - 2584: gold returns `so.*` (see section 5).
  - 5880: compares `DEST LIKE '%Fort Lauderdale%'` instead of joining Airports.
- 6997, 4575: the column is ambiguous (`ELITEID`, `SurveyID`) because the model left it unqualified in a two-table
  join.
- 2867: puts `OVER (PARTITION BY ...)` inside ORDER BY on a bare expression. That is invalid; the query needs a
  self-join of year 1972 against year 1973.

**Root cause:** the schema format. Column names that contain spaces are backticked (`` `Customer Names` ``), but
table names are not: the header is `### Table Name: Sales Orders` and the FK line is
`foreign key -> Sales Team.SalesTeamID`. The model copies these names exactly as shown. The Re-check step never
catches this. Quoting table names in the schema would plausibly fix 18 of the 82 failures on its own.

### join_error (9): bridge tables, composite keys and FKs ignored
- 8150, 8205, 8208 (sales_in_weather): the model joined `sales_in_weather` to `weather` on `date` alone and skipped
  the `relation` table (store_nbr -> station_nbr). That fans out across all 20 stations: 519 rows instead of 64, and
  timeouts. 8205's evidence even says "match sales and weather by date via relation".
- 2854: `teams JOIN players_teams ON t.year = p.year`, with tmID missing. 2891: coaches joined without
  `year = 1946`, giving 5894 rows instead of 5.
- 6983: `PlayerInfo.ELITEID = weight_info.weight_id`, although the schema shows `weight -> weight_info.weight_id`.
  8312: made up `desert.Continent` instead of the path geo_desert -> encompasses.
- 5135: joined `congress.state` ('Indiana') to `zip_data.state` ('IN'); the two columns store states in different
  formats, so the join returns 0 rows. 2089: COUNT over a join with `tags` fans out, so the denominator counts tag
  rows instead of albums.

**Root cause:** the model picks the join column by name similarity instead of following the FK lines. It does not
know that the tables have composite primary keys (`(tmID, year)`, `(station_nbr, date)`). The schema format does not
mark which tables are bridge/mapping tables.

### output_columns_extra_or_missing (7)
- 8441 and 8217: returned `country.Code` / `ethnicGroup.Country` ('SK') when the question asked for the nation, whose
  name is 'Slovakia'. 5139: returned the CBSA code where gold expects `CBSA_name`.
- 5178: added `COUNT(...) AS bad_alias_count`. 2905: added `p.last_name`, a column that does not exist (it is
  `lastName`).
- 8309: returned one row with two columns (Country1, Country2); gold lists the countries as rows. 4225: put 3
  keywords in 3 columns via self-joins instead of returning 3 rows.

**Root cause:** the instruction "return only what is asked" is too weak. The model adds the value it sorted or
counted by. When a question names an entity, the model returns its ID or code instead of its human-readable name.

### ordering_limit_ties (6)
- 925, 6959, 6260: `ORDER BY diff/weight/percent_change DESC LIMIT 1` when 2, 2 and 20 rows tie for the max/min.
- 2052: the top torrent has 2 tags; LIMIT 1 keeps one. 4033: 4 users tie for the earliest year.
- 950: `course_id = (SELECT course_id ... WHERE diff = MAX)` takes 1 of the several hardest/easiest courses.

**Root cause:** for "the most/highest/least" questions the model always uses ORDER BY + LIMIT 1. The Re-check step
says to handle ties, but the model ignores it.

### schema_linking_wrong_column (6) and schema_linking_wrong_table (3)
- 5549: `mp.menu_page_id` on MenuPage (the column is on MenuItem). 8569: `c.REFID` on Customers (the column is `ID`).
  5522: `Menu.uuid` and `MenuPage.dish_count`; each table actually holds the other column.
- 8521: filtered `GEOID IN (0,1)` when the IDs are customer IDs. 4190: `award_category = 'Best International TV
  Series Award'`; the value is in `award`, and has no " Award" suffix.
- 5496: used `Dish.highest_price` instead of `MAX(MenuItem.price)`, which the evidence gives.
- Tables: 2902 (`race` is in `players`, not `player_allstar`), 6269 (`max_supply` is in `historical`, not `coins`),
  4180 (role 'Helen Lovejoy' is in `Credit`, but the model queried `Award`).

**Root cause:** the model hallucinates a column on whichever table is closest. Its Re-check claims that "every column
exists" without checking. Showing which column holds a literal would fix 5522, 4190 and 4180.

### aggregation_grouping (5)
- 8539 (AVG), 8537 (SUM): the question says "list down the income / inhabitants", but the model collapsed it to one
  number.
- 3830, 3802: COUNT(*) / SUM(review_count) over columns whose values are categorical text ('Low', 'Medium', 'High',
  'Uber'). The answer is the stored value itself.
- 2951: SUM(rebounds) per team when the question asks for the single rebound champion's team.

**Root cause:** the model aggregates when it sees "how many / count / number" in a column name. It does not know
that some "count" columns are categorical buckets.

### filter_condition_wrong (4)
- 6044: added `last_name = 'Purdy'`, which appears nowhere in the input (the real name is Kaleena Mapletoft), so the
  result is NULL.
- 4314: added `role = 'producer'`; the real values are 'animation producer' and 'animation associate producer'.
- 905: "received an A in all courses" became "has at least one A"; the question needed NOT EXISTS.
- 8427: returned St Kitts' own date instead of the date of the country whose GDP is 5x larger.

### value_literal_mismatch (3), evidence_ignored (2), evidence_misread (1)
- 5546: 'puree of split peas...' vs the stored 'Puree of split peas...'. With the case fixed, the pred returns 11 =
  gold.
- 2084 and 2085: 'Kurtis Blow' and 'Millie Jackson' are stored lowercase. The question gives the names lowercase;
  the model title-cased them.
- 5542: the evidence says `sponsor = 'Krogs Fiskerestaurant'`; the model used the question's spelling, 'Krogs Fiske
  Restaurant'.
- 5103: the evidence says `division IS NULL`; the model used `organization = 'No data'`.
- 5476: the evidence says `highest_price` (on Dish); the model used `MenuItem.high_price`.

### distinct_duplicates (3), arithmetic_casting (3), null_handling (2), date_time (1), ambiguous (2)
- 5158: COUNT(*) where it should count distinct cities. 5840: counted flights, not distinct airplanes (`TAIL_NUM`).
  5489: COUNT(DISTINCT dish_id) gives 143; gold, COUNT(*), gives 144 (ambiguous).
- 2816, 8488: integer division `won/(won+lost)` and `pop/pop` give 0. 4614: `AnswerText < 25` on a TEXT column
  compares as strings, so '3' < '25' is false.
- 6285: `ORDER BY low ASC` returns the NULL row first ('2013-04-28'). 4305: divides by COUNT(*) = 369 when the
  evidence says to divide by count(birthdate) = 132.
- 3909: made up a lookup in a `Years` table for "now - year". 8579 and 4030: see section 5.

## 3. Would profiling metadata have helped?

| qid | Likely fixed by richer column info? | What would help |
|---|---|---|
| 5546, 2084, 2085 | Yes | Literal lookup / top values shows the exact case ('Puree of...', 'kurtis blow') |
| 5542 | Yes | Literal lookup: 'Krogs Fiske Restaurant' not found; 'Krogs Fiskerestaurant' is in Menu.sponsor |
| 4190, 4180, 5522 | Yes | "Literal X appears in column T.c" (Award.award, Credit.role, MenuPage.uuid) |
| 3830, 3802 | Yes | Distinct values {Low, Medium, High, Uber} show the column is categorical, not numeric |
| 4314 | Yes | Top values of Credit.role for that person: 'animation producer', ... |
| 6285 | Yes | Null rate of historical.low > 0, so the model adds `IS NOT NULL` |
| 4614 | Yes | "TEXT column holding numeric strings", so the model casts |
| 5135 | Yes | Value formats: congress.state = full names, zip_data.state = 2-letter codes |
| 2580, 2703, 4305, 5840 | Partial | Date format m/d/yy, numbers with thousands commas, 64% null birthdate, the 'Oakland' airport list. Each also has a second error |
| all other 65 | No | Quoting, join structure, ties, output shape and reasoning errors |

**Count: 13 likely fixed, 4 partial, 65 not fixed.** Profiling matters much less here than identifier quoting (18).

## 4. Top 5 generic fixes, ranked by failures plausibly fixed

1. **Quote every identifier in the schema text that is not a plain word: about 18-20 failures.** This is a
   schema-format change. Render headers as ``### Table Name: `Sales Orders` `` and FKs as
   ``foreign key -> `Sales Team`.SalesTeamID``. Also add to the system prompt: *"Copy identifiers exactly as shown,
   including backticks. Any table or column name containing a space, dash or other special character must be
   wrapped in backticks or double quotes, everywhere it appears: FROM, JOIN, ON, and qualified references like
   `` `Sales Orders`.OrderNumber``. Never remove spaces from a name to make an alias. Qualify every column with its
   table or alias when the query joins more than one table."* That covers the 18 verified cases plus 6997 and 4575.
2. **Join-path guidance, plus marking composite keys and bridge tables in the schema: about 9 failures.** Show each
   table's full primary key on one line, e.g. `Primary key: (station_nbr, date)`, and mark mapping tables, e.g.
   `relation: maps store_nbr -> station_nbr`. Prompt: *"Join only along the listed foreign keys. When a table has a
   composite key, join on every key column (e.g. team AND year). If two tables share no FK, go through the table
   that links them. Never join two columns just because their names or meanings look alike."* Covers 8150, 8205,
   8208, 2854, 2891, 6983, 8312, 2089, 5880 and 5135.
3. **Output-shape and tie rules: about 12 failures.** Prompt: *"For 'the most / highest / least X' questions, return
   every row that ties: use `WHERE x = (SELECT MAX(x) ...)`, not ORDER BY ... LIMIT 1, unless the question asks for
   exactly one. Do not add the measure you sorted or counted by, unless the question asks for it. When the question
   asks which entity, return its name column, not its ID or code. When the question says 'list', return one row per
   item, not an aggregate and not values spread across columns."* Covers 925, 6959, 6260, 2052, 4033, 950, 8441,
   8217, 5139, 5178, 8539, 8537. It would partly help 4225 and 8309.
4. **Value-profiling block per column: about 13 failures.** Schema-format change. For TEXT columns show the distinct
   values when there are 20 or fewer (otherwise the top values). Add the null rate when it is above 0, and a
   type/format note ("numeric stored as TEXT", "date m/d/yy", "numbers with commas"). Add a literal-match line for
   each quoted string in the question and evidence (`'Helen Lovejoy' -> Credit.role`). Prompt: *"Copy string
   literals from the evidence verbatim. Otherwise use the exact spelling and case shown in values/examples. If a
   literal is not shown, prefer case-insensitive matching (`LIKE` or `LOWER(col) = LOWER('...')`)."* Covers the 13
   failures listed in section 3.
5. **Typing and arithmetic hygiene: about 7 failures.** Prompt: *"Multiply by 1.0 or CAST AS REAL before any
   division. When comparing a TEXT column with a number, CAST the column. Strip thousands separators
   (`REPLACE(x, ',', '')`) before casting. Add `col IS NOT NULL` when sorting for a min or max. Use the denominator
   the evidence names (e.g. `COUNT(col)`, not `COUNT(*)`). Count `DISTINCT` entities when the question counts
   things (airplanes, cities) rather than rows. Never add a filter value that does not appear in the question or
   evidence."* Covers 2816, 8488, 4614, 6285, 4305, 5158 and 6044, and is a second fix for 2703 and 5840.

## 5. Gold label wrong or question genuinely ambiguous: 8

- **2584**: gold returns `so.*` (16 order columns) plus product and team. The question only names product and sales
  team, and the pred (once quoted) returns those, so gold is questionable.
- **5522**: gold evaluates to NULL; none of the uuids match MenuPage, and Menu has no uuid column. The question
  cannot be answered as labelled.
- **5840**: "number of airplanes that landed" leaves 3 things open: flights or distinct tails, include cancelled
  flights or not, and whether 'Oakland' means OAK or every airport whose name contains Oakland (6 of them). Gold
  picks one of these readings.
- **5489**: "how many dishes" on page 144 can be counted as 144 items or 143 distinct dishes.
- **8427**: the question is garbled, and gold hard-codes `GDP = 1100` instead of computing 5x St Kitts' GDP.
- **8309**: gold lists the two countries as rows; a one-row (Country1, Country2) answer is just as valid.
- **8579**: gold relabel uses `mailings3`, the pred uses `Mailings1_2`; both tables have RESPONSE. The output shape
  is also unspecified.
- **4030**: the relabel adds attribute_name and repeats the percentage on all 16k rows; the intended shape is unclear.

(2715's gold, `CASE WHEN MAX(Population) THEN StoreID END`, relies on a quirk of SQLite's bare-column handling. Its
result still matches the quoted pred, so it does not cause a failure.)
