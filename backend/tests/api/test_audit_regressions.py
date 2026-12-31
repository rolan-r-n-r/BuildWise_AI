"""Regression tests for BuildWise audit findings (BW-AUD-03 through BW-AUD-14 & INV-02)."""
from __future__ import annotations

import asyncio
import io
import socket
import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import MagicMock, patch

import httpx
import pypdf
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.ai import floorplan_advisor
from app.ai.execution_resolver import ExecutionResolver
from app.ai.gemini_adapter import GeminiExplanationAdapter
from app.ai.ssrf import (
    SSRFValidationError,
    create_ssrf_safe_async_client,
    create_ssrf_safe_sync_client,
    validate_outbound_url,
)
from app.auth.brevo import send_brevo_otp_email
from app.auth.dependencies import (
    _SESSION_CACHE,
    _SESSION_CACHE_LOCK,
    invalidate_user_sessions,
)
from app.auth.models import AuthenticatedUser
from app.config import settings
from app.db.ai_credential_repository import (
    UserAICredentialRecord,
    UserAIPreferenceRecord,
)
from app.db.project_repository import ProjectRepository
from app.main import (
    _FLOORPLAN_CACHE,
    _FLOORPLAN_CACHE_LOCK,
    _IN_FLIGHT_FLOORPLANS,
    _SlidingWindowLimiter,
    ParseRequirementsRequest,
    _ai_assist_limiter,
    _client_ip,
    _floorplan_limiter,
    _report_limiter,
    _vision_limiter,
    app,
    create_generative_floorplan,
)
from app.schemas.blueprint_ai import BlueprintAIAnalysisRequest
from app.schemas.floorplan import FloorPlanRequest
from app.schemas.project import ProjectCreate, ProjectUpdate
from app.schemas.remediation import AdvisoryIn, AdvisoryOption, RecommendationExecuteIn
from app.services.ai_crypto import encrypt_api_key
from app.services.blueprint_ai_advisor import BlueprintAIAdvisorService, _LRU_CACHE, _LRU_CACHE_LOCK
from app.services.floorplan.errors import DesignInfeasibleError
from app.services.floorplan.remediation import execute_recommendation
from app.services.hazard_service import fetch_open_meteo_flood_data
from app.services.report_service import generate_pdf_report
from app.utils.cache_utils import hazard_cache


# ---------------------------------------------------------------------------
# BW-AUD-03: PDF Hero Values (No Hardcoded 60.0% / ~920m AMSL / N-E Labels)
# ---------------------------------------------------------------------------

