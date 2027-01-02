"""Category G: Architectural & Geometric Conflict Detection Rules."""
from __future__ import annotations

from typing import List, Tuple

from shapely.geometry import LineString

from app.schemas.design_validation import AffectedElement, ValidationFinding
from app.services.floorplan.validation.context import (
    ValidationContext,
    _safe_float,
    is_segment_on_envelope,
    is_segment_on_room_wall,
)
from app.services.floorplan.validation.registry import ValidationRuleSpec, make_finding_id


def _rule_room_overlaps(ctx: ValidationContext) -> List[ValidationFinding]:
    findings: List[ValidationFinding] = []
    tol_area = ctx.config.overlap_tolerance_sqm
    pairs_checked = 0
    for fl in ctx.floors:
        rooms = fl.rooms
        for i in range(len(rooms)):
            bi = fl.room_boxes.get(rooms[i].room_id)
            if bi is None:
                continue
            for j in range(i + 1, len(rooms)):
                bj = fl.room_boxes.get(rooms[j].room_id)
                if bj is None:
                    continue
                pairs_checked += 1
                if bi.intersects(bj):
                    inter = bi.intersection(bj)
                    area = inter.area
                    if area > tol_area:
                        minx, miny, maxx, maxy = inter.bounds
                        overlap_elem = AffectedElement(
                            element_id=f"overlap:{rooms[i].room_id}:{rooms[j].room_id}",
                            element_type="room",
                            label=f"Overlap {rooms[i].room_name} / {rooms[j].room_name}",
                            floor_index=fl.floor_index,
                            bounds=(round(minx, 3), round(miny, 3), round(maxx - minx, 3), round(maxy - miny, 3)),
                        )
                        findings.append(
                            ValidationFinding(
                                finding_id=make_finding_id("CONF-ROOM-OVERLAP", fl.floor_index, [rooms[i].room_id, rooms[j].room_id], f"{area:.2f}"),
                                rule_id="CONF-ROOM-OVERLAP",
                                category="conflicts",
                                severity="ERROR",
                                title=f"Overlapping rooms: {rooms[i].room_name} & {rooms[j].room_name}",
                                explanation=(
                                    f"Rooms '{rooms[i].room_id}' and '{rooms[j].room_id}' overlap by {area:.2f} m² "
                                    f"on Level F{fl.floor_index}."
                                ),
                                why_it_matters="Overlapping room footprints are physically impossible and corrupt area calculations and wall generation.",
                                affected_elements=[overlap_elem, rooms[i].to_element(), rooms[j].to_element()],
                                floor_index=fl.floor_index,
                                measured_value=f"{area:.2f} m² overlap",
                                expected_requirement=f"<= {tol_area:.2f} m²",
                                suggested_action="Re-partition the affected floor band or adjust room coordinates so footprints remain disjoint.",
                                verification_basis="geometric_validation",
                                confidence_status="verified_geometry",
                            )
                        )
    if pairs_checked > 0 and not findings:
        findings.append(
            ValidationFinding(
                finding_id=make_finding_id("CONF-ROOM-OVERLAP", None, ["rooms"], str(pairs_checked)),
                rule_id="CONF-ROOM-OVERLAP",
                category="conflicts",
                severity="PASS",
                title="Zero room-footprint overlaps",
                explanation=f"Checked {pairs_checked} room pair(s) with no overlaps exceeding {tol_area:.2f} m².",
                measured_value="0 overlaps",
                verification_basis="geometric_validation",
                confidence_status="verified_geometry",
            )
        )
    return findings


