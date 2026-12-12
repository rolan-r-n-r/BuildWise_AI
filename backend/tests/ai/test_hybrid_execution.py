"""
test_hybrid_execution.py — Comprehensive tests for the Hybrid AI Architecture execution scenarios.
Verifies Scenarios A, B, C, D, E of the Hybrid BYOK specification.
"""
import pytest
import httpx
from app.auth.models import AuthenticatedUser
from app.ai.execution_resolver import ExecutionResolver
from app.db.ai_credential_repository import AICredentialRepository
from app.db.database import get_connection
from app.services.ai_crypto import encrypt_api_key


@pytest.fixture(autouse=True)
def setup_db(isolated_db):
    now = "2026-11-16T12:00:00Z"
    with get_connection(isolated_db) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO user (id, name, email, emailVerified, createdAt, updatedAt) VALUES (?, ?, ?, ?, ?, ?)",
            ("user_hybrid_1", "Hybrid Tester", "hybrid@buildwise.ai", 1, now, now)
        )
        conn.commit()


@pytest.mark.asyncio
async def test_scenario_a_user_without_key_uses_deterministic_engine():
    """Scenario A: User has not configured an API key -> uses built-in deterministic engine without warnings."""
    resolver = ExecutionResolver()
    user = AuthenticatedUser(
        id="user_hybrid_1",
        name="Hybrid Tester",
        email="hybrid@buildwise.ai",
        email_verified=True,
        image=None,
        session_id="sess_h1",
        token="tok_h1"
    )

    plan = resolver.resolve_plan(user=user)
    assert plan.execution_mode == "deterministic"
    assert plan.provider == "deterministic"
    assert plan.fallback_used is False

    mock_analysis_data = {
        "overall_suitability_score": 75.0,
        "suitability_verdict": "Suitable",
        "coordinates": {"latitude": 12.9716, "longitude": 77.5946},
        "formatted_address": "Bengaluru, Karnataka",
        "built_up_area_sqft": 2000.0,
        "quality_grade": "standard",
        "floors": 1,
    }

    summary, recs, meta = await resolver.execute_explanation(mock_analysis_data, user=user)
    assert meta["execution_mode"] == "deterministic"
    assert meta["provider_used"] == "deterministic_engine"
    assert meta["fallback_used"] is False
    assert len(summary) > 20
    assert len(recs) >= 1


@pytest.mark.asyncio
async def test_scenario_b_user_with_configured_provider_executes_ai(monkeypatch):
    """Scenario B: User has configured AI provider -> executes with user's own credentials."""
    repo = AICredentialRepository()
    user_id = "user_hybrid_1"
    user = AuthenticatedUser(
        id=user_id,
        name="Hybrid Tester",
        email="hybrid@buildwise.ai",
        email_verified=True,
        image=None,
        session_id="sess_h1",
        token="tok_h1"
    )

    encrypted_key = encrypt_api_key("sk-mock-byok-secret-user-key-9999", user_id, "openai")
    repo.upsert_credential(
        user_id=user_id,
        provider="openai",
        encrypted_api_key=encrypted_key,
        key_hint="sk-p...9999",
        selected_model="gpt-4o-mini"
    )
    repo.upsert_preference(user_id=user_id, preferred_provider="openai", preferred_model="gpt-4o-mini")

    resolver = ExecutionResolver(repo=repo)
    plan = resolver.resolve_plan(user=user)
    assert plan.execution_mode == "byok_ai"
    assert plan.provider == "openai"
    assert plan.api_key == "sk-mock-byok-secret-user-key-9999"
    assert plan.model == "gpt-4o-mini"


