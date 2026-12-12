import asyncio
import time
from fastapi.testclient import TestClient
from app.main import app, _compute_floorplan_fingerprint, _FLOORPLAN_CACHE, _FLOORPLAN_CACHE_LOCK
from app.schemas.floorplan import FloorPlanRequest
from app.auth.dependencies import (
    verify_session_token,
    invalidate_session_cache,
    _SESSION_CACHE,
    _SESSION_CACHE_LOCK,
)
from app.auth.models import AuthenticatedUser
from app.db.database import _PgPool, get_connection


def test_readiness_probe_success():
    """Verify that /ready and /api/ready return 200 and healthy database status."""
    client = TestClient(app)
    r1 = client.get("/ready")
    assert r1.status_code == 200
    data1 = r1.json()
    assert data1["status"] == "ready"
    assert data1["database"] == "connected"

    r2 = client.get("/api/ready")
    assert r2.status_code == 200
    assert r2.json() == data1


def test_session_verification_caching():
    """Verify that verified sessions are cached in-memory and invalidated cleanly."""
    invalidate_session_cache()
    test_token = "audit-test-session-token-abc-123"
    test_user = AuthenticatedUser(
        id="usr_audit_test",
        name="Audit Test User",
        email="audit@example.com",
        email_verified=True,
        image=None,
        session_id="sess_audit_test",
        token=test_token,
    )

    with _SESSION_CACHE_LOCK:
        _SESSION_CACHE[test_token] = (time.time(), test_user)

    # First lookup should hit in-memory cache directly without requiring DB
    cached = verify_session_token(test_token, db_path=None)
    assert cached is not None
    assert cached.id == "usr_audit_test"
    assert cached.email == "audit@example.com"

    # Invalidate specific token
    invalidate_session_cache(test_token)
    with _SESSION_CACHE_LOCK:
        assert test_token not in _SESSION_CACHE


def test_floorplan_fingerprinting_determinism():
    """Verify that request fingerprinting is deterministic and insensitive to dict ordering."""
    req1 = FloorPlanRequest(
        building_typology="residential_single",
        floors=1,
        built_up_area_sqft=2000.0,
        quality_grade="standard",
        required_rooms=["Living Room", "Kitchen", "Master Bedroom"],
    )
    req2 = FloorPlanRequest(
        building_typology="residential_single",
        floors=1,
        built_up_area_sqft=2000.0,
        quality_grade="standard",
        required_rooms=["Master Bedroom", "Kitchen", "Living Room"],  # Re-ordered
    )
    fp1 = _compute_floorplan_fingerprint(req1)
    fp2 = _compute_floorplan_fingerprint(req2)
    assert fp1 == fp2, "Fingerprints for identical floorplan requirements must be identical"

    req3 = FloorPlanRequest(
        building_typology="residential_single",
        floors=2,  # Different floors
        built_up_area_sqft=2000.0,
        quality_grade="standard",
        required_rooms=["Living Room", "Kitchen", "Master Bedroom"],
    )
    fp3 = _compute_floorplan_fingerprint(req3)
    assert fp1 != fp3, "Different requirements must produce different fingerprints"


def test_pg_pool_lifecycle():
    """Verify _PgPool basic queue mechanics and cleanup."""
    pool = _PgPool(max_size=3, connect_timeout=1)
    assert pool._current_size == 0
    pool.close_all()
    assert pool._current_size == 0


def test_bw009_local_dev_env_examples_and_launcher():
    """BW-009 regression: fresh local setup from .env.example files must target localhost development safely."""
    from pathlib import Path
    from dotenv import dotenv_values

    repo_root = Path(__file__).resolve().parents[3]
    backend_env = dotenv_values(repo_root / "backend" / ".env.example")
    frontend_env = dotenv_values(repo_root / "frontend" / ".env.example")
    bat_text = (repo_root / "run_project.bat").read_text(encoding="utf-8")

    assert backend_env["ENVIRONMENT"] == "development"
    assert backend_env["HOST"] == "127.0.0.1"
    assert backend_env["COOKIE_SAMESITE"] == "lax"
    assert backend_env["COOKIE_SECURE"].lower() == "false"
    assert backend_env["BETTER_AUTH_URL"] == "http://localhost:5173"
    assert "http://localhost:5173" in backend_env["CORS_ORIGINS"]
    assert backend_env["DEFAULT_AI_PROVIDER"] == "mock"
    assert backend_env["ENABLE_DEV_OTP_BYPASS"].lower() == "false"
    assert backend_env["BREVO_API_KEY"] == ""
    assert backend_env["GROQ_API_KEY"] == ""
    assert backend_env["GEMINI_API_KEY"] == ""

    assert frontend_env["VITE_API_URL"] == "http://localhost:8000"
    assert "your-backend-api.onrender.com" not in frontend_env["VITE_API_URL"]
    assert "secrets.token_urlsafe" in bat_text


def test_bw015_caches_and_rate_limit_history_are_bounded_and_synchronized():
    """BW-015 regression: caches and AI config rate-limit buckets are bounded and locked."""
    import threading
    from app.ai import routes as ai_routes
    from app.ai import layout_critic as lc
    from app.services import blueprint_ai_advisor as advisor_mod
    from app.services import site_preview_service as preview_mod

    lock_type = type(threading.Lock())
    assert isinstance(advisor_mod._LRU_CACHE_LOCK, lock_type)
    assert isinstance(preview_mod._preview_cache_lock, lock_type)
    assert isinstance(lc._CRITIC_CACHE_LOCK, lock_type)
    assert isinstance(ai_routes._validate_rate_limit_lock, lock_type)

    # Simulate exceeding tracked user capacity on _validate_request_history
    with ai_routes._validate_rate_limit_lock:
        ai_routes._validate_request_history.clear()
    try:
        for i in range(ai_routes._VALIDATE_MAX_TRACKED_USERS + 50):
            ai_routes._check_ai_rate_limit(f"u_rate_{i}")
        assert len(ai_routes._validate_request_history) == ai_routes._VALIDATE_MAX_TRACKED_USERS
    finally:
        with ai_routes._validate_rate_limit_lock:
            ai_routes._validate_request_history.clear()


def test_compile_cors_origin_regex_handles_invalid_pattern():
    from app.main import _compile_cors_origin_regex

    assert _compile_cors_origin_regex("[unclosed-group") is None
    assert _compile_cors_origin_regex("") is None
    compiled = _compile_cors_origin_regex(r"^https://buildwise\.vercel\.app$")
    assert compiled is not None
    assert compiled.match("https://buildwise.vercel.app")


