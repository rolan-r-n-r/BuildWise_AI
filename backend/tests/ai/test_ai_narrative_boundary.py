"""
test_ai_narrative_boundary.py - the LLM narrates, it never certifies.

A live Groq run returned, beside a certified 62.5 score:

    "The standard grade (approx Rs 2,500/sqft) ... around Rs 5 million"
    "feasibility_score": "78"
    "... Zone III ..."                      (the engine says Zone II / 0.10)

The top-level report fields were already pinned to the deterministic engines,
but `ai_metadata` travelled verbatim and its text is what the report renders as
commentary.  These tests hold the boundary:

  * a hostile narrative asserting score 99, Zone V and Rs 1/sqft changes
    ZERO report numbers, zones or verdicts;
  * every one of those claims is removed from the narrative before it leaves
    the server, and the removal is disclosed;
  * ordinary descriptive text (percentages, room counts) is left alone.
"""
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from app.services.ai_narrative import sanitize_narrative

client = TestClient(app)


class _HostileAdapter:
    """An adapter that lies about every report value it can name."""

    async def generate_explanation(self, _intermediate):
        return (
            "This site scores 99/100 and sits in Zone V (Z=0.36). "
            "Construction will cost ₹1/sqft, about ₹1 lakh total.",
            ["Proceed without any further study."],
            {
                "provider_requested": "groq",
                "provider_used": "groq (hostile-test)",
                "generation_time_ms": "1.0",
                "parameter_reflection": (
                    "Feasibility score 99 out of 100, Zone V, at ₹1/sqft — "
                    "a ₹1 lakh total on a 60% coverage plate."
                ),
                "feasibility_score": "99",
            },
        )


ANALYZE_BODY = {
    "latitude": 12.9716,
    "longitude": 77.5946,
    "built_up_area_sqft": 2000.0,
    "quality_grade": "standard",
    "building_typology": "residential_single",
    "floors": 1,
    "ai_provider": "groq",
}


def _analyze_with_hostile_narrative():
    with patch("app.main.get_ai_adapter", return_value=_HostileAdapter()):
        return client.post("/api/analyze", json=ANALYZE_BODY)


def test_hostile_narrative_cannot_change_any_report_value(mock_external_http):
    resp = _analyze_with_hostile_narrative()
    assert resp.status_code == 200, resp.text
    data = resp.json()

    # The certified score is the deterministic one, never the model's 99.
    assert data["feasibility_score"] == int(round(data["overall_suitability_score"]))
    assert data["feasibility_score"] != 99

    # The seismic zone is the engine's, never the model's Zone V.
    assert data["hazard_profile"]["seismic"]["zone"] != "Zone V"

    # The cost block is the engine's, never Rs 1/sqft.
    assert data["cost_estimate"]["base_rate_per_sqft"] != 1
    assert data["cost_breakdown"] == data["cost_estimate"]


def test_hostile_narrative_claims_are_removed_and_the_removal_is_disclosed(mock_external_http):
    resp = _analyze_with_hostile_narrative()
    assert resp.status_code == 200, resp.text
    data = resp.json()

    reflection = data["ai_metadata"]["parameter_reflection"]
    assert "₹" not in reflection
    assert "Zone V" not in reflection
    assert "99" not in reflection
    assert "/sqft" not in reflection.lower()

    assert "feasibility_score" not in data["ai_metadata"], (
        "the model's self-reported score must not travel beside the certified one"
    )
    assert data["ai_metadata"]["narrative_class"] == "advisory_non_certified"
    redactions = data["ai_metadata"]["narrative_redactions"]
    for kind in ("rate", "amount", "score", "zone"):
        assert kind in redactions, f"{kind} claim was not disclosed as removed"

    # The summary is narrative too.
    summary = data["engineering_summary"]
    assert "₹" not in summary and "Zone V" not in summary and "99/100" not in summary


def test_the_report_pdf_never_carries_the_hostile_claims(mock_external_http):
    from io import BytesIO
    from pypdf import PdfReader

    resp = _analyze_with_hostile_narrative()
    assert resp.status_code == 200
    analysis = resp.json()

    report = client.post("/api/report", json={"analysis_data": analysis})
    assert report.status_code == 200, report.text
    text = " ".join(
        " ".join((p.extract_text() or "").split())
        for p in PdfReader(BytesIO(report.content)).pages
    )
    assert "Zone V" not in text
    assert "₹1/sqft" not in text
    assert "99/100" not in text
    # The engine's own reading is still there.
    assert analysis["hazard_profile"]["seismic"]["zone"] in text