def test_bw_aud_03_pdf_hero_uses_actual_coverage_elevation_and_hemispheres():
    mumbai = {
        "request_id": "BW-AUD-03-MUM",
        "timestamp": "2026-12-31T00:00:00Z",
        "coordinates": {"latitude": 19.0760, "longitude": 72.8777},
        "formatted_address": "Marine Drive, Mumbai, Maharashtra",
        "overall_suitability_score": 74.0,
        "suitability_verdict": "Suitable",
        "built_up_area_sqft": 2000.0,
        "quality_grade": "standard",
        "storeys": 2,
        "hazard_profile": {"flood": {"elevation_amsl_m": 14.0, "pressure_level": "moderate"}},
        "land_value": {"ground_coverage_ratio_applied": 0.45, "plot_area_sqft": 2500.0},
        "cost_estimate": {"base_rate_per_sqft": 2200.0, "base_cost_inr": 4576000.0, "total_estimated_cost_inr": 4576000.0},
    }
    text = pypdf.PdfReader(io.BytesIO(generate_pdf_report(mumbai).read())).pages[0].extract_text()
    assert "45.0%" in text
    assert "60.0%" not in text
    assert "14.0m AMSL" in text
    assert "920m AMSL" not in text
    assert "19.07600° N, 72.87770° E" in text

    # Southern & Western hemispheres + missing elevation/coverage
    sw_missing = {
        "request_id": "BW-AUD-03-SW",
        "timestamp": "2026-12-31T00:00:00Z",
        "coordinates": {"latitude": -33.8688, "longitude": -70.6693},
        "formatted_address": "Southern West Test Site",
        "overall_suitability_score": 70.0,
        "suitability_verdict": "Suitable",
        "built_up_area_sqft": 1500.0,
    }
    text_sw = pypdf.PdfReader(io.BytesIO(generate_pdf_report(sw_missing).read())).pages[0].extract_text()
    assert "WGS84: 33.86880° S, 70.66930° W" in text_sw
    assert "33.86880° S, 70.66930° W" in text_sw
    assert "Elevation: Unavailable" in text_sw
    assert "920m AMSL" not in text_sw
    assert "60.0%" not in text_sw
    assert "Unavailable" in text_sw

    # Missing coordinates
    no_coords = {"request_id": "BW-AUD-03-NC", "built_up_area_sqft": 1500.0}
    text_nc = pypdf.PdfReader(io.BytesIO(generate_pdf_report(no_coords).read())).pages[0].extract_text()
    assert "WGS84: Unavailable" in text_nc
    assert "WGS84 Reference: Unavailable" in text_nc

    # Non-finite floats (NaN / inf) must render Unavailable, while 0.0m sea level renders 0.0m AMSL
    non_finite = {
        "request_id": "BW-AUD-03-NF",
        "coordinates": {"latitude": float("nan"), "longitude": float("inf")},
        "hazard_profile": {"flood": {"elevation_amsl_m": float("inf")}},
        "land_value": {"ground_coverage_ratio_applied": float("inf")},
        "built_up_area_sqft": 1500.0,
    }
    text_nf = pypdf.PdfReader(io.BytesIO(generate_pdf_report(non_finite).read())).pages[0].extract_text()
    text_nf_norm = " ".join(text_nf.split())
    assert "WGS84: Unavailable" in text_nf
    assert "WGS84 Reference: Unavailable" in text_nf
    assert "Elevation: Unavailable" in text_nf
    assert "Ground Coverage Unavailable" in text_nf_norm
    assert "inf%" not in text_nf
    assert "nan°" not in text_nf
    assert "inf°" not in text_nf

    sea_level = {
        "request_id": "BW-AUD-03-SL",
        "coordinates": {"latitude": 0.0, "longitude": 0.0},
        "hazard_profile": {"flood": {"elevation_amsl_m": 0.0}},
        "land_value": {"ground_coverage_ratio_applied": 0.5},
        "built_up_area_sqft": 1500.0,
    }
    text_sl = pypdf.PdfReader(io.BytesIO(generate_pdf_report(sea_level).read())).pages[0].extract_text()
    assert "Elevation: 0.0m AMSL" in text_sl
    assert "50.0%" in text_sl


# ---------------------------------------------------------------------------
# BW-AUD-04: _IN_FLIGHT_FLOORPLANS Coalescing, Error Mapping & Cancellation
# ---------------------------------------------------------------------------

def _make_fake_request(host: str = "127.0.0.1") -> MagicMock:
    req = MagicMock()
    req.client.host = host
    req.headers = {}
    return req


@pytest.mark.asyncio
async def test_bw_aud_04_coalesced_follower_receives_422_and_cleans_up(monkeypatch):
    _IN_FLIGHT_FLOORPLANS.clear()
    with _FLOORPLAN_CACHE_LOCK:
        _FLOORPLAN_CACHE.clear()
    _floorplan_limiter.clear()

    async def fake_room_program(*args, **kwargs):
        from app.schemas.room_program import RoomProgram, RoomSpec, SolverHints, VastuZone
        prog = RoomProgram(
            rooms=[
                RoomSpec(name="Living", min_area_pct=40, max_area_pct=60, vastu_zone=VastuZone.CENTER, adjacency=[], requires_plumbing=False, priority=1),
                RoomSpec(name="Bed", min_area_pct=30, max_area_pct=50, vastu_zone=VastuZone.SW, adjacency=[], requires_plumbing=False, priority=1),
            ],
            design_intent="test",
            solver_hints=SolverHints(target_utilization=0.9, allow_corridors=True),
        )
        return prog, "deterministic"

    def fail_infeasible(req):
        time.sleep(0.1)
        raise DesignInfeasibleError("Cannot fit rooms", code="TEST_INF")

    monkeypatch.setattr("app.main.generate_room_program", fake_room_program)
    monkeypatch.setattr("app.services.floorplan.strategy_escalation.solve_with_escalation", fail_infeasible)

    fp_req = FloorPlanRequest(plot_width_m=6.0, plot_depth_m=6.0, floors=1, required_rooms=["living", "master_bed", "kitchen"])
    http_req = _make_fake_request()

    results = await asyncio.gather(
        create_generative_floorplan(fp_req, http_req, format=None, current_user=None),
        create_generative_floorplan(fp_req, http_req, format=None, current_user=None),
        return_exceptions=True,
    )
    assert len(results) == 2
    for res in results:
        assert isinstance(res, HTTPException), f"Expected HTTPException, got {type(res)}: {res}"
        assert res.status_code == 422
    assert len(_IN_FLIGHT_FLOORPLANS) == 0


