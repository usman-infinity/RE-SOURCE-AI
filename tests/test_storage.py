import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

try:
    from psycopg import sql
except ImportError:
    sql = None

from storage import _PostgresConnection, _hybrid_row, _postgres_placeholders, postgres_url


class StorageConfigurationTests(unittest.TestCase):
    def test_postgres_row_factory_handles_statements_without_result_columns(self):
        row_factory = _hybrid_row(SimpleNamespace(description=None))
        self.assertIsNone(row_factory(None))

    def test_postgres_row_factory_preserves_named_and_positional_access(self):
        cursor = SimpleNamespace(description=[SimpleNamespace(name="email")])
        row = _hybrid_row(cursor)(("admin@example.org",))
        self.assertEqual(row["email"], "admin@example.org")
        self.assertEqual(row[0], "admin@example.org")

    def test_postgres_connection_passes_composable_statements_through(self):
        if sql is None:
            self.skipTest("psycopg is not installed")
        statement = sql.SQL("SELECT {}").format(sql.Identifier("users"))
        raw_connection = Mock()

        _PostgresConnection(raw_connection).execute(statement)

        raw_connection.execute.assert_called_once_with(statement, ())

    def test_postgres_placeholders_skip_quoted_question_marks(self):
        sql = "SELECT ?, '?' AS literal, \"?\" AS identifier, ?"
        self.assertEqual(
            _postgres_placeholders(sql),
            "SELECT %s, '?' AS literal, \"?\" AS identifier, %s",
        )

    def test_database_url_uses_provider_url_fallback(self):
        with patch.dict(os.environ, {"DATABASE_URL": "", "POSTGRES_URL": "postgres://db"}):
            self.assertEqual(postgres_url(), "postgres://db")


if __name__ == "__main__":
    unittest.main()
