"""Category D: Staircase Geometry, Ergonomics, Alignment & Clearance Validation Rules."""
from __future__ import annotations

import re
from typing import Dict, List, Tuple

from app.schemas.design_validation import AffectedElement, ValidationFinding
from app.services.floorplan.validation.context import NormalizedRoom, ValidationContext, _safe_float
from app.services.floorplan.validation.registry import (
    ValidationRuleSpec,
    apply_strictness_severity,
    make_finding_id,
)


def _is_stair_room(room: NormalizedRoom) -> bool:
    txt = f"{room.room_id} {room.space_type_id or ''}".lower()
    return "stair" in txt


def _is_unit_stair(room: NormalizedRoom) -> bool:
    return (room.space_type_id or "").lower() == "unit_stair" or "_unit_stair_" in room.room_id.lower()


def _rule_stair_envelope_and_alignment(ctx: ValidationContext) -> List[ValidationFinding]:
    findings: List[ValidationFinding] = []
    stair_groups: Dict[str, List[Tuple[int, NormalizedRoom]]] = {}
    checked = 0

    for fl in ctx.floors:
        for r in fl.rooms:
            if not _is_stair_room(r):
                continue
            checked += 1
            is_unit = _is_unit_stair(r)
            base_key = re.sub(r"_f\d+$", "", r.room_id.lower())
            stair_groups.setdefault(base_key, []).append((fl.floor_index, r))

            # Internal duplex unit stair has a narrower compact envelope; treads/risers are NOT modeled
            if is_unit:
                findings.append(
                    ValidationFinding(
                        finding_id=make_finding_id("STAIR-UNIT-DETAIL-REQ", fl.floor_index, [r.room_id]),
                        rule_id="STAIR-UNIT-DETAIL-REQ",
                        category="staircases",
                        severity="INFO",
                        title=f"Internal unit stair requires detail verification: {r.room_name}",
                        explanation=(
                            f"Internal stair '{r.room_id}' ({r.width_m:.2f} × {r.depth_m:.2f} m) is modeled as an "
                            "envelope footprint only; riser height, tread depth, landing geometry, handrail, and "
                            "headroom are not geometrically modeled."
                        ),
                        why_it_matters="Private internal stairs still require verified ergonomic geometry, headroom, and handrail detailing before construction.",
                        affected_elements=[r.to_element()],
                        floor_index=fl.floor_index,
                        measured_value=f"{r.width_m:.2f} × {r.depth_m:.2f} m (envelope only)",
                        expected_requirement="Detailed riser/tread/headroom check",
                        suggested_action="Verify exact riser count, tread depth, landing clearance, and >= 2.20 m headroom during detailed design.",
                        verification_basis="requires_verification",
                        confidence_status="requires_professional_review",
                    )
                )
                continue

            # Primary core staircase minimum box check
            short_side = min(r.width_m, r.depth_m)
            long_side = max(r.width_m, r.depth_m)
            if short_side + 0.02 < ctx.config.min_stair_box_width_m or long_side + 0.02 < ctx.config.min_stair_box_depth_m:
                findings.append(
                    ValidationFinding(
                        finding_id=make_finding_id("STAIR-MIN-BOX", fl.floor_index, [r.room_id], f"{r.width_m:.2f}x{r.depth_m:.2f}"),
                        rule_id="STAIR-MIN-BOX",
                        category="staircases",
                        severity="ERROR",
                        title=f"Staircase footprint undersized: {r.room_name}",
                        explanation=(
                            f"Staircase '{r.room_id}' on Level F{fl.floor_index} measures "
                            f"{r.width_m:.2f} × {r.depth_m:.2f} m, below the minimum ergonomic core box of "
                            f"{ctx.config.min_stair_box_width_m:.2f} × {ctx.config.min_stair_box_depth_m:.2f} m."
                        ),
                        why_it_matters="An undersized stairwell cannot accommodate compliant flight widths, treads, and mid-landings.",
                        affected_elements=[r.to_element()],
                        floor_index=fl.floor_index,
                        measured_value=f"{r.width_m:.2f} × {r.depth_m:.2f} m",
                        expected_requirement=f">= {ctx.config.min_stair_box_width_m:.2f} × {ctx.config.min_stair_box_depth_m:.2f} m",
                        suggested_action="Expand the vertical core enclosure to fit two compliant flights plus landing depth.",
                        verification_basis="geometric_validation",
                        confidence_status="verified_geometry",
                    )
                )

    # Cross-floor vertical alignment check (tolerance-aware)
    tol = ctx.config.boundary_tolerance_m
    for base_key, entries in sorted(stair_groups.items()):
        if len(entries) < 2:
            continue
        entries.sort(key=lambda pair: pair[0])
        ref_floor, ref = entries[0]
        for fi, rm in entries[1:]:
            shift_x = abs(rm.x - ref.x)
            shift_y = abs(rm.y - ref.y)
            if shift_x > tol or shift_y > tol:
                findings.append(
                    ValidationFinding(
                        finding_id=make_finding_id("STAIR-VERTICAL-ALIGN", fi, [ref.room_id, rm.room_id], f"{shift_x:.2f},{shift_y:.2f}"),
                        rule_id="STAIR-VERTICAL-ALIGN",
                        category="staircases",
                        severity="ERROR",
                        title=f"Staircase shifts vertically across storeys: {base_key}",
                        explanation=(
                            f"Staircase '{rm.room_id}' on Level F{fi} ({rm.x:.2f}, {rm.y:.2f}) shifts by "
                            f"Δx={shift_x:.2f} m, Δy={shift_y:.2f} m relative to Level F{ref_floor} "
                            f"({ref.x:.2f}, {ref.y:.2f})."
                        ),
                        why_it_matters="Vertical circulation cores must stack continuously so stair flights connect floor slabs cleanly without structural discontinuity.",
                        affected_elements=[ref.to_element(), rm.to_element()],
                        floor_index=fi,
                        measured_value=f"Δx={shift_x:.2f} m, Δy={shift_y:.2f} m",
                        expected_requirement=f"<= {tol:.2f} m shift",
                        suggested_action="Lock the staircase core coordinates identically across all served storeys.",
                        verification_basis="geometric_validation",
                        confidence_status="verified_geometry",
                    )
                )

    if checked > 0 and not any(f.severity == "ERROR" for f in findings):
        findings.append(
            ValidationFinding(
                finding_id=make_finding_id("STAIR-MIN-BOX", None, ["stairs"], str(checked)),
                rule_id="STAIR-MIN-BOX",
                category="staircases",
                severity="PASS",
                title="Staircase footprints and vertical alignment verified",
                explanation=f"Evaluated {checked} staircase enclosure(s); core dimensions and cross-floor alignment pass geometric checks.",
                measured_value=f"{checked} stair box(es)",
                verification_basis="geometric_validation",
                confidence_status="verified_geometry",
            )
        )
    return findings


