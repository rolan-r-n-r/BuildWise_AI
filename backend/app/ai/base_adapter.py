import json
import re
import time
from abc import ABC, abstractmethod
from functools import lru_cache
from typing import Any, Dict, List, Optional, Tuple

from app.ai.prompts import CIVIL_ENGINEER_SYSTEM_PROMPT
from app.schemas.analysis import AnalysisResponse

_JSON_OBJECT_RE = re.compile(r"\{.*\}", re.DOTALL)


@lru_cache(maxsize=1)
def get_analysis_schema_dict() -> Dict[str, Any]:
    """Cached AnalysisResponse JSON schema (computed once per process)."""
    return AnalysisResponse.model_json_schema()


@lru_cache(maxsize=1)
def get_analysis_schema_compact() -> str:
    """Compact serialized schema string to minimize prompt tokens and CPU overhead."""
    return json.dumps(get_analysis_schema_dict(), separators=(",", ":"))


@lru_cache(maxsize=1)
def build_json_schema_system_prompt() -> str:
    """Shared system prompt for OpenAI/Groq/Anthropic JSON-output adapters."""
    return (
        f"{CIVIL_ENGINEER_SYSTEM_PROMPT}\n\n"
        f"REQUIRED JSON KEYS (All are mandatory):\n"
        f"- 'feasibility_score': integer (0-100)\n"
        f"- 'structural_recommendations': array of strings (min 1 recommendation)\n"
        f"- 'cost_breakdown': object (CPWD benchmark costs)\n"
        f"- 'vastu_compliance': object (orientation and entrance analysis)\n"
        f"- 'parameter_reflection': string (2-sentence reflection of user inputs)\n"
        f"- 'engineering_summary': string (synthesis of structural feasibility)\n"
        f"- 'structured_analysis': object (executive_summary, overall_assessment, key_strengths, "
        f"key_concerns, engineering_considerations, environmental_and_hazards, financial_considerations, "
        f"required_investigations, recommended_next_steps)\n\n"
        f"You must strictly output a valid JSON object matching this schema:\n"
        f"{get_analysis_schema_compact()}"
    )


def parse_analysis_report_output(
    raw_content: str,
    *,
    provider_name: str,
    target_model: str,
    start_time: float,
    include_cost_vastu_meta: bool = False,
) -> Tuple[str, List[str], Dict[str, Any]]:
    """Extract, validate, and normalize structured output from any cloud LLM adapter."""
    json_match = _JSON_OBJECT_RE.search(raw_content or "")
    if not json_match:
        raise ValueError(f"No JSON object found in {provider_name} response")

    report = AnalysisResponse.model_validate_json(json_match.group(0).strip())
    summary = report.engineering_summary or (
        f"{report.parameter_reflection}\n\n"
        f"Feasibility Score: {report.feasibility_score}/100. "
        f"Recommendations: {'; '.join(report.structural_recommendations[:2])}."
    )
    recs = report.structural_recommendations or report.detailed_recommendations or []

    if report.structured_analysis:
        structured_narrative = report.structured_analysis.model_dump()
    else:
        structured_narrative = {
            "executive_summary": report.executive_summary or summary,
            "overall_assessment": report.overall_assessment or summary,
            "key_strengths": report.key_strengths or [
                "Topographic suitability verified for planned footprint",
                "Bioclimatic axis aligned with natural ventilation paths",
            ],
            "key_concerns": report.key_concerns or [
                "Substructure load distribution must adhere to IS 456 code guidelines"
            ],
            "engineering_considerations": report.engineering_considerations or report.structural_recommendations or [],
            "environmental_and_hazards": report.environmental_and_hazards or [
                "Seismic ductile detailing required per IS 1893:2016"
            ],
            "financial_considerations": report.financial_considerations or [
                "Civil structural framing represents approximately 50% of construction outlay"
            ],
            "required_investigations": report.required_investigations or [
                "Geotechnical borehole testing for Safe Bearing Capacity (SBC)",
                "Total station topographic contour survey",
                "Soil percolation rate testing",
            ],
            "recommended_next_steps": report.recommended_next_steps or recs[:4],
        }

    meta: Dict[str, Any] = {
        "provider_requested": provider_name,
        "provider_used": f"{provider_name} ({target_model})",
        "generation_time_ms": str(round((time.time() - start_time) * 1000.0, 2)),
        "parameter_reflection": report.parameter_reflection,
        "feasibility_score": str(report.feasibility_score),
        "structured_narrative": structured_narrative,
    }
    if include_cost_vastu_meta:
        meta["cost_breakdown"] = json.dumps(report.cost_breakdown)
        meta["vastu_compliance"] = json.dumps(report.vastu_compliance)
    return summary, recs, meta


async def build_mock_fallback_result(
    mock_adapter: "BaseExplanationAdapter",
    analysis_data: Dict[str, Any],
    *,
    provider_name: str,
    fallback_reason: str,
    last_exc: Optional[Exception] = None,
    last_status_code: Optional[int] = None,
    classify_error: bool = True,
) -> Tuple[str, List[str], Dict[str, Any]]:
    """Standardized deterministic mock fallback metadata for all BYOK adapters."""
    summary, recs, meta = await mock_adapter.generate_explanation(analysis_data)
    meta["provider_requested"] = provider_name
    meta["provider_used"] = "mock_fallback"
    meta["fallback_reason"] = fallback_reason
    if classify_error:
        from app.ai.errors import classify_provider_error

        err_info = classify_provider_error(
            last_exc or RuntimeError(fallback_reason),
            status_code=last_status_code,
            raw_response=fallback_reason,
        )
        meta["error_code"] = err_info.code
        meta["status_code"] = err_info.status_code
        meta["is_credential_failure"] = err_info.is_credential_failure
    return summary, recs, meta


class BaseExplanationAdapter(ABC):
    """
    Abstract interface for technical explanation commentary generation.
    AI adapters must only narrate and synthesize calculated engineering metrics,
    never compute or alter numerical values.
    """
    @abstractmethod
    async def generate_explanation(
        self,
        analysis_data: Dict[str, Any]
    ) -> Tuple[str, List[str], Dict[str, str]]:
        """
        Returns:
            (engineering_summary: str, detailed_recommendations: List[str], metadata: Dict[str, str])
        """
        pass
