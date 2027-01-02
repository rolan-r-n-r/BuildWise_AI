"""Category F: Room Adjacency, Functional Zoning & Vertical Stacking Rules."""
from __future__ import annotations

from collections import deque
from typing import Dict, List, Set

from app.schemas.design_validation import ValidationFinding
from app.services.floorplan.ontology import ONTOLOGY
from app.services.floorplan.validation.context import NormalizedRoom, ValidationContext
from app.services.floorplan.validation.registry import (
    ValidationRuleSpec,
    apply_strictness_severity,
    make_finding_id,
)


def _matches_role(room: NormalizedRoom, role: str) -> bool:
    role_lc = role.lower().strip()
    sid = (room.space_type_id or "").lower()
    rid = room.room_id.lower()
    if sid == role_lc:
        return True
    if role_lc == "bedroom":
        return "bed" in sid or ("bed" in rid and "bath" not in rid)
    if role_lc == "bathroom":
        return room.is_sanitary
    if role_lc == "kitchen":
        return "kitchen" in sid or "kitchen" in rid
    if role_lc == "dining":
        return "dining" in sid or "dining" in rid
    if role_lc == "living":
        return "living" in sid or "living" in rid
    return sid == role_lc or role_lc in rid


def _same_unit(a: NormalizedRoom, b: NormalizedRoom) -> bool:
    if a.unit_id and b.unit_id:
        return a.unit_id == b.unit_id
    return True


def _rule_forbidden_walls_and_doors(ctx: ValidationContext) -> List[ValidationFinding]:
    findings: List[ValidationFinding] = []
    pairs_checked = 0
    for fl in ctx.floors:
        for (aid, bid), shared_len in sorted(fl.shared_walls.items()):
            ra = fl.room_by_id.get(aid)
            rb = fl.room_by_id.get(bid)
            if not ra or not rb:
                continue
            sa = ra.space_type_id or aid
            sb = rb.space_type_id or bid
            pairs_checked += 1
            if ONTOLOGY.is_forbidden_wall(sa, sb):
                findings.append(
                    ValidationFinding(
                        finding_id=make_finding_id("ADJ-FORBIDDEN-WALL", fl.floor_index, [aid, bid], f"{shared_len:.2f}"),
                        rule_id="ADJ-FORBIDDEN-WALL",
                        category="adjacency",
                        severity="ERROR",
                        title=f"Forbidden shared wall: {ra.room_name} / {rb.room_name}",
                        explanation=(
                            f"{ra.room_name} ({aid}) and {rb.room_name} ({bid}) share {shared_len:.2f} m of wall "
                            f"on Level F{fl.floor_index}, which violates ontology hygiene/zoning rules."
                        ),
                        why_it_matters="Separating sanitation/foul walls from food-prep or sacred spaces protects hygiene and functional acceptability.",
                        affected_elements=[ra.to_element(), rb.to_element()],
                        floor_index=fl.floor_index,
                        measured_value=f"{shared_len:.2f} m shared wall",
                        expected_requirement="0.00 m shared wall",
                        suggested_action="Insert a buffer space (store/utility/corridor) or relocate one of the conflicting rooms.",
                        verification_basis="geometric_validation",
                        confidence_status="verified_geometry",
                        source_citation="ONTOLOGY forbidden-wall relation algebra (HYG-01 / HYG-02)",
                    )
                )

        # Direct door opening between forbidden pairs
        for d in fl.doors:
            ra = fl.room_by_id.get(d.from_room)
            rb = fl.room_by_id.get(d.to_room)
            if not ra or not rb:
                continue
            sa = ra.space_type_id or ra.room_id
            sb = rb.space_type_id or rb.room_id
            if ONTOLOGY.is_forbidden_door_facing(sa, sb):
                findings.append(
                    ValidationFinding(
                        finding_id=make_finding_id("ADJ-FORBIDDEN-DOOR", fl.floor_index, [d.door_id, ra.room_id, rb.room_id]),
                        rule_id="ADJ-FORBIDDEN-DOOR",
                        category="adjacency",
                        severity=apply_strictness_severity("WARNING", ctx.config.strictness_profile),
                        title=f"Discouraged direct door connection: {ra.room_name} ↔ {rb.room_name}",
                        explanation=(
                            f"Door '{d.door_id}' directly connects '{ra.room_id}' and '{rb.room_id}' on Level "
                            f"F{fl.floor_index}, violating ontology door-facing separation rules."
                        ),
                        why_it_matters="Direct sightlines and airflow between conflicting zones reduce privacy and sanitation separation.",
                        affected_elements=[d.to_element(), ra.to_element(), rb.to_element()],
                        floor_index=fl.floor_index,
                        suggested_action="Route the doorway via a vestibule, corridor, or lobby buffer.",
                        verification_basis="configured_requirement",
                        confidence_status="verified_geometry",
                        source_citation="ONTOLOGY forbidden-door relation algebra",
                    )
                )

    if pairs_checked > 0 and not findings:
        findings.append(
            ValidationFinding(
                finding_id=make_finding_id("ADJ-FORBIDDEN-WALL", None, ["adjacency"], str(pairs_checked)),
                rule_id="ADJ-FORBIDDEN-WALL",
                category="adjacency",
                severity="PASS",
                title="Zero forbidden wall or door adjacencies",
                explanation=f"Evaluated {pairs_checked} shared wall pair(s) against ontology separation rules with zero violations.",
                measured_value=f"{pairs_checked} pairs checked",
                verification_basis="geometric_validation",
                confidence_status="verified_geometry",
            )
        )
    return findings


