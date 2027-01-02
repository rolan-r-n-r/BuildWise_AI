"""Category B: Corridor, Circulation, Connectivity & Dead-End Validation Rules."""
from __future__ import annotations

from collections import deque
from typing import List, Set

from shapely.geometry import box as shp_box

from app.schemas.design_validation import AffectedElement, ValidationFinding
from app.services.floorplan.validation.context import ValidationContext
from app.services.floorplan.validation.registry import (
    ValidationRuleSpec,
    apply_strictness_severity,
    make_finding_id,
)

_CIRC_KEYWORDS = ("corridor", "passage", "hallway", "spine", "catwalk", "lobby")
_LEAF_EXEMPT_KEYWORDS = ("bath", "toilet", "wc", "powder", "store", "utility", "puja", "prayer", "server", "electrical", "linen", "chase", "balcony", "terrace")


def _is_corridor_space(room_id: str, zone_category: str) -> bool:
    rid = room_id.lower()
    if any(k in rid for k in ("stair", "lift")):
        return False
    return zone_category == "circulation" and any(k in rid for k in _CIRC_KEYWORDS)


def _rule_corridor_width(ctx: ValidationContext) -> List[ValidationFinding]:
    findings: List[ValidationFinding] = []
    checked = 0
    min_w = ctx.config.min_corridor_width_m
    for fl in ctx.floors:
        for room in fl.rooms:
            if not _is_corridor_space(room.room_id, room.zone_category):
                continue
            checked += 1
            width = room.clear_width_m if room.clear_width_m is not None else room.short_side_m
            if room.clear_width_m is not None and room.clear_depth_m is not None:
                width = min(room.clear_width_m, room.clear_depth_m)
            if width + 0.02 < min_w:
                base_sev = "ERROR" if ctx.config.accessibility_mandatory or width < min_w * 0.85 else "WARNING"
                sev = apply_strictness_severity(base_sev, ctx.config.strictness_profile)
                findings.append(
                    ValidationFinding(
                        finding_id=make_finding_id("CIRC-CORRIDOR-WIDTH", fl.floor_index, [room.room_id], f"{width:.2f}"),
                        rule_id="CIRC-CORRIDOR-WIDTH",
                        category="circulation",
                        severity=sev,
                        title=f"Narrow circulation width in {room.room_name}",
                        explanation=(
                            f"{room.room_name} ({room.room_id}) on Level F{fl.floor_index} provides {width:.2f} m "
                            f"width, below the configured {ctx.building_typology} minimum of {min_w:.2f} m."
                        ),
                        why_it_matters="Insufficient passage width restricts furniture movement, wheelchair turning, and emergency egress.",
                        affected_elements=[room.to_element()],
                        floor_index=fl.floor_index,
                        measured_value=f"{width:.2f} m",
                        expected_requirement=f">= {min_w:.2f} m",
                        suggested_action=f"Widen {room.room_name} to at least {min_w:.2f} m clear width by trimming adjacent secondary room depths.",
                        verification_basis="configured_requirement",
                        confidence_status="configured_baseline",
                        source_citation="NBC 2016 Part 3 Table 1 / Part 4 Cl 4.5 (reference baseline)",
                    )
                )
    if checked > 0 and not findings:
        findings.append(
            ValidationFinding(
                finding_id=make_finding_id("CIRC-CORRIDOR-WIDTH", None, ["corridors"], str(checked)),
                rule_id="CIRC-CORRIDOR-WIDTH",
                category="circulation",
                severity="PASS",
                title="Corridor and lobby widths satisfy configured minimum",
                explanation=f"All {checked} circulation corridor/lobby space(s) meet the {min_w:.2f} m width requirement.",
                measured_value=f"{checked}/{checked} passages",
                expected_requirement=f">= {min_w:.2f} m",
                verification_basis="configured_requirement",
                confidence_status="configured_baseline",
            )
        )
    return findings


def _rule_reachability(ctx: ValidationContext) -> List[ValidationFinding]:
    findings: List[ValidationFinding] = []
    disconnected_total = 0
    floors_checked = 0
    for fl in ctx.floors:
        if not fl.rooms:
            continue
        floors_checked += 1
        # Upper floors in a duplex variant may be entered via internal unit_stair
        if fl.floor_index == 0 and fl.door_adj.get("exterior"):
            roots: Set[str] = {"exterior"}
        else:
            roots = {
                r.room_id for r in fl.rooms
                if r.is_vertical_core or r.zone_category == "circulation" or "stair" in r.room_id.lower() or "lobby" in r.room_id.lower()
            }
            if ctx.is_duplex_variant and fl.floor_index % 2 == 1:
                roots |= {r.room_id for r in fl.rooms if (r.space_type_id or "") == "unit_stair"}
            if not roots and fl.door_adj.get("exterior"):
                roots = {"exterior"}
        if not roots:
            findings.append(
                ValidationFinding(
                    finding_id=make_finding_id("CIRC-REACHABILITY", fl.floor_index, [f"floor_{fl.floor_index}"]),
                    rule_id="CIRC-REACHABILITY",
                    category="circulation",
                    severity="WARNING",
                    title=f"No circulation root found on Level F{fl.floor_index}",
                    explanation=(
                        f"Level F{fl.floor_index} has no exterior entrance door, vertical stair core, or lobby node "
                        "to seed reachability verification."
                    ),
                    why_it_matters="Without an entry or stair node, circulation connectivity cannot be confirmed.",
                    affected_elements=[AffectedElement(element_id=f"floor_{fl.floor_index}", element_type="floor", label=fl.floor_name, floor_index=fl.floor_index)],
                    floor_index=fl.floor_index,
                    suggested_action="Add an exterior entry door on ground level or ensure the stair core reaches this storey.",
                    verification_basis="geometric_validation",
                    confidence_status="not_evaluable",
                )
            )
            continue

        visited = set(roots)
        queue = deque(roots)
        while queue:
            cur = queue.popleft()
            for nxt in sorted(fl.door_adj.get(cur, ())):
                if nxt not in visited:
                    visited.add(nxt)
                    queue.append(nxt)

        for room in fl.rooms:
            if room.room_id in visited:
                continue
            rid_lc = room.room_id.lower()
            if "chase" in rid_lc or "shaft" in rid_lc:
                continue
            disconnected_total += 1
            findings.append(
                ValidationFinding(
                    finding_id=make_finding_id("CIRC-REACHABILITY", fl.floor_index, [room.room_id]),
                    rule_id="CIRC-REACHABILITY",
                    category="circulation",
                    severity="ERROR",
                    title=f"Disconnected room: {room.room_name}",
                    explanation=(
                        f"{room.room_name} ({room.room_id}) on Level F{fl.floor_index} is unreachable via doors "
                        "from the floor entry / vertical circulation core."
                    ),
                    why_it_matters="Every occupied room must connect to a continuous exit route; isolated rooms are functionally unusable and unsafe.",
                    affected_elements=[room.to_element()],
                    floor_index=fl.floor_index,
                    measured_value="unreachable",
                    expected_requirement="connected to entry / stair core",
                    suggested_action=f"Add a doorway connecting {room.room_name} to an adjacent corridor, lobby, or parent room.",
                    verification_basis="geometric_validation",
                    confidence_status="verified_geometry",
                    source_citation="Graph BFS reachability check over modeled door openings",
                )
            )

    if floors_checked > 0 and disconnected_total == 0 and not findings:
        findings.append(
            ValidationFinding(
                finding_id=make_finding_id("CIRC-REACHABILITY", None, ["all_floors"], str(floors_checked)),
                rule_id="CIRC-REACHABILITY",
                category="circulation",
                severity="PASS",
                title="All rooms reachable from circulation roots",
                explanation=f"BFS door-graph traversal reached every modeled room across {floors_checked} floor(s).",
                measured_value=f"{floors_checked}/{floors_checked} floors connected",
                expected_requirement="100% reachability",
                verification_basis="geometric_validation",
                confidence_status="verified_geometry",
            )
        )
    return findings


