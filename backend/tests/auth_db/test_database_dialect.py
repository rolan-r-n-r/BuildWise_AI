"""Regression tests for SQLite/PostgreSQL dual-dialect SQL helpers (BW-028)."""

from types import SimpleNamespace
from app.db.database import PgCursorWrapper, PgRow, _translate_query_to_pg


def test_translate_query_to_pg_preserves_string_literals():
    sql = "SELECT * FROM projects WHERE user_id = ? AND name != 'why?' AND notes != 'it''s ?'"
    translated = _translate_query_to_pg(sql)
    assert translated == "SELECT * FROM projects WHERE user_id = %s AND name != 'why?' AND notes != 'it''s ?'"


def test_pg_row_supports_dict_case_insensitive_index_and_unpacking():
    row = PgRow({"id": "u1", "emailVerified": 1, "name": "Alice"}, ("u1", 1, "Alice"))
    assert row["id"] == "u1"
    assert row["emailVerified"] == 1
    assert row["emailverified"] == 1
    assert row[0] == "u1"
    assert row[1] == 1
    uid, verified, name = row
    assert (uid, verified, name) == ("u1", 1, "Alice")
    assert len(row) == 3


def test_pg_cursor_wrapper_translates_sql_and_wraps_rows():
    executed = []

    class _FakeRawCursor:
        description = [("id",), ("emailVerified",)]
        rowcount = 1

        def execute(self, sql, params=None):
            executed.append((sql, params))

        def fetchone(self):
            return ("u1", 1)

        def fetchall(self):
            return [("u1", 1), ("u2", 0)]

        def close(self):
            pass

    wrapper = PgCursorWrapper(_FakeRawCursor())
    wrapper.execute("SELECT id, emailVerified FROM user WHERE id = ?", ("u1",))
    assert executed == [("SELECT id, emailVerified FROM user WHERE id = %s", ("u1",))]

    one = wrapper.fetchone()
    assert isinstance(one, PgRow)
    assert one["emailVerified"] == 1
    assert one["emailverified"] == 1

    many = wrapper.fetchall()
    assert len(many) == 2
    assert many[1]["id"] == "u2"
