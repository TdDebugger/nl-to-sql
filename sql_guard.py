import re

FORBIDDEN_KEYWORDS = (
    "INSERT",
    "UPDATE",
    "DELETE",
    "DROP",
    "ALTER",
    "CREATE",
    "REPLACE",
    "TRUNCATE",
    "ATTACH",
    "DETACH",
    "PRAGMA",
    "VACUUM",
    "REINDEX",
    "EXPLAIN",
    "BEGIN",
    "COMMIT",
    "ROLLBACK",
    "SAVEPOINT",
    "RELEASE",
    "GRANT",
    "REVOKE",
)

_FORBIDDEN_PATTERN = re.compile(
    r"\b(" + "|".join(FORBIDDEN_KEYWORDS) + r")\b",
    flags=re.IGNORECASE,
)


class UnsafeSQLError(ValueError):
    """Raised when a generated or user-supplied SQL query violates read-only rules."""


def _strip_code_fences(raw_sql: str) -> str:
    text = raw_sql.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:sql)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    return text.strip()


def validate_sql(raw_sql: str) -> str:
    """Validate that raw_sql is a single read-only SELECT or WITH statement."""
    if not raw_sql or not raw_sql.strip():
        raise UnsafeSQLError("SQL query cannot be empty.")

    cleaned = _strip_code_fences(raw_sql)

    # Mask single-quoted string literals so valid values like 'updated' aren't flagged.
    masked = re.sub(r"'(?:''|[^'])*'", "''", cleaned)

    if "--" in masked or "/*" in masked or "*/" in masked:
        raise UnsafeSQLError("SQL comments are not allowed.")

    # Allow at most one trailing semicolon, then reject any remaining semicolons.
    cleaned = re.sub(r";\s*$", "", cleaned).strip()
    masked = re.sub(r";\s*$", "", masked).strip()

    if ";" in masked:
        raise UnsafeSQLError("Multiple SQL statements are not allowed.")

    if not re.match(r"^(SELECT|WITH)\b", masked, flags=re.IGNORECASE):
        raise UnsafeSQLError("Only read-only SELECT or WITH queries are allowed.")

    match = _FORBIDDEN_PATTERN.search(masked)
    if match:
        raise UnsafeSQLError(
            f"Forbidden SQL keyword detected: {match.group(1).upper()}."
        )

    return cleaned