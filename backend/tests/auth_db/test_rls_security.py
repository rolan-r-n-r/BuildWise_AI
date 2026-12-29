"""Security regression & contract tests for Supabase/PostgreSQL RLS lockdown and API isolation."""

import re
from pathlib import Path
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.db.database import POSTGRES_SCHEMA_SQL, SQLITE_SCHEMA_SQL, get_connection, init_db
from app.main import app


DB_DIR = Path(__file__).resolve().parents[2] / "app" / "db"
SUPABASE_MIGRATION_PATH = DB_DIR / "supabase_migration.sql"
RLS_REMEDIATION_PATH = DB_DIR / "migrations" / "001_enable_rls_and_lockdown_public.sql"

EXPECTED_PUBLIC_TABLES = {
    "user",
    "session",
    "account",
    "verification",
    "projects",
    "user_ai_credentials",
    "user_ai_preferences",
    "blueprint_versions",
    "recommendation_executions",
}


def _extract_pg_tables(sql: str) -> set[str]:
    matches = re.findall(r'CREATE TABLE IF NOT EXISTS\s+public\.("?[\w]+"?)', sql, re.IGNORECASE)
    return {m.strip('"') for m in matches}


def _extract_sqlite_tables(sql: str) -> set[str]:
    matches = re.findall(r'CREATE TABLE IF NOT EXISTS\s+("?[\w]+"?)', sql, re.IGNORECASE)
    return {m.strip('"') for m in matches}


def _extract_rls_target_tables(sql: str) -> set[str]:
    block_match = re.search(r"target_tables\s+TEXT\[\]\s*:=\s*ARRAY\[(.*?)\];", sql, re.DOTALL | re.IGNORECASE)
    assert block_match, "Expected target_tables TEXT[] := ARRAY[...] block in RLS SQL"
    return set(re.findall(r"'([^']+)'", block_match.group(1)))


def _strip_sql_comments(sql: str) -> str:
    return "\n".join(line for line in sql.splitlines() if not line.lstrip().startswith("--"))


def test_schema_parity_and_rls_coverage_across_all_sources():
    """Every table in SQLite, Postgres, and supabase_migration.sql must be covered by RLS lockdown."""
    migration_sql = SUPABASE_MIGRATION_PATH.read_text(encoding="utf-8")
    remediation_sql = RLS_REMEDIATION_PATH.read_text(encoding="utf-8")

    sqlite_tables = _extract_sqlite_tables(SQLITE_SCHEMA_SQL)
    pg_tables = _extract_pg_tables(POSTGRES_SCHEMA_SQL)
    migration_tables = _extract_pg_tables(migration_sql)

    assert sqlite_tables == EXPECTED_PUBLIC_TABLES
    assert pg_tables == EXPECTED_PUBLIC_TABLES
    assert migration_tables == EXPECTED_PUBLIC_TABLES

    for label, sql in (
        ("POSTGRES_SCHEMA_SQL", POSTGRES_SCHEMA_SQL),
        ("supabase_migration.sql", migration_sql),
        ("001_enable_rls_and_lockdown_public.sql", remediation_sql),
    ):
        covered = _extract_rls_target_tables(sql)
        assert covered == EXPECTED_PUBLIC_TABLES, f"{label} missing tables in RLS target_tables: {EXPECTED_PUBLIC_TABLES - covered}"
        active_sql = _strip_sql_comments(sql)
        assert "ENABLE ROW LEVEL SECURITY" in active_sql, f"{label} must enable RLS"
        assert "FORCE ROW LEVEL SECURITY" not in active_sql, f"{label} must NOT force RLS (would block backend owner)"
        assert "REVOKE ALL ON TABLE %s FROM PUBLIC" in active_sql, f"{label} must revoke PUBLIC table grants"
        assert "REVOKE ALL ON TABLE %s FROM anon" in active_sql, f"{label} must revoke anon table grants"
        assert "REVOKE ALL ON TABLE %s FROM authenticated" in active_sql, f"{label} must revoke authenticated table grants"
        assert "AS RESTRICTIVE FOR ALL TO anon USING (false) WITH CHECK (false)" in active_sql
        assert "AS RESTRICTIVE FOR ALL TO authenticated USING (false) WITH CHECK (false)" in active_sql
        assert "ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM anon" in active_sql
        assert "ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM authenticated" in active_sql


