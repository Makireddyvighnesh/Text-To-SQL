# Proposed prompt: Qwen3-8B, thinking off, CoT, list-style schema

Dev question 197 (toxicology, moderate), 951 tokens, exactly as it would be sent (decoded from token ids).

Schema: one `Table Name:` block per table, one bullet per column with type, primary/foreign keys, and every field from the BIRD description CSVs (full column name, description, value description) plus 3 example values.

```text
<|im_start|>system
You are an expert SQLite engineer. Given a database schema, an optional hint (evidence) and a question, reason step by step in plain text before writing the query. Use exactly these sections:

1. Understanding: restate what the question asks in your own words.
2. Intent and expected output: what the user wants, and exactly which columns (and how many rows) the answer should return. Return only what is asked, no extra columns.
3. Relevant schema: the tables, columns, join keys and literal values needed. Use the evidence and the example values to match exact column names and value formats.
4. Plan: the steps of the query (filters, joins, grouping, ordering, limits, aggregations, type casts for division).
5. Draft SQL: a first version of the query.
6. Re-check: verify every table and column name exists in the schema, joins are correct, the evidence was applied, NULLs and ties are handled, and the output columns match step 2. Fix any problems.
7. Final SQL: the corrected query inside a single ```sql code block. This must be the last code block in your answer. Stop writing immediately after it: no further checks, notes or repeats.<|im_end|>
<|im_start|>user
Database schema:
Table Name: atom
* atom_id (TEXT, primary key): full name: atom id; the unique id of atoms; examples: 'TR000_1', 'TR000_2', 'TR000_3'
* molecule_id (TEXT, foreign key -> molecule.molecule_id): full name: molecule id; identifying the molecule to which the atom belongs; values: TRXXX_i represents ith atom of molecule TRXXX; examples: 'TR000', 'TR001', 'TR002'
* element (TEXT): the element of the toxicology; values:  cl: chlorine  c: carbon  h: hydrogen  o: oxygen  s: sulfur  n: nitrogen  p: phosphorus  na: sodium  br: bromine  f: fluorine  i: iodine  sn: Tin  pb: lead  te: tellurium  ca: Calcium; examples: 'cl', 'c', 'h'

Table Name: bond
* bond_id (TEXT, primary key): unique id representing bonds; values: TRxxx_A1_A2: TRXXX refers to which molecule A1 and A2 refers to which atom; examples: 'TR000_1_2', 'TR000_2_3', 'TR000_2_4'
* molecule_id (TEXT, foreign key -> molecule.molecule_id): identifying the molecule in which the bond appears; examples: 'TR000', 'TR001', 'TR002'
* bond_type (TEXT): type of the bond; values: -: single bond '=': double bond '#': triple bond; examples: '-', '=', '#'

Table Name: connected
* atom_id (TEXT, primary key, foreign key -> atom.atom_id): full name: atom id; id of the first atom; examples: 'TR000_1', 'TR000_2', 'TR000_3'
* atom_id2 (TEXT, primary key, foreign key -> atom.atom_id): full name: atom id 2; id of the second atom; examples: 'TR000_2', 'TR000_1', 'TR000_3'
* bond_id (TEXT, foreign key -> bond.bond_id): full name: bond id; bond id representing bond between two atoms; examples: 'TR000_1_2', 'TR000_2_3', 'TR000_2_4'

Table Name: molecule
* molecule_id (TEXT, primary key): full name: molecule id; unique id of molecule; values: "+" --> this molecule / compound is carcinogenic '-' this molecule is not / compound carcinogenic; examples: 'TR000', 'TR001', 'TR002'
* label (TEXT): whether this molecule is carcinogenic or not; examples: '+', '-'

Evidence: single-bonded molecules refers to bond_type = '-' ; average number of oxygen atom = AVG(element = 'o')

Question: Calculate the average number of oxygen atoms in single-bonded molecules.<|im_end|>
<|im_start|>assistant
<think>

</think>


```

Gold SQL: `SELECT AVG(oxygen_count) FROM (SELECT T1.molecule_id, COUNT(T1.element) AS oxygen_count FROM atom AS T1 INNER JOIN bond AS T2 ON T1.molecule_id = T2.molecule_id  WHERE T2.bond_type = '-' AND T1.element = 'o'  GROUP BY T1.molecule_id) AS oxygen_counts`
