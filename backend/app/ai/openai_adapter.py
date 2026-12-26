"""
openai_adapter.py — BYOK OpenAI adapter with strict Pydantic JSON schema validation and mock fallback.
Supports standard OpenAI models (gpt-4o, gpt-4o-mini, gpt-4-turbo, gpt-3.5-turbo).
"""
import time
import logging
import httpx
from typing import Dict, List, Tuple, Any, Optional
from pydantic import ValidationError

from app.ai.base_adapter import (
    BaseExplanationAdapter,
    build_json_schema_system_prompt,
    build_mock_fallback_result,
    parse_analysis_report_output,
)
from app.ai.mock_adapter import MockExplanationAdapter
from app.ai.prompts import build_rich_site_analysis_prompt
from app.services.ai_crypto import sanitize_api_key

logger = logging.getLogger(__name__)

SUPPORTED_OPENAI_MODELS = [
    "gpt-4o-mini",
    "gpt-4o",
    "gpt-4-turbo",
    "gpt-3.5-turbo",
]


async def validate_openai_key(api_key: str) -> Tuple[bool, str, List[str]]:
    """Validates an OpenAI API key by querying the /v1/models endpoint."""
    clean_key = sanitize_api_key(api_key)
    if not clean_key:
        return False, "OpenAI API key cannot be empty.", []

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(
                "https://api.openai.com/v1/models",
                headers={
                    "Authorization": f"Bearer {clean_key}",
                    "User-Agent": "BuildWise-AI/1.0"
                }
            )
            if resp.status_code == 200:
                data = resp.json()
                raw_models = [m.get("id", "") for m in data.get("data", []) if m.get("id")]
                # Filter to relevant chat models
                chat_models = [m for m in raw_models if m.startswith(("gpt-4", "gpt-3.5", "o1", "o3"))]
                return True, "OpenAI credentials successfully verified.", chat_models or SUPPORTED_OPENAI_MODELS
            elif resp.status_code in (401, 403):
                return False, "Invalid OpenAI API key. Authentication failed.", []
            elif resp.status_code == 429:
                return False, "OpenAI rate limit exceeded or quota exhausted. Please try again shortly.", []
            else:
                return False, f"OpenAI verification failed with status {resp.status_code}.", []
    except httpx.TimeoutException:
        return False, "Connection to OpenAI API timed out after 10 seconds. Please check your network connection.", []
    except httpx.ConnectError:
        return False, "Network error: Unable to connect to OpenAI API servers. Please check your network connection.", []
    except Exception as exc:
        return False, f"Connection to OpenAI API failed: {str(exc)[:120]}", []


class OpenAIExplanationAdapter(BaseExplanationAdapter):
    """
    Adapter for OpenAI chat completions with structured JSON response format.
    Falls back gracefully to MockExplanationAdapter if API calls fail or keys are invalid.
    """
    def __init__(self, api_key: Optional[str] = None, model: Optional[str] = None):
        self.mock = MockExplanationAdapter()
        self.api_key = api_key or ""
        self.model = model or "gpt-4o-mini"

    async def generate_explanation(
        self,
        analysis_data: Dict[str, Any]
    ) -> Tuple[str, List[str], Dict[str, str]]:
        api_key = self.api_key
        if not api_key:
            return await build_mock_fallback_result(
                self.mock,
                analysis_data,
                provider_name="openai",
                fallback_reason="OpenAI API key is not configured",
                classify_error=False,
            )

        start_time = time.time()
        user_prompt = build_rich_site_analysis_prompt(analysis_data)
        system_prompt = build_json_schema_system_prompt()
        target_model = self.model or "gpt-4o-mini"
        last_error = "OpenAI request failed"
        last_status_code: Optional[int] = None
        last_exc: Optional[Exception] = None

        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    "https://api.openai.com/v1/chat/completions",
                    headers={
                        "Authorization": f"Bearer {api_key}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": target_model,
                        "response_format": {"type": "json_object"},
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt},
                        ],
                        "temperature": 0.2,
                        "max_tokens": 3000,
                    },
                )
                if resp.status_code == 200:
                    raw_content = resp.json()["choices"][0]["message"]["content"]
                    return parse_analysis_report_output(
                        raw_content,
                        provider_name="openai",
                        target_model=target_model,
                        start_time=start_time,
                    )
                last_status_code = resp.status_code
                last_error = f"OpenAI HTTP {resp.status_code}: {resp.text[:120]}"
                logger.warning(last_error)
        except ValidationError as val_err:
            last_exc = val_err
            last_error = f"Pydantic ValidationError on OpenAI output: {str(val_err)[:120]}"
            logger.warning(last_error)
        except Exception as exc:
            last_exc = exc
            last_status_code = getattr(getattr(exc, "response", None), "status_code", None)
            last_error = f"OpenAI exception: {type(exc).__name__} ({str(exc)[:120]})"
            logger.warning(last_error)

        logger.warning(f"OpenAI call failed. Falling back to deterministic mock. Reason: {last_error}")
        return await build_mock_fallback_result(
            self.mock,
            analysis_data,
            provider_name="openai",
            fallback_reason=last_error,
            last_exc=last_exc,
            last_status_code=last_status_code,
        )