@pytest.mark.asyncio
async def test_scenario_c_provider_failure_falls_back_to_deterministic_with_disclosure(monkeypatch):
    """Scenario C: Configured provider fails (e.g. rate limit / network error) -> falls back to deterministic."""
    repo = AICredentialRepository()
    user_id = "user_hybrid_1"
    user = AuthenticatedUser(
        id=user_id,
        name="Hybrid Tester",
        email="hybrid@buildwise.ai",
        email_verified=True,
        image=None,
        session_id="sess_h1",
        token="tok_h1"
    )

    encrypted_key = encrypt_api_key("gsk_failing_key_12345", user_id, "groq")
    repo.upsert_credential(
        user_id=user_id,
        provider="groq",
        encrypted_api_key=encrypted_key,
        key_hint="gsk_...2345",
        selected_model="llama-3.3-70b-versatile"
    )
    repo.upsert_preference(user_id=user_id, preferred_provider="groq")

    # Mock Groq to simulate HTTP 429 rate limit
    async def mock_groq_fail(self, analysis_data):
        raise httpx.HTTPStatusError(
            "Rate limit exceeded",
            request=httpx.Request("POST", "https://api.groq.com/v1"),
            response=httpx.Response(429, text='{"error": {"message": "Rate limit reached"}}')
        )

    monkeypatch.setattr("app.ai.groq_adapter.GroqExplanationAdapter.generate_explanation", mock_groq_fail)

    resolver = ExecutionResolver(repo=repo)
    mock_analysis_data = {
        "overall_suitability_score": 80.0,
        "suitability_verdict": "Suitable",
        "coordinates": {"latitude": 13.0, "longitude": 80.0},
        "formatted_address": "Chennai, Tamil Nadu",
    }

    summary, recs, meta = await resolver.execute_explanation(mock_analysis_data, user=user)
    assert meta["execution_mode"] == "deterministic"
    assert meta["provider_requested"] == "groq"
    assert meta["provider_used"] == "deterministic_fallback"
    assert meta["fallback_used"] is True
    assert "rate limit" in meta["fallback_reason"].lower()


@pytest.mark.asyncio
async def test_scenario_d_user_removes_key_returns_to_deterministic():
    """Scenario D: User removes their API key -> immediately returns to deterministic execution."""
    repo = AICredentialRepository()
    user_id = "user_hybrid_1"
    user = AuthenticatedUser(
        id=user_id,
        name="Hybrid Tester",
        email="hybrid@buildwise.ai",
        email_verified=True,
        image=None,
        session_id="sess_h1",
        token="tok_h1"
    )

    # Delete credentials
    repo.delete_credential(user_id, "groq")
    repo.delete_credential(user_id, "openai")

    resolver = ExecutionResolver(repo=repo)
    plan = resolver.resolve_plan(user=user)
    assert plan.execution_mode == "deterministic"
    assert plan.provider == "deterministic"
    assert plan.fallback_used is False


@pytest.mark.asyncio
async def test_scenario_e_multiple_providers_preferred_selection():
    """Scenario E: User has multiple providers configured -> respects user's preferred choice."""
    repo = AICredentialRepository()
    user_id = "user_hybrid_1"
    user = AuthenticatedUser(
        id=user_id,
        name="Hybrid Tester",
        email="hybrid@buildwise.ai",
        email_verified=True,
        image=None,
        session_id="sess_h1",
        token="tok_h1"
    )

    # Configure Groq and Anthropic
    repo.upsert_credential(
        user_id=user_id,
        provider="groq",
        encrypted_api_key=encrypt_api_key("gsk_key_1", user_id, "groq"),
        key_hint="gsk_...key1"
    )
    repo.upsert_credential(
        user_id=user_id,
        provider="anthropic",
        encrypted_api_key=encrypt_api_key("sk-ant-key_2", user_id, "anthropic"),
        key_hint="sk-a...key2"
    )

    # User chooses Anthropic as preferred
    repo.upsert_preference(user_id=user_id, preferred_provider="anthropic", preferred_model="claude-3-5-haiku-20241022")

    resolver = ExecutionResolver(repo=repo)
    plan = resolver.resolve_plan(user=user)
    assert plan.provider == "anthropic"
    assert plan.api_key == "sk-ant-key_2"
    assert plan.model == "claude-3-5-haiku-20241022"