@pytest.mark.asyncio
async def test_bw_aud_04_leader_cancellation_cleans_in_flight_entry(monkeypatch):
    _IN_FLIGHT_FLOORPLANS.clear()
    with _FLOORPLAN_CACHE_LOCK:
        _FLOORPLAN_CACHE.clear()
    _floorplan_limiter.clear()

    started = asyncio.Event()

    async def slow_room_program(*args, **kwargs):
        started.set()
        await asyncio.sleep(5.0)

    monkeypatch.setattr("app.main.generate_room_program", slow_room_program)

    fp_req = FloorPlanRequest(plot_width_m=10.0, plot_depth_m=12.0, floors=1, required_rooms=["living", "master_bed", "kitchen"])
    http_req = _make_fake_request()

    leader = asyncio.create_task(create_generative_floorplan(fp_req, http_req, format=None, current_user=None))
    await started.wait()
    follower = asyncio.create_task(create_generative_floorplan(fp_req, http_req, format=None, current_user=None))
    await asyncio.sleep(0.05)

    leader.cancel()
    with pytest.raises(asyncio.CancelledError):
        await leader

    with pytest.raises(HTTPException) as exc_info:
        await follower
    assert exc_info.value.status_code == 503
    assert len(_IN_FLIGHT_FLOORPLANS) == 0


# ---------------------------------------------------------------------------
# BW-AUD-05: Rate Limiting + Retry-After on Expensive Endpoints
# ---------------------------------------------------------------------------

def test_bw_aud_05_expensive_endpoints_enforce_rate_limits_and_retry_after():
    limiter = _SlidingWindowLimiter(2, 60.0, "limit hit")
    limiter.check("ip:10.0.0.1")
    limiter.check("ip:10.0.0.1")
    with pytest.raises(HTTPException) as exc_info:
        limiter.check("ip:10.0.0.1")
    assert exc_info.value.status_code == 429
    assert int(exc_info.value.headers["Retry-After"]) >= 1
    # Separate client key is unaffected
    limiter.check("ip:10.0.0.2")

    # Confirm endpoints actually wire their limiters
    client = TestClient(app)
    _ai_assist_limiter.clear()
    for _ in range(30):
        r = client.post("/api/parse-requirements", json={"requirements_text": "2BHK"})
        assert r.status_code == 200
    blocked = client.post("/api/parse-requirements", json={"requirements_text": "2BHK"})
    assert blocked.status_code == 429
    assert "Retry-After" in blocked.headers


# ---------------------------------------------------------------------------
# BW-AUD-06: Client IP Proxy Trust Separation
# ---------------------------------------------------------------------------

def test_bw_aud_06_client_ip_respects_trusted_proxies_and_blocks_spoofing(monkeypatch):
    monkeypatch.setattr(settings, "TRUSTED_PROXIES", ["10.0.0.5"])

    req_a = MagicMock()
    req_a.client.host = "10.0.0.5"
    req_a.headers = {"x-forwarded-for": "198.51.100.1, 10.0.0.5"}
    req_b = MagicMock()
    req_b.client.host = "10.0.0.5"
    req_b.headers = {"x-forwarded-for": "198.51.100.2, 10.0.0.5"}
    assert _client_ip(req_a) == "198.51.100.1"
    assert _client_ip(req_b) == "198.51.100.2"

    # Untrusted direct client spoofing X-Forwarded-For is ignored
    spoof = MagicMock()
    spoof.client.host = "203.0.113.99"
    spoof.headers = {"x-forwarded-for": "1.2.3.4"}
    assert _client_ip(spoof) == "203.0.113.99"


