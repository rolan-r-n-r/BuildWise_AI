import hashlib
import json
import logging
import threading
import time
from collections import OrderedDict
from typing import Dict, List, Tuple, Any, Optional

import httpx
from app.ai.execution_resolver import ExecutionResolver
from app.ai.ssrf import create_ssrf_safe_sync_client
from app.config import settings

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = (
    "You are a licensed Indian residential architect. Review this rectangle layout for architectural sanity. "
    "Reject: bathrooms/kitchens in central or through-traffic positions, strip rooms narrower than 2.4m, "
    "rooms without exterior walls where required, entry opening into service spaces, circulation through private rooms. "
    "Respond ONLY JSON: {\"verdict\": \"pass\"|\"fail\", \"violations\": [\"str\"]}."
)

# Bounded thread-safe 1-hour LRU cache for critic evaluations: hash -> (timestamp, verdict, violations)
_CRITIC_CACHE: "OrderedDict[str, Tuple[float, str, List[str]]]" = OrderedDict()
_CRITIC_CACHE_LOCK = threading.Lock()
_CRITIC_CACHE_MAX_SIZE = 256
CACHE_TTL = 3600.0


def _compute_layout_hash(rect_model: Any, plot_w: float, plot_d: float) -> str:
    """Computes a deterministic hash of the layout geometry for caching."""
    rooms = getattr(rect_model, "rooms", [])
    doors = getattr(rect_model, "doors", [])
    room_tokens = sorted(
        (round(r.x, 2), round(r.y, 2), round(r.width, 2), round(r.height, 2), r.room_id)
        for r in rooms
    )
    door_tokens = sorted(
        (round(d.x1, 2), round(d.y1, 2), d.from_room, d.to_room)
        for d in doors
    )
    raw = json.dumps({"plot": [plot_w, plot_d], "rooms": room_tokens, "doors": door_tokens}, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _format_critic_payload(rect_model: Any, plot_w: float, plot_d: float) -> Dict[str, Any]:
    """Formats layout geometry into the architect review format."""
    rooms = getattr(rect_model, "rooms", [])
    doors = getattr(rect_model, "doors", [])

    # Build door connections per room
    room_doors: Dict[str, List[str]] = {r.room_id: [] for r in rooms}
    for d in doors:
        if d.door_id == "main_entry":
            continue
        if d.from_room in room_doors and d.to_room in room_doors:
            room_doors[d.from_room].append(d.to_room)
            room_doors[d.to_room].append(d.from_room)

    main_door = next((d for d in doors if d.door_id == "main_entry"), None)
    entry_info = {}
    if main_door:
        entry_info = {
            "x": main_door.x1,
            "y": main_door.y1,
            "wall": "north",
            "opens_into": main_door.to_room
        }

    formatted_rooms = []
    for r in rooms:
        formatted_rooms.append({
            "name": r.room_name,
            "id": r.room_id,
            "x": round(r.x, 2),
            "y": round(r.y, 2),
            "w": round(r.width, 2),
            "h": round(r.height, 2),
            "area_sqm": r.area_sqm,
            "zone": r.zone,
            "doors_to": list(set(room_doors.get(r.room_id, [])))
        })

    return {
        "plot": {"width_m": plot_w, "depth_m": plot_d},
        "frontage": "north",
        "entry": entry_info,
        "rooms": formatted_rooms
    }


def evaluate_layout_critic(
    rect_model: Any,
    plot_w: float,
    plot_d: float,
    ai_provider: Optional[str] = "mock",
    user: Optional[Any] = None,
    api_key: Optional[str] = None,
    model: Optional[str] = None,
    base_url: Optional[str] = None,
) -> Tuple[str, List[str]]:
    """
    LLM Layout Critic (Blueprint Spatial Logic v12).
    Resolves provider credentials cleanly through ExecutionResolver and supports all BYOK providers.
    Returns: (verdict: 'pass' | 'fail' | 'skipped', violations: List[str])
    """
    req_provider = (ai_provider or "mock").lower().strip()
    if req_provider in ("mock", "none", "off", "deterministic"):
        return "skipped", []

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
            return "skipped", []
        target_provider = plan.provider
        target_key = plan.api_key or ""
        target_model = plan.model or model
        target_base_url = plan.base_url

    # Check cache (scoped by provider & model)
    layout_hash = f"{_compute_layout_hash(rect_model, plot_w, plot_d)}:{target_provider}:{target_model or 'default'}"
    now = time.time()
    with _CRITIC_CACHE_LOCK:
        entry = _CRITIC_CACHE.get(layout_hash)
        if entry is not None:
            ts, cached_verdict, cached_violations = entry
            if now - ts < CACHE_TTL:
                _CRITIC_CACHE.move_to_end(layout_hash)
                return cached_verdict, cached_violations
            _CRITIC_CACHE.pop(layout_hash, None)

    payload = _format_critic_payload(rect_model, plot_w, plot_d)
    user_prompt = f"Layout Geometry to evaluate:\n{json.dumps(payload, indent=2)}"

    def _parse_verdict(raw_text: str) -> Optional[Tuple[str, List[str]]]:
        parsed = json.loads(raw_text)
        verdict = str(parsed.get("verdict", "pass")).lower()
        violations = parsed.get("violations", [])
        if not isinstance(violations, list):
            violations = []
        with _CRITIC_CACHE_LOCK:
            _CRITIC_CACHE[layout_hash] = (now, verdict, violations)
            _CRITIC_CACHE.move_to_end(layout_hash)
            while len(_CRITIC_CACHE) > _CRITIC_CACHE_MAX_SIZE:
                _CRITIC_CACHE.popitem(last=False)
        return verdict, violations

    # Dispatch strictly to resolved provider
    if target_provider == "groq":
        if not target_key:
            return "skipped", []
        try:
            with httpx.Client(timeout=4.0) as client:
                headers = {"Authorization": f"Bearer {target_key}", "Content-Type": "application/json"}
                body = {
                    "model": target_model or getattr(settings, "GROQ_MODEL", "llama-3.3-70b-versatile"),
                    "response_format": {"type": "json_object"},
                    "messages": [
                        {"role": "system", "content": SYSTEM_PROMPT},
                        {"role": "user", "content": user_prompt},
                    ],
                    "temperature": 0.1,
                    "max_tokens": 400,
                }
                resp = client.post("https://api.groq.com/openai/v1/chat/completions", headers=headers, json=body)
                if resp.status_code == 200:
                    result = _parse_verdict(resp.json()["choices"][0]["message"]["content"])
                    if result:
                        return result
        except Exception as e:
            logger.warning(f"Groq layout critic evaluation failed: {e}")
            return "skipped", []

    elif target_provider == "gemini":
        if not target_key:
            return "skipped", []
        try:
            with httpx.Client(timeout=4.0) as client:
                candidate_models = [m for m in [target_model, "gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.0-flash"] if m]
                for cand_model in dict.fromkeys(candidate_models):
                    url = f"https://generativelanguage.googleapis.com/v1beta/models/{cand_model}:generateContent"
                    headers = {"x-goog-api-key": target_key, "Content-Type": "application/json"}
                    body = {
                        "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
                        "contents": [{"parts": [{"text": user_prompt}]}],
                        "generationConfig": {"temperature": 0.1, "maxOutputTokens": 400, "responseMimeType": "application/json"},
                    }
                    resp = client.post(url, headers=headers, json=body)
                    if resp.status_code == 200:
                        cands = resp.json().get("candidates", [])
                        if cands:
                            text = cands[0].get("content", {}).get("parts", [{}])[0].get("text", "")
                            result = _parse_verdict(text)
                            if result:
                                return result
        except Exception as e:
            logger.warning(f"Gemini layout critic evaluation failed: {e}")
            return "skipped", []

    elif target_provider == "openai":
        if not target_key:
            return "skipped", []
        try:
            with httpx.Client(timeout=5.0) as client:
                headers = {"Authorization": f"Bearer {target_key}", "Content-Type": "application/json"}
                body = {
                    "model": target_model or "gpt-4o-mini",
                    "response_format": {"type": "json_object"},
                    "messages": [
                        {"role": "system", "content": SYSTEM_PROMPT},
                        {"role": "user", "content": user_prompt},
                    ],
                    "temperature": 0.1,
                    "max_tokens": 400,
                }
                resp = client.post("https://api.openai.com/v1/chat/completions", headers=headers, json=body)
                if resp.status_code == 200:
                    result = _parse_verdict(resp.json()["choices"][0]["message"]["content"])
                    if result:
                        return result
        except Exception as e:
            logger.warning(f"OpenAI layout critic evaluation failed: {e}")
            return "skipped", []

    elif target_provider == "anthropic":
        if not target_key:
            return "skipped", []
        try:
            with httpx.Client(timeout=5.0) as client:
                headers = {
                    "x-api-key": target_key,
                    "anthropic-version": "2023-06-01",
                    "Content-Type": "application/json",
                }
                body = {
                    "model": target_model or "claude-3-5-haiku-20241022",
                    "system": SYSTEM_PROMPT,
                    "messages": [{"role": "user", "content": user_prompt}],
                    "temperature": 0.1,
                    "max_tokens": 400,
                }
                resp = client.post("https://api.anthropic.com/v1/messages", headers=headers, json=body)
                if resp.status_code == 200:
                    blocks = resp.json().get("content", [])
                    text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
                    result = _parse_verdict(text)
                    if result:
                        return result
        except Exception as e:
            logger.warning(f"Anthropic layout critic evaluation failed: {e}")
            return "skipped", []

    elif target_provider == "ollama":
        try:
            validated_base, client_ctx = create_ssrf_safe_sync_client(
                (target_base_url or settings.OLLAMA_BASE_URL or "http://localhost:11434").rstrip("/"),
                timeout=6.0,
            )
            with client_ctx as client:
                body = {
                    "model": target_model or "llama3:latest",
                    "format": "json",
                    "stream": False,
                    "messages": [
                        {"role": "system", "content": SYSTEM_PROMPT},
                        {"role": "user", "content": user_prompt},
                    ],
                    "options": {"temperature": 0.1},
                }
                resp = client.post(f"{validated_base}/api/chat", json=body)
                if resp.status_code == 200:
                    data = resp.json()
                    content = data.get("message", {}).get("content", "") or data.get("response", "")
                    result = _parse_verdict(content)
                    if result:
                        return result
        except Exception as e:
            logger.warning(f"Ollama layout critic evaluation failed: {e}")
            return "skipped", []

    return "skipped", []
