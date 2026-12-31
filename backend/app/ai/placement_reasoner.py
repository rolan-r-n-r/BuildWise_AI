"""
BuildWise AI - LLM Placement Reasoner (v13)
Calls configured AI provider (temperature 0) to reason room placement, band allocation,
and architectural adjacencies under Vastu Shastra and NBC 2016 canon.
Guaranteed safe: pipe output through validate_and_repair_placement before solver execution.
"""

import json
import logging
from typing import Dict, List, Any, Optional

import httpx
from app.ai.execution_resolver import ExecutionResolver
from app.ai.ssrf import create_ssrf_safe_sync_client
from app.config import settings
from app.placement.kb import get_kb_default_placement
from app.placement.validator import validate_and_repair_placement, ValidatedPlacementResult

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = (
    "You are a licensed Indian residential architect placing rooms per Vastu canon and NBC 2016. "
    "Never place a bathroom adjacent to a pooja room or kitchen, never on the entry axis or frontage band, "
    "never centrally. The living room always receives the main entry. Reason zone by zone, then output JSON only."
)


def _build_user_prompt(
    room_ids: List[str],
    plot_w: float,
    plot_d: float,
    frontage_side: str = "North",
    vastu_entrance_scores: Optional[List[str]] = None,
    solar_axis: Optional[float] = None
) -> str:
    return json.dumps({
        "plot": {
            "width_m": plot_w,
            "depth_m": plot_d,
            "frontage_side": frontage_side,
            "solar_axis_degrees": solar_axis or 90.0,
            "vastu_entrance_zones": vastu_entrance_scores or ["N", "E"]
        },
        "required_rooms": room_ids,
        "instructions": (
            "Return JSON only: "
            "{\"rooms\": {\"<room_id>\": {\"zone\": \"...\", \"band\": \"front|middle|rear|flank\", "
            "\"adjacent_to\": [\"...\"], \"door_opens_onto\": \"corridor|exterior|living\", "
            "\"placement_rationale\": \"1 sentence architectural rationale\"}}}"
        )
    }, indent=2)


