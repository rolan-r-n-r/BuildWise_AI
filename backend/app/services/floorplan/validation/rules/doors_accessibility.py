"""Category C: Door Placement, Swing Conflicts & Accessibility Validation Rules."""
from __future__ import annotations

import re
from typing import List

from shapely.geometry import box as shp_box

from app.schemas.design_validation import ValidationFinding
from app.services.floorplan.engineering import largest_free_square_m
from app.services.floorplan.validation.context import (
    ValidationContext,
    is_segment_on_envelope,
    is_segment_on_room_wall,
)
from app.services.floorplan.validation.registry import (
    ValidationRuleSpec,
    apply_strictness_severity,
    make_finding_id,
)


def _rule_door_clear_width(ctx: ValidationContext) -> List[ValidationFinding]:
    findings: List[ValidationFinding] = []
    checked = 0
    for fl in ctx.floors:
        for d in fl.doors:
            if d.door_type == "dock_shutter":
                continue
            checked += 1
            is_entrance = (
                d.from_room == "exterior"
                or d.to_room == "exterior"
                or (
                    fl.floor_index == 0
                    and (
                        bool(re.fullmatch(r"D1(?:_F\d+)?", d.door_id.strip().upper()))
                        or "main" in d.door_id.lower()
                    )
                )
            )
            to_room = fl.room_by_id.get(d.to_room)
            from_room = fl.room_by_id.get(d.from_room)
            is_sanitary = bool((to_room and to_room.is_sanitary) or (from_room and from_room.is_sanitary))
            if is_entrance:
                req = ctx.config.min_entrance_door_width_m
                kind = "entrance door"
            elif is_sanitary:
                req = ctx.config.min_sanitary_door_width_m
                kind = "sanitary door"
            else:
                req = ctx.config.min_interior_door_width_m
                kind = "interior door"
            if d.width_m + 0.02 < req:
                base_sev = "ERROR" if (is_entrance or ctx.config.accessibility_mandatory) and d.width_m < req * 0.9 else "WARNING"
                sev = apply_strictness_severity(base_sev, ctx.config.strictness_profile)
                findings.append(
                    ValidationFinding(
                        finding_id=make_finding_id("DOOR-CLEAR-WIDTH", fl.floor_index, [d.door_id], f"{d.width_m:.2f}"),
                        rule_id="DOOR-CLEAR-WIDTH",
                        category="doors_accessibility",
                        severity=sev,
                        title=f"Narrow {kind}: {d.door_id}",
                        explanation=(
                            f"Door '{d.door_id}' on Level F{fl.floor_index} has width {d.width_m:.2f} m, "
                            f"below the configured {kind} minimum of {req:.2f} m."
                        ),
                        why_it_matters="Adequate door widths are required for accessible entry, moving furniture, and emergency egress.",
                        affected_elements=[d.to_element()],
                        floor_index=fl.floor_index,
                        measured_value=f"{d.width_m:.2f} m",
                        expected_requirement=f">= {req:.2f} m ({kind})",
                        suggested_action=f"Increase door opening width for '{d.door_id}' to at least {req:.2f} m where host wall length permits.",
                        verification_basis="configured_requirement",
                        confidence_status="configured_baseline",
                        source_citation="NBC 2016 Part 3 Cl 8 / Cl 12.16 (reference baseline)",
                    )
                )
    if checked > 0 and not findings:
        findings.append(
            ValidationFinding(
                finding_id=make_finding_id("DOOR-CLEAR-WIDTH", None, ["doors"], str(checked)),
                rule_id="DOOR-CLEAR-WIDTH",
                category="doors_accessibility",
                severity="PASS",
                title="Door widths satisfy configured minimums",
                explanation=f"All {checked} evaluated door(s) meet their configured clear-width minimums.",
                measured_value=f"{checked}/{checked} doors",
                verification_basis="configured_requirement",
                confidence_status="configured_baseline",
            )
        )
    return findings