def _rule_envelope_containment(ctx: ValidationContext) -> List[ValidationFinding]:
    findings: List[ValidationFinding] = []
    tol = ctx.config.boundary_tolerance_m
    checked = 0
    for fl in ctx.floors:
        if fl.env_w <= 0 or fl.env_d <= 0:
            continue
        ex1, ey1 = fl.env_x - tol, fl.env_y - tol
        ex2, ey2 = fl.env_x + fl.env_w + tol, fl.env_y + fl.env_d + tol
        for r in fl.rooms:
            checked += 1
            if r.x < ex1 or r.y < ey1 or r.x + r.width_m > ex2 or r.y + r.depth_m > ey2:
                findings.append(
                    ValidationFinding(
                        finding_id=make_finding_id("CONF-ROOM-OUT-OF-ENVELOPE", fl.floor_index, [r.room_id]),
                        rule_id="CONF-ROOM-OUT-OF-ENVELOPE",
                        category="conflicts",
                        severity="ERROR",
                        title=f"Room extends outside buildable envelope: {r.room_name}",
                        explanation=(
                            f"{r.room_name} ({r.room_id}) bounds ({r.x:.2f}, {r.y:.2f}) → "
                            f"({r.x + r.width_m:.2f}, {r.y + r.depth_m:.2f}) exceed Level F{fl.floor_index} "
                            f"envelope ({fl.env_w:.2f} × {fl.env_d:.2f} m)."
                        ),
                        why_it_matters="Rooms outside the setback envelope may encroach into statutory setbacks or neighboring plots.",
                        affected_elements=[r.to_element()],
                        floor_index=fl.floor_index,
                        measured_value=f"{r.x:.2f},{r.y:.2f} ({r.width_m:.2f}×{r.depth_m:.2f} m)",
                        expected_requirement=f"within {fl.env_w:.2f} × {fl.env_d:.2f} m",
                        suggested_action="Trim or reposition the room inside the floor envelope boundary.",
                        verification_basis="geometric_validation",
                        confidence_status="verified_geometry",
                    )
                )
    if checked > 0 and not findings:
        findings.append(
            ValidationFinding(
                finding_id=make_finding_id("CONF-ROOM-OUT-OF-ENVELOPE", None, ["envelope"], str(checked)),
                rule_id="CONF-ROOM-OUT-OF-ENVELOPE",
                category="conflicts",
                severity="PASS",
                title="All rooms contained within floor envelope",
                explanation=f"All {checked} room footprint(s) lie inside their floor envelope within ±{tol:.2f} m.",
                measured_value=f"{checked}/{checked} contained",
                verification_basis="geometric_validation",
                confidence_status="verified_geometry",
            )
        )
    return findings


def _rule_wall_intersections(ctx: ValidationContext) -> List[ValidationFinding]:
    """Detect non-endpoint crossing intersections between canonical walls."""
    findings: List[ValidationFinding] = []
    tol = ctx.config.wall_intersection_tol_m
    walls_checked = 0
    for fl in ctx.floors:
        # Use wall_graph walls if available; else canonical walls derived from rooms
        segs: List[Tuple[str, LineString, Tuple[float, float, float, float]]] = []
        raw_walls = (fl.wall_graph or {}).get("walls") if fl.wall_graph else None
        source_walls = raw_walls if isinstance(raw_walls, list) and raw_walls else fl.canonical_walls
        for w in source_walls:
            if not isinstance(w, dict):
                continue
            x1 = _safe_float(w.get("x1"), None)
            y1 = _safe_float(w.get("y1"), None)
            x2 = _safe_float(w.get("x2"), None)
            y2 = _safe_float(w.get("y2"), None)
            if None in (x1, y1, x2, y2):
                continue
            wid = str(w.get("wall_id", "W"))
            if abs(x2 - x1) < tol and abs(y2 - y1) < tol:  # type: ignore[operator]
                continue
            segs.append((wid, LineString([(x1, y1), (x2, y2)]), (x1, y1, x2, y2)))  # type: ignore[arg-type]
        walls_checked += len(segs)

        for i in range(len(segs)):
            id1, l1, s1 = segs[i]
            for j in range(i + 1, len(segs)):
                id2, l2, s2 = segs[j]
                if not l1.crosses(l2):
                    continue
                pt = l1.intersection(l2)
                if pt.geom_type != "Point":
                    continue
                # Verify it is a genuine interior crossing away from both segment endpoints
                near_end = False
                for (ex, ey) in ((s1[0], s1[1]), (s1[2], s1[3]), (s2[0], s2[1]), (s2[2], s2[3])):
                    if abs(pt.x - ex) <= tol and abs(pt.y - ey) <= tol:
                        near_end = True
                        break
                if near_end:
                    continue
                findings.append(
                    ValidationFinding(
                        finding_id=make_finding_id("CONF-WALL-INTERSECTION", fl.floor_index, [id1, id2], f"{pt.x:.2f},{pt.y:.2f}"),
                        rule_id="CONF-WALL-INTERSECTION",
                        category="conflicts",
                        severity="ERROR",
                        title=f"Intersecting wall segments: {id1} × {id2}",
                        explanation=(
                            f"Wall '{id1}' crosses wall '{id2}' at ({pt.x:.2f}, {pt.y:.2f}) m on Level "
                            f"F{fl.floor_index} away from a corner/T-junction."
                        ),
                        why_it_matters="Crossing wall centerlines indicate misaligned partitions or overlapping room definitions.",
                        affected_elements=[
                            AffectedElement(element_id=id1, element_type="wall", label=f"Wall {id1}", floor_index=fl.floor_index, segment=s1),
                            AffectedElement(element_id=id2, element_type="wall", label=f"Wall {id2}", floor_index=fl.floor_index, segment=s2),
                        ],
                        floor_index=fl.floor_index,
                        measured_value=f"crossing at ({pt.x:.2f}, {pt.y:.2f}) m",
                        expected_requirement="clean corner/T-junction joins",
                        suggested_action="Split intersecting wall segments at junctions or fix overlapping room boundaries.",
                        verification_basis="geometric_validation",
                        confidence_status="verified_geometry",
                    )
                )
    if walls_checked > 0 and not findings:
        findings.append(
            ValidationFinding(
                finding_id=make_finding_id("CONF-WALL-INTERSECTION", None, ["walls"], str(walls_checked)),
                rule_id="CONF-WALL-INTERSECTION",
                category="conflicts",
                severity="PASS",
                title="No crossing wall-segment conflicts",
                explanation=f"Evaluated {walls_checked} wall segment(s) with zero illegal mid-span crossings.",
                measured_value=f"{walls_checked} walls checked",
                verification_basis="geometric_validation",
                confidence_status="verified_geometry",
            )
        )
    return findings


