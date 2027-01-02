"""Category E: Natural Lighting & Ventilation Potential Rules.

IMPORTANT HONESTY CONTRACT:
BuildWise does NOT run daylight-factor (lux) or CFD airflow simulations. Every
finding in this module evaluates ONLY geometric proxies (exterior-wall adjacency,
modeled window presence, and estimated opening-to-floor area ratios using
explicitly disclosed assumed sash heights) and labels conclusions accordingly.
"""
from __future__ import annotations

import re
from typing import Any, List

from app.schemas.design_validation import ValidationFinding
from app.services.floorplan.ventilation import shaft_serves_room
from app.services.floorplan.validation.context import NormalizedRoom, ValidationContext
from app.services.floorplan.validation.registry import (
    ValidationRuleSpec,
    apply_strictness_severity,
    make_finding_id,
)


def _is_kitchen(room: NormalizedRoom) -> bool:
    txt = f"{room.space_type_id or ''} {room.room_name} {room.room_id}".lower()
    return "kitchen" in txt


def _shaft_serves(room_id: str, duct_shafts: List[Any]) -> bool:
    return any(shaft_serves_room(room_id, shaft) for shaft in duct_shafts)


def _rule_external_wall_and_windows(ctx: ValidationContext) -> List[ValidationFinding]:
    findings: List[ValidationFinding] = []
    checked = 0
    for fl in ctx.floors:
        for room in fl.rooms:
            if room.zone_category in ("circulation", "terrace", "industrial_bay") or room.is_vertical_core:
                continue
            sid = (room.space_type_id or "").lower()
            if sid in ("store", "dead_corner_storage", "server_room", "electrical_room", "mep_room"):
                continue
            is_kit = _is_kitchen(room)
            wins = fl.windows_by_room.get(room.room_id, [])
            ext_edges = fl.exterior_edges_by_room.get(room.room_id, [])
            has_shaft = _shaft_serves(room.room_id, ctx.duct_shafts)
            needs_window = (
                (is_kit and ctx.config.require_window_for_kitchen)
                or (room.daylight_required and not room.is_sanitary and ctx.config.require_window_for_habitable)
            )
            if not (room.requires_exterior_wall or needs_window or room.is_wet):
                continue
            checked += 1

            # 1. Room requires exterior wall but sits entirely interior
            if room.requires_exterior_wall and not ext_edges and fl.env_w > 0 and fl.env_d > 0:
                sev = apply_strictness_severity("WARNING", ctx.config.strictness_profile)
                shaft_note = (
                    " A dedicated mechanical exhaust shaft is already linked for ventilation, "
                    "though direct natural daylight is unavailable without an exterior wall or skylight."
                    if has_shaft
                    else " Natural lighting and direct outdoor ventilation potential appear limited unless a skylight or ducted shaft is provided."
                )
                suggested = (
                    "Keep the linked mechanical exhaust shaft verified for airflow rate, or reposition this room to the perimeter if direct daylight/window ventilation is desired."
                    if has_shaft
                    else "Shift this room to the building perimeter or provide verified mechanical exhaust and supplemental lighting."
                )
                findings.append(
                    ValidationFinding(
                        finding_id=make_finding_id("VENT-EXTERIOR-WALL", fl.floor_index, [room.room_id]),
                        rule_id="VENT-EXTERIOR-WALL",
                        category="lighting_ventilation",
                        severity=sev,
                        title=f"No exterior wall detected for {room.room_name}",
                        explanation=(
                            f"{room.room_name} ({room.room_id}) on Level F{fl.floor_index} does not touch the "
                            f"outer building envelope.{shaft_note}"
                        ),
                        why_it_matters="Rooms without an exterior wall cannot receive direct window openings for daylight or passive fresh-air exchange.",
                        affected_elements=[room.to_element()],
                        floor_index=fl.floor_index,
                        measured_value=(
                            "interior-locked (exhaust shaft linked)" if has_shaft else "interior-locked (0 exterior edges)"
                        ),
                        expected_requirement=">= 1 exterior wall edge",
                        suggested_action=suggested,
                        verification_basis="requires_verification",
                        confidence_status="heuristic_advisory",
                        source_citation="Exterior-wall adjacency check (not a daylight/CFD simulation)",
                    )
                )
                continue

            # 2. Kitchen missing external window (mechanical exhaust is not daylight)
            if is_kit and ctx.config.require_window_for_kitchen and not wins:
                sev = apply_strictness_severity("WARNING", ctx.config.strictness_profile)
                findings.append(
                    ValidationFinding(
                        finding_id=make_finding_id("VENT-KITCHEN-PROVISION", fl.floor_index, [room.room_id]),
                        rule_id="VENT-KITCHEN-PROVISION",
                        category="lighting_ventilation",
                        severity=sev,
                        title=f"No external window detected in {room.room_name}",
                        explanation=(
                            f"{room.room_name} ({room.room_id}) on Level F{fl.floor_index} has no modeled exterior "
                            "window. Kitchen ventilation and natural lighting provisions require verification "
                            + ("(a duct shaft is linked, which may support mechanical exhaust but not daylight)." if has_shaft else "(no duct shaft linked either).")
                        ),
                        why_it_matters="Cooking spaces accumulate heat, moisture, and odor and typically require dedicated outdoor ventilation.",
                        affected_elements=[room.to_element()],
                        floor_index=fl.floor_index,
                        measured_value="0 exterior windows" + (" (shaft linked)" if has_shaft else ""),
                        expected_requirement=">= 1 exterior window",
                        suggested_action="Add an operable exterior window or verify dedicated ducted range-hood exhaust and lighting provisions.",
                        verification_basis="requires_verification",
                        confidence_status="requires_professional_review",
                        source_citation="NBC 2016 Part 3 Cl 12.2.3 (verify against local bylaws)",
                    )
                )
            # 3. Habitable room missing exterior window
            elif room.daylight_required and not room.is_sanitary and ctx.config.require_window_for_habitable and not wins:
                findings.append(
                    ValidationFinding(
                        finding_id=make_finding_id("VENT-WINDOW-PRESENCE", fl.floor_index, [room.room_id]),
                        rule_id="VENT-WINDOW-PRESENCE",
                        category="lighting_ventilation",
                        severity=apply_strictness_severity("WARNING", ctx.config.strictness_profile),
                        title=f"No external window detected in {room.room_name}",
                        explanation=(
                            f"{room.room_name} ({room.room_id}) on Level F{fl.floor_index} has no modeled window "
                            "opening. Natural lighting potential appears limited."
                        ),
                        why_it_matters="Habitable spaces generally benefit from daylight and operable natural ventilation openings.",
                        affected_elements=[room.to_element()],
                        floor_index=fl.floor_index,
                        measured_value="0 windows",
                        expected_requirement=">= 1 exterior window",
                        suggested_action="Place an appropriately sized window on an available exterior wall edge.",
                        verification_basis="best_practice",
                        confidence_status="heuristic_advisory",
                        source_citation="Window presence check (not a daylight simulation)",
                    )
                )
            # 4. Sanitary room without window or duct shaft
            elif room.is_sanitary and not wins and not has_shaft:
                findings.append(
                    ValidationFinding(
                        finding_id=make_finding_id("VENT-WINDOW-PRESENCE", fl.floor_index, [room.room_id]),
                        rule_id="VENT-WINDOW-PRESENCE",
                        category="lighting_ventilation",
                        severity="WARNING",
                        title=f"Ventilation provision requires verification: {room.room_name}",
                        explanation=(
                            f"{room.room_name} ({room.room_id}) on Level F{fl.floor_index} has neither a modeled "
                            "exterior ventilator nor a linked exhaust shaft. Mechanical ventilation provision requires verification."
                        ),
                        why_it_matters="Sanitary rooms require outdoor vents or dedicated exhaust risers to control humidity and odors.",
                        affected_elements=[room.to_element()],
                        floor_index=fl.floor_index,
                        measured_value="0 windows, 0 shafts",
                        expected_requirement="exterior ventilator or exhaust shaft",
                        suggested_action="Add a high-sill exterior ventilator or link the room to a dedicated exhaust shaft.",
                        verification_basis="requires_verification",
                        confidence_status="requires_professional_review",
                        source_citation="NBC 2016 Part 3 Cl 12.2.5.1 (verify mechanical sizing)",
                    )
                )

    if checked > 0 and not findings:
        findings.append(
            ValidationFinding(
                finding_id=make_finding_id("VENT-WINDOW-PRESENCE", None, ["openings"], str(checked)),
                rule_id="VENT-WINDOW-PRESENCE",
                category="lighting_ventilation",
                severity="PASS",
                title="External openings or shafts detected for checked rooms",
                explanation=(
                    f"All {checked} applicable room(s) have a modeled exterior opening or linked shaft. "
                    "Note: this does not simulate daylight illuminance or airflow rates."
                ),
                measured_value=f"{checked}/{checked} rooms",
                verification_basis="best_practice",
                confidence_status="heuristic_advisory",
            )
        )
    return findings