def _rule_dead_ends_and_passthrough(ctx: ValidationContext) -> List[ValidationFinding]:
    findings: List[ValidationFinding] = []
    for fl in ctx.floors:
        for room in fl.rooms:
            rid_lc = room.room_id.lower()
            # Long blind corridor check
            if _is_corridor_space(room.room_id, room.zone_category):
                neighbors = [n for n in fl.door_adj.get(room.room_id, ()) if n in fl.room_by_id or n == "exterior"]
                if len(neighbors) <= 1 and room.long_side_m > ctx.config.max_blind_corridor_m:
                    sev = apply_strictness_severity("WARNING", ctx.config.strictness_profile)
                    findings.append(
                        ValidationFinding(
                            finding_id=make_finding_id("CIRC-DEAD-END", fl.floor_index, [room.room_id], f"{room.long_side_m:.2f}"),
                            rule_id="CIRC-DEAD-END",
                            category="circulation",
                            severity=sev,
                            title=f"Long dead-end corridor: {room.room_name}",
                            explanation=(
                                f"{room.room_name} ({room.room_id}) connects to only {len(neighbors)} space(s) "
                                f"and runs {room.long_side_m:.2f} m (threshold {ctx.config.max_blind_corridor_m:.2f} m)."
                            ),
                            why_it_matters="Long single-ended corridors increase dead floor area and egress risk during emergencies.",
                            affected_elements=[room.to_element()],
                            floor_index=fl.floor_index,
                            measured_value=f"{room.long_side_m:.2f} m (degree {len(neighbors)})",
                            expected_requirement=f"<= {ctx.config.max_blind_corridor_m:.2f} m",
                            suggested_action="Shorten the corridor, convert the end pocket to usable room area, or add a second exit connection.",
                            verification_basis="best_practice",
                            confidence_status="verified_geometry",
                        )
                    )
            # Bedroom used as pass-through between unrelated rooms
            is_bedroom = "bed" in (room.space_type_id or "").lower() or ("bed" in rid_lc and "bath" not in rid_lc)
            if is_bedroom:
                non_private_neighbors = [
                    n for n in sorted(fl.door_adj.get(room.room_id, ()))
                    if n in fl.room_by_id
                    and not fl.room_by_id[n].is_sanitary
                    and fl.room_by_id[n].zone_category not in ("circulation", "terrace")
                    and not any(k in n.lower() for k in ("balcony", "wardrobe", "dressing", "utility", "store"))
                ]
                if len(non_private_neighbors) >= 2:
                    elems = [room.to_element()] + [fl.room_by_id[n].to_element() for n in non_private_neighbors[:3]]
                    findings.append(
                        ValidationFinding(
                            finding_id=make_finding_id("CIRC-BEDROOM-PASSTHROUGH", fl.floor_index, [room.room_id]),
                            rule_id="CIRC-BEDROOM-PASSTHROUGH",
                            category="circulation",
                            severity=apply_strictness_severity("WARNING", ctx.config.strictness_profile),
                            title=f"Bedroom acts as pass-through: {room.room_name}",
                            explanation=(
                                f"{room.room_name} ({room.room_id}) links directly to {len(non_private_neighbors)} "
                                f"non-ancillary rooms ({', '.join(non_private_neighbors)}), compromising bedroom privacy."
                            ),
                            why_it_matters="Bedrooms should be terminal private spaces, not circulation conduits between other rooms.",
                            affected_elements=elems,
                            floor_index=fl.floor_index,
                            measured_value=f"{len(non_private_neighbors)} pass-through doors",
                            expected_requirement="<= 1 primary access door (plus ensuite/balcony)",
                            suggested_action="Reroute adjacent room access through a shared corridor or lobby instead of through this bedroom.",
                            verification_basis="best_practice",
                            confidence_status="verified_geometry",
                        )
                    )
    if not findings and any(fl.rooms for fl in ctx.floors):
        findings.append(
            ValidationFinding(
                finding_id=make_finding_id("CIRC-DEAD-END", None, ["circulation"]),
                rule_id="CIRC-DEAD-END",
                category="circulation",
                severity="PASS",
                title="No dead-end corridors or bedroom pass-throughs",
                explanation="Circulation graph shows no excessive blind corridors or bedrooms acting as through-corridors.",
                verification_basis="geometric_validation",
                confidence_status="verified_geometry",
            )
        )
    return findings


