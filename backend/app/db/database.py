import os
import queue
import re
import sqlite3
import threading
import urllib.parse
from contextlib import contextmanager
from typing import Any, Generator, Optional
from app.config import settings


SQLITE_SCHEMA_SQL = """
-- Better Auth Core Tables
CREATE TABLE IF NOT EXISTS "user" (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    emailVerified INTEGER NOT NULL DEFAULT 0,
    image TEXT,
    createdAt TEXT NOT NULL,
    updatedAt TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS session (
    id TEXT PRIMARY KEY,
    expiresAt TEXT NOT NULL,
    token TEXT NOT NULL UNIQUE,
    createdAt TEXT NOT NULL,
    updatedAt TEXT NOT NULL,
    ipAddress TEXT,
    userAgent TEXT,
    userId TEXT NOT NULL REFERENCES "user"(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS account (
    id TEXT PRIMARY KEY,
    accountId TEXT NOT NULL,
    providerId TEXT NOT NULL,
    userId TEXT NOT NULL REFERENCES "user"(id) ON DELETE CASCADE,
    accessToken TEXT,
    refreshToken TEXT,
    idToken TEXT,
    accessTokenExpiresAt TEXT,
    refreshTokenExpiresAt TEXT,
    scope TEXT,
    password TEXT,
    createdAt TEXT NOT NULL,
    updatedAt TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS verification (
    id TEXT PRIMARY KEY,
    identifier TEXT NOT NULL,
    value TEXT NOT NULL,
    expiresAt TEXT NOT NULL,
    createdAt TEXT NOT NULL,
    updatedAt TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_session_userId ON session(userId);
CREATE INDEX IF NOT EXISTS idx_account_userId ON account(userId);
CREATE INDEX IF NOT EXISTS idx_verification_identifier ON verification(identifier);

-- Projects Table with Multi-User Ownership
CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    user_id TEXT,
    name TEXT NOT NULL,
    description TEXT,
    latitude REAL NOT NULL,
    longitude REAL NOT NULL,
    formatted_address TEXT,
    building_typology TEXT,
    floors INTEGER,
    built_up_area_sqft REAL,
    composite_score REAL,
    total_cost_inr REAL,
    is_bookmarked INTEGER DEFAULT 0,
    boundary_json TEXT,
    parameters_json TEXT NOT NULL,
    analysis_summary_json TEXT,
    analysis_result_json TEXT,
    floor_plan_json TEXT,
    site_vision_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY(user_id) REFERENCES "user"(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_projects_created_at ON projects(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_projects_bookmarked ON projects(is_bookmarked);
CREATE INDEX IF NOT EXISTS idx_projects_user_sort ON projects(user_id, is_bookmarked DESC, updated_at DESC);

-- Bring Your Own Key (BYOK) Hybrid AI Architecture Tables
CREATE TABLE IF NOT EXISTS user_ai_credentials (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    provider TEXT NOT NULL,
    encrypted_api_key TEXT NOT NULL,
    key_hint TEXT NOT NULL,
    base_url TEXT,
    selected_model TEXT,
    status TEXT NOT NULL DEFAULT 'connected',
    last_validated_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY(user_id) REFERENCES "user"(id) ON DELETE CASCADE,
    UNIQUE(user_id, provider)
);

CREATE TABLE IF NOT EXISTS user_ai_preferences (
    user_id TEXT PRIMARY KEY,
    preferred_provider TEXT NOT NULL DEFAULT 'deterministic',
    preferred_model TEXT,
    fallback_to_deterministic INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY(user_id) REFERENCES "user"(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_user_ai_credentials_user_id ON user_ai_credentials(user_id);

-- Immutable Blueprint Version History & Recommendation Execution Audit
CREATE TABLE IF NOT EXISTS blueprint_versions (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    user_id TEXT,
    version_number INTEGER NOT NULL,
    parent_version_id TEXT,
    change_trigger TEXT NOT NULL DEFAULT 'generation',
    plan_hash TEXT,
    verdict TEXT,
    validation_gate_status TEXT,
    params_snapshot_json TEXT,
    floor_plan_json TEXT NOT NULL,
    site_design_context_json TEXT,
    constraint_compliance_json TEXT,
    notes TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(project_id, version_number),
    FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_bp_versions_project_ver ON blueprint_versions(project_id, version_number DESC);
CREATE INDEX IF NOT EXISTS idx_bp_versions_user ON blueprint_versions(user_id);

CREATE TABLE IF NOT EXISTS recommendation_executions (
    id TEXT PRIMARY KEY,
    project_id TEXT,
    user_id TEXT,
    rec_id TEXT NOT NULL,
    plan_hash_before TEXT,
    plan_hash_after TEXT,
    strategy_id TEXT,
    execution_mode TEXT NOT NULL,
    status TEXT NOT NULL,
    before_summary_json TEXT,
    after_summary_json TEXT,
    resulting_version_id TEXT,
    error_message TEXT,
    duration_ms REAL,
    created_at TEXT NOT NULL,
    FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_rec_exec_project ON recommendation_executions(project_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_rec_exec_rec_id ON recommendation_executions(rec_id);
"""

