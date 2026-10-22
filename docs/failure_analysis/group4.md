# Group 4 failure analysis (Qwen3-8B, thinking off, CoT prompt, list schema)

82 failures. DBs in this group: superstore (10), disney (9), human_resources (8), works_cycles (6), college_completion (7), citeseer (6), sales (5), music_platform_2 (5), synthea (5), computer_student (4), chicago_crime (3), shooting (3), university (3), video_games (3), trains (2), craftbeer (1), language_corpus (1).
I checked root causes with read-only queries (value formats, typeof, distinct values, date ranges).

## 1. Category counts (primary category)

| category | count | % of 82 |
|---|---|---|
| numeric_stored_as_text (new: '$1,234' / 'US$57,500.00' / '54,991' / '20.5' TEXT columns compared, sorted or cast as if numeric) | 11 | 13.4% |
| output_columns_extra_or_missing (extra helper columns, concatenated names, column order, wrong shape) | 11 | 13.4% |
| identifier_quoting (new: names with spaces or hyphens left unquoted or renamed to snake_case) | 9 | 11.0% |
| join_error (composite-key fan-out, extra hops, made-up join keys) | 9 | 11.0% |
| aggregation_grouping | 6 | 7.3% |
| schema_linking_wrong_column (column used on a table that does not have it) | 5 | 6.1% |
| arithmetic_casting (integer division, ROUND nobody asked for) | 5 | 6.1% |
| sql_execution_error (unescaped apostrophe, 2 statements, ambiguous column, ORDER BY inside UNION) | 5 | 6.1% |
| schema_linking_wrong_table | 4 | 4.9% |
| value_literal_mismatch | 4 | 4.9% |
| question_ambiguous_or_gold_questionable (as primary) | 4 | 4.9% |
| distinct_duplicates | 3 | 3.7% |
| filter_condition_wrong (subtotal/breakdown rows not filtered) | 2 | 2.4% |
| date_time_handling | 2 | 2.4% |
| evidence_ignored | 1 | 1.2% |
| evidence_misread | 1 | 1.2% |
| **total** | **82** | 100% |

Secondary tags that recur: composite-key fan-out in superstore (secondary in 1, 2, 3, 5, 7), evidence_ignored (3, 13, 14, 57, 61), gold questionable (see section 5).

## 2. Categories, examples, root causes

### numeric_stored_as_text (11): 10, 11, 15, 20, 21, 23, 24, 34, 35, 40, 67 (row index in the jsonl; qids below)
- qid 4717 / 4735 / 4731 (disney): `total_gross` / `inflation_adjusted_gross` are TEXT like '$184,925,485'. The model wrote `> '100000000'` or `CAST(col AS REAL)`, which returns 0 because of the leading '$'. Result was 0.0 every time.
- qid 8949 / 8962 / 8989 (human_resources): salary is 'US$57,500.00'. The model stripped 'US$' but left the comma, so CAST('57,500.00') = 57. In 8989 the monthly salary came out as 14.58 instead of 14583.
- qid 3704 / 3740 (college_completion): `grad_150_rate` and `grad_cohort` are TEXT (typeof = text on all 1.3M rows). `> 20` and `BETWEEN 20 AND 30` compare as text, so the pred returned 5268 rows instead of 2731.
- qid 3751 / 8588: `state_appr_value` and `population` ('54,991') are TEXT, so ORDER BY and MIN use text order ('140.34' < '64.7'). The model picked Pennsylvania instead of New Hampshire, and New City instead of West Pullman.
- qid 8964: the evidence itself says `maxsalary < '100000'`. The model copied it word for word, and a text comparison against 'US$...' is always false.
- **Root cause:** the declared type is TEXT, but the values are formatted numbers. The examples in the schema show the format ('$184,925,485'), but the model does not infer that it must clean the values first. Even when it does, it removes only some of the characters (the '$' but not the ',').

