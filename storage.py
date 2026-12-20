"""Database connection helpers for local SQLite and hosted PostgreSQL."""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from psycopg.sql import Composable

try:
    import psycopg
    from psycopg import IntegrityError as PostgresIntegrityError
except ImportError:
    psycopg = None
    PostgresIntegrityError = None


INTEGRITY_ERRORS = (sqlite3.IntegrityError,) + (
    (PostgresIntegrityError,) if PostgresIntegrityError is not None else ()
)


class _HybridRow(dict):
    def __init__(self, names: list[str], values: tuple[Any, ...]):
        super().__init__(zip(names, values))
        self._values = values

    def __getitem__(self, key: str | int) -> Any:
        if isinstance(key, int):
            return self._values[key]
        return super().__getitem__(key)


def _hybrid_row(cursor):
    if cursor.description is None:
        return lambda values: values
    names = [column.name for column in cursor.description]
    return lambda values: _HybridRow(names, values)


def postgres_url() -> str | None:
    return (
        os.getenv("DATABASE_URL")
        or os.getenv("POSTGRES_URL")
        or os.getenv("POSTGRES_PRISMA_URL")
    )


def is_postgres_configured() -> bool:
    return postgres_url() is not None


def _postgres_placeholders(statement: str) -> str:
    output = []
    quote = None
    index = 0
    while index < len(statement):
        char = statement[index]
        if quote:
            output.append(char)
            if char == quote:
                if index + 1 < len(statement) and statement[index + 1] == quote:
                    output.append(statement[index + 1])
                    index += 1
                else:
                    quote = None
        elif char in {"'", '"'}:
            quote = char
            output.append(char)
        elif char == "?":
            output.append("%s")
        else:
            output.append(char)
        index += 1
    return "".join(output)


class _PostgresConnection:
    def __init__(self, connection):
        self._connection = connection

    def __enter__(self):
        self._connection.__enter__()
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return self._connection.__exit__(exc_type, exc_value, traceback)

    def execute(self, statement: str | Composable, parameters=()):
        if isinstance(statement, str):
            statement = _postgres_placeholders(statement)
        return self._connection.execute(statement, parameters)

    def executemany(self, statement: str | Composable, parameters):
        if isinstance(statement, str):
            statement = _postgres_placeholders(statement)
        return self._connection.executemany(statement, parameters)

    def __getattr__(self, name):
        return getattr(self._connection, name)


def connect_database(location: str | Path, timeout: int = 10):
    url = postgres_url()
    if url:
        if psycopg is None:
            raise RuntimeError(
                "A PostgreSQL DATABASE_URL is configured, but psycopg is not installed."
            )
        if url.startswith("postgres://"):
            url = "postgresql://" + url[len("postgres://"):]
        connection = psycopg.connect(
            url,
            connect_timeout=timeout,
            row_factory=_hybrid_row,
        )
        return _PostgresConnection(connection)

    connection = sqlite3.connect(location, timeout=timeout)
    connection.row_factory = sqlite3.Row
    return connection
