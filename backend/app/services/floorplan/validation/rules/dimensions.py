"""Category A: Room Dimension & Proportion Validation Rules."""
from __future__ import annotations

from typing import List, Optional

from app.schemas.design_validation import RoomDimensionRequirement, ValidationFinding
from app.services.floorplan.ontology import ONTOLOGY
from app.services.floorplan.validation.context import NormalizedRoom, ValidationContext
from app.services.floorplan.validation.registry import (
    ValidationRuleSpec,
    apply_strictness_severity,
    make_finding_id,
)

_ASPECT_EXEMPT_IDS = frozenset({"commercial_suite", "storage_bay", "dock_bay", "dispatch", "spine_corridor", "admin_catwalk", "viewing_catwalk"})
_CIRC_OR_OUTDOOR_ZONES = frozenset({"circulation", "terrace", "industrial_bay"})


def _requirement_for(room: NormalizedRoom, ctx: ValidationContext) -> Optional[RoomDimensionRequirement]:
    if room.space_type_id and room.space_type_id in ctx.config.room_requirements:
        return ctx.config.room_requirements[room.space_type_id]
    if room.spec and room.spec.id in ctx.config.room_requirements:
        return ctx.config.room_requirements[room.spec.id]
    return None


def _rule_min_area(ctx: ValidationContext) -> List[ValidationFinding]:
    findings: List[ValidationFinding] = []
    checked = 0
    for fl in ctx.floors:
        for room in fl.rooms:
            if room.zone_category == "terrace" or room.is_vertical_core:
                continue
            req = _requirement_for(room, ctx)
            if req is None:
                continue
            area_rule = ONTOLOGY.floor_area_rule(room.space_type_id or room.room_id, ctx.building_typology, fl.floor_index, room.zone_category)
            if not area_rule.get("area_applies", True):
                continue
            checked += 1
            measured_area = room.clear_area_sqm if room.clear_area_sqm is not None else room.area_sqm
            if measured_area + 0.05 < req.min_area_sqm:
                # Significant shortfall (>15%) is ERROR; tight shortfall is WARNING (strict escalates to ERROR)
                ratio = measured_area / max(req.min_area_sqm, 0.01)
                base_sev = "ERROR" if ratio < 0.85 else "WARNING"
                sev = apply_strictness_severity(base_sev, ctx.config.strictness_profile)
                basis_label = "clear area" if room.clear_area_sqm is not None else "gross area"
                findings.append(
                    ValidationFinding(
                        finding_id=make_finding_id("DIM-AREA-MIN", fl.floor_index, [room.room_id], f"{measured_area:.2f}"),
                        rule_id="DIM-AREA-MIN",
                        category="room_dimensions",
                        severity=sev,
                        title=f"{room.room_name} below minimum area",
                        explanation=(
                            f"{room.room_name} ({room.room_id}) on Level F{fl.floor_index} measures "
                            f"{measured_area:.2f} m² ({basis_label}), below the configured minimum of "
                            f"{req.min_area_sqm:.2f} m²."
                        ),
                        why_it_matters="Undersized rooms restrict practical furniture placement, circulation, and usability for the intended occupancy.",
                        affected_elements=[room.to_element()],
                        floor_index=fl.floor_index,
                        measured_value=f"{measured_area:.2f} m² ({basis_label})",
                        expected_requirement=f">= {req.min_area_sqm:.2f} m²",
                        suggested_action="Expand this space by shifting an adjacent partition, trimming secondary buffers, or adding a storey.",
                        verification_basis="configured_requirement",
                        confidence_status="configured_baseline",
                        source_citation=req.citation,
                    )
                )
    if checked > 0 and not findings:
        findings.append(
            ValidationFinding(
                finding_id=make_finding_id("DIM-AREA-MIN", None, ["all_rooms"], str(checked)),
                rule_id="DIM-AREA-MIN",
                category="room_dimensions",
                severity="PASS",
                title="Room areas meet configured minimums",
                explanation=f"All {checked} applicable room(s) satisfy their configured minimum area thresholds.",
                measured_value=f"{checked}/{checked} rooms",
                expected_requirement=">= configured min_area_sqm",
                verification_basis="configured_requirement",
                confidence_status="configured_baseline",
                source_citation=ctx.config.standard_source,
            )
        )
    return findings