### output_columns_extra_or_missing (11): qid 2414, 8982, 8984, 8983, 7281, 7307, 5448, 7955, 985, 967, 8124
- qid 8984 / 8983: the evidence says "full name = firstname, lastname", but the model concatenated `firstname || ' ' || lastname` into one column. Gold returns 2 columns.
- qid 7281 / 5448 / 967 / 8124 / 985: correct answer, plus an extra column (COUNT(*), the group key or the computed metric) used for ordering or grouping.
- qid 8982: the question asks for "maximum and minimum salary" and the model returned min, max (wrong order). qid 2414: the question asks for one pooled average over east and west, and the model returned one row per region.
- **Root cause:** step 2 of the prompt says "no extra columns", but the model still projects the ORDER BY or GROUP BY expression. It treats "full name" as a single value. It does not keep the column order the question uses.

### identifier_quoting (9): qid 2409, 2373, 2400, 2412, 4670, 4627, 4699, 4718, 4643
- qid 2373 / 2412 / 2400: `JOIN product ON s.Product ID = p.Product ID`, which gives "near ID: syntax error". The schema shows `Product ID` in backticks, but the model dropped them.
- qid 2409: the model renamed the columns to `product_name` / `customer_id` (snake_case).
- qid 4699 / 4643 / 4718 / 4627 / 4670: the table `voice-actors` was written unquoted (`FROM voice-actors`) or as `voice_actors`. The schema header `### Table Name: voice-actors` shows the table name **without** backticks, while column names are shown with backticks.
- **Root cause:** table names in the headers are not quoted, column quoting is not consistent, and the prompt never says to quote identifiers. These failures are easy to fix.

### join_error (9): qid 2413, 2441, 4155, 4146, 4142, 8652, 3497, 3362, 5712
- qid 2413 / 2441 (superstore): `product` has the composite PK (`Product ID`, Region): 5298 rows but only 1862 distinct ids. Joining on `Product ID` alone multiplies rows (count 3100 instead of 962). The schema lists "primary key" on two separate lines, so the model never learns that the key is composite. The same fan-out is a secondary error in 2409, 2373, 2414 and 2384.
- qid 4155 / 4146 / 4142 (citeseer): "papers that cited word X" only needs `content` (paper_id, word_cited_id). The model added a `cites` hop, which changes what the query means.
- qid 3497 / 3362 (video_games): the model invented the join key `game_publisher.game_publisher_id` (the real one is `game_platform.game_publisher_id -> game_publisher.id`) and took `release_year` from the wrong alias.
- qid 8652: `title` is in FBI_Code, but the model joined IUCR and then referenced FBI_Code.title. qid 5712: an unneeded join to `words` timed out.
- **Root cause:** composite keys are not shown, and the model joins tables that the question does not need.

### aggregation_grouping (6): qid 2420, 1473, 1038, 8065, 3320, 699
- qid 3320: "how many publishers have > 3 puzzle games". The model used GROUP BY + HAVING + COUNT, which returns 38 rows of 1 instead of one count. qid 699 has the same pattern and returns an empty set instead of 0.
- qid 1038: the model took a bare `courseLevel` from a GROUP BY p_id, so SQLite picked an arbitrary row. qid 1473 mixed COUNT(*) with a non-aggregated name and no GROUP BY.
- qid 2420: the model used UNION over per-table COUNTs, which returns 3 rows instead of one sum. UNION also removes duplicate counts.
- **Root cause:** the model does not wrap a grouped query in an outer query when the question asks to "count the groups".

### schema_linking_wrong_column (5) / wrong_table (4)
- qid 8971 / 7077 / 8686: the model used `e.educationrequired`, `Employee.EmailPromotion` and `Crime.secondary_description`, but these columns are in another table (position, Person, IUCR).
- qid 2479: it counted DISTINCT case_number when the question asks about officers. qid 7047: it made up `BillOfMaterials.ProductID` and a `Name = 'Bicycle'` filter.
- qid 2346 / 2384 (superstore): it queried only `central_superstore` when the question covers all regions. The data is split into 4 regional tables.
- qid 7081: it used TransactionHistory (dates 2013-07 to 2014-08), but the 2012 rows are only in TransactionHistoryArchive (2011-04 to 2013-07). A min/max profile would have solved this.
- **Root cause:** the model assigns columns to the wrong table (it does not re-check its aliases), and it cannot see table splits or what date range each table covers.