POSTGRES_SCHEMA_SQL = """
-- Better Auth Core Tables
CREATE TABLE IF NOT EXISTS public."user" (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    emailVerified INTEGER NOT NULL DEFAULT 0,
    image TEXT,
    createdAt TEXT NOT NULL,
    updatedAt TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS public.session (
    id TEXT PRIMARY KEY,
    expiresAt TEXT NOT NULL,
    token TEXT NOT NULL UNIQUE,
    createdAt TEXT NOT NULL,
    updatedAt TEXT NOT NULL,
    ipAddress TEXT,
    userAgent TEXT,
    userId TEXT NOT NULL REFERENCES public."user"(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_session_userId ON public.session(userId);

CREATE TABLE IF NOT EXISTS public.account (
    id TEXT PRIMARY KEY,
    accountId TEXT NOT NULL,
    providerId TEXT NOT NULL,
    userId TEXT NOT NULL REFERENCES public."user"(id) ON DELETE CASCADE,
    accessToken TEXT,
    refreshToken TEXT,
    idToken TEXT,
    accessTokenExpiresAt TEXT,
    refreshTokenExpiresAt TEXT,
    scope TEXT,
    password TEXT,
    createdAt TEXT NOT NULL,
    updatedAt TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_account_userId ON public.account(userId);

CREATE TABLE IF NOT EXISTS public.verification (
    id TEXT PRIMARY KEY,
    identifier TEXT NOT NULL,
    value TEXT NOT NULL,
    expiresAt TEXT NOT NULL,
    createdAt TEXT NOT NULL,
    updatedAt TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_verification_identifier ON public.verification(identifier);

-- Projects Table with Multi-User Ownership
CREATE TABLE IF NOT EXISTS public.projects (
    id TEXT PRIMARY KEY,
    user_id TEXT,
    name TEXT NOT NULL,
    description TEXT,
    latitude DOUBLE PRECISION NOT NULL,
    longitude DOUBLE PRECISION NOT NULL,
    formatted_address TEXT,
    building_typology TEXT,
    floors INTEGER,
    built_up_area_sqft DOUBLE PRECISION,
    composite_score DOUBLE PRECISION,
    total_cost_inr DOUBLE PRECISION,
    is_bookmarked INTEGER DEFAULT 0,
    boundary_json TEXT,
    parameters_json TEXT NOT NULL,
    analysis_summary_json TEXT,
    analysis_result_json TEXT,
    floor_plan_json TEXT,
    site_vision_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY(user_id) REFERENCES public."user"(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_projects_created_at ON public.projects(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_projects_bookmarked ON public.projects(is_bookmarked);
CREATE INDEX IF NOT EXISTS idx_projects_user_sort ON public.projects(user_id, is_bookmarked DESC, updated_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS idx_projects_user_name_unique ON public.projects(user_id, LOWER(TRIM(name)));

-- Bring Your Own Key (BYOK) Hybrid AI Architecture Tables
CREATE TABLE IF NOT EXISTS public.user_ai_credentials (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    provider TEXT NOT NULL,
    encrypted_api_key TEXT NOT NULL,
    key_hint TEXT NOT NULL,
    base_url TEXT,
    selected_model TEXT,
    status TEXT NOT NULL DEFAULT 'connected' CHECK (status IN ('connected', 'invalid_key', 'rate_limited', 'error')),
    last_validated_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY(user_id) REFERENCES public."user"(id) ON DELETE CASCADE,
    UNIQUE(user_id, provider)
);

CREATE INDEX IF NOT EXISTS idx_user_ai_credentials_user_id ON public.user_ai_credentials(user_id);
CREATE INDEX IF NOT EXISTS idx_user_ai_credentials_provider ON public.user_ai_credentials(user_id, provider);

CREATE TABLE IF NOT EXISTS public.user_ai_preferences (
    user_id TEXT PRIMARY KEY,
    preferred_provider TEXT NOT NULL DEFAULT 'deterministic',
    preferred_model TEXT,
    fallback_to_deterministic INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY(user_id) REFERENCES public."user"(id) ON DELETE CASCADE
);

-- Immutable Blueprint Version History & Recommendation Execution Audit
CREATE TABLE IF NOT EXISTS public.blueprint_versions (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    user_id TEXT,
    version_number INTEGER NOT NULL,
    parent_version_id TEXT,
    change_trigger TEXT NOT NULL DEFAULT 'generation',
    plan_hash TEXT,
    verdict TEXT,
    validation_gate_status TEXT,
    params_snapshot_json TEXT,
    floor_plan_json TEXT NOT NULL,
    site_design_context_json TEXT,
    constraint_compliance_json TEXT,
    notes TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(project_id, version_number),
    FOREIGN KEY(project_id) REFERENCES public.projects(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_bp_versions_project_ver ON public.blueprint_versions(project_id, version_number DESC);
CREATE INDEX IF NOT EXISTS idx_bp_versions_user ON public.blueprint_versions(user_id);

CREATE TABLE IF NOT EXISTS public.recommendation_executions (
    id TEXT PRIMARY KEY,
    project_id TEXT,
    user_id TEXT,
    rec_id TEXT NOT NULL,
    plan_hash_before TEXT,
    plan_hash_after TEXT,
    strategy_id TEXT,
    execution_mode TEXT NOT NULL,
    status TEXT NOT NULL,
    before_summary_json TEXT,
    after_summary_json TEXT,
    resulting_version_id TEXT,
    error_message TEXT,
    duration_ms REAL,
    created_at TEXT NOT NULL,
    FOREIGN KEY(project_id) REFERENCES public.projects(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_rec_exec_project ON public.recommendation_executions(project_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_rec_exec_rec_id ON public.recommendation_executions(rec_id);

-- Enforce Row Level Security (RLS) & revoke PostgREST client role grants.
-- BuildWise connects exclusively via FastAPI using the DB owner / BYPASSRLS role;
-- FORCE ROW LEVEL SECURITY is intentionally omitted so backend access is preserved.
DO $$
DECLARE
    tbl TEXT;
    target_tables TEXT[] := ARRAY[
        'user',
        'session',
        'account',
        'verification',
        'projects',
        'user_ai_credentials',
        'user_ai_preferences',
        'blueprint_versions',
        'recommendation_executions'
    ];
    has_anon BOOLEAN := EXISTS (
        SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = 'anon'
    );
    has_authenticated BOOLEAN := EXISTS (
        SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = 'authenticated'
    );
    qualified_name TEXT;
BEGIN
    FOREACH tbl IN ARRAY target_tables LOOP
        qualified_name := pg_catalog.format('public.%I', tbl);
        IF pg_catalog.to_regclass(qualified_name) IS NULL THEN
            CONTINUE;
        END IF;

        EXECUTE pg_catalog.format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY', qualified_name);
        EXECUTE pg_catalog.format('REVOKE ALL ON TABLE %s FROM PUBLIC', qualified_name);

        IF has_anon THEN
            EXECUTE pg_catalog.format('REVOKE ALL ON TABLE %s FROM anon', qualified_name);
            IF NOT EXISTS (
                SELECT 1
                FROM pg_catalog.pg_policies
                WHERE schemaname = 'public'
                  AND tablename = tbl
                  AND policyname = 'deny_anon_access'
            ) THEN
                EXECUTE pg_catalog.format(
                    'CREATE POLICY deny_anon_access ON %s AS RESTRICTIVE FOR ALL TO anon USING (false) WITH CHECK (false)',
                    qualified_name
                );
            END IF;
        END IF;

        IF has_authenticated THEN
            EXECUTE pg_catalog.format('REVOKE ALL ON TABLE %s FROM authenticated', qualified_name);
            IF NOT EXISTS (
                SELECT 1
                FROM pg_catalog.pg_policies
                WHERE schemaname = 'public'
                  AND tablename = tbl
                  AND policyname = 'deny_authenticated_access'
            ) THEN
                EXECUTE pg_catalog.format(
                    'CREATE POLICY deny_authenticated_access ON %s AS RESTRICTIVE FOR ALL TO authenticated USING (false) WITH CHECK (false)',
                    qualified_name
                );
            END IF;
        END IF;
    END LOOP;

    IF has_anon THEN
        EXECUTE 'ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM anon';
        EXECUTE 'ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON SEQUENCES FROM anon';
        EXECUTE 'ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON FUNCTIONS FROM anon';
    END IF;

    IF has_authenticated THEN
        EXECUTE 'ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM authenticated';
        EXECUTE 'ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON SEQUENCES FROM authenticated';
        EXECUTE 'ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON FUNCTIONS FROM authenticated';
    END IF;
END;
$$;
"""