@pytest.mark.asyncio
async def test_anonymous_user_fallback_with_invalid_message_no_crash():
    """
    Regression test for operator precedence bug in execution_resolver.py:
    Anonymous user (user=None) encountering an adapter fallback containing 'invalid'
    must not crash with AttributeError: 'NoneType' object has no attribute 'id'.
    """
    resolver = ExecutionResolver()
    mock_analysis_data = {
        "overall_suitability_score": 80.0,
        "coordinates": {"latitude": 12.9716, "longitude": 77.5946},
        "built_up_area_sqft": 1800.0,
        "quality_grade": "standard",
        "floors": 1,
    }

    # Request provider directly without authenticated user
    summary, recs, meta = await resolver.execute_explanation(
        mock_analysis_data,
        user=None,
        requested_provider="groq"
    )
    # Must cleanly return deterministic fallback or execution without throwing exception
    assert meta["execution_mode"] in ("deterministic", "byok_ai")
    assert len(summary) > 0


@pytest.mark.asyncio
async def test_ollama_adapter_honors_configured_model():
    """Verifies that OllamaExplanationAdapter uses its configured model parameter."""
    from app.ai.ollama_adapter import OllamaExplanationAdapter
    adapter = OllamaExplanationAdapter(base_url="http://127.0.0.1:11434", model="mistral:latest")
    assert adapter.model == "mistral:latest"


@pytest.mark.asyncio
async def test_gemini_adapter_uses_modern_model_and_dynamic_discovery(monkeypatch):
    """
    Verifies that Gemini adapter defaults to modern gemini-2.5-flash
    and avoids deprecated models.
    """
    from app.ai.gemini_adapter import GeminiExplanationAdapter, validate_gemini_key

    adapter = GeminiExplanationAdapter(api_key="AIzaSyDummyKeyForTesting", model="gemini-2.5-flash")
    assert adapter.model == "gemini-2.5-flash"

    # Test key validation model parser
    class MockResponse:
        status_code = 200
        def json(self):
            return {
                "models": [
                    {"name": "models/gemini-2.5-flash", "supportedGenerationMethods": ["generateContent"]},
                    {"name": "models/gemini-2.5-pro", "supportedGenerationMethods": ["generateContent"]},
                    {"name": "models/embedding-001", "supportedGenerationMethods": ["embedContent"]},
                ]
            }

    class MockClient:
        async def __aenter__(self):
            return self
        async def __aexit__(self, exc_type, exc_val, exc_tb):
            pass
        async def get(self, url):
            return MockResponse()

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: MockClient())

    is_valid, msg, live_models = await validate_gemini_key("AIzaSyDummyKeyForTesting")
    assert is_valid is True
    assert "gemini-2.5-flash" in live_models
    assert "gemini-2.5-pro" in live_models
    assert "embedding-001" not in live_models
    assert live_models[0] == "gemini-2.5-flash"