# ---------------------------------------------------------------------------
# BW-AUD-07: Cross-Provider Model Bleed & ParseRequirementsRequest Default
# ---------------------------------------------------------------------------

def test_bw_aud_07_execution_resolver_scopes_preferred_model_to_provider():
    repo = MagicMock()
    repo.get_preference.return_value = UserAIPreferenceRecord(
        user_id="u1",
        preferred_provider="groq",
        preferred_model="llama-3.3-70b-versatile",
    )
    repo.get_credential_record.return_value = UserAICredentialRecord(
        id="c1",
        user_id="u1",
        provider="gemini",
        encrypted_api_key=encrypt_api_key("AIzaFakeKey12345678901234567890", "u1", "gemini"),
        key_hint="AIza...7890",
        selected_model=None,
        status="connected",
        created_at="2026-01-01T00:00:00Z",
        updated_at="2026-01-01T00:00:00Z",
    )
    user = AuthenticatedUser(id="u1", name="Test", email="t@e.com", email_verified=True, session_id="s1", token="tok")
    resolver = ExecutionResolver(repo=repo)

    # Different provider must NOT inherit groq's preferred_model
    gem_plan = resolver.resolve_plan(user=user, requested_provider="gemini")
    assert gem_plan.provider == "gemini"
    assert gem_plan.model is None

    # Default ParseRequirementsRequest must NOT override user preference (groq)
    req = ParseRequirementsRequest(requirements_text="3BHK with study")
    assert req.ai_provider is None
    repo.get_credential_record.return_value = UserAICredentialRecord(
        id="c2",
        user_id="u1",
        provider="groq",
        encrypted_api_key=encrypt_api_key("gsk_fake_groq_key_1234567890", "u1", "groq"),
        key_hint="gsk_...7890",
        selected_model=None,
        status="connected",
        created_at="2026-01-01T00:00:00Z",
        updated_at="2026-01-01T00:00:00Z",
    )
    pref_plan = resolver.resolve_plan(user=user, requested_provider=req.ai_provider)
    assert pref_plan.provider == "groq"
    assert pref_plan.model == "llama-3.3-70b-versatile"

    # Explicit deterministic selection always wins
    det_plan = resolver.resolve_plan(user=user, requested_provider="deterministic")
    assert det_plan.execution_mode == "deterministic"
    assert det_plan.provider == "deterministic"


# ---------------------------------------------------------------------------
# BW-AUD-08: AI Advisors Do Not Cache Transient Failures
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_bw_aud_08_advisors_do_not_cache_transient_failures(monkeypatch):
    floorplan_advisor.clear_cache()
    with _LRU_CACHE_LOCK:
        _LRU_CACHE.clear()

    payload = AdvisoryIn(
        plan_hash="hash_aud_08_test",
        plan_verdict="NOT-CERTIFIED-FAIL-STAMP",
        summary_line="Test failure",
        blocking_reasons=["Narrow room"],
        warning_counts={"critical": 1},
        options=[AdvisoryOption(id="add_storey", title="Add storey", effect_line="Adds a level")],
    )

    # First call fails, second call succeeds -> must NOT serve cached failure
    with patch("app.ai.floorplan_advisor._ask_groq", return_value=(None, "unavailable", "HTTP 429")):
        r1 = await floorplan_advisor.advise(payload, api_key="gsk_test", provider="groq")
    assert r1.narrative is None
    assert r1.meta.cached is False

    with patch("app.ai.floorplan_advisor._ask_groq", return_value=("WHY: Room is narrow. OPTION add_storey: Adds one level.", "groq (test)", None)):
        r2 = await floorplan_advisor.advise(payload, api_key="gsk_test", provider="groq")
    assert r2.narrative is not None
    assert r2.meta.cached is False

    # BlueprintAIAdvisorService also must not cache fallback responses on transient errors
    service = BlueprintAIAdvisorService()
    mock_plan = MagicMock(execution_mode="byok_ai", provider="groq", model="llama-3.3-70b-versatile", api_key="k", base_url=None)
    monkeypatch.setattr(service.resolver, "resolve_plan", lambda **kw: mock_plan)
    monkeypatch.setattr(service.resolver, "repo", None)

    req_bp = BlueprintAIAnalysisRequest(warnings=["FAIL-L1: room overlap"], ai_provider="groq")
    with patch.object(service, "_execute_ai_analysis", side_effect=RuntimeError("timeout")):
        fb = await service.analyze_blueprint(req_bp)
    assert fb.meta["fallback_used"] is True
    with _LRU_CACHE_LOCK:
        assert len(_LRU_CACHE) == 0