def _rule_opening_conflicts(ctx: ValidationContext) -> List[ValidationFinding]:
    """Detect overlapping doors/windows, interior-hosted windows, and window/room mismatches."""
    findings: List[ValidationFinding] = []
    tol = ctx.config.boundary_tolerance_m
    total_openings = 0

    for fl in ctx.floors:
        # 1. Opening overlaps reported by canonical wall bindings
        for key, bind in sorted(fl.opening_bindings.items()):
            total_openings += 1
            oid = bind["opening_id"]
            kind = bind["kind"]
            elem = None
            if kind == "door":
                dobj = next((d for d in fl.doors if d.door_id == oid), None)
                elem = dobj.to_element() if dobj else None
            else:
                wobj = next((w for w in fl.windows if w.window_id == oid), None)
                elem = wobj.to_element() if wobj else None

            if not bind.get("bound"):
                findings.append(
                    ValidationFinding(
                        finding_id=make_finding_id("CONF-UNHOSTED-OPENING", fl.floor_index, [f"{kind}:{oid}"]),
                        rule_id="CONF-UNHOSTED-OPENING",
                        category="conflicts",
                        severity="ERROR",
                        title=f"Unhosted {kind}: {oid}",
                        explanation=f"{kind.title()} '{oid}' on Level F{fl.floor_index} cannot be bound to any canonical wall segment.",
                        why_it_matters="Floating or detached openings cannot be built and indicate mismatched opening coordinates.",
                        affected_elements=[elem] if elem else [],
                        floor_index=fl.floor_index,
                        measured_value="no host wall",
                        expected_requirement="hosted on valid wall segment",
                        suggested_action="Re-host this opening within an existing wall segment with proper end margins.",
                        verification_basis="geometric_validation",
                        confidence_status="verified_geometry",
                    )
                )
            elif bind.get("overlap"):
                findings.append(
                    ValidationFinding(
                        finding_id=make_finding_id("CONF-OPENING-OVERLAP", fl.floor_index, [f"{kind}:{oid}"]),
                        rule_id="CONF-OPENING-OVERLAP",
                        category="conflicts",
                        severity="ERROR",
                        title=f"Overlapping openings on wall {bind.get('wall_id')}",
                        explanation=(
                            f"{kind.title()} '{oid}' overlaps another door or window along wall "
                            f"'{bind.get('wall_id')}' on Level F{fl.floor_index}."
                        ),
                        why_it_matters="Overlapping doors and windows cannot coexist physically within the same wall span.",
                        affected_elements=[elem] if elem else [],
                        floor_index=fl.floor_index,
                        measured_value="span overlap detected",
                        expected_requirement="disjoint spans along host wall",
                        suggested_action="Slide one opening into a free wall span or reduce opening widths to maintain clear jamb piers.",
                        verification_basis="geometric_validation",
                        confidence_status="verified_geometry",
                    )
                )

        # 2. Windows on interior walls or detached from their declared room
        for w in fl.windows:
            if fl.env_w > 0 and fl.env_d > 0 and not is_segment_on_envelope(w.segment, fl, tol=tol):
                findings.append(
                    ValidationFinding(
                        finding_id=make_finding_id("CONF-WINDOW-INTERIOR", fl.floor_index, [w.window_id]),
                        rule_id="CONF-WINDOW-INTERIOR",
                        category="conflicts",
                        severity="ERROR",
                        title=f"Window '{w.window_id}' placed off exterior envelope",
                        explanation=(
                            f"Window '{w.window_id}' (room '{w.room_id}') on Level F{fl.floor_index} does not lie "
                            "on an exterior wall perimeter."
                        ),
                        why_it_matters="Exterior windows placed on interior partitions do not open to outdoor light or air.",
                        affected_elements=[w.to_element()],
                        floor_index=fl.floor_index,
                        measured_value="interior / off-perimeter",
                        expected_requirement="exterior envelope wall",
                        suggested_action="Relocate the window to the room's exterior envelope wall or remove invalid internal glazing.",
                        verification_basis="geometric_validation",
                        confidence_status="verified_geometry",
                    )
                )
            rm = fl.room_by_id.get(w.room_id)
            if rm is not None and not is_segment_on_room_wall(w.segment, rm, tol=tol):
                findings.append(
                    ValidationFinding(
                        finding_id=make_finding_id("CONF-WINDOW-ROOM-MISMATCH", fl.floor_index, [w.window_id, rm.room_id]),
                        rule_id="CONF-WINDOW-ROOM-MISMATCH",
                        category="conflicts",
                        severity="WARNING",
                        title=f"Window '{w.window_id}' misaligned with {rm.room_name}",
                        explanation=(
                            f"Window '{w.window_id}' declares room '{rm.room_id}' on Level F{fl.floor_index}, "
                            "but its segment does not sit on that room's boundary."
                        ),
                        why_it_matters="Mismatched window references produce incorrect room ventilation schedules and CAD tags.",
                        affected_elements=[w.to_element(), rm.to_element()],
                        floor_index=fl.floor_index,
                        suggested_action="Rebind the window to the room whose exterior wall actually hosts it.",
                        verification_basis="geometric_validation",
                        confidence_status="verified_geometry",
                    )
                )

    if total_openings > 0 and not findings:
        findings.append(
            ValidationFinding(
                finding_id=make_finding_id("CONF-OPENING-OVERLAP", None, ["openings"], str(total_openings)),
                rule_id="CONF-OPENING-OVERLAP",
                category="conflicts",
                severity="PASS",
                title="All openings validly hosted with zero overlaps",
                explanation=f"Checked {total_openings} door and window opening(s) for valid host walls, exterior alignment, and disjoint spans.",
                measured_value=f"{total_openings} openings checked",
                verification_basis="geometric_validation",
                confidence_status="verified_geometry",
            )
        )
    return findings