def _rule_door_host_boundary(ctx: ValidationContext) -> List[ValidationFinding]:
    findings: List[ValidationFinding] = []
    checked = 0
    tol = ctx.config.boundary_tolerance_m
    for fl in ctx.floors:
        for d in fl.doors:
            checked += 1
            from_r = fl.room_by_id.get(d.from_room)
            to_r = fl.room_by_id.get(d.to_room)
            is_ext = d.from_room == "exterior" or d.to_room == "exterior"
            problems: List[str] = []
            if is_ext and fl.env_w > 0 and fl.env_d > 0 and not is_segment_on_envelope(d.segment, fl, tol=tol):
                problems.append("does not sit on the exterior envelope perimeter")
            if to_r is not None and not is_segment_on_room_wall(d.segment, to_r, tol=tol):
                problems.append(f"is outside the wall boundary of '{to_r.room_id}'")
            if from_r is not None and not is_segment_on_room_wall(d.segment, from_r, tol=tol):
                problems.append(f"is outside the wall boundary of '{from_r.room_id}'")
            if problems:
                elems = [d.to_element()]
                if to_r is not None:
                    elems.append(to_r.to_element())
                elif from_r is not None:
                    elems.append(from_r.to_element())
                findings.append(
                    ValidationFinding(
                        finding_id=make_finding_id("DOOR-HOST-BOUNDARY", fl.floor_index, [d.door_id]),
                        rule_id="DOOR-HOST-BOUNDARY",
                        category="doors_accessibility",
                        severity="ERROR",
                        title=f"Door '{d.door_id}' outside valid host wall",
                        explanation=f"Door '{d.door_id}' on Level F{fl.floor_index} " + " and ".join(problems) + ".",
                        why_it_matters="A door detached from its shared or exterior wall represents unbuildable geometry.",
                        affected_elements=elems,
                        floor_index=fl.floor_index,
                        measured_value="unhosted / off-boundary",
                        expected_requirement="fully contained inside host wall span",
                        suggested_action="Reposition the door onto the shared wall segment between its connected rooms (with jamb margins).",
                        verification_basis="geometric_validation",
                        confidence_status="verified_geometry",
                    )
                )
    if checked > 0 and not findings:
        findings.append(
            ValidationFinding(
                finding_id=make_finding_id("DOOR-HOST-BOUNDARY", None, ["doors"], str(checked)),
                rule_id="DOOR-HOST-BOUNDARY",
                category="doors_accessibility",
                severity="PASS",
                title="All doors hosted within valid wall boundaries",
                explanation=f"All {checked} door segment(s) align within ±{tol:.2f} m of their connected wall boundaries.",
                measured_value=f"{checked}/{checked} doors hosted",
                verification_basis="geometric_validation",
                confidence_status="verified_geometry",
            )
        )
    return findings


