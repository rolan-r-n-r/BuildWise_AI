-- =============================================================================
-- BuildWise AI — Supabase Security Remediation Migration 001
-- Remediates: rls_disabled_in_public (CRITICAL) & function_search_path_mutable
-- Target Project: buildwise-db (txbwjjjovqidbdrwlmrh)
--
-- Architecture Note:
--   BuildWise uses FastAPI + direct psycopg PostgreSQL connections with custom
--   Better Auth tables (public."user", session, account, verification). It does
--   NOT use Supabase Auth (auth.users), PostgREST, or @supabase/supabase-js.
--   Therefore, ALL BuildWise tables in `public` are strictly backend-only.
--
-- Strategy (Defense in Depth, Zero Breakage):
--   1. Enable Row Level Security (RLS) on every BuildWise table in `public`.
--      (Intentionally does NOT set FORCE ROW LEVEL SECURITY so the FastAPI
--       backend's table-owner / BYPASSRLS `postgres` role keeps working.)
--   2. REVOKE ALL table privileges from PUBLIC, anon, and authenticated.
--   3. Create explicit AS RESTRICTIVE default-deny policies (USING (false) /
--      WITH CHECK (false)) for `anon` and `authenticated` when those roles
--      exist, protecting against accidental permissive policies and clearing
--      Supabase's `rls_enabled_no_policy` notice.
--   4. Revoke default privileges on future tables/sequences/functions in
--      `public` for `anon` and `authenticated` created by the executing role.
--   5. Harden public.handle_updated_at() (if present) with SECURITY INVOKER,
--      an immutable empty search_path, schema-qualified pg_catalog calls, and
--      revoked EXECUTE privileges from PUBLIC, anon, and authenticated.
--
-- Safety:
--   - Non-destructive: drops no tables, modifies no rows, preserves all data.
--   - Idempotent: safe to re-run against an already-remediated database.
--   - Portable: guards Supabase-specific roles (`anon`, `authenticated`) so it
--     also runs cleanly on vanilla PostgreSQL.
--
-- Execution:
--   Run in Supabase Dashboard -> SQL Editor -> New Query -> Run, OR via psql:
--     psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f 001_enable_rls_and_lockdown_public.sql
-- =============================================================================

BEGIN;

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

        -- Skip gracefully if a table does not exist in this environment
        IF pg_catalog.to_regclass(qualified_name) IS NULL THEN
            RAISE NOTICE 'Skipping missing table: %', qualified_name;
            CONTINUE;
        END IF;

        -- 1. Enable Row Level Security (do NOT use FORCE ROW LEVEL SECURITY)
        EXECUTE pg_catalog.format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY', qualified_name);

        -- 2. Revoke direct table privileges from PUBLIC
        EXECUTE pg_catalog.format('REVOKE ALL ON TABLE %s FROM PUBLIC', qualified_name);

        -- 3. Revoke privileges & attach restrictive default-deny policy for anon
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

        -- 4. Revoke privileges & attach restrictive default-deny policy for authenticated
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

    -- 5. Tighten default privileges in `public` for future objects created by this role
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

    -- 6. Harden public.handle_updated_at() trigger helper if present
    IF pg_catalog.to_regprocedure('public.handle_updated_at()') IS NOT NULL THEN
        EXECUTE $fn$
            CREATE OR REPLACE FUNCTION public.handle_updated_at()
            RETURNS TRIGGER
            LANGUAGE plpgsql
            SECURITY INVOKER
            SET search_path = ''
            AS $body$
            BEGIN
                NEW.updated_at = pg_catalog.timezone('utc'::text, pg_catalog.now())::text;
                RETURN NEW;
            END;
            $body$;
        $fn$;

        EXECUTE 'REVOKE ALL ON FUNCTION public.handle_updated_at() FROM PUBLIC';
        IF has_anon THEN
            EXECUTE 'REVOKE ALL ON FUNCTION public.handle_updated_at() FROM anon';
        END IF;
        IF has_authenticated THEN
            EXECUTE 'REVOKE ALL ON FUNCTION public.handle_updated_at() FROM authenticated';
        END IF;
    END IF;
END;
$$;

COMMIT;

-- =============================================================================
-- POST-DEPLOYMENT VERIFICATION QUERIES (run separately after COMMIT)
-- =============================================================================
--
-- A. Confirm EVERY table in `public` has RLS enabled (expect zero rows with rls_enabled = false):
-- SELECT c.relname AS table_name,
--        c.relrowsecurity AS rls_enabled,
--        c.relforcerowsecurity AS force_rls
-- FROM pg_catalog.pg_class c
-- JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
-- WHERE n.nspname = 'public'
--   AND c.relkind IN ('r', 'p')
-- ORDER BY c.relname;
--
-- B. Inspect all policies on `public` tables (expect deny_anon_access and deny_authenticated_access):
-- SELECT tablename, policyname, permissive, roles, cmd, qual, with_check
-- FROM pg_catalog.pg_policies
-- WHERE schemaname = 'public'
-- ORDER BY tablename, policyname;
--
-- C. Verify zero residual grants to anon/authenticated/PUBLIC:
-- SELECT table_name, grantee, string_agg(privilege_type, ', ' ORDER BY privilege_type) AS privileges
-- FROM information_schema.role_table_grants
-- WHERE table_schema = 'public'
--   AND grantee IN ('PUBLIC', 'anon', 'authenticated')
-- GROUP BY table_name, grantee
-- ORDER BY table_name, grantee;
--
-- D. Check for any views in `public` (review security_invoker / underlying access):
-- SELECT table_name FROM information_schema.views WHERE table_schema = 'public';
--
-- E. Check for any functions in `public` missing an explicit search_path:
-- SELECT p.proname, p.prosecdef, p.proconfig
-- FROM pg_catalog.pg_proc p
-- JOIN pg_catalog.pg_namespace n ON n.oid = p.pronamespace
-- WHERE n.nspname = 'public';
--
-- F. Check for any remaining tables in `public` with RLS disabled (must return 0 rows):
-- SELECT c.relname
-- FROM pg_catalog.pg_class c
-- JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
-- WHERE n.nspname = 'public'
--   AND c.relkind IN ('r', 'p')
--   AND NOT c.relrowsecurity;