# ---------------------------------------------------------------------------
# BW-AUD-09: Dry-Channel Flood Telemetry Caches None Properly
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_bw_aud_09_dry_channel_flood_hits_cache():
    hazard_cache.clear()
    call_count = 0

    async def mock_get(self, url, **kwargs):
        nonlocal call_count
        call_count += 1
        return httpx.Response(
            200,
            json={"daily": {"river_discharge": [0.01] * 12}},
            request=httpx.Request("GET", url),
        )

    with patch.object(httpx.AsyncClient, "get", mock_get):
        r1, f1 = await fetch_open_meteo_flood_data(12.97, 77.59)
        r2, f2 = await fetch_open_meteo_flood_data(12.97, 77.59)

    assert (r1, f1) == (None, False)
    assert (r2, f2) == (None, False)
    assert call_count == 1, "Second dry-channel lookup must hit hazard_cache"


# ---------------------------------------------------------------------------
# BW-AUD-10: Concurrent Duplicate Project Name Raises PROJECT_EXISTS (409)
# ---------------------------------------------------------------------------

def test_bw_aud_10_concurrent_project_name_collision_maps_to_project_exists(isolated_db):
    from app.db.database import get_connection
    with get_connection(isolated_db) as conn:
        conn.execute(
            "INSERT INTO user (id, name, email, emailVerified, createdAt, updatedAt) VALUES (?, ?, ?, ?, ?, ?)",
            ("u_dup", "Dup User", "dup@example.com", 1, "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z"),
        )
        conn.commit()

    def _create_one(_):
        proj = ProjectCreate(
            name="Same Study",
            latitude=12.97,
            longitude=77.59,
            parameters={"floors": 1},
        )
        try:
            ProjectRepository.create(proj, user_id="u_dup", db_path=isolated_db)
            return "created"
        except ValueError as exc:
            return "exists" if str(exc).startswith("PROJECT_EXISTS:") else f"unexpected:{exc}"

    with ThreadPoolExecutor(max_workers=4) as ex:
        outcomes = list(ex.map(_create_one, range(4)))

    assert outcomes.count("created") == 1
    assert outcomes.count("exists") == 3

    # Also verify update() collision maps to PROJECT_EXISTS
    p2 = ProjectRepository.create(
        ProjectCreate(name="Other Study", latitude=12.97, longitude=77.59, parameters={"floors": 1}),
        user_id="u_dup",
        db_path=isolated_db,
    )
    with pytest.raises(ValueError, match="PROJECT_EXISTS:"):
        ProjectRepository.update(p2.id, ProjectUpdate(name="Same Study"), user_id="u_dup", db_path=isolated_db)


# ---------------------------------------------------------------------------
# BW-AUD-11: Gemini Dynamic Discovery Capped & Bounded
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_bw_aud_11_gemini_dynamic_discovery_is_capped(monkeypatch):
    adapter = GeminiExplanationAdapter(api_key="AIzaTestKey123", model="gemini-missing")
    tried_urls = []

    async def mock_post(self, url, **kwargs):
        tried_urls.append(str(url))
        return httpx.Response(404, text="not found", request=httpx.Request("POST", url))

    async def mock_validate(key):
        return True, "ok", [f"gemini-extra-{i}" for i in range(25)]

    monkeypatch.setattr(httpx.AsyncClient, "post", mock_post)
    monkeypatch.setattr("app.ai.gemini_adapter.validate_gemini_key", mock_validate)

    _, _, meta = await adapter.generate_explanation({"overall_suitability_score": 80})
    assert meta["provider_used"] == "mock_fallback"
    # 5 initial candidates (1 requested + 4 built-in) + max 3 dynamic = 8 max
    assert len(tried_urls) == len(set(tried_urls))
    assert len(tried_urls) <= 8


