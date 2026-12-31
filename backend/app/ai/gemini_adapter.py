import time
import logging
import httpx
from typing import Dict, List, Tuple, Any, Optional
from pydantic import ValidationError

from app.ai.base_adapter import (
    BaseExplanationAdapter,
    build_mock_fallback_result,
    get_analysis_schema_dict,
    parse_analysis_report_output,
)
from app.ai.mock_adapter import MockExplanationAdapter
from app.ai.prompts import CIVIL_ENGINEER_SYSTEM_PROMPT, build_rich_site_analysis_prompt
from app.config import settings
from app.services.ai_crypto import sanitize_api_key

logger = logging.getLogger(__name__)


def to_gemini_schema(schema: Dict[str, Any], root_schema: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """
    Transforms Pydantic's JSON Schema into Google Gemini's REST Schema proto specification.
    Resolves $ref pointers against root $defs, and removes unsupported keywords ('additionalProperties', 'title', 'default', 'anyOf')
    which cause HTTP 400 'Invalid JSON payload received. Unknown name additionalProperties'.
    """
    if root_schema is None:
        root_schema = schema

    clean: Dict[str, Any] = {}

    if "$ref" in schema:
        ref_path = schema["$ref"]
        if root_schema and ref_path.startswith("#/$defs/"):
            def_name = ref_path.split("/")[-1]
            target_def = root_schema.get("$defs", {}).get(def_name, {})
            return to_gemini_schema(target_def, root_schema)
        elif root_schema and ref_path.startswith("#/definitions/"):
            def_name = ref_path.split("/")[-1]
            target_def = root_schema.get("definitions", {}).get(def_name, {})
            return to_gemini_schema(target_def, root_schema)

    if "anyOf" in schema:
        non_null = [s for s in schema["anyOf"] if s.get("type") != "null"]
        if non_null:
            sub = to_gemini_schema(non_null[0], root_schema)
            clean.update(sub)
            clean["nullable"] = True
            return clean

    type_val = schema.get("type")
    if type_val:
        clean["type"] = type_val.upper() if isinstance(type_val, str) else type_val

    if "description" in schema:
        clean["description"] = schema["description"]

    if "nullable" in schema:
        clean["nullable"] = schema["nullable"]

    if "enum" in schema:
        clean["enum"] = schema["enum"]

    if "required" in schema and isinstance(schema["required"], list):
        clean["required"] = schema["required"]

    if "items" in schema and isinstance(schema["items"], dict):
        clean["items"] = to_gemini_schema(schema["items"], root_schema)

    if "properties" in schema and isinstance(schema["properties"], dict):
        clean["properties"] = {}
        for k, v in schema["properties"].items():
            if k == "cost_breakdown":
                clean["properties"][k] = {
                    "type": "OBJECT",
                    "description": "CPWD DSR benchmark costs in INR, strictly calculated based on the provided Plinth Area and Specification Grade",
                    "properties": {
                        "base_rate_per_sqft": {
                            "type": "NUMBER",
                            "description": "Rate in INR per sq ft based on specification grade (e.g. 3500 for Premium, 1600 for Basic)"
                        },
                        "total_estimated_cost_inr": {
                            "type": "NUMBER",
                            "description": "Total estimated CPWD construction cost in INR (Plinth Area * base_rate_per_sqft)"
                        },
                        "civil_structure_inr": {
                            "type": "NUMBER",
                            "description": "Structural framing cost (~50% of total base cost)"
                        },
                        "finishes_inr": {
                            "type": "NUMBER",
                            "description": "Finishes cost (~25% of total base cost)"
                        },
                        "mep_services_inr": {
                            "type": "NUMBER",
                            "description": "MEP services cost (~15% of total base cost)"
                        }
                    },
                    "required": ["base_rate_per_sqft", "total_estimated_cost_inr"]
                }
            elif k == "vastu_compliance":
                clean["properties"][k] = {
                    "type": "OBJECT",
                    "description": "Orientation analysis based on NBC 2016 and the provided Lat/Lon solar path",
                    "properties": {
                        "orientation_axis": {
                            "type": "STRING",
                            "description": "Optimal longitudinal axis (e.g. East-West)"
                        },
                        "primary_entrance": {
                            "type": "STRING",
                            "description": "Auspicious entrance direction (e.g. North-East)"
                        },
                        "compliance_rating": {
                            "type": "STRING",
                            "description": "Compliance level (High, Moderate, or Requires Remedy)"
                        }
                    }
                }
            elif k == "categorized_warnings":
                item_target = v.get("additionalProperties", {}).get("items", {})
                item_schema = to_gemini_schema(item_target, root_schema)
                clean["properties"][k] = {
                    "type": "OBJECT",
                    "properties": {
                        cat: {"type": "ARRAY", "items": item_schema}
                        for cat in [
                            "Critical Issues",
                            "Structural & Engineering",
                            "Building Code & Compliance",
                            "Architectural & Layout",
                            "Space & Dimension",
                            "Circulation & Accessibility",
                            "Optimization Opportunities",
                        ]
                    }
                }
            else:
                sub = to_gemini_schema(v, root_schema)
                # Gemini's Schema proto rejects OBJECT types with empty/missing `properties`
                # (e.g., Pydantic `Dict[str, Any]` fields such as `meta`). Omit free-form dicts.
                if sub.get("type") == "OBJECT" and not sub.get("properties"):
                    continue
                clean["properties"][k] = sub

        if "required" in clean and isinstance(clean["required"], list):
            clean["required"] = [req for req in clean["required"] if req in clean["properties"]]

    return clean


SUPPORTED_GEMINI_MODELS = [
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
    "gemini-2.0-flash",
    "gemini-2.5-pro",
]


async def validate_gemini_key(api_key: str) -> Tuple[bool, str, List[str]]:
    """Validates a Google Gemini API key by querying the /v1beta/models endpoint using secure headers."""
    clean_key = sanitize_api_key(api_key)
    if not clean_key:
        return False, "Gemini API key cannot be empty.", []

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            headers = {
                "x-goog-api-key": clean_key,
                "User-Agent": "BuildWise-AI/1.0",
            }
            try:
                resp = await client.get(
                    "https://generativelanguage.googleapis.com/v1beta/models",
                    headers=headers
                )
            except TypeError:
                # Backwards-compatibility for mock clients or clients with positional-only get(url)
                resp = await client.get(
                    f"https://generativelanguage.googleapis.com/v1beta/models?key={clean_key}"
                )

            # If server or proxy rejects header auth on /models, attempt fallback with query parameter
            if resp.status_code in (400, 401, 403):
                try:
                    fallback_resp = await client.get(
                        f"https://generativelanguage.googleapis.com/v1beta/models?key={clean_key}"
                    )
                    if fallback_resp.status_code == 200:
                        resp = fallback_resp
                except Exception:
                    pass

            if resp.status_code == 200:
                data = resp.json()
                raw_models = []
                for m in data.get("models", []):
                    name = m.get("name", "").replace("models/", "").strip()
                    methods = m.get("supportedGenerationMethods", [])
                    if "generateContent" in methods and name.startswith("gemini"):
                        raw_models.append(name)

                # Prioritize active, official generation models: 2.5-flash, 2.0-flash, 1.5-flash, 2.5-pro
                def model_sort_key(m_name: str) -> int:
                    if m_name == "gemini-2.5-flash":
                        return 0
                    if m_name == "gemini-2.0-flash":
                        return 1
                    if m_name == "gemini-2.5-flash-lite":
                        return 2
                    if m_name == "gemini-1.5-flash":
                        return 3
                    if m_name in ("gemini-2.5-pro", "gemini-1.5-pro"):
                        return 4
                    if "flash" in m_name:
                        return 5
                    return 6

                sorted_models = sorted(raw_models, key=model_sort_key)
                return True, "Google Gemini credentials successfully verified.", sorted_models or SUPPORTED_GEMINI_MODELS
            elif resp.status_code in (400, 401, 403):
                return False, "Invalid Google Gemini API key. Authentication failed.", []
            elif resp.status_code == 429:
                return False, "Google Gemini rate limit exceeded or quota exhausted. Please try again shortly.", []
            else:
                return False, f"Gemini verification failed with status {resp.status_code}.", []
    except httpx.TimeoutException:
        return False, "Connection to Google Gemini API timed out after 10 seconds. Please check your network connection.", []
    except httpx.ConnectError:
        return False, "Network error: Unable to connect to Google Gemini API servers. Please check your network connection.", []
    except Exception as exc:
        return False, f"Connection to Google Gemini API failed: {str(exc)[:120]}", []


class GeminiExplanationAdapter(BaseExplanationAdapter):
    """
    Adapter for Google Gemini REST API with strict JSON mode,
    Pydantic response schema enforcement, markdown stripping, and automatic deterministic mock fallback.
    Supports user BYOK credentials and server-side fallback.
    """
    def __init__(self, api_key: Optional[str] = None, model: Optional[str] = None):
        self.mock = MockExplanationAdapter()
        self.api_key = api_key if api_key is not None else settings.GEMINI_API_KEY
        self.model = model or "gemini-2.5-flash"

    async def generate_explanation(
        self,
        analysis_data: Dict[str, Any]
    ) -> Tuple[str, List[str], Dict[str, str]]:
        if not self.api_key or self.api_key.startswith("your_"):
            return await build_mock_fallback_result(
                self.mock,
                analysis_data,
                provider_name="gemini",
                fallback_reason="GEMINI_API_KEY is not configured",
                classify_error=False,
            )

        start_time = time.time()
        deadline = time.monotonic() + 25.0
        max_dynamic_models = 3
        user_prompt = build_rich_site_analysis_prompt(analysis_data)
        gemini_schema = to_gemini_schema(get_analysis_schema_dict())

        # Build candidate list starting with the user's selected/configured model
        candidate_models: List[str] = []
        if self.model:
            candidate_models.append(self.model)
        for fb_model in ("gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.0-flash", "gemini-flash-latest"):
            if fb_model not in candidate_models:
                candidate_models.append(fb_model)

        last_error = "Gemini API call failed or timed out"
        last_status_code: Optional[int] = None
        last_exc: Optional[Exception] = None
        dynamic_discovery_performed = False
        idx = 0

        while idx < len(candidate_models):
            remaining = deadline - time.monotonic()
            if remaining <= 0.5:
                last_error = f"Gemini deadline exceeded after {round(time.time() - start_time, 1)}s"
                break
            target_model = candidate_models[idx]
            idx += 1
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{target_model}:generateContent"
            headers = {
                "x-goog-api-key": self.api_key,
                "Content-Type": "application/json",
            }
            try:
                async with httpx.AsyncClient(timeout=min(15.0, remaining)) as client:
                    payload = {
                        "systemInstruction": {"parts": [{"text": CIVIL_ENGINEER_SYSTEM_PROMPT}]},
                        "contents": [{"parts": [{"text": user_prompt}]}],
                        "generationConfig": {
                            "temperature": 0.2,
                            "maxOutputTokens": 4096,
                            "responseMimeType": "application/json",
                            "responseSchema": gemini_schema,
                        },
                    }
                    resp = await client.post(url, headers=headers, json=payload)
                    if resp.status_code == 200:
                        candidates = resp.json().get("candidates", [])
                        if candidates:
                            text = candidates[0].get("content", {}).get("parts", [{}])[0].get("text", "")
                            return parse_analysis_report_output(
                                text,
                                provider_name="gemini",
                                target_model=target_model,
                                start_time=start_time,
                                include_cost_vastu_meta=True,
                            )
                    elif resp.status_code == 404:
                        last_status_code = resp.status_code
                        last_exc = None
                        last_error = f"Gemini status 404 on {target_model}: {resp.text[:100]}"
                        logger.warning(f"Gemini model {target_model} is unavailable (HTTP 404).")
                        if not dynamic_discovery_performed:
                            dynamic_discovery_performed = True
                            _, _, live_models = await validate_gemini_key(self.api_key)
                            added = 0
                            for live_m in live_models:
                                if live_m not in candidate_models:
                                    candidate_models.append(live_m)
                                    added += 1
                                    if added >= max_dynamic_models:
                                        break
                    else:
                        last_status_code = resp.status_code
                        last_exc = None
                        last_error = f"Gemini status {resp.status_code} on {target_model}: {resp.text[:100]}"
                        logger.warning(last_error)
                        if resp.status_code in (401, 403):
                            break
            except ValidationError as v_err:
                last_status_code = None
                last_exc = v_err
                last_error = f"Pydantic ValidationError on model {target_model}: {str(v_err)[:150]}"
                logger.warning(last_error)
            except Exception as e:
                last_status_code = getattr(getattr(e, "response", None), "status_code", None)
                last_exc = e
                last_error = f"Gemini exception on {target_model}: {type(e).__name__} ({str(e)})"
                logger.warning(last_error)

        logger.warning(f"Gemini failed completely. Falling back to deterministic mock. Reason: {last_error}")
        return await build_mock_fallback_result(
            self.mock,
            analysis_data,
            provider_name="gemini",
            fallback_reason=last_error,
            last_exc=last_exc,
            last_status_code=last_status_code,
        )