# Backwards compatibility alias
SCHEMA_SQL = SQLITE_SCHEMA_SQL


def is_postgres() -> bool:
    """Check if the backend is configured to use a PostgreSQL database URL."""
    url = (settings.DATABASE_URL or "").strip()
    return url.startswith("postgres://") or url.startswith("postgresql://")


def _translate_query_to_pg(query: str) -> str:
    """Translates '?' parameter placeholders to '%s' outside string literals for PostgreSQL."""
    parts = re.split(r"('[^']*')", query)
    for i in range(0, len(parts), 2):
        parts[i] = parts[i].replace("?", "%s")
    return "".join(parts)


class PgRow(dict):
    """Row wrapper supporting dict-key access ('emailVerified'), case-insensitive fallback, tuple indexing, and tuple unpacking."""

    def __init__(self, mapping: dict, tuple_vals: tuple):
        super().__init__(mapping)
        self._tuple = tuple_vals
        self._lower_map = {k.lower(): v for k, v in mapping.items() if isinstance(k, str)}

    def __getitem__(self, key: Any) -> Any:
        if isinstance(key, int):
            return self._tuple[key]
        if key in self:
            return super().__getitem__(key)
        if isinstance(key, str):
            lower_key = key.lower()
            if lower_key in self._lower_map:
                return self._lower_map[lower_key]
        return super().__getitem__(key)

    def __len__(self) -> int:
        return len(self._tuple)

    def __iter__(self):
        return iter(self._tuple)

    def values(self):
        return self._tuple

    def items(self):
        return super().items()

    def keys(self):
        return super().keys()