def _rule_min_width(ctx: ValidationContext) -> List[ValidationFinding]:
    findings: List[ValidationFinding] = []
    checked = 0
    for fl in ctx.floors:
        for room in fl.rooms:
            if room.zone_category == "terrace" or room.is_vertical_core:
                continue
            req = _requirement_for(room, ctx)
            if req is None:
                continue
            # Upper-floor landings are checked under corridor width in circulation rules
            area_rule = ONTOLOGY.floor_area_rule(room.space_type_id or room.room_id, ctx.building_typology, fl.floor_index, room.zone_category)
            if not area_rule.get("area_applies", True) and room.zone_category == "circulation":
                continue
            checked += 1
            if room.clear_width_m is not None and room.clear_depth_m is not None:
                short = min(room.clear_width_m, room.clear_depth_m)
                basis = "clear width"
            else:
                short = room.short_side_m
                basis = "gross width"
            if short + 0.03 < req.min_width_m:
                base_sev = "ERROR" if short < req.min_width_m * 0.85 else "WARNING"
                sev = apply_strictness_severity(base_sev, ctx.config.strictness_profile)
                findings.append(
                    ValidationFinding(
                        finding_id=make_finding_id("DIM-WIDTH-MIN", fl.floor_index, [room.room_id], f"{short:.2f}"),
                        rule_id="DIM-WIDTH-MIN",
                        category="room_dimensions",
                        severity=sev,
                        title=f"{room.room_name} narrower than minimum width",
                        explanation=(
                            f"{room.room_name} ({room.room_id}) on Level F{fl.floor_index} has a shortest side of "
                            f"{short:.2f} m ({basis}), below the configured minimum width of {req.min_width_m:.2f} m."
                        ),
                        why_it_matters="Narrow rooms impede furniture layouts, appliance clearances, and comfortable movement.",
                        affected_elements=[room.to_element()],
                        floor_index=fl.floor_index,
                        measured_value=f"{short:.2f} m ({basis})",
                        expected_requirement=f">= {req.min_width_m:.2f} m",
                        suggested_action=f"Increase the narrow dimension of {room.room_name} to at least {req.min_width_m:.2f} m or rotate the room band orientation.",
                        verification_basis="configured_requirement",
                        confidence_status="configured_baseline",
                        source_citation=req.citation,
                    )
                )
    if checked > 0 and not findings:
        findings.append(
            ValidationFinding(
                finding_id=make_finding_id("DIM-WIDTH-MIN", None, ["all_rooms"], str(checked)),
                rule_id="DIM-WIDTH-MIN",
                category="room_dimensions",
                severity="PASS",
                title="Room widths meet configured minimums",
                explanation=f"All {checked} applicable room(s) satisfy their configured minimum linear width.",
                measured_value=f"{checked}/{checked} rooms",
                expected_requirement=">= configured min_width_m",
                verification_basis="configured_requirement",
                confidence_status="configured_baseline",
                source_citation=ctx.config.standard_source,
            )
        )
    return findings


def _rule_aspect_ratio(ctx: ValidationContext) -> List[ValidationFinding]:
    findings: List[ValidationFinding] = []
    checked = 0
    for fl in ctx.floors:
        for room in fl.rooms:
            if room.zone_category in _CIRC_OR_OUTDOOR_ZONES or room.is_vertical_core:
                continue
            sid = (room.space_type_id or "").lower()
            if sid in _ASPECT_EXEMPT_IDS:
                continue
            req = _requirement_for(room, ctx)
            if req is None or room.short_side_m <= 0.05:
                continue
            checked += 1
            ar = room.aspect_ratio
            if ar > req.max_aspect_ratio + 0.03:
                sev = apply_strictness_severity("WARNING", ctx.config.strictness_profile)
                findings.append(
                    ValidationFinding(
                        finding_id=make_finding_id("DIM-ASPECT-RATIO", fl.floor_index, [room.room_id], f"{ar:.2f}"),
                        rule_id="DIM-ASPECT-RATIO",
                        category="room_dimensions",
                        severity=sev,
                        title=f"Elongated proportion in {room.room_name}",
                        explanation=(
                            f"{room.room_name} ({room.room_id}) measures {room.width_m:.2f} × {room.depth_m:.2f} m "
                            f"(aspect ratio 1:{ar:.2f}), exceeding the configured limit of 1:{req.max_aspect_ratio:.2f}."
                        ),
                        why_it_matters="Overly elongated spaces create dead corners, awkward furnishing zones, and uneven daylight penetration.",
                        affected_elements=[room.to_element()],
                        floor_index=fl.floor_index,
                        measured_value=f"1:{ar:.2f} ({room.width_m:.2f}×{room.depth_m:.2f} m)",
                        expected_requirement=f"<= 1:{req.max_aspect_ratio:.2f}",
                        suggested_action="Rebalance width and depth by shifting dividing partitions or widening the structural band.",
                        verification_basis="best_practice",
                        confidence_status="configured_baseline",
                        source_citation=req.citation,
                    )
                )
    if checked > 0 and not findings:
        findings.append(
            ValidationFinding(
                finding_id=make_finding_id("DIM-ASPECT-RATIO", None, ["all_rooms"], str(checked)),
                rule_id="DIM-ASPECT-RATIO",
                category="room_dimensions",
                severity="PASS",
                title="Room proportions within aspect limits",
                explanation=f"All {checked} proportion-governed room(s) fall within configured aspect-ratio bounds.",
                measured_value=f"{checked}/{checked} rooms",
                expected_requirement="<= max_aspect_ratio",
                verification_basis="best_practice",
                confidence_status="configured_baseline",
                source_citation=ctx.config.standard_source,
            )
        )
    return findings


