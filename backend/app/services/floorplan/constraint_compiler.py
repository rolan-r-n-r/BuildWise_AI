"""
constraint_compiler.py — Client Requirement Compiler, Conflict Detector & Compliance Auditor
=============================================================================================
Bridges parsed free-text client requirements (``ExtractedClientConstraints``) and
optional AI ``RoomProgram`` directly into deterministic geometry constraints for
``SoleGeometryEngine`` and ``constrained_solver.py``.

Responsibilities:
1. Convert extracted requirements into canonical hard/soft constraints.
2. Detect internal contradictions, Vastu conflicts, and area-feasibility impossibilities.
3. Produce an ordered list of canonical room IDs when ``programme_mode == "auto_from_brief"``.
4. Audit placed geometry against EVERY compiled constraint post-solve and emit
   a structured ``ConstraintComplianceReport`` plus explicit ``unmet_requirements``.

Pure deterministic logic — zero LLM calls, zero network calls, zero geometry invention.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Literal, Optional, Sequence, Set, Tuple

from pydantic import BaseModel, Field

from app.schemas.multi_floor_plan import ExtractedClientConstraints
from app.schemas.room_program import RoomProgram


# Canonical space ID mapping for specialized spaces emitted by requirements_parser.
SPECIALIZED_SPACE_MAP: Dict[str, str] = {
    "home_office": "study",
    "study": "study",
    "pooja_room": "puja",
    "puja": "puja",
    "powder_room": "bath_2",
    "utility_room": "utility",
    "servant_room": "bed_2",
    "gym": "study",
    "home_theatre": "study",
    "balcony": "balcony",
    "terrace": "balcony",
    "open_kitchen": "kitchen",
}

EXCLUSION_ROOM_MAP: Dict[str, Set[str]] = {
    "no_pooja": {"puja", "pooja", "puja_room", "pooja_room"},
    "no_puja": {"puja", "pooja", "puja_room", "pooja_room"},
    "no_balcony": {"balcony"},
    "no_study": {"study", "home_office"},
    "no_dining": {"dining"},
    "no_utility": {"utility", "store"},
    "no_bedroom": {"master_bed", "bed_2"},
}

FACING_TO_ZONE: Dict[str, str] = {
    "north": "N",
    "north-east": "NE",
    "northeast": "NE",
    "east": "E",
    "south-east": "SE",
    "southeast": "SE",
    "south": "S",
    "south-west": "SW",
    "southwest": "SW",
    "west": "W",
    "north-west": "NW",
    "northwest": "NW",
}

# Approximate minimum habitable gross area per added room (used for feasibility conflict check).
_ROOM_MIN_AREA_SQM: Dict[str, float] = {
    "living": 16.0,
    "dining": 8.0,
    "kitchen": 7.5,
    "master_bed": 14.0,
    "bed_2": 11.0,
    "bath_1": 3.5,
    "bath_2": 2.8,
    "puja": 3.0,
    "study": 7.5,
    "utility": 3.0,
    "balcony": 3.5,
    "foyer": 3.0,
}

# High-strictness Vastu taboo zones (canonical ENU compass).
_VASTU_TABOOS: Dict[str, Tuple[Set[str], str]] = {
    "kitchen": ({"NE", "SW"}, "SE"),
    "master": ({"NE", "N", "NW", "E"}, "SW"),
    "master_bed": ({"NE", "N", "NW", "E"}, "SW"),
    "pooja": ({"S", "SW"}, "NE"),
    "puja": ({"S", "SW"}, "NE"),
}


class ConstraintConflict(BaseModel):
    """One detected contradiction or feasibility conflict in client requirements."""

    conflict_id: str
    severity: Literal["error", "warning"]
    category: Literal["contradiction", "vastu_conflict", "area_infeasibility", "unsupported_requirement"]
    message: str
    conflicting_fields: List[str] = Field(default_factory=list)
    resolution: str


class CompiledAdjacency(BaseModel):
    room_a: str
    room_b: str
    relationship: Literal["connected", "adjacent", "separated"] = "adjacent"
    mandatory: bool = True


class CompiledOrientationPref(BaseModel):
    room_token: str
    preferred_zone: str
    preferred_facing: str
    overridden_by_vastu: bool = False
    effective_zone: str


class CompiledConstraints(BaseModel):
    """Deterministic constraint bundle ready for geometry synthesis & validation."""

    target_bedroom_count: int = 0
    target_bathroom_count: int = 0
    mandatory_room_ids: List[str] = Field(default_factory=list)
    excluded_room_ids: List[str] = Field(default_factory=list)
    adjacencies: List[CompiledAdjacency] = Field(default_factory=list)
    orientation_preferences: List[CompiledOrientationPref] = Field(default_factory=list)
    area_targets_pct: Dict[str, Tuple[float, float]] = Field(default_factory=dict)
    raw_notes: str = ""
    has_constraints: bool = False
    conflicts: List[ConstraintConflict] = Field(default_factory=list)


class ConstraintCheckItem(BaseModel):
    constraint_id: str
    kind: Literal[
        "bedroom_count",
        "bathroom_count",
        "mandatory_space",
        "exclusion",
        "adjacency",
        "orientation",
        "target_area",
        "floor_count",
        "unit_count",
        "coverage_limit",
        "vastu",
    ]
    label: str
    mandatory: bool = True
    satisfied: bool
    status: Literal[
        "SATISFIED",
        "PARTIALLY_SATISFIED",
        "UNMET",
        "CONFLICT",
        "NOT_APPLICABLE",
    ] = "SATISFIED"
    source: Literal[
        "explicit_client_input",
        "parsed_design_brief",
        "ai_extracted",
        "regulatory",
        "platform_default",
        "solver_derived",
    ] = "ai_extracted"
    priority: Literal["critical", "high", "medium", "low"] = "high"
    original_requirement: Optional[str] = None
    normalized_requirement: Optional[str] = None
    measured: str
    expected: str
    detail: str = ""
    suggested_resolution: Optional[str] = None


class ConstraintComplianceReport(BaseModel):
    """Post-solve verification report of client requirements against placed geometry."""

    total_checked: int = 0
    satisfied_count: int = 0
    partially_satisfied_count: int = 0
    unmet_mandatory_count: int = 0
    unmet_soft_count: int = 0
    conflict_count: int = 0
    compliance_pct: Optional[float] = None
    all_mandatory_satisfied: bool = True
    evaluation_status: Literal["EVALUATED", "NO_CONSTRAINTS_SUPPLIED"] = "EVALUATED"
    checks: List[ConstraintCheckItem] = Field(default_factory=list)
    conflicts: List[ConstraintConflict] = Field(default_factory=list)


def _normalize_room_token(token: str) -> str:
    clean = str(token or "").strip().lower().replace("-", "_").replace(" ", "_")
    if clean in SPECIALIZED_SPACE_MAP:
        return SPECIALIZED_SPACE_MAP[clean]
    if "master" in clean and "bed" in clean:
        return "master_bed"
    if "bed" in clean:
        return "bed_2"
    if "powder" in clean or ("common" in clean and "bath" in clean):
        return "bath_2"
    if "bath" in clean or "toilet" in clean or "wc" in clean or "washroom" in clean:
        return "bath_1"
    if "pooja" in clean or "puja" in clean or "mandir" in clean:
        return "puja"
    if "office" in clean or "study" in clean:
        return "study"
    if "kitchen" in clean:
        return "kitchen"
    if "dining" in clean:
        return "dining"
    if "living" in clean or "hall" in clean:
        return "living"
    if "utility" in clean or "laundry" in clean or "store" in clean:
        return "utility"
    if "balcony" in clean or "deck" in clean or "verandah" in clean:
        return "balcony"
    return clean


def _extract_excluded_ids(exclusions: Sequence[str], raw_notes: str = "") -> Set[str]:
    excluded: Set[str] = set()
    for ex in exclusions or []:
        key = str(ex).strip().lower().replace(" ", "_").replace("-", "_")
        if key in EXCLUSION_ROOM_MAP:
            excluded.update(EXCLUSION_ROOM_MAP[key])
        else:
            if "pooja" in key or "puja" in key:
                excluded.update(EXCLUSION_ROOM_MAP["no_pooja"])
            elif "balcony" in key:
                excluded.update(EXCLUSION_ROOM_MAP["no_balcony"])
            elif "study" in key or "office" in key:
                excluded.update(EXCLUSION_ROOM_MAP["no_study"])
            elif "bed" in key:
                excluded.update(EXCLUSION_ROOM_MAP["no_bedroom"])
    # Check raw text for common negations missed by parser.
    notes_lc = (raw_notes or "").lower()
    if any(p in notes_lc for p in ("no pooja", "no puja", "without pooja", "without puja")):
        excluded.update(EXCLUSION_ROOM_MAP["no_pooja"])
    if any(p in notes_lc for p in ("no balcony", "without balcony")):
        excluded.update(EXCLUSION_ROOM_MAP["no_balcony"])
    if any(p in notes_lc for p in ("no study", "without study", "no office")):
        excluded.update(EXCLUSION_ROOM_MAP["no_study"])
    if any(p in notes_lc for p in ("no bedroom", "without bedroom")):
        excluded.update(EXCLUSION_ROOM_MAP["no_bedroom"])
    return excluded


def detect_constraint_conflicts(
    constraints: Optional[ExtractedClientConstraints],
    *,
    built_up_area_sqft: Optional[float] = None,
    floors: int = 1,
    typology: str = "T1_SINGLE_FAMILY",
    vastu_strictness: str = "high",
    raw_notes: str = "",
) -> List[ConstraintConflict]:
    """Detect internal contradictions, Vastu conflicts, and area-feasibility impossibilities."""
    conflicts: List[ConstraintConflict] = []
    if constraints is None:
        return conflicts

    notes = (raw_notes or constraints.raw_notes or "").strip()
    notes_lc = notes.lower()
    excluded = _extract_excluded_ids(constraints.explicit_exclusions or [], notes)

    # 1. Exclusion vs specialized space contradiction
    for sp in constraints.specialized_spaces or []:
        mapped = _normalize_room_token(sp)
        if mapped in excluded:
            conflicts.append(
                ConstraintConflict(
                    conflict_id=f"CONF-EXCL-{mapped.upper()}",
                    severity="error",
                    category="contradiction",
                    message=f"Requirement requests '{sp}' while also excluding '{mapped}'.",
                    conflicting_fields=["specialized_spaces", "explicit_exclusions"],
                    resolution=f"Remove either '{sp}' or its exclusion before generating.",
                )
            )

    # 2. Exclusion vs bedroom count contradiction
    if "master_bed" in excluded and constraints.target_bedroom_count >= 1:
        conflicts.append(
            ConstraintConflict(
                conflict_id="CONF-EXCL-BEDROOMS",
                severity="error",
                category="contradiction",
                message=f"Client specifies {constraints.target_bedroom_count} bedroom(s) while excluding bedrooms.",
                conflicting_fields=["target_bedroom_count", "explicit_exclusions"],
                resolution="Clarify whether bedrooms should be included or removed from the brief.",
            )
        )

    # 3. Exclusion vs orientation preference contradiction
    for pref in constraints.orientation_preferences or []:
        tok = _normalize_room_token(pref.space)
        if tok in excluded:
            conflicts.append(
                ConstraintConflict(
                    conflict_id=f"CONF-EXCL-ORIENT-{tok.upper()}",
                    severity="error",
                    category="contradiction",
                    message=f"Orientation requested for '{pref.space}' ({pref.preferred_facing}), which is excluded.",
                    conflicting_fields=["orientation_preferences", "explicit_exclusions"],
                    resolution=f"Remove the exclusion or the orientation preference for '{pref.space}'.",
                )
            )

    # 4. Contradictory bedroom counts mentioned in raw text
    bed_nums = {int(m) for m in re.findall(r"\b([1-6])\s*(?:-|\s+)?(?:bhk|bed|bedroom|br)\b", notes_lc)}
    if len(bed_nums) > 1:
        conflicts.append(
            ConstraintConflict(
                conflict_id="CONF-MULTI-BEDCOUNT",
                severity="warning",
                category="contradiction",
                message=f"Multiple conflicting bedroom counts found in brief: {sorted(bed_nums)}.",
                conflicting_fields=["raw_notes", "target_bedroom_count"],
                resolution=f"Using extracted target ({constraints.target_bedroom_count}); clarify the final count.",
            )
        )

    # 5. Open kitchen vs separated kitchen/dining contradiction
    if "open_kitchen" in (constraints.specialized_spaces or []):
        for adj in constraints.spatial_adjacencies or []:
            ra, rb = _normalize_room_token(adj.room_a), _normalize_room_token(adj.room_b)
            if {ra, rb} == {"kitchen", "dining"} and adj.relationship == "separated":
                conflicts.append(
                    ConstraintConflict(
                        conflict_id="CONF-OPEN-VS-SEP-KITCHEN",
                        severity="error",
                        category="contradiction",
                        message="Brief requests both an open kitchen and kitchen separated from dining.",
                        conflicting_fields=["specialized_spaces", "spatial_adjacencies"],
                        resolution="Choose either open/connected kitchen-dining or enclosed separated kitchen.",
                    )
                )

    # 6. Conflicting orientation preferences for the same space
    by_space: Dict[str, Set[str]] = {}
    for pref in constraints.orientation_preferences or []:
        tok = _normalize_room_token(pref.space)
        zone = FACING_TO_ZONE.get(pref.preferred_facing.lower(), pref.preferred_facing.upper())
        by_space.setdefault(tok, set()).add(zone)
    for tok, zones in by_space.items():
        if len(zones) > 1:
            conflicts.append(
                ConstraintConflict(
                    conflict_id=f"CONF-MULTI-ORIENT-{tok.upper()}",
                    severity="warning",
                    category="contradiction",
                    message=f"Conflicting orientations requested for '{tok}': {sorted(zones)}.",
                    conflicting_fields=["orientation_preferences"],
                    resolution="Keep one preferred cardinal zone per space.",
                )
            )

    # 7. High-strictness Vastu conflicts
    if str(vastu_strictness).lower() == "high":
        for pref in constraints.orientation_preferences or []:
            tok = _normalize_room_token(pref.space)
            zone = FACING_TO_ZONE.get(pref.preferred_facing.lower(), pref.preferred_facing.upper())
            for key, (taboos, correct) in _VASTU_TABOOS.items():
                if key == tok or (key == "master" and tok == "master_bed"):
                    if zone in taboos:
                        conflicts.append(
                            ConstraintConflict(
                                conflict_id=f"CONF-VASTU-{tok.upper()}",
                                severity="warning",
                                category="vastu_conflict",
                                message=(
                                    f"Requested '{pref.space}' in '{pref.preferred_facing}' ({zone}) conflicts "
                                    f"with high-strictness Vastu canon (recommended: {correct})."
                                ),
                                conflicting_fields=["orientation_preferences", "vastu_strictness"],
                                resolution=f"Lower Vastu strictness to 'low'/'medium' to honour client preference, or place in {correct}.",
                            )
                        )
                        break

    # 8. Area-feasibility conflict check for residential briefs
    if built_up_area_sqft and built_up_area_sqft > 0 and "T1" in typology.upper():
        area_sqm = float(built_up_area_sqft) * 0.09290304
        estimated_min = 16.0 + 7.5  # living + kitchen baseline
        estimated_min += max(0, constraints.target_bedroom_count) * 11.5
        estimated_min += max(0, constraints.target_bathroom_count) * 3.0
        for sp in constraints.specialized_spaces or []:
            sid = SPECIALIZED_SPACE_MAP.get(sp)
            if sid and sid not in ("kitchen", "bath_2", "balcony") and sid not in excluded:
                estimated_min += _ROOM_MIN_AREA_SQM.get(sid, 4.0)
        # Include ~15% circulation/wall overhead
        needed_with_walls = round(estimated_min * 1.15, 1)
        if area_sqm < needed_with_walls * 0.85:
            conflicts.append(
                ConstraintConflict(
                    conflict_id="CONF-AREA-INFEASIBLE",
                    severity="warning",
                    category="area_infeasibility",
                    message=(
                        f"Requested programme needs ~{needed_with_walls:.0f} m² (incl. walls/circulation), "
                        f"exceeding the {area_sqm:.0f} m² ({built_up_area_sqft:,.0f} sq ft) brief across {floors} storey(s)."
                    ),
                    conflicting_fields=["target_bedroom_count", "target_bathroom_count", "built_up_area_sqft"],
                    resolution="Increase built-up area, add a storey, or reduce optional specialized rooms.",
                )
            )

    return conflicts


class ConstraintCompiler:
    """Compiles client constraints and optional RoomProgram into solver-ready rules."""

    @staticmethod
    def compile(
        constraints: Optional[ExtractedClientConstraints],
        *,
        room_program: Optional[RoomProgram] = None,
        built_up_area_sqft: Optional[float] = None,
        floors: int = 1,
        typology: str = "T1_SINGLE_FAMILY",
        vastu_strictness: str = "high",
        raw_notes: str = "",
    ) -> CompiledConstraints:
        if constraints is None and room_program is None and not (raw_notes or "").strip():
            return CompiledConstraints()

        notes = (raw_notes or (constraints.raw_notes if constraints else "") or "").strip()
        excluded = _extract_excluded_ids(
            constraints.explicit_exclusions if constraints else [],
            notes,
        )

        mandatory: List[str] = []
        adjacencies: List[CompiledAdjacency] = []
        orient_prefs: List[CompiledOrientationPref] = []
        area_targets: Dict[str, Tuple[float, float]] = {}

        def _add_mandatory(rid: str) -> None:
            if rid and rid not in excluded and rid not in mandatory:
                mandatory.append(rid)

        target_beds = constraints.target_bedroom_count if constraints else 0
        target_baths = constraints.target_bathroom_count if constraints else 0

        if constraints is not None:
            # Bedrooms
            if target_beds >= 1 and "master_bed" not in excluded:
                _add_mandatory("master_bed")
            if target_beds >= 2 and "bed_2" not in excluded:
                _add_mandatory("bed_2")

            # Bathrooms
            if target_baths >= 1:
                _add_mandatory("bath_1")
            if target_baths >= 2:
                _add_mandatory("bath_2")

            # Specialized spaces
            for sp in constraints.specialized_spaces or []:
                mapped = SPECIALIZED_SPACE_MAP.get(str(sp).strip().lower())
                if mapped:
                    _add_mandatory(mapped)
                    if str(sp).strip().lower() == "open_kitchen":
                        _add_mandatory("dining")
                        adjacencies.append(
                            CompiledAdjacency(
                                room_a="kitchen",
                                room_b="dining",
                                relationship="connected",
                                mandatory=True,
                            )
                        )

            # Adjacencies
            for adj in constraints.spatial_adjacencies or []:
                ra = _normalize_room_token(adj.room_a)
                rb = _normalize_room_token(adj.room_b)
                if ra in excluded or rb in excluded:
                    continue
                if not any(a.room_a == ra and a.room_b == rb and a.relationship == adj.relationship for a in adjacencies):
                    adjacencies.append(
                        CompiledAdjacency(
                            room_a=ra,
                            room_b=rb,
                            relationship=adj.relationship,
                            mandatory=(adj.relationship in ("connected", "adjacent")),
                        )
                    )

            # Orientation preferences
            for pref in constraints.orientation_preferences or []:
                tok = _normalize_room_token(pref.space)
                zone = FACING_TO_ZONE.get(pref.preferred_facing.lower(), pref.preferred_facing.upper())
                overridden = False
                effective = zone
                if str(vastu_strictness).lower() == "high":
                    for key, (taboos, correct) in _VASTU_TABOOS.items():
                        if key == tok or (key == "master" and tok == "master_bed"):
                            if zone in taboos:
                                overridden = True
                                effective = correct
                            break
                orient_prefs.append(
                    CompiledOrientationPref(
                        room_token=tok,
                        preferred_zone=zone,
                        preferred_facing=pref.preferred_facing,
                        overridden_by_vastu=overridden,
                        effective_zone=effective,
                    )
                )

        # Incorporate RoomProgram area targets & adjacencies
        if room_program and room_program.rooms:
            for r in room_program.rooms:
                tok = _normalize_room_token(r.name)
                if tok in excluded:
                    continue
                area_targets[tok] = (float(r.min_area_pct), float(r.max_area_pct))
                for adj_name in r.adjacency or []:
                    rb = _normalize_room_token(adj_name)
                    if rb in excluded or rb == tok:
                        continue
                    if not any({a.room_a, a.room_b} == {tok, rb} for a in adjacencies):
                        adjacencies.append(
                            CompiledAdjacency(
                                room_a=tok,
                                room_b=rb,
                                relationship="adjacent",
                                mandatory=False,
                            )
                        )

        conflicts = detect_constraint_conflicts(
            constraints,
            built_up_area_sqft=built_up_area_sqft,
            floors=floors,
            typology=typology,
            vastu_strictness=vastu_strictness,
            raw_notes=notes,
        )

        return CompiledConstraints(
            target_bedroom_count=target_beds,
            target_bathroom_count=target_baths,
            mandatory_room_ids=mandatory,
            excluded_room_ids=sorted(excluded),
            adjacencies=adjacencies,
            orientation_preferences=orient_prefs,
            area_targets_pct=area_targets,
            raw_notes=notes,
            has_constraints=bool(
                constraints is not None
                or mandatory
                or excluded
                or adjacencies
                or orient_prefs
            ),
            conflicts=conflicts,
        )

    @staticmethod
    def resolve_auto_room_ids(
        compiled: CompiledConstraints,
        room_program: Optional[RoomProgram],
        *,
        mapper: Any,
        typology: str = "T1_SINGLE_FAMILY",
    ) -> List[str]:
        """Build ordered canonical required_rooms list for auto_from_brief mode."""
        excluded = set(compiled.excluded_room_ids)
        ordered: List[str] = []

        def _push(rid: str) -> None:
            if rid and rid not in excluded and rid not in ordered:
                ordered.append(rid)

        # Core habitable rooms from programme first
        if room_program and room_program.rooms:
            for r in room_program.rooms:
                _push(mapper(r.name))

        # Ensure essential living/kitchen/bath exist for T1
        if "T1" in typology.upper():
            for ess in ("living", "kitchen", "bath_1"):
                _push(ess)

        # Ensure compiled mandatory rooms (bedrooms, baths, specialized spaces) are included
        for rid in compiled.mandatory_room_ids:
            _push(rid)

        return ordered


def _rooms_share_wall(a: Any, b: Any, tol: float = 0.08) -> bool:
    ax, ay = float(getattr(a, "x", 0.0)), float(getattr(a, "y", 0.0))
    aw, ad = float(getattr(a, "width_m", 0.0)), float(getattr(a, "depth_m", 0.0))
    bx, by = float(getattr(b, "x", 0.0)), float(getattr(b, "y", 0.0))
    bw, bd = float(getattr(b, "width_m", 0.0)), float(getattr(b, "depth_m", 0.0))
    x_ov = min(ax + aw, bx + bw) - max(ax, bx)
    y_ov = min(ay + ad, by + bd) - max(ay, by)
    horiz_touch = y_ov > tol and (abs((ax + aw) - bx) <= tol or abs((bx + bw) - ax) <= tol)
    vert_touch = x_ov > tol and (abs((ay + ad) - by) <= tol or abs((by + bd) - ay) <= tol)
    return bool(horiz_touch or vert_touch)


def _match_rooms(rooms: Sequence[Any], token: str) -> List[Any]:
    tok = _normalize_room_token(token)
    if not tok:
        return []
    tok_pat = re.compile(rf"(?:^|_){re.escape(tok)}(?:$|_)")
    out: List[Any] = []
    for r in rooms:
        rid = str(getattr(r, "room_id", "") or "").lower()
        sid = str(getattr(r, "space_type_id", "") or "").lower()
        rname = str(getattr(r, "room_name", "") or "").lower()
        base = re.sub(r"_f\d+$", "", rid)
        if sid == tok or base == tok or (sid != "store" and tok_pat.search(base)):
            out.append(r)
        elif tok == "study" and sid != "store" and ("office" in rname or "study" in rname):
            out.append(r)
        elif tok == "puja" and sid != "store" and ("pooja" in rname or "puja" in rname):
            out.append(r)
        elif tok == "bath_2" and sid != "store" and ("powder" in rname or "common bath" in rname):
            out.append(r)
    return out


def evaluate_constraint_compliance(
    compiled: CompiledConstraints,
    floors: Sequence[Any],
    *,
    typology: str = "T1_SINGLE_FAMILY",
    request: Any = None,
    area_reconciliation: Any = None,
) -> Tuple[ConstraintComplianceReport, List[Dict[str, str]]]:
    """Audit placed floor geometry against compiled brief constraints AND explicit form inputs.

    Returns ``(report, extra_unmet_requirements)``.
    """
    all_rooms = [r for fl in floors for r in (getattr(fl, "rooms", None) or [])]
    checks: List[ConstraintCheckItem] = []
    unmet: List[Dict[str, str]] = []
    is_t1 = "T1" in typology.upper()
    has_compiled = bool(compiled and compiled.has_constraints)

    # 0. Explicit form inputs (never report 0/0 satisfied when client submitted real inputs!)
    if request is not None:
        req_floors = getattr(request, "floors", None)
        if req_floors is not None and int(req_floors) >= 1:
            actual_floors = len(floors)
            ok_fl = actual_floors == int(req_floors)
            checks.append(
                ConstraintCheckItem(
                    constraint_id="REQ-FORM-FLOORS",
                    kind="floor_count",
                    label="Requested floor count",
                    mandatory=True,
                    satisfied=ok_fl,
                    status="SATISFIED" if ok_fl else "UNMET",
                    source="explicit_client_input",
                    priority="critical",
                    original_requirement=f"{req_floors} storey(s)",
                    normalized_requirement=f"total_storeys == {req_floors}",
                    measured=str(actual_floors),
                    expected=str(int(req_floors)),
                    detail="" if ok_fl else f"Requested {req_floors} storey(s), generated {actual_floors}.",
                    suggested_resolution=None if ok_fl else "Adjust typology cap or requested storeys.",
                )
            )

        req_area_sqft = getattr(request, "built_up_area_sqft", None)
        if req_area_sqft is not None and float(req_area_sqft) > 0 and area_reconciliation is not None:
            ar_status = str(getattr(area_reconciliation, "status", "") or "")
            gen_sqft = float(getattr(area_reconciliation, "generated_total_built_up_sqft", 0.0) or 0.0)
            var_pct = getattr(area_reconciliation, "variance_pct", None)
            if ar_status == "MATCHED":
                st = "SATISFIED"
                ok_a = True
            elif ar_status == "INFEASIBLE_TARGET":
                st = "CONFLICT"
                ok_a = False
            else:
                st = "UNMET"
                ok_a = False
            cause = getattr(area_reconciliation, "discrepancy_cause", None) or ""
            alt_hint = None
            alts = getattr(area_reconciliation, "alternatives", None) or []
            if alts:
                alt_hint = getattr(alts[0], "title", None)
            checks.append(
                ConstraintCheckItem(
                    constraint_id="REQ-FORM-TARGET-AREA",
                    kind="target_area",
                    label="Target built-up area",
                    mandatory=True,
                    satisfied=ok_a,
                    status=st,
                    source="explicit_client_input",
                    priority="critical",
                    original_requirement=f"{float(req_area_sqft):,.0f} sq ft total",
                    normalized_requirement=f"built_up_sqft within ±{getattr(area_reconciliation, 'tolerance_pct', 10.0):.0f}% of {float(req_area_sqft):,.0f}",
                    measured=f"{gen_sqft:,.0f} sq ft ({var_pct:+.1f}%)" if var_pct is not None else f"{gen_sqft:,.0f} sq ft",
                    expected=f"{float(req_area_sqft):,.0f} sq ft",
                    detail=cause,
                    suggested_resolution=alt_hint,
                )
            )
            if not ok_a:
                unmet.append({
                    "room_id": "target_area",
                    "reason": cause or f"Generated {gen_sqft:,.0f} sq ft vs requested {float(req_area_sqft):,.0f} sq ft.",
                })

        req_units = getattr(request, "units_per_floor", None)
        if "T2" in typology.upper() and req_units is not None and int(req_units) >= 1:
            f0_rooms = list(getattr(floors[0], "rooms", None) or []) if floors else []
            unit_ids = sorted({
                str(getattr(r, "unit_id", "") or "")
                for r in f0_rooms
                if getattr(r, "unit_id", None)
            })
            actual_units = len(unit_ids)
            ok_u = actual_units == int(req_units)
            checks.append(
                ConstraintCheckItem(
                    constraint_id="REQ-FORM-UNITS-PER-FLOOR",
                    kind="unit_count",
                    label="Units per floor",
                    mandatory=True,
                    satisfied=ok_u,
                    status="SATISFIED" if ok_u else ("PARTIALLY_SATISFIED" if actual_units > 0 else "UNMET"),
                    source="explicit_client_input",
                    priority="critical",
                    original_requirement=f"{req_units} unit(s)/floor",
                    normalized_requirement=f"units_per_floor == {req_units}",
                    measured=f"{actual_units} unit(s)" + (f" ({', '.join(unit_ids)})" if unit_ids else ""),
                    expected=f"{int(req_units)} unit(s)",
                    detail="" if ok_u else f"Requested {req_units} unit(s)/floor, placed {actual_units}.",
                )
            )

        req_cov = getattr(request, "ground_coverage_ratio", None)
        if req_cov is not None and area_reconciliation is not None:
            actual_cov = float(getattr(area_reconciliation, "ground_coverage_actual_pct", 0.0) or 0.0)
            limit_cov = float(req_cov) * 100.0
            ok_cov = actual_cov <= limit_cov + 0.5
            checks.append(
                ConstraintCheckItem(
                    constraint_id="REQ-REG-GROUND-COVERAGE",
                    kind="coverage_limit",
                    label="Ground coverage ceiling",
                    mandatory=True,
                    satisfied=ok_cov,
                    status="SATISFIED" if ok_cov else "UNMET",
                    source="regulatory",
                    priority="critical",
                    original_requirement=f"<= {limit_cov:.0f}% coverage",
                    normalized_requirement=f"ground_coverage_pct <= {limit_cov:.1f}",
                    measured=f"{actual_cov:.1f}%",
                    expected=f"<= {limit_cov:.1f}%",
                    detail="" if ok_cov else f"Ground coverage {actual_cov:.1f}% exceeds {limit_cov:.1f}% ceiling.",
                )
            )

        req_rooms_list = list(getattr(request, "required_rooms", None) or [])
        if req_rooms_list:
            matched_r = []
            missing_r = []
            for tok in req_rooms_list:
                if _match_rooms(all_rooms, tok):
                    matched_r.append(tok)
                else:
                    missing_r.append(tok)
            if not missing_r:
                st_r, ok_r = "SATISFIED", True
            elif matched_r:
                st_r, ok_r = "PARTIALLY_SATISFIED", False
            else:
                st_r, ok_r = "UNMET", False
            checks.append(
                ConstraintCheckItem(
                    constraint_id="REQ-FORM-ROOM-PROGRAMME",
                    kind="mandatory_space",
                    label="Requested room programme",
                    mandatory=(typology == "T1_SINGLE_FAMILY"),
                    satisfied=ok_r,
                    status=st_r,
                    source="explicit_client_input",
                    priority="high",
                    original_requirement=", ".join(req_rooms_list),
                    normalized_requirement=f"{len(req_rooms_list)} requested space type(s)",
                    measured=f"{len(matched_r)}/{len(req_rooms_list)} present",
                    expected=f"{len(req_rooms_list)}/{len(req_rooms_list)} present",
                    detail=("Missing: " + ", ".join(missing_r)) if missing_r else "All requested room types represented.",
                    suggested_resolution=("Add missing space(s) or switch typology/area target." if missing_r else None),
                )
            )

        vastu_req = str(getattr(request, "vastu_strictness", "") or "").lower()
        if vastu_req in ("high", "medium"):
            checks.append(
                ConstraintCheckItem(
                    constraint_id="REQ-FORM-VASTU",
                    kind="vastu",
                    label=f"Vastu advisory ({vastu_req})",
                    mandatory=False,
                    satisfied=True,
                    status="SATISFIED",
                    source="explicit_client_input",
                    priority="medium",
                    original_requirement=f"vastu_strictness={vastu_req}",
                    normalized_requirement="advisory_vastu_zoning_applied",
                    measured=f"applied ({vastu_req})",
                    expected=vastu_req,
                    detail="Vastu preferences guide orientation without overriding statutory/safety checks.",
                )
            )

    if not has_compiled and not checks:
        return (
            ConstraintComplianceReport(
                evaluation_status="NO_CONSTRAINTS_SUPPLIED",
                conflicts=list(compiled.conflicts) if compiled else [],
            ),
            [],
        )

    if not has_compiled:
        total = len(checks)
        sat = sum(1 for c in checks if c.status == "SATISFIED")
        part = sum(1 for c in checks if c.status == "PARTIALLY_SATISFIED")
        conf = sum(1 for c in checks if c.status == "CONFLICT")
        unmet_mand = sum(1 for c in checks if c.mandatory and not c.satisfied)
        unmet_soft = sum(1 for c in checks if not c.mandatory and not c.satisfied)
        pct = round((sat / total) * 100.0, 1) if total > 0 else None
        return (
            ConstraintComplianceReport(
                total_checked=total,
                satisfied_count=sat,
                partially_satisfied_count=part,
                unmet_mandatory_count=unmet_mand,
                unmet_soft_count=unmet_soft,
                conflict_count=conf,
                compliance_pct=pct,
                all_mandatory_satisfied=(unmet_mand == 0),
                evaluation_status="EVALUATED",
                checks=checks,
                conflicts=list(compiled.conflicts) if compiled else [],
            ),
            unmet,
        )

    # 1. Bedroom count (for T1 single-family)
    if is_t1 and compiled.target_bedroom_count > 0:
        beds = [
            r for r in all_rooms
            if ("bed" in str(getattr(r, "room_id", "")).lower()
                or "bed" in str(getattr(r, "space_type_id", "")).lower())
            and "bath" not in str(getattr(r, "room_id", "")).lower()
        ]
        ok = len(beds) >= compiled.target_bedroom_count
        checks.append(
            ConstraintCheckItem(
                constraint_id="REQ-BED-COUNT",
                kind="bedroom_count",
                label="Target bedroom count",
                mandatory=True,
                satisfied=ok,
                status="SATISFIED" if ok else "UNMET",
                source="parsed_design_brief",
                priority="high",
                measured=str(len(beds)),
                expected=f">= {compiled.target_bedroom_count}",
                detail=(
                    f"Placed {len(beds)} bedroom(s)."
                    if ok
                    else f"Requested {compiled.target_bedroom_count} bedroom(s), but {len(beds)} placed on this plate/storey count."
                ),
            )
        )
        if not ok:
            unmet.append({
                "room_id": f"bedrooms_{compiled.target_bedroom_count}",
                "reason": (
                    f"Client requested {compiled.target_bedroom_count} bedroom(s), but only "
                    f"{len(beds)} could be placed within the current plate/storey configuration."
                ),
            })

    # 2. Bathroom count (for T1 single-family)
    if is_t1 and compiled.target_bathroom_count > 0:
        baths = [
            r for r in all_rooms
            if str(getattr(r, "space_type_id", "") or "").lower() != "store"
            and "store" not in str(getattr(r, "room_id", "")).lower()
            and any(k in str(getattr(r, "room_id", "")).lower() for k in ("bath", "wc", "toilet", "powder"))
        ]
        ok = len(baths) >= compiled.target_bathroom_count
        checks.append(
            ConstraintCheckItem(
                constraint_id="REQ-BATH-COUNT",
                kind="bathroom_count",
                label="Target bathroom count",
                mandatory=True,
                satisfied=ok,
                status="SATISFIED" if ok else "UNMET",
                source="parsed_design_brief",
                priority="high",
                measured=str(len(baths)),
                expected=f">= {compiled.target_bathroom_count}",
                detail=(
                    f"Placed {len(baths)} bathroom(s)."
                    if ok
                    else f"Requested {compiled.target_bathroom_count} bathroom(s), but {len(baths)} placed."
                ),
            )
        )
        if not ok:
            unmet.append({
                "room_id": f"bathrooms_{compiled.target_bathroom_count}",
                "reason": (
                    f"Client requested {compiled.target_bathroom_count} bathroom(s), but only "
                    f"{len(baths)} could be placed within the current plate/storey configuration."
                ),
            })

    # 3. Mandatory specialized spaces
    if is_t1:
        for rid in compiled.mandatory_room_ids:
            if rid in ("master_bed", "bed_2", "bath_1", "bath_2"):
                continue  # covered by count checks above
            matched = _match_rooms(all_rooms, rid)
            ok = len(matched) > 0
            checks.append(
                ConstraintCheckItem(
                    constraint_id=f"REQ-SPACE-{rid.upper()}",
                    kind="mandatory_space",
                    label=f"Requested space: {rid.replace('_', ' ')}",
                    mandatory=True,
                    satisfied=ok,
                    status="SATISFIED" if ok else "UNMET",
                    source="parsed_design_brief",
                    priority="high",
                    measured="present" if ok else "absent",
                    expected="present",
                    detail="" if ok else f"Requested space '{rid}' was not placed by the partitioner.",
                )
            )
            if not ok:
                unmet.append({
                    "room_id": rid,
                    "reason": (
                        f"Client brief requested '{rid.replace('_', ' ')}', but it was not placed "
                        "on the current floor plate. Add a storey, enlarge the plate, or select it in manual mode."
                    ),
                })

    # 4. Explicit exclusions
    for ex_id in compiled.excluded_room_ids:
        matched = _match_rooms(all_rooms, ex_id)
        if ex_id in ("pooja", "puja_room", "pooja_room"):
            continue  # deduplicate synonym check on canonical "puja"
        ok = len(matched) == 0
        checks.append(
            ConstraintCheckItem(
                constraint_id=f"REQ-EXCL-{ex_id.upper()}",
                kind="exclusion",
                label=f"Exclude: {ex_id.replace('_', ' ')}",
                mandatory=True,
                satisfied=ok,
                status="SATISFIED" if ok else "UNMET",
                source="parsed_design_brief",
                priority="high",
                measured="absent" if ok else f"present ({matched[0].room_id})",
                expected="absent",
                detail="" if ok else f"Excluded room '{ex_id}' appeared in placed geometry.",
            )
        )
        if not ok:
            unmet.append({
                "room_id": f"exclude_{ex_id}",
                "reason": f"Client explicitly excluded '{ex_id}', yet '{matched[0].room_id}' was placed.",
            })

    # 5. Spatial adjacencies (checked per floor)
    for adj in compiled.adjacencies:
        satisfied = False
        found_pair = False
        for fl in floors:
            f_rooms = list(getattr(fl, "rooms", None) or [])
            as_ = _match_rooms(f_rooms, adj.room_a)
            bs_ = _match_rooms(f_rooms, adj.room_b)
            if not as_ or not bs_:
                continue
            found_pair = True
            touching = any(_rooms_share_wall(a, b) for a in as_ for b in bs_ if a.room_id != b.room_id)
            if adj.relationship == "separated":
                if not touching:
                    satisfied = True
            else:
                if touching:
                    satisfied = True
        if not found_pair:
            satisfied = False
        checks.append(
            ConstraintCheckItem(
                constraint_id=f"REQ-ADJ-{adj.room_a.upper()}-{adj.room_b.upper()}",
                kind="adjacency",
                label=f"{adj.room_a} {adj.relationship} {adj.room_b}",
                mandatory=adj.mandatory,
                satisfied=satisfied,
                status="SATISFIED" if satisfied else "UNMET",
                source="parsed_design_brief",
                priority="high" if adj.mandatory else "medium",
                measured="satisfied" if satisfied else ("not co-located" if not found_pair else "violated"),
                expected=adj.relationship,
                detail="" if satisfied else f"Constraint '{adj.room_a} {adj.relationship} {adj.room_b}' was not met.",
            )
        )

    # 6. Orientation preferences (soft unless high-strictness Vastu overrode)
    for pref in compiled.orientation_preferences:
        matched = _match_rooms(all_rooms, pref.room_token)
        target_zone = pref.effective_zone
        ok = any(str(getattr(r, "zone", "")).upper() == target_zone for r in matched)
        actual_zones = sorted({str(getattr(r, "zone", "")).upper() for r in matched}) if matched else ["unplaced"]
        checks.append(
            ConstraintCheckItem(
                constraint_id=f"REQ-ORIENT-{pref.room_token.upper()}",
                kind="orientation",
                label=f"{pref.room_token} facing {pref.preferred_facing}" + (" (Vastu override)" if pref.overridden_by_vastu else ""),
                mandatory=False,
                satisfied=ok,
                status="SATISFIED" if ok else "UNMET",
                source="parsed_design_brief",
                priority="medium",
                measured=", ".join(actual_zones),
                expected=target_zone,
                detail=(
                    f"Overridden from {pref.preferred_zone} to {target_zone} by high-strictness Vastu."
                    if pref.overridden_by_vastu
                    else ""
                ),
            )
        )

    total = len(checks)
    sat = sum(1 for c in checks if c.satisfied)
    part = sum(1 for c in checks if c.status == "PARTIALLY_SATISFIED")
    conf = sum(1 for c in checks if c.status == "CONFLICT")
    unmet_mand = sum(1 for c in checks if c.mandatory and not c.satisfied)
    unmet_soft = sum(1 for c in checks if not c.mandatory and not c.satisfied)
    pct = round((sat / total) * 100.0, 1) if total > 0 else None

    return (
        ConstraintComplianceReport(
            total_checked=total,
            satisfied_count=sat,
            partially_satisfied_count=part,
            unmet_mandatory_count=unmet_mand,
            unmet_soft_count=unmet_soft,
            conflict_count=conf,
            compliance_pct=pct,
            all_mandatory_satisfied=(unmet_mand == 0),
            evaluation_status="EVALUATED" if total > 0 else "NO_CONSTRAINTS_SUPPLIED",
            checks=checks,
            conflicts=list(compiled.conflicts),
        ),
        unmet,
    )
