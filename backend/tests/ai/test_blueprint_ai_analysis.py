"""
test_blueprint_ai_analysis.py — Tests for the AI Blueprint Warning and Plan Advisor service.
Verifies categorization into 7 standard categories, issue grouping, prioritized actions, and deterministic execution.
"""
import pytest
from app.schemas.blueprint_ai import (
    BlueprintAIAnalysisRequest,
    BlueprintAIAnalysisResponse,
)
from app.services.blueprint_ai_advisor import (
    DeterministicWarningAnalyzer,
    BlueprintAIAdvisorService,
)


def test_deterministic_warning_analyzer_categorization():
    sample_warnings = [
        "FAIL-L4: Core accessibility violation: staircase egress blocked by corridor pinch point.",
        "PROP-DIM-01: Master Bedroom aspect ratio 2.45:1 exceeds maximum allowable 2.2:1.",
        "NBC 2016: Kitchen habitable room area 4.8 sqm is below statutory minimum 5.0 sqm.",
        "Circulation clearance violation: secondary passage width 0.85m is below 1.0m requirement.",
        "Vertical stacking deviation: Floor 2 toilet wet wall shifted 1.2m away from Ground Floor shaft.",
        "Vastu advisory: Master Bedroom placed in North-East quadrant contrary to South-West recommendation.",
        "Relaxed high Vastu strictness to medium to accommodate all requested room sizes.",
    ]

    req = BlueprintAIAnalysisRequest(
        warnings=sample_warnings,
        plan_verdict="NOT-CERTIFIED-FAIL-STAMP",
        built_up_area_sqft=2200.0,
        floors=2,
        building_typology="residential_single",
    )

    resp = DeterministicWarningAnalyzer.analyze_deterministic(req)

    assert isinstance(resp, BlueprintAIAnalysisResponse)
    cats = resp.categorized_warnings

    # Verify the 7 categories classification
    assert "Critical Issues" in cats
    assert any("FAIL-L4" in w.original_warning for w in cats["Critical Issues"])
    critical_w = cats["Critical Issues"][0]
    assert critical_w.severity == "critical"
    assert critical_w.requires_professional_review is True
    assert critical_w.ai_priority == "critical"
    assert "rejection" in critical_w.potential_risk.lower()

    assert "Space & Dimension" in cats
    assert any("PROP-DIM" in w.original_warning for w in cats["Space & Dimension"])
    dim_w = [w for w in cats["Space & Dimension"] if "PROP-DIM" in w.original_warning][0]
    assert dim_w.affected_element == "Master Bedroom"

    assert "Building Code & Compliance" in cats
    assert any("NBC 2016" in w.original_warning for w in cats["Building Code & Compliance"])

    assert "Circulation & Accessibility" in cats
    assert any("Circulation clearance" in w.original_warning for w in cats["Circulation & Accessibility"])

    assert "Structural & Engineering" in cats
    assert any("Vertical stacking" in w.original_warning for w in cats["Structural & Engineering"])

    assert "Architectural & Layout" in cats
    assert any("Vastu advisory" in w.original_warning for w in cats["Architectural & Layout"])

    assert "Optimization Opportunities" in cats
    assert any("Relaxed" in w.original_warning for w in cats["Optimization Opportunities"])

    # Verify Grouped Issues
    assert len(resp.grouped_issues) >= 1

    # Verify Prioritized Actions
    assert len(resp.prioritized_actions) >= 3
    # Critical should be first in prioritized actions
    assert resp.prioritized_actions[0].priority.lower() == "critical"

    # Verify Overall Assessment
    assessment = resp.blueprint_assessment
    assert assessment.ready_for_review is False  # Because FAIL-L4 exists
    assert assessment.professional_review_required is True
    assert len(assessment.key_concerns) >= 1
    assert len(assessment.next_steps) >= 3


@pytest.mark.asyncio
async def test_blueprint_ai_advisor_service_execution_and_caching():
    service = BlueprintAIAdvisorService()

    req = BlueprintAIAnalysisRequest(
        warnings=[
            "PROP-DIM-02: Living Room width 2.8m is below comfortable proportion.",
            "Circulation: hallway clearance 0.95m requires expansion.",
        ],
        plan_verdict="ADVISORY",
        built_up_area_sqft=1800.0,
        floors=1,
        ai_provider="deterministic",
    )

    resp1 = await service.analyze_blueprint(req, user=None)
    assert resp1.blueprint_assessment.ready_for_review is True
    assert resp1.meta["execution_mode"] == "deterministic"

    # Second call should hit the LRU cache
    resp2 = await service.analyze_blueprint(req, user=None)
    assert resp2.blueprint_assessment.overall_status_summary == resp1.blueprint_assessment.overall_status_summary


def _has_empty_object_node(node):
    if not isinstance(node, dict):
        return False
    if node.get("type") == "OBJECT" and not node.get("properties"):
        return True
    for prop in (node.get("properties") or {}).values():
        if _has_empty_object_node(prop):
            return True
    if "items" in node and _has_empty_object_node(node["items"]):
        return True
    return False


