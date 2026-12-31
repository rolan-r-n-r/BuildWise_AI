"""remediation.py - deterministic options with engine-measured effects.

A NOT-CERTIFIED plan must offer a next step, not just a warning wall. This
module derives at most five options from the plan's own evidence:

  add_storey        floors + 1
  reduce_programme  drop rooms the engine itself named as below minimum
  accept_rotation   adopt a rotation candidate the site solver evaluated
  enlarge_plate     raise the coverage input toward the programme's need
  switch_scheme     choose another feasible profile from the portfolio

Every option is then re-solved by the SAME engine with only that option's
validated input changed. The numbers shown to the reader are the dry-run's, and
applying the option re-runs the same request, so the new certificate is the
predicted one. The AI later words the options; it never adds one or supplies a
number.
"""
from __future__ import annotations

import hashlib
import json
import math
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
from typing import Any, Dict, List, Optional, Tuple

from app.schemas.floorplan import FloorPlanRequest, max_storeys_for_typology
from app.schemas.remediation import (
    BaselineFacts,
    ExecutionReceipt,
    MeasuredEffect,
    RecommendationExecuteIn,
    RemediationIn,
    RemediationOption,
    RemediationOut,
)
from app.services.floorplan.strategy_escalation import solve_with_escalation
from app.services.plan_verdict import compute_plan_verdict

# Rooms a client can give up without breaking circulation or sanitation. The
# engine named them as squeezed; the option offers the least load-bearing ones.
DROPPABLE_BASES = (
    "study",
    "bed_2",
    "guest_bed",
    "master_bed",
    "puja",
    "store",
    "utility",
    "home_office",
    "servant",
    "exercise",
)
FIXED_PREFIXES = (
    "core_",
    "lobby_",
    "link_",
    "corridor",
    "terrace_",
    "balcony",
    "living",
    "kitchen",
    "dining",
    "bath_",
    "ensuite_",
    "powder",
)
COVERAGE_CEILING = 0.70
MAX_DROPPED_ROOMS = 3
REMEDIATION_MAX_WORKERS = 2
REMEDIATION_BUDGET_SECONDS = 28.0


def _warning_codes(warnings: List[str]) -> List[str]:
    """Finding codes behind a recommendation, not the whole solver log.

    Operational notes (door swings, furniture, telemetry) are not findings a
    client can act on, so they never appear as a card's evidence.
    """
    import re

    evidence = re.compile(
        r"^(PROP-|PROGRAMME-|ROOM-|PLATE-|GATE-|SELECTION-|PLINTH:)"
    )
    codes: List[str] = []
    for warning in warnings:
        code = str(warning or "").strip().split(":", 1)[0].split(" ", 1)[0].upper()
        if code and evidence.match(code) and code not in codes:
            codes.append(code)
    return codes


def _squeezed_rooms(warnings: List[str]) -> List[str]:
    """Room ids named by the engine's PROGRAMME-* / ROOM-MIN rows."""
    import re

    rooms: List[str] = []
    squeeze = re.compile(r"below their minimum:\s*(.+?)\)", re.IGNORECASE)
    room_id = re.compile(r"\b([A-Za-z0-9_]+_F\d+)\b")
    for warning in warnings:
        if not warning.startswith(("ROOM-MIN", "PROGRAMME-")):
            continue
        match = squeeze.search(warning)
        if match:
            candidates = [part.strip() for part in match.group(1).split(",") if part.strip()]
        else:
            candidates = room_id.findall(warning)
        for room in candidates:
            if room and room not in rooms:
                rooms.append(room)
    return rooms