# ---------------------------------------------------------------------------
# BW-AUD-13: Brevo Error Log Masks Recipient Email in Production
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_bw_aud_13_brevo_error_log_masks_email_in_production(monkeypatch, caplog):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "BREVO_API_KEY", "xkeysib-test-key")

    async def mock_post(self, url, **kwargs):
        return httpx.Response(
            429,
            text="rate limited for Alice.Engineer@example.com",
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", mock_post)
    with caplog.at_level("ERROR"):
        ok = await send_brevo_otp_email("alice.engineer@example.com", "123456", "email-verification")

    assert ok is False
    assert "alice.engineer@example.com" not in caplog.text.lower()
    assert "123456" not in caplog.text


# ---------------------------------------------------------------------------
# BW-AUD-14: Targeted Session Cache Invalidation & Persistence Warning
# ---------------------------------------------------------------------------

def test_bw_aud_14_targeted_session_invalidation_preserves_other_users():
    with _SESSION_CACHE_LOCK:
        _SESSION_CACHE.clear()
        _SESSION_CACHE["tok_u1"] = (time.time(), AuthenticatedUser(id="u1", name="A", email="a@e.com", email_verified=True, session_id="s1", token="tok_u1"))
        _SESSION_CACHE["tok_u2"] = (time.time(), AuthenticatedUser(id="u2", name="B", email="b@e.com", email_verified=True, session_id="s2", token="tok_u2"))

    removed = invalidate_user_sessions("u1")
    assert removed == 1
    with _SESSION_CACHE_LOCK:
        assert "tok_u1" not in _SESSION_CACHE
        assert "tok_u2" in _SESSION_CACHE
        _SESSION_CACHE.clear()


def test_bw_aud_14_persistence_failure_is_disclosed_in_receipt(isolated_db):
    from app.db.database import get_connection
    from app.schemas.project import ProjectCreate
    from app.db.project_repository import ProjectRepository

    with get_connection(isolated_db) as conn:
        conn.execute(
            "INSERT INTO user (id, name, email, emailVerified, createdAt, updatedAt) VALUES (?, ?, ?, ?, ?, ?)",
            ("u_pers", "Pers User", "pers@example.com", 1, "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z"),
        )
        conn.commit()

    proj = ProjectRepository.create(
        ProjectCreate(name="Pers Study", latitude=12.97, longitude=77.59, parameters={"floors": 1}),
        user_id="u_pers",
        db_path=isolated_db,
    )
    base_req = FloorPlanRequest(
        plot_width_m=10.0, plot_depth_m=12.0, floors=1, building_typology="residential_single",
        required_rooms=["living", "master_bed", "kitchen", "bath_1", "bed_2"],
    )
    exec_in = RecommendationExecuteIn(
        rec_id="rec_test_1",
        strategy_id="reduce_programme",
        request=base_req,
        patch={"required_rooms": ["living", "master_bed", "kitchen", "bath_1"]},
        project_id=proj.id,
    )
    with patch("app.db.project_repository.BlueprintVersionRepository.create_version", side_effect=RuntimeError("disk full")):
        receipt = execute_recommendation(exec_in, user_id="u_pers", db_path=isolated_db)

    assert receipt.applied is True
    assert receipt.resulting_version_id is None
    assert receipt.persistence_warning is not None
    assert "saving the new blueprint version failed" in receipt.persistence_warning.lower()


# ---------------------------------------------------------------------------
# INV-02: SSRF Protection (Private, Loopback, IPv6, DNS Rebinding, Redirects)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "blocked_url",
    [
        "http://127.0.0.1:11434",
        "http://localhost:11434",
        "http://10.0.0.1:11434",
        "http://100.64.0.1:11434",
        "http://[::ffff:100.64.0.1]:11434",
        "http://172.16.0.5:11434",
        "http://192.168.1.1:11434",
        "http://169.254.169.254/latest/meta-data/",
        "http://0.0.0.0:11434",
        "http://[::1]:11434",
        "http://[::ffff:127.0.0.1]:11434",
        "http://[::ffff:169.254.169.254]:80",
        "http://[fc00::1]:11434",
        "http://[fe80::1]:11434",
    ],
)
def test_inv_02_ssrf_blocks_prohibited_destinations_in_production(monkeypatch, blocked_url):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    with pytest.raises(SSRFValidationError):
        validate_outbound_url(blocked_url)


