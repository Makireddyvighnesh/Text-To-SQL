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

PROMPTS = {"direct": DIRECT_SYSTEM_PROMPT, "cot": COT_SYSTEM_PROMPT}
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