def _rule_duplicate_ids(ctx: ValidationContext) -> List[ValidationFinding]:
    findings: List[ValidationFinding] = []
    for fl in ctx.floors:
        if fl.duplicate_room_ids:
            for dup in sorted(set(fl.duplicate_room_ids)):
                findings.append(
                    ValidationFinding(
                        finding_id=make_finding_id("CONF-DUPLICATE-ROOM-ID", fl.floor_index, [dup]),
                        rule_id="CONF-DUPLICATE-ROOM-ID",
                        category="conflicts",
                        severity="ERROR",
                        title=f"Duplicate room identifier: {dup}",
                        explanation=f"Room ID '{dup}' appears more than once on Level F{fl.floor_index}.",
                        why_it_matters="Duplicate IDs break door/window binding, room schedules, and highlight mapping.",
                        affected_elements=[AffectedElement(element_id=dup, element_type="room", label=dup, floor_index=fl.floor_index)],
                        floor_index=fl.floor_index,
                        suggested_action="Assign unique room IDs per floor plate.",
                        verification_basis="geometric_validation",
                        confidence_status="verified_geometry",
                    )
                )
    return findings


CONFLICT_RULES: List[ValidationRuleSpec] = [
    ValidationRuleSpec("CONF-ROOM-OVERLAP", "conflicts", "Overlapping room geometries", _rule_room_overlaps),
    ValidationRuleSpec("CONF-ROOM-OUT-OF-ENVELOPE", "conflicts", "Envelope containment", _rule_envelope_containment),
    ValidationRuleSpec("CONF-WALL-INTERSECTION", "conflicts", "Crossing wall intersections", _rule_wall_intersections),
    ValidationRuleSpec("CONF-OPENING-OVERLAP", "conflicts", "Unhosted & overlapping openings", _rule_opening_conflicts),
    ValidationRuleSpec("CONF-DUPLICATE-ROOM-ID", "conflicts", "Duplicate room identifiers", _rule_duplicate_ids),
]
