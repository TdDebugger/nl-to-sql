from fastapi.testclient import TestClient
import pytest

from api import create_app
from db import execute_readonly, init_db
from sql_guard import UnsafeSQLError, validate_sql
from translator import translate_to_sql


class FakeResponse:
    def __init__(self, text: str):
        self.text = text


class FakeModels:
    def __init__(self, reply: str):
        self.reply = reply
        self.last_call = None

    def generate_content(self, model: str, contents: str):
        self.last_call = {"model": model, "contents": contents}
        return FakeResponse(self.reply)


class FakeClient:
    def __init__(self, reply: str):
        self.models = FakeModels(reply)


def test_validate_sql_allows_select_and_with():
    select_q = "SELECT id, name FROM customers"
    cte_q = (
        "WITH big AS (SELECT * FROM orders WHERE total_amount > 100) "
        "SELECT COUNT(*) FROM big"
    )
    assert validate_sql(select_q) == select_q
    assert validate_sql(cte_q) == cte_q


def test_validate_sql_strips_fences_and_trailing_semicolon():
    fenced = "```sql\nSELECT id FROM products;\n```"
    assert validate_sql(fenced) == "SELECT id FROM products"


def test_validate_sql_allows_forbidden_words_inside_string_literals():
    query = "SELECT * FROM orders WHERE status = 'delete'"
    assert validate_sql(query) == query


@pytest.mark.parametrize(
    "bad_sql",
    [
        "",
        "DROP TABLE orders",
        "DELETE FROM customers WHERE id = 1",
        "SELECT * FROM orders; DROP TABLE orders",
        "SELECT * FROM orders -- comment",
        "PRAGMA table_info(orders)",
    ],
)
def test_validate_sql_blocks_unsafe_queries(bad_sql: str):
    with pytest.raises(UnsafeSQLError):
        validate_sql(bad_sql)


def test_translate_to_sql_uses_injected_client_and_sanitizes_output():
    fake = FakeClient("```sql\nSELECT name FROM products;\n```")
    sql = translate_to_sql(
        question="List all product names",
        schema="CREATE TABLE products (id INTEGER, name TEXT);",
        model="gemini-3.5-flash-lite",
        client=fake,
    )
    assert sql == "SELECT name FROM products"
    assert fake.models.last_call["model"] == "gemini-3.5-flash-lite"
    assert "List all product names" in fake.models.last_call["contents"]


def test_translate_to_sql_blocks_unsafe_model_output():
    fake = FakeClient("DROP TABLE customers;")
    with pytest.raises(UnsafeSQLError):
        translate_to_sql("Delete everything",
                         "CREATE TABLE customers (id INT);", client=fake)


def test_translate_to_sql_requires_api_key_without_client(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="GEMINI_API_KEY"):
        translate_to_sql("Count orders", "CREATE TABLE orders (id INT);")


def test_db_seed_is_idempotent(tmp_path):
    db_file = tmp_path / "test.db"
    init_db(db_file)
    init_db(db_file)

    customers = execute_readonly(
        "SELECT COUNT(*) AS cnt FROM customers", db_file)
    orders = execute_readonly("SELECT COUNT(*) AS cnt FROM orders", db_file)
    assert customers["rows"][0]["cnt"] == 6
    assert orders["rows"][0]["cnt"] == 10


def test_health_and_schema_endpoints(tmp_path):
    app = create_app(db_path=tmp_path / "api.db")
    with TestClient(app) as client:
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"
        assert health.json()["db_ready"] is True

        schema = client.get("/schema")
        assert schema.status_code == 200
        text = schema.json()["schema"]
        assert "customers" in text
        assert "products" in text
        assert "orders" in text


def test_sql_endpoint_executes_readonly_and_truncates(tmp_path):
    app = create_app(db_path=tmp_path / "api.db")
    with TestClient(app) as client:
        res = client.post(
            "/sql",
            json={"sql": "SELECT id FROM orders ORDER BY id", "max_rows": 2},
        )
        assert res.status_code == 200
        body = res.json()
        assert body["row_count"] == 2
        assert body["truncated"] is True
        assert body["rows"] == [{"id": 1}, {"id": 2}]


def test_sql_endpoint_rejects_unsafe_and_invalid_sql(tmp_path):
    app = create_app(db_path=tmp_path / "api.db")
    with TestClient(app) as client:
        blocked = client.post("/sql", json={"sql": "DROP TABLE orders;"})
        assert blocked.status_code == 400

        missing_table = client.post(
            "/sql", json={"sql": "SELECT * FROM ghost_table"})
        assert missing_table.status_code == 400
        assert "SQLite error" in missing_table.json()["detail"]


def test_ask_endpoint_success_and_error_mapping(tmp_path):
    def fake_ok(_question: str, _schema: str) -> str:
        return (
            "SELECT c.name, o.total_amount FROM orders o "
            "JOIN customers c ON o.customer_id = c.id "
            "ORDER BY o.total_amount DESC LIMIT 1"
        )

    app_ok = create_app(db_path=tmp_path / "ok.db", translator=fake_ok)
    with TestClient(app_ok) as client:
        res = client.post(
            "/ask", json={"question": "Who placed the biggest order?"})
        assert res.status_code == 200
        body = res.json()
        assert body["question"] == "Who placed the biggest order?"
        assert body["rows"][0]["name"] == "Ananya Roy"
        assert body["rows"][0]["total_amount"] == 500.0

    def fake_unsafe(_question: str, _schema: str) -> str:
        raise UnsafeSQLError("Forbidden SQL keyword detected: DELETE.")

    app_unsafe = create_app(
        db_path=tmp_path / "unsafe.db", translator=fake_unsafe)
    with TestClient(app_unsafe) as client:
        res = client.post("/ask", json={"question": "Wipe all orders"})
        assert res.status_code == 400

    def fake_no_key(_question: str, _schema: str) -> str:
        raise RuntimeError("Set GEMINI_API_KEY environment variable first.")

    app_no_key = create_app(
        db_path=tmp_path / "nokey.db", translator=fake_no_key)
    with TestClient(app_no_key) as client:
        res = client.post("/ask", json={"question": "Show top orders"})
        assert res.status_code == 503