def _rule_stair_ergonomics(ctx: ValidationContext) -> List[ValidationFinding]:
    """Validate computed stair_geometry metadata (riser, tread, Blondel, flight, landing, headroom)."""
    findings: List[ValidationFinding] = []
    evaluated_floors = 0

    for fl in ctx.floors:
        sg = fl.stair_geometry
        stair_rooms = [r for r in fl.rooms if _is_stair_room(r) and not _is_unit_stair(r)]
        if not sg:
            if stair_rooms and len(ctx.floors) > 1:
                findings.append(
                    ValidationFinding(
                        finding_id=make_finding_id("STAIR-RISER-TREAD", fl.floor_index, [stair_rooms[0].room_id]),
                        rule_id="STAIR-RISER-TREAD",
                        category="staircases",
                        severity="INFO",
                        title=f"Stair flight geometry not provided on Level F{fl.floor_index}",
                        explanation=(
                            f"Level F{fl.floor_index} contains staircase box '{stair_rooms[0].room_id}', "
                            "but riser, tread, landing, and headroom specifications were not supplied in stair_geometry."
                        ),
                        why_it_matters="Riser/tread proportions, landing depths, and headroom determine whether the stair is code-compliant and safe.",
                        affected_elements=[r.to_element() for r in stair_rooms[:2]],
                        floor_index=fl.floor_index,
                        suggested_action="Verify stair geometry details (R <= 190 mm, T >= 250 mm, 2R+T in 600–650 mm, headroom >= 2.20 m) manually.",
                        verification_basis="requires_verification",
                        confidence_status="requires_professional_review",
                    )
                )
            continue

        evaluated_floors += 1
        elem_list = [r.to_element() for r in stair_rooms[:1]] or [
            AffectedElement(element_id=f"stair_geom_F{fl.floor_index}", element_type="stair", label="Stair Geometry", floor_index=fl.floor_index)
        ]

        def _num(key: str, *, scale: float = 1.0) -> float | None:
            raw = sg.get(key)
            if raw is None:
                return None
            val = _safe_float(raw, None)
            if val is None:
                ctx.input_warnings.append(
                    f"Ignored malformed stair_geometry.{key} on F{fl.floor_index}: {raw!r}."
                )
                return None
            return val * scale

        riser_mm = _num("riser_height_mm")
        if riser_mm is None:
            riser_mm = _num("riser_height_m", scale=1000.0)
        tread_mm = _num("tread_depth_mm")
        if tread_mm is None:
            tread_mm = _num("tread_depth_m", scale=1000.0)
        flight_w = _num("flight_width_m")
        landing_d = _num("landing_depth_m")
        headroom = _num("headroom_min_m")
        risers_pf_raw = _num("risers_per_flight")
        risers_pf = int(round(risers_pf_raw)) if risers_pf_raw is not None else None

        if riser_mm is not None and float(riser_mm) > ctx.config.max_stair_riser_mm + 0.5:
            findings.append(
                ValidationFinding(
                    finding_id=make_finding_id("STAIR-RISER-TREAD", fl.floor_index, ["riser"], f"{float(riser_mm):.1f}"),
                    rule_id="STAIR-RISER-TREAD",
                    category="staircases",
                    severity=apply_strictness_severity("ERROR", ctx.config.strictness_profile),
                    title="Stair riser exceeds maximum height",
                    explanation=f"Level F{fl.floor_index} stair riser height is {float(riser_mm):.1f} mm (max {ctx.config.max_stair_riser_mm:.1f} mm).",
                    why_it_matters="Excessively steep risers increase trip risk and violate standard ergonomic stair codes.",
                    affected_elements=elem_list,
                    floor_index=fl.floor_index,
                    measured_value=f"{float(riser_mm):.1f} mm",
                    expected_requirement=f"<= {ctx.config.max_stair_riser_mm:.1f} mm",
                    suggested_action="Increase the total riser count so each riser drops below the configured limit.",
                    verification_basis="configured_requirement",
                    confidence_status="configured_baseline",
                    source_citation="NBC 2016 Part 3 Cl 12.18 / Table 7",
                )
            )
        if tread_mm is not None and float(tread_mm) < ctx.config.min_stair_tread_mm - 0.5:
            findings.append(
                ValidationFinding(
                    finding_id=make_finding_id("STAIR-RISER-TREAD", fl.floor_index, ["tread"], f"{float(tread_mm):.1f}"),
                    rule_id="STAIR-RISER-TREAD",
                    category="staircases",
                    severity=apply_strictness_severity("ERROR", ctx.config.strictness_profile),
                    title="Stair tread below minimum depth",
                    explanation=f"Level F{fl.floor_index} stair tread depth is {float(tread_mm):.1f} mm (min {ctx.config.min_stair_tread_mm:.1f} mm).",
                    why_it_matters="Shallow treads create unsafe footing, particularly during descent.",
                    affected_elements=elem_list,
                    floor_index=fl.floor_index,
                    measured_value=f"{float(tread_mm):.1f} mm",
                    expected_requirement=f">= {ctx.config.min_stair_tread_mm:.1f} mm",
                    suggested_action="Increase tread depth and extend the stair run accordingly.",
                    verification_basis="configured_requirement",
                    confidence_status="configured_baseline",
                    source_citation="NBC 2016 Part 3 Cl 12.18 / Table 7",
                )
            )
        if riser_mm is not None and tread_mm is not None:
            blondel = 2.0 * float(riser_mm) + float(tread_mm)
            if blondel < ctx.config.blondel_min_mm - 1.0 or blondel > ctx.config.blondel_max_mm + 1.0:
                findings.append(
                    ValidationFinding(
                        finding_id=make_finding_id("STAIR-BLONDEL", fl.floor_index, ["blondel"], f"{blondel:.1f}"),
                        rule_id="STAIR-BLONDEL",
                        category="staircases",
                        severity="WARNING",
                        title="Stair proportion outside Blondel comfort band",
                        explanation=f"Level F{fl.floor_index} stair computes 2R + T = {blondel:.1f} mm (comfort range {ctx.config.blondel_min_mm:.0f}–{ctx.config.blondel_max_mm:.0f} mm).",
                        why_it_matters="Stairs outside the Blondel stride relationship feel awkward to climb and increase fatigue.",
                        affected_elements=elem_list,
                        floor_index=fl.floor_index,
                        measured_value=f"2R+T = {blondel:.1f} mm",
                        expected_requirement=f"{ctx.config.blondel_min_mm:.0f}–{ctx.config.blondel_max_mm:.0f} mm",
                        suggested_action="Tune riser count and tread depth together to bring 2R + T inside 600–650 mm.",
                        verification_basis="best_practice",
                        confidence_status="configured_baseline",
                        source_citation="Blondel ergonomic stair rule (2R + T)",
                    )
                )
        if flight_w is not None and float(flight_w) + 0.02 < ctx.config.min_stair_flight_width_m:
            findings.append(
                ValidationFinding(
                    finding_id=make_finding_id("STAIR-FLIGHT-WIDTH", fl.floor_index, ["flight_width"], f"{float(flight_w):.2f}"),
                    rule_id="STAIR-FLIGHT-WIDTH",
                    category="staircases",
                    severity=apply_strictness_severity("ERROR", ctx.config.strictness_profile),
                    title="Stair flight width below minimum",
                    explanation=f"Level F{fl.floor_index} flight clear width is {float(flight_w):.2f} m (min {ctx.config.min_stair_flight_width_m:.2f} m for {ctx.building_typology}).",
                    why_it_matters="Adequate flight width is essential for two-way passage, furniture move-in, and occupant egress capacity.",
                    affected_elements=elem_list,
                    floor_index=fl.floor_index,
                    measured_value=f"{float(flight_w):.2f} m",
                    expected_requirement=f">= {ctx.config.min_stair_flight_width_m:.2f} m",
                    suggested_action="Widen the stair flights and corresponding core box width.",
                    verification_basis="configured_requirement",
                    confidence_status="configured_baseline",
                    source_citation="NBC 2016 Part 3 Cl 12.18.1",
                )
            )
        if flight_w is not None and landing_d is not None and float(landing_d) + 0.02 < float(flight_w):
            findings.append(
                ValidationFinding(
                    finding_id=make_finding_id("STAIR-LANDING", fl.floor_index, ["landing"], f"{float(landing_d):.2f}"),
                    rule_id="STAIR-LANDING",
                    category="staircases",
                    severity=apply_strictness_severity("ERROR", ctx.config.strictness_profile),
                    title="Stair landing shallower than flight width",
                    explanation=f"Level F{fl.floor_index} mid-landing depth is {float(landing_d):.2f} m, narrower than flight width {float(flight_w):.2f} m.",
                    why_it_matters="Landings narrower than the stair flight create pinch points during turns and emergency evacuation.",
                    affected_elements=elem_list,
                    floor_index=fl.floor_index,
                    measured_value=f"{float(landing_d):.2f} m",
                    expected_requirement=f">= {float(flight_w):.2f} m",
                    suggested_action="Increase landing depth to match or exceed the clear flight width.",
                    verification_basis="configured_requirement",
                    confidence_status="configured_baseline",
                    source_citation="NBC 2016 Part 3 Cl 12.18",
                )
            )
        if risers_pf is not None and int(risers_pf) > ctx.config.max_risers_per_flight:
            findings.append(
                ValidationFinding(
                    finding_id=make_finding_id("STAIR-RISER-TREAD", fl.floor_index, ["risers_per_flight"], str(risers_pf)),
                    rule_id="STAIR-RISER-TREAD",
                    category="staircases",
                    severity="WARNING",
                    title="Too many risers in single flight",
                    explanation=f"Level F{fl.floor_index} assigns {int(risers_pf)} risers per flight (limit {ctx.config.max_risers_per_flight}).",
                    why_it_matters="Long unbroken flights increase fatigue and fall severity.",
                    affected_elements=elem_list,
                    floor_index=fl.floor_index,
                    measured_value=f"{int(risers_pf)} risers/flight",
                    expected_requirement=f"<= {ctx.config.max_risers_per_flight}",
                    suggested_action="Split the vertical rise with an intermediate landing or additional flight.",
                    verification_basis="configured_requirement",
                    confidence_status="configured_baseline",
                    source_citation="NBC 2016 Part 3 Cl 12.18",
                )
            )
        if headroom is not None and float(headroom) + 0.01 < ctx.config.min_stair_headroom_m:
            findings.append(
                ValidationFinding(
                    finding_id=make_finding_id("STAIR-HEADROOM", fl.floor_index, ["headroom"], f"{float(headroom):.2f}"),
                    rule_id="STAIR-HEADROOM",
                    category="staircases",
                    severity="ERROR",
                    title="Insufficient stair headroom",
                    explanation=f"Level F{fl.floor_index} computed clear headroom is {float(headroom):.2f} m (min {ctx.config.min_stair_headroom_m:.2f} m).",
                    why_it_matters="Low headroom poses a direct head-strike hazard along the stair path.",
                    affected_elements=elem_list,
                    floor_index=fl.floor_index,
                    measured_value=f"{float(headroom):.2f} m",
                    expected_requirement=f">= {ctx.config.min_stair_headroom_m:.2f} m",
                    suggested_action="Increase floor-to-floor height or rework the stair slab opening geometry.",
                    verification_basis="configured_requirement",
                    confidence_status="configured_baseline",
                    source_citation="NBC 2016 Part 3 Cl 12.18.3",
                )
            )

    if evaluated_floors > 0 and not any(f.severity in ("ERROR", "WARNING") for f in findings):
        findings.append(
            ValidationFinding(
                finding_id=make_finding_id("STAIR-RISER-TREAD", None, ["stairs_ergo"], str(evaluated_floors)),
                rule_id="STAIR-RISER-TREAD",
                category="staircases",
                severity="PASS",
                title="Computed staircase parameters satisfy ergonomic bounds",
                explanation=f"Verified riser, tread, Blondel ratio, flight width, landing, and headroom metadata on {evaluated_floors} floor(s).",
                measured_value=f"{evaluated_floors}/{evaluated_floors} floors",
                verification_basis="configured_requirement",
                confidence_status="configured_baseline",
                source_citation="NBC 2016 Part 3 Cl 12.18 / Blondel rule",
            )
        )
    return findings


