"""Copy the app's local SQLite records into its configured PostgreSQL database."""
import os
import sqlite3
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from dotenv import load_dotenv

load_dotenv(os.getenv("RESOURCE_AI_ENV_FILE") or PROJECT_ROOT / ".env")

from psycopg import sql

from database import (
    _PROFILE_DB_PATH,
    _OPERATIONS_DB_PATH,
    _initialize_profile_store,
    operations_connection,
)
from forecasting import initialize_forecast
from storage import connect_database, postgres_url
from web_app import _AUTH_DB, _auth_db


DATABASES = (
    (_AUTH_DB, ("users", "pickup_requests", "notifications")),
    (_OPERATIONS_DB_PATH, ("listings", "dispatch_events", "forecast_inputs")),
    (_PROFILE_DB_PATH, ("organizations", "profile_meta")),
)


def _read_source(path: Path, table: str) -> tuple[list[str], list[tuple]]:
    if not path.is_file():
        raise FileNotFoundError(f"Local database not found: {path}")
    uri = path.resolve().as_uri() + "?mode=ro"
    with sqlite3.connect(uri, uri=True) as connection:
        connection.row_factory = sqlite3.Row
        names = {
            row["name"]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        if table not in names:
            return [], []
        columns = [
            row["name"]
            for row in connection.execute(f'PRAGMA table_info("{table}")')
        ]
        rows = [
            tuple(row[column] for column in columns)
            for row in connection.execute(f'SELECT * FROM "{table}"')
        ]
    return columns, rows


def _target_columns(connection, table: str) -> set[str]:
    rows = connection.execute(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema=current_schema() AND table_name=?",
        (table,),
    ).fetchall()
    return {row["column_name"] for row in rows}


def _copy_table(connection, table: str, source_columns: list[str], rows: list[tuple]) -> int:
    if not rows:
        return 0
    columns = [column for column in source_columns if column in _target_columns(connection, table)]
    if not columns:
        return 0
    if table == "organizations":
        conflict = sql.SQL(
            " ON CONFLICT (member_id) DO UPDATE SET "
            "kind=EXCLUDED.kind, profile_json=EXCLUDED.profile_json"
        )
    elif table == "profile_meta":
        conflict = sql.SQL(
            " ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value"
        )
    else:
        conflict = sql.SQL(" ON CONFLICT DO NOTHING")
    statement = sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
        sql.Identifier(table),
        sql.SQL(", ").join(map(sql.Identifier, columns)),
        sql.SQL(", ").join(sql.Placeholder() for _ in columns),
    ) + conflict
    positions = [source_columns.index(column) for column in columns]
    values = [tuple(row[position] for position in positions) for row in rows]
    with connection.cursor() as cursor:
        cursor.executemany(statement, values)
    return len(rows)


def _reset_identity(connection, table: str) -> None:
    maximum = connection.execute(
        sql.SQL("SELECT MAX(id) AS max_id FROM {}").format(sql.Identifier(table))
    ).fetchone()["max_id"]
    if maximum is not None:
        connection.execute(
            "SELECT setval(pg_get_serial_sequence(?, 'id'), ?, true)",
            (table, maximum),
        )


def migrate() -> dict[str, int]:
    if not postgres_url():
        raise RuntimeError(
            "Set DATABASE_URL (or pull the Vercel environment into .env.local) before migrating."
        )

    auth = _auth_db()
    auth.commit()
    auth.close()
    operations = operations_connection()
    operations.commit()
    operations.close()
    initialize_forecast()
    _initialize_profile_store()

    connection = connect_database(_AUTH_DB)
    try:
        copied = {}
        with connection:
            for path, tables in DATABASES:
                for table in tables:
                    columns, rows = _read_source(path, table)
                    copied[table] = _copy_table(connection, table, columns, rows)
            _reset_identity(connection, "dispatch_events")
            _reset_identity(connection, "forecast_inputs")
        return copied
    finally:
        connection.close()


if __name__ == "__main__":
    for table, count in migrate().items():
        print(f"{table}: processed {count} local rows")