def _door_hops(adj: Dict[str, Set[str]], start: str, targets: Set[str]) -> int:
    if start in targets:
        return 0
    visited = {start}
    q: deque[tuple[str, int]] = deque([(start, 0)])
    while q:
        cur, dist = q.popleft()
        if dist >= 6:
            break
        for nxt in sorted(adj.get(cur, ())):
            if nxt in targets:
                return dist + 1
            if nxt not in visited:
                visited.add(nxt)
                q.append((nxt, dist + 1))
    return 999


def _rule_configured_adjacencies(ctx: ValidationContext) -> List[ValidationFinding]:
    """Evaluate configurable functional relationship rules from DesignValidationConfig."""
    findings: List[ValidationFinding] = []
    if not ctx.config.adjacency_rules:
        return findings

    all_rooms = [r for fl in ctx.floors for r in fl.rooms]
    rules_checked = 0

    for rule in ctx.config.adjacency_rules:
        # Check presence across building; evaluate per floor where both space roles occur
        has_a = any(_matches_role(r, rule.room_type_a) for r in all_rooms)
        has_b = any(_matches_role(r, rule.room_type_b) for r in all_rooms)
        if not (has_a and has_b):
            continue
        rules_checked += 1

        for fl in ctx.floors:
            group_a = [r for r in fl.rooms if _matches_role(r, rule.room_type_a)]
            group_b = [r for r in fl.rooms if _matches_role(r, rule.room_type_b)]
            if not group_a or not group_b:
                continue

            for ra in group_a:
                compatible_b = [rb for rb in group_b if rb.room_id != ra.room_id and _same_unit(ra, rb)]
                if not compatible_b:
                    continue
                shared_with_b = [
                    rb for rb in compatible_b
                    if (ra.room_id, rb.room_id) in fl.shared_walls or (rb.room_id, ra.room_id) in fl.shared_walls
                ]
                min_hops = min(
                    (_door_hops(fl.door_adj, ra.room_id, {rb.room_id}) for rb in compatible_b),
                    default=999,
                )

                if rule.relationship in ("required_adjacent", "preferred_adjacent"):
                    satisfied = bool(shared_with_b) or (rule.relationship == "preferred_adjacent" and min_hops <= 2)
                    if not satisfied:
                        findings.append(
                            ValidationFinding(
                                finding_id=make_finding_id(f"ADJ-{rule.rule_key.upper()}", fl.floor_index, [ra.room_id]),
                                rule_id=f"ADJ-{rule.rule_key.upper()}",
                                category="adjacency",
                                severity=rule.severity_on_violation,
                                title=f"Relationship check: {rule.room_type_a} ↔ {rule.room_type_b}",
                                explanation=(
                                    f"On Level F{fl.floor_index}, {ra.room_name} ({ra.room_id}) is not "
                                    + ("directly adjacent to " if rule.relationship == "required_adjacent" else "closely linked to ")
                                    + f"any {rule.room_type_b} (door hops: {'unreachable' if min_hops == 999 else min_hops})."
                                ),
                                why_it_matters=rule.rationale or "Configured functional relationship improves daily workflow and usability.",
                                affected_elements=[ra.to_element()] + [rb.to_element() for rb in compatible_b[:1]],
                                floor_index=fl.floor_index,
                                measured_value="not adjacent" if min_hops == 999 else f"{min_hops} door hop(s)",
                                expected_requirement=rule.relationship.replace("_", " "),
                                suggested_action=f"Reposition {ra.room_name} closer to the {rule.room_type_b} zone or provide a direct connecting doorway.",
                                verification_basis="best_practice" if rule.relationship == "preferred_adjacent" else "configured_requirement",
                                confidence_status="configured_baseline",
                                source_citation=rule.citation,
                            )
                        )
                elif rule.relationship == "discouraged_adjacent" and shared_with_b:
                    rb = shared_with_b[0]
                    findings.append(
                        ValidationFinding(
                            finding_id=make_finding_id(f"ADJ-{rule.rule_key.upper()}", fl.floor_index, [ra.room_id, rb.room_id]),
                            rule_id=f"ADJ-{rule.rule_key.upper()}",
                            category="adjacency",
                            severity=rule.severity_on_violation,
                            title=f"Discouraged adjacency: {ra.room_name} / {rb.room_name}",
                            explanation=f"{ra.room_name} and {rb.room_name} share a wall on Level F{fl.floor_index}, contrary to rule '{rule.rule_key}'.",
                            why_it_matters=rule.rationale or "Configured separation rule improves acoustic or functional privacy.",
                            affected_elements=[ra.to_element(), rb.to_element()],
                            floor_index=fl.floor_index,
                            suggested_action=f"Separate {ra.room_name} and {rb.room_name} using an intervening corridor, storage, or service buffer.",
                            verification_basis="configured_requirement",
                            confidence_status="configured_baseline",
                            source_citation=rule.citation,
                        )
                    )

    if rules_checked > 0 and not findings:
        findings.append(
            ValidationFinding(
                finding_id=make_finding_id("ADJ-FUNCTIONAL", None, ["adjacency"], str(rules_checked)),
                rule_id="ADJ-FUNCTIONAL",
                category="adjacency",
                severity="PASS",
                title="Configured functional relationships satisfied",
                explanation=f"All {rules_checked} applicable functional adjacency rule(s) are satisfied.",
                measured_value=f"{rules_checked}/{rules_checked} rules",
                verification_basis="best_practice",
                confidence_status="configured_baseline",
            )
        )
    return findings


