import re

SYSTEM_PROMPT = (
    "You are an expert SQLite engineer. Given a database schema, an optional hint (evidence) and a question, "
    "write one SQLite query that answers the question. Return only the final query inside a ```sql code block."
)


def user_prompt(schema: str, question: str, evidence: str) -> str:
    return f"Database schema:\n{schema}\n\nEvidence: {evidence or 'None'}\n\nQuestion: {question}"


_SQL_BLOCK = re.compile(r"```(?:sql|sqlite)?\s*(.*?)```", re.S | re.I)


def extract_sql(text: str) -> str:
    blocks = _SQL_BLOCK.findall(text)
    sql = blocks[-1] if blocks else text
    return sql.strip().rstrip(";").strip()