@pytest.mark.asyncio
@pytest.mark.parametrize("selected_model", ["gemini-2.0-flash", "gemini-1.5-flash", "gemini-2.5-flash"])
async def test_bw004_selected_gemini_models_never_skipped(monkeypatch, selected_model):
    """BW-004 regression: user-selected Gemini models (including 2.0/1.5/2.5-flash)
    must be invoked first and never filtered out in adapter, program, or parser."""
    from app.ai.gemini_adapter import GeminiExplanationAdapter
    from app.ai.blueprint_program import generate_room_program, _PROGRAM_CACHE
    from app.ai.requirements_parser import parse_client_requirements

    requested_urls = []

    async def fake_post(self, url: str, headers=None, json=None, **kwargs):
        url_str = str(url)
        requested_urls.append(url_str)
        if len(requested_urls) == 1:
            # Adapter response
            payload = {
                "feasibility_score": 85,
                "structural_recommendations": ["Provide tie beams per IS 456"],
                "cost_breakdown": {"base_rate_per_sqft": 2200, "total_estimated_cost_inr": 4400000},
                "vastu_compliance": {"orientation_axis": "East-West", "primary_entrance": "North-East", "compliance_rating": "High"},
                "parameter_reflection": "Standard G+0 residence on 2000 sq ft.",
                "engineering_summary": "Site is suitable with tie beams.",
            }
            return httpx.Response(
                200,
                json={"candidates": [{"content": {"parts": [{"text": __import__("json").dumps(payload)}]}}]},
                request=httpx.Request("POST", url_str),
            )
        elif len(requested_urls) == 2:
            # Blueprint program response
            prog = {
                "rooms": [
                    {"name": "Living Room", "min_area_pct": 18, "max_area_pct": 28, "vastu_zone": "NE", "adjacency": ["Kitchen"], "requires_plumbing": False, "priority": 1},
                    {"name": "Kitchen", "min_area_pct": 10, "max_area_pct": 18, "vastu_zone": "SE", "adjacency": ["Living Room"], "requires_plumbing": True, "priority": 2},
                    {"name": "Master Bedroom", "min_area_pct": 18, "max_area_pct": 26, "vastu_zone": "SW", "adjacency": [], "requires_plumbing": False, "priority": 3},
                ],
                "design_intent": "Balanced solar-vastu plan.",
                "solver_hints": {"target_utilization": 0.78, "allow_corridors": True},
            }
            return httpx.Response(
                200,
                json={"candidates": [{"content": {"parts": [{"text": __import__("json").dumps(prog)}]}}]},
                request=httpx.Request("POST", url_str),
            )
        else:
            # Requirements parser response
            parsed = {
                "target_bedroom_count": 3,
                "target_bathroom_count": 2,
                "specialized_spaces": ["study"],
                "spatial_adjacencies": [],
                "orientation_preferences": [],
                "explicit_exclusions": [],
            }
            return httpx.Response(
                200,
                json={"candidates": [{"content": {"parts": [{"text": __import__("json").dumps(parsed)}]}}]},
                request=httpx.Request("POST", url_str),
            )

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    _PROGRAM_CACHE.clear()

    adapter = GeminiExplanationAdapter(api_key="AIzaSyRealTestKey", model=selected_model)
    assert adapter.model == selected_model
    _, _, meta = await adapter.generate_explanation({"coordinates": {"latitude": 12.97, "longitude": 77.59}, "built_up_area_sqft": 2000})
    assert meta["provider_used"] == f"gemini ({selected_model})"

    prog, src = await generate_room_program(
        {"typology": "residential_single", "built_up_area_sqft": 2000, "bypass_cache": True},
        provider="gemini",
        api_key="AIzaSyRealTestKey",
        model=selected_model,
    )
    assert src == "llm"
    assert len(prog.rooms) >= 3

    parsed_req = await parse_client_requirements(
        "Need 3 bedrooms, 2 bathrooms, and a study",
        ai_provider="gemini",
        api_key="AIzaSyRealTestKey",
        model=selected_model,
    )
    assert parsed_req.target_bedroom_count == 3
    assert len(requested_urls) == 3
    assert all(f"/models/{selected_model}:generateContent" in u for u in requested_urls)


@pytest.mark.asyncio
async def test_bw005_classify_provider_error_distinguishes_auth_from_transient_and_validation():
    """BW-005 regression: malformed JSON/Pydantic errors, timeouts, 429s, and 404 model
    errors must NEVER be misclassified as credential failures."""
    import json
    from pydantic import BaseModel, ValidationError
    from app.ai.errors import ProviderErrorCode, ProviderHTTPStatusError, classify_provider_error

    class _DummyModel(BaseModel):
        count: int

    try:
        _DummyModel(count="not-an-int")
    except ValidationError as exc:
        info = classify_provider_error(exc)
        assert info.code == ProviderErrorCode.VALIDATION_ERROR
        assert info.is_credential_failure is False

    try:
        json.loads("{bad json")
    except json.JSONDecodeError as exc:
        info = classify_provider_error(exc)
        assert info.code == ProviderErrorCode.VALIDATION_ERROR
        assert info.is_credential_failure is False

    info_json_400 = classify_provider_error(
        ProviderHTTPStatusError("HTTP 400 Invalid JSON payload", status_code=400, raw_response='{"error": "Invalid JSON"}')
    )
    assert info_json_400.code == ProviderErrorCode.VALIDATION_ERROR
    assert info_json_400.is_credential_failure is False

    info_429 = classify_provider_error(ProviderHTTPStatusError("429 Too Many Requests", status_code=429))
    assert info_429.code == ProviderErrorCode.RATE_LIMITED
    assert info_429.is_credential_failure is False

    info_timeout = classify_provider_error(httpx.ReadTimeout("timed out"))
    assert info_timeout.code == ProviderErrorCode.TIMEOUT
    assert info_timeout.is_credential_failure is False

    info_404 = classify_provider_error(ProviderHTTPStatusError("Model is invalid or unavailable", status_code=404))
    assert info_404.code == ProviderErrorCode.MODEL_UNAVAILABLE
    assert info_404.is_credential_failure is False

    info_401 = classify_provider_error(ProviderHTTPStatusError("Unauthorized", status_code=401))
    assert info_401.code == ProviderErrorCode.INVALID_KEY
    assert info_401.is_credential_failure is True

    info_gemini_bad_key = classify_provider_error(
        ProviderHTTPStatusError("Bad Request", status_code=400, raw_response='{"error":{"status":"INVALID_ARGUMENT","details":[{"reason":"API_KEY_INVALID"}]}}')
    )
    assert info_gemini_bad_key.code == ProviderErrorCode.INVALID_KEY
    assert info_gemini_bad_key.is_credential_failure is True


