"""Pre-solve architectural programme feasibility gate.

Evaluates whether a requested programme can fit inside the permitted site
envelope, coverage ceiling, FAR limit, storey cap, and requested target area
BEFORE the geometry solver slices any floorplate.

Nothing here invents geometry or relaxes mandatory client constraints.
"""
from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional, Sequence

from pydantic import BaseModel, Field

from app.services.floorplan.area_reconciliation import SQFT_TO_SQM, SQM_TO_SQFT
from app.services.floorplan.ontology import ONTOLOGY

WALL_ALLOWANCE_RATIO = 0.08
SERVICE_ALLOWANCE_RATIO = 0.05
DEFAULT_CIRCULATION_RATIO = 0.14


class FeasibilityAlternative(BaseModel):
    option_id: str
    title: str
    rationale: str
    proposed_change: str
    requires_authorization: bool = True


class FeasibilityReport(BaseModel):
    """Pre-solve feasibility verdict and itemized area budget."""

    status: Literal[
        "FEASIBLE",
        "TIGHT",
        "INFEASIBLE_PROGRAMME",
        "INFEASIBLE_TARGET_AREA",
        "CONFLICT",
    ]
    can_generate_as_requested: bool
    typology: str
    floors_requested: int
    floors_permitted_max: int
    units_per_floor: Optional[int] = None

    # Itemized per-floor programme demand (m²)
    required_room_area_sqm: float = 0.0
    estimated_core_area_sqm: float = 0.0
    estimated_circulation_sqm: float = 0.0
    estimated_wall_allowance_sqm: float = 0.0
    estimated_service_allowance_sqm: float = 0.0
    total_required_per_floor_sqm: float = 0.0

    # Available envelope bounds (m²)
    plot_area_sqm: float = 0.0
    buildable_area_sqm: float = 0.0
    coverage_ceiling_sqm: float = 0.0
    available_per_floor_sqm: float = 0.0
    permitted_total_built_up_sqm: float = 0.0
    requested_target_total_sqft: Optional[float] = None
    requested_target_per_floor_sqm: Optional[float] = None

    # Shortfalls & explanations
    additional_area_needed_per_floor_sqm: float = 0.0
    additional_total_area_needed_sqm: float = 0.0
    responsible_constraints: List[str] = Field(default_factory=list)
    alternatives: List[FeasibilityAlternative] = Field(default_factory=list)
    summary: str = ""


def _estimate_core_area_sqm(typology: str, floors: int) -> float:
    t = typology.upper()
    if "T2" in t or "T3" in t:
        # Shared dogleg stair (~9.5 m²) + stretcher lift (~3.24 m²) + lobby (~6.0 m²)
        return 18.74 if floors > 1 else 6.0
    if "T4" in t:
        return 12.0 if floors > 1 else 0.0
    # T1 single-family
    return 7.5 if floors > 1 else 0.0


def _estimate_room_area_sqm(
    typology: str,
    required_rooms: Sequence[str],
    units_per_floor: Optional[int],
) -> float:
    t = typology.upper()
    if "T2" in t:
        units = max(1, int(units_per_floor or 2))
        cat = ONTOLOGY.get_program_catalog("T2_FAMILY_APARTMENT")
        if cat and cat.unit:
            per_unit = sum(
                float(ONTOLOGY.get_space(sid).min_area_sqm)
                for sid in cat.unit.room_ids
                if ONTOLOGY.get_space(sid) is not None
            )
        else:
            per_unit = 38.0
        # Account for extra client-requested spaces beyond single-bed baseline
        extra = 0.0
        req_lc = {str(r).lower() for r in required_rooms}
        if any("bed_2" in r or "2" in r and "bed" in r for r in req_lc):
            extra += 10.5
        if any("bath_2" in r for r in req_lc):
            extra += 3.0
        if any("dining" in r for r in req_lc):
            extra += 6.0
        return round((per_unit + extra) * units, 2)

    if required_rooms:
        total = 0.0
        for tok in required_rooms:
            sid = ONTOLOGY.resolve_space_id(str(tok), typology)
            spec = ONTOLOGY.get_space(sid) if sid else None
            total += float(spec.min_area_sqm) if spec else 6.0
        return round(total, 2)

    cat = ONTOLOGY.get_program_catalog(typology)
    if cat and cat.required_spaces:
        return round(
            sum(
                float(ONTOLOGY.get_space(sid).min_area_sqm)
                for sid in cat.required_spaces
                if ONTOLOGY.get_space(sid) is not None
            ),
            2,
        )
    return 65.0


