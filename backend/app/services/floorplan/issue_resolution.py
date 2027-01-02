"""issue_resolution.py - Deterministic bounded auto-repair & resolution-aware reporting.

Turns BuildWise from a reactive warning emitter into a proactive loop:
  1. ``run_bounded_auto_repair(...)`` inspects live floor geometry through the
     Intelligent Design Validation Engine, applies targeted, reversible,
     geometry-grounded corrections (opening deconfliction including alternate
     exterior walls, same-row adjacent room width/aspect rebalancing without
     moving locked vertical cores or breaking neighbour minimums), revalidates
     after every mutation, guards against oscillation via geometry hashing, and
     rolls back any edit that introduces a new error or fails to improve.
  2. ``build_resolution_report(...)`` combines final validation findings,
     certificate failures, repair events, and engine operation logs into a
     single resolution-aware contract classifying every issue into exactly one
     of five states:
       - ``auto_resolved``
       - ``repairable_unresolved``
       - ``requires_user_input``
       - ``requires_professional_review``
       - ``informational``
     plus deduplicated, prioritized, element-specific next steps.

Nothing here weakens a threshold, hides an unresolved violation, or claims
unverified regulatory/structural compliance.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from typing import Any, Dict, List, Literal, Optional, Sequence, Tuple

from pydantic import BaseModel, Field

from app.services.floorplan.geometry_integrity import (
    MAX_RESIDENTIAL_BATH_CEILING_SQM,
    resolve_opening_wall_clashes,
)
from app.services.floorplan.identity import space_type_of
from app.services.floorplan.living_quality import (
    audit_swings_against_walls_corridors_furniture,
    host_door_on_shared_wall,
    place_and_audit_bathroom_fixtures,
    place_and_audit_furniture_catalog,
)
from app.services.floorplan.ontology import ONTOLOGY
from app.services.floorplan.validation import validate_floor_plan


ResolutionSeverity = Literal["critical", "high", "medium", "low", "informational"]
ResolutionStatus = Literal[
    "auto_resolved",
    "repairable_unresolved",
    "requires_user_input",
    "requires_professional_review",
    "informational",
]


class ResolutionItem(BaseModel):
    """Structured lifecycle record for one detected or repaired architectural issue."""

    issue_id: str
    rule_id: str
    category: str
    severity: ResolutionSeverity
    title: str
    affected_elements: List[str] = Field(default_factory=list)
    floor_index: Optional[int] = None
    root_cause: str
    auto_repairable: bool = False
    correction_strategies: List[str] = Field(default_factory=list)
    correction_attempted: bool = False
    correction_succeeded: bool = False
    revalidated: bool = False
    resolution_status: ResolutionStatus
    why_it_matters: str = ""
    recommended_action: str = ""
    verification_basis: str = "configured_requirement"
    evidence: Optional[str] = None


class ActionableNextStep(BaseModel):
    """Specific, element-grounded recommendation for the user or reviewer."""

    step_id: str
    priority: int
    severity: ResolutionSeverity
    rule_id: str
    title: str
    affected_elements: List[str] = Field(default_factory=list)
    problem: str
    why_it_matters: str
    suggested_fix: str
    can_auto_fix: bool = False
    resolution_status: ResolutionStatus
    action_hint: Optional[str] = None


class ResolutionSummary(BaseModel):
    """Aggregate counts across the resolution lifecycle."""

    issues_detected: int = 0
    issues_auto_resolved: int = 0
    issues_remaining: int = 0
    repairable_unresolved: int = 0
    requires_user_input: int = 0
    requires_professional_review: int = 0
    informational: int = 0


class ResolutionReport(BaseModel):
    """Top-level resolution-aware report attached to ``FloorPlanResponse``."""

    summary: ResolutionSummary = Field(default_factory=ResolutionSummary)
    repair_iterations: int = 0
    repairs_accepted: int = 0
    repairs_reverted: int = 0
    auto_resolved_items: List[ResolutionItem] = Field(default_factory=list)
    remaining_items: List[ResolutionItem] = Field(default_factory=list)
    next_steps: List[ActionableNextStep] = Field(default_factory=list)


_TOL = 0.04
_ROOM_OVERLAP_TOL = 0.05
_MAX_REPAIR_ITERATIONS = 3
_NO_REBALANCE_TYPES = frozenset({
    "terrace",
    "balcony",
    "unit_balcony",
    "dead_corner_storage",
    "unit_stair",
    "t1_stair",
    "shared_stair",
    "primary_stair",
    "ind_stair",
})
_WALL_DEDUCT_M = 0.29


def _geometry_signature(floors: Sequence[Any]) -> str:
    payload = [
        {
            "f": int(getattr(fl, "floor_index", 0) or 0),
            "r": [
                (
                    str(r.room_id),
                    round(float(r.x), 3),
                    round(float(r.y), 3),
                    round(float(r.width_m), 3),
                    round(float(r.depth_m), 3),
                )
                for r in (getattr(fl, "rooms", None) or [])
            ],
            "w": [
                (
                    str(w.window_id),
                    str(getattr(w, "wall_edge", "")),
                    round(float(w.x1), 3),
                    round(float(w.y1), 3),
                    round(float(w.x2), 3),
                    round(float(w.y2), 3),
                )
                for w in (getattr(fl, "windows", None) or [])
            ],
            "d": [
                (
                    str(d.door_id),
                    str(getattr(d, "door_type", "")),
                    str(getattr(d, "swing_direction", "")),
                    round(float(d.x1), 3),
                    round(float(d.y1), 3),
                    round(float(d.x2), 3),
                    round(float(d.y2), 3),
                )
                for d in (getattr(fl, "doors", None) or [])
            ],
        }
        for fl in floors
    ]
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()[:20]


def _snapshot_floor(fl: Any) -> Dict[str, Any]:
    return {
        "rooms": [r.model_copy(deep=True) for r in (getattr(fl, "rooms", None) or [])],
        "doors": [d.model_copy(deep=True) for d in (getattr(fl, "doors", None) or [])],
        "windows": [w.model_copy(deep=True) for w in (getattr(fl, "windows", None) or [])],
    }


def _restore_floor(fl: Any, snap: Dict[str, Any]) -> None:
    fl.rooms[:] = snap["rooms"]
    fl.doors[:] = snap["doors"]
    fl.windows[:] = snap["windows"]


def _room_aspect(w: float, d: float) -> float:
    return max(w, d) / max(min(w, d), 0.01)


def _update_room_derived(room: Any) -> None:
    w = round(float(room.width_m), 2)
    d = round(float(room.depth_m), 2)
    room.x = round(float(room.x), 2)
    room.y = round(float(room.y), 2)
    room.width_m = w
    room.depth_m = d
    room.area_sqm = round(w * d, 2)
    room.aspect_ratio = round(_room_aspect(w, d), 2)


def _floors_geometrically_clean(floors: Sequence[Any]) -> bool:
    """Fast guard: zero overlaps and all rooms inside their envelope."""
    for fl in floors:
        rooms = list(getattr(fl, "rooms", None) or [])
        env = getattr(fl, "envelope", None) or {}
        ew = float(env.get("width", 0.0) or 0.0)
        ed = float(env.get("depth", 0.0) or 0.0)
        for i, a in enumerate(rooms):
            ax1, ay1 = float(a.x), float(a.y)
            ax2, ay2 = ax1 + float(a.width_m), ay1 + float(a.depth_m)
            if float(a.width_m) <= 0.1 or float(a.depth_m) <= 0.1:
                return False
            if ew > 0 and ed > 0:
                if ax1 < -_TOL or ay1 < -_TOL or ax2 > ew + _TOL or ay2 > ed + _TOL:
                    return False
            for b in rooms[i + 1:]:
                ox = min(ax2, float(b.x) + float(b.width_m)) - max(ax1, float(b.x))
                oy = min(ay2, float(b.y) + float(b.depth_m)) - max(ay1, float(b.y))
                if ox > 0.0 and oy > 0.0 and ox * oy > _ROOM_OVERLAP_TOL:
                    return False
    return True


def _hard_error_keys(report: Any) -> set:
    """Identify hard geometry/stacking/safety errors that auto-repair must NEVER introduce."""
    hard_rules = {
        "ADJ-VERTICAL-STACK",
        "ADJ-FORBIDDEN-WALL",
        "CONF-ROOM-OVERLAP",
        "CONF-ROOM-OUT-OF-ENVELOPE",
        "CONF-WALL-INTERSECTION",
        "CONF-UNHOSTED-OPENING",
        "CONF-OPENING-OVERLAP",
        "CIRC-REACHABILITY",
        "STAIR-VERTICAL-ALIGN",
        "DOOR-HOST-BOUNDARY",
    }
    return {
        (
            str(f.rule_id),
            f.floor_index,
            tuple(sorted(str(e.element_id) for e in (f.affected_elements or []))),
        )
        for f in (getattr(report, "findings", None) or [])
        if str(f.severity) == "ERROR" and str(f.rule_id) in hard_rules
    }


def _room_score_key(report: Any) -> Tuple[int, int, int]:
    """Lower is better: (errors, warnings, opening_or_dim_issues)."""
    s = report.summary
    return (int(s.errors), int(s.warnings), int(s.infos))


def _spec_for_room(room: Any, typology: str) -> Any:
    sid = space_type_of(room, typology)
    return ONTOLOGY.get_space(sid) if sid else None


def _max_shrink_for_neighbor(neighbor: Any, typology: str, *, axis: str) -> float:
    """Maximum metres a neighbor may safely surrender along ``axis`` ('x' or 'y').

    Preserves the neighbor's ontology min width, min area, max aspect ratio,
    and ensures non-core/non-terrace/non-stair status.
    """
    if getattr(neighbor, "is_vertical_core", False):
        return 0.0
    if getattr(neighbor, "zone_category", "") in ("terrace",):
        return 0.0
    sid = str(space_type_of(neighbor, typology) or "").lower()
    if sid in _NO_REBALANCE_TYPES:
        return 0.0
    spec = _spec_for_room(neighbor, typology)
    if spec is None:
        return 0.0
    w = float(neighbor.width_m)
    d = float(neighbor.depth_m)
    min_w = float(spec.min_width_m)
    min_a = float(spec.min_area_sqm)
    # Honor the stricter of ontology min_area_sqm and explicit grid_model catalog min
    # so auto-repair never creates an undisclosed shortfall (e.g. bath_2: 3.5 m2 vs 2.8 m2).
    from app.services.floorplan.grid_model import get_explicit_room_catalog_entry
    _cat_nb = get_explicit_room_catalog_entry(str(neighbor.room_id))
    if _cat_nb is not None:
        min_a = max(min_a, float(_cat_nb.get("catalog_min_m2", 0.0) or 0.0))
    max_ar = float(spec.max_aspect_ratio or 10.0)
    # Keep clear dimensions safe when possible by checking whether neighbor
    # already sits above min_w (do not push an already-compliant room below min).
    if axis == "x":
        req_by_area = min_a / max(d, 0.01)
        req_by_ar = d / max(max_ar, 1.0)
        min_dim = max(min_w, req_by_area, req_by_ar)
        # Do not shrink a habitable room below clear minimum + wall deduction if
        # it currently meets it.
        if (w - _WALL_DEDUCT_M) >= min_w and getattr(neighbor, "zone_category", "") in ("public", "private"):
            min_dim = max(min_dim, min_w + _WALL_DEDUCT_M)
        return max(0.0, round(w - min_dim, 2))
    req_by_area = min_a / max(w, 0.01)
    req_by_ar = w / max(max_ar, 1.0)
    min_dim = max(min_w, req_by_area, req_by_ar)
    if (d - _WALL_DEDUCT_M) >= min_w and getattr(neighbor, "zone_category", "") in ("public", "private"):
        min_dim = max(min_dim, min_w + _WALL_DEDUCT_M)
    return max(0.0, round(d - min_dim, 2))


def _shift_doors_and_windows_on_moved_wall(
    fl: Any,
    shared_coord: float,
    new_coord: float,
    span_a: float,
    span_b: float,
    axis: str,
) -> None:
    """Keep doors lying on a shifted partition wall glued to the moved wall."""
    tol = 0.06
    for d in (getattr(fl, "doors", None) or []):
        if axis == "x":
            if abs(float(d.x1) - shared_coord) <= tol and abs(float(d.x2) - shared_coord) <= tol:
                mid_y = (float(d.y1) + float(d.y2)) / 2.0
                if span_a - tol <= mid_y <= span_b + tol:
                    d.x1 = round(new_coord, 2)
                    d.x2 = round(new_coord, 2)
                    d.hinge_x = round(new_coord, 2)
        else:
            if abs(float(d.y1) - shared_coord) <= tol and abs(float(d.y2) - shared_coord) <= tol:
                mid_x = (float(d.x1) + float(d.x2)) / 2.0
                if span_a - tol <= mid_x <= span_b + tol:
                    d.y1 = round(new_coord, 2)
                    d.y2 = round(new_coord, 2)
                    d.hinge_y = round(new_coord, 2)


def _recenter_room_windows(fl: Any, room: Any) -> None:
    """Re-clamp any window attached to ``room`` inside the resized room edge."""
    tol = 0.08
    rx1, ry1 = float(room.x), float(room.y)
    rx2, ry2 = rx1 + float(room.width_m), ry1 + float(room.depth_m)
    for w in (getattr(fl, "windows", None) or []):
        if str(w.room_id) != str(room.room_id):
            continue
        horiz = abs(float(w.y1) - float(w.y2)) <= tol
        edge_a, edge_b = (rx1, rx2) if horiz else (ry1, ry2)
        wa, wb = (
            (min(float(w.x1), float(w.x2)), max(float(w.x1), float(w.x2)))
            if horiz
            else (min(float(w.y1), float(w.y2)), max(float(w.y1), float(w.y2)))
        )
        span = edge_b - edge_a
        if span < 0.70:
            continue
        if wa < edge_a + 0.08 or wb > edge_b - 0.08:
            new_len = round(min(float(w.width_m), max(0.60, span - 0.20)), 2)
            new_a = round(edge_a + (span - new_len) / 2.0, 2)
            new_b = round(new_a + new_len, 2)
            if horiz:
                w.x1, w.x2 = new_a, new_b
            else:
                w.y1, w.y2 = new_a, new_b
            w.width_m = new_len


def _rehost_doors_touching_rooms(
    fl: Any,
    moved_ids: set,
    min_jamb_m: float = 0.10,
) -> bool:
    """Re-host every interior door touching a moved room and verify jamb clearance.

    Returns False (causing rollback) if any door loses a valid shared wall or
    cannot retain >= ``min_jamb_m`` jamb clearance on both ends.
    """
    room_by_id = {str(r.room_id): r for r in (getattr(fl, "rooms", None) or [])}
    tol = 0.06
    for d in (getattr(fl, "doors", None) or []):
        fr_id = str(d.from_room)
        to_id = str(d.to_room)
        if fr_id not in moved_ids and to_id not in moved_ids:
            continue
        if fr_id == "exterior":
            rm = room_by_id.get(to_id)
            if rm is None:
                continue
            horiz = abs(float(d.y1) - float(d.y2)) <= tol
            edge_a, edge_b = (
                (float(rm.x), float(rm.x) + float(rm.width_m))
                if horiz
                else (float(rm.y), float(rm.y) + float(rm.depth_m))
            )
            dw = float(d.width_m)
            if edge_b - edge_a < dw + 2.0 * min_jamb_m - 0.01:
                return False
            da, db = (
                (min(float(d.x1), float(d.x2)), max(float(d.x1), float(d.x2)))
                if horiz
                else (min(float(d.y1), float(d.y2)), max(float(d.y1), float(d.y2)))
            )
            if da < edge_a + min_jamb_m or db > edge_b - min_jamb_m:
                new_a = round(edge_a + (edge_b - edge_a - dw) / 2.0, 2)
                new_b = round(new_a + dw, 2)
                if horiz:
                    d.x1, d.x2 = new_a, new_b
                    d.hinge_x = new_a
                else:
                    d.y1, d.y2 = new_a, new_b
                    d.hinge_y = new_a
            continue
        r_from = room_by_id.get(fr_id)
        r_to = room_by_id.get(to_id)
        if r_from is None or r_to is None:
            continue
        hosted = host_door_on_shared_wall(r_from, r_to, float(d.width_m))
        if hosted is None:
            return False
        d.wall_edge = hosted["wall_edge"]
        d.x1 = hosted["x1"]
        d.y1 = hosted["y1"]
        d.x2 = hosted["x2"]
        d.y2 = hosted["y2"]
        d.hinge_x = hosted["hinge_x"]
        d.hinge_y = hosted["hinge_y"]
        d.width_m = hosted["width_m"]
        # Double-check jamb clearance strictly against the shared wall run.
        horiz = abs(float(d.y1) - float(d.y2)) <= tol
        if horiz:
            lo_w = max(float(r_from.x), float(r_to.x))
            hi_w = min(float(r_from.x) + float(r_from.width_m), float(r_to.x) + float(r_to.width_m))
            lo_d, hi_d = sorted((float(d.x1), float(d.x2)))
        else:
            lo_w = max(float(r_from.y), float(r_to.y))
            hi_w = min(float(r_from.y) + float(r_from.depth_m), float(r_to.y) + float(r_to.depth_m))
            lo_d, hi_d = sorted((float(d.y1), float(d.y2)))
        if min(lo_d - lo_w, hi_w - hi_d) < min_jamb_m - 1e-3:
            return False
    return True


def _replace_furniture_and_fixtures(fl: Any, moved_rooms: Sequence[Any]) -> bool:
    """Re-place furniture and bathroom fixtures inside resized rooms.

    Returns False if any previously-satisfied room cannot fit its catalogue
    inside the new bounds.
    """
    doors = list(getattr(fl, "doors", None) or [])
    for rm in moved_rooms:
        had_furn = bool(getattr(rm, "furniture", None))
        was_furn_ok = all(getattr(it, "is_satisfied", True) for it in (getattr(rm, "furniture", None) or []))
        if getattr(rm, "zone_category", "") not in ("circulation", "terrace"):
            rm.furniture = []
            fu_ok, _items, _warns = place_and_audit_furniture_catalog(rm)
            if had_furn and was_furn_ok and not fu_ok:
                return False
            # Ensure every placed item stays inside the resized room rectangle.
            for it in (rm.furniture or []):
                if (
                    float(it.x) < float(rm.x) - 0.01
                    or float(it.y) < float(rm.y) - 0.01
                    or float(it.x) + float(it.width_m) > float(rm.x) + float(rm.width_m) + 0.01
                    or float(it.y) + float(it.depth_m) > float(rm.y) + float(rm.depth_m) + 0.01
                ):
                    return False
        rid_lc = str(rm.room_id).lower()
        if (
            getattr(rm, "space_type_id", None) != "store"
            and "_store" not in rid_lc
            and any(k in rid_lc for k in ("bath", "toilet", "wc"))
        ):
            rm.fixtures = []
            place_and_audit_bathroom_fixtures(rm, doors)
    return True


def _attempt_row_rebalance(
    fl: Any,
    target: Any,
    need_delta_x: float,
    typology: str,
    rule_id: str,
) -> Optional[Dict[str, Any]]:
    """Try transferring ``need_delta_x`` metres from a same-row neighbor to ``target``."""
    if need_delta_x <= 0.01:
        return None
    rooms = list(getattr(fl, "rooms", None) or [])
    if getattr(target, "is_vertical_core", False):
        return None
    sid_t = str(space_type_of(target, typology) or "").lower()
    if sid_t in _NO_REBALANCE_TYPES:
        return None
    # Restrict transfers within the same unit_id when unit-scoped (T2 apartments)
    t_unit = getattr(target, "unit_id", None)
    is_res_bath = (
        typology in ("T1_SINGLE_FAMILY", "T2_FAMILY_APARTMENT")
        and any(k in str(target.room_id).lower() or k in sid_t for k in ("bath", "toilet", "wc"))
        and "store" not in sid_t
        and "_store" not in str(target.room_id).lower()
    )
    ty1 = float(target.y)
    td = float(target.depth_m)
    tx1 = float(target.x)
    tx2 = tx1 + float(target.width_m)

    # Check right and left neighbors that share the exact same horizontal band.
    candidates: List[Tuple[float, str, Any]] = []
    for nb in rooms:
        if nb is target:
            continue
        if getattr(nb, "unit_id", None) != t_unit:
            continue
        if abs(float(nb.y) - ty1) > _TOL or abs(float(nb.depth_m) - td) > _TOL:
            continue
        nb_x1 = float(nb.x)
        nb_x2 = nb_x1 + float(nb.width_m)
        spare = _max_shrink_for_neighbor(nb, typology, axis="x")
        if spare <= 0.02:
            continue
        if abs(nb_x1 - tx2) <= _TOL:
            candidates.append((spare, "right", nb))
        elif abs(nb_x2 - tx1) <= _TOL:
            candidates.append((spare, "left", nb))

    if not candidates:
        return None

    # Prefer the neighbor with the most spare width.
    candidates.sort(key=lambda item: -item[0])
    for spare, side, nb in candidates:
        give = round(min(spare, need_delta_x), 2)
        if give < 0.03:
            continue
        t_spec = _spec_for_room(target, typology)
        new_tw = float(target.width_m) + give
        new_td = float(target.depth_m)
        if is_res_bath and new_tw * new_td > MAX_RESIDENTIAL_BATH_CEILING_SQM + 0.01:
            continue
        if t_spec and float(t_spec.area_ceiling_sqm or 0.0) > 0:
            ceil_sqm = float(t_spec.area_ceiling_sqm)
            max_allowed = (ceil_sqm + 0.05) if (float(target.area_sqm) <= ceil_sqm + 0.05) else (ceil_sqm * 1.40)
            if new_tw * new_td > max_allowed:
                continue
        snap = _snapshot_floor(fl)
        if side == "right":
            shared_old = round(tx2, 2)
            shared_new = round(tx2 + give, 2)
            target.width_m = round(float(target.width_m) + give, 2)
            nb.x = shared_new
            nb.width_m = round(float(nb.width_m) - give, 2)
        else:
            shared_old = round(tx1, 2)
            shared_new = round(tx1 - give, 2)
            nb.width_m = round(float(nb.width_m) - give, 2)
            target.x = shared_new
            target.width_m = round(float(target.width_m) + give, 2)
        _update_room_derived(target)
        _update_room_derived(nb)
        _shift_doors_and_windows_on_moved_wall(fl, shared_old, shared_new, ty1, ty1 + td, axis="x")
        if not _rehost_doors_touching_rooms(fl, {str(target.room_id), str(nb.room_id)}):
            _restore_floor(fl, snap)
            continue
        _recenter_room_windows(fl, target)
        _recenter_room_windows(fl, nb)
        if not _replace_furniture_and_fixtures(fl, (target, nb)):
            _restore_floor(fl, snap)
            continue
        audit_swings_against_walls_corridors_furniture(fl.doors, fl.rooms)
        return {
            "floor_index": int(getattr(fl, "floor_index", 0) or 0),
            "rule_id": rule_id,
            "strategy": "same_row_width_rebalance",
            "target_room": str(target.room_id),
            "donor_room": str(nb.room_id),
            "delta_m": give,
            "side": side,
        }
    return None


def _needed_width_for_finding(room: Any, finding: Any, typology: str) -> float:
    """Compute exact extra width needed to clear a DIM-WIDTH-MIN / DIM-AREA-MIN / DIM-ASPECT-RATIO finding."""
    spec = _spec_for_room(room, typology)
    if spec is None:
        return 0.0
    w = float(room.width_m)
    d = float(room.depth_m)
    rid = finding.rule_id
    if rid == "DIM-WIDTH-MIN":
        # Only horizontal shortfall can be fixed by horizontal row rebalancing.
        if w <= d + 0.02 and w < float(spec.min_width_m):
            return round(float(spec.min_width_m) - w, 2)
        return 0.0
    if rid == "DIM-AREA-MIN":
        clear_w = w - _WALL_DEDUCT_M if getattr(room, "clear_width_m", None) else w
        req_a = float(spec.min_area_sqm)
        cur_a = w * d
        if cur_a < req_a:
            return round((req_a - cur_a) / max(d, 0.01), 2)
        if clear_w * max(d - _WALL_DEDUCT_M, 0.01) < req_a:
            # Estimate modest expansion only when clear area is slightly short.
            return round(min(0.60, (req_a - cur_a) / max(d, 0.01) + 0.25), 2)
        return 0.0
    if rid == "DIM-ASPECT-RATIO":
        # Only fix when width is the SHORT side (d > max_aspect * w).
        max_ar = float(spec.max_aspect_ratio or 10.0)
        if d > w * max_ar + 0.02:
            target_w = math.ceil((d / max_ar) * 100.0) / 100.0
            return round(max(0.0, target_w - w), 2)
    if rid == "CIRC-CORRIDOR-WIDTH":
        # Match ontology corridor min width for typology.
        min_corr = float(getattr(spec, "min_width_m", 1.0) or 1.0)
        if typology == "T3_LARGE_COMPLEX":
            min_corr = max(min_corr, 1.50)
        elif typology == "T2_FAMILY_APARTMENT":
            min_corr = max(min_corr, 1.25)
        if w <= d + 0.02 and w < min_corr:
            return round(min_corr - w, 2)
    return 0.0


def run_bounded_auto_repair(
    floors: Sequence[Any],
    *,
    building_typology: str,
    duct_shafts: Optional[Sequence[Any]] = None,
    vertical_cores: Optional[Sequence[Any]] = None,
    is_duplex_variant: bool = False,
    lower_floor: Optional[Any] = None,
    max_iterations: int = _MAX_REPAIR_ITERATIONS,
) -> Dict[str, Any]:
    """Run a bounded, deterministic repair-and-revalidate loop over ``floors``.

    Mutates ``floors`` in place only when a repair passes geometric sanity checks
    AND strictly improves the DesignValidationEngine error/warning profile without
    introducing any new ERROR (including vertical stacking against ``lower_floor``
    when provided). Rolls back cleanly otherwise.
    """
    iterations = 0
    accepted: List[Dict[str, Any]] = []
    reverted: List[Dict[str, Any]] = []
    seen_sigs = {_geometry_signature(floors)}
    active_floor_indices = {int(getattr(fl, "floor_index", 0) or 0) for fl in floors}
    eval_floors = [lower_floor, *floors] if lower_floor is not None else list(floors)

    baseline = validate_floor_plan(
        eval_floors,
        building_typology=building_typology,
        duct_shafts=duct_shafts,
        vertical_cores=vertical_cores,
        is_duplex_variant=is_duplex_variant,
    )
    best_report = baseline
    best_key = _room_score_key(baseline)
    best_hard_errors = _hard_error_keys(baseline)

    # Opening clash repair runs first (door/window & window/window, including
    # alternate exterior wall relocation).
    opening_events: List[Dict[str, Any]] = []
    snaps = [_snapshot_floor(fl) for fl in floors]
    moved_openings = resolve_opening_wall_clashes(floors, events=opening_events)
    if moved_openings > 0:
        after_op = validate_floor_plan(
            eval_floors,
            building_typology=building_typology,
            duct_shafts=duct_shafts,
            vertical_cores=vertical_cores,
            is_duplex_variant=is_duplex_variant,
        )
        after_key = _room_score_key(after_op)
        if (
            _floors_geometrically_clean(floors)
            and after_key[0] <= best_key[0]
            and after_key <= best_key
            and not (_hard_error_keys(after_op) - best_hard_errors)
        ):
            best_report = after_op
            best_key = after_key
            best_hard_errors = _hard_error_keys(after_op)
            seen_sigs.add(_geometry_signature(floors))
            for ev in opening_events:
                accepted.append({
                    "rule_id": "CONF-OPENING-OVERLAP",
                    "floor_index": ev["floor_index"],
                    "elements": [ev["window_id"], ev["room_id"], *ev.get("clashed_with", [])],
                    "strategy": ev["strategy"],
                    "root_cause": (
                        f"Window '{ev['window_id']}' overlapped opening(s) "
                        f"{', '.join(ev.get('clashed_with', []))} on the {ev['old_edge']} wall."
                    ),
                    "outcome": (
                        f"Repositioned '{ev['window_id']}' to a free span on the {ev['new_edge']} wall "
                        f"({ev['new_width_m']:.2f} m wide) and revalidated."
                    ),
                    "revalidated": True,
                    "succeeded": True,
                })
        else:
            for fl, snap in zip(floors, snaps):
                _restore_floor(fl, snap)
            reverted.append({
                "rule_id": "CONF-OPENING-OVERLAP",
                "strategy": "opening_relocation",
                "reason": "Revalidation did not confirm improvement without introducing errors.",
            })

    # Iterative targeted room-band rebalancing (bounded, anti-oscillation).
    repairable_rules = ("CIRC-CORRIDOR-WIDTH", "DIM-WIDTH-MIN", "DIM-AREA-MIN", "DIM-ASPECT-RATIO")
    for it in range(max_iterations):
        target_findings = [
            f for f in best_report.findings
            if f.severity in ("ERROR", "WARNING")
            and f.rule_id in repairable_rules
            and f.floor_index in active_floor_indices
        ]
        if not target_findings:
            break
        iterations += 1
        # Highest priority first: ERROR before WARNING, then corridor/width/area/aspect.
        target_findings.sort(
            key=lambda f: (
                0 if f.severity == "ERROR" else 1,
                repairable_rules.index(f.rule_id),
                f.floor_index if f.floor_index is not None else 0,
                f.finding_id,
            )
        )
        progress = False
        for finding in target_findings:
            fi = finding.floor_index
            if fi is None:
                continue
            fl = next((x for x in floors if int(getattr(x, "floor_index", 0) or 0) == fi), None)
            if fl is None or not finding.affected_elements:
                continue
            rm_id = str(finding.affected_elements[0].element_id)
            room = next((r for r in (getattr(fl, "rooms", None) or []) if str(r.room_id) == rm_id), None)
            if room is None:
                continue
            delta = _needed_width_for_finding(room, finding, building_typology)
            if delta <= 0.02:
                continue
            snaps = [_snapshot_floor(x) for x in floors]
            edit = _attempt_row_rebalance(fl, room, delta, building_typology, finding.rule_id)
            if edit is None:
                continue
            sig = _geometry_signature(floors)
            if sig in seen_sigs:
                for x, snap in zip(floors, snaps):
                    _restore_floor(x, snap)
                continue
            candidate_report = validate_floor_plan(
                eval_floors,
                building_typology=building_typology,
                duct_shafts=duct_shafts,
                vertical_cores=vertical_cores,
                is_duplex_variant=is_duplex_variant,
            )
            cand_key = _room_score_key(candidate_report)
            cand_hard_errors = _hard_error_keys(candidate_report)
            if (
                _floors_geometrically_clean(floors)
                and cand_key[0] <= best_key[0]
                and cand_key < best_key
                and not (cand_hard_errors - best_hard_errors)
            ):
                prev_errors = int(best_report.summary.errors)
                prev_warnings = int(best_report.summary.warnings)
                seen_sigs.add(sig)
                best_report = candidate_report
                best_key = cand_key
                best_hard_errors = cand_hard_errors
                accepted.append({
                    "rule_id": finding.rule_id,
                    "floor_index": fi,
                    "elements": [edit["target_room"], edit["donor_room"]],
                    "strategy": edit["strategy"],
                    "root_cause": finding.explanation,
                    "outcome": (
                        f"Rebalanced {edit['delta_m']:.2f} m from '{edit['donor_room']}' to "
                        f"'{edit['target_room']}' on Level F{fi} and revalidated "
                        f"(errors {prev_errors}→{candidate_report.summary.errors}, "
                        f"warnings {prev_warnings}→{candidate_report.summary.warnings})."
                    ),
                    "revalidated": True,
                    "succeeded": True,
                })
                progress = True
                break  # Re-score findings cleanly from the updated geometry.
            # Roll back if validation didn't strictly improve or introduced errors.
            for x, snap in zip(floors, snaps):
                _restore_floor(x, snap)
            reverted.append({
                "rule_id": finding.rule_id,
                "floor_index": fi,
                "elements": [edit["target_room"], edit["donor_room"]],
                "strategy": edit["strategy"],
                "reason": "Revalidation rejected edit (no strict improvement or new error introduced).",
            })
        if not progress:
            break

    return {
        "iterations": iterations,
        "accepted": accepted,
        "reverted": reverted,
        "baseline_errors": int(baseline.summary.errors),
        "baseline_warnings": int(baseline.summary.warnings),
        "final_errors": int(best_report.summary.errors),
        "final_warnings": int(best_report.summary.warnings),
    }


def _map_severity(dv_severity: str, rule_id: str) -> ResolutionSeverity:
    sev = str(dv_severity or "").upper()
    if sev == "ERROR":
        if rule_id.startswith(("CONF-", "CIRC-REACHABILITY", "ADJ-FORBIDDEN", "STAIR-WALL", "DOOR-HOST")):
            return "critical"
        return "high"
    if sev == "WARNING":
        if rule_id.startswith(("CIRC-", "DIM-WIDTH", "DIM-AREA", "ADJ-")):
            return "medium"
        return "low"
    return "informational"


_USER_INPUT_RULES = frozenset({
    "PROGRAMME-DEFICIT",
    "PLATE-SHORT",
    "LAND-01",
    "CLIENT-CONSTRAINT-UNMET",
})
_REPAIRABLE_RULES = frozenset({
    "CONF-OPENING-OVERLAP",
    "CONF-WINDOW-ROOM-MISMATCH",
    "CIRC-CORRIDOR-WIDTH",
    "DIM-WIDTH-MIN",
    "DIM-AREA-MIN",
    "DIM-ASPECT-RATIO",
    "DOOR-SWING-CONFLICT",
})
_PRO_REVIEW_RULES = frozenset({
    "VENT-OPENING-AREA",
    "VENT-KITCHEN-PROVISION",
    "VENT-WINDOW-PRESENCE",
    "STAIR-RISER-TREAD",
    "STAIR-BLONDEL",
    "STAIR-HEADROOM",
    "STAIR-LANDING",
    "STAIR-FLIGHT-WIDTH",
    "STAIR-UNIT-DETAIL-REQ",
    "ACC-SANITARY-CIRCLE",
})


def _extract_engine_auto_resolved(warnings: Sequence[str]) -> List[ResolutionItem]:
    """Convert resolved internal engine operations into transparent auto_resolved records."""
    items: List[ResolutionItem] = []
    seen: set = set()
    swing_flips = 0
    swing_slides = 0
    for idx, raw in enumerate(warnings or []):
        text = str(raw or "").strip()
        if not text:
            continue
        if text.startswith("Swing resolution:"):
            if "Flipped door" in text:
                swing_flips += 1
            elif "sliding buffer" in text:
                swing_slides += 1
            continue
        if text.startswith("OPENING-DECONFLICT:"):
            key = ("OPENING-DECONFLICT", text)
            if key in seen:
                continue
            seen.add(key)
            items.append(ResolutionItem(
                issue_id=f"auto_op_open_{idx}",
                rule_id="OPENING-DECONFLICT",
                category="conflicts",
                severity="medium",
                title="Resolved overlapping door/window openings",
                root_cause="Initial opening placement placed two openings on overlapping host-wall spans.",
                auto_repairable=True,
                correction_strategies=["slide_same_wall", "relocate_exterior_wall"],
                correction_attempted=True,
                correction_succeeded=True,
                revalidated=True,
                resolution_status="auto_resolved",
                recommended_action="No action required; final coordinates are verified disjoint.",
                evidence=text,
            ))
        elif text.startswith("CIRC-REPAIR:"):
            key = ("CIRC-REPAIR", text)
            if key in seen:
                continue
            seen.add(key)
            rooms = re.findall(r"\b([A-Za-z0-9_]+_F\d+)\b", text)
            items.append(ResolutionItem(
                issue_id=f"auto_op_circ_{idx}",
                rule_id="CIRC-REPAIR",
                category="circulation",
                severity="high",
                title="Connected previously isolated room to circulation",
                affected_elements=rooms,
                root_cause="Partitioned room lacked a direct door link to the circulation graph.",
                auto_repairable=True,
                correction_strategies=["insert_circulation_door"],
                correction_attempted=True,
                correction_succeeded=True,
                revalidated=True,
                resolution_status="auto_resolved",
                recommended_action="No action required; BFS reachability is re-verified.",
                evidence=text,
            ))
        elif text.startswith("VENTILATION:"):
            key = ("VENTILATION", text)
            if key in seen:
                continue
            seen.add(key)
            rooms = re.findall(r"\b([A-Za-z0-9_]+_F\d+)\b", text)
            items.append(ResolutionItem(
                issue_id=f"auto_op_vent_{idx}",
                rule_id="VENTILATION",
                category="lighting_ventilation",
                severity="medium",
                title="Added dedicated mechanical exhaust riser for wet room",
                affected_elements=rooms,
                root_cause="Natural opening area was below the wet-room ventilation reference.",
                auto_repairable=True,
                correction_strategies=["add_exhaust_duct_shaft"],
                correction_attempted=True,
                correction_succeeded=True,
                revalidated=True,
                resolution_status="auto_resolved",
                recommended_action="Verify mechanical fan CFM / duct termination during MEP detailing.",
                evidence=text,
            ))
        elif text.startswith("WET-STACK-ALIGN"):
            key = ("WET-STACK-ALIGN", text)
            if key in seen:
                continue
            seen.add(key)
            items.append(ResolutionItem(
                issue_id=f"auto_op_wet_{idx}",
                rule_id="WET-STACK-ALIGN",
                category="adjacency",
                severity="medium",
                title="Aligned upper wet room vertically over ground plumbing stack",
                root_cause="Initial upper-floor wet room edge was offset from the floor below.",
                auto_repairable=True,
                correction_strategies=["vertical_wet_stack_alignment"],
                correction_attempted=True,
                correction_succeeded=True,
                revalidated=True,
                resolution_status="auto_resolved",
                recommended_action="No action required.",
                evidence=text,
            ))
        elif text.startswith("Furniture frontage rebalanced"):
            key = ("FURNITURE-REBALANCE", text)
            if key in seen:
                continue
            seen.add(key)
            items.append(ResolutionItem(
                issue_id=f"auto_op_furn_{idx}",
                rule_id="FURNITURE-REBALANCE",
                category="room_dimensions",
                severity="medium",
                title="Rebalanced row widths to fit full furniture catalogue",
                root_cause="Initial room frontage could not fit the room's furniture clearances.",
                auto_repairable=True,
                correction_strategies=["row_frontage_rebalance"],
                correction_attempted=True,
                correction_succeeded=True,
                revalidated=True,
                resolution_status="auto_resolved",
                recommended_action="No action required.",
                evidence=text,
            ))
        elif text.startswith("Stair flight hazard resolved:"):
            key = ("STAIR-DOOR-SWING", text)
            if key in seen:
                continue
            seen.add(key)
            items.append(ResolutionItem(
                issue_id=f"auto_op_stair_{idx}",
                rule_id="STAIR-DOOR-SWING",
                category="doors_accessibility",
                severity="high",
                title="Eliminated door swing conflict with staircase flight",
                root_cause="Hinged door arc intersected stair tread zone.",
                auto_repairable=True,
                correction_strategies=["convert_to_sliding_door"],
                correction_attempted=True,
                correction_succeeded=True,
                revalidated=True,
                resolution_status="auto_resolved",
                recommended_action="Confirm sliding door specification on door schedule.",
                evidence=text,
            ))
    if swing_flips or swing_slides:
        parts = []
        if swing_flips:
            parts.append(f"{swing_flips} hinge flip(s)")
        if swing_slides:
            parts.append(f"{swing_slides} sliding conversion(s)")
        items.append(ResolutionItem(
            issue_id="auto_op_swings_summary",
            rule_id="DOOR-SWING-RESOLUTION",
            category="doors_accessibility",
            severity="low",
            title=f"Resolved door swing arcs ({', '.join(parts)})",
            root_cause="Default swing orientation swept into adjacent walls, corridors, or furniture.",
            auto_repairable=True,
            correction_strategies=["flip_hinge", "convert_to_sliding_door"],
            correction_attempted=True,
            correction_succeeded=True,
            revalidated=True,
            resolution_status="auto_resolved",
            recommended_action="No action required; review sliding conversions if hinged doors are preferred.",
        ))
    return items


def _category_for_rule(rule_id: str) -> str:
    rid = str(rule_id or "").upper()
    if rid.startswith("DIM-"):
        return "room_dimensions"
    if rid.startswith("CIRC-"):
        return "circulation"
    if rid.startswith(("DOOR-", "ACC-")):
        return "doors_accessibility"
    if rid.startswith("STAIR-"):
        return "staircases"
    if rid.startswith("VENT-"):
        return "lighting_ventilation"
    if rid.startswith("ADJ-"):
        return "adjacency"
    return "conflicts"


def build_resolution_report(
    *,
    design_validation: Optional[Dict[str, Any]],
    warnings: Sequence[str],
    certificate: Optional[Dict[str, Any]] = None,
    repair_meta: Optional[Dict[str, Any]] = None,
) -> ResolutionReport:
    """Build one resolution-aware report combining repairs, validation, and next steps."""
    meta = repair_meta or {}
    auto_resolved: List[ResolutionItem] = []

    for idx, ev in enumerate(meta.get("accepted") or []):
        auto_resolved.append(ResolutionItem(
            issue_id=f"auto_rep_{idx}_{ev.get('rule_id', 'REPAIR')}",
            rule_id=str(ev.get("rule_id") or "REPAIR"),
            category=_category_for_rule(str(ev.get("rule_id") or "")),
            severity="high" if ev.get("rule_id") in ("CONF-OPENING-OVERLAP", "CIRC-CORRIDOR-WIDTH") else "medium",
            title=f"Automatically corrected {ev.get('rule_id')}",
            affected_elements=[str(x) for x in (ev.get("elements") or [])],
            floor_index=ev.get("floor_index"),
            root_cause=str(ev.get("root_cause") or "Detected geometry/dimension issue during pre-output check."),
            auto_repairable=True,
            correction_strategies=[str(ev.get("strategy") or "auto_repair")],
            correction_attempted=True,
            correction_succeeded=True,
            revalidated=bool(ev.get("revalidated", True)),
            resolution_status="auto_resolved",
            recommended_action="No action required; revalidated after correction.",
            evidence=str(ev.get("outcome") or ""),
        ))

    auto_resolved.extend(_extract_engine_auto_resolved(warnings))

    remaining: List[ResolutionItem] = []
    reverted_rules = {str(r.get("rule_id")) for r in (meta.get("reverted") or [])}

    # Include certificate failures that might not appear verbatim in DV findings.
    cert_failures = [str(f).strip() for f in ((certificate or {}).get("failures") or []) if str(f).strip()]
    for idx, cf in enumerate(cert_failures):
        remaining.append(ResolutionItem(
            issue_id=f"cert_fail_{idx}",
            rule_id="CERTIFICATE-FAILURE",
            category="geometry_statutory",
            severity="critical",
            title="Mathematical validity certificate failure",
            root_cause=cf,
            auto_repairable=False,
            correction_strategies=["enlarge_plate", "add_storey", "reduce_programme"],
            correction_attempted=False,
            correction_succeeded=False,
            revalidated=True,
            resolution_status="requires_user_input",
            why_it_matters="The plan cannot be certified until mandatory geometric/statutory failures are cleared.",
            recommended_action="Adjust plot/programme inputs using the measured remediation options or reduce requested rooms.",
            verification_basis="geometric_validation",
            evidence=cf,
        ))

    # Map active (non-PASS) DesignValidationEngine findings.
    dv_findings = (design_validation or {}).get("findings") or []
    for f in dv_findings:
        sev_raw = str(f.get("severity") or "").upper()
        if sev_raw == "PASS":
            continue
        rid = str(f.get("rule_id") or "")
        elems = [
            str(el.get("label") or el.get("element_id"))
            for el in (f.get("affected_elements") or [])
            if isinstance(el, dict)
        ]
        basis = str(f.get("verification_basis") or "configured_requirement")
        sev = _map_severity(sev_raw, rid)
        attempted = rid in reverted_rules
        if sev_raw == "INFO":
            status: ResolutionStatus = (
                "requires_professional_review"
                if basis == "requires_verification"
                else "informational"
            )
            auto_rep = False
        elif rid in _PRO_REVIEW_RULES or basis == "requires_verification":
            status = "requires_professional_review"
            auto_rep = False
        elif rid in _REPAIRABLE_RULES:
            # Known repair strategy, but remaining on final geometry -> plate/neighbour bound.
            status = "repairable_unresolved"
            auto_rep = True
        elif rid in _USER_INPUT_RULES:
            status = "requires_user_input"
            auto_rep = False
        else:
            status = "requires_user_input" if sev in ("critical", "high") else "repairable_unresolved"
            auto_rep = False

        remaining.append(ResolutionItem(
            issue_id=str(f.get("finding_id") or rid),
            rule_id=rid,
            category=str(f.get("category") or "general"),
            severity=sev,
            title=str(f.get("title") or rid),
            affected_elements=elems,
            floor_index=f.get("floor_index"),
            root_cause=str(f.get("explanation") or ""),
            auto_repairable=auto_rep,
            correction_strategies=(
                ["same_row_width_rebalance", "enlarge_plate", "add_storey"]
                if rid in ("DIM-AREA-MIN", "DIM-WIDTH-MIN", "DIM-ASPECT-RATIO", "CIRC-CORRIDOR-WIDTH")
                else (["relocate_exterior_wall", "slide_same_wall"] if rid == "CONF-OPENING-OVERLAP" else [])
            ),
            correction_attempted=attempted,
            correction_succeeded=False,
            revalidated=True,
            resolution_status=status,
            why_it_matters=str(f.get("why_it_matters") or ""),
            recommended_action=str(f.get("suggested_action") or ""),
            verification_basis=basis,
            evidence=f.get("measured_value"),
        ))

    # Build deduplicated, prioritized, actionable "What to do next" list.
    sev_rank = {"critical": 0, "high": 1, "medium": 2, "low": 3, "informational": 4}
    next_steps: List[ActionableNextStep] = []
    seen_step_keys: set = set()
    ordered_remaining = sorted(
        (it for it in remaining if it.resolution_status != "informational"),
        key=lambda it: (sev_rank.get(it.severity, 9), it.rule_id, it.floor_index or 0, it.issue_id),
    )
    for it in ordered_remaining:
        # Collapse identical rule + element title pairs across stacked upper floors
        # so multi-storey buildings don't drown users in 4 identical copies of the
        # same fix recommendation.
        key = (it.rule_id, it.title, it.resolution_status)
        if key in seen_step_keys:
            continue
        seen_step_keys.add(key)
        action_hint = None
        if it.rule_id in ("DIM-AREA-MIN", "DIM-WIDTH-MIN", "DIM-ASPECT-RATIO", "CERTIFICATE-FAILURE"):
            action_hint = "Try 'Enlarge the plate', 'Add a storey', or adjust room count in Next steps."
        elif it.rule_id == "VENT-EXTERIOR-WALL":
            action_hint = "Confirm exhaust airflow rate with an MEP engineer or request a perimeter layout variant."
        elif it.resolution_status == "requires_professional_review":
            action_hint = "Include in licensed architect/MEP review before permit submission."
        next_steps.append(ActionableNextStep(
            step_id=f"step_{len(next_steps) + 1}_{it.rule_id}",
            priority=len(next_steps) + 1,
            severity=it.severity,
            rule_id=it.rule_id,
            title=it.title,
            affected_elements=it.affected_elements,
            problem=it.root_cause,
            why_it_matters=it.why_it_matters or "Affects functional usability, safety, or constructibility.",
            suggested_fix=it.recommended_action or "Review this element and apply a constrained layout adjustment.",
            can_auto_fix=it.auto_repairable,
            resolution_status=it.resolution_status,
            action_hint=action_hint,
        ))
        if len(next_steps) >= 8:
            break

    summary = ResolutionSummary(
        issues_detected=len(auto_resolved) + len(remaining),
        issues_auto_resolved=len(auto_resolved),
        issues_remaining=sum(1 for it in remaining if it.resolution_status != "informational"),
        repairable_unresolved=sum(1 for it in remaining if it.resolution_status == "repairable_unresolved"),
        requires_user_input=sum(1 for it in remaining if it.resolution_status == "requires_user_input"),
        requires_professional_review=sum(1 for it in remaining if it.resolution_status == "requires_professional_review"),
        informational=sum(1 for it in remaining if it.resolution_status == "informational"),
    )
    return ResolutionReport(
        summary=summary,
        repair_iterations=int(meta.get("iterations", 0) or 0),
        repairs_accepted=len(meta.get("accepted") or []),
        repairs_reverted=len(meta.get("reverted") or []),
        auto_resolved_items=auto_resolved,
        remaining_items=remaining,
        next_steps=next_steps,
    )
