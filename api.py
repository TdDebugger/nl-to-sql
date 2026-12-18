from collections.abc import Callable
from contextlib import asynccontextmanager
from pathlib import Path
import sqlite3

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from db import DEFAULT_DB_PATH, execute_readonly, get_schema_description, init_db
from sql_guard import UnsafeSQLError
from translator import DEFAULT_MODEL, translate_to_sql


class AskRequest(BaseModel):
    question: str = Field(..., min_length=3, max_length=500)
    max_rows: int = Field(default=100, ge=1, le=500)


class SQLRequest(BaseModel):
    sql: str = Field(..., min_length=1, max_length=2000)
    max_rows: int = Field(default=100, ge=1, le=500)


def create_app(
    db_path: str | Path = DEFAULT_DB_PATH,
    translator: Callable[[str, str], str] = translate_to_sql,
) -> FastAPI:
    db_file = Path(db_path).resolve()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        init_db(db_file)
        yield

    app = FastAPI(
        title="NL-to-SQL Safe Query API",
        description="Translates plain English into validated, read-only SQLite queries.",
        version="1.0.0",
        lifespan=lifespan,
    )

    @app.get("/health")
    def health():
        return {
            "status": "ok",
            "model": DEFAULT_MODEL,
            "db_ready": db_file.exists(),
        }

    @app.get("/schema")
    def schema():
        if not db_file.exists():
            init_db(db_file)
        return {"schema": get_schema_description(db_file)}

    @app.post("/sql")
    def run_sql(payload: SQLRequest):
        if not db_file.exists():
            init_db(db_file)
        try:
            return execute_readonly(payload.sql, db_path=db_file, max_rows=payload.max_rows)
        except UnsafeSQLError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except sqlite3.Error as exc:
            raise HTTPException(
                status_code=400, detail=f"SQLite error: {exc}") from exc

    @app.post("/ask")
    def ask_question(payload: AskRequest):
        if not db_file.exists():
            init_db(db_file)
        db_schema = get_schema_description(db_file)
        try:
            sql = translator(payload.question, db_schema)
            result = execute_readonly(
                sql, db_path=db_file, max_rows=payload.max_rows)
            return {"question": payload.question.strip(), **result}
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except (UnsafeSQLError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except sqlite3.Error as exc:
            raise HTTPException(
                status_code=400, detail=f"SQLite error: {exc}") from exc

    return app


app = create_app()
