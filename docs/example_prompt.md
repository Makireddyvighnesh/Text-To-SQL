# Example prompt: BIRD dev question 197 (toxicology, moderate)

Prompt length: 916 tokens. This is exactly what is sent to Tinker, decoded from the token ids (Qwen3.5 chat template, thinking disabled).

## Prompt

```text
<|im_start|>system
You are an expert SQLite engineer. Given a database schema, an optional hint (evidence) and a question, write one SQLite query that answers the question. Return only the final query inside a ```sql code block.<|im_end|>
<|im_start|>user
Database schema:
-- Table: atom
CREATE TABLE `atom` (
  `atom_id` TEXT NOT NULL,
  `molecule_id` TEXT DEFAULT NULL,
  `element` TEXT DEFAULT NULL,
  PRIMARY KEY (`atom_id`),
  FOREIGN KEY (`molecule_id`) REFERENCES `molecule` (`molecule_id`)
);
--   atom_id: examples ['TR000_1', 'TR000_2', 'TR000_3']; the unique id of atoms
--   molecule_id: examples ['TR000', 'TR001', 'TR002']; identifying the molecule to which the atom belongs; commonsense evidence: TRXXX_i represents ith atom of molecule TRXXX
--   element: examples ['cl', 'c', 'h']; the element of the toxicology;  cl: chlorine  c: carbon  h: hydrogen  o: oxygen  s: sulfur  n: nitrogen  p: phosphorus  na: sodium  br: bromine  f: fluorine  i: iodine  sn: Tin  pb: lead 

-- Table: bond
CREATE TABLE `bond` (
  `bond_id` TEXT NOT NULL,
  `molecule_id` TEXT DEFAULT NULL,
  `bond_type` TEXT DEFAULT NULL,
  PRIMARY KEY (`bond_id`),
  FOREIGN KEY (`molecule_id`) REFERENCES `molecule` (`molecule_id`)
);
--   bond_id: examples ['TR000_1_2', 'TR000_2_3', 'TR000_2_4']; unique id representing bonds; TRxxx_A1_A2: TRXXX refers to which molecule A1 and A2 refers to which atom
--   molecule_id: examples ['TR000', 'TR001', 'TR002']; identifying the molecule in which the bond appears
--   bond_type: examples ['-', '=', '#']; type of the bond; commonsense evidence: -: single bond '=': double bond '#': triple bond

-- Table: connected
CREATE TABLE `connected` (
  `atom_id` TEXT NOT NULL,
  `atom_id2` TEXT NOT NULL,
  `bond_id` TEXT DEFAULT NULL,
  PRIMARY KEY (`atom_id`,`atom_id2`),
  FOREIGN KEY (`atom_id`) REFERENCES `atom` (`atom_id`) ON DELETE CASCADE ON UPDATE CASCADE,
  FOREIGN KEY (`atom_id2`) REFERENCES `atom` (`atom_id`) ON DELETE CASCADE ON UPDATE CASCADE,
  FOREIGN KEY (`bond_id`) REFERENCES `bond` (`bond_id`) ON DELETE CASCADE ON UPDATE CASCADE
);
--   atom_id: examples ['TR000_1', 'TR000_2', 'TR000_3']; id of the first atom
--   atom_id2: examples ['TR000_2', 'TR000_1', 'TR000_3']; id of the second atom
--   bond_id: examples ['TR000_1_2', 'TR000_2_3', 'TR000_2_4']; bond id representing bond between two atoms

-- Table: molecule
CREATE TABLE `molecule` (
  `molecule_id` TEXT NOT NULL,
  `label` TEXT DEFAULT NULL,
  PRIMARY KEY (`molecule_id`)
);
--   molecule_id: examples ['TR000', 'TR001', 'TR002']; unique id of molecule; "+" --> this molecule / compound is carcinogenic '-' this molecule is not / compound carcinogenic
--   label: examples ['+', '-']; whether this molecule is carcinogenic or not

Evidence: single-bonded molecules refers to bond_type = '-' ; average number of oxygen atom = AVG(element = 'o')

Question: Calculate the average number of oxygen atoms in single-bonded molecules.<|im_end|>
<|im_start|>assistant
<think>

</think>


```

## Model output

```text
```sql
SELECT AVG(o_count) AS avg_oxygen_atoms
FROM (
    SELECT a.element, COUNT(*) AS o_count
    FROM atom a
    JOIN bond b ON a.molecule_id = b.molecule_id
    WHERE a.element = 'o' AND b.bond_type = '-'
    GROUP BY a.molecule_id
);
```
```

## Gold SQL

```sql
SELECT AVG(oxygen_count) FROM (SELECT T1.molecule_id, COUNT(T1.element) AS oxygen_count FROM atom AS T1 INNER JOIN bond AS T2 ON T1.molecule_id = T2.molecule_id  WHERE T2.bond_type = '-' AND T1.element = 'o'  GROUP BY T1.molecule_id) AS oxygen_counts
```

Result: correct