def _rule_vertical_stacking(ctx: ValidationContext) -> List[ValidationFinding]:
    """Reuse ONTOLOGY.evaluate_vertical_stack across overlapping upper/lower rooms."""
    if len(ctx.floors) < 2:
        return []
    findings: List[ValidationFinding] = []
    checked = 0
    for idx in range(1, len(ctx.floors)):
        lower = ctx.floors[idx - 1]
        upper = ctx.floors[idx]
        for ur in upper.rooms:
            ubox = upper.room_boxes.get(ur.room_id)
            if ubox is None or ubox.area < 0.2:
                continue
            for lr in lower.rooms:
                lbox = lower.room_boxes.get(lr.room_id)
                if lbox is None or not ubox.intersects(lbox):
                    continue
                ov = ubox.intersection(lbox).area
                if ov < 0.25:
                    continue
                checked += 1
                rules = ONTOLOGY.evaluate_vertical_stack(ur.space_type_id or ur.room_id, lr.space_type_id or lr.room_id, upper_level=upper.floor_index)
                for sr in rules:
                    if sr.relation.value != "FORBIDDEN_ABOVE":
                        continue
                    findings.append(
                        ValidationFinding(
                            finding_id=make_finding_id("ADJ-VERTICAL-STACK", upper.floor_index, [ur.room_id, lr.room_id, sr.rule_id], f"{ov:.2f}"),
                            rule_id="ADJ-VERTICAL-STACK",
                            category="adjacency",
                            severity="ERROR",
                            title=f"Vertical stacking conflict: {ur.room_name} over {lr.room_name}",
                            explanation=f"On Level F{upper.floor_index}, {ur.room_name} overlaps {lr.room_name} (Level F{lower.floor_index}) by {ov:.2f} m². {sr.description}",
                            why_it_matters="Stacking wet rooms over sensitive dry spaces or terraces risks leakage and structural/hygiene issues.",
                            affected_elements=[ur.to_element(), lr.to_element()],
                            floor_index=upper.floor_index,
                            measured_value=f"{ov:.2f} m² vertical overlap",
                            expected_requirement="0.00 m² forbidden overlap",
                            suggested_action="Align wet rooms vertically above lower-floor wet rooms or dedicated service shafts.",
                            verification_basis="geometric_validation",
                            confidence_status="verified_geometry",
                            source_citation=sr.citation,
                        )
                    )
    if checked > 0 and not findings:
        findings.append(
            ValidationFinding(
                finding_id=make_finding_id("ADJ-VERTICAL-STACK", None, ["vertical_stack"], str(checked)),
                rule_id="ADJ-VERTICAL-STACK",
                category="adjacency",
                severity="PASS",
                title="Vertical stacking rules satisfied",
                explanation=f"Checked {checked} upper/lower room overlap pair(s) with zero forbidden stacking conflicts.",
                measured_value=f"{checked} pairs checked",
                verification_basis="geometric_validation",
                confidence_status="verified_geometry",
            )
        )
    return findings