def reason_placement_sync(
    room_ids: List[str],
    plot_w: float,
    plot_d: float,
    frontage_side: str = "North",
    vastu_entrance_scores: Optional[List[str]] = None,
    solar_axis: Optional[float] = None,
    ai_provider: Optional[str] = "mock",
    user: Optional[Any] = None,
    api_key: Optional[str] = None,
    model: Optional[str] = None,
    base_url: Optional[str] = None,
) -> ValidatedPlacementResult:
    """
    Synchronously reasons room placement using the ExecutionResolver-selected BYOK LLM at temperature 0,
    then deterministically validates and repairs against the Placement Knowledge Base.
    """
    req_provider = (ai_provider or "mock").lower().strip()

    if req_provider in ("mock", "none", "off", "deterministic"):
        default_res = get_kb_default_placement(room_ids, plot_w, plot_d, frontage_side)
        return validate_and_repair_placement(
            raw_spec=default_res["placement"],
            room_ids=room_ids,
            plot_w=plot_w,
            plot_d=plot_d,
            facing=frontage_side
        )

    if api_key or base_url:
        target_provider = req_provider
        target_key = api_key or ""
        target_model = model
        target_base_url = base_url
    else:
        plan = ExecutionResolver().resolve_plan(
            user=user,
            requested_provider=req_provider,
            requested_model=model,
        )
        if plan.execution_mode == "deterministic":
            default_res = get_kb_default_placement(room_ids, plot_w, plot_d, frontage_side)
            return validate_and_repair_placement(
                raw_spec=default_res["placement"],
                room_ids=room_ids,
                plot_w=plot_w,
                plot_d=plot_d,
                facing=frontage_side,
            )
        target_provider = plan.provider
        target_key = plan.api_key or ""
        target_model = plan.model or model
        target_base_url = plan.base_url

    user_prompt = _build_user_prompt(room_ids, plot_w, plot_d, frontage_side, vastu_entrance_scores, solar_axis)
    raw_spec: Optional[Dict[str, Any]] = None

    if target_provider == "groq" and target_key:
        try:
            with httpx.Client(timeout=10.0) as client:
                resp = client.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={"Authorization": f"Bearer {target_key}", "Content-Type": "application/json"},
                    json={
                        "model": target_model or getattr(settings, "GROQ_MODEL", "llama-3.3-70b-versatile"),
                        "messages": [
                            {"role": "system", "content": SYSTEM_PROMPT},
                            {"role": "user", "content": user_prompt},
                        ],
                        "temperature": 0.0,
                        "response_format": {"type": "json_object"},
                    },
                )
            if resp.status_code == 200:
                content = resp.json()["choices"][0]["message"]["content"]
                raw_spec = json.loads(content)
        except Exception as e:
            logger.warning(f"Groq placement reasoning failed: {e}; falling back to KB standard.")

    elif target_provider in ("gemini", "google") and target_key:
        try:
            candidate_models = [m for m in [target_model, "gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.0-flash"] if m]
            with httpx.Client(timeout=10.0) as client:
                for cand_model in dict.fromkeys(candidate_models):
                    url = f"https://generativelanguage.googleapis.com/v1beta/models/{cand_model}:generateContent"
                    headers = {"x-goog-api-key": target_key, "Content-Type": "application/json"}
                    payload = {
                        "contents": [{"parts": [{"text": f"{SYSTEM_PROMPT}\n\n{user_prompt}"}]}],
                        "generationConfig": {"temperature": 0.0, "responseMimeType": "application/json"},
                    }
                    resp = client.post(url, headers=headers, json=payload)
                    if resp.status_code == 200:
                        text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
                        raw_spec = json.loads(text)
                        break
        except Exception as e:
            logger.warning(f"Gemini placement reasoning failed: {e}; falling back to KB standard.")

    elif target_provider == "openai" and target_key:
        try:
            with httpx.Client(timeout=10.0) as client:
                resp = client.post(
                    "https://api.openai.com/v1/chat/completions",
                    headers={"Authorization": f"Bearer {target_key}", "Content-Type": "application/json"},
                    json={
                        "model": target_model or "gpt-4o-mini",
                        "messages": [
                            {"role": "system", "content": SYSTEM_PROMPT},
                            {"role": "user", "content": user_prompt},
                        ],
                        "temperature": 0.0,
                        "response_format": {"type": "json_object"},
                    },
                )
            if resp.status_code == 200:
                raw_spec = json.loads(resp.json()["choices"][0]["message"]["content"])
        except Exception as e:
            logger.warning(f"OpenAI placement reasoning failed: {e}; falling back to KB standard.")

    elif target_provider == "anthropic" and target_key:
        try:
            with httpx.Client(timeout=10.0) as client:
                resp = client.post(
                    "https://api.anthropic.com/v1/messages",
                    headers={
                        "x-api-key": target_key,
                        "anthropic-version": "2023-06-01",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": target_model or "claude-3-5-haiku-20241022",
                        "system": SYSTEM_PROMPT,
                        "messages": [{"role": "user", "content": user_prompt}],
                        "temperature": 0.0,
                        "max_tokens": 1200,
                    },
                )
            if resp.status_code == 200:
                blocks = resp.json().get("content", [])
                text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
                raw_spec = json.loads(text)
        except Exception as e:
            logger.warning(f"Anthropic placement reasoning failed: {e}; falling back to KB standard.")

    elif target_provider == "ollama":
        try:
            validated_base, client_ctx = create_ssrf_safe_sync_client(
                (target_base_url or settings.OLLAMA_BASE_URL or "http://localhost:11434").rstrip("/"),
                timeout=12.0,
            )
            with client_ctx as client:
                resp = client.post(
                    f"{validated_base}/api/chat",
                    json={
                        "model": target_model or "llama3:latest",
                        "format": "json",
                        "stream": False,
                        "messages": [
                            {"role": "system", "content": SYSTEM_PROMPT},
                            {"role": "user", "content": user_prompt},
                        ],
                        "options": {"temperature": 0.0},
                    },
                )
            if resp.status_code == 200:
                data = resp.json()
                content = data.get("message", {}).get("content", "") or data.get("response", "")
                raw_spec = json.loads(content)
        except Exception as e:
            logger.warning(f"Ollama placement reasoning failed: {e}; falling back to KB standard.")

    # Validate and repair against KB rules
    return validate_and_repair_placement(
        raw_spec=raw_spec,
        room_ids=room_ids,
        plot_w=plot_w,
        plot_d=plot_d,
        facing=frontage_side
    )
