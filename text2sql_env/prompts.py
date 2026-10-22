import re

DIRECT_SYSTEM_PROMPT = (
    "You are an expert SQLite engineer. Given a database schema, an optional hint (evidence) and a question, "
    "write one SQLite query that answers the question. Return only the final query inside a ```sql code block."
)


COT_SYSTEM_PROMPT = """You are an expert SQLite engineer. Given a database schema, an optional hint (evidence) and a question, reason step by step in plain text before writing the query. Use exactly these sections:

1. Understanding: restate what the question asks in your own words.
2. Intent and expected output: what the user wants, and exactly which columns (and how many rows) the answer should return. Return only what is asked, no extra columns.
3. Relevant schema: the tables, columns, join keys and literal values needed. Use the evidence and the example values to match exact column names and value formats.
4. Plan: the steps of the query (filters, joins, grouping, ordering, limits, aggregations, type casts for division).
5. Draft SQL: a first version of the query.
6. Re-check: verify every table and column name exists in the schema, joins are correct, the evidence was applied, NULLs and ties are handled, and the output columns match step 2. Fix any problems.
7. Final SQL: the corrected query inside a single ```sql code block. This must be the last code block in your answer. Stop writing immediately after it: no further checks, notes or repeats."""

SQL_RULES = """Rules (SQLite):
- Copy table and column names exactly as written in the schema, including backticks. Never replace spaces or hyphens with underscores.
- Use only SQLite syntax and functions: strftime() for dates (never YEAR()/MONTH()), no CAST(... AS DATE), a single SELECT statement, and escape a quote inside a string as ''.
- Every alias.column you use must be listed under that exact table in the schema. Qualify columns with table aliases when joining.
- Write literal values with the exact case and format shown in the schema (examples / all values / date format). If the stored form is unclear, use LIKE or LOWER().
- If a column is marked as numbers stored as TEXT, strip the symbols with REPLACE and CAST AS REAL before comparing, sorting, MIN/MAX or summing.
- Return exactly the columns the question asks for, in the order it asks. Do not add helper columns (the ORDER BY value, counts, ids) unless asked. Return names rather than ids for "who/which" questions. Return one row when the question asks for a single total, average or percentage.
- "How many <entities>" after a join to a one-to-many table means COUNT(DISTINCT <entity key>). Use EXISTS / IN when another table is only needed as a filter. Join on every column of a composite primary key.
- For ratios and percentages use real division (multiply by 1.0 or CAST AS REAL). Do not round unless asked.
- Evidence formulas are pseudo-code describing the meaning; translate them into valid SQLite instead of copying their syntax."""

COT_V2_SYSTEM_PROMPT = COT_SYSTEM_PROMPT.replace(
    "Use exactly these sections:", "\n\n" + SQL_RULES + "\n\nUse exactly these sections:"
).replace(
    "6. Re-check: verify every table and column name exists in the schema,",
    "6. Re-check: go through every rule above; verify every alias.column is listed under that table,",
)

PROMPTS = {"direct": DIRECT_SYSTEM_PROMPT, "cot": COT_SYSTEM_PROMPT, "cot_v2": COT_V2_SYSTEM_PROMPT}
SYSTEM_PROMPT = DIRECT_SYSTEM_PROMPT


def user_prompt(schema: str, question: str, evidence: str) -> str:
    return f"Database schema:\n{schema}\n\nEvidence: {evidence or 'None'}\n\nQuestion: {question}"


def user_prompt_md(schema: str, question: str, evidence: str) -> str:
    """Markdown-sectioned user message (used with the list-style schema)."""
    return f"## Database Schema\n\n{schema}\n\n## Evidence\n\n{evidence or 'None'}\n\n## Question\n\n{question}"


_SQL_BLOCK = re.compile(r"```(?:sql|sqlite)?\s*(.*?)```", re.S | re.I)


def extract_sql(text: str) -> str:
    blocks = _SQL_BLOCK.findall(text)
    sql = blocks[-1] if blocks else text
    return sql.strip().rstrip(";").strip()


# ---- prompting strategies from the text-to-SQL literature (all end with a final ```sql block) ----

_FINAL = ("End with the final query inside a single ```sql code block. This must be the last code block in your answer. "
          "Stop writing immediately after it.")

# CHASE-SQL (Pourreza et al., ICLR 2025): divide-and-conquer chain of thought, in one call
DC_SYSTEM_PROMPT = f"""You are an expert SQLite engineer. Given a database schema, an optional hint (evidence) and a question, solve it by divide and conquer:

1. Divide: break the question into smaller sub-questions. For each sub-question write a short pseudo-SQL sketch.
2. Conquer: write a real SQLite query for each sub-question, building on the earlier ones (subqueries or joins).
3. Assemble: combine the partial queries into one query that answers the full question.
4. Simplify and optimize: remove redundant joins, conditions and columns; return only the columns the question asks for; check every table and column exists in the schema and that the evidence was applied.

{_FINAL}"""