def _rule_entry_and_public_private(ctx: ValidationContext) -> List[ValidationFinding]:
    """Flag ground-floor main entrances opening directly into bathrooms or kitchens."""
    findings: List[ValidationFinding] = []
    ground = next((fl for fl in ctx.floors if fl.floor_index == 0), None)
    if ground is None:
        return findings
    ext_doors = [d for d in ground.doors if d.from_room == "exterior" or d.to_room == "exterior"]
    if not ext_doors:
        return findings
    for d in ext_doors:
        target_id = d.to_room if d.from_room == "exterior" else d.from_room
        target = ground.room_by_id.get(target_id)
        if target is None:
            continue
        if target.is_sanitary or "kitchen" in (target.space_type_id or "").lower():
            findings.append(
                ValidationFinding(
                    finding_id=make_finding_id("ADJ-PRIVACY-ZONING", 0, [d.door_id, target.room_id]),
                    rule_id="ADJ-PRIVACY-ZONING",
                    category="adjacency",
                    severity=apply_strictness_severity("WARNING", ctx.config.strictness_profile),
                    title=f"Exterior door opens directly into {target.room_name}",
                    explanation=f"Exterior door '{d.door_id}' opens directly into service space {target.room_name} ({target.room_id}).",
                    why_it_matters="Primary entry sequence should transition through a foyer, living area, or lobby rather than private or sanitary spaces.",
                    affected_elements=[d.to_element(), target.to_element()],
                    floor_index=0,
                    suggested_action="Re-route main entry into the living room, foyer, or circulation lobby.",
                    verification_basis="best_practice",
                    confidence_status="verified_geometry",
                )
            )
    if not findings:
        findings.append(
            ValidationFinding(
                finding_id=make_finding_id("ADJ-PRIVACY-ZONING", 0, ["entry"]),
                rule_id="ADJ-PRIVACY-ZONING",
                category="adjacency",
                severity="PASS",
                title="Entry transitions cleanly into non-sanitary space",
                explanation=f"All {len(ext_doors)} ground-floor exterior door(s) avoid opening directly into sanitary or kitchen rooms.",
                verification_basis="best_practice",
                confidence_status="verified_geometry",
            )
        )
    return findings


ADJACENCY_RULES: List[ValidationRuleSpec] = [
    ValidationRuleSpec("ADJ-FORBIDDEN-WALL", "adjacency", "Forbidden wall & door adjacencies", _rule_forbidden_walls_and_doors),
    ValidationRuleSpec("ADJ-FUNCTIONAL", "adjacency", "Configured functional adjacency rules", _rule_configured_adjacencies),
    ValidationRuleSpec("ADJ-VERTICAL-STACK", "adjacency", "Vertical stacking invariants", _rule_vertical_stacking),
    ValidationRuleSpec("ADJ-PRIVACY-ZONING", "adjacency", "Entry & public/private zoning", _rule_entry_and_public_private),
]