def _rule_door_swing_conflicts(ctx: ValidationContext) -> List[ValidationFinding]:
    findings: List[ValidationFinding] = []
    checked = 0
    for fl in ctx.floors:
        hinged = [(d, fl.swing_polys.get(d.door_id)) for d in fl.doors if d.door_type not in ("sliding", "dock_shutter")]
        hinged = [(d, p) for d, p in hinged if p is not None and p.area >= 0.01]
        checked += len(hinged)
        # Pairwise door-swing collisions
        for i in range(len(hinged)):
            d1, p1 = hinged[i]
            for j in range(i + 1, len(hinged)):
                d2, p2 = hinged[j]
                if p1.intersects(p2):  # type: ignore[union-attr]
                    ov = p1.intersection(p2).area  # type: ignore[union-attr]
                    if ov > 0.04:
                        findings.append(
                            ValidationFinding(
                                finding_id=make_finding_id("DOOR-SWING-CONFLICT", fl.floor_index, [d1.door_id, d2.door_id], f"{ov:.2f}"),
                                rule_id="DOOR-SWING-CONFLICT",
                                category="doors_accessibility",
                                severity=apply_strictness_severity("WARNING", ctx.config.strictness_profile),
                                title=f"Door swing conflict: {d1.door_id} and {d2.door_id}",
                                explanation=(
                                    f"Quarter-circle swing arcs of doors '{d1.door_id}' and '{d2.door_id}' overlap by "
                                    f"{ov:.2f} m² on Level F{fl.floor_index}."
                                ),
                                why_it_matters="Overlapping door leaves collide when opened simultaneously and hinder safe egress.",
                                affected_elements=[d1.to_element(), d2.to_element()],
                                floor_index=fl.floor_index,
                                measured_value=f"{ov:.2f} m² arc overlap",
                                expected_requirement="<= 0.04 m²",
                                suggested_action="Flip one door's hinge side, stagger the openings along the wall, or convert one to a sliding door.",
                                verification_basis="geometric_validation",
                                confidence_status="verified_geometry",
                            )
                        )
        # Door swing vs placed furniture envelopes (only where furniture geometry exists!)
        for d, arc in hinged:
            for rid in (d.from_room, d.to_room):
                rm = fl.room_by_id.get(rid)
                if rm is None or not rm.furniture:
                    continue
                for item in rm.furniture:
                    fx = getattr(item, "x", None) if not isinstance(item, dict) else item.get("x")
                    fy = getattr(item, "y", None) if not isinstance(item, dict) else item.get("y")
                    fw = getattr(item, "width_m", None) if not isinstance(item, dict) else item.get("width_m")
                    fd = getattr(item, "depth_m", None) if not isinstance(item, dict) else item.get("depth_m")
                    itype = getattr(item, "item_type", "furniture") if not isinstance(item, dict) else item.get("item_type", "furniture")
                    if None in (fx, fy, fw, fd) or fw <= 0 or fd <= 0:
                        continue
                    fbox = shp_box(float(fx), float(fy), float(fx) + float(fw), float(fy) + float(fd))
                    if arc.intersects(fbox):  # type: ignore[union-attr]
                        ov = arc.intersection(fbox).area  # type: ignore[union-attr]
                        if ov > 0.05:
                            findings.append(
                                ValidationFinding(
                                    finding_id=make_finding_id("DOOR-SWING-FURNITURE", fl.floor_index, [d.door_id, rm.room_id, str(itype)], f"{ov:.2f}"),
                                    rule_id="DOOR-SWING-FURNITURE",
                                    category="doors_accessibility",
                                    severity="WARNING",
                                    title=f"Door '{d.door_id}' swing hits {itype}",
                                    explanation=(
                                        f"Door '{d.door_id}' swing arc intersects modeled furniture '{itype}' inside "
                                        f"{rm.room_name} ({rm.room_id}) by {ov:.2f} m²."
                                    ),
                                    why_it_matters="Blocked door swings prevent doors from opening fully and reduce usable room entry clearance.",
                                    affected_elements=[d.to_element(), rm.to_element()],
                                    floor_index=fl.floor_index,
                                    measured_value=f"{ov:.2f} m² furniture overlap",
                                    expected_requirement="<= 0.05 m²",
                                    suggested_action="Shift the furniture item clear of the door arc, reverse the hinge side, or use a sliding door.",
                                    verification_basis="geometric_validation",
                                    confidence_status="verified_geometry",
                                )
                            )
    if checked > 0 and not findings:
        findings.append(
            ValidationFinding(
                finding_id=make_finding_id("DOOR-SWING-CONFLICT", None, ["doors"], str(checked)),
                rule_id="DOOR-SWING-CONFLICT",
                category="doors_accessibility",
                severity="PASS",
                title="No door-swing or modeled-furniture collisions",
                explanation=f"Evaluated {checked} hinged door swing arc(s) with zero pairwise or furniture clashes.",
                measured_value=f"{checked}/{checked} arcs clear",
                verification_basis="geometric_validation",
                confidence_status="verified_geometry",
            )
        )
    return findings


def _rule_room_access(ctx: ValidationContext) -> List[ValidationFinding]:
    findings: List[ValidationFinding] = []
    checked = 0
    for fl in ctx.floors:
        for r in fl.rooms:
            if r.zone_category == "terrace" or "chase" in r.room_id.lower() or "shaft" in r.room_id.lower():
                continue
            checked += 1
            if len(fl.doors_by_room.get(r.room_id, ())) == 0 and not r.is_vertical_core:
                findings.append(
                    ValidationFinding(
                        finding_id=make_finding_id("DOOR-ROOM-ACCESS", fl.floor_index, [r.room_id]),
                        rule_id="DOOR-ROOM-ACCESS",
                        category="doors_accessibility",
                        severity="ERROR",
                        title=f"No door access to {r.room_name}",
                        explanation=f"{r.room_name} ({r.room_id}) on Level F{fl.floor_index} has no modeled doorway.",
                        why_it_matters="Rooms without a door cannot be entered or evacuated safely.",
                        affected_elements=[r.to_element()],
                        floor_index=fl.floor_index,
                        measured_value="0 doors",
                        expected_requirement=">= 1 door",
                        suggested_action=f"Place a door linking {r.room_name} to an adjacent circulation space or compatible room.",
                        verification_basis="geometric_validation",
                        confidence_status="verified_geometry",
                    )
                )
    if checked > 0 and not findings:
        findings.append(
            ValidationFinding(
                finding_id=make_finding_id("DOOR-ROOM-ACCESS", None, ["rooms"], str(checked)),
                rule_id="DOOR-ROOM-ACCESS",
                category="doors_accessibility",
                severity="PASS",
                title="Every applicable room has doorway access",
                explanation=f"All {checked} non-core enclosed room(s) have at least one modeled door.",
                measured_value=f"{checked}/{checked} rooms",
                verification_basis="geometric_validation",
                confidence_status="verified_geometry",
            )
        )
    return findings