def _rule_door_corridor_obstruction(ctx: ValidationContext) -> List[ValidationFinding]:
    findings: List[ValidationFinding] = []
    checked = 0
    for fl in ctx.floors:
        corridors = [r for r in fl.rooms if _is_corridor_space(r.room_id, r.zone_category)]
        if not corridors:
            continue
        for d in fl.doors:
            if d.door_type in ("sliding", "dock_shutter"):
                continue
            arc = fl.swing_polys.get(d.door_id)
            if arc is None or arc.area < 0.01:
                continue
            checked += 1
            for corr in corridors:
                cbox = fl.room_boxes.get(corr.room_id)
                if cbox is None or not arc.intersects(cbox):
                    continue
                ov = arc.intersection(cbox).area
                if ov <= 0.05:
                    continue
                # If a door swings into a corridor not even connected to it, always flag;
                # if it swings into its own narrow corridor and leaves < corridor_door_min_clear_m, flag.
                not_endpoint = corr.room_id not in (d.from_room, d.to_room)
                remaining_clear = corr.short_side_m - d.width_m
                if not_endpoint or remaining_clear < ctx.config.corridor_door_min_clear_m - 0.02:
                    elems = [d.to_element(), corr.to_element()]
                    findings.append(
                        ValidationFinding(
                            finding_id=make_finding_id("CIRC-DOOR-OBSTRUCTION", fl.floor_index, [d.door_id, corr.room_id], f"{ov:.2f}"),
                            rule_id="CIRC-DOOR-OBSTRUCTION",
                            category="circulation",
                            severity=apply_strictness_severity("WARNING", ctx.config.strictness_profile),
                            title=f"Door swing encroaches on {corr.room_name}",
                            explanation=(
                                f"Swing arc of door '{d.door_id}' ({d.width_m:.2f} m) overlaps {corr.room_name} "
                                f"by {ov:.2f} m²"
                                + (
                                    f", leaving ~{max(0.0, remaining_clear):.2f} m nominal width."
                                    if not not_endpoint
                                    else " even though it does not connect to that corridor."
                                )
                            ),
                            why_it_matters="Doors swinging into narrow passages obstruct evacuation routes and create collision hazards.",
                            affected_elements=elems,
                            floor_index=fl.floor_index,
                            measured_value=f"{ov:.2f} m² swing overlap",
                            expected_requirement=f">= {ctx.config.corridor_door_min_clear_m:.2f} m clear passage",
                            suggested_action="Reverse the door hinge to swing inward into the served room, or convert to a sliding/pocket door.",
                            verification_basis="geometric_validation",
                            confidence_status="verified_geometry",
                            source_citation="NBC 2016 Part 3 Cl 12.18.2 swing-obstruction check",
                        )
                    )
    if checked > 0 and not findings:
        findings.append(
            ValidationFinding(
                finding_id=make_finding_id("CIRC-DOOR-OBSTRUCTION", None, ["doors"], str(checked)),
                rule_id="CIRC-DOOR-OBSTRUCTION",
                category="circulation",
                severity="PASS",
                title="No door swings obstruct corridors",
                explanation=f"Checked {checked} hinged door swing arc(s) against circulation corridors with no clearance obstructions.",
                measured_value=f"{checked}/{checked} swings clear",
                verification_basis="geometric_validation",
                confidence_status="verified_geometry",
            )
        )
    return findings


def _rule_circulation_ratio(ctx: ValidationContext) -> List[ValidationFinding]:
    total = 0.0
    circ = 0.0
    for fl in ctx.floors:
        for r in fl.rooms:
            if r.zone_category == "terrace":
                continue
            total += r.area_sqm
            if r.zone_category == "circulation":
                circ += r.area_sqm
    if total <= 0.0:
        return []
    pct = round((circ / total) * 100.0, 1)
    if pct > ctx.config.max_corridor_ratio_pct:
        return [
            ValidationFinding(
                finding_id=make_finding_id("CIRC-RATIO", None, ["building"], f"{pct:.1f}"),
                rule_id="CIRC-RATIO",
                category="circulation",
                severity="INFO",
                title="High circulation-to-floor area ratio",
                explanation=(
                    f"Circulation and core spaces consume {circ:.1f} m² of {total:.1f} m² ({pct:.1f}%), "
                    f"above the {ctx.config.max_corridor_ratio_pct:.0f}% planning target."
                ),
                why_it_matters="Excessive circulation lowers net usable carpet efficiency and raises cost per usable square metre.",
                measured_value=f"{pct:.1f}% ({circ:.1f}/{total:.1f} m²)",
                expected_requirement=f"<= {ctx.config.max_corridor_ratio_pct:.0f}%",
                suggested_action="Consolidate lobby/corridor runs or absorb redundant passage area into adjacent primary rooms.",
                verification_basis="best_practice",
                confidence_status="heuristic_advisory",
            )
        ]
    return [
        ValidationFinding(
            finding_id=make_finding_id("CIRC-RATIO", None, ["building"], f"{pct:.1f}"),
            rule_id="CIRC-RATIO",
            category="circulation",
            severity="PASS",
            title="Circulation efficiency within target band",
            explanation=f"Circulation spaces occupy {pct:.1f}% of enclosed area ({circ:.1f}/{total:.1f} m²).",
            measured_value=f"{pct:.1f}%",
            expected_requirement=f"<= {ctx.config.max_corridor_ratio_pct:.0f}%",
            verification_basis="best_practice",
            confidence_status="heuristic_advisory",
        )
    ]


CIRCULATION_RULES: List[ValidationRuleSpec] = [
    ValidationRuleSpec("CIRC-CORRIDOR-WIDTH", "circulation", "Corridor & lobby widths", _rule_corridor_width),
    ValidationRuleSpec("CIRC-REACHABILITY", "circulation", "BFS room reachability", _rule_reachability),
    ValidationRuleSpec("CIRC-DEAD-END", "circulation", "Dead-end corridors & bedroom pass-through", _rule_dead_ends_and_passthrough),
    ValidationRuleSpec("CIRC-DOOR-OBSTRUCTION", "circulation", "Door swing interference with corridors", _rule_door_corridor_obstruction),
    ValidationRuleSpec("CIRC-RATIO", "circulation", "Circulation area ratio", _rule_circulation_ratio),
]