def _basis(warnings: List[str], kind: str = "finding", extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """What this recommendation is based on, from the engine's own rows."""
    rooms = _squeezed_rooms(warnings)
    return {
        "type": kind,
        "codes": _warning_codes(warnings),
        "rooms": rooms[:8],
        "room_count": len(rooms),
        **(extra or {}),
    }


def _constraint(
    option_id: str,
    title: str,
    description: str,
    reason: str,
    basis: Dict[str, Any],
    details: Optional[Dict[str, Any]] = None,
) -> RemediationOption:
    """A named constraint: no patch can make this input valid for this request."""
    return RemediationOption(
        id=option_id,
        title=title,
        description=description,
        patch={},
        available=False,
        constraint_reason=reason,
        basis=basis,
        details={"constraint": True, **(details or {})},
    )


def plan_hash(request: FloorPlanRequest, warnings: List[str], verdict: Optional[str]) -> str:
    payload = {
        "request": request.model_dump(mode="json", exclude_none=True),
        "warnings": list(warnings),
        "verdict": verdict,
    }
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()[:20]


def _base_room(room_id: str) -> str:
    head, sep, tail = str(room_id).lower().rpartition("_f")
    return head if sep and tail.isdigit() else str(room_id).lower()


def droppable_rooms(
    warnings: List[str],
    required_rooms: List[str],
    placed_rooms: Optional[List[str]] = None,
) -> List[str]:
    """Rooms the engine named as below minimum that a client may drop."""
    named: List[str] = []
    for warning in warnings:
        if not warning.startswith("ROOM-MIN"):
            continue
        for token in warning.replace(":", " ").replace(",", " ").split():
            if "_F" not in token:
                continue
            room = token.strip(".;()[]'\"")
            head = room.split("_F")[0].lower()
            if not head or any(head.startswith(p) for p in FIXED_PREFIXES):
                continue
            if not any(head.startswith(b) or b.startswith(head) for b in DROPPABLE_BASES):
                continue
            if room not in named:
                named.append(room)
    room_pool = list(required_rooms or [])
    if not room_pool and placed_rooms:
        # No explicit programme in the request: the plan's own rooms are the
        # programme the reduction would revise.
        room_pool = list(dict.fromkeys(placed_rooms))
    if not room_pool:
        return []
    required_rooms = room_pool
    available = {str(r).lower() for r in required_rooms}
    out: List[str] = []
    for room in named:
        base = _base_room(room)
        match = next(
            (r for r in required_rooms if _base_room(str(r)) == base or str(r).lower() == base),
            None,
        )
        if match is None:
            continue
        if str(match).lower() in available:
            out.append(str(match))
            available.discard(str(match).lower())
        if len(out) >= MAX_DROPPED_ROOMS:
            break
    return out


def _rotate_polygon(vertices: List[Tuple[float, float]], angle_deg: float) -> List[List[float]]:
    """Rotate a polygon about its centroid, preserving area and winding."""
    if not vertices:
        return []
    cx = sum(v[0] for v in vertices) / len(vertices)
    cy = sum(v[1] for v in vertices) / len(vertices)
    rad = math.radians(angle_deg)
    cos_a, sin_a = math.cos(rad), math.sin(rad)
    return [
        [
            round(cx + (x - cx) * cos_a - (y - cy) * sin_a, 3),
            round(cy + (x - cx) * sin_a + (y - cy) * cos_a, 3),
        ]
        for x, y in vertices
    ]


def _plate_area(dump: Dict[str, Any]) -> Optional[float]:
    site = dump.get("site_plan") or {}
    footprint = site.get("footprint") or {}
    if isinstance(footprint.get("area_sqm"), (int, float)):
        return round(float(footprint["area_sqm"]), 2)
    floors = (dump.get("multi_storey") or {}).get("floors") or []
    if floors:
        env = floors[0].get("envelope") or {}
        if isinstance(env.get("area_sqm"), (int, float)):
            return round(float(env["area_sqm"]), 2)
    return None


def _room_count(dump: Dict[str, Any]) -> int:
    ms = dump.get("multi_storey") or {}
    if ms.get("floors"):
        return sum(len(fl.get("rooms") or []) for fl in ms["floors"])
    return len(dump.get("placements") or [])


def _relaxation_count(dump: Dict[str, Any]) -> int:
    rooms: List[Dict[str, Any]] = []
    ms = dump.get("multi_storey") or {}
    if ms.get("floors"):
        for fl in ms["floors"]:
            rooms.extend(fl.get("rooms") or [])
    else:
        rooms.extend(dump.get("placements") or [])
    return sum(len(r.get("relaxations") or []) for r in rooms)


def _polygon_metrics(vertices: List[Tuple[float, float]]) -> Tuple[float, float, Tuple[float, float, float, float], float, float]:
    """Compute (area_sqm, perimeter_m, bbox, width_m, depth_m) from polygon vertices."""
    if len(vertices) < 3:
        return 0.0, 0.0, (0.0, 0.0, 0.0, 0.0), 0.0, 0.0
    xs = [float(v[0]) for v in vertices]
    ys = [float(v[1]) for v in vertices]
    minx, maxx = min(xs), max(xs)
    miny, maxy = min(ys), max(ys)
    area2 = 0.0
    perim = 0.0
    n = len(vertices)
    for i in range(n):
        x1, y1 = float(vertices[i][0]), float(vertices[i][1])
        x2, y2 = float(vertices[(i + 1) % n][0]), float(vertices[(i + 1) % n][1])
        area2 += x1 * y2 - x2 * y1
        perim += math.hypot(x2 - x1, y2 - y1)
    area = round(abs(area2) * 0.5, 2)
    perim = round(perim, 2)
    bbox = (round(minx, 3), round(miny, 3), round(maxx, 3), round(maxy, 3))
    return area, perim, bbox, round(max(maxx - minx, 0.0), 2), round(max(maxy - miny, 0.0), 2)


def _apply_patch(request: FloorPlanRequest, patch: Dict[str, Any]) -> FloorPlanRequest:
    update = dict(patch)
    if "plot_polygon" in update and update["plot_polygon"] is not None:
        from app.schemas.floorplan import PlotPolygonModel

        base = request.plot_polygon
        raw_verts = update["plot_polygon"]
        if isinstance(raw_verts, dict) and isinstance(raw_verts.get("vertices"), list):
            vert_list = raw_verts["vertices"]
        elif isinstance(raw_verts, list):
            vert_list = raw_verts
        else:
            raise ValueError("plot_polygon must be a list of [x, y] vertices.")
        if len(vert_list) < 3:
            raise ValueError("plot_polygon must contain at least 3 vertices.")
        verts: List[Tuple[float, float]] = []
        for idx, v in enumerate(vert_list):
            if not isinstance(v, (list, tuple)) or len(v) < 2:
                raise ValueError(f"plot_polygon vertex {idx} must be a 2D [x, y] coordinate.")
            x_val, y_val = float(v[0]), float(v[1])
            if not (math.isfinite(x_val) and math.isfinite(y_val)):
                raise ValueError(f"plot_polygon vertex {idx} must be finite.")
            verts.append((x_val, y_val))
        # AI-010: recompute bbox, area, perimeter, plot_width_m, plot_depth_m from rotated vertices
        area_sqm, perimeter_m, bbox, width_m, depth_m = _polygon_metrics(verts)
        update["plot_polygon"] = PlotPolygonModel(
            vertices=verts,
            origin_lat=base.origin_lat if base else None,
            origin_lon=base.origin_lon if base else None,
            shape_type=base.shape_type if base else "rectangle",
            has_curved_edges=bool(base.has_curved_edges) if base else False,
            is_regular_rectangle=False,
            area_sqm=area_sqm if area_sqm > 0 else (base.area_sqm if base else 0.0),
            perimeter_m=perimeter_m if perimeter_m > 0 else (base.perimeter_m if base else 0.0),
            bounding_box=bbox,
        )
        if width_m >= 4.0:
            update["plot_width_m"] = width_m
        if depth_m >= 4.0:
            update["plot_depth_m"] = depth_m
    # Re-validate the merged payload through Pydantic so patch fields cannot
    # bypass field bounds (e.g. ground_coverage_ratio, units_per_floor, floors).
    merged = request.model_dump()
    merged.update(update)
    return FloorPlanRequest.model_validate(merged)


def measure(
    request: FloorPlanRequest,
    patch: Dict[str, Any],
    baseline: BaselineFacts,
) -> Tuple[MeasuredEffect, Dict[str, Any]]:
    """Re-solve with the patch and measure what the engine actually produced."""
    started = time.perf_counter()
    patched = _apply_patch(request, patch)
    # The card's dry-run must take the SAME path as Apply: the API runs the
    # strategy ladder, which can select a different step and always publishes
    # the chain line.  Measuring with the bare engine made the card promise 91
    # messages while applying the option returned 92.
    response = solve_with_escalation(patched)
    dump = response.model_dump()
    verdict = compute_plan_verdict(dump)
    cert = dump.get("mathematical_certificate") or {}
    qa = dump.get("qa") or {}
    effects = MeasuredEffect(
        verdict=verdict,
        certificate_valid=bool(cert.get("is_valid")),
        gate_status=qa.get("validation_gate_status"),
        warning_count=len(dump.get("warnings") or []),
        failure_count=len(cert.get("failures") or []),
        relaxation_count=_relaxation_count(dump),
        plate_area_m2=_plate_area(dump),
        rooms_placed=_room_count(dump),
        floors=int((dump.get("multi_storey") or {}).get("total_storeys") or patched.floors or 1),
        status=dump.get("status"),
        delta_warnings=len(dump.get("warnings") or []) - baseline.warning_count,
        delta_failures=len(cert.get("failures") or []) - baseline.failure_count,
        engine_ms=round((time.perf_counter() - started) * 1000.0, 1),
    )
    evidence = {
        "generation_id": dump.get("generation_id"),
        "certificate_id": cert.get("certificate_id"),
        "plan_verdict": verdict,
    }
    return effects, evidence


def build_options(
    payload: RemediationIn,
    *,
    budget_seconds: float = REMEDIATION_BUDGET_SECONDS,
) -> RemediationOut:
    """Derive every applicable option and re-solve each one within bounded concurrency & budget."""
    request = payload.request
    warnings = list(payload.warnings)
    baseline = payload.baseline
    floors = int(request.floors or 1)
    coverage = float(request.ground_coverage_ratio or 0.60)
    options: List[RemediationOption] = []

    # The engine's own strategies come first: both were already solved by the
    # ladder, so their measured effects are real comparisons, not promises.
    # The currently selected strategy still appears, labelled "current" and
    # blocked in the UI, so the reader can see why it is not offered again.
    is_t2 = str(request.building_typology or "") in (
        "residential_multi", "T2_FAMILY_APARTMENT", "apartment"
    )
    current_variant = getattr(request, "partition_variant", None)
    current_units = getattr(request, "units_per_floor", None)
    # The ladder may have selected S1/S2 on a request that never named the
    # variant, so the plan's own selected strategy is part of "current" too.
    strategy_selected = str(getattr(payload, "strategy_selected", None) or "")
    service_row_current = current_variant == "service_row" or strategy_selected == "S1"
    duplex_current = current_variant == "duplex" or strategy_selected == "S2"
    single_unit_current = current_variant == "single_unit" or current_units == 1
    if is_t2:
        options.append(
            RemediationOption(
                id="service_row",
                title=(
                    "Service-row variant (current)"
                    if service_row_current
                    else "Use the service-row variant"
                ),
                description=(
                    "Move each unit's kitchen into the strip beside the core, so the "
                    "bath, living room and bedroom get a legal face. Two units stay two "
                    "units; only the depth-row split changes."
                ),
                patch={"partition_variant": "service_row", "units_per_floor": 2},
                basis=_basis(warnings, "strategy", {"strategy_id": "S1"}),
                details={
                    "engine_tried": True,
                    "strategy_id": "S1",
                    "current": service_row_current,
                    "apply_blocked_reason": (
                        "This is already the selected strategy."
                        if service_row_current
                        else None
                    ),
                },
            )
        )
        # V3 pairs every dwelling with an upper level, so an odd storey count
        # cannot be drawn.  Offering the patch anyway made the card's Apply a
        # guaranteed HTTP 422: the request schema correctly refuses it.  The
        # card is a named constraint here; "add a storey" is the actionable
        # way to make the variant valid.
        duplex_odd_storeys = floors % 2 == 1
        duplex_details = {
            "engine_tried": True,
            "strategy_id": "S2",
            "requires_confirmation": False,
            "dwelling_count_change": "preserved",
            "current": duplex_current,
            "apply_blocked_reason": (
                "This is already the selected strategy."
                if duplex_current
                else None
            ),
        }
        if duplex_odd_storeys:
            options.append(
                _constraint(
                    "duplex",
                    "Two-storey dwellings (V3) unavailable",
                    (
                        "V3 draws four floor-level units per plate and pairs each "
                        "with an upper level. This request has "
                        f"{floors} storeys (odd), so one dwelling would be left "
                        "without its pair. Add a storey to make the storey count "
                        "even, then apply V3."
                    ),
                    (
                        f"The duplex variant needs an even number of storeys; "
                        f"this request has {floors}. The request schema rejects "
                        "the patch with HTTP 422 rather than drawing a different "
                        "building."
                    ),
                    _basis(
                        warnings,
                        "constraint",
                        {
                            "strategy_id": "S2",
                            "current_storeys": floors,
                            "required": "even storeys",
                            "input_change": "floors",
                        },
                    ),
                    {
                        "engine_tried": True,
                        "strategy_id": "S2",
                        "current": duplex_current,
                        "requires_input_change": "floors",
                    },
                )
            )
        else:
            options.append(
                RemediationOption(
                    id="duplex",
                    title=(
                        "Two-storey dwellings (current)"
                        if duplex_current
                        else "Use two-storey dwellings (V3)"
                    ),
                    description=(
                        "Draw four floor-level units per plate and pair the storeys into "
                        "two-storey dwellings joined by internal unit stairs. The "
                        "household count is preserved (eight on a four-storey building), "
                        "not traded for four; wet rooms keep identical footprints so the "
                        "plumbing stacks remain real."
                    ),
                    patch={"partition_variant": "duplex", "units_per_floor": 4},
                    basis=_basis(warnings, "strategy", {"strategy_id": "S2"}),
                    details=duplex_details,
                )
            )
        options.append(
            RemediationOption(
                id="single_unit",
                title=(
                    "One dwelling per floor (current)"
                    if single_unit_current
                    else "One dwelling per floor (V2)"
                ),
                description=(
                    "Give the dwelling the full south rectangle and keep the core, "
                    "lobby and amenity in the north strip. This is the S2 strategy "
                    "the engine searches when two units cannot both meet their "
                    "catalogue minima; the dwelling count is disclosed, not hidden."
                ),
                patch={
                    "partition_variant": "single_unit",
                    "units_per_floor": 1,
                    # The card's dry-run is the confirmed S2 plan: applying it
                    # is the explicit confirmation, after the UI's dialog.
                    "confirm_dwelling_deficit": True,
                },
                basis=_basis(warnings, "strategy", {"strategy_id": "S2_deficit"}),
                details={
                    "engine_tried": True,
                    "strategy_id": "S2_deficit",
                    "requires_confirmation": True,
                    "dwelling_count_change": "8 -> 4",
                    "current": single_unit_current,
                    "apply_blocked_reason": (
                        "This is already the selected strategy."
                        if single_unit_current
                        else None
                    ),
                },
            )
        )

    # AI-008: use centralized typology storey cap; never offer impossible levels
    max_storeys = max_storeys_for_typology(request.building_typology)
    if floors < max_storeys:
        options.append(
            RemediationOption(
                id="add_storey",
                title=f"Add a storey (G+{floors - 1} → G+{floors})" if floors > 1 else "Add a storey",
                description=(
                    "Move the squeezed programme onto another level instead of "
                    "compressing it onto this plate."
                ),
                patch={"floors": floors + 1},
                basis=_basis(warnings, "finding", {"affected": "storeys", "max_storeys": max_storeys}),
            )
        )
    elif floors >= max_storeys:
        options.append(
            _constraint(
                "add_storey",
                f"Maximum storeys reached ({max_storeys})",
                (
                    f"This typology ({request.building_typology}) is capped at "
                    f"{max_storeys} storey(s) by the platform's structural solver rules."
                ),
                f"Cannot add storey {floors + 1}: maximum allowed for {request.building_typology} is {max_storeys}.",
                _basis(warnings, "constraint", {"current_storeys": floors, "max_storeys": max_storeys}),
                {"current_storeys": floors, "max_storeys": max_storeys},
            )
        )

    # AI-009: restrict reduce_programme to T1 single-storey & >=3 remaining rooms
    is_t1_single = str(request.building_typology or "") in ("T1_SINGLE_FAMILY", "residential_single") and floors == 1
    dropped = droppable_rooms(
        warnings,
        list(request.required_rooms or []),
        list(payload.placed_rooms or []),
    )
    if dropped:
        pool = list(request.required_rooms or payload.placed_rooms or [])
        remaining = [r for r in pool if r not in dropped]
        if not is_t1_single:
            options.append(
                _constraint(
                    "reduce_programme",
                    "Reduce programme unavailable",
                    (
                        "Automated room dropping is supported only for single-storey "
                        "T1 residences; multi-unit/multi-storey partitioners do not "
                        "re-solve from required_rooms."
                    ),
                    f"reduce_programme is unsupported for {request.building_typology} with {floors} storey(s).",
                    _basis(warnings, "constraint", {"dropped_candidates": dropped}),
                    {"typology": request.building_typology, "floors": floors},
                )
            )
        elif len(remaining) < 3:
            options.append(
                _constraint(
                    "reduce_programme",
                    "Reduce programme unavailable",
                    "Dropping these rooms would leave fewer than 3 required rooms.",
                    f"Minimum required programme is 3 rooms; dropping {len(dropped)} would leave {len(remaining)}.",
                    _basis(warnings, "constraint", {"dropped_candidates": dropped, "remaining_count": len(remaining)}),
                    {"remaining_count": len(remaining)},
                )
            )
        else:
            options.append(
                RemediationOption(
                    id="reduce_programme",
                    title="Reduce programme",
                    description=(
                        "Drop the rooms the engine named as below minimum: "
                        + ", ".join(r.replace("_", " ") for r in dropped)
                        + "."
                    ),
                    patch={"required_rooms": remaining},
                    basis=_basis(warnings, "finding", {"dropped_rooms": dropped}),
                    details={"dropped_rooms": dropped, "remaining_rooms": remaining},
                )
            )

    rotation_candidates = [
        alt
        for alt in payload.rotation_alternatives
        if isinstance(alt, dict)
        and isinstance(alt.get("angle_deg"), (int, float))
        and abs(float(alt["angle_deg"])) > 0.01
    ]
    if rotation_candidates and request.plot_polygon and request.plot_polygon.vertices:
        best = min(rotation_candidates, key=lambda a: float(a.get("waste_pct", 100.0)))
        angle = round(float(best["angle_deg"]), 1)
        rotated = _rotate_polygon(
            [tuple(v) for v in request.plot_polygon.vertices],
            angle,
        )
        options.append(
            RemediationOption(
                id="accept_rotation",
                title=f"Accept rotation {angle:g}°",
                description=(
                    f"Rotate the footprint onto the axis the site solver measured: "
                    f"{float(best.get('waste_pct', 0.0)):.1f}% waste instead of the "
                    f"current alignment."
                ),
                patch={"plot_polygon": rotated},
                basis={
                    "type": "site-evaluation",
                    "codes": [],
                    "rooms": [],
                    "angle_deg": angle,
                    "waste_pct": best.get("waste_pct"),
                },
                details={"angle_deg": angle, "waste_pct": best.get("waste_pct")},
            )
        )

    deficit = baseline.failure_count and any(
        w.startswith(("PROGRAMME-SQUEEZE", "PLATE-SHORT")) for w in warnings
    )
    if deficit and coverage < COVERAGE_CEILING:
        raised = min(COVERAGE_CEILING, round(coverage + 0.08, 2))
        options.append(
            RemediationOption(
                id="enlarge_plate",
                title="Enlarge the plate",
                description=(
                    f"Raise ground coverage from {coverage * 100:.0f}% to "
                    f"{raised * 100:.0f}% where setbacks and the site allow it."
                ),
                patch={"ground_coverage_ratio": raised},
                basis=_basis(warnings, "finding", {"affected": "plate area"}),
                details={"from_coverage": coverage, "to_coverage": raised},
            )
        )

    candidates = [
        alt
        for alt in payload.scheme_alternatives
        if isinstance(alt, dict)
        and alt.get("feasible")
        and alt.get("scheme_id")
        and alt.get("scheme_id") != payload.selected_scheme_id
    ]
    if candidates:
        best_scheme = max(candidates, key=lambda a: float(a.get("score") or 0.0))
        label = str(best_scheme.get("label") or best_scheme.get("profile") or "another profile")
        options.append(
            RemediationOption(
                id="switch_scheme",
                title=f"Switch to {label}",
                description=(
                    "Re-solve the plate with the profile that scored best for this "
                    "programme and site."
                ),
                patch={
                    "selected_scheme_id": best_scheme["scheme_id"],
                    "include_scheme_alternatives": True,
                },
                basis={
                    "type": "portfolio",
                    "codes": [],
                    "rooms": [],
                    "scheme_id": best_scheme["scheme_id"],
                    "score": best_scheme.get("score"),
                },
                details={
                    "scheme_id": best_scheme["scheme_id"],
                    "score": best_scheme.get("score"),
                },
            )
        )

    started = time.perf_counter()
    # Constraints have no patch to solve; submitting one would measure
    # the unmodified plan and dress a refusal up as a recommendation.
    measurable = [
        option for option in options if option.available and option.patch
    ]
    if measurable:
        max_workers = max(1, min(REMEDIATION_MAX_WORKERS, len(measurable)))
        deadline = started + max(0.05, float(budget_seconds))
        pool = ThreadPoolExecutor(max_workers=max_workers)
        timed_out = False
        try:
            futures = [
                pool.submit(measure, request, option.patch, baseline)
                for option in measurable
            ]
            for option, future in zip(measurable, futures):
                if timed_out:
                    future.cancel()
                    option.error = "Remediation dry-run skipped because server time budget expired."
                    continue
                remaining = max(0.01, deadline - time.perf_counter())
                try:
                    effect, evidence = future.result(timeout=remaining)
                    option.effect = effect
                    option.details = {**option.details, **evidence}
                    if option.id == "enlarge_plate" and effect.plate_area_m2:
                        base_plate = payload.baseline.plate_area_m2 or 0.0
                        if float(effect.plate_area_m2) - float(base_plate) > 0.05:
                            option.title = f"Enlarge the plate to {effect.plate_area_m2:.1f} m²"
                        else:
                            option.title = f"Coverage raised (plate capped at {effect.plate_area_m2:.1f} m² by setbacks)"
                except (FuturesTimeoutError, TimeoutError):
                    timed_out = True
                    future.cancel()
                    option.error = "Remediation dry-run timed out within server time budget."
                except Exception as exc:  # noqa: BLE001 - one option must not sink the rest
                    option.error = str(exc)[:240]
        finally:
            pool.shutdown(wait=not timed_out, cancel_futures=timed_out)

    # When no validated configuration certifies, every card says so with the
    # best measured numbers instead of implying that Apply will certify it.
    measured = [o for o in options if o.effect is not None]
    any_certified = any(o.effect and o.effect.verdict == "CERTIFIED" for o in measured)
    if measured and not any_certified:
        best = min(
            measured,
            key=lambda o: (
                int(o.effect.failure_count or 0),
                int(o.effect.warning_count or 0),
            ),
        )
        for option in measured:
            option.details["no_certified_configuration"] = True
            option.details["best_option_id"] = best.id
            option.details["configuration_note"] = (
                "No validated configuration certifies this programme on this plate. "
                f"Best measured attempt: {best.id.replace('_', ' ')} - "
                f"{best.effect.failure_count} certificate failure(s), "
                f"{best.effect.warning_count} warning(s), "
                f"gate {best.effect.gate_status or 'unknown'}"
                + (
                    f", plate {best.effect.plate_area_m2:.1f} m2"
                    if best.effect.plate_area_m2
                    else ""
                )
                + ". Applying this card re-certifies the result; it does not promise certification."
            )

    out_hash = payload.plan_hash or plan_hash(request, warnings, payload.plan_verdict)
    for option in options:
        option.rec_id = f"rec_{out_hash[:8]}_{option.id}"
        option.execution_mode = "auto_patch" if (option.available and option.patch) else "manual_review"

    return RemediationOut(
        plan_hash=out_hash,
        options=options,
        engine_ms=round((time.perf_counter() - started) * 1000.0, 1),
    )


_SUPPORTED_STRATEGIES = frozenset({
    "service_row",
    "duplex",
    "single_unit",
    "add_storey",
    "reduce_programme",
    "accept_rotation",
    "enlarge_plate",
    "switch_scheme",
})


_ALLOWED_PATCH_KEYS: Dict[str, frozenset] = {
    "service_row": frozenset({"partition_variant", "units_per_floor"}),
    "duplex": frozenset({"partition_variant", "units_per_floor", "floors"}),
    "single_unit": frozenset({"partition_variant", "units_per_floor", "confirm_dwelling_deficit"}),
    "add_storey": frozenset({"floors"}),
    "reduce_programme": frozenset({"required_rooms"}),
    "accept_rotation": frozenset({"plot_polygon", "plot_width_m", "plot_depth_m"}),
    "enlarge_plate": frozenset({"ground_coverage_ratio"}),
    "switch_scheme": frozenset({"selected_scheme_id", "include_scheme_alternatives"}),
}


def _validate_execution_preconditions(req: RecommendationExecuteIn) -> Optional[str]:
    """Validate option preconditions & patch field allow-list before running the solver."""
    if req.strategy_id not in _SUPPORTED_STRATEGIES:
        return f"Unsupported remediation strategy '{req.strategy_id}'."
    if not req.patch:
        return "Recommendation has no executable patch; manual review is required."

    # P1 Security: strictly allow only expected patch keys per strategy
    allowed_keys = _ALLOWED_PATCH_KEYS.get(req.strategy_id, frozenset())
    unexpected = sorted(set(req.patch.keys()) - allowed_keys)
    if unexpected:
        return f"Unexpected patch field(s) for '{req.strategy_id}': {', '.join(unexpected)}."

    base_req = req.request
    floors = int(base_req.floors or 1)
    max_floors = max_storeys_for_typology(base_req.building_typology)

    def _parse_int_patch_floors(raw: Any) -> Optional[int]:
        if isinstance(raw, bool) or not isinstance(raw, int):
            return None
        return raw

    if "floors" in req.patch and _parse_int_patch_floors(req.patch["floors"]) is None:
        return f"Invalid floors value {req.patch['floors']!r}: expected an integer."

    if req.strategy_id == "add_storey":
        new_floors = _parse_int_patch_floors(req.patch["floors"]) if "floors" in req.patch else floors + 1
        assert new_floors is not None
        if new_floors > max_floors:
            return f"Cannot add storey {new_floors}: typology {base_req.building_typology} max is {max_floors}."
        if new_floors <= floors:
            return f"add_storey patch ({new_floors}) does not increase current floors ({floors})."

    if req.strategy_id == "duplex":
        target_floors = _parse_int_patch_floors(req.patch["floors"]) if "floors" in req.patch else floors
        assert target_floors is not None
        if target_floors % 2 == 1:
            return f"Duplex variant requires an even storey count; request has {target_floors}."

    if req.strategy_id == "reduce_programme":
        is_t1_single = str(base_req.building_typology or "") in ("T1_SINGLE_FAMILY", "residential_single") and floors == 1
        if not is_t1_single:
            return f"reduce_programme is supported only for single-storey T1 residences (got {base_req.building_typology}, {floors} storey(s))."
        rem = req.patch.get("required_rooms")
        if not isinstance(rem, list) or len(rem) < 3:
            return "reduce_programme must leave at least 3 required rooms."

    if req.strategy_id == "single_unit" and not (
        req.confirm_dwelling_deficit or req.patch.get("confirm_dwelling_deficit")
    ):
        return "Switching to single_unit requires explicit dwelling deficit confirmation."

    if "floors" in req.patch:
        target = _parse_int_patch_floors(req.patch["floors"])
        assert target is not None
        if target < 1 or target > max_floors:
            return f"Requested floors={target} exceeds typology cap ({max_floors})."

    try:
        _apply_patch(base_req, req.patch)
    except Exception as exc:
        return f"Invalid patch payload: {str(exc)[:200]}"

    return None


def _summarize_plan(dump: Dict[str, Any], fallback_floors: int = 1) -> Dict[str, Any]:
    cert = dump.get("mathematical_certificate") or {}
    qa = dump.get("qa") or {}
    return {
        "verdict": compute_plan_verdict(dump),
        "certificate_valid": bool(cert.get("is_valid")),
        "gate_status": qa.get("validation_gate_status"),
        "warning_count": len(dump.get("warnings") or []),
        "failure_count": len(cert.get("failures") or []),
        "relaxation_count": _relaxation_count(dump),
        "plate_area_m2": _plate_area(dump),
        "rooms_placed": _room_count(dump),
        "floors": int((dump.get("multi_storey") or {}).get("total_storeys") or fallback_floors),
        "status": dump.get("status"),
    }


def execute_recommendation(
    payload: RecommendationExecuteIn,
    *,
    user_id: Optional[str] = None,
    db_path: Optional[str] = None,
) -> ExecutionReceipt:
    """Transactionally execute an engine-verified recommendation and return an ExecutionReceipt."""
    import uuid
    from app.db.project_repository import BlueprintVersionRepository

    started = time.perf_counter()
    exec_id = f"rex_{uuid.uuid4().hex[:12]}"
    trail: List[str] = ["SUGGESTED", "APPROVED"]

    def _record_audit(
        status: str,
        *,
        before_s: Dict[str, Any],
        after_s: Dict[str, Any],
        hash_after: Optional[str] = None,
        version_id: Optional[str] = None,
        error: Optional[str] = None,
    ) -> None:
        if not payload.project_id or not user_id:
            return
        try:
            from app.db.project_repository import ProjectRepository
            if ProjectRepository.get_by_id(payload.project_id, user_id=user_id, db_path=db_path) is None:
                return
            BlueprintVersionRepository.record_execution(
                rec_id=payload.rec_id,
                execution_mode="auto_patch",
                status=status,
                project_id=payload.project_id,
                user_id=user_id,
                plan_hash_before=payload.expected_plan_hash,
                plan_hash_after=hash_after,
                strategy_id=payload.strategy_id,
                before_summary=before_s,
                after_summary=after_s,
                resulting_version_id=version_id,
                error_message=error,
                duration_ms=round((time.perf_counter() - started) * 1000.0, 1),
                db_path=db_path,
            )
        except Exception:
            pass

    before_summary = {
        "warning_count": payload.baseline.warning_count,
        "failure_count": payload.baseline.failure_count,
        "relaxation_count": payload.baseline.relaxation_count,
        "plate_area_m2": payload.baseline.plate_area_m2,
        "floors": int(payload.request.floors or 1),
    }

    pre_err = _validate_execution_preconditions(payload)
    if not pre_err and payload.project_id and payload.expected_plan_hash and user_id:
        try:
            from app.db.project_repository import ProjectRepository
            _current_proj = ProjectRepository.get_by_id(
                payload.project_id, user_id=user_id, db_path=db_path
            )
            _stored_hash = (
                (_current_proj.floor_plan_data or {}).get("plan_hash")
                if _current_proj is not None and isinstance(_current_proj.floor_plan_data, dict)
                else None
            )
            if _stored_hash and str(_stored_hash) != str(payload.expected_plan_hash):
                pre_err = (
                    f"Stale recommendation: expected plan hash '{payload.expected_plan_hash}', "
                    f"but project is now at '{_stored_hash}'. Refresh options before applying."
                )
        except Exception:
            pass
    if pre_err:
        trail.append("REQUIRES_MANUAL_INTERVENTION" if not payload.patch else "FAILED")
        status = trail[-1]
        _record_audit(status, before_s=before_summary, after_s={}, error=pre_err)
        return ExecutionReceipt(
            execution_id=exec_id,
            rec_id=payload.rec_id,
            strategy_id=payload.strategy_id,
            execution_mode="manual_review" if not payload.patch else "auto_patch",
            status=status,  # type: ignore[arg-type]
            state_trail=trail,  # type: ignore[arg-type]
            applied=False,
            plan_hash_before=payload.expected_plan_hash,
            before_summary=before_summary,
            error=pre_err,
            duration_ms=round((time.perf_counter() - started) * 1000.0, 1),
        )

    trail.append("DRY_RUN")
    try:
        patched = _apply_patch(payload.request, payload.patch)
        trail.append("EXECUTING")
        response = solve_with_escalation(patched)
        dump = response.model_dump(mode="json")
    except Exception as exc:
        err_msg = f"Execution rolled back: {type(exc).__name__}: {str(exc)[:240]}"
        trail.append("ROLLED_BACK")
        _record_audit("ROLLED_BACK", before_s=before_summary, after_s={}, error=err_msg)
        return ExecutionReceipt(
            execution_id=exec_id,
            rec_id=payload.rec_id,
            strategy_id=payload.strategy_id,
            execution_mode="auto_patch",
            status="ROLLED_BACK",
            state_trail=trail,  # type: ignore[arg-type]
            applied=False,
            plan_hash_before=payload.expected_plan_hash,
            before_summary=before_summary,
            error=err_msg,
            duration_ms=round((time.perf_counter() - started) * 1000.0, 1),
        )

    if response.multi_storey is None or response.status == "failed":
        err_msg = "Solver refused the patched configuration; previous valid blueprint preserved."
        trail.append("ROLLED_BACK")
        _record_audit("ROLLED_BACK", before_s=before_summary, after_s={}, error=err_msg)
        return ExecutionReceipt(
            execution_id=exec_id,
            rec_id=payload.rec_id,
            strategy_id=payload.strategy_id,
            execution_mode="auto_patch",
            status="ROLLED_BACK",
            state_trail=trail,  # type: ignore[arg-type]
            applied=False,
            plan_hash_before=payload.expected_plan_hash,
            before_summary=before_summary,
            error=err_msg,
            duration_ms=round((time.perf_counter() - started) * 1000.0, 1),
        )

    trail.append("APPLIED")
    after_summary = _summarize_plan(dump, fallback_floors=int(patched.floors or 1))
    hash_after = plan_hash(patched, list(dump.get("warnings") or []), after_summary["verdict"])
    dump["plan_hash"] = hash_after
    trail.append("VALIDATED")

    diff = {
        "delta_warnings": int(after_summary["warning_count"]) - int(before_summary["warning_count"]),
        "delta_failures": int(after_summary["failure_count"]) - int(before_summary["failure_count"]),
        "delta_relaxations": int(after_summary["relaxation_count"]) - int(before_summary["relaxation_count"]),
        "delta_floors": int(after_summary["floors"]) - int(before_summary["floors"]),
        "verdict_after": after_summary["verdict"],
        "gate_after": after_summary["gate_status"],
    }

    applied_patch = dict(payload.patch)
    if "plot_polygon" in applied_patch and patched.plot_polygon is not None:
        applied_patch["plot_polygon"] = patched.plot_polygon.model_dump(mode="json")
        applied_patch["plot_width_m"] = patched.plot_width_m
        applied_patch["plot_depth_m"] = patched.plot_depth_m

    version_id: Optional[str] = None
    persistence_warning: Optional[str] = None
    _can_persist = False
    if payload.project_id:
        try:
            from app.db.project_repository import ProjectRepository
            # Defense-in-depth IDOR check: require verified ownership before writing versions/audits
            _owned = ProjectRepository.get_by_id(
                payload.project_id, user_id=user_id, db_path=db_path
            ) if user_id else None
            _can_persist = _owned is not None
        except Exception as exc:
            _can_persist = False
            persistence_warning = f"Could not verify project ownership for version persistence: {type(exc).__name__}."

    if payload.project_id and _can_persist:
        try:
            ver = BlueprintVersionRepository.create_version(
                project_id=payload.project_id,
                floor_plan_data=dump,
                user_id=user_id,
                change_trigger=f"remediation:{payload.strategy_id}",
                plan_hash=hash_after,
                notes=f"Executed {payload.rec_id} ({payload.strategy_id})",
                db_path=db_path,
            )
            version_id = ver.id
        except Exception as exc:
            import logging
            logging.getLogger(__name__).exception(
                "Failed to persist blueprint version for project %s (rec=%s)", payload.project_id, payload.rec_id
            )
            version_id = None
            persistence_warning = (
                f"Recommendation was applied in-memory, but saving the new blueprint version failed ({type(exc).__name__})."
            )

    if _can_persist:
        _record_audit(
            "VALIDATED",
            before_s=before_summary,
            after_s=after_summary,
            hash_after=hash_after,
            version_id=version_id,
            error=persistence_warning,
        )

    return ExecutionReceipt(
        execution_id=exec_id,
        rec_id=payload.rec_id,
        strategy_id=payload.strategy_id,
        execution_mode="auto_patch",
        status="VALIDATED",
        state_trail=trail,  # type: ignore[arg-type]
        applied=True,
        plan_hash_before=payload.expected_plan_hash,
        plan_hash_after=hash_after,
        before_summary=before_summary,
        after_summary=after_summary,
        diff=diff,
        applied_patch=applied_patch,
        resulting_version_id=version_id,
        persistence_warning=persistence_warning,
        floor_plan=dump,
        duration_ms=round((time.perf_counter() - started) * 1000.0, 1),
    )
