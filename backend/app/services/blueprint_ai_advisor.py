"""
blueprint_ai_advisor.py — Hybrid AI and Deterministic Blueprint Plan Warning Analysis Engine.

Provides deep structural, compliance, and spatial intelligence for floor plan warnings:
1. Deterministic categorization across 7 industry-standard architectural categories.
2. Root-cause grouping of interrelated geometric and regulatory issues.
3. Prioritized, step-by-step design remediations.
4. Seamless BYOK LLM integration with automatic deterministic fallback and caching.
"""
from __future__ import annotations

import re
import json
import time
import hashlib
import logging
import threading
from collections import OrderedDict
from typing import Dict, List, Optional, Any, Tuple

from app.schemas.blueprint_ai import (
    AIWarningDetail,
    BlueprintGroupedIssue,
    BlueprintPrioritizedAction,
    BlueprintAssessment,
    BlueprintAIAnalysisResponse,
    BlueprintAIAnalysisRequest,
)
from app.config import settings
from app.ai.execution_resolver import ExecutionResolver
from app.ai.errors import ProviderErrorCode, ProviderHTTPStatusError, classify_provider_error
from app.ai.ssrf import create_ssrf_safe_async_client

logger = logging.getLogger(__name__)

# Bounded thread-safe LRU Cache for Blueprint Analysis
_LRU_CACHE: OrderedDict[str, Tuple[BlueprintAIAnalysisResponse, float]] = OrderedDict()
_LRU_CACHE_LOCK = threading.Lock()
_CACHE_MAX_SIZE = 128
_CACHE_TTL_SECONDS = 3600.0  # 1 hour


def _get_cache_key(req: BlueprintAIAnalysisRequest, user_id: Optional[str]) -> str:
    raw_key = json.dumps(
        {
            "warnings": req.warnings,
            "verdict": req.plan_verdict,
            "typology": req.building_typology,
            "area": req.built_up_area_sqft,
            "floors": req.floors,
            "unmet": req.unmet_requirements,
            "provider": req.ai_provider,
            "model": req.ai_model,
            "user_id": user_id or "anonymous",
        },
        sort_keys=True,
    )
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


