import os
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
from app.config import settings
from app.services.ai_crypto import sanitize_api_key

logger = logging.getLogger(__name__)

SUPPORTED_GROQ_MODELS = [
    "llama-3.3-70b-versatile",
    "llama-3.1-8b-instant",
    "llama-3.1-70b-versatile",
    "mixtral-8x7b-32768",
]


async def validate_groq_key(api_key: str) -> Tuple[bool, str, List[str]]:
    """
    Validates a Groq API key by querying the official /openai/v1/models endpoint.
    Sanitizes keys, filters models for chat completions, and classifies HTTP errors.
    """
    clean_key = sanitize_api_key(api_key)
    if not clean_key:
        return False, "Groq API key cannot be empty.", []

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(
                "https://api.groq.com/openai/v1/models",
                headers={
                    "Authorization": f"Bearer {clean_key}",
                    "User-Agent": "BuildWise-AI/1.0"
                }
            )
            if resp.status_code == 200:
                data = resp.json()
                raw_models = [m.get("id", "") for m in data.get("data", []) if m.get("id")]
                # Filter out whisper audio models, tts, embeddings, and content moderation guards
                chat_models = [
                    m for m in raw_models
                    if not any(excluded in m.lower() for excluded in ["whisper", "tts", "embedding", "guard"])
                ]

                # Prioritize production-tested conversational/reasoning LLMs
                def _groq_sort_key(m_name: str) -> int:
                    if m_name == "llama-3.3-70b-versatile":
                        return 0
                    if m_name == "llama-3.1-8b-instant":
                        return 1
                    if "llama-3.3" in m_name:
                        return 2
                    if "llama-3.1" in m_name:
                        return 3
                    if "llama" in m_name:
                        return 4
                    return 5

                candidates = chat_models or raw_models or SUPPORTED_GROQ_MODELS
                sorted_models = sorted(candidates, key=_groq_sort_key)
                return True, "Groq credentials successfully verified.", sorted_models
            elif resp.status_code in (401, 403):
                return False, "Invalid Groq API key. Authentication failed.", []
            elif resp.status_code == 429:
                return False, "Groq rate limit exceeded or quota exhausted. Please try again shortly.", []
            else:
                return False, f"Groq verification failed with status {resp.status_code}.", []
    except httpx.TimeoutException:
        return False, "Connection to Groq API timed out after 10 seconds. Please check your network connection.", []
    except httpx.ConnectError:
        return False, "Network error: Unable to connect to Groq API servers. Please check your network connection.", []
    except Exception as exc:
        return False, f"Connection to Groq API failed: {str(exc)[:120]}", []


class GroqExplanationAdapter(BaseExplanationAdapter):
    """
    Adapter for Groq LLM inference with strict JSON enforcement, Pydantic schema validation,
    markdown stripping, and automatic deterministic mock fallback.
    Supports user BYOK credentials and server-side fallback.
    """
    def __init__(self, api_key: Optional[str] = None, model: Optional[str] = None):
        self.mock = MockExplanationAdapter()
        self.api_key = api_key if api_key is not None else settings.GROQ_API_KEY
        self.model = model or getattr(settings, "GROQ_MODEL", "llama-3.3-70b-versatile")

    async def generate_explanation(
        self,
        analysis_data: Dict[str, Any]
    ) -> Tuple[str, List[str], Dict[str, str]]:
        api_key = sanitize_api_key(self.api_key or os.getenv("GROQ_API_KEY") or getattr(settings, "GROQ_API_KEY", ""))
        if not api_key:
            return await build_mock_fallback_result(
                self.mock,
                analysis_data,
                provider_name="groq",
                fallback_reason="GROQ_API_KEY is not configured",
                classify_error=False,
            )

        start_time = time.time()
        user_prompt = build_rich_site_analysis_prompt(analysis_data)
        system_prompt = build_json_schema_system_prompt()

        candidate_models = [
            self.model or os.getenv("GROQ_MODEL") or "llama-3.3-70b-versatile",
            "llama-3.3-70b-versatile",
            "llama-3.1-8b-instant",
        ]
        deduped_models = list(dict.fromkeys(m for m in candidate_models if m))

        last_error = "Groq API call failed or timed out"
        last_status_code: Optional[int] = None
        last_exc: Optional[Exception] = None
        for target_model in deduped_models:
            try:
                async with httpx.AsyncClient(timeout=15.0) as client:
                    resp = await client.post(
                        "https://api.groq.com/openai/v1/chat/completions",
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
                            provider_name="groq",
                            target_model=target_model,
                            start_time=start_time,
                            include_cost_vastu_meta=True,
                        )
                    last_status_code = resp.status_code
                    last_exc = None
                    last_error = f"Groq status {resp.status_code}: {resp.text[:100]}"
                    logger.warning(f"Groq API error on model {target_model}: {last_error}")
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
                last_error = f"Groq request exception on model {target_model}: {type(e).__name__} ({str(e)})"
                logger.warning(last_error)

        logger.warning(f"Groq failed completely. Falling back to deterministic mock. Reason: {last_error}")
        return await build_mock_fallback_result(
            self.mock,
            analysis_data,
            provider_name="groq",
            fallback_reason=last_error,
            last_exc=last_exc,
            last_status_code=last_status_code,
        )