def _rule_sanitary_turning_circle(ctx: ValidationContext) -> List[ValidationFinding]:
    findings: List[ValidationFinding] = []
    circle = ctx.config.accessibility_turning_circle_m
    checked = 0
    for fl in ctx.floors:
        for r in fl.rooms:
            if not r.is_sanitary:
                continue
            checked += 1
            fixtures = []
            for fx in r.fixtures:
                fx_x = fx.get("x") if isinstance(fx, dict) else getattr(fx, "x", None)
                fx_y = fx.get("y") if isinstance(fx, dict) else getattr(fx, "y", None)
                fx_w = fx.get("width_m") if isinstance(fx, dict) else getattr(fx, "width_m", None)
                fx_d = fx.get("depth_m") if isinstance(fx, dict) else getattr(fx, "depth_m", None)
                if None not in (fx_x, fx_y, fx_w, fx_d):
                    fixtures.append((float(fx_x), float(fx_y), float(fx_w), float(fx_d)))
            pos = largest_free_square_m((r.x, r.y, r.width_m, r.depth_m), fixtures, circle)
            if pos is None:
                base_sev = "ERROR" if ctx.config.accessibility_mandatory else "INFO"
                sev = apply_strictness_severity(base_sev, ctx.config.strictness_profile) if ctx.config.accessibility_mandatory else "INFO"
                findings.append(
                    ValidationFinding(
                        finding_id=make_finding_id("ACC-SANITARY-CIRCLE", fl.floor_index, [r.room_id], f"{circle:.2f}"),
                        rule_id="ACC-SANITARY-CIRCLE",
                        category="doors_accessibility",
                        severity=sev,
                        title=f"No {int(circle * 1000)} mm turning space in {r.room_name}",
                        explanation=(
                            f"{r.room_name} ({r.room_id}) on Level F{fl.floor_index} cannot fit a clear "
                            f"{circle:.2f} × {circle:.2f} m wheelchair maneuvering square alongside modeled fixtures."
                            + ("" if ctx.config.accessibility_mandatory else " Advisory for private residential typologies.")
                        ),
                        why_it_matters="Universal-design accessibility requires clear turning space inside accessible washrooms.",
                        affected_elements=[r.to_element()],
                        floor_index=fl.floor_index,
                        measured_value="turning square unavailable",
                        expected_requirement=f"{circle:.2f} × {circle:.2f} m clear",
                        suggested_action="Enlarge at least one designated accessible sanitary room or rearrange fixtures along one perimeter wall.",
                        verification_basis="configured_requirement" if ctx.config.accessibility_mandatory else "best_practice",
                        confidence_status="configured_baseline" if ctx.config.accessibility_mandatory else "heuristic_advisory",
                        source_citation="NBC 2016 Part 3 Cl 8 / Annex B (scope depends on building occupancy)",
                    )
                )
    if checked > 0 and not findings:
        findings.append(
            ValidationFinding(
                finding_id=make_finding_id("ACC-SANITARY-CIRCLE", None, ["sanitary"], str(checked)),
                rule_id="ACC-SANITARY-CIRCLE",
                category="doors_accessibility",
                severity="PASS",
                title="Sanitary turning circles achievable",
                explanation=f"All {checked} sanitary room(s) accommodate a clear {circle:.2f} m wheelchair maneuvering square.",
                measured_value=f"{checked}/{checked} rooms",
                expected_requirement=f"{circle:.2f} × {circle:.2f} m clear",
                verification_basis="geometric_validation",
                confidence_status="verified_geometry",
            )
        )
    return findings


DOOR_ACCESSIBILITY_RULES: List[ValidationRuleSpec] = [
    ValidationRuleSpec("DOOR-CLEAR-WIDTH", "doors_accessibility", "Door clear widths", _rule_door_clear_width),
    ValidationRuleSpec("DOOR-HOST-BOUNDARY", "doors_accessibility", "Door host-wall boundaries", _rule_door_host_boundary),
    ValidationRuleSpec("DOOR-SWING-CONFLICT", "doors_accessibility", "Door swing & furniture conflicts", _rule_door_swing_conflicts),
    ValidationRuleSpec("DOOR-ROOM-ACCESS", "doors_accessibility", "Room doorway access", _rule_room_access),
    ValidationRuleSpec("ACC-SANITARY-CIRCLE", "doors_accessibility", "Sanitary turning clearance", _rule_sanitary_turning_circle),
]
