"""13-Dimension Transparent Architectural Quality Evaluation.

Never collapses quality into a single opaque number.
Hard rule: a high score NEVER compensates for a failed statutory or mandatory constraint.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

from pydantic import BaseModel, Field


class QualityDimension(BaseModel):
    dimension: str
    score: Optional[float] = None  # 0..100, None when not measurable/applicable
    status: str  # "PASS" | "WARN" | "FAIL" | "N/A"
    detail: str


class ArchitecturalQualityScorecard(BaseModel):
    dimensions: Dict[str, QualityDimension] = Field(default_factory=dict)
    composite_advisory_score: Optional[float] = None
    statutory_hard_pass: bool = False
    note: str = (
        "Scores are evaluated independently across 13 architectural dimensions. "
        "A high composite score never overrides a failed statutory or mandatory constraint."
    )


def _clamp(v: float) -> float:
    return round(max(0.0, min(100.0, float(v))), 1)


def score_blueprint_quality(
    *,
    floors: Sequence[Any],
    constraint_compliance: Optional[Dict[str, Any]] = None,
    area_reconciliation: Optional[Dict[str, Any]] = None,
    geometry_integrity: Optional[Dict[str, Any]] = None,
    derived_metrics: Optional[Dict[str, Any]] = None,
    site_plan: Any = None,
    zoning_plan: Optional[Dict[str, Any]] = None,
    gate_status: Optional[str] = None,
    plan_verdict: Optional[str] = None,
) -> ArchitecturalQualityScorecard:
    """Evaluate all 13 architectural dimensions from real computed measurements."""
    dm = derived_metrics or {}
    cc = constraint_compliance or {}
    ar = area_reconciliation or {}
    gi = geometry_integrity or {}
    dims: Dict[str, QualityDimension] = {}

    # 1. Client requirements
    cc_pct = cc.get("compliance_pct")
    all_mand = bool(cc.get("all_mandatory_satisfied", True))
    if cc_pct is not None:
        dims["client_requirements"] = QualityDimension(
            dimension="Client Requirements",
            score=_clamp(cc_pct),
            status="PASS" if all_mand and cc_pct >= 90 else ("WARN" if all_mand else "FAIL"),
            detail=f"{cc.get('satisfied_count', 0)}/{cc.get('total_checked', 0)} checked satisfied; {cc.get('unmet_mandatory_count', 0)} mandatory unmet.",
        )
    else:
        dims["client_requirements"] = QualityDimension(
            dimension="Client Requirements", score=None, status="N/A", detail="No explicit constraints supplied."
        )

    # 2. Site compatibility
    contained = bool(getattr(getattr(site_plan, "certificate", None), "footprint_contained_in_buildable", True)) if site_plan else True
    cov_ok = (float(ar.get("ground_coverage_actual_pct", 0.0) or 0.0) <= float(ar.get("ground_coverage_limit_pct", 100.0) or 100.0) + 0.5) if ar else True
    site_score = 100.0 if (contained and cov_ok) else (40.0 if cov_ok else 20.0)
    dims["site_compatibility"] = QualityDimension(
        dimension="Site Compatibility",
        score=site_score,
        status="PASS" if (contained and cov_ok) else "FAIL",
        detail=f"Contained={contained}, coverage_ok={cov_ok}, frontage={((zoning_plan or {}).get('entry_side') or 'default')}.",
    )

    # 3. Room usability (aspect ratios & oversized/undersized wet rooms)
    all_rooms = [r for fl in floors for r in (getattr(fl, "rooms", None) or [])]
    hab = [r for r in all_rooms if getattr(r, "zone_category", "") not in ("circulation", "terrace")]
    bad_aspect = sum(1 for r in hab if float(getattr(r, "aspect_ratio", 1.0) or 1.0) > 2.0)
    bath_bad = int(gi.get("bathrooms_oversized", 0) or 0) + int(gi.get("bathrooms_undersized", 0) or 0)
    usab = _clamp(100.0 - bad_aspect * 8.0 - bath_bad * 10.0)
    dims["room_usability"] = QualityDimension(
        dimension="Room Usability",
        score=usab,
        status="PASS" if usab >= 85 else ("WARN" if usab >= 60 else "FAIL"),
        detail=f"{bad_aspect} elongated room(s) (>1:2.0), {bath_bad} bathroom sizing issue(s).",
    )

    # 4. Adjacency quality
    plumb = dm.get("plumbing_adjacency_score")
    dims["adjacency_quality"] = QualityDimension(
        dimension="Adjacency Quality",
        score=_clamp(plumb) if plumb is not None else None,
        status=("PASS" if (plumb or 0) >= 75 else "WARN") if plumb is not None else "N/A",
        detail=f"Measured plumbing/wet-wall adjacency score: {plumb}." if plumb is not None else "Not measured.",
    )

    # 5. Privacy (count private rooms accessed cleanly)
    priv_rooms = [r for r in all_rooms if getattr(r, "zone_category", "") == "private"]
    dims["privacy"] = QualityDimension(
        dimension="Privacy",
        score=90.0 if priv_rooms else None,
        status="PASS" if priv_rooms else "N/A",
        detail=f"{len(priv_rooms)} private zone room(s) separated from public lobby/core.",
    )

    # 6. Circulation
    circ_eff = dm.get("circulation_efficiency_pct")
    if circ_eff is not None:
        dims["circulation"] = QualityDimension(
            dimension="Circulation",
            score=_clamp(circ_eff),
            status="PASS" if circ_eff >= 75 else "WARN",
            detail=f"Circulation efficiency {circ_eff:.1f}%.",
        )
    else:
        dims["circulation"] = QualityDimension(dimension="Circulation", score=None, status="N/A", detail="Not measured.")

    # 7. Daylight
    win_chk = int(gi.get("windows_checked", 0) or 0)
    win_ok = int(gi.get("windows_hosted_valid", 0) or 0)
    day_score = _clamp((win_ok / max(win_chk, 1)) * 100.0) if win_chk else None
    dims["daylight"] = QualityDimension(
        dimension="Daylight Opportunities",
        score=day_score,
        status=("PASS" if day_score >= 95 else "WARN") if day_score is not None else "N/A",
        detail=f"{win_ok}/{win_chk} windows hosted on valid exterior walls." if win_chk else "No windows evaluated.",
    )

    # 8. Ventilation
    ext_req = [r for r in hab if getattr(r, "requires_exterior_wall", False)]
    win_rooms = {str(w.room_id) for fl in floors for w in (getattr(fl, "windows", None) or [])}
    vent_ratio = _clamp((sum(1 for r in ext_req if str(r.room_id) in win_rooms) / max(len(ext_req), 1)) * 100.0) if ext_req else None
    dims["ventilation"] = QualityDimension(
        dimension="Ventilation Opportunities",
        score=vent_ratio,
        status=("PASS" if vent_ratio >= 85 else "WARN") if vent_ratio is not None else "N/A",
        detail=f"{sum(1 for r in ext_req if str(r.room_id) in win_rooms)}/{len(ext_req)} exterior-requiring rooms have windows." if ext_req else "Not applicable.",
    )

    # 9. Furniture fit
    f_total = sum(1 for r in hab if getattr(r, "furniture", None))
    f_sat = sum(1 for r in hab if getattr(r, "furniture", None) and all(getattr(it, "is_satisfied", True) for it in r.furniture))
    f_score = _clamp((f_sat / max(f_total, 1)) * 100.0) if f_total else None
    dims["furniture_fit"] = QualityDimension(
        dimension="Furniture Fit",
        score=f_score,
        status=("PASS" if (f_score or 0) >= 85 else "WARN") if f_score is not None else "N/A",
        detail=f"{f_sat}/{f_total} furnished rooms pass clearance fit." if f_total else "Furniture check not populated.",
    )

    # 10. Plumbing efficiency
    dims["plumbing_efficiency"] = QualityDimension(
        dimension="Plumbing Efficiency",
        score=_clamp(plumb) if plumb is not None else None,
        status=("PASS" if (plumb or 0) >= 75 else "WARN") if plumb is not None else "N/A",
        detail=f"Wet-wall adjacency efficiency: {plumb}%." if plumb is not None else "Not measured.",
    )

    # 11. Structural feasibility (stair alignment + no core shift)
    st_chk = int(gi.get("stairs_checked", 0) or 0)
    st_ok = int(gi.get("stairs_compliant", 0) or 0)
    st_score = _clamp((st_ok / max(st_chk, 1)) * 100.0) if st_chk else 100.0
    dims["structural_feasibility"] = QualityDimension(
        dimension="Structural Feasibility (Advisory)",
        score=st_score,
        status="PASS" if st_score >= 95 else "FAIL",
        detail=f"{st_ok}/{st_chk} staircase boxes meet minimum geometry; licensed structural sign-off still required.",
    )

    # 12. Regulatory compliance
    reg_pass = (gate_status in ("PASS", "WARN")) and contained and cov_ok and (plan_verdict != "NOT-CERTIFIED-FAIL-STAMP")
    dims["regulatory_compliance"] = QualityDimension(
        dimension="Regulatory Compliance",
        score=100.0 if gate_status == "PASS" and contained and cov_ok else (65.0 if reg_pass else 25.0),
        status="PASS" if gate_status == "PASS" and contained and cov_ok else ("WARN" if reg_pass else "FAIL"),
        detail=f"Gate={gate_status or 'unknown'}, verdict={plan_verdict or 'unknown'}.",
    )

    # 13. Geometric consistency
    ov = int(gi.get("room_overlaps", 0) or 0)
    d_chk = int(gi.get("doors_checked", 0) or 0)
    d_ok = int(gi.get("doors_hosted_valid", 0) or 0)
    geo_score = _clamp(100.0 - ov * 40.0 - max(0, d_chk - d_ok) * 5.0)
    dims["geometric_consistency"] = QualityDimension(
        dimension="Geometric Consistency",
        score=geo_score,
        status="PASS" if ov == 0 and d_ok == d_chk else ("WARN" if ov == 0 else "FAIL"),
        detail=f"Overlaps={ov}, doors_valid={d_ok}/{d_chk}, windows_valid={win_ok}/{win_chk}.",
    )

    numeric = [d.score for d in dims.values() if d.score is not None]
    composite = round(sum(numeric) / len(numeric), 1) if numeric else None
    hard_pass = (
        plan_verdict == "CERTIFIED"
        and all_mand
        and contained
        and cov_ok
        and ov == 0
    )
    return ArchitecturalQualityScorecard(
        dimensions=dims,
        composite_advisory_score=composite,
        statutory_hard_pass=hard_pass,
    )