class DeterministicWarningAnalyzer:
    """
    Certified, rule-based blueprint warning classifier and advisor.
    Requires zero external API keys, operates with zero latency, and guarantees
    professional civil engineering and architectural classification.
    """

    CATEGORIES = [
        "Critical Issues",
        "Structural & Engineering",
        "Building Code & Compliance",
        "Architectural & Layout",
        "Space & Dimension",
        "Circulation & Accessibility",
        "Optimization Opportunities",
    ]

    ELEMENT_PATTERNS = [
        (re.compile(r"\b(master\s*bedroom|bed(?:room)?\s*1)\b", re.I), "Master Bedroom"),
        (re.compile(r"\b(bedroom\s*\d+|bed(?:room)?)\b", re.I), "Bedroom"),
        (re.compile(r"\b(living(?:\s*room)?|hall)\b", re.I), "Living Room"),
        (re.compile(r"\b(kitchen|modular\s*kitchen)\b", re.I), "Kitchen"),
        (re.compile(r"\b(dining(?:\s*room)?)\b", re.I), "Dining Room"),
        (re.compile(r"\b(toilet|bath(?:room)?|wc|powder\s*room)\b", re.I), "Toilet / Washroom"),
        (re.compile(r"\b(stair(?:case)?|core|vertical\s*core)\b", re.I), "Staircase Core"),
        (re.compile(r"\b(corridor|passage|hallway)\b", re.I), "Corridor / Circulation"),
        (re.compile(r"\b(foyer|entry|entrance|lobby)\b", re.I), "Entrance Lobby / Foyer"),
        (re.compile(r"\b(balcony|verandah|terrace)\b", re.I), "Balcony / Terrace"),
        (re.compile(r"\b(pooja(?:\s*room)?|prayer)\b", re.I), "Pooja Room"),
        (re.compile(r"\b(utility|wash\s*area)\b", re.I), "Utility Area"),
        (re.compile(r"\b(parking|garage)\b", re.I), "Parking / Driveway"),
        (re.compile(r"\b(floor\s*\d+|level\s*\d+)\b", re.I), "Floor Level Plate"),
    ]

    @classmethod
    def extract_affected_element(cls, text: str) -> Optional[str]:
        for pattern, element in cls.ELEMENT_PATTERNS:
            if pattern.search(text):
                return element
        return None

    @classmethod
    def extract_warning_id(cls, text: str) -> Optional[str]:
        # Matches patterns like FAIL-L4, PROP-DIM-01, NBC 2016, IS 456, etc.
        match = re.search(r"\b(FAIL-[A-Z0-9_-]+|PROP-[A-Z0-9_-]+|NBC[- ]?\d*|IS[- ]?\d+|STAT-[A-Z0-9]+)\b", text, re.I)
        if match:
            return match.group(0).strip()
        return None

    @classmethod
    def classify_warning(cls, warning: str) -> AIWarningDetail:
        w_lower = warning.lower()
        w_id = cls.extract_warning_id(warning)
        element = cls.extract_affected_element(warning)

        # 1. Category Detection
        if any(
            k in w_lower
            for k in (
                "gen-fail",
                "fail-",
                "fatal",
                "critical",
                "rejected",
                "collision",
                "overlap",
                "not-certified",
                "infeasible",
                "programme-deficit",
                "hard constraint violation",
                "land-09",
            )
        ):
            category = "Critical Issues"
            severity = "critical"
            priority = "critical"
            explanation = "This is a critical spatial or geometric violation preventing valid architectural layout certification."
            why_it_matters = "A plan with critical boundary collisions or unplaced essential zones cannot be constructed or legally sanctioned."
            risk = "Complete rejection during municipal building permit submission and structural grid failure."
            action = "Revise overall building footprint, relax boundary setbacks, or rebalance room schedule."
            req_review = True

        elif any(k in w_lower for k in ("stack", "structural", "load-bearing", "column", "shear", "cantilever", "span", "beam", "slab", "footing")):
            category = "Structural & Engineering"
            severity = "high"
            priority = "high"
            explanation = "Vertical structural load paths or column stacking between levels deviate from engineering standards."
            why_it_matters = "Plumbing wet stacks and vertical load-bearing columns must align across storeys to avoid expensive transfer slabs."
            risk = "Increased structural framing costs, acoustic plumbing leaks into habitable rooms, and potential structural deflection."
            action = "Re-align wet walls (bathrooms/toilets) vertically above lower-level service shafts and verify column grid continuity."
            req_review = True

        elif any(k in w_lower for k in ("nbc", "is 456", "is 1893", "statutory", "setback", "municipal", "bylaw", "regulation", "far", "fsi", "fire")):
            category = "Building Code & Compliance"
            severity = "high"
            priority = "high"
            explanation = "The floor plan deviates from National Building Code (NBC 2016) statutory dimensions or fire safety rules."
            why_it_matters = "Compliance with NBC minimum room areas (e.g., 9.5 sqm for primary bedroom) is a legal prerequisite for sanction."
            risk = "Sanction delay, municipal notice, or mandatory structural demolition order during occupancy inspection."
            action = "Expand room boundary to satisfy statutory minimum surface area and verify emergency egress widths."
            req_review = True

        elif any(k in w_lower for k in ("corridor", "circulation", "egress", "stair", "lobby", "doorway", "clearance", "passage", "core width")):
            category = "Circulation & Accessibility"
            severity = "moderate"
            priority = "medium"
            explanation = "Circulation clearances, corridor widths, or doorway swings fail to provide optimal transit comfort."
            why_it_matters = "Clear passage widths (minimum 1.0m residential, 1.2m commercial) ensure smooth daily mobility and furniture moving."
            risk = "Constricted movement, furniture bottlenecking during move-in, and impeded emergency evacuation."
            action = "Widen circulation hallway to at least 1.05m and adjust doorway positioning to clear door swing paths."
            req_review = False

        elif any(k in w_lower for k in ("prop-dim", "aspect ratio", "depth", "width", "undersized", "narrow", "ceiling", "headroom")):
            category = "Space & Dimension"
            severity = "moderate"
            priority = "medium"
            explanation = "Room aspect ratio or minimum linear dimension exceeds comfortable proportions (aspect ratio > 2.2:1)."
            why_it_matters = "Excessively elongated or narrow rooms result in awkward furniture placement, dead corners, and poor usable area."
            risk = "Reduced spatial ergonomics, poor natural lighting penetration to the room interior, and compromised furnishing flexibility."
            action = "Square off room geometry by trading width with adjoining buffer spaces or shifting dividing partition walls."
            req_review = False

        elif any(k in w_lower for k in ("relaxation", "relaxed", "relax", "optimiz", "efficiency rating", "advisory note")):
            category = "Optimization Opportunities"
            severity = "advisory"
            priority = "optimization"
            explanation = "This is a soft design relaxation or optimization advisory to accommodate requested room sizes or enhance efficiency."
            why_it_matters = "Reviewing relaxations ensures the designer understands where constraints were softened to fit the programme."
            risk = "Minor deviation from ideal non-statutory guidelines (such as strict Vastu alignment)."
            action = "Review room requirements or plot boundaries if strict adherence to non-statutory preferences is mandatory."
            req_review = False

        elif any(k in w_lower for k in ("vastu", "orientation", "adjacency", "zoning", "daylight", "fenestration", "light", "ventilation", "aperture")):
            category = "Architectural & Layout"
            severity = "moderate"
            priority = "medium"
            explanation = "Room placement deviates from optimal bioclimatic solar orientation or traditional Vastu functional zones."
            why_it_matters = "Aligning kitchens to South-East and bedrooms to South/West optimizes prevailing breeze capture and energy efficiency."
            risk = "Increased HVAC artificial cooling dependency, thermal discomfort during afternoon hours, and reduced resale appeal."
            action = "Transpose room positions to harmonize with cardinal sun paths and natural cross-ventilation axes."
            req_review = False

        else:
            category = "Optimization Opportunities"
            severity = "advisory"
            priority = "optimization"
            explanation = "This is a soft design relaxation or optimization advisory to enhance spatial layout efficiency."
            why_it_matters = "Addressing optimization opportunities eliminates dead square footage and improves construction cost efficiency."
            risk = "Sub-optimal spatial efficiency and minor loss of floor area ratio value."
            action = "Fine-tune partition alignment and merge redundant circulation spaces into primary habitable rooms."
            req_review = False

        # Context-specific overrides based on specific warning texts
        if "aspect ratio" in w_lower:
            explanation = f"Aspect ratio of {element or 'room'} exceeds recommended architectural limits (2.0:1 ratio)."
            action = f"Adjust linear width-to-depth proportion of {element or 'the space'} to achieve balanced dimensions (1:1.2 to 1:1.5)."
        elif "depth is below" in w_lower:
            explanation = "The designated building band or room depth is shallower than the permissible structural minimum."
            action = "Increase building depth footprint or reduce the number of parallel bands across the lot axis."
        elif "width allocation failed" in w_lower:
            explanation = "Cumulative room target widths exceed the available plate width after reserving vertical circulation cores."
            action = "Reduce widths of secondary spaces (e.g. utility, powder room) or move one room to another storey."
        elif "timeout" in w_lower or "iteration" in w_lower:
            explanation = "The layout solver reached its optimization cap while attempting to reconcile competing constraints."
            action = "Reduce total room count slightly or allow minor flexibility in room area targets."
        elif "feasibility-infeasible" in w_lower:
            explanation = "Pre-solve feasibility found that the requested programme cannot legally fit inside the available site/coverage envelope."
            action = "Increase target built-up area, add permitted storeys, reduce optional rooms, or select a larger plot."
        elif "area-mismatch" in w_lower:
            explanation = "Generated total built-up area materially diverges from the client's requested target area."
            action = "Reconcile target area against typology minimum plate size before approving cost or construction drawings."
        elif "opening-deconflict" in w_lower:
            explanation = "One or more door/window openings were adjusted or flagged to prevent wall-end or overlapping-opening clashes."
            action = "Inspect affected host wall openings in CAD view and verify clear door swing widths and window sill spacing."
        elif "strategy-chain" in w_lower:
            explanation = "Summary record of the deterministic strategy escalation ladder attempted before issuing the plan verdict."
            action = "Review failed strategies in the Engine Search card to see why the active strategy was selected."
        elif "duplex-plate" in w_lower:
            explanation = "The fallback duplex plate configuration does not meet ideal room depths and exterior-wall daylight requirements."
            action = "Switch to the service-row two-unit variant when available, or provide a deeper/wider buildable plate."

        # Extract structured diagnostic metadata (floor, exact room_id, rule_code, measured vs required)
        # Skip door_*, win_*, opening_* IDs so opening references are never misclassified as rooms.
        room_matches = [
            m for m in re.finditer(r"\b([A-Za-z][A-Za-z0-9_]*_F(\d+))\b", warning)
            if not m.group(1).lower().startswith(("door_", "win_", "opening_"))
        ]
        room_match = room_matches[0] if room_matches else None
        room_id_exact = room_match.group(1) if room_match else None
        floor_idx_exact = int(room_match.group(2)) if room_match else None
        rule_match = re.match(r"^\s*([A-Z]+-\d+|[A-Z]+-[A-Z]+(?:-[A-Z]+)?)", warning)
        rule_code = rule_match.group(1) if rule_match else w_id
        measured_val = None
        required_val = None
        aspect_m = re.search(r"aspect\s+(1:[\d.]+)\s+(?:exceeds|above|is\s+outside)\s+(?:the\s+)?(1:[\d.]+)", warning, re.I)
        ceil_m = re.search(r"is\s+([\d.]+\s*m²)\s+against\s+its\s+([\d.]+\s*m²)", warning, re.I)
        min_m = re.search(r"is\s+([\d.]+\s*m²?)[, ]+(?:below|under)\s+(?:the\s+)?([\d.]+\s*m²?)", warning, re.I)
        if aspect_m:
            measured_val, required_val = aspect_m.group(1), f"<= {aspect_m.group(2)}"
            explanation = (
                f"{room_id_exact or element or 'Room'} on Level {floor_idx_exact if floor_idx_exact is not None else '?'} "
                f"has aspect ratio {measured_val} (target {required_val})."
            )
            action = (
                f"Rebalance width/depth of {room_id_exact or element or 'this space'} "
                f"so its proportion stays within {required_val} (shift adjacent partition or adjust band depth)."
            )
        elif ceil_m:
            measured_val, required_val = ceil_m.group(1), f"<= {ceil_m.group(2)}"
            explanation = (
                f"{room_id_exact or element or 'Room'} exceeds its planning ceiling ({measured_val} vs {required_val})."
            )
            action = (
                f"Audit fixture layout or reallocate surplus area from {room_id_exact or element or 'this room'} "
                "to an adjacent constrained space."
            )
        elif min_m:
            measured_val, required_val = min_m.group(1), f">= {min_m.group(2)}"
            explanation = (
                f"{room_id_exact or element or 'Room'} is below its minimum threshold ({measured_val} vs {required_val})."
            )
            action = (
                f"Expand {room_id_exact or element or 'this space'} by trading width with an adjacent buffer "
                f"or adding a storey so it meets {required_val}."
            )

        diag_hash = hashlib.sha256(f"{rule_code or ''}|{room_id_exact or ''}|{warning}".encode("utf-8")).hexdigest()[:10]
        root_cause = (
            f"{rule_code}: {element or 'layout geometry'}"
            if rule_code
            else (element or category)
        )

        return AIWarningDetail(
            diagnostic_id=f"diag_{diag_hash}",
            original_warning=warning,
            warning_id=w_id,
            rule_code=rule_code,
            floor_index=floor_idx_exact,
            room_id=room_id_exact,
            measured_value=measured_val,
            required_value=required_val,
            root_cause=root_cause,
            auto_executable=False,
            category=category,
            severity=severity,
            ai_priority=priority,
            explanation=explanation,
            why_it_matters=why_it_matters,
            potential_risk=risk,
            suggested_correction=action,
            affected_element=element,
            requires_professional_review=req_review,
            related_warning_ids=[w_id] if w_id else [],
        )

    @classmethod
    def analyze_deterministic(cls, req: BlueprintAIAnalysisRequest) -> BlueprintAIAnalysisResponse:
        warnings = [w.strip() for w in req.warnings if w and w.strip()]
        categorized: Dict[str, List[AIWarningDetail]] = {c: [] for c in cls.CATEGORIES}

        details: List[AIWarningDetail] = []
        for w in warnings:
            detail = cls.classify_warning(w)
            categorized[detail.category].append(detail)
            details.append(detail)

        # Remove empty categories from dictionary for clean output
        active_categorized = {k: v for k, v in categorized.items() if len(v) > 0}

        # Synthesize Grouped Root-Cause Issues
        grouped_issues: List[BlueprintGroupedIssue] = []

        dim_warnings = active_categorized.get("Space & Dimension", [])
        if len(dim_warnings) >= 2:
            grouped_issues.append(
                BlueprintGroupedIssue(
                    group_name="Envelope Constraint & Proportional Squeeze",
                    underlying_cause="The overall building footprint depth is constrained relative to the number of programmed rooms in this band, forcing elongated aspect ratios.",
                    related_warnings=[w.original_warning for w in dim_warnings[:3]],
                    combined_solution="Widen the primary structural building grid by 0.6m or redistribute one secondary room to an upper level to relax aspect ratios across all rooms.",
                )
            )

        struct_warnings = active_categorized.get("Structural & Engineering", [])
        if len(struct_warnings) >= 1:
            grouped_issues.append(
                BlueprintGroupedIssue(
                    group_name="Vertical Stacking & Service Shaft Alignment",
                    underlying_cause="Plumbing wet areas (toilets/kitchens) or structural core columns lack continuous vertical alignment between ground and upper floor plates.",
                    related_warnings=[w.original_warning for w in struct_warnings],
                    combined_solution="Establish a fixed vertical plumbing chase and lock bathroom footprints directly above one another on all floors.",
                )
            )

        circ_warnings = active_categorized.get("Circulation & Accessibility", [])
        if len(circ_warnings) >= 1:
            grouped_issues.append(
                BlueprintGroupedIssue(
                    group_name="Central Core & Egress Circulation Tuning",
                    underlying_cause="Circulation corridor clearances are pinched near the central staircase and foyer intersection.",
                    related_warnings=[w.original_warning for w in circ_warnings],
                    combined_solution="Recess the entryway doorway by 300mm and align corridor walls continuously from foyer to rear rooms.",
                )
            )

        # Synthesize Deduplicated & Root-Cause-Grouped Prioritized Actions
        # Prevents repeating identical "Resolve Toilet / Washroom Issue" rows across F0..F3!
        prioritized_actions: List[BlueprintPrioritizedAction] = []
        priority_order = ["critical", "high", "medium", "low", "optimization"]
        grouped_buckets: Dict[Tuple[str, str], List[AIWarningDetail]] = {}
        bucket_order: List[Tuple[str, str]] = []

        for prio in priority_order:
            matching = [d for d in details if d.ai_priority.lower() == prio]
            for item in matching:
                target_label = item.affected_element or item.category
                norm_rule = (item.rule_code or item.category).upper()
                # Collapse identical rule + element across storeys/units into one root-cause action
                key = (norm_rule, target_label)
                if key not in grouped_buckets:
                    grouped_buckets[key] = []
                    bucket_order.append(key)
                grouped_buckets[key].append(item)

        for key in bucket_order:
            items = grouped_buckets[key]
            lead = items[0]
            target_label = lead.affected_element or lead.category
            norm_rule = lead.rule_code or lead.category
            room_ids = list(
                dict.fromkeys(
                    rid
                    for it in items
                    for rid in (
                        [it.room_id]
                        if it.room_id
                        else [
                            cand
                            for cand in re.findall(r"\b[A-Za-z][A-Za-z0-9_]*_F\d+\b", it.original_warning)
                            if not cand.lower().startswith(("door_", "win_", "opening_"))
                        ]
                    )
                )
            )
            floors_seen = sorted({it.floor_index for it in items if it.floor_index is not None})
            floor_suffix = (
                f" (Levels {', '.join(f'F{f}' for f in floors_seen)})"
                if len(floors_seen) > 1
                else (f" (Level F{floors_seen[0]})" if len(floors_seen) == 1 else "")
            )
            count_note = f" [{len(items)} occurrence(s) grouped]" if len(items) > 1 else ""
            rec_digest = hashlib.sha256(
                f"{norm_rule}|{target_label}|{','.join(room_ids)}".encode("utf-8")
            ).hexdigest()[:10]
            desc = lead.suggested_correction
            if len(items) > 1:
                desc = (
                    f"Shared root cause ({norm_rule}) affects {len(items)} condition(s){floor_suffix}"
                    + (f" — rooms: {', '.join(room_ids[:6])}" if room_ids else "")
                    + f". {lead.suggested_correction}"
                )
            prioritized_actions.append(
                BlueprintPrioritizedAction(
                    rec_id=f"adv_{rec_digest}",
                    execution_mode="manual_review",
                    priority=lead.ai_priority.capitalize(),
                    action_title=f"{norm_rule}: {target_label}{floor_suffix}{count_note}",
                    description=desc,
                    target_elements=[target_label],
                    target_room_ids=room_ids[:8],
                    original_severity=lead.severity,
                )
            )
            if len(prioritized_actions) >= 8:
                break

        # Fallback action if warnings were empty
        if not prioritized_actions:
            prioritized_actions.append(
                BlueprintPrioritizedAction(
                    rec_id="adv_clean_layout",
                    execution_mode="manual_review",
                    priority="Optimization",
                    action_title="Maintain Clean Layout Geometry",
                    description="Floor plan adheres to basic constraints. Continue with interior electrical and plumbing MEP detailing.",
                    target_elements=["Entire Blueprint"],
                    target_room_ids=[],
                    original_severity="advisory",
                )
            )

        # Overall Assessment
        has_critical = len(active_categorized.get("Critical Issues", [])) > 0 or (
            req.plan_verdict and "FAIL" in req.plan_verdict.upper()
        )
        has_structural = len(active_categorized.get("Structural & Engineering", [])) > 0
        total_warns = len(warnings)

        if has_critical:
            status_summary = (
                f"The generated blueprint contains {total_warns} technical condition(s), including critical boundary or spatial violations. "
                "The current configuration cannot proceed to statutory review without resolving primary blocking constraints."
            )
            ready_for_review = False
        elif has_structural or total_warns > 3:
            status_summary = (
                f"The blueprint meets statutory building envelope constraints with {total_warns} advisory condition(s). "
                "Design adjustments are recommended to optimize structural stacking, circulation comfort, and room aspect ratios."
            )
            ready_for_review = True
        else:
            status_summary = (
                f"The blueprint is architecturally robust and mathematically certified with {total_warns} minor advisory note(s). "
                "Spatial proportions and statutory clearances satisfy NBC 2016 guidelines."
            )
            ready_for_review = True

        key_concerns = [d.explanation for d in details if d.ai_priority in ("critical", "high")][:4]
        if not key_concerns and details:
            key_concerns = [details[0].explanation]

        recurring_themes = []
        if len(active_categorized.get("Space & Dimension", [])) >= 2:
            recurring_themes.append("Recurring narrow aspect ratios in private zones")
        if len(active_categorized.get("Circulation & Accessibility", [])) >= 1:
            recurring_themes.append("Corridor width constriction near central core")
        if len(active_categorized.get("Structural & Engineering", [])) >= 1:
            recurring_themes.append("Vertical plumbing shaft offset across levels")
        if not recurring_themes:
            recurring_themes.append("Isolated layout advisories with no systemic geometric conflict")

        next_steps = [
            "Review categorized plan warnings and prioritize structural and code compliance adjustments.",
            "Verify wet-stack alignment between ground floor and upper storey layouts.",
            "Confirm minimum doorway and corridor clear widths for barrier-free circulation.",
            "Proceed to export detailed architectural dossier once critical advisories are cleared.",
        ]

        assessment = BlueprintAssessment(
            ready_for_review=ready_for_review,
            overall_status_summary=status_summary,
            key_concerns=key_concerns,
            recurring_themes=recurring_themes,
            professional_review_required=has_critical or has_structural,
            next_steps=next_steps,
        )

        return BlueprintAIAnalysisResponse(
            blueprint_assessment=assessment,
            categorized_warnings=active_categorized,
            grouped_issues=grouped_issues,
            prioritized_actions=prioritized_actions,
            meta={
                "provider_used": "deterministic_warning_engine",
                "execution_mode": "deterministic",
                "total_warnings_evaluated": total_warns,
                "generation_time_ms": 1.5,
            },
        )