def test_no_permissive_true_policies_or_destructive_ddl():
    """Verify no unconditional TRUE policies and no destructive DDL exist in SQL files."""
    sql_files = list(DB_DIR.rglob("*.sql"))
    assert sql_files, "Expected SQL files in backend/app/db"

    for path in sql_files:
        active = _strip_sql_comments(path.read_text(encoding="utf-8"))
        assert not re.search(r"USING\s*\(\s*true\s*\)", active, re.IGNORECASE), f"Permissive USING (true) in {path.name}"
        assert not re.search(r"WITH\s+CHECK\s*\(\s*true\s*\)", active, re.IGNORECASE), f"Permissive WITH CHECK (true) in {path.name}"
        assert not re.search(r"\bDROP\s+TABLE\b", active, re.IGNORECASE), f"Destructive DROP TABLE in {path.name}"
        assert not re.search(r"\bTRUNCATE\b", active, re.IGNORECASE), f"Destructive TRUNCATE in {path.name}"
        assert not re.search(r"\bDELETE\s+FROM\b", active, re.IGNORECASE), f"Destructive DELETE FROM in {path.name}"


def test_handle_updated_at_hardened_against_search_path_hijack():
    """Verify public.handle_updated_at() sets an immutable empty search_path and revokes EXECUTE."""
    for label, path in (
        ("supabase_migration.sql", SUPABASE_MIGRATION_PATH),
        ("001_enable_rls_and_lockdown_public.sql", RLS_REMEDIATION_PATH),
    ):
        active = _strip_sql_comments(path.read_text(encoding="utf-8"))
        assert "SET search_path = ''" in active, f"{label} missing immutable empty search_path"
        assert "SECURITY INVOKER" in active, f"{label} should explicitly declare SECURITY INVOKER"
        assert "pg_catalog.timezone" in active, f"{label} should qualify timezone with pg_catalog"
        assert "pg_catalog.now()" in active, f"{label} should qualify now() with pg_catalog"
        assert "REVOKE ALL ON FUNCTION public.handle_updated_at() FROM PUBLIC" in active


def test_init_db_postgres_executes_rls_hardened_schema(monkeypatch):
    """Verify init_db() sends the RLS-hardened POSTGRES_SCHEMA_SQL when DATABASE_URL is PostgreSQL."""
    executed_scripts = []

    class _FakePgConn:
        def executescript(self, script):
            executed_scripts.append(script)

        def commit(self):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

    monkeypatch.setattr(settings, "DATABASE_URL", "postgresql://postgres:secret@localhost:5432/postgres")
    monkeypatch.setattr("app.db.database.get_connection", lambda db_path=None: _FakePgConn())

    init_db()

    assert len(executed_scripts) == 1
    assert executed_scripts[0] is POSTGRES_SCHEMA_SQL
    assert "ENABLE ROW LEVEL SECURITY" in executed_scripts[0]
    assert "deny_anon_access" in executed_scripts[0]
    assert "deny_authenticated_access" in executed_scripts[0]


def test_remediation_migration_has_balanced_dollar_quotes_and_transaction():
    """Catch SQL syntax errors like unbalanced transaction or dollar-quote delimiters."""
    raw = RLS_REMEDIATION_PATH.read_text(encoding="utf-8")
    active = _strip_sql_comments(raw)
    assert re.search(r"^\s*BEGIN;\s*$", active, re.MULTILINE)
    assert re.search(r"^\s*COMMIT;\s*$", active, re.MULTILINE)
    assert active.count("$$") == 2
    assert active.count("$fn$") == 2
    assert active.count("$body$") == 2


@pytest.fixture
def isolated_two_users(isolated_db):
    now = datetime.now(timezone.utc)
    now_str = now.isoformat()
    exp_str = (now + timedelta(days=7)).isoformat()
    with get_connection(isolated_db) as conn:
        for uid, name, email, tok in (
            ("rls_user_a", "User A", "rls_a@example.com", "rls_tok_a"),
            ("rls_user_b", "User B", "rls_b@example.com", "rls_tok_b"),
        ):
            conn.execute(
                'INSERT INTO "user" (id, name, email, emailVerified, createdAt, updatedAt) VALUES (?, ?, ?, 1, ?, ?)',
                (uid, name, email, now_str, now_str),
            )
            conn.execute(
                "INSERT INTO session (id, expiresAt, token, createdAt, updatedAt, userId) VALUES (?, ?, ?, ?, ?, ?)",
                (f"sess_{uid}", exp_str, tok, now_str, now_str, uid),
            )
        conn.commit()
    with TestClient(app) as client:
        yield client