class PgCursorWrapper:
    """Wraps a psycopg Cursor to accept '?' placeholders and return PgRow instances."""

    def __init__(self, raw_cursor):
        self._raw = raw_cursor

    def execute(self, sql: str, params=None):
        translated = _translate_query_to_pg(sql)
        if params is None:
            self._raw.execute(translated)
        else:
            self._raw.execute(translated, params)
        return self

    def executemany(self, sql: str, seq_of_params):
        translated = _translate_query_to_pg(sql)
        self._raw.executemany(translated, seq_of_params)
        return self

    def _wrap_row(self, row):
        if row is None:
            return None
        if isinstance(row, PgRow):
            return row
        desc = getattr(self._raw, "description", None)
        if desc and isinstance(row, (tuple, list)):
            names = [d[0] for d in desc]
            mapping = dict(zip(names, row))
            return PgRow(mapping, tuple(row))
        if isinstance(row, dict):
            return PgRow(row, tuple(row.values()))
        return row

    def fetchone(self):
        return self._wrap_row(self._raw.fetchone())

    def fetchall(self):
        desc = getattr(self._raw, "description", None)
        names = [d[0] for d in desc] if desc else None
        rows = self._raw.fetchall()
        if names:
            return [PgRow(dict(zip(names, r)), tuple(r)) if isinstance(r, (tuple, list)) else self._wrap_row(r) for r in rows]
        return [self._wrap_row(r) for r in rows]

    def fetchmany(self, size=None):
        desc = getattr(self._raw, "description", None)
        names = [d[0] for d in desc] if desc else None
        rows = self._raw.fetchmany(size) if size else self._raw.fetchmany()
        if names:
            return [PgRow(dict(zip(names, r)), tuple(r)) if isinstance(r, (tuple, list)) else self._wrap_row(r) for r in rows]
        return [self._wrap_row(r) for r in rows]

    @property
    def rowcount(self):
        return self._raw.rowcount

    def close(self):
        self._raw.close()

    def __iter__(self):
        desc = getattr(self._raw, "description", None)
        names = [d[0] for d in desc] if desc else None
        for row in self._raw:
            if names and isinstance(row, (tuple, list)):
                yield PgRow(dict(zip(names, row)), tuple(row))
            else:
                yield self._wrap_row(row)


