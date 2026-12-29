-- =============================================================================
-- BuildWise AI — Production Supabase (PostgreSQL) Initial Schema & Migration
-- Complete Schema: Better Auth, Projects, BYOK AI Credentials & Preferences
-- Run this script in your Supabase Dashboard: SQL Editor -> New Query -> Run
-- =============================================================================

-- Enable required extensions
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS "pgcrypto";

-- -----------------------------------------------------------------------------
-- 1. Better Auth Core Tables
-- -----------------------------------------------------------------------------

-- Core User Table (quoted "user" because user is a PostgreSQL reserved keyword)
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

-- User Authentication Accounts Table (Credential / OAuth)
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

-- Verification Tokens Table (Email Verification & Password Reset OTPs)
CREATE TABLE IF NOT EXISTS public.verification (
    id TEXT PRIMARY KEY,
    identifier TEXT NOT NULL,
    value TEXT NOT NULL,
    expiresAt TEXT NOT NULL,
    createdAt TEXT NOT NULL,
    updatedAt TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_verification_identifier ON public.verification(identifier);

-- -----------------------------------------------------------------------------
-- 2. Projects Table with Multi-User Ownership & Isolation
-- -----------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS public.projects (
    id TEXT PRIMARY KEY,
    user_id TEXT REFERENCES public."user"(id) ON DELETE CASCADE,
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
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_projects_created_at ON public.projects(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_projects_bookmarked ON public.projects(is_bookmarked);
CREATE INDEX IF NOT EXISTS idx_projects_user_sort ON public.projects(user_id, is_bookmarked DESC, updated_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS idx_projects_user_name_unique ON public.projects(user_id, LOWER(TRIM(name)));

-- -----------------------------------------------------------------------------
-- 3. Bring Your Own Key (BYOK) Hybrid AI Architecture Tables
-- -----------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS public.user_ai_credentials (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES public."user"(id) ON DELETE CASCADE,
    provider TEXT NOT NULL,
    encrypted_api_key TEXT NOT NULL,
    key_hint TEXT NOT NULL,
    base_url TEXT,
    selected_model TEXT,
    status TEXT NOT NULL DEFAULT 'connected' CHECK (status IN ('connected', 'invalid_key', 'rate_limited', 'error')),
    last_validated_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    CONSTRAINT uq_user_ai_credentials_user_provider UNIQUE (user_id, provider)
);

CREATE INDEX IF NOT EXISTS idx_user_ai_credentials_user_id ON public.user_ai_credentials(user_id);
CREATE INDEX IF NOT EXISTS idx_user_ai_credentials_provider ON public.user_ai_credentials(user_id, provider);

CREATE TABLE IF NOT EXISTS public.user_ai_preferences (
    user_id TEXT PRIMARY KEY REFERENCES public."user"(id) ON DELETE CASCADE,
    preferred_provider TEXT NOT NULL DEFAULT 'deterministic',
    preferred_model TEXT,
    fallback_to_deterministic INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- -----------------------------------------------------------------------------
-- 4. Immutable Blueprint Version History & Recommendation Execution Audit
-- -----------------------------------------------------------------------------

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

-- -----------------------------------------------------------------------------
-- 5. Automatic Timestamp Trigger Function (Optional Utility)
-- -----------------------------------------------------------------------------

CREATE OR REPLACE FUNCTION public.handle_updated_at()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = ''
AS $$
BEGIN
    NEW.updated_at = pg_catalog.timezone('utc'::text, pg_catalog.now())::text;
    RETURN NEW;
END;
$$;

-- -----------------------------------------------------------------------------
-- 6. Row Level Security (RLS) & PostgREST Client Role Lockdown
--    BuildWise accesses PostgreSQL exclusively via the FastAPI backend
--    (direct psycopg owner/BYPASSRLS connection) and does NOT use Supabase
--    Auth or PostgREST. Lock down all `public` tables for PUBLIC/anon/authenticated.
--    Do NOT enable FORCE ROW LEVEL SECURITY so the backend owner role keeps access.
-- -----------------------------------------------------------------------------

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

    IF pg_catalog.to_regprocedure('public.handle_updated_at()') IS NOT NULL THEN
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