@pytest.mark.asyncio
async def test_bw006_gemini_schema_strips_freeform_meta_dict(monkeypatch, isolated_db):
    """BW-006 regression: BlueprintAIAnalysisResponse responseSchema sent to Gemini must not
    contain free-form OBJECT types with empty properties (which cause HTTP 400)."""
    import json
    import httpx
    from app.ai.gemini_adapter import to_gemini_schema
    from app.auth.models import AuthenticatedUser
    from app.db.ai_credential_repository import AICredentialRepository
    from app.db.database import get_connection
    from app.services.ai_crypto import encrypt_api_key
    from app.services.blueprint_ai_advisor import _LRU_CACHE

    converted = to_gemini_schema(BlueprintAIAnalysisResponse.model_json_schema())
    assert "meta" not in converted.get("properties", {})
    assert not _has_empty_object_node(converted)

    now = "2026-11-16T12:00:00Z"
    with get_connection(isolated_db) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO user (id, name, email, emailVerified, createdAt, updatedAt) VALUES (?, ?, ?, ?, ?, ?)",
            ("user_bw006_gem", "Gem Tester", "gem006@buildwise.ai", 1, now, now),
        )
        conn.commit()
    repo = AICredentialRepository()
    repo.upsert_credential(
        user_id="user_bw006_gem",
        provider="gemini",
        encrypted_api_key=encrypt_api_key("AIzaSyBW006Key", "user_bw006_gem", "gemini"),
        key_hint="...6Key",
        selected_model="gemini-2.5-flash",
        status="connected",
    )
    user = AuthenticatedUser(
        id="user_bw006_gem", name="Gem Tester", email="gem006@buildwise.ai",
        email_verified=True, image=None, session_id="s_bw6_g", token="t_bw6_g",
    )

    sample_ai_resp = DeterministicWarningAnalyzer.analyze_deterministic(
        BlueprintAIAnalysisRequest(warnings=["NBC 2016: Kitchen area check"], floors=1)
    ).model_dump()
    sample_ai_resp.pop("meta", None)
    captured_schemas = []

    async def mock_gemini_post(self, url: str, headers=None, json=None, **kwargs):
        schema_sent = (json or {}).get("generationConfig", {}).get("responseSchema", {})
        captured_schemas.append(schema_sent)
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": __import__("json").dumps(sample_ai_resp)}]}}]},
            request=httpx.Request("POST", str(url)),
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", mock_gemini_post)
    _LRU_CACHE.clear()
    service = BlueprintAIAdvisorService()
    req = BlueprintAIAnalysisRequest(
        warnings=["NBC 2016: Kitchen area check"],
        floors=1,
        ai_provider="gemini",
    )
    resp = await service.analyze_blueprint(req, user=user)
    assert resp.meta["execution_mode"] == "byok_ai"
    assert len(captured_schemas) == 1
    assert not _has_empty_object_node(captured_schemas[0])


@pytest.mark.asyncio
async def test_bw006_ollama_routing_and_honest_provenance(monkeypatch, isolated_db):
    """BW-006 regression: Ollama routes to /api/chat when healthy, and falls back with
    explicit deterministic provenance when unreachable (never claiming byok_ai)."""
    import httpx
    from app.auth.models import AuthenticatedUser
    from app.db.ai_credential_repository import AICredentialRepository
    from app.db.database import get_connection
    from app.services.ai_crypto import encrypt_api_key
    from app.services.blueprint_ai_advisor import _LRU_CACHE

    now = "2026-11-16T12:00:00Z"
    with get_connection(isolated_db) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO user (id, name, email, emailVerified, createdAt, updatedAt) VALUES (?, ?, ?, ?, ?, ?)",
            ("user_bw006_oll", "Ollama Tester", "oll006@buildwise.ai", 1, now, now),
        )
        conn.commit()
    repo = AICredentialRepository()
    repo.upsert_credential(
        user_id="user_bw006_oll",
        provider="ollama",
        encrypted_api_key=encrypt_api_key("local-ollama", "user_bw006_oll", "ollama"),
        key_hint="local",
        base_url="http://localhost:11434",
        selected_model="llama3:latest",
        status="connected",
    )
    user = AuthenticatedUser(
        id="user_bw006_oll", name="Ollama Tester", email="oll006@buildwise.ai",
        email_verified=True, image=None, session_id="s_bw6_o", token="t_bw6_o",
    )

    sample_ai_resp = DeterministicWarningAnalyzer.analyze_deterministic(
        BlueprintAIAnalysisRequest(warnings=["Circulation clearance check"], floors=1)
    ).model_dump()
    sample_ai_resp.pop("meta", None)
    called_urls = []

    async def mock_ollama_ok(self, url: str, json=None, **kwargs):
        called_urls.append((str(url), (json or {}).get("model")))
        return httpx.Response(
            200,
            json={"message": {"role": "assistant", "content": __import__("json").dumps(sample_ai_resp)}},
            request=httpx.Request("POST", str(url)),
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", mock_ollama_ok)
    _LRU_CACHE.clear()
    service = BlueprintAIAdvisorService()
    req = BlueprintAIAnalysisRequest(warnings=["Circulation clearance check"], floors=1, ai_provider="ollama")
    resp_ok = await service.analyze_blueprint(req, user=user)
    assert called_urls == [("http://localhost:11434/api/chat", "llama3:latest")]
    assert resp_ok.meta["execution_mode"] == "byok_ai"
    assert resp_ok.meta["provider_used"] == "ollama (llama3:latest)"
    assert resp_ok.meta["fallback_used"] is False

    # Now simulate Ollama unreachable -> MUST report deterministic_fallback, NOT byok_ai
    async def mock_ollama_down(self, url: str, **kwargs):
        raise httpx.ConnectError("Connection refused")

    monkeypatch.setattr(httpx.AsyncClient, "post", mock_ollama_down)
    _LRU_CACHE.clear()
    resp_down = await service.analyze_blueprint(req, user=user)
    assert resp_down.meta["execution_mode"] == "deterministic"
    assert resp_down.meta["provider_used"] == "deterministic_fallback"
    assert resp_down.meta["fallback_used"] is True