def test_inv_02_ssrf_dns_resolution_and_pinned_clients(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")

    # 1. Domain resolving to private IP is blocked
    with patch.object(socket, "getaddrinfo", return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.5", 0))]):
        with pytest.raises(SSRFValidationError):
            validate_outbound_url("https://rebind.evil.test")

    # 2. Public IP resolves cleanly and creates pinned clients with follow_redirects=False
    with patch.object(socket, "getaddrinfo", return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]):
        url_a, async_client = create_ssrf_safe_async_client("https://ollama.example.com")
        url_s, sync_client = create_ssrf_safe_sync_client("https://ollama.example.com")
    assert url_a == "https://ollama.example.com"
    assert async_client.follow_redirects is False
    assert async_client.trust_env is False
    assert url_s == "https://ollama.example.com"
    assert sync_client.follow_redirects is False
    assert sync_client.trust_env is False


@pytest.mark.asyncio
async def test_bw_aud_02_geocode_cross_cache_preserves_address_details():
    """reverse_geocode_probe -> fetch_reverse_geocode must keep structured address_details."""
    from app.services import geocode_service, external_data_service
    from app.utils.cache_utils import cache

    cache.clear()
    geocode_service._cache._store.clear()
    nominatim_payload = {
        "display_name": "Kutchery Road, Ulsoor, Bengaluru, Karnataka, India",
        "class": "highway",
        "type": "primary",
        "address": {
            "road": "Kutchery Road",
            "suburb": "Ulsoor",
            "city": "Bengaluru",
            "state": "Karnataka",
            "country": "India",
        },
    }

    async def mock_get(self, url, **kwargs):
        return httpx.Response(200, json=nominatim_payload, request=httpx.Request("GET", url))

    with patch.object(httpx.AsyncClient, "get", mock_get), \
         patch.object(geocode_service, "_nominatim_throttle", return_value=None), \
         patch.object(external_data_service, "_nominatim_throttle", return_value=None):
        probe = await geocode_service.reverse_geocode_probe(12.9716, 77.5946)
        assert "address_details" not in probe
        addr, is_fallback = await external_data_service.fetch_reverse_geocode(12.9716, 77.5946)

    assert is_fallback is False
    assert "Kutchery Road" in addr
    details = cache.get(12.9716, 77.5946, "geocode_details")
    assert isinstance(details, dict)
    assert details.get("city") == "Bengaluru"
    assert details.get("road") == "Kutchery Road"


@pytest.mark.asyncio
async def test_inv_02_pinned_backend_resists_dns_rebinding(monkeypatch):
    """After initial resolution, connect_tcp must dial the pinned IP even if DNS flips to 127.0.0.1."""
    from httpcore._backends.anyio import AnyIOBackend

    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    with patch.object(socket, "getaddrinfo", return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]):
        _, async_client = create_ssrf_safe_async_client("https://rebind-test.example.com")

    dialed_hosts = []

    async def fake_connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        dialed_hosts.append(host)
        raise ConnectionRefusedError("mock dial")

    # Simulate DNS changing to loopback AFTER validation
    with patch.object(socket, "getaddrinfo", return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 0))]), \
         patch.object(AnyIOBackend, "connect_tcp", fake_connect_tcp):
        backend = async_client._transport._pool._network_backend
        with pytest.raises(ConnectionRefusedError):
            await backend.connect_tcp("rebind-test.example.com", 443)

    assert dialed_hosts == ["93.184.216.34"]
    await async_client.aclose()