### arithmetic_casting (5): qid 7963, 7946, 1000, 8101, 2466
- qid 7963 / 7946 / 1000: the evidence says "Divide(Sum(rating), Count(...))". The model wrote SUM/COUNT on INTEGER columns and got 4 instead of 4.636. The pred in 7946 matches gold exactly once real division is used.
- qid 8101: `num_students * pct / 100` with integers gives 13373 instead of 13373.76. qid 2466: the model added ROUND(...,2) without being asked.
- **Root cause:** the model follows the evidence pseudo-formula literally and skips the cast that prompt step 4 mentions.

### sql_execution_error (5): qid 7954, 7953 (`'Don't ...'`, apostrophe not escaped); 4151 (two statements); 2473 (`case_number` ambiguous); 8860 (ORDER BY/LIMIT before UNION ALL).

### value_literal_mismatch (4) + evidence_ignored (1)
- qid 5459 / 5399: MiddleInitial is stored in lowercase ('e', 'l', ...). The model used 'E' from the question and got 0 / NULL.
- qid 1442: the evidence and the DB both have 'HPV  quadrivalent' (two spaces). The model collapsed it to one space. qid 1428: the evidence says 'Secondary malignant neoplasm of colon', and the model wrote '... of the colon'.
- qid 1360: the model filtered on PATIENT = '00341a88-...' (a patient id shown in the schema examples, who is Emmy Waelchi) instead of looking up Elly Koss by name.
- **Root cause:** the model normalizes literals (case, whitespace, wording) instead of copying them exactly, and it treats example values as real entity ids.

### Others
- distinct_duplicates (3): qid 3708 (COUNT(*) over a join that fans out by gender and race gives 736, not 34), 709 (non-distinct numerator), 4141.
- filter_condition_wrong (2): qid 3701 / 3710. `institution_grads` holds breakdown rows plus total rows (gender 'B' = both, race 'X' = all, cohort). The model summed every subgroup, giving 491 instead of 105 and 2167 instead of 544.7. Showing distinct values with their meaning would fix this.
- date_time_handling (2): qid 4721 (DD-Mon-YY parsed with fixed substr positions, even though the evidence explains the format), 1394 (compares 'YYYY-MM' with DATE(...) and ignores the month-difference formula in the evidence).
- evidence_misread (1): qid 5442 (an invented SUM(price)/COUNT formula).
- question_ambiguous (4): qid 7352 (sales orders or purchase orders as "shipments"), 7447 (product id or name), 4139, 5380 (COUNT rows or SUM(Quantity) for "how many free gifts").

## 3. Would profiling metadata have helped?

Likely fixes (19):
- numeric-as-text format and "sorts as text" flag: 10/4717, 11/4735, 15/4731, 20/8949, 21/8962, 23/8989, 24/8964, 34/3704, 35/3740, 40/3751, 67/8588 (11)
- min/max date per table: 7081 (1)
- distinct values with their meaning ('B' = both, 'X' = all): 3701, 3710 (2)
- typeof text plus distinct-count hint: 3708 (1)
- case-sensitive distinct values (MiddleInitial lowercase): 5459, 5399 (2)
- exact literal lookup (which column contains the literal, exact spelling and spacing): 1442, 1428 (2)

Partial help (2): 1360 (showing that 'Elly' is in patients.first would steer the model away from using the example id), 8686 (trailing space in 'Northwest ', but the primary error is the wrong column).

Would not help (61): quoting, output shape, join, aggregation, casting and syntax errors, plus the ambiguous items. A schema-format change (composite keys, quoted names) helps several of these, but that is not profiling.

**Profiling likely fixes 19/82 (23%); 21/82 including partial cases.**

## 4. Top generic fixes (ranked by estimated failures fixed)

1. **Numeric-in-TEXT handling (schema + prompt), about 12 fixed** (11 numeric_stored_as_text, plus 3708 as a secondary).
   - Schema: for TEXT columns whose sampled values are numeric-looking, add `numeric-as-text: format '$1,234,567'; use CAST(REPLACE(REPLACE(col,'$',''),',','') AS REAL)`. Generate the expression from the characters actually seen ('US$', '$', ',', '%').
   - Prompt: "If a column's type is TEXT but its examples are numbers or money, never compare, sort, MIN/MAX or SUM it directly, and never compare it to a quoted number. Strip every non-numeric character first (currency symbols, commas) and CAST AS REAL. Do this even if the evidence writes col > '100000'."