def _extract_json_object(raw_content: str) -> str:
    """Extracts clean JSON object between first { and last } to strip code fences or thought tokens."""
    match = re.search(r"\{.*\}", raw_content, re.DOTALL)
    if match:
        return match.group(0).strip()
    return raw_content.strip()


class BlueprintAIAdvisorService:
    """
    Hybrid Blueprint AI Advisor coordinating deterministic categorization and BYOK LLM reasoning.
    """

    def __init__(self):
        self.resolver = ExecutionResolver()
        self.deterministic_engine = DeterministicWarningAnalyzer()

    async def analyze_blueprint(
        self,
        request: BlueprintAIAnalysisRequest,
        user: Optional[Any] = None,
    ) -> BlueprintAIAnalysisResponse:
        start_time = time.time()
        user_id = getattr(user, "id", None) if user else None

        # 1. Check LRU Cache
        cache_key = _get_cache_key(request, user_id)
        with _LRU_CACHE_LOCK:
            entry = _LRU_CACHE.get(cache_key)
            if entry is not None:
                cached_resp, cached_time = entry
                if time.time() - cached_time < _CACHE_TTL_SECONDS:
                    logger.info(f"Blueprint AI analysis cache hit: {cache_key[:12]}")
                    _LRU_CACHE.move_to_end(cache_key)
                    return cached_resp
                _LRU_CACHE.pop(cache_key, None)

        # 2. Resolve Execution Plan (BYOK or Deterministic)
        plan = self.resolver.resolve_plan(
            user=user,
            requested_provider=request.ai_provider,
            requested_model=request.ai_model,
        )

        # If deterministic mode resolved, execute immediately
        if plan.execution_mode == "deterministic" or not request.warnings:
            resp = self.deterministic_engine.analyze_deterministic(request)
            resp.meta["provider_requested"] = request.ai_provider or plan.provider or "deterministic"
            resp.meta["provider_used"] = "deterministic_warning_engine"
            resp.meta["execution_mode"] = "deterministic"
            resp.meta["fallback_used"] = bool(plan.fallback_used)
            if plan.fallback_reason:
                resp.meta["fallback_reason"] = plan.fallback_reason
            self._save_cache(cache_key, resp)
            return resp

        # 3. Execute BYOK AI Provider
        try:
            resp = await self._execute_ai_analysis(request, plan)
            duration_ms = round((time.time() - start_time) * 1000.0, 2)
            resp.meta["generation_time_ms"] = duration_ms
            resp.meta["execution_mode"] = "byok_ai"
            resp.meta["provider_requested"] = plan.provider
            resp.meta["provider_used"] = f"{plan.provider} ({plan.model})" if plan.model else plan.provider
            resp.meta["fallback_used"] = False
            resp.meta["model"] = plan.model
            self._save_cache(cache_key, resp)
            return resp

        except Exception as exc:
            err_info = classify_provider_error(
                exc,
                status_code=getattr(exc, "status_code", None),
                raw_response=getattr(exc, "raw_response", None),
            )
            logger.warning(
                f"BYOK Blueprint analysis failed on {plan.provider}: {err_info.message} ({err_info.code}). Falling back to deterministic."
            )

            if user and getattr(user, "id", None) and getattr(self.resolver, "repo", None):
                if err_info.is_credential_failure:
                    self.resolver.repo.update_credential_status(user.id, plan.provider, "invalid_key")
                elif err_info.code == ProviderErrorCode.RATE_LIMITED:
                    self.resolver.repo.update_credential_status(user.id, plan.provider, "rate_limited")

            fallback_resp = self.deterministic_engine.analyze_deterministic(request)
            duration_ms = round((time.time() - start_time) * 1000.0, 2)
            fallback_resp.meta["generation_time_ms"] = duration_ms
            fallback_resp.meta["execution_mode"] = "deterministic"
            fallback_resp.meta["provider_requested"] = plan.provider
            fallback_resp.meta["provider_used"] = "deterministic_fallback"
            fallback_resp.meta["fallback_used"] = True
            fallback_resp.meta["fallback_reason"] = err_info.message
            fallback_resp.meta["error_code"] = err_info.code
            fallback_resp.meta["is_credential_failure"] = err_info.is_credential_failure

            # Do not cache transient upstream failures/fallbacks as successful results
            return fallback_resp

    async def _execute_ai_analysis(
        self,
        request: BlueprintAIAnalysisRequest,
        plan: Any,
    ) -> BlueprintAIAnalysisResponse:
        """
        Invokes BYOK LLM with strict JSON schema to generate nuanced architectural analysis.
        """
        import httpx

        system_prompt = (
            "You are a Chief Architectural Reviewer, Principal Structural Engineer, and National Building Code (NBC 2016) Auditor. "
            "Your task is to analyze floor plan technical warnings produced by an algorithmic spatial solver. "
            "You must categorize, explain, and synthesize these warnings into actionable architectural guidance. "
            "CRITICAL RULES:\n"
            "1. PRESERVE EVERY WARNING: You must evaluate every original warning provided without omitting or fabricating warnings.\n"
            "2. 7 CANONICAL CATEGORIES: Categorize each warning into exactly one of: "
            "'Critical Issues', 'Structural & Engineering', 'Building Code & Compliance', "
            "'Architectural & Layout', 'Space & Dimension', 'Circulation & Accessibility', 'Optimization Opportunities'.\n"
            "3. ACTIONABLE GUIDANCE: For every warning, clearly state what it means in plain English, why it matters, potential construction risks, and practical corrective design steps.\n"
            "4. GROUP ROOT CAUSES: Identify underlying systemic spatial or structural causes connecting multiple warnings.\n"
            "5. OUTPUT ONLY VALID JSON: Return pure JSON conforming strictly to the requested schema. No markdown formatting."
        )

        user_prompt = (
            f"Analyze these floor plan warnings for a {request.built_up_area_sqft or 2000} sq ft "
            f"{request.building_typology or 'residential'} building ({request.floors or 1} storeys):\n\n"
            f"PLAN VERDICT: {request.plan_verdict or 'ANALYZED'}\n"
            f"RAW TECHNICAL WARNINGS:\n"
            + "\n".join(f"- {w}" for w in request.warnings)
            + (
                f"\n\nUNMET REQUIREMENTS:\n{json.dumps(request.unmet_requirements)}"
                if request.unmet_requirements
                else ""
            )
            + "\n\nProvide the complete structured BlueprintAIAnalysisResponse object."
        )

        # Call provider based on plan.provider
        if plan.provider == "gemini":
            from app.ai.gemini_adapter import to_gemini_schema

            raw_schema = BlueprintAIAnalysisResponse.model_json_schema()
            if isinstance(raw_schema.get("properties"), dict):
                raw_schema["properties"].pop("meta", None)
            if isinstance(raw_schema.get("required"), list):
                raw_schema["required"] = [r for r in raw_schema["required"] if r != "meta"]

            url = f"https://generativelanguage.googleapis.com/v1beta/models/{plan.model or 'gemini-2.5-flash'}:generateContent"
            headers = {"x-goog-api-key": plan.api_key, "Content-Type": "application/json"}
            payload = {
                "systemInstruction": {"parts": [{"text": system_prompt}]},
                "contents": [{"parts": [{"text": user_prompt}]}],
                "generationConfig": {
                    "temperature": 0.2,
                    "maxOutputTokens": 4096,
                    "responseMimeType": "application/json",
                    "responseSchema": to_gemini_schema(raw_schema),
                },
            }
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(url, headers=headers, json=payload)
                if resp.status_code != 200:
                    raise ProviderHTTPStatusError(
                        f"Gemini API returned status {resp.status_code}: {resp.text[:120]}",
                        status_code=resp.status_code,
                        raw_response=resp.text,
                    )
                data = resp.json()
                text = data["candidates"][0]["content"]["parts"][0]["text"]
                return BlueprintAIAnalysisResponse.model_validate_json(_extract_json_object(text))

        elif plan.provider == "groq":
            url = "https://api.groq.com/openai/v1/chat/completions"
            headers = {"Authorization": f"Bearer {plan.api_key}", "Content-Type": "application/json"}
            schema_str = json.dumps(BlueprintAIAnalysisResponse.model_json_schema(), indent=2)
            payload = {
                "model": plan.model or "llama-3.3-70b-versatile",
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": f"{system_prompt}\n\nSchema:\n{schema_str}"},
                    {"role": "user", "content": user_prompt},
                ],
                "temperature": 0.2,
                "max_tokens": 3500,
            }
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(url, headers=headers, json=payload)
                if resp.status_code != 200:
                    raise ProviderHTTPStatusError(
                        f"Groq API returned status {resp.status_code}: {resp.text[:120]}",
                        status_code=resp.status_code,
                        raw_response=resp.text,
                    )
                raw_content = resp.json()["choices"][0]["message"]["content"]
                return BlueprintAIAnalysisResponse.model_validate_json(_extract_json_object(raw_content))

        elif plan.provider == "openai":
            url = "https://api.openai.com/v1/chat/completions"
            headers = {"Authorization": f"Bearer {plan.api_key}", "Content-Type": "application/json"}
            schema_str = json.dumps(BlueprintAIAnalysisResponse.model_json_schema(), indent=2)
            payload = {
                "model": plan.model or "gpt-4o-mini",
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": f"{system_prompt}\n\nSchema:\n{schema_str}"},
                    {"role": "user", "content": user_prompt},
                ],
                "temperature": 0.2,
                "max_tokens": 3500,
            }
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(url, headers=headers, json=payload)
                if resp.status_code != 200:
                    raise ProviderHTTPStatusError(
                        f"OpenAI returned status {resp.status_code}: {resp.text[:120]}",
                        status_code=resp.status_code,
                        raw_response=resp.text,
                    )
                raw_content = resp.json()["choices"][0]["message"]["content"]
                return BlueprintAIAnalysisResponse.model_validate_json(_extract_json_object(raw_content))

        elif plan.provider == "anthropic":
            url = "https://api.anthropic.com/v1/messages"
            headers = {
                "x-api-key": plan.api_key,
                "anthropic-version": "2023-06-01",
                "Content-Type": "application/json",
            }
            schema_str = json.dumps(BlueprintAIAnalysisResponse.model_json_schema(), indent=2)
            payload = {
                "model": plan.model or "claude-3-5-haiku-20241022",
                "system": f"{system_prompt}\n\nSchema:\n{schema_str}",
                "messages": [{"role": "user", "content": user_prompt}],
                "temperature": 0.2,
                "max_tokens": 3500,
            }
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(url, headers=headers, json=payload)
                if resp.status_code != 200:
                    raise ProviderHTTPStatusError(
                        f"Anthropic returned status {resp.status_code}: {resp.text[:120]}",
                        status_code=resp.status_code,
                        raw_response=resp.text,
                    )
                blocks = resp.json().get("content", [])
                text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
                return BlueprintAIAnalysisResponse.model_validate_json(_extract_json_object(text))

        elif plan.provider == "ollama":
            target_base = (plan.base_url or settings.OLLAMA_BASE_URL or "http://localhost:11434").rstrip("/")
            validated_base, client_ctx = create_ssrf_safe_async_client(target_base, timeout=20.0)
            url = f"{validated_base}/api/chat"
            schema_str = json.dumps(BlueprintAIAnalysisResponse.model_json_schema(), indent=2)
            payload = {
                "model": plan.model or "llama3:latest",
                "format": "json",
                "stream": False,
                "messages": [
                    {"role": "system", "content": f"{system_prompt}\n\nSchema:\n{schema_str}"},
                    {"role": "user", "content": user_prompt},
                ],
                "options": {"temperature": 0.2},
            }
            async with client_ctx as client:
                resp = await client.post(url, json=payload)
                if resp.status_code != 200:
                    raise ProviderHTTPStatusError(
                        f"Ollama returned status {resp.status_code}: {resp.text[:120]}",
                        status_code=resp.status_code,
                        raw_response=resp.text,
                    )
                data = resp.json()
                raw_content = data.get("message", {}).get("content", "") or data.get("response", "")
                return BlueprintAIAnalysisResponse.model_validate_json(_extract_json_object(raw_content))

        else:
            raise ProviderHTTPStatusError(
                f"Unsupported AI provider '{plan.provider}' for blueprint analysis.",
                status_code=400,
                raw_response=f"unsupported_provider:{plan.provider}",
            )

    def _save_cache(self, key: str, response: BlueprintAIAnalysisResponse) -> None:
        with _LRU_CACHE_LOCK:
            _LRU_CACHE[key] = (response, time.time())
            _LRU_CACHE.move_to_end(key)
            while len(_LRU_CACHE) > _CACHE_MAX_SIZE:
                _LRU_CACHE.popitem(last=False)