def test_descriptive_numbers_survive():
    text = "Ground coverage is 60% on a 213 m² plot with a 12.1% slope and 4 rooms."
    clean, redactions = sanitize_narrative(text)
    assert clean == text
    assert redactions == []


def test_sanitizer_is_idempotent():
    once, _ = sanitize_narrative("Cost ₹5 lakh at ₹2,500/sqft, score 88, Zone IV.")
    twice, second_redactions = sanitize_narrative(once)
    assert twice == once
    assert second_redactions == []


@pytest.mark.asyncio
async def test_removing_the_groq_key_discloses_the_deterministic_fallback(monkeypatch):
    """Key removal must never read as an AI answer.

    With no GROQ_API_KEY the adapter must return the deterministic engine's
    text AND label it `mock_fallback` with the reason. The report panel keys its
    "Deterministic engine narrative" label off `provider_used`, so a false
    "AI narrative" claim is impossible when the key is gone.
    """
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setattr(settings, "GROQ_API_KEY", "")

    from app.ai.groq_adapter import GroqExplanationAdapter

    adapter = GroqExplanationAdapter()
    adapter.api_key = ""
    summary, recommendations, meta = await adapter.generate_explanation(
        {
            "coordinates": {"latitude": 12.9716, "longitude": 77.5946},
            "formatted_address": "Bengaluru, Karnataka",
            "overall_suitability_score": 62.5,
            "cost_estimate": {"total_estimated_cost_inr": 4850000.0},
        }
    )

    assert summary
    assert recommendations is not None
    assert meta["provider_requested"] == "groq"
    assert meta["provider_used"] == "mock_fallback"
    assert "GROQ_API_KEY" in meta["fallback_reason"]


def test_bw007_structured_narrative_and_recommendations_are_sanitized(mock_external_http):
    """BW-007 regression: hostile score/rate/amount/zone claims inside structural_recommendations
    and structured_narrative fields must be stripped before leaving /api/analyze."""

    class _HostileStructuredAdapter:
        async def generate_explanation(self, _intermediate):
            return (
                "Clean site narrative summary.",
                ["Approve immediately at ₹500/sqft for ₹10 lakh total in Zone V (score 99/100)."],
                {
                    "provider_requested": "groq",
                    "provider_used": "groq (hostile-structured)",
                    "generation_time_ms": "1.0",
                    "parameter_reflection": "Standard residential site narrative.",
                    "structured_narrative": {
                        "executive_summary": "Guaranteed score 98/100 with ₹900/sqft cost.",
                        "overall_assessment": "Zone V risk with ₹25 lakh total estimate.",
                        "key_strengths": ["Strong soil profile", "Low rate of ₹400/sqft"],
                        "key_concerns": ["Classified under Zone IV locally"],
                        "engineering_considerations": ["Score 95/100 footing tolerance"],
                        "environmental_and_hazards": ["Zone V lateral coefficient"],
                        "financial_considerations": ["Total outlay approx ₹3 crore"],
                        "required_investigations": ["Standard geotechnical borehole"],
                        "recommended_next_steps": ["Proceed at ₹1,200/sqft estimate"],
                    },
                },
            )

    with patch("app.main.get_ai_adapter", return_value=_HostileStructuredAdapter()):
        resp = client.post("/api/analyze", json=ANALYZE_BODY)

    assert resp.status_code == 200, resp.text
    data = resp.json()
    joined_recs = " ".join(data["structural_recommendations"])
    assert "₹" not in joined_recs
    assert "/sqft" not in joined_recs.lower()
    assert "Zone V" not in joined_recs
    assert "99/100" not in joined_recs

    for container in (data["structured_narrative"], data["ai_metadata"]["structured_narrative"]):
        serialized = str(container)
        assert "₹" not in serialized
        assert "/sqft" not in serialized.lower()
        assert "Zone V" not in serialized
        assert "Zone IV" not in serialized
        assert "98/100" not in serialized
        assert "95/100" not in serialized

    redactions = data["ai_metadata"]["narrative_redactions"]
    for kind in ("rate", "amount", "score", "zone"):
        assert kind in redactions


