"""Centralized area calculation & target-area reconciliation service.

Guarantees that BuildWise never confuses:
- plot area vs buildable area vs coverage ceiling vs ground footprint
- requested target area vs generated built-up area vs net usable/carpet area
- circulation/core vs balcony/utility vs unallocated surplus
- double-counting across storeys or shared cores

All constants use the canonical SI conversion 1 sq ft = 0.09290304 m².
"""
from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional, Sequence

from pydantic import BaseModel, Field

SQFT_TO_SQM = 0.09290304
SQM_TO_SQFT = 1.0 / SQFT_TO_SQM
DEFAULT_AREA_TOLERANCE_PCT = 10.0

_BALCONY_UTILITY_TOKENS = ("balcony", "utility", "dry_balcony", "terrace", "verandah", "deck", "wash")
_CIRC_CORE_TOKENS = ("core", "stair", "lift", "elevator", "lobby", "corridor", "passage", "foyer", "link_")


class AreaMismatchAlternative(BaseModel):
    """Specific, actionable resolution when target area and programme disagree."""

    option_id: str
    title: str
    explanation: str
    suggested_value: Optional[str] = None
    requires_client_approval: bool = True


class FloorAreaBreakdown(BaseModel):
    """Single-storey area balance without double-counting."""

    floor_index: int
    floor_name: str = ""
    floorplate_area_sqm: float = 0.0
    built_up_area_sqm: float = 0.0
    net_usable_carpet_sqm: float = 0.0
    circulation_core_sqm: float = 0.0
    balcony_utility_sqm: float = 0.0
    allocated_room_area_sqm: float = 0.0
    unallocated_surplus_sqm: float = 0.0
    included_in_total: bool = True


class AreaReconciliationReport(BaseModel):
    """Authoritative area reconciliation comparing client target against generated geometry."""

    basis: str = "gross_built_up_area_sum_of_floorplates"
    tolerance_pct: float = DEFAULT_AREA_TOLERANCE_PCT

    # Site & regulatory bounds
    plot_area_sqm: float = 0.0
    buildable_area_sqm: float = 0.0
    ground_coverage_limit_pct: float = 0.0
    coverage_limit_area_sqm: float = 0.0
    ground_footprint_sqm: float = 0.0
    ground_coverage_actual_pct: float = 0.0
    far_actual: float = 0.0
    far_limit: float = 2.5

    # Requested target
    requested_total_area_sqft: Optional[float] = None
    requested_total_area_sqm: Optional[float] = None
    requested_per_floor_sqm: Optional[float] = None
    requested_per_floor_sqft: Optional[float] = None
    floors: int = 1

    # Generated actuals
    generated_total_built_up_sqm: float = 0.0
    generated_total_built_up_sqft: float = 0.0
    generated_avg_per_floor_sqm: float = 0.0
    generated_net_usable_sqm: float = 0.0
    generated_circulation_core_sqm: float = 0.0
    generated_balcony_utility_sqm: float = 0.0
    generated_unallocated_surplus_sqm: float = 0.0
    program_needed_per_floor_sqm: float = 0.0

    # Reconciliation & invariants
    variance_sqm: Optional[float] = None
    variance_sqft: Optional[float] = None
    variance_pct: Optional[float] = None
    within_tolerance: Optional[bool] = None
    sum_matches_total: bool = True
    no_double_counting: bool = True
    status: Literal[
        "MATCHED",
        "OVER_TARGET",
        "UNDER_TARGET",
        "NO_TARGET_SPECIFIED",
        "INFEASIBLE_TARGET",
    ] = "NO_TARGET_SPECIFIED"
    discrepancy_cause: Optional[str] = None
    floor_breakdown: List[FloorAreaBreakdown] = Field(default_factory=list)
    alternatives: List[AreaMismatchAlternative] = Field(default_factory=list)


def _is_circ_or_core(room: Any) -> bool:
    zc = str(getattr(room, "zone_category", "") or "").lower()
    rid = str(getattr(room, "room_id", "") or "").lower()
    sid = str(getattr(room, "space_type_id", "") or "").lower()
    return zc == "circulation" or any(t in rid or t in sid for t in _CIRC_CORE_TOKENS)