def _rule_opening_area_proxy(ctx: ValidationContext) -> List[ValidationFinding]:
    """Compare estimated window opening area (using assumed sash height) against ratio proxy."""
    findings: List[ValidationFinding] = []
    checked = 0
    for fl in ctx.floors:
        for room in fl.rooms:
            wins = fl.windows_by_room.get(room.room_id, [])
            if not wins or room.area_sqm <= 0.1:
                continue
            checked += 1
            is_san = room.is_sanitary
            sash_h = ctx.config.assumed_sanitary_window_height_m if is_san else ctx.config.assumed_habitable_window_height_m
            ratio = ctx.config.sanitary_opening_ratio if is_san else ctx.config.habitable_opening_ratio
            req_area = max(ctx.config.sanitary_min_opening_sqm, room.area_sqm * ratio) if is_san else room.area_sqm * ratio
            est_area = sum(max(0.0, w.width_m) * sash_h for w in wins)
            if est_area + 0.03 < req_area:
                findings.append(
                    ValidationFinding(
                        finding_id=make_finding_id("VENT-OPENING-AREA", fl.floor_index, [room.room_id], f"{est_area:.2f}"),
                        rule_id="VENT-OPENING-AREA",
                        category="lighting_ventilation",
                        severity="INFO",
                        title=f"Estimated opening ratio appears low in {room.room_name}",
                        explanation=(
                            f"Using an assumed sash height of {sash_h:.2f} m, modeled windows in {room.room_name} "
                            f"({room.room_id}) provide ~{est_area:.2f} m² vs ~{req_area:.2f} m² reference ratio "
                            f"({ratio * 100:.1f}% of {room.area_sqm:.1f} m²). Natural lighting potential appears limited; "
                            "actual glazing heights require verification."
                        ),
                        why_it_matters="Undersized window openings can reduce natural daylight potential and passive ventilation.",
                        affected_elements=[room.to_element()] + [w.to_element() for w in wins[:2]],
                        floor_index=fl.floor_index,
                        measured_value=f"~{est_area:.2f} m² (assumed {sash_h:.2f} m h)",
                        expected_requirement=f">= {req_area:.2f} m² ({ratio * 100:.1f}% proxy)",
                        suggested_action="Widen or add windows along exterior walls and verify exact sill/lintel heights in elevation drawings.",
                        verification_basis="requires_verification",
                        confidence_status="heuristic_advisory",
                        source_citation="Static opening-area proxy (NBC 2016 Part 8 Cl 4.2 reference; assumed sash height)",
                    )
                )
    if checked > 0 and not findings:
        findings.append(
            ValidationFinding(
                finding_id=make_finding_id("VENT-OPENING-AREA", None, ["opening_ratios"], str(checked)),
                rule_id="VENT-OPENING-AREA",
                category="lighting_ventilation",
                severity="PASS",
                title="Estimated opening-area ratios meet reference baseline",
                explanation=(
                    f"Estimated window areas (assuming {ctx.config.assumed_habitable_window_height_m:.2f} m habitable / "
                    f"{ctx.config.assumed_sanitary_window_height_m:.2f} m sanitary sash heights) meet static ratios across {checked} room(s)."
                ),
                measured_value=f"{checked}/{checked} rooms",
                verification_basis="best_practice",
                confidence_status="heuristic_advisory",
            )
        )
    return findings