class PgConnectionWrapper:
    """Wraps a psycopg Connection to provide sqlite3-compatible execute and cursor behavior."""

    def __init__(self, raw_conn):
        self._raw = raw_conn

    def cursor(self):
        return PgCursorWrapper(self._raw.cursor())

    def execute(self, sql: str, params=None):
        cur = self.cursor()
        cur.execute(sql, params)
        return cur

    def executescript(self, script: str):
        cur = self._raw.cursor()
        try:
            cur.execute(script)
        finally:
            cur.close()

    def commit(self):
        self._raw.commit()

    def rollback(self):
        self._raw.rollback()

    def close(self):
        self._raw.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if exc_type is not None:
            self.rollback()
        else:
            self.commit()


def _parse_pg_conninfo(db_url: str) -> dict:
    """
    Parses a PostgreSQL connection URL into psycopg connection parameters.
    Handles unencoded special characters in passwords (such as '@' or '#')
    commonly present in strong generated database passwords.
    """
    import psycopg
    url = db_url.strip()
    try:
        info = psycopg.conninfo.conninfo_to_dict(url)
        if "@" not in info.get("host", ""):
            return info
    except Exception:
        pass

    prefix = ""
    for p in ("postgresql://", "postgres://"):
        if url.startswith(p):
            prefix = p
            break

    if prefix and "@" in url[len(prefix):]:
        rest = url[len(prefix):]
        creds, host_and_rest = rest.rsplit("@", 1)
        if ":" in creds:
            user, password = creds.split(":", 1)
            unquoted = urllib.parse.unquote(password)
            quoted_pwd = urllib.parse.quote(unquoted, safe="")
            reconstructed = f"{prefix}{user}:{quoted_pwd}@{host_and_rest}"
            return psycopg.conninfo.conninfo_to_dict(reconstructed)
    return psycopg.conninfo.conninfo_to_dict(url)


class _PgPool:
    """Thread-safe connection pool for PostgreSQL/Supabase on Render Free Tier."""

    def __init__(self, max_size: int = 5, connect_timeout: int = 10):
        self.max_size = max_size
        self.connect_timeout = connect_timeout
        self._pool: queue.Queue = queue.Queue(maxsize=max_size)
        self._lock = threading.Lock()
        self._current_size = 0

    def get_connection(self, conninfo: dict) -> Any:
        import psycopg
        # Try getting an idle connection from the pool without blocking
        try:
            raw_conn = self._pool.get_nowait()
            if not getattr(raw_conn, "closed", True):
                return raw_conn
            else:
                with self._lock:
                    self._current_size = max(0, self._current_size - 1)
        except queue.Empty:
            pass

        # If pool has capacity, open a new connection
        with self._lock:
            can_open = self._current_size < self.max_size
            if can_open:
                self._current_size += 1

        if can_open:
            try:
                raw_conn = psycopg.connect(**conninfo, autocommit=False)
                return raw_conn
            except Exception:
                with self._lock:
                    self._current_size = max(0, self._current_size - 1)
                raise

        # Pool is at max size, wait up to connect_timeout for a released connection
        try:
            raw_conn = self._pool.get(timeout=self.connect_timeout)
            if not getattr(raw_conn, "closed", True):
                return raw_conn
            # Reuse the slot freed by the closed connection rather than drifting _current_size
            return psycopg.connect(**conninfo, autocommit=False)
        except queue.Empty:
            # Overflow fallback when waiting timed out: track slot so release accounting stays exact
            with self._lock:
                self._current_size += 1
            try:
                return psycopg.connect(**conninfo, autocommit=False)
            except Exception:
                with self._lock:
                    self._current_size = max(0, self._current_size - 1)
                raise

    def release_connection(self, raw_conn: Any):
        if raw_conn is None:
            return
        if getattr(raw_conn, "closed", True):
            with self._lock:
                self._current_size = max(0, self._current_size - 1)
            return
        try:
            raw_conn.rollback()
            with self._lock:
                over_cap = self._current_size > self.max_size
                if over_cap:
                    self._current_size = max(0, self._current_size - 1)
            if over_cap:
                raw_conn.close()
                return
            self._pool.put_nowait(raw_conn)
        except (queue.Full, Exception):
            try:
                raw_conn.close()
            except Exception:
                pass
            with self._lock:
                self._current_size = max(0, self._current_size - 1)

    def close_all(self):
        with self._lock:
            while not self._pool.empty():
                try:
                    conn = self._pool.get_nowait()
                    if not getattr(conn, "closed", True):
                        conn.close()
                except Exception:
                    pass
            self._current_size = 0