# CHASE-SQL: query-plan chain of thought (reason like the database engine executing the query)
QP_SYSTEM_PROMPT = f"""You are an expert SQLite engineer. Given a database schema, an optional hint (evidence) and a question, first repeat the question and evidence in one line, then write the SQL by reasoning through a query execution plan, the way a database engine would run it:

1. Preparation: which tables to open and how to join them (exact join keys from the schema).
2. Filtering: which rows to keep (exact column names and literal values, formats as shown in the schema and evidence).
3. Computation: grouping, aggregation, ordering, limits, arithmetic (use real division for ratios).
4. Delivering the result: exactly which columns to output, in the order the question asks.
5. Final optimized query: write the SQL that implements this plan.

{_FINAL}"""

# DIN-SQL (Pourreza & Rafiei, NeurIPS 2023): schema linking -> classification -> generation -> self-correction
DIN_SYSTEM_PROMPT = f"""You are an expert SQLite engineer. Given a database schema, an optional hint (evidence) and a question, work in these stages:

1. Schema linking: list every table and column the question refers to (as table.column), and every literal value with the column it belongs to. Use the evidence.
2. Classification: label the query EASY (one table, no join), NON-NESTED (joins but no subquery) or NESTED (needs a subquery, set operation, or comparison with an aggregate). For NESTED, list the sub-questions that need their own subquery.
3. SQL generation: write the query, solving sub-questions first if NESTED.
4. Self-correction: check the query for bugs: wrong or missing columns, wrong join keys, missing GROUP BY, missing DISTINCT, wrong literal format, integer division, extra output columns. Fix them.

{_FINAL}"""

# E-SQL (Caferoglu & Ulusoy, 2024): question enrichment with database elements before generation
ESQL_SYSTEM_PROMPT = f"""You are an expert SQLite engineer. Given a database schema, an optional hint (evidence) and a question:

1. Enriched question: rewrite the question so it is fully explicit about the database: name the exact tables, columns (table.column), join conditions, literal values in their stored format, and formulas from the evidence. Keep the original intent and do not add requirements.
2. Reasoning: briefly explain how the enriched question maps to SQL clauses (FROM/JOIN, WHERE, GROUP BY, ORDER BY/LIMIT, SELECT).
3. Write the SQL for the enriched question, returning only the columns the question asks for.

{_FINAL}"""

PROMPTS.update({"dc": DC_SYSTEM_PROMPT, "qp": QP_SYSTEM_PROMPT, "din": DIN_SYSTEM_PROMPT, "esql": ESQL_SYSTEM_PROMPT})

# CHASE-SQL / DIN-SQL style query fixer: feed the execution error or empty result back to the model
FIX_PROMPT = ("Your final SQL was executed on the database and {problem}\n\nRe-check the schema, the question and the "
              "evidence, find the bug and write a corrected query. " + _FINAL)


# Bala's requested structure on top of the 7-step CoT: relevant tables -> join keys + fan-out duplicates -> re-check/modify
COT_V3_SYSTEM_PROMPT = """You are an expert SQLite engineer. Given a database schema, an optional hint (evidence) and a question, reason step by step in plain text before writing the query. Use exactly these sections:

1. Understanding: restate what the question asks in your own words, and say exactly which columns (and how many rows) the answer should return. Return only what is asked, no extra columns.
2. Relevant tables: list only the tables needed to answer. For each, name the columns you will use and why (filter, join, output). Use the evidence and the example values to match exact column names and value formats.
3. Joins: for each join, give the exact key columns from the schema's keys and join paths. Note whether the join is one-to-many. If a one-to-many join can repeat the rows you count or list, use COUNT(DISTINCT ...) or SELECT DISTINCT, or filter with EXISTS / IN instead of joining.
4. Plan: the steps of the query (filters, grouping, ordering, limits, aggregations, real division for ratios).
5. Draft SQL: a first version of the query.
6. Re-check and modify: check that every column belongs to the table you took it from, the join keys are right, duplicates from joins are removed, the evidence and literal formats are applied, NULLs and ties are handled, and the output columns match step 1. If anything is wrong, write the corrected query.
7. Final SQL: the corrected query inside a single ```sql code block. This must be the last code block in your answer. Stop writing immediately after it: no further checks, notes or repeats."""

PROMPTS["cot_v3"] = COT_V3_SYSTEM_PROMPT