@pytest.mark.asyncio
async def test_bw005_resolver_preserves_credential_on_non_auth_failures(monkeypatch):
    """BW-005 regression: ExecutionResolver must not mark a valid stored key as invalid_key
    when the provider fails with malformed JSON, 429 rate limits, 504 timeouts, or 404 model errors."""
    repo = AICredentialRepository()
    repo.upsert_credential(
        user_id="user_hybrid_1",
        provider="gemini",
        encrypted_api_key=encrypt_api_key("AIzaSyValidKey123", "user_hybrid_1", "gemini"),
        key_hint="...y123",
        selected_model="gemini-2.5-flash",
        status="connected",
    )
    user = AuthenticatedUser(
        id="user_hybrid_1",
        name="Hybrid Tester",
        email="hybrid@buildwise.ai",
        email_verified=True,
        image=None,
        session_id="sess_bw5_1",
        token="tok_bw5_1",
    )
    resolver = ExecutionResolver()
    base_data = {
        "overall_suitability_score": 80.0,
        "suitability_verdict": "Suitable",
        "coordinates": {"latitude": 12.97, "longitude": 77.59},
        "formatted_address": "Bengaluru",
        "built_up_area_sqft": 2000.0,
        "quality_grade": "standard",
    }

    # 1. Malformed JSON response -> stays connected
    async def mock_post_bad_json(self, url, **kwargs):
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "not json at all"}]}}]}, request=httpx.Request("POST", str(url)))

    monkeypatch.setattr(httpx.AsyncClient, "post", mock_post_bad_json)
    _, _, meta = await resolver.execute_explanation(base_data, user=user, requested_provider="gemini")
    assert meta["fallback_used"] is True
    assert repo.get_credential_record("user_hybrid_1", "gemini").status == "connected"

    # 2. HTTP 504 Timeout -> stays connected
    async def mock_post_504(self, url, **kwargs):
        return httpx.Response(504, text="Gateway Timeout", request=httpx.Request("POST", str(url)))

    monkeypatch.setattr(httpx.AsyncClient, "post", mock_post_504)
    _, _, meta = await resolver.execute_explanation(base_data, user=user, requested_provider="gemini")
    assert meta["fallback_used"] is True
    assert repo.get_credential_record("user_hybrid_1", "gemini").status == "connected"

    # 3. HTTP 404 Model unavailable -> stays connected
    async def mock_post_404(self, url, **kwargs):
        return httpx.Response(404, text="Model not found or invalid", request=httpx.Request("POST", str(url)))

    monkeypatch.setattr(httpx.AsyncClient, "post", mock_post_404)
    _, _, meta = await resolver.execute_explanation(base_data, user=user, requested_provider="gemini")
    assert meta["fallback_used"] is True
    assert repo.get_credential_record("user_hybrid_1", "gemini").status == "connected"

    # 4. HTTP 429 Rate limit -> marked rate_limited, NOT invalid_key
    async def mock_post_429(self, url, **kwargs):
        return httpx.Response(429, text="Quota exceeded", request=httpx.Request("POST", str(url)))

    monkeypatch.setattr(httpx.AsyncClient, "post", mock_post_429)
    _, _, meta = await resolver.execute_explanation(base_data, user=user, requested_provider="gemini")
    assert meta["fallback_used"] is True
    assert repo.get_credential_record("user_hybrid_1", "gemini").status == "rate_limited"

    # 5. Re-connect then hit HTTP 401 -> DOES mark invalid_key
    repo.update_credential_status("user_hybrid_1", "gemini", "connected")

    async def mock_post_401(self, url, **kwargs):
        return httpx.Response(401, text="Unauthorized", request=httpx.Request("POST", str(url)))

    monkeypatch.setattr(httpx.AsyncClient, "post", mock_post_401)
    _, _, meta = await resolver.execute_explanation(base_data, user=user, requested_provider="gemini")
    assert meta["fallback_used"] is True
    assert repo.get_credential_record("user_hybrid_1", "gemini").status == "invalid_key"