def evaluate_pre_solve_feasibility(
    *,
    typology: str,
    floors: int,
    max_storeys_allowed: int,
    plot_area_sqm: float,
    buildable_area_sqm: float,
    ground_coverage_ratio: float,
    far_limit: float = 2.5,
    requested_total_area_sqft: Optional[float] = None,
    required_rooms: Sequence[str] = (),
    units_per_floor: Optional[int] = None,
    conflict_count: int = 0,
    program_needed_per_floor_override: Optional[float] = None,
) -> FeasibilityReport:
    """Compute itemized pre-solve programme feasibility before drawing geometry."""
    cov_ceiling = round(float(plot_area_sqm) * max(0.05, min(1.0, float(ground_coverage_ratio or 0.60))), 2)
    eff_buildable = float(buildable_area_sqm) if buildable_area_sqm > 0 else cov_ceiling
    avail_per_floor = round(min(eff_buildable, cov_ceiling), 2)
    permitted_total = round(min(avail_per_floor * max(floors, 1), float(plot_area_sqm) * float(far_limit or 2.5)), 2)

    room_area = _estimate_room_area_sqm(typology, required_rooms, units_per_floor)
    core_area = _estimate_core_area_sqm(typology, floors)
    circ_area = round(max(6.0, room_area * DEFAULT_CIRCULATION_RATIO), 2)
    wall_area = round((room_area + core_area) * WALL_ALLOWANCE_RATIO, 2)
    service_area = round((room_area + core_area) * SERVICE_ALLOWANCE_RATIO, 2)
    total_req_per_floor = round(room_area + core_area + circ_area + wall_area + service_area, 2)
    if program_needed_per_floor_override and program_needed_per_floor_override > 0:
        # Respect the ontology catalogue baseline when higher for tight checks, while keeping itemized breakdown
        total_req_per_floor = round(max(float(program_needed_per_floor_override), total_req_per_floor * 0.85), 2)

    req_per_floor_target: Optional[float] = None
    if requested_total_area_sqft and float(requested_total_area_sqft) > 0:
        req_per_floor_target = round((float(requested_total_area_sqft) * SQFT_TO_SQM) / max(floors, 1), 2)

    responsible: List[str] = []
    alternatives: List[FeasibilityAlternative] = []
    status: Literal[
        "FEASIBLE",
        "TIGHT",
        "INFEASIBLE_PROGRAMME",
        "INFEASIBLE_TARGET_AREA",
        "CONFLICT",
    ] = "FEASIBLE"
    add_per_floor = 0.0
    add_total = 0.0

    if conflict_count > 0:
        status = "CONFLICT"
        responsible.append(f"{conflict_count} contradictory requirement(s) in client brief")

    if floors > max_storeys_allowed:
        status = "INFEASIBLE_PROGRAMME"
        responsible.append(f"Requested {floors} storeys exceeds typology cap ({max_storeys_allowed})")
        alternatives.append(
            FeasibilityAlternative(
                option_id="reduce_storeys",
                title=f"Cap storeys at {max_storeys_allowed}",
                rationale=f"Typology {typology} supports at most {max_storeys_allowed} storey(s).",
                proposed_change=f"floors={max_storeys_allowed}",
            )
        )

    if req_per_floor_target is not None and req_per_floor_target + 2.0 < total_req_per_floor:
        add_per_floor = round(total_req_per_floor - req_per_floor_target, 2)
        add_total = round(add_per_floor * max(floors, 1), 2)
        status = "INFEASIBLE_TARGET_AREA"
        responsible.append(
            f"Target area ({requested_total_area_sqft:,.0f} sq ft = {req_per_floor_target:.1f} m²/floor) "
            f"cannot hold {typology} minimum programme ({total_req_per_floor:.1f} m²/floor)"
        )
        needed_sqft = round(total_req_per_floor * max(floors, 1) * SQM_TO_SQFT / 50.0) * 50
        alternatives.append(
            FeasibilityAlternative(
                option_id="increase_target_area",
                title=f"Increase target built-up area to ~{needed_sqft:,.0f} sq ft",
                rationale="Preserves requested typology, floor count, and mandatory unit programme.",
                proposed_change=f"built_up_area_sqft={needed_sqft}",
            )
        )
        if "T2" in typology.upper() and (units_per_floor or 2) >= 2:
            alternatives.append(
                FeasibilityAlternative(
                    option_id="single_unit_per_floor",
                    title="Reduce to 1 unit per floor (or T1 single-family)",
                    rationale="Two apartments plus shared stair/lift/lobby cannot legally fit in this per-floor area budget.",
                    proposed_change="units_per_floor=1",
                )
            )
        if floors > 1:
            est_f = max(1, min(max_storeys_allowed, int(round((req_per_floor_target * floors) / max(avail_per_floor, 35.0)))))
            if est_f < floors:
                alternatives.append(
                    FeasibilityAlternative(
                        option_id="fewer_storeys",
                        title=f"Use {est_f} storey(s) instead of {floors}",
                        rationale="Concentrating target area onto fewer levels keeps room widths habitable.",
                        proposed_change=f"floors={est_f}",
                    )
                )

    elif total_req_per_floor > avail_per_floor + 0.5:
        add_per_floor = round(total_req_per_floor - avail_per_floor, 2)
        add_total = round(add_per_floor * max(floors, 1), 2)
        if status == "FEASIBLE":
            status = "INFEASIBLE_PROGRAMME"
        responsible.append(
            f"Minimum programme ({total_req_per_floor:.1f} m²/floor) exceeds envelope ceiling ({avail_per_floor:.1f} m²/floor)"
        )
        alternatives.append(
            FeasibilityAlternative(
                option_id="enlarge_envelope_or_coverage",
                title="Increase ground coverage or use a larger plot",
                rationale=f"Requires +{add_per_floor:.1f} m²/floor beyond current {avail_per_floor:.1f} m² ceiling.",
                proposed_change=f"min_plate_area_sqm={total_req_per_floor:.1f}",
            )
        )
        if floors < max_storeys_allowed:
            alternatives.append(
                FeasibilityAlternative(
                    option_id="add_storey",
                    title=f"Distribute programme across {floors + 1} storey(s)",
                    rationale="Reduces per-floor ground footprint requirement.",
                    proposed_change=f"floors={floors + 1}",
                )
            )
    elif total_req_per_floor > avail_per_floor * 0.90:
        if status == "FEASIBLE":
            status = "TIGHT"
        responsible.append(
            f"Programme consumes {100.0 * total_req_per_floor / max(avail_per_floor, 0.01):.0f}% of available floorplate (>90%)"
        )

    can_gen = status in ("FEASIBLE", "TIGHT")
    if status == "FEASIBLE":
        summary = (
            f"FEASIBLE: {total_req_per_floor:.1f} m²/floor required vs "
            f"{avail_per_floor:.1f} m²/floor available ({permitted_total:.1f} m² max permitted GFA)."
        )
    elif status == "TIGHT":
        summary = (
            f"TIGHT: {total_req_per_floor:.1f} m²/floor required vs "
            f"{avail_per_floor:.1f} m²/floor available — limited room margin for proportion tuning."
        )
    else:
        summary = (
            f"{status}: {'; '.join(responsible)}. "
            + (f"Shortfall: +{add_per_floor:.1f} m²/floor ({add_total:.1f} m² total)." if add_per_floor > 0 else "")
        )

    return FeasibilityReport(
        status=status,
        can_generate_as_requested=can_gen,
        typology=typology,
        floors_requested=floors,
        floors_permitted_max=max_storeys_allowed,
        units_per_floor=units_per_floor,
        required_room_area_sqm=room_area,
        estimated_core_area_sqm=core_area,
        estimated_circulation_sqm=circ_area,
        estimated_wall_allowance_sqm=wall_area,
        estimated_service_allowance_sqm=service_area,
        total_required_per_floor_sqm=total_req_per_floor,
        plot_area_sqm=round(float(plot_area_sqm), 2),
        buildable_area_sqm=round(eff_buildable, 2),
        coverage_ceiling_sqm=cov_ceiling,
        available_per_floor_sqm=avail_per_floor,
        permitted_total_built_up_sqm=permitted_total,
        requested_target_total_sqft=round(float(requested_total_area_sqft), 1) if requested_total_area_sqft else None,
        requested_target_per_floor_sqm=req_per_floor_target,
        additional_area_needed_per_floor_sqm=add_per_floor,
        additional_total_area_needed_sqm=add_total,
        responsible_constraints=responsible,
        alternatives=alternatives,
        summary=summary,
    )
