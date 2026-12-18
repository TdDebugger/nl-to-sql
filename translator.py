import os
from google import genai

from sql_guard import validate_sql

DEFAULT_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")


def build_prompt(question: str, schema: str) -> str:
    """Create a grounded prompt that forces SQLite read-only SQL output."""
    return (
        "You are an expert SQLite assistant.\n"
        "Translate the user's question into a SINGLE valid, read-only SQLite "
        "SELECT or WITH query using ONLY the tables and columns in the schema below.\n"
        "Rules:\n"
        "- Return ONLY the raw SQL query with no explanation or markdown fences.\n"
        "- Never emit INSERT, UPDATE, DELETE, DROP, ALTER, CREATE, or PRAGMA.\n"
        "- Do not include SQL comments (-- or /* */).\n\n"
        f"Schema:\n{schema}\n\n"
        f"Question: {question.strip()}\n"
        "SQL:"
    )


def translate_to_sql(
    question: str,
    schema: str,
    model: str | None = None,
    client: genai.Client | None = None,
) -> str:
    """Translate a plain-English question into a validated read-only SQL query."""
    cleaned_question = question.strip()
    if not cleaned_question:
        raise ValueError("Question cannot be empty.")

    if client is None:
        api_key = os.getenv("GEMINI_API_KEY")
        if not api_key:
            raise RuntimeError(
                "Set GEMINI_API_KEY environment variable first.")
        client = genai.Client(api_key=api_key)

    prompt = build_prompt(cleaned_question, schema)
    response = client.models.generate_content(
        model=model or DEFAULT_MODEL,
        contents=prompt,
    )
    raw_sql = (response.text or "").strip()
    if not raw_sql:
        raise ValueError("Model returned an empty SQL response.")

    return validate_sql(raw_sql)