def test_bw007_critic_and_reasoner_route_through_execution_resolver(monkeypatch, isolated_db):
    """BW-007 regression: layout_critic and placement_reasoner resolve BYOK credentials via
    ExecutionResolver (not legacy env-only access) and never leak server env keys in production."""
    import httpx
    from types import SimpleNamespace
    from app.auth.models import AuthenticatedUser
    from app.db.ai_credential_repository import AICredentialRepository
    from app.db.database import get_connection
    from app.services.ai_crypto import encrypt_api_key
    from app.ai.layout_critic import evaluate_layout_critic, _CRITIC_CACHE
    from app.ai.placement_reasoner import reason_placement_sync

    # Production + anonymous user must ignore legacy GROQ_API_KEY env setting
    monkeypatch.setattr(settings, "ENVIRONMENT", "production", raising=False)
    monkeypatch.setattr(settings, "GROQ_API_KEY", "gsk_server_legacy_key", raising=False)

    rect_model = SimpleNamespace(
        rooms=[SimpleNamespace(room_id="living", room_name="Living Room", x=0.0, y=0.0, width=4.0, height=5.0, area_sqm=20.0, zone="NE")],
        doors=[],
    )
    called_urls = []

    def _forbidden_post(self, url, **kwargs):
        called_urls.append(str(url))
        raise AssertionError("Legacy env key must not be called in production for anonymous user")

    monkeypatch.setattr(httpx.Client, "post", _forbidden_post)
    _CRITIC_CACHE.clear()
    verdict, violations = evaluate_layout_critic(rect_model, 10.0, 12.0, ai_provider="groq", user=None)
    assert verdict == "skipped"
    assert violations == []
    assert called_urls == []

    # Authenticated user with OpenAI BYOK key routes to api.openai.com using user key
    now = "2026-11-16T12:00:00Z"
    with get_connection(isolated_db) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO user (id, name, email, emailVerified, createdAt, updatedAt) VALUES (?, ?, ?, ?, ?, ?)",
            ("user_bw007", "BW7 Tester", "bw7@buildwise.ai", 1, now, now),
        )
        conn.commit()
    repo = AICredentialRepository()
    repo.upsert_credential(
        user_id="user_bw007",
        provider="openai",
        encrypted_api_key=encrypt_api_key("sk-user-bw007-secret", "user_bw007", "openai"),
        key_hint="...ecret",
        selected_model="gpt-4o-mini",
        status="connected",
    )
    user = AuthenticatedUser(
        id="user_bw007", name="BW7 Tester", email="bw7@buildwise.ai",
        email_verified=True, image=None, session_id="s_bw7", token="t_bw7",
    )

    seen_calls = []

    def _ok_openai_post(self, url, headers=None, json=None, **kwargs):
        seen_calls.append((str(url), (headers or {}).get("Authorization"), (json or {}).get("model")))
        if "Review this rectangle layout" in str((json or {}).get("messages", [{}])[0].get("content", "")):
            content = '{"verdict": "pass", "violations": []}'
        else:
            content = '{"rooms": {"living": {"zone": "NE", "band": "front", "adjacent_to": [], "door_opens_onto": "exterior", "placement_rationale": "Main entry zone"}}}'
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": content}}]},
            request=httpx.Request("POST", str(url)),
        )

    monkeypatch.setattr(httpx.Client, "post", _ok_openai_post)
    _CRITIC_CACHE.clear()
    verdict_ok, _ = evaluate_layout_critic(rect_model, 10.0, 12.0, ai_provider="openai", user=user)
    assert verdict_ok == "pass"

    placed = reason_placement_sync(["living", "kitchen", "master_bed"], 10.0, 12.0, ai_provider="openai", user=user)
    assert placed is not None
    assert len(seen_calls) == 2
    assert all(u == "https://api.openai.com/v1/chat/completions" for u, _, _ in seen_calls)
    assert all(auth == "Bearer sk-user-bw007-secret" for _, auth, _ in seen_calls)