_pg_pool = _PgPool(max_size=5, connect_timeout=10)


def close_pg_pool():
    """Close all idle PostgreSQL connections in the pool on shutdown."""
    _pg_pool.close_all()


@contextmanager
def get_connection(db_path: Optional[str] = None) -> Generator[Any, None, None]:
    """Yield a configured database connection (SQLite by default, or PostgreSQL if DATABASE_URL is set)."""
    # If an explicit db_path is passed (such as during isolated test runs), use SQLite
    if db_path or not is_postgres():
        target_path = db_path or settings.DATABASE_PATH
        os.makedirs(os.path.dirname(os.path.abspath(target_path)), exist_ok=True)
        conn = sqlite3.connect(target_path, timeout=10.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.execute("PRAGMA busy_timeout = 5000;")
            yield conn
        finally:
            conn.close()
    else:
        # PostgreSQL / Supabase mode
        try:
            import psycopg
        except ImportError as e:
            raise RuntimeError(
                "psycopg is required when DATABASE_URL is set. "
                "Install it with: pip install psycopg[binary]"
            ) from e

        db_url = settings.DATABASE_URL.strip()
        conninfo = _parse_pg_conninfo(db_url)
        host = conninfo.get("host", "")
        # Enforce SSL for remote PostgreSQL hosts (e.g., Supabase) if not explicitly set
        if "sslmode" not in conninfo and host not in ("localhost", "127.0.0.1", ""):
            conninfo["sslmode"] = "require"
        # Enforce strict connect timeout to avoid hanging startup if DB is temporarily unreachable
        if "connect_timeout" not in conninfo:
            conninfo["connect_timeout"] = 10

        raw_conn = _pg_pool.get_connection(conninfo)
        wrapper = PgConnectionWrapper(raw_conn)
        try:
            yield wrapper
        finally:
            _pg_pool.release_connection(raw_conn)


def get_db() -> Generator[Any, None, None]:
    """FastAPI dependency yielding a configured database connection."""
    with get_connection() as conn:
        yield conn


def init_db(db_path: Optional[str] = None) -> None:
    """Initialize database tables idempotently for SQLite or Supabase PostgreSQL."""
    if db_path or not is_postgres():
        with get_connection(db_path) as conn:
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.executescript(SQLITE_SCHEMA_SQL)
            cursor = conn.cursor()

            # Check if user_id column exists on projects table
            cursor.execute("PRAGMA table_info(projects)")
            columns = [row["name"] for row in cursor.fetchall()]
            if "user_id" not in columns:
                cursor.execute("ALTER TABLE projects ADD COLUMN user_id TEXT;")
                # Assign any pre-existing unowned records to legacy_unassigned so they are isolated from new users
                cursor.execute("UPDATE projects SET user_id = 'legacy_unassigned' WHERE user_id IS NULL;")
                conn.commit()

            # Ensure composite user sorting index exists (covers user_id leftmost prefix)
            cursor.execute(
                "CREATE INDEX IF NOT EXISTS idx_projects_user_sort ON projects(user_id, is_bookmarked DESC, updated_at DESC);"
            )

            # Drop old global name uniqueness index if present, transitioning to per-user name uniqueness
            cursor.execute("DROP INDEX IF EXISTS idx_projects_name_unique;")
            cursor.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_projects_user_name_unique ON projects(user_id, LOWER(TRIM(name)));"
            )

            # Idempotent grandfathering migration: existing accounts created prior to mandatory
            # registration verification are grandfathered with emailVerified = 1 so they never lose access
            cursor.execute("PRAGMA user_version;")
            ver_row = cursor.fetchone()
            user_version = ver_row[0] if ver_row else 0
            if user_version < 2:
                cursor.execute("UPDATE \"user\" SET emailVerified = 1 WHERE emailVerified = 0;")
                cursor.execute("PRAGMA user_version = 2;")

            conn.commit()
    else:
        # PostgreSQL / Supabase initialization
        with get_connection() as conn:
            conn.executescript(POSTGRES_SCHEMA_SQL)
            conn.commit()