def test_cross_user_isolation_versions_executions_and_ai_config(isolated_two_users):
    """Verify anonymous and cross-user isolation on blueprint versions, executions, AI BYOK, and recommendation execute."""
    client = isolated_two_users
    hdr_a = {"Authorization": "Bearer rls_tok_a"}
    hdr_b = {"Authorization": "Bearer rls_tok_b"}

    # User A creates a project with a floor plan (creates blueprint version v1)
    create_resp = client.post(
        "/api/projects",
        json={
            "name": "Alice RLS Study",
            "latitude": 12.9716,
            "longitude": 77.5946,
            "parameters": {"floors": 1},
            "floor_plan_data": {"status": "success", "plan_hash": "hash_rls_1", "multi_storey": {"floors": []}},
        },
        headers=hdr_a,
    )
    assert create_resp.status_code == 201
    proj_id = create_resp.json()["id"]

    # User A can list versions -> gets v1
    vers_a = client.get(f"/api/projects/{proj_id}/versions", headers=hdr_a)
    assert vers_a.status_code == 200
    assert vers_a.json()["total"] == 1
    ver_id = vers_a.json()["items"][0]["id"]

    # Anonymous access rejected on all protected routes
    for method, url in (
        ("get", "/api/projects"),
        ("get", f"/api/projects/{proj_id}"),
        ("get", f"/api/projects/{proj_id}/versions"),
        ("get", f"/api/projects/{proj_id}/versions/{ver_id}"),
        ("post", f"/api/projects/{proj_id}/versions/{ver_id}/restore"),
        ("get", f"/api/projects/{proj_id}/executions"),
        ("get", "/api/ai/config"),
        ("delete", "/api/ai/providers/groq"),
    ):
        resp = getattr(client, method)(url)
        assert resp.status_code == 401, f"Expected 401 for anonymous {method.upper()} {url}, got {resp.status_code}"

    # User B cannot read, restore, or inspect User A's versions or executions
    assert client.get(f"/api/projects/{proj_id}/versions", headers=hdr_b).status_code == 404
    assert client.get(f"/api/projects/{proj_id}/versions/{ver_id}", headers=hdr_b).status_code == 404
    assert client.post(f"/api/projects/{proj_id}/versions/{ver_id}/restore", headers=hdr_b).status_code == 404
    assert client.get(f"/api/projects/{proj_id}/executions", headers=hdr_b).status_code == 404

    # User B (and anonymous) cannot persist a recommendation onto User A's project.
    # Reset the shared per-IP limiter bucket for "testclient" so earlier tests in
    # full-suite CI runs don't trigger 429 before auth/IDOR checks execute.
    from app.main import _client_request_history
    _client_request_history.pop("testclient", None)

    rec_payload = {
        "rec_id": "rec_test",
        "strategy_id": "noop",
        "request": {"plot_width_m": 10.0, "plot_depth_m": 12.0, "floors": 1},
        "patch": {},
        "baseline": {"warning_count": 0, "failure_count": 0, "relaxation_count": 0},
        "project_id": proj_id,
    }
    assert client.post("/api/floorplan/recommendations/execute", json=rec_payload).status_code == 401
    assert client.post("/api/floorplan/recommendations/execute", json=rec_payload, headers=hdr_b).status_code == 404

    # User A stores a BYOK credential (validate_first=False to avoid external HTTP)
    save_key = client.post(
        "/api/ai/providers",
        json={"provider": "groq", "api_key": "gsk_test_alice_secret_key_12345678", "validate_first": False},
        headers=hdr_a,
    )
    assert save_key.status_code == 201
    assert "12345678" not in save_key.text

    # User B's AI config must NOT contain User A's provider key/hint
    cfg_b = client.get("/api/ai/config", headers=hdr_b)
    assert cfg_b.status_code == 200
    assert cfg_b.json()["configured_providers"] == []

    # User B cannot delete User A's provider credential
    assert client.delete("/api/ai/providers/groq", headers=hdr_b).status_code == 404

    # User A's credential remains intact and never leaks plaintext key
    cfg_a = client.get("/api/ai/config", headers=hdr_a)
    assert cfg_a.status_code == 200
    assert len(cfg_a.json()["configured_providers"]) == 1
    assert "gsk_test_alice_secret_key_12345678" not in cfg_a.text