def _rule_stair_swing_conflict(ctx: ValidationContext) -> List[ValidationFinding]:
    """Detect doors swinging directly across stair core footprints."""
    findings: List[ValidationFinding] = []
    checked = 0
    for fl in ctx.floors:
        stairs = [r for r in fl.rooms if _is_stair_room(r)]
        if not stairs:
            continue
        for d in fl.doors:
            if d.door_type in ("sliding", "dock_shutter"):
                continue
            arc = fl.swing_polys.get(d.door_id)
            if arc is None or arc.area < 0.01:
                continue
            checked += 1
            for st in stairs:
                sbox = fl.room_boxes.get(st.room_id)
                if sbox is None or not arc.intersects(sbox):
                    continue
                ov = arc.intersection(sbox).area
                if ov > 0.05:
                    findings.append(
                        ValidationFinding(
                            finding_id=make_finding_id("STAIR-WALL-CONFLICT", fl.floor_index, [d.door_id, st.room_id], f"{ov:.2f}"),
                            rule_id="STAIR-WALL-CONFLICT",
                            category="staircases",
                            severity=apply_strictness_severity("WARNING", ctx.config.strictness_profile),
                            title=f"Door '{d.door_id}' swings into stair footprint",
                            explanation=(
                                f"Swing arc of door '{d.door_id}' overlaps staircase '{st.room_id}' by {ov:.2f} m² "
                                f"on Level F{fl.floor_index}."
                            ),
                            why_it_matters="Doors opening into stair flights obstruct egress and create a fall hazard at landings.",
                            affected_elements=[d.to_element(), st.to_element()],
                            floor_index=fl.floor_index,
                            measured_value=f"{ov:.2f} m² overlap",
                            expected_requirement="<= 0.05 m²",
                            suggested_action="Swing the door away from the stair flight onto the landing or convert to a sliding door.",
                            verification_basis="geometric_validation",
                            confidence_status="verified_geometry",
                        )
                    )
    if checked > 0 and not findings:
        findings.append(
            ValidationFinding(
                finding_id=make_finding_id("STAIR-WALL-CONFLICT", None, ["stairs"], str(checked)),
                rule_id="STAIR-WALL-CONFLICT",
                category="staircases",
                severity="PASS",
                title="No door swings conflict with stair enclosures",
                explanation=f"Checked {checked} hinged door swing arc(s) against stair enclosures with zero overlaps.",
                verification_basis="geometric_validation",
                confidence_status="verified_geometry",
            )
        )
    return findings


STAIRCASE_RULES: List[ValidationRuleSpec] = [
    ValidationRuleSpec("STAIR-MIN-BOX", "staircases", "Staircase envelope & vertical alignment", _rule_stair_envelope_and_alignment),
    ValidationRuleSpec("STAIR-RISER-TREAD", "staircases", "Stair riser, tread, Blondel, landing & headroom", _rule_stair_ergonomics),
    ValidationRuleSpec("STAIR-WALL-CONFLICT", "staircases", "Door/stair clearance conflict", _rule_stair_swing_conflict),
]