def _rule_area_ceiling_and_wet_sizing(ctx: ValidationContext) -> List[ValidationFinding]:
    findings: List[ValidationFinding] = []
    is_residential = ctx.building_typology in ("T1_SINGLE_FAMILY", "T2_FAMILY_APARTMENT")
    checked = 0
    for fl in ctx.floors:
        for room in fl.rooms:
            if room.zone_category in ("terrace", "industrial_bay") or room.is_vertical_core:
                continue
            req = _requirement_for(room, ctx)
            checked += 1
            if is_residential and room.is_sanitary and room.area_sqm > ctx.config.residential_bath_max_area_sqm + 0.05:
                findings.append(
                    ValidationFinding(
                        finding_id=make_finding_id("DIM-WET-OVERSIZE", fl.floor_index, [room.room_id], f"{room.area_sqm:.2f}"),
                        rule_id="DIM-WET-OVERSIZE",
                        category="room_dimensions",
                        severity="INFO",
                        title=f"Oversized residential bathroom: {room.room_name}",
                        explanation=(
                            f"{room.room_name} ({room.room_id}) allocates {room.area_sqm:.2f} m², above the "
                            f"fixture-driven residential guideline of {ctx.config.residential_bath_max_area_sqm:.2f} m²."
                        ),
                        why_it_matters="Excess bathroom area often consumes frontage or space needed by adjacent habitable rooms.",
                        affected_elements=[room.to_element()],
                        floor_index=fl.floor_index,
                        measured_value=f"{room.area_sqm:.2f} m²",
                        expected_requirement=f"<= {ctx.config.residential_bath_max_area_sqm:.2f} m² (planning guideline)",
                        suggested_action="Carve excess depth into a linen/utility closet or reallocate area to an adjacent bedroom or living space.",
                        verification_basis="best_practice",
                        confidence_status="heuristic_advisory",
                        source_citation="BuildWise fixture-driven residential wet-core guideline (non-statutory)",
                    )
                )
            elif req and req.area_ceiling_sqm and room.area_sqm > req.area_ceiling_sqm + 0.1:
                findings.append(
                    ValidationFinding(
                        finding_id=make_finding_id("DIM-AREA-CEILING", fl.floor_index, [room.room_id], f"{room.area_sqm:.2f}"),
                        rule_id="DIM-AREA-CEILING",
                        category="room_dimensions",
                        severity="INFO",
                        title=f"{room.room_name} exceeds planning ceiling",
                        explanation=(
                            f"{room.room_name} ({room.room_id}) measures {room.area_sqm:.2f} m² against a "
                            f"planning ceiling of {req.area_ceiling_sqm:.2f} m²."
                        ),
                        why_it_matters="Oversized rooms reduce land-use efficiency and increase structural span and HVAC loads.",
                        affected_elements=[room.to_element()],
                        floor_index=fl.floor_index,
                        measured_value=f"{room.area_sqm:.2f} m²",
                        expected_requirement=f"<= {req.area_ceiling_sqm:.2f} m² (planning ceiling)",
                        suggested_action="Consider subdividing the space or assigning surplus area to storage, wardrobe, or an ancillary room.",
                        verification_basis="best_practice",
                        confidence_status="heuristic_advisory",
                        source_citation=req.citation,
                    )
                )
    if checked > 0 and not findings:
        findings.append(
            ValidationFinding(
                finding_id=make_finding_id("DIM-AREA-CEILING", None, ["all_rooms"], str(checked)),
                rule_id="DIM-AREA-CEILING",
                category="room_dimensions",
                severity="PASS",
                title="No oversized room allocations flagged",
                explanation=f"All {checked} evaluated room(s) stay within configured planning area ceilings.",
                measured_value=f"{checked}/{checked} rooms",
                verification_basis="best_practice",
                confidence_status="heuristic_advisory",
            )
        )
    return findings


DIMENSION_RULES: List[ValidationRuleSpec] = [
    ValidationRuleSpec("DIM-AREA-MIN", "room_dimensions", "Minimum room area", _rule_min_area),
    ValidationRuleSpec("DIM-WIDTH-MIN", "room_dimensions", "Minimum room width", _rule_min_width),
    ValidationRuleSpec("DIM-ASPECT-RATIO", "room_dimensions", "Room proportion / aspect ratio", _rule_aspect_ratio),
    ValidationRuleSpec("DIM-AREA-CEILING", "room_dimensions", "Planning ceiling & wet-core sizing", _rule_area_ceiling_and_wet_sizing),
]