def _rule_cross_ventilation_potential(ctx: ValidationContext) -> List[ValidationFinding]:
    """Identify primary living/bedroom spaces with windows on only one facade."""
    findings: List[ValidationFinding] = []
    single_aspect = 0
    checked = 0
    for fl in ctx.floors:
        for room in fl.rooms:
            sid = (room.space_type_id or "").lower()
            if sid not in ("living", "unit_living", "master_bed", "master_suite", "bed_2", "unit_bed"):
                continue
            wins = fl.windows_by_room.get(room.room_id, [])
            if not wins:
                continue
            checked += 1
            edges = {w.wall_edge.lower() for w in wins}
            if len(edges) == 1:
                single_aspect += 1
    if checked > 0 and single_aspect > 0:
        findings.append(
            ValidationFinding(
                finding_id=make_finding_id("VENT-CROSS-POTENTIAL", None, ["building"], f"{single_aspect}/{checked}"),
                rule_id="VENT-CROSS-POTENTIAL",
                category="lighting_ventilation",
                severity="INFO",
                title="Single-aspect windows limit cross-ventilation potential",
                explanation=(
                    f"{single_aspect} of {checked} primary living/bedroom space(s) have modeled windows on only "
                    "one exterior wall orientation. Passive cross-ventilation potential depends on interior "
                    "airflow paths and prevailing wind direction, which are not simulated here."
                ),
                why_it_matters="Rooms with openings on two distinct facades generally enable stronger passive airflow.",
                measured_value=f"{single_aspect}/{checked} single-aspect",
                expected_requirement=">= 2 wall orientations (best practice where feasible)",
                suggested_action="Where plot frontage permits, add a secondary opening on an adjacent facade or verify mechanical ventilation strategy.",
                verification_basis="best_practice",
                confidence_status="heuristic_advisory",
            )
        )
    elif checked > 0:
        findings.append(
            ValidationFinding(
                finding_id=make_finding_id("VENT-CROSS-POTENTIAL", None, ["building"], str(checked)),
                rule_id="VENT-CROSS-POTENTIAL",
                category="lighting_ventilation",
                severity="PASS",
                title="Multi-aspect openings present on primary rooms",
                explanation=f"All {checked} checked primary habitable room(s) have windows on multiple exterior orientations.",
                verification_basis="best_practice",
                confidence_status="heuristic_advisory",
            )
        )
    return findings


LIGHTING_VENTILATION_RULES: List[ValidationRuleSpec] = [
    ValidationRuleSpec("VENT-WINDOW-PRESENCE", "lighting_ventilation", "Exterior walls, windows & exhaust shafts", _rule_external_wall_and_windows),
    ValidationRuleSpec("VENT-OPENING-AREA", "lighting_ventilation", "Estimated window-area ratio proxy", _rule_opening_area_proxy),
    ValidationRuleSpec("VENT-CROSS-POTENTIAL", "lighting_ventilation", "Cross-ventilation orientation potential", _rule_cross_ventilation_potential),
]