2. **Strict output-shape rules, about 11 fixed** (8984, 8983, 8982, 7281, 5448, 967, 8124, 985, 2414, 2420, 8989 secondary).
   - Prompt: "When the evidence or question lists fields as 'A, B' (e.g. full name = first, last), return them as separate columns in that order. Never concatenate them."
   - "Return columns in the order the question mentions them."
   - "Never add a COUNT, metric or grouping key just because you ORDER BY or GROUP BY it."
   - "If the question asks for a single total or average across several tables or groups, return one row (UNION ALL the rows first, then aggregate)."
3. **Identifier and literal hygiene, about 14 fixed** (9 identifier_quoting + 7954, 7953, 4151, 2473, 8860).
   - Schema: render every table and column name in double quotes wherever it appears, including headers (`### Table "voice-actors"`).
   - Prompt: "Copy identifiers exactly as shown, including spaces, hyphens and case. Wrap any name that is not a plain [A-Za-z_][A-Za-z0-9_]* in double quotes. Never rename to snake_case."
   - "Escape a single quote inside a string literal by doubling it (''), e.g. 'Don''t'."
   - "Output exactly one SELECT statement."
   - "Qualify every column with its table alias when more than one table is joined."
   - "In a compound query, put ORDER BY/LIMIT in a subquery: SELECT * FROM (... ORDER BY x LIMIT 1)."
4. **Show composite keys and explicit join paths; check every column against its table, about 10 fixed** (2413, 2441, 3497, 3362, 8971, 7077, 8652, 8686, 7047, plus fan-out secondary in 4 superstore failures).
   - Schema: print composite keys once, e.g. `PRIMARY KEY ("Product ID", Region)`.
   - Schema: add a "Join paths" section such as `east_superstore -> product ON ("Product ID", Region)`.
   - Prompt step 6: "For each alias.column, confirm that the column appears under that alias's table. If a table's key has several columns, join on all of them."
   - Prompt: "Use the fewest tables needed. Don't add a join that neither the question nor the evidence needs."
5. **Real division, no rounding, faithful literals, about 10 fixed** (7963, 7946, 1000, 8101, 2466, 3710 secondary; 5459, 5399, 1442, 1428, 1360).
   - Prompt: "Evidence formulas like DIVIDE(SUM(x), COUNT(y)) describe the meaning, not SQLite syntax. Always multiply by 1.0 or CAST to REAL before dividing, including inside SUM/COUNT/AVG expressions, and don't ROUND unless asked."
   - "Copy literals from the evidence character for character, including case and repeated spaces. Prefer the evidence's literal over the question's wording."
   - "Never use a value from the schema examples as a filter for a named entity. Look the entity up by its name column instead."
   - With profiling, add case-sensitive top values.

Also worth adding (each about 3 to 5 fixed):
- Show "rows include breakdown/total rows" for dimension columns, with value meanings (3701, 3710).
- Prompt: "To count groups that satisfy HAVING, wrap the query: SELECT COUNT(*) FROM (... GROUP BY ... HAVING ...)" (3320, 699).
- Prompt: "Never select a non-aggregated column next to aggregates unless it is in GROUP BY" (1038, 1473).
- Schema: "Tables with the same columns (central/east/south/west_superstore) are region partitions. Use all of them (UNION ALL) unless the question names a region" (2346, 2384).

## 5. Gold wrong or question genuinely ambiguous: 14

- Gold questionable (6):
  - 2420: uses only central and Ship Date, but Corey Roper (CR-12625) appears in 3 regions.
  - 3751: returns 3 columns for a "which school's state" question.
  - 985: uses course_id 11 instead of 16. It happens to give the same answer, but the pred also had extra columns.
  - 1473: count is repeated per row through a window function.
  - 7955: GROUP_CONCAT shape chosen by the relabel.
  - 8860: the relabel picked a 9-column shape.
- Ambiguous (8):
  - 7352: sales or purchase shipments.
  - 7447: product id or name.
  - 7307: should ProductID be returned along with the name?
  - 3739: state-level table or institution-level table.
  - 4141: COUNT or COUNT DISTINCT of words.
  - 4139: "among all the citation" denominator.
  - 5380: count rows or sum quantity.
  - 8065: "average score per university" could mean one overall average or one per university.

qids: 2420, 3751, 985, 1473, 7955, 8860, 7352, 7447, 7307, 3739, 4141, 4139, 5380, 8065.