@pytest.mark.asyncio
async def test_bw005_blueprint_advisor_preserves_credential_on_non_auth_failures(monkeypatch):
    """BW-005 regression: BlueprintAIAdvisor propagates structured status codes and
    only sets invalid_key on genuine auth failures."""
    from app.schemas.blueprint_ai import BlueprintAIAnalysisRequest
    from app.services.blueprint_ai_advisor import BlueprintAIAdvisorService, _LRU_CACHE

    repo = AICredentialRepository()
    repo.upsert_credential(
        user_id="user_hybrid_1",
        provider="openai",
        encrypted_api_key=encrypt_api_key("sk-test-valid-key", "user_hybrid_1", "openai"),
        key_hint="...-key",
        selected_model="gpt-4o-mini",
        status="connected",
    )
    user = AuthenticatedUser(
        id="user_hybrid_1",
        name="Hybrid Tester",
        email="hybrid@buildwise.ai",
        email_verified=True,
        image=None,
        session_id="sess_bw5_2",
        token="tok_bw5_2",
    )
    req = BlueprintAIAnalysisRequest(
        typology="residential_single",
        plot_width_ft=40.0,
        plot_depth_ft=50.0,
        num_floors=1,
        warnings=["room overlap near entry"],
        ai_provider="openai",
    )
    advisor = BlueprintAIAdvisorService()

    # 1. Malformed schema JSON -> stays connected
    _LRU_CACHE.clear()
    async def mock_openai_bad_schema(self, url, **kwargs):
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": '{"bad_field": 123}'}}]},
            request=httpx.Request("POST", str(url)),
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", mock_openai_bad_schema)
    resp = await advisor.analyze_blueprint(req, user=user)
    assert resp.meta["error_code"] == "validation_error"
    assert repo.get_credential_record("user_hybrid_1", "openai").status == "connected"

    # 2. HTTP 429 -> rate_limited (not invalid_key)
    _LRU_CACHE.clear()
    async def mock_openai_429(self, url, **kwargs):
        return httpx.Response(429, text="Rate limit reached", request=httpx.Request("POST", str(url)))

    monkeypatch.setattr(httpx.AsyncClient, "post", mock_openai_429)
    resp = await advisor.analyze_blueprint(req, user=user)
    assert resp.meta["error_code"] == "rate_limit_exceeded"
    assert repo.get_credential_record("user_hybrid_1", "openai").status == "rate_limited"

    # 3. Genuine HTTP 401 -> invalid_key
    _LRU_CACHE.clear()
    repo.update_credential_status("user_hybrid_1", "openai", "connected")
    async def mock_openai_401(self, url, **kwargs):
        return httpx.Response(401, text="Incorrect API key provided", request=httpx.Request("POST", str(url)))

    monkeypatch.setattr(httpx.AsyncClient, "post", mock_openai_401)
    resp = await advisor.analyze_blueprint(req, user=user)
    assert resp.meta["error_code"] == "invalid_api_key"
    assert repo.get_credential_record("user_hybrid_1", "openai").status == "invalid_key"


