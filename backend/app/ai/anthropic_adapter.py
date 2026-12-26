"""
anthropic_adapter.py — BYOK Anthropic adapter with strict Pydantic JSON schema validation and mock fallback.
Supports standard Anthropic Claude models (claude-3-5-haiku-20241022, claude-3-5-sonnet-20241022, claude-3-haiku-20240307).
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

SUPPORTED_ANTHROPIC_MODELS = [
    "claude-3-5-haiku-20241022",
    "claude-3-5-sonnet-20241022",
    "claude-3-haiku-20240307",
]


async def validate_anthropic_key(api_key: str) -> Tuple[bool, str, List[str]]:
    """Validates an Anthropic API key by querying the /v1/models endpoint."""
    clean_key = sanitize_api_key(api_key)
    if not clean_key:
        return False, "Anthropic API key cannot be empty.", []

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(
                "https://api.anthropic.com/v1/models",
                headers={
                    "x-api-key": clean_key,
                    "anthropic-version": "2023-06-01",
                    "User-Agent": "BuildWise-AI/1.0"
                }
            )
            if resp.status_code == 200:
                data = resp.json()
                raw_models = [m.get("id", "") for m in data.get("data", []) if m.get("id")]
                return True, "Anthropic credentials successfully verified.", raw_models or SUPPORTED_ANTHROPIC_MODELS
            elif resp.status_code in (401, 403):
                return False, "Invalid Anthropic API key. Authentication failed.", []
            elif resp.status_code == 429:
                return False, "Anthropic rate limit exceeded or credit balance exhausted. Please try again shortly.", []
            else:
                return False, f"Anthropic verification failed with status {resp.status_code}.", []
    except httpx.TimeoutException:
        return False, "Connection to Anthropic API timed out after 10 seconds. Please check your network connection.", []
    except httpx.ConnectError:
        return False, "Network error: Unable to connect to Anthropic API servers. Please check your network connection.", []
    except Exception as exc:
        return False, f"Connection to Anthropic API failed: {str(exc)[:120]}", []


class AnthropicExplanationAdapter(BaseExplanationAdapter):
    """
    Adapter for Anthropic Claude messages API with structured JSON output.
    Falls back gracefully to MockExplanationAdapter if API calls fail or keys are invalid.
    """
    def __init__(self, api_key: Optional[str] = None, model: Optional[str] = None):
        self.mock = MockExplanationAdapter()
        self.api_key = api_key or ""
        self.model = model or "claude-3-5-haiku-20241022"

    async def generate_explanation(
        self,
        analysis_data: Dict[str, Any]
    ) -> Tuple[str, List[str], Dict[str, str]]:
        api_key = self.api_key
        if not api_key:
            return await build_mock_fallback_result(
                self.mock,
                analysis_data,
                provider_name="anthropic",
                fallback_reason="Anthropic API key is not configured",
                classify_error=False,
            )

        start_time = time.time()
        user_prompt = build_rich_site_analysis_prompt(analysis_data)
        system_prompt = build_json_schema_system_prompt()
        target_model = self.model or "claude-3-5-haiku-20241022"
        last_error = "Anthropic request failed"
        last_status_code: Optional[int] = None
        last_exc: Optional[Exception] = None

        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    "https://api.anthropic.com/v1/messages",
                    headers={
                        "x-api-key": api_key,
                        "anthropic-version": "2023-06-01",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": target_model,
                        "system": system_prompt,
                        "messages": [{"role": "user", "content": user_prompt}],
                        "temperature": 0.2,
                        "max_tokens": 3000,
                    },
                )
                if resp.status_code == 200:
                    data = resp.json()
                    raw_content = "".join(
                        block.get("text", "")
                        for block in data.get("content", [])
                        if block.get("type") == "text"
                    )
                    return parse_analysis_report_output(
                        raw_content,
                        provider_name="anthropic",
                        target_model=target_model,
                        start_time=start_time,
                    )
                last_status_code = resp.status_code
                last_error = f"Anthropic HTTP {resp.status_code}: {resp.text[:120]}"
                logger.warning(last_error)
        except ValidationError as val_err:
            last_exc = val_err
            last_error = f"Pydantic ValidationError on Anthropic output: {str(val_err)[:120]}"
            logger.warning(last_error)
        except Exception as exc:
            last_exc = exc
            last_status_code = getattr(getattr(exc, "response", None), "status_code", None)
            last_error = f"Anthropic exception: {type(exc).__name__} ({str(exc)[:120]})"
            logger.warning(last_error)

        logger.warning(f"Anthropic call failed. Falling back to deterministic mock. Reason: {last_error}")
        return await build_mock_fallback_result(
            self.mock,
            analysis_data,
            provider_name="anthropic",
            fallback_reason=last_error,
            last_exc=last_exc,
            last_status_code=last_status_code,
        )
