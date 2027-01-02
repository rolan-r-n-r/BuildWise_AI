"""Canonical Wall/Door/Window, Staircase & Fixture-Driven Wet-Core Integrity Engine.

Audits every generated floor against ONE shared coordinate geometry model:
- Walls: shared boundaries, duplicate overlaps, exterior/interior classification
- Doors: real host wall, within span, no overlapping openings, no floating doors
- Windows: real exterior wall only, never internal partition, no door clash
- Staircases: Blondel's 2R+T ergonomic rule, flight width, landing, floor alignment
- Wet cores / bathrooms: fixture-clearance-driven minimum & maximum sizing
  (prevents 7.8 m² bloated bathrooms while habitable rooms are squeezed)
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

from pydantic import BaseModel, Field

# Fixture-driven bathroom clearance bounds (WC + basin + shower + door swing)
# WC: 0.85m x 1.35m | Basin: 0.65m x 0.90m | Shower: 0.90m x 0.90m | Clear zone: ~1.0m²
MIN_FIXTURE_BATH_AREA_SQM = 2.80
RECOMMENDED_BATH_MAX_AREA_SQM = 5.40
MAX_RESIDENTIAL_BATH_CEILING_SQM = 6.00
MIN_BATH_CLEAR_WIDTH_M = 1.20


def fixture_sized_bath_depth(width_m: float, available_depth_m: float, max_area_sqm: float = RECOMMENDED_BATH_MAX_AREA_SQM) -> float:
    """Compute architecturally proportional bathroom depth from fixture requirements.

    Never stretches a residential bathroom across an entire 3.6m–5.1m band depth
    merely because leftover strip space exists.
    """
    w = max(float(width_m), 0.8)
    avail = max(float(available_depth_m), 0.8)
    ideal_d = min(avail, max(2.10, round(max_area_sqm / w, 2)))
    # Ensure minimum fixture length
    min_d = min(avail, max(1.80, round(MIN_FIXTURE_BATH_AREA_SQM / w, 2)))
    return round(max(min_d, ideal_d), 2)


class GeometryFinding(BaseModel):
    code: str
    severity: str  # "error" | "warning" | "info"
    floor_index: int
    element_id: str
    message: str
    measured: Optional[str] = None
    required: Optional[str] = None


class GeometryIntegrityReport(BaseModel):
    is_valid: bool = True
    walls_checked: int = 0
    doors_checked: int = 0
    doors_hosted_valid: int = 0
    windows_checked: int = 0
    windows_hosted_valid: int = 0
    stairs_checked: int = 0
    stairs_compliant: int = 0
    bathrooms_checked: int = 0
    bathrooms_oversized: int = 0
    bathrooms_undersized: int = 0
    room_overlaps: int = 0
    duplicate_openings: int = 0
    findings: List[GeometryFinding] = Field(default_factory=list)
    canonical_walls: List[Dict[str, Any]] = Field(default_factory=list)
    opening_bindings: List[Dict[str, Any]] = Field(default_factory=list)
    room_usability: List[Dict[str, Any]] = Field(default_factory=list)
    circulation_audit: Optional[Dict[str, Any]] = None


# Room-type-specific functional usability profiles (all 9 requested types)
ROOM_USABILITY_PROFILES: Dict[str, Dict[str, Any]] = {
    "bedroom": {"min_width_m": 2.40, "min_length_m": 2.80, "min_area_sqm": 9.5, "max_aspect": 1.80, "requires_window": True, "requires_ext": True},
    "kitchen": {"min_width_m": 1.80, "min_length_m": 2.20, "min_area_sqm": 5.0, "max_aspect": 2.00, "requires_window": True, "requires_ext": True},
    "living": {"min_width_m": 3.00, "min_length_m": 3.20, "min_area_sqm": 12.0, "max_aspect": 2.00, "requires_window": True, "requires_ext": True},
    "dining": {"min_width_m": 2.20, "min_length_m": 2.40, "min_area_sqm": 7.0, "max_aspect": 2.00, "requires_window": False, "requires_ext": False},
    "bathroom": {"min_width_m": 1.20, "min_length_m": 1.80, "min_area_sqm": 2.8, "max_area_sqm": 6.0, "max_aspect": 2.00, "requires_window": False, "requires_ext": True},
    "utility": {"min_width_m": 1.10, "min_length_m": 1.20, "min_area_sqm": 1.5, "max_aspect": 2.50, "requires_window": False, "requires_ext": False},
    "corridor": {"min_width_m": 1.00, "min_length_m": 1.20, "min_area_sqm": 1.5, "max_aspect": 8.00, "requires_window": False, "requires_ext": False},
    "staircase": {"min_width_m": 1.80, "min_length_m": 2.20, "min_area_sqm": 5.0, "max_aspect": 2.50, "requires_window": False, "requires_ext": False},
    "balcony": {"min_width_m": 1.00, "min_length_m": 1.80, "min_area_sqm": 2.5, "max_aspect": 3.50, "requires_window": False, "requires_ext": True},
}


def _room_profile_key(room: Any) -> str:
    rid = str(getattr(room, "room_id", "") or "").lower()
    sid = str(getattr(room, "space_type_id", "") or "").lower()
    txt = f"{rid} {sid}"
    if "stair" in txt:
        return "staircase"
    if "balcony" in txt or "terrace" in txt:
        return "balcony"
    if any(k in txt for k in ("corridor", "passage", "lobby", "foyer")):
        return "corridor"
    if any(k in txt for k in ("bath", "toilet", "wc", "washroom")):
        return "bathroom"
    if any(k in txt for k in ("utility", "store", "dry_balcony", "wash")):
        return "utility"
    if "kitchen" in txt:
        return "kitchen"
    if "dining" in txt:
        return "dining"
    if "bed" in txt:
        return "bedroom"
    return "living"


def carve_oversized_bathrooms(rooms: List[Any], floor_index: int, typology: str = "T1_SINGLE_FAMILY") -> int:
    """Split oversized residential bathrooms (> 6.0 m²) into fixture-sized bath + store niche.

    Preserves exact total area, zero overlaps, wet-stack origin `(x, y)`, and door host wall!
    Applied to T1 and T2 baseline (`S0`) so bathroom proportions stay fixture-driven everywhere.
    """
    if "T1" not in typology.upper() and "T2" not in typology.upper():
        return 0
    carved = 0
    existing_ids = {str(getattr(r, "room_id", "")) for r in rooms}
    additions: List[Any] = []
    for r in list(rooms):
        rid = str(getattr(r, "room_id", "") or "")
        if _room_profile_key(r) != "bathroom" or "store" in rid.lower() or "chase" in rid.lower():
            continue
        w, d = float(r.width_m), float(r.depth_m)
        area = w * d
        if area <= MAX_RESIDENTIAL_BATH_CEILING_SQM + 0.05:
            continue
        along_d = d >= w
        if along_d:
            new_d = fixture_sized_bath_depth(w, d, RECOMMENDED_BATH_MAX_AREA_SQM)
            rem_d = round(d - new_d, 2)
            # Reserve wall-thickness deduction (~0.25m) so the carved niche
            # stays >= 0.95m clear width (NBC 2016 store minimum is 0.90m).
            if rem_d < 1.25 or w * rem_d < 2.20:
                continue
            r.depth_m = new_d
            r.area_sqm = round(w * new_d, 2)
            r.aspect_ratio = round(max(w, new_d) / max(min(w, new_d), 0.01), 2)
            _r_rules = list(getattr(r, "applied_rules", None) or [])
            if "FIXTURE-BATH-CARVE" not in _r_rules:
                _r_rules.append("FIXTURE-BATH-CARVE")
            r.applied_rules = _r_rules
            idx = 1
            nid = f"linen_store_{idx}_F{floor_index}"
            while nid in existing_ids:
                idx += 1
                nid = f"linen_store_{idx}_F{floor_index}"
            existing_ids.add(nid)
            niche = r.model_copy(update={
                "room_id": nid,
                "room_name": f"{r.room_name} Linen / Utility Niche",
                "y": round(float(r.y) + new_d, 2),
                "depth_m": rem_d,
                "area_sqm": round(area - r.area_sqm, 2),
                "aspect_ratio": round(max(w, rem_d) / max(min(w, rem_d), 0.01), 2),
                "space_type_id": "store",
                "zone_category": "service",
                "requires_exterior_wall": False,
                "furniture": [],
                "fixtures": [],
                "relaxations": [],
                "applied_rules": list(getattr(r, "applied_rules", None) or []),
            })
            additions.append(niche)
            carved += 1
        else:
            new_w = fixture_sized_bath_depth(d, w, RECOMMENDED_BATH_MAX_AREA_SQM)
            rem_w = round(w - new_w, 2)
            # Reserve wall-thickness deduction (~0.25m) so the carved niche
            # stays >= 0.95m clear width (NBC 2016 store minimum is 0.90m).
            if rem_w < 1.25 or d * rem_w < 2.20:
                continue
            r.width_m = new_w
            r.area_sqm = round(new_w * d, 2)
            r.aspect_ratio = round(max(new_w, d) / max(min(new_w, d), 0.01), 2)
            _r_rules = list(getattr(r, "applied_rules", None) or [])
            if "FIXTURE-BATH-CARVE" not in _r_rules:
                _r_rules.append("FIXTURE-BATH-CARVE")
            r.applied_rules = _r_rules
            idx = 1
            nid = f"linen_store_{idx}_F{floor_index}"
            while nid in existing_ids:
                idx += 1
                nid = f"linen_store_{idx}_F{floor_index}"
            existing_ids.add(nid)
            niche = r.model_copy(update={
                "room_id": nid,
                "room_name": f"{r.room_name} Linen / Utility Niche",
                "x": round(float(r.x) + new_w, 2),
                "width_m": rem_w,
                "area_sqm": round(area - r.area_sqm, 2),
                "aspect_ratio": round(max(rem_w, d) / max(min(rem_w, d), 0.01), 2),
                "space_type_id": "store",
                "zone_category": "service",
                "requires_exterior_wall": False,
                "furniture": [],
                "fixtures": [],
                "relaxations": [],
                "applied_rules": list(getattr(r, "applied_rules", None) or []),
            })
            additions.append(niche)
            carved += 1
    rooms.extend(additions)
    return carved


def build_canonical_walls_and_bind_openings(
    floors: Sequence[Any],
    tol: float = 0.12,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], int]:
    """Build canonical deduplicated wall IDs and bind every door & window by (wall_id, t_start, t_end)."""
    walls_out: List[Dict[str, Any]] = []
    bindings: List[Dict[str, Any]] = []
    dup_openings = 0

    for fl in floors:
        fi = int(getattr(fl, "floor_index", 0) or 0)
        rooms = list(getattr(fl, "rooms", None) or [])
        env = getattr(fl, "envelope", None) or {}
        ew = float(env.get("width", 0.0) or 0.0)
        ed = float(env.get("depth", 0.0) or 0.0)

        # Deduplicate axis-aligned room wall segments per floor
        wall_index: Dict[Tuple[str, float, float, float], Dict[str, Any]] = {}
        wid_counter = 1
        for r in rooms:
            rx1, ry1 = round(float(r.x), 2), round(float(r.y), 2)
            rx2, ry2 = round(rx1 + float(r.width_m), 2), round(ry1 + float(r.depth_m), 2)
            segs = [
                ("H", ry1, min(rx1, rx2), max(rx1, rx2)),
                ("H", ry2, min(rx1, rx2), max(rx1, rx2)),
                ("V", rx1, min(ry1, ry2), max(ry1, ry2)),
                ("V", rx2, min(ry1, ry2), max(ry1, ry2)),
            ]
            for orient, coord, a, b in segs:
                if b - a < 0.15:
                    continue
                key = (orient, coord, a, b)
                if key in wall_index:
                    if str(r.room_id) not in wall_index[key]["room_ids"]:
                        wall_index[key]["room_ids"].append(str(r.room_id))
                    continue
                is_ext = False
                if orient == "H" and (abs(coord) <= tol or (ed > 0 and abs(coord - ed) <= tol)):
                    is_ext = True
                elif orient == "V" and (abs(coord) <= tol or (ew > 0 and abs(coord - ew) <= tol)):
                    is_ext = True
                wid = f"W_F{fi}_{wid_counter:03d}"
                wid_counter += 1
                entry = {
                    "wall_id": wid,
                    "floor_index": fi,
                    "orientation": orient,
                    "x1": a if orient == "H" else coord,
                    "y1": coord if orient == "H" else a,
                    "x2": b if orient == "H" else coord,
                    "y2": coord if orient == "H" else b,
                    "length_m": round(b - a, 2),
                    "classification": "exterior" if is_ext else "interior",
                    "room_ids": [str(r.room_id)],
                }
                wall_index[key] = entry
                walls_out.append(entry)

        fl_walls = [w for w in walls_out if w["floor_index"] == fi]
        used_spans_by_wall: Dict[str, List[Tuple[float, float, str]]] = {}

        def _bind_opening(kind: str, oid: str, x1: float, y1: float, x2: float, y2: float) -> None:
            nonlocal dup_openings
            horiz = abs(y1 - y2) <= tol
            orient = "H" if horiz else "V"
            coord = (y1 + y2) / 2.0 if horiz else (x1 + x2) / 2.0
            oa, ob = (min(x1, x2), max(x1, x2)) if horiz else (min(y1, y2), max(y1, y2))
            host = None
            for w in fl_walls:
                if w["orientation"] != orient:
                    continue
                wcoord = w["y1"] if orient == "H" else w["x1"]
                wa, wb = (w["x1"], w["x2"]) if orient == "H" else (w["y1"], w["y2"])
                if abs(coord - wcoord) <= tol and oa >= wa - tol and ob <= wb + tol:
                    host = w
                    break
            if host is None:
                bindings.append({
                    "opening_id": oid, "kind": kind, "floor_index": fi,
                    "wall_id": None, "t_start": None, "t_end": None,
                    "host_wall_length_m": None, "bound": False, "overlap": False,
                })
                return
            wa, wb = (host["x1"], host["x2"]) if orient == "H" else (host["y1"], host["y2"])
            wlen = max(wb - wa, 0.01)
            t0 = round(max(0.0, min(1.0, (oa - wa) / wlen)), 3)
            t1 = round(max(0.0, min(1.0, (ob - wa) / wlen)), 3)
            overlap = False
            for pt0, pt1, poid in used_spans_by_wall.get(host["wall_id"], []):
                if min(t1, pt1) - max(t0, pt0) > 0.02 and poid != oid:
                    overlap = True
                    dup_openings += 1
                    break
            used_spans_by_wall.setdefault(host["wall_id"], []).append((t0, t1, oid))
            bindings.append({
                "opening_id": oid, "kind": kind, "floor_index": fi,
                "wall_id": host["wall_id"], "classification": host["classification"],
                "t_start": t0, "t_end": t1, "host_wall_length_m": host["length_m"],
                "bound": True, "overlap": overlap,
            })

        for d in (getattr(fl, "doors", None) or []):
            _bind_opening("door", str(d.door_id), float(d.x1), float(d.y1), float(d.x2), float(d.y2))
        for w in (getattr(fl, "windows", None) or []):
            _bind_opening("window", str(w.window_id), float(w.x1), float(w.y1), float(w.x2), float(w.y2))

    return walls_out, bindings, dup_openings


def _collect_blocked_intervals(
    coord: float,
    horiz: bool,
    seg_a: float,
    seg_b: float,
    doors: Sequence[Any],
    windows: Sequence[Any],
    exclude_window_id: str,
    tol: float,
    jamb_m: float = 0.10,
) -> List[Tuple[float, float]]:
    """Collect blocked [a, b] intervals along a wall segment from doors and other windows."""
    blocked: List[Tuple[float, float]] = []
    for d in doors:
        d_horiz = abs(float(d.y1) - float(d.y2)) <= tol
        if d_horiz != horiz:
            continue
        d_coord = float(d.y1) if horiz else float(d.x1)
        if abs(d_coord - coord) > tol:
            continue
        da, db = (
            (min(float(d.x1), float(d.x2)), max(float(d.x1), float(d.x2)))
            if horiz
            else (min(float(d.y1), float(d.y2)), max(float(d.y1), float(d.y2)))
        )
        if db > seg_a and da < seg_b:
            blocked.append((max(seg_a, da - jamb_m), min(seg_b, db + jamb_m)))
    for ow in windows:
        if str(ow.window_id) == exclude_window_id:
            continue
        ow_horiz = abs(float(ow.y1) - float(ow.y2)) <= tol
        if ow_horiz != horiz:
            continue
        ow_coord = float(ow.y1) if horiz else float(ow.x1)
        if abs(ow_coord - coord) > tol:
            continue
        oa, ob = (
            (min(float(ow.x1), float(ow.x2)), max(float(ow.x1), float(ow.x2)))
            if horiz
            else (min(float(ow.y1), float(ow.y2)), max(float(ow.y1), float(ow.y2)))
        )
        if ob > seg_a and oa < seg_b:
            blocked.append((max(seg_a, oa - jamb_m), min(seg_b, ob + jamb_m)))
    return blocked


def _free_spans_on_segment(
    seg_a: float,
    seg_b: float,
    blocked: List[Tuple[float, float]],
    jamb_m: float = 0.10,
) -> List[Tuple[float, float]]:
    """Compute disjoint free [a, b] spans inside [seg_a + jamb_m, seg_b - jamb_m]."""
    sorted_blocked = sorted(blocked)
    spans: List[Tuple[float, float]] = []
    cursor = seg_a + jamb_m
    end = seg_b - jamb_m
    for ba, bb in sorted_blocked:
        if ba > cursor:
            spans.append((cursor, ba))
        cursor = max(cursor, bb)
    if end > cursor:
        spans.append((cursor, end))
    return spans


def resolve_opening_wall_clashes(
    floors: Sequence[Any],
    tol: float = 0.12,
    *,
    events: Optional[List[Dict[str, Any]]] = None,
) -> int:
    """Resolve door/window and window/window overlaps on host walls.

    First tries the largest free span on the window's current wall. If the
    current wall has no free span >= 0.55 m (e.g. a narrow frontage shared with
    the main entry door), relocates the window to the room's exterior envelope
    wall with the largest free span.

    Returns the number of windows repositioned. When ``events`` is provided,
    appends structured resolution records describing each move.
    """
    moved = 0
    min_win_m = 0.55
    for fl in floors:
        fi = int(getattr(fl, "floor_index", 0) or 0)
        doors = list(getattr(fl, "doors", None) or [])
        windows = list(getattr(fl, "windows", None) or [])
        rooms = list(getattr(fl, "rooms", None) or [])
        env = getattr(fl, "envelope", None) or {}
        env_w = float(env.get("width", 0.0) or 0.0)
        env_d = float(env.get("depth", 0.0) or 0.0)
        room_map = {str(r.room_id): r for r in rooms}
        for w in windows:
            horiz = abs(float(w.y1) - float(w.y2)) <= tol
            coord = float(w.y1) if horiz else float(w.x1)
            wa, wb = (
                (min(float(w.x1), float(w.x2)), max(float(w.x1), float(w.x2)))
                if horiz
                else (min(float(w.y1), float(w.y2)), max(float(w.y1), float(w.y2)))
            )
            wlen = wb - wa
            if wlen <= 0.1:
                continue
            clashed_ids: List[str] = []
            for d in doors:
                d_horiz = abs(float(d.y1) - float(d.y2)) <= tol
                if d_horiz != horiz:
                    continue
                d_coord = float(d.y1) if horiz else float(d.x1)
                if abs(d_coord - coord) > tol:
                    continue
                da, db = (
                    (min(float(d.x1), float(d.x2)), max(float(d.x1), float(d.x2)))
                    if horiz
                    else (min(float(d.y1), float(d.y2)), max(float(d.y1), float(d.y2)))
                )
                if min(wb, db) - max(wa, da) > 0.02:
                    clashed_ids.append(str(d.door_id))
            for ow in windows:
                if str(ow.window_id) == str(w.window_id):
                    continue
                ow_horiz = abs(float(ow.y1) - float(ow.y2)) <= tol
                if ow_horiz != horiz:
                    continue
                ow_coord = float(ow.y1) if horiz else float(ow.x1)
                if abs(ow_coord - coord) > tol:
                    continue
                oa, ob = (
                    (min(float(ow.x1), float(ow.x2)), max(float(ow.x1), float(ow.x2)))
                    if horiz
                    else (min(float(ow.y1), float(ow.y2)), max(float(ow.y1), float(ow.y2)))
                )
                if min(wb, ob) - max(wa, oa) > 0.02:
                    clashed_ids.append(str(ow.window_id))
            if not clashed_ids:
                continue
            rm = room_map.get(str(w.room_id))
            if rm is None:
                continue

            old_edge = str(getattr(w, "wall_edge", "") or "")
            old_seg = (float(w.x1), float(w.y1), float(w.x2), float(w.y2))
            seg_a = float(rm.x) if horiz else float(rm.y)
            seg_b = (float(rm.x) + float(rm.width_m)) if horiz else (float(rm.y) + float(rm.depth_m))
            blocked = _collect_blocked_intervals(coord, horiz, seg_a, seg_b, doors, windows, str(w.window_id), tol)
            free_spans = _free_spans_on_segment(seg_a, seg_b, blocked)
            best_same = max(free_spans, key=lambda s: s[1] - s[0]) if free_spans else None

            if best_same is not None and (best_same[1] - best_same[0]) >= min_win_m:
                best_a, best_b = best_same
                avail = best_b - best_a
                new_len = round(min(wlen, avail), 2)
                new_a = round(best_a + (avail - new_len) / 2.0, 2)
                new_b = round(new_a + new_len, 2)
                if horiz:
                    w.x1, w.x2 = new_a, new_b
                else:
                    w.y1, w.y2 = new_a, new_b
                w.width_m = new_len
                moved += 1
                if events is not None:
                    events.append({
                        "floor_index": fi,
                        "window_id": str(w.window_id),
                        "room_id": str(w.room_id),
                        "clashed_with": clashed_ids,
                        "strategy": "slide_same_wall",
                        "old_edge": old_edge,
                        "new_edge": old_edge,
                        "old_segment": old_seg,
                        "new_segment": (float(w.x1), float(w.y1), float(w.x2), float(w.y2)),
                        "new_width_m": new_len,
                    })
                continue

            # Fallback: try alternative exterior envelope walls of the same room.
            alt_candidates: List[Tuple[float, str, bool, float, float, float]] = []
            rx1, ry1 = float(rm.x), float(rm.y)
            rx2, ry2 = rx1 + float(rm.width_m), ry1 + float(rm.depth_m)
            if env_w > 0 and env_d > 0:
                edge_specs = [
                    ("north", True, ry1, rx1, rx2, abs(ry1) <= tol),
                    ("east", False, rx2, ry1, ry2, abs(rx2 - env_w) <= tol),
                    ("south", True, ry2, rx1, rx2, abs(ry2 - env_d) <= tol),
                    ("west", False, rx1, ry1, ry2, abs(rx1) <= tol),
                ]
                for edge_name, e_horiz, e_coord, e_a, e_b, is_ext in edge_specs:
                    if not is_ext:
                        continue
                    if e_horiz == horiz and abs(e_coord - coord) <= tol:
                        continue
                    eblocked = _collect_blocked_intervals(
                        e_coord, e_horiz, e_a, e_b, doors, windows, str(w.window_id), tol
                    )
                    espans = _free_spans_on_segment(e_a, e_b, eblocked)
                    if not espans:
                        continue
                    ea, eb = max(espans, key=lambda s: s[1] - s[0])
                    if eb - ea >= min_win_m:
                        alt_candidates.append((eb - ea, edge_name, e_horiz, e_coord, ea, eb))

            if not alt_candidates:
                continue
            avail, new_edge, e_horiz, e_coord, ea, eb = max(alt_candidates, key=lambda c: c[0])
            new_len = round(min(wlen, avail), 2)
            new_a = round(ea + (avail - new_len) / 2.0, 2)
            new_b = round(new_a + new_len, 2)
            e_coord_r = round(e_coord, 2)
            if e_horiz:
                w.x1, w.y1, w.x2, w.y2 = new_a, e_coord_r, new_b, e_coord_r
            else:
                w.x1, w.y1, w.x2, w.y2 = e_coord_r, new_a, e_coord_r, new_b
            w.wall_edge = new_edge
            w.width_m = new_len
            moved += 1
            if events is not None:
                events.append({
                    "floor_index": fi,
                    "window_id": str(w.window_id),
                    "room_id": str(w.room_id),
                    "clashed_with": clashed_ids,
                    "strategy": "relocate_exterior_wall",
                    "old_edge": old_edge,
                    "new_edge": new_edge,
                    "old_segment": old_seg,
                    "new_segment": (float(w.x1), float(w.y1), float(w.x2), float(w.y2)),
                    "new_width_m": new_len,
                })
    return moved


def evaluate_room_usability(floors: Sequence[Any]) -> List[Dict[str, Any]]:
    """Evaluate every room against its dedicated 9-type functional usability profile."""
    win_rooms = {str(w.room_id) for fl in floors for w in (getattr(fl, "windows", None) or [])}
    door_rooms = {
        rid
        for fl in floors
        for d in (getattr(fl, "doors", None) or [])
        for rid in (str(d.from_room), str(d.to_room))
    }
    results: List[Dict[str, Any]] = []
    for fl in floors:
        fi = int(getattr(fl, "floor_index", 0) or 0)
        env = getattr(fl, "envelope", None) or {}
        ew, ed = float(env.get("width", 0.0) or 0.0), float(env.get("depth", 0.0) or 0.0)
        for r in (getattr(fl, "rooms", None) or []):
            pk = _room_profile_key(r)
            prof = ROOM_USABILITY_PROFILES[pk]
            w, d = float(r.width_m), float(r.depth_m)
            short_s, long_s = min(w, d), max(w, d)
            area = float(r.area_sqm)
            aspect = round(long_s / max(short_s, 0.01), 2)
            has_win = str(r.room_id) in win_rooms
            has_door = str(r.room_id) in door_rooms
            has_ext = (
                ew <= 0 or ed <= 0 or float(r.x) <= 0.1 or float(r.y) <= 0.1
                or float(r.x) + w >= ew - 0.1 or float(r.y) + d >= ed - 0.1
            )
            issues: List[str] = []
            if short_s + 0.05 < prof["min_width_m"]:
                issues.append(f"width {short_s:.2f}m < {prof['min_width_m']:.2f}m")
            if long_s + 0.05 < prof["min_length_m"]:
                issues.append(f"length {long_s:.2f}m < {prof['min_length_m']:.2f}m")
            if area + 0.1 < prof["min_area_sqm"]:
                issues.append(f"area {area:.1f}m² < {prof['min_area_sqm']:.1f}m²")
            if "max_area_sqm" in prof and area > prof["max_area_sqm"] + 0.1:
                issues.append(f"area {area:.1f}m² > {prof['max_area_sqm']:.1f}m² ceiling")
            if aspect > prof["max_aspect"] + 0.05:
                issues.append(f"aspect 1:{aspect:.2f} > 1:{prof['max_aspect']:.2f}")
            if prof["requires_window"] and not has_win:
                issues.append("missing window")
            if prof["requires_ext"] and not has_ext:
                issues.append("no exterior wall")
            if not has_door and pk != "staircase":
                issues.append("no door access")
            furn_ok = None
            if getattr(r, "furniture", None):
                furn_ok = all(getattr(it, "is_satisfied", True) for it in r.furniture)
            results.append({
                "floor_index": fi,
                "room_id": str(r.room_id),
                "profile": pk,
                "width_m": round(w, 2),
                "depth_m": round(d, 2),
                "area_sqm": round(area, 2),
                "aspect_ratio": aspect,
                "has_door": has_door,
                "has_window": has_win,
                "has_exterior_wall": has_ext,
                "furniture_fit": furn_ok,
                "status": "PASS" if not issues else "WARN",
                "issues": issues,
            })
    return results


def evaluate_circulation_organization(
    floors: Sequence[Any],
    typology: str = "T1_SINGLE_FAMILY",
) -> Dict[str, Any]:
    """Audit entrance sequence, public-to-private flow, corridor ratio, dead ends, and unit access."""
    total_area = 0.0
    corridor_area = 0.0
    dead_ends: List[str] = []
    bedroom_passthrough: List[str] = []
    stair_accessible = True
    lift_accessible = True
    kitchen_accessible = True
    entry_sequence = "direct"

    for fl in floors:
        fi = int(getattr(fl, "floor_index", 0) or 0)
        rooms = list(getattr(fl, "rooms", None) or [])
        doors = list(getattr(fl, "doors", None) or [])
        adj: Dict[str, List[str]] = {str(r.room_id): [] for r in rooms}
        adj["exterior"] = []
        for d in doors:
            a, b = str(d.from_room), str(d.to_room)
            adj.setdefault(a, []).append(b)
            adj.setdefault(b, []).append(a)
        for r in rooms:
            a = float(r.area_sqm)
            total_area += a
            if _room_profile_key(r) == "corridor":
                corridor_area += a

        if fi == 0 and adj.get("exterior"):
            first = adj["exterior"][0]
            entry_sequence = f"exterior -> {first}"

        # BFS reachability from exterior (F0) or lobby/stair (upper floors)
        roots = ["exterior"] if fi == 0 and adj.get("exterior") else [
            str(r.room_id) for r in rooms if any(k in str(r.room_id).lower() for k in ("lobby", "stair", "corridor"))
        ]
        visited = set(roots)
        queue = list(roots)
        while queue:
            cur = queue.pop(0)
            for nxt in adj.get(cur, []):
                if nxt not in visited:
                    visited.add(nxt)
                    queue.append(nxt)
        for r in rooms:
            rid = str(r.room_id)
            if "store" in rid.lower() or "chase" in rid.lower():
                continue
            if rid not in visited:
                dead_ends.append(rid)

        room_map = {str(r.room_id): r for r in rooms}
        for r in rooms:
            rid = str(r.room_id)
            pk = _room_profile_key(r)
            if pk == "bedroom":
                non_bath_neighbors = [
                    n for n in adj.get(rid, [])
                    if n in room_map and _room_profile_key(room_map[n]) not in ("bathroom", "balcony", "corridor", "utility")
                ]
                if len(non_bath_neighbors) >= 2:
                    bedroom_passthrough.append(rid)
            elif pk == "kitchen" and not adj.get(rid):
                kitchen_accessible = False
            elif pk == "staircase" and not adj.get(rid):
                stair_accessible = False
            elif "lift" in rid.lower() and not adj.get(rid):
                lift_accessible = False

    corr_pct = round((corridor_area / max(total_area, 0.01)) * 100.0, 1)
    necessity = "excessive" if corr_pct > 25.0 else ("required" if corr_pct >= 5.0 else "minimal_ok")
    return {
        "entrance_sequence": entry_sequence,
        "corridor_area_sqm": round(corridor_area, 2),
        "corridor_ratio_pct": corr_pct,
        "corridor_necessity": necessity,
        "dead_end_rooms": dead_ends,
        "bedroom_privacy_ok": len(bedroom_passthrough) == 0,
        "bedroom_passthrough": bedroom_passthrough,
        "kitchen_accessible": kitchen_accessible,
        "stair_accessible": stair_accessible,
        "lift_accessible": lift_accessible,
        "unit_independence_ok": ("T2" not in typology.upper()) or len(dead_ends) == 0,
    }


def _rooms_overlap_area(a: Any, b: Any) -> float:
    x1 = max(float(a.x), float(b.x))
    y1 = max(float(a.y), float(b.y))
    x2 = min(float(a.x) + float(a.width_m), float(b.x) + float(b.width_m))
    y2 = min(float(a.y) + float(a.depth_m), float(b.y) + float(b.depth_m))
    if x2 - x1 > 0.02 and y2 - y1 > 0.02:
        return round((x2 - x1) * (y2 - y1), 3)
    return 0.0


def _segment_on_room_boundary(x1: float, y1: float, x2: float, y2: float, room: Any, tol: float = 0.12) -> bool:
    rx1, ry1 = float(room.x), float(room.y)
    rx2, ry2 = rx1 + float(room.width_m), ry1 + float(room.depth_m)
    horiz = abs(y1 - y2) <= tol
    vert = abs(x1 - x2) <= tol
    if horiz:
        on_edge = abs(y1 - ry1) <= tol or abs(y1 - ry2) <= tol
        in_span = min(x1, x2) >= rx1 - tol and max(x1, x2) <= rx2 + tol
        return on_edge and in_span
    if vert:
        on_edge = abs(x1 - rx1) <= tol or abs(x1 - rx2) <= tol
        in_span = min(y1, y2) >= ry1 - tol and max(y1, y2) <= ry2 + tol
        return on_edge and in_span
    return False


def _segment_on_envelope_exterior(x1: float, y1: float, x2: float, y2: float, env_w: float, env_d: float, tol: float = 0.12) -> bool:
    on_n = abs(y1) <= tol and abs(y2) <= tol
    on_s = abs(y1 - env_d) <= tol and abs(y2 - env_d) <= tol
    on_w = abs(x1) <= tol and abs(x2) <= tol
    on_e = abs(x1 - env_w) <= tol and abs(x2 - env_w) <= tol
    return on_n or on_s or on_w or on_e


def audit_canonical_geometry(
    floors: Sequence[Any],
    *,
    typology: str = "T1_SINGLE_FAMILY",
    stair_geometry: Optional[Dict[str, Any]] = None,
) -> GeometryIntegrityReport:
    """Validate canonical walls, hosted doors/windows, staircases, overlaps, and fixture-sized wet cores."""
    findings: List[GeometryFinding] = []
    doors_checked = 0
    doors_valid = 0
    windows_checked = 0
    windows_valid = 0
    stairs_checked = 0
    stairs_ok = 0
    baths_checked = 0
    baths_over = 0
    baths_under = 0
    overlaps = 0
    walls_checked = 0
    is_residential = "T1" in typology.upper() or "T2" in typology.upper()

    core_positions: Dict[str, List[Tuple[int, float, float]]] = {}

    for fl in floors:
        fi = int(getattr(fl, "floor_index", 0) or 0)
        rooms = list(getattr(fl, "rooms", None) or [])
        doors = list(getattr(fl, "doors", None) or [])
        windows = list(getattr(fl, "windows", None) or [])
        env = getattr(fl, "envelope", None) or {}
        env_w = float(env.get("width", 0.0) or 0.0)
        env_d = float(env.get("depth", 0.0) or 0.0)
        room_map = {str(r.room_id): r for r in rooms}
        walls_checked += len(rooms) * 4

        # 1. Room-to-room overlap check
        for i in range(len(rooms)):
            for j in range(i + 1, len(rooms)):
                ov = _rooms_overlap_area(rooms[i], rooms[j])
                if ov > 0.05:
                    overlaps += 1
                    findings.append(
                        GeometryFinding(
                            code="WALL-OVERLAP",
                            severity="error",
                            floor_index=fi,
                            element_id=f"{rooms[i].room_id}:{rooms[j].room_id}",
                            message=f"Rooms overlap by {ov:.2f} m² on Level F{fi}.",
                            measured=f"{ov:.2f} m²",
                            required="0.00 m²",
                        )
                    )

        # 2. Door hosting verification
        for d in doors:
            doors_checked += 1
            to_r = room_map.get(str(d.to_room))
            from_id = str(d.from_room)
            x1, y1, x2, y2 = float(d.x1), float(d.y1), float(d.x2), float(d.y2)
            ok_host = True
            if to_r is not None and not _segment_on_room_boundary(x1, y1, x2, y2, to_r):
                ok_host = False
                findings.append(
                    GeometryFinding(
                        code="DOOR-HOST",
                        severity="warning",
                        floor_index=fi,
                        element_id=str(d.door_id),
                        message=f"Door '{d.door_id}' does not sit cleanly on boundary of '{d.to_room}'.",
                    )
                )
            elif from_id == "exterior" and env_w > 0 and env_d > 0:
                if not _segment_on_envelope_exterior(x1, y1, x2, y2, env_w, env_d):
                    ok_host = False
                    findings.append(
                        GeometryFinding(
                            code="DOOR-EXT-HOST",
                            severity="warning",
                            floor_index=fi,
                            element_id=str(d.door_id),
                            message=f"Exterior door '{d.door_id}' does not lie on envelope perimeter.",
                        )
                    )
            if ok_host:
                doors_valid += 1

        # 3. Window exterior-wall hosting verification
        for w in windows:
            windows_checked += 1
            x1, y1, x2, y2 = float(w.x1), float(w.y1), float(w.x2), float(w.y2)
            ok_w = True
            if env_w > 0 and env_d > 0 and not _segment_on_envelope_exterior(x1, y1, x2, y2, env_w, env_d):
                ok_w = False
                findings.append(
                    GeometryFinding(
                        code="WIN-HOST",
                        severity="warning",
                        floor_index=fi,
                        element_id=str(w.window_id),
                        message=f"Window '{w.window_id}' is not hosted on an exterior envelope wall.",
                    )
                )
            if ok_w:
                windows_valid += 1

        # 4. Bathroom fixture-driven sizing & staircase tracking
        for r in rooms:
            rid_lc = str(r.room_id).lower()
            sid_lc = str(getattr(r, "space_type_id", "") or "").lower()
            if "stair" in rid_lc or "stair" in sid_lc:
                stairs_checked += 1
                base_k = rid_lc.split("_f")[0]
                core_positions.setdefault(base_k, []).append((fi, round(float(r.x), 2), round(float(r.y), 2)))
                if float(r.width_m) >= 1.80 and float(r.depth_m) >= 2.20:
                    stairs_ok += 1
                else:
                    findings.append(
                        GeometryFinding(
                            code="STAIR-DIM",
                            severity="error",
                            floor_index=fi,
                            element_id=str(r.room_id),
                            message=f"Staircase '{r.room_id}' box {r.width_m:.2f}×{r.depth_m:.2f}m is below ergonomic minimum.",
                            measured=f"{r.width_m:.2f}×{r.depth_m:.2f}m",
                            required=">= 1.80×2.20m",
                        )
                    )
            if (
                is_residential
                and sid_lc != "store"
                and "store" not in rid_lc
                and "chase" not in rid_lc
                and any(k in rid_lc or k in sid_lc for k in ("bath", "toilet", "wc"))
            ):
                baths_checked += 1
                area = float(r.area_sqm)
                short_side = min(float(r.width_m), float(r.depth_m))
                if area < MIN_FIXTURE_BATH_AREA_SQM - 0.1 or short_side < MIN_BATH_CLEAR_WIDTH_M - 0.05:
                    baths_under += 1
                    findings.append(
                        GeometryFinding(
                            code="WET-UNDER",
                            severity="warning",
                            floor_index=fi,
                            element_id=str(r.room_id),
                            message=f"Bathroom '{r.room_id}' ({area:.1f} m², min side {short_side:.2f}m) is below fixture clearances.",
                            measured=f"{area:.1f} m²",
                            required=f">= {MIN_FIXTURE_BATH_AREA_SQM:.1f} m²",
                        )
                    )
                elif area > MAX_RESIDENTIAL_BATH_CEILING_SQM + 0.05:
                    baths_over += 1
                    findings.append(
                        GeometryFinding(
                            code="WET-OVERSIZE",
                            severity="warning",
                            floor_index=fi,
                            element_id=str(r.room_id),
                            message=(
                                f"Bathroom '{r.room_id}' ({area:.1f} m²) exceeds residential fixture-driven "
                                f"ceiling ({MAX_RESIDENTIAL_BATH_CEILING_SQM:.1f} m²)."
                            ),
                            measured=f"{area:.1f} m²",
                            required=f"<= {MAX_RESIDENTIAL_BATH_CEILING_SQM:.1f} m²",
                        )
                    )

    # 5. Cross-floor staircase vertical alignment
    for base_k, pts in core_positions.items():
        if len(pts) >= 2:
            xs = {p[1] for p in pts}
            ys = {p[2] for p in pts}
            if len(xs) > 1 or len(ys) > 1:
                findings.append(
                    GeometryFinding(
                        code="STAIR-ALIGN",
                        severity="error",
                        floor_index=pts[0][0],
                        element_id=base_k,
                        message=f"Staircase '{base_k}' shifts position across storeys: {pts}.",
                    )
                )

    # Optional Blondel check from engine stair_geometry dict
    if isinstance(stair_geometry, dict) and stair_geometry.get("is_compliant") is False:
        findings.append(
            GeometryFinding(
                code="STAIR-BLONDEL",
                severity="warning",
                floor_index=0,
                element_id="stair_geometry",
                message="Computed staircase geometry failed Blondel ergonomic / headroom compliance.",
            )
        )

    canonical_walls, opening_bindings, dup_openings = build_canonical_walls_and_bind_openings(floors)
    room_usability = evaluate_room_usability(floors)
    circulation_audit = evaluate_circulation_organization(floors, typology=typology)
    has_error = any(f.severity == "error" for f in findings)
    return GeometryIntegrityReport(
        is_valid=not has_error,
        walls_checked=len(canonical_walls),
        doors_checked=doors_checked,
        doors_hosted_valid=doors_valid,
        windows_checked=windows_checked,
        windows_hosted_valid=windows_valid,
        stairs_checked=stairs_checked,
        stairs_compliant=stairs_ok,
        bathrooms_checked=baths_checked,
        bathrooms_oversized=baths_over,
        bathrooms_undersized=baths_under,
        room_overlaps=overlaps,
        duplicate_openings=dup_openings,
        findings=findings,
        canonical_walls=canonical_walls,
        opening_bindings=opening_bindings,
        room_usability=room_usability,
        circulation_audit=circulation_audit,
    )
