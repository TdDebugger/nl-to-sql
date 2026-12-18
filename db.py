import sqlite3
from pathlib import Path

from sql_guard import validate_sql

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DB_PATH = BASE_DIR / "store.db"

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS customers (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    city TEXT NOT NULL,
    segment TEXT NOT NULL,
    signup_date TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    unit_price REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY,
    customer_id INTEGER NOT NULL,
    product_id INTEGER NOT NULL,
    quantity INTEGER NOT NULL,
    total_amount REAL NOT NULL,
    status TEXT NOT NULL,
    order_date TEXT NOT NULL,
    FOREIGN KEY (customer_id) REFERENCES customers(id),
    FOREIGN KEY (product_id) REFERENCES products(id)
);
"""

SEED_CUSTOMERS = [
    (1, "Aarav Mehta", "Bengaluru", "consumer", "2026-01-14"),
    (2, "Maya Nair", "Mumbai", "enterprise", "2026-02-03"),
    (3, "Rohan Das", "Kolkata", "consumer", "2026-03-19"),
    (4, "Priya Kapoor", "Delhi", "smb", "2026-04-27"),
    (5, "Kabir Sen", "Siliguri", "consumer", "2026-06-11"),
    (6, "Ananya Roy", "Hyderabad", "enterprise", "2026-07-08"),
]

SEED_PRODUCTS = [
    (1, "Mechanical Keyboard", "Electronics", 75.00),
    (2, "USB-C Hub", "Electronics", 40.00),
    (3, "Desk Lamp", "Home Office", 35.00),
    (4, "Ergonomic Chair", "Furniture", 250.00),
    (5, "Notebook Set", "Stationery", 15.00),
    (6, "Monitor Stand", "Furniture", 60.00),
]

SEED_ORDERS = [
    (1, 1, 1, 2, 150.00, "completed", "2026-10-05"),
    (2, 2, 4, 1, 250.00, "completed", "2026-10-12"),
    (3, 3, 2, 3, 120.00, "completed", "2026-10-18"),
    (4, 1, 6, 1, 60.00, "shipped", "2026-11-02"),
    (5, 4, 3, 2, 70.00, "completed", "2026-11-08"),
    (6, 5, 5, 4, 60.00, "pending", "2026-11-15"),
    (7, 2, 1, 1, 75.00, "completed", "2026-11-22"),
    (8, 6, 4, 2, 500.00, "completed", "2026-12-01"),
    (9, 3, 5, 2, 30.00, "cancelled", "2026-12-05"),
    (10, 4, 2, 2, 80.00, "shipped", "2026-12-10"),
]


def init_db(db_path: str | Path = DEFAULT_DB_PATH, reset: bool = False) -> Path:
    """Create tables and seed sample e-commerce data if empty."""
    target = Path(db_path).resolve()
    conn = sqlite3.connect(target)
    try:
        if reset:
            conn.executescript(
                """
                DROP TABLE IF EXISTS orders;
                DROP TABLE IF EXISTS products;
                DROP TABLE IF EXISTS customers;
                """
            )
        conn.executescript(SCHEMA_SQL)

        existing = conn.execute("SELECT COUNT(*) FROM customers").fetchone()[0]
        if existing == 0:
            conn.executemany(
                "INSERT INTO customers (id, name, city, segment, signup_date) VALUES (?, ?, ?, ?, ?)",
                SEED_CUSTOMERS,
            )
            conn.executemany(
                "INSERT INTO products (id, name, category, unit_price) VALUES (?, ?, ?, ?)",
                SEED_PRODUCTS,
            )
            conn.executemany(
                "INSERT INTO orders (id, customer_id, product_id, quantity, total_amount, status, order_date) VALUES (?, ?, ?, ?, ?, ?, ?)",
                SEED_ORDERS,
            )
        conn.commit()
    finally:
        conn.close()
    return target


def get_schema_description(db_path: str | Path = DEFAULT_DB_PATH) -> str:
    """Return CREATE TABLE statements to ground the NL-to-SQL LLM prompt."""
    target = Path(db_path).resolve()
    if not target.exists():
        raise FileNotFoundError(f"Database file not found: {target}")

    readonly_uri = f"{target.as_uri()}?mode=ro"
    conn = sqlite3.connect(readonly_uri, uri=True)
    try:
        rows = conn.execute(
            """
            SELECT sql
            FROM sqlite_master
            WHERE type = 'table' AND name NOT LIKE 'sqlite_%' AND sql IS NOT NULL
            ORDER BY name
            """
        ).fetchall()
        return "\n\n".join(row[0] for row in rows)
    finally:
        conn.close()


def execute_readonly(
    sql: str,
    db_path: str | Path = DEFAULT_DB_PATH,
    max_rows: int = 100,
) -> dict:
    """Validate SQL and execute it against a read-only SQLite connection."""
    safe_sql = validate_sql(sql)
    target = Path(db_path).resolve()
    if not target.exists():
        raise FileNotFoundError(f"Database file not found: {target}")

    # Path.as_uri() ensures valid file:///C:/... formatting on Windows.
    readonly_uri = f"{target.as_uri()}?mode=ro"
    conn = sqlite3.connect(readonly_uri, uri=True)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only = ON;")
        cursor = conn.execute(safe_sql)
        columns = [desc[0]
                   for desc in cursor.description] if cursor.description else []
        raw_rows = cursor.fetchmany(max_rows + 1)
        truncated = len(raw_rows) > max_rows
        rows = [dict(row) for row in raw_rows[:max_rows]]
        return {
            "sql": safe_sql,
            "columns": columns,
            "rows": rows,
            "row_count": len(rows),
            "truncated": truncated,
        }
    finally:
        conn.close()


if __name__ == "__main__":
    path = init_db()
    print(f"Initialized database at: {path}\n")
    print(get_schema_description(path))
    sample = execute_readonly(
        "SELECT c.name, o.total_amount, o.status FROM orders o "
        "JOIN customers c ON o.customer_id = c.id "
        "ORDER BY o.total_amount DESC LIMIT 3",
        path,
    )
    print("\nTop 3 orders:", sample["rows"])