def _is_balcony_or_utility(room: Any) -> bool:
    rid = str(getattr(room, "room_id", "") or "").lower()
    sid = str(getattr(room, "space_type_id", "") or "").lower()
    zc = str(getattr(room, "zone_category", "") or "").lower()
    return zc == "terrace" or any(t in rid or t in sid for t in _BALCONY_UTILITY_TOKENS)


def reconcile_areas(
    *,
    plot_area_sqm: float,
    ground_coverage_ratio: float,
    floors: Sequence[Any],
    requested_total_area_sqft: Optional[float] = None,
    buildable_area_sqm: float = 0.0,
    ground_footprint_sqm: float = 0.0,
    program_needed_per_floor_sqm: float = 0.0,
    far_limit: float = 2.5,
    typology: str = "T1_SINGLE_FAMILY",
    units_per_floor: Optional[int] = None,
    tolerance_pct: float = DEFAULT_AREA_TOLERANCE_PCT,
) -> AreaReconciliationReport:
    """Reconcile site limits, requested target area, and placed floor geometry."""
    n_floors = max(len(floors), 1)
    cov_ratio = max(0.05, min(1.0, float(ground_coverage_ratio or 0.60)))
    cov_limit_area = round(float(plot_area_sqm) * cov_ratio, 2)

    breakdown: List[FloorAreaBreakdown] = []
    seen_room_keys: set[tuple[int, str]] = set()
    no_double_counting = True

    total_built = 0.0
    total_usable = 0.0
    total_circ = 0.0
    total_balc = 0.0
    total_surplus = 0.0

    for fl in floors:
        fi = int(getattr(fl, "floor_index", 0) or 0)
        fname = str(getattr(fl, "floor_name", f"Level {fi}") or f"Level {fi}")
        env = getattr(fl, "envelope", None) or {}
        plate_area = float(env.get("area_sqm") or getattr(fl, "built_up_area_sqm", 0.0) or 0.0)
        built_area = float(getattr(fl, "built_up_area_sqm", 0.0) or plate_area)

        usable = 0.0
        circ = 0.0
        balc = 0.0
        alloc = 0.0
        for r in (getattr(fl, "rooms", None) or []):
            rid = str(getattr(r, "room_id", "") or "")
            key = (fi, rid)
            if rid and key in seen_room_keys:
                no_double_counting = False
                continue
            if rid:
                seen_room_keys.add(key)
            area = max(0.0, float(getattr(r, "area_sqm", 0.0) or 0.0))
            if _is_balcony_or_utility(r):
                balc += area
            elif _is_circ_or_core(r):
                circ += area
            else:
                usable += area
            alloc += area

        # Surplus inside envelope (wall thickness + unallocated void)
        surplus = max(0.0, plate_area - alloc)
        breakdown.append(
            FloorAreaBreakdown(
                floor_index=fi,
                floor_name=fname,
                floorplate_area_sqm=round(plate_area, 2),
                built_up_area_sqm=round(built_area, 2),
                net_usable_carpet_sqm=round(usable, 2),
                circulation_core_sqm=round(circ, 2),
                balcony_utility_sqm=round(balc, 2),
                allocated_room_area_sqm=round(alloc, 2),
                unallocated_surplus_sqm=round(surplus, 2),
                included_in_total=True,
            )
        )
        total_built += built_area
        total_usable += usable
        total_circ += circ
        total_balc += balc
        total_surplus += surplus

    sum_floors = round(sum(b.built_up_area_sqm for b in breakdown if b.included_in_total), 2)
    total_built = round(total_built, 2)
    total_built_sqft = round(total_built * SQM_TO_SQFT, 1)
    avg_per_floor = round(total_built / n_floors, 2) if n_floors else 0.0
    sum_matches = abs(sum_floors - total_built) <= 0.05

    fp_area = round(
        float(ground_footprint_sqm)
        if ground_footprint_sqm > 0
        else (breakdown[0].floorplate_area_sqm if breakdown else 0.0),
        2,
    )
    cov_actual_pct = round((fp_area / plot_area_sqm) * 100.0, 1) if plot_area_sqm > 0 else 0.0
    far_actual = round(total_built / plot_area_sqm, 2) if plot_area_sqm > 0 else 0.0

    req_sqft: Optional[float] = (
        round(float(requested_total_area_sqft), 1)
        if requested_total_area_sqft and float(requested_total_area_sqft) > 0
        else None
    )
    req_sqm: Optional[float] = round(req_sqft * SQFT_TO_SQM, 2) if req_sqft else None
    req_per_floor_sqm: Optional[float] = round(req_sqm / n_floors, 2) if req_sqm else None
    req_per_floor_sqft: Optional[float] = round(req_sqft / n_floors, 1) if req_sqft else None

    variance_sqm: Optional[float] = None
    variance_sqft: Optional[float] = None
    variance_pct: Optional[float] = None
    within_tol: Optional[bool] = None
    status: Literal[
        "MATCHED",
        "OVER_TARGET",
        "UNDER_TARGET",
        "NO_TARGET_SPECIFIED",
        "INFEASIBLE_TARGET",
    ] = "NO_TARGET_SPECIFIED"
    discrepancy_cause: Optional[str] = None
    alternatives: List[AreaMismatchAlternative] = []

    if req_sqm is not None and req_sqft is not None and req_per_floor_sqm is not None:
        variance_sqm = round(total_built - req_sqm, 2)
        variance_sqft = round(total_built_sqft - req_sqft, 1)
        variance_pct = round((variance_sqm / max(req_sqm, 0.01)) * 100.0, 1)
        within_tol = abs(variance_pct) <= float(tolerance_pct)

        if within_tol:
            status = "MATCHED"
        elif (
            program_needed_per_floor_sqm > 0.0
            and req_per_floor_sqm + 1.0 < program_needed_per_floor_sqm
            and total_built > req_sqm
        ):
            status = "INFEASIBLE_TARGET"
            discrepancy_cause = (
                f"Client requested {req_sqft:,.0f} sq ft ({req_sqm:.1f} m²) across {n_floors} floor(s) "
                f"= {req_per_floor_sqm:.1f} m²/floor ({req_per_floor_sqft:,.0f} sq ft/floor), "
                f"but the selected {typology} programme needs at least {program_needed_per_floor_sqm:.1f} m²/floor "
                f"({program_needed_per_floor_sqm * n_floors * SQM_TO_SQFT:,.0f} sq ft total). "
                f"The engine generated {total_built:.1f} m² ({total_built_sqft:,.0f} sq ft), "
                f"{variance_pct:+.1f}% vs requested target."
            )
            alternatives.append(
                AreaMismatchAlternative(
                    option_id="increase_target_area",
                    title=f"Increase target area to ~{total_built_sqft:,.0f} sq ft",
                    explanation=(
                        f"Align target built-up area with the minimum area required to house the "
                        f"requested {n_floors}-storey {typology} programme ({program_needed_per_floor_sqm:.1f} m²/floor)."
                    ),
                    suggested_value=f"{round(total_built_sqft / 50.0) * 50:,.0f} sq ft",
                )
            )
            if "T2" in typology.upper() and (units_per_floor or 2) >= 2:
                alternatives.append(
                    AreaMismatchAlternative(
                        option_id="reduce_units_per_floor",
                        title="Switch to 1 unit per floor (or T1 single-family)",
                        explanation=(
                            "Two full apartment units plus shared stair, lift, and lobby cannot legally fit "
                            f"inside {req_per_floor_sqm:.1f} m² per floor."
                        ),
                        suggested_value="units_per_floor=1 or typology=T1_SINGLE_FAMILY",
                    )
                )
            if n_floors > 2:
                est_floors = max(1, int(round(req_sqm / max(program_needed_per_floor_sqm, 35.0))))
                alternatives.append(
                    AreaMismatchAlternative(
                        option_id="adjust_storeys",
                        title=f"Build ~{est_floors} storey(s) at full plate instead of {n_floors}",
                        explanation=(
                            f"Concentrating {req_sqft:,.0f} sq ft ({req_sqm:.1f} m²) on fewer levels keeps "
                            "individual floorplates large enough for habitable statutory room minima."
                        ),
                        suggested_value=f"floors={est_floors}",
                    )
                )
            alternatives.append(
                AreaMismatchAlternative(
                    option_id="revise_programme",
                    title="Reduce optional spaces (study, extra balconies, second bath)",
                    explanation="Trim non-essential spaces before regenerating to move closer to the requested area budget.",
                    suggested_value="Keep essential living, kitchen, bath, bedrooms only",
                )
            )
        elif variance_sqm > 0:
            status = "OVER_TARGET"
            discrepancy_cause = (
                f"Generated built-up area {total_built:.1f} m² ({total_built_sqft:,.0f} sq ft) exceeds "
                f"requested target {req_sqm:.1f} m² ({req_sqft:,.0f} sq ft) by {variance_pct:+.1f}% "
                f"(tolerance ±{tolerance_pct:.0f}%)."
            )
            alternatives.append(
                AreaMismatchAlternative(
                    option_id="enable_program_aware_footprint",
                    title="Tighten floorplate to match target area",
                    explanation=(
                        f"Cap floorplate at ~{req_per_floor_sqm:.1f} m²/floor (coverage "
                        f"~{min(100.0, (req_per_floor_sqm / max(plot_area_sqm, 1.0)) * 100.0):.0f}%) "
                        "if statutory room minima remain satisfied."
                    ),
                    suggested_value=f"{req_per_floor_sqm:.1f} m²/floor",
                )
            )
        else:
            status = "UNDER_TARGET"
            discrepancy_cause = (
                f"Generated built-up area {total_built:.1f} m² ({total_built_sqft:,.0f} sq ft) is below "
                f"requested target {req_sqm:.1f} m² ({req_sqft:,.0f} sq ft) by {variance_pct:+.1f}% "
                f"(tolerance ±{tolerance_pct:.0f}%), constrained by setbacks, coverage, or storey cap."
            )
            alternatives.append(
                AreaMismatchAlternative(
                    option_id="adjust_coverage_or_floors",
                    title="Increase ground coverage or storeys (within bylaws)",
                    explanation=(
                        f"Current coverage ceiling is {cov_limit_area:.1f} m²/floor "
                        f"({cov_ratio * 100:.0f}% of {plot_area_sqm:.1f} m² plot)."
                    ),
                )
            )

    return AreaReconciliationReport(
        tolerance_pct=float(tolerance_pct),
        plot_area_sqm=round(float(plot_area_sqm), 2),
        buildable_area_sqm=round(float(buildable_area_sqm), 2),
        ground_coverage_limit_pct=round(cov_ratio * 100.0, 1),
        coverage_limit_area_sqm=cov_limit_area,
        ground_footprint_sqm=fp_area,
        ground_coverage_actual_pct=cov_actual_pct,
        far_actual=far_actual,
        far_limit=round(float(far_limit), 2),
        requested_total_area_sqft=req_sqft,
        requested_total_area_sqm=req_sqm,
        requested_per_floor_sqm=req_per_floor_sqm,
        requested_per_floor_sqft=req_per_floor_sqft,
        floors=n_floors,
        generated_total_built_up_sqm=total_built,
        generated_total_built_up_sqft=total_built_sqft,
        generated_avg_per_floor_sqm=avg_per_floor,
        generated_net_usable_sqm=round(total_usable, 2),
        generated_circulation_core_sqm=round(total_circ, 2),
        generated_balcony_utility_sqm=round(total_balc, 2),
        generated_unallocated_surplus_sqm=round(total_surplus, 2),
        program_needed_per_floor_sqm=round(float(program_needed_per_floor_sqm), 2),
        variance_sqm=variance_sqm,
        variance_sqft=variance_sqft,
        variance_pct=variance_pct,
        within_tolerance=within_tol,
        sum_matches_total=sum_matches,
        no_double_counting=no_double_counting,
        status=status,
        discrepancy_cause=discrepancy_cause,
        floor_breakdown=breakdown,
        alternatives=alternatives,
    )
