"""Normalized geometry adapter & shared precomputed context for validation rules.

Decouples validation rules from SoleGeometryEngine internals so the engine can
evaluate:
  1. Live MultiStoreyBuildingModel / FloorPlanResponse instances during generation
  2. Serialized FloorPlanResponse dicts loaded from saved projects
  3. Minimal external/manual JSON geometries conforming to the floors schema

All spatial derived structures (canonical walls, opening bindings, room
adjacency pairs, door connectivity graph, exterior wall touches, swing arcs)
are computed ONCE per ValidationContext and reused across all rules.
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from shapely.geometry import Polygon, box as shp_box

from app.schemas.design_validation import AffectedElement, DesignValidationConfig
from app.services.floorplan.geometry_integrity import (
    _segment_on_envelope_exterior,
    _segment_on_room_boundary,
    build_canonical_walls_and_bind_openings,
)
from app.services.floorplan.living_quality import compute_door_swing_polygon
from app.services.floorplan.ontology import ONTOLOGY, SpaceTypeSpec
from app.schemas.multi_floor_plan import MultiFloorDoorGeometry


def _get(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _safe_float(val: Any, default: float = 0.0) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return default
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(f):
        return None
    return f


def _safe_int(val: Any, default: int = 0) -> int:
    if val is None or isinstance(val, bool):
        return default
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def _ident_value(room_raw: Any, key: str, default: Any = None) -> Any:
    ident = _get(room_raw, "identity")
    if ident is None:
        return default
    return _get(ident, key, default)


@dataclass
class NormalizedRoom:
    room_id: str
    room_name: str
    floor_index: int
    x: float
    y: float
    width_m: float
    depth_m: float
    area_sqm: float
    zone: str
    zone_category: str
    space_type_id: Optional[str]
    spec: Optional[SpaceTypeSpec]
    unit_id: Optional[str]
    dwelling_id: Optional[str]
    is_vertical_core: bool
    is_wet: bool
    is_sanitary: bool
    requires_exterior_wall: bool
    daylight_required: bool
    relaxations: List[Dict[str, Any]]
    fixtures: List[Any]
    furniture: List[Any]
    clear_width_m: Optional[float] = None
    clear_depth_m: Optional[float] = None
    clear_area_sqm: Optional[float] = None
    raw: Any = None

    @property
    def short_side_m(self) -> float:
        return min(self.width_m, self.depth_m)

    @property
    def long_side_m(self) -> float:
        return max(self.width_m, self.depth_m)

    @property
    def aspect_ratio(self) -> float:
        short = self.short_side_m
        if short <= 1e-6:
            return float("inf")
        return self.long_side_m / short

    @property
    def bounds(self) -> Tuple[float, float, float, float]:
        return (round(self.x, 3), round(self.y, 3), round(self.width_m, 3), round(self.depth_m, 3))

    def to_element(self) -> AffectedElement:
        etype = "stair" if self.is_vertical_core and "stair" in f"{self.room_id} {self.space_type_id or ''}".lower() else (
            "corridor" if self.zone_category == "circulation" else "room"
        )
        return AffectedElement(
            element_id=self.room_id,
            element_type=etype,  # type: ignore[arg-type]
            label=self.room_name,
            floor_index=self.floor_index,
            bounds=self.bounds,
        )


@dataclass
class NormalizedDoor:
    door_id: str
    floor_index: int
    from_room: str
    to_room: str
    wall_edge: str
    x1: float
    y1: float
    x2: float
    y2: float
    hinge_x: float
    hinge_y: float
    swing_direction: str
    width_m: float
    door_type: str
    raw: Any = None

    @property
    def segment(self) -> Tuple[float, float, float, float]:
        return (round(self.x1, 3), round(self.y1, 3), round(self.x2, 3), round(self.y2, 3))

    def to_element(self) -> AffectedElement:
        return AffectedElement(
            element_id=self.door_id,
            element_type="door",
            label=f"Door {self.door_id}",
            floor_index=self.floor_index,
            segment=self.segment,
        )

    def swing_polygon(self) -> Optional[Polygon]:
        try:
            edge = self.wall_edge if self.wall_edge in ("north", "south", "east", "west", "vertical", "horizontal") else (
                "horizontal" if abs(self.y1 - self.y2) <= 0.05 else "vertical"
            )
            sdir = self.swing_direction if self.swing_direction in (
                "inward_right", "inward_left", "outward_right", "outward_left"
            ) else "inward_right"
            dtype = self.door_type if self.door_type in ("standard", "fire_rated", "sliding", "dock_shutter") else "standard"
            geom = MultiFloorDoorGeometry(
                door_id=self.door_id,
                floor_index=self.floor_index,
                from_room=self.from_room,
                to_room=self.to_room,
                wall_edge=edge,  # type: ignore[arg-type]
                x1=self.x1,
                y1=self.y1,
                x2=self.x2,
                y2=self.y2,
                hinge_x=self.hinge_x,
                hinge_y=self.hinge_y,
                swing_direction=sdir,  # type: ignore[arg-type]
                width_m=max(0.1, self.width_m),
                door_type=dtype,  # type: ignore[arg-type]
            )
            return compute_door_swing_polygon(geom)
        except Exception:
            return None


@dataclass
class NormalizedWindow:
    window_id: str
    floor_index: int
    room_id: str
    wall_edge: str
    x1: float
    y1: float
    x2: float
    y2: float
    width_m: float
    sill_height_m: float
    raw: Any = None

    @property
    def segment(self) -> Tuple[float, float, float, float]:
        return (round(self.x1, 3), round(self.y1, 3), round(self.x2, 3), round(self.y2, 3))

    def to_element(self) -> AffectedElement:
        return AffectedElement(
            element_id=self.window_id,
            element_type="window",
            label=f"Window {self.window_id}",
            floor_index=self.floor_index,
            segment=self.segment,
        )


@dataclass
class FloorContext:
    floor_index: int
    floor_name: str
    env_x: float
    env_y: float
    env_w: float
    env_d: float
    env_area_sqm: float
    is_multi_wing: bool
    rooms: List[NormalizedRoom] = field(default_factory=list)
    doors: List[NormalizedDoor] = field(default_factory=list)
    windows: List[NormalizedWindow] = field(default_factory=list)
    room_by_id: Dict[str, NormalizedRoom] = field(default_factory=dict)
    duplicate_room_ids: List[str] = field(default_factory=list)
    stair_geometry: Optional[Dict[str, Any]] = None
    stair_schedule: List[Dict[str, Any]] = field(default_factory=list)
    wall_graph: Optional[Dict[str, Any]] = None
    room_boxes: Dict[str, Polygon] = field(default_factory=dict)
    shared_walls: Dict[Tuple[str, str], float] = field(default_factory=dict)
    door_adj: Dict[str, Set[str]] = field(default_factory=dict)
    windows_by_room: Dict[str, List[NormalizedWindow]] = field(default_factory=dict)
    doors_by_room: Dict[str, List[NormalizedDoor]] = field(default_factory=dict)
    exterior_edges_by_room: Dict[str, List[str]] = field(default_factory=dict)
    swing_polys: Dict[str, Optional[Polygon]] = field(default_factory=dict)
    canonical_walls: List[Dict[str, Any]] = field(default_factory=list)
    opening_bindings: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    raw: Any = None


@dataclass
class ValidationContext:
    building_typology: str
    config: DesignValidationConfig
    floors: List[FloorContext] = field(default_factory=list)
    duct_shafts: List[Any] = field(default_factory=list)
    vertical_cores: List[Any] = field(default_factory=list)
    geometry_hash: str = ""
    input_warnings: List[str] = field(default_factory=list)
    occupant_load: int = 0
    is_duplex_variant: bool = False
    egress_distances_satisfied: Optional[bool] = None
    raw_certificate: Optional[Dict[str, Any]] = None
    raw_plan: Optional[Dict[str, Any]] = None


def _is_sanitary_room(space_type_id: Optional[str], room_id: str, spec: Optional[SpaceTypeSpec]) -> bool:
    if spec is not None and spec.function.value == "sanitation":
        return True
    txt = f"{space_type_id or ''} {room_id}".lower()
    return any(k in txt for k in ("bath", "toilet", "wc", "washroom", "powder", "sanitary"))


def _is_wet_room(room_raw: Any, space_type_id: Optional[str], room_id: str, zone_cat: str, spec: Optional[SpaceTypeSpec]) -> bool:
    ident_wet = _ident_value(room_raw, "is_wet")
    if ident_wet is not None:
        return bool(ident_wet)
    if spec is not None:
        return bool(spec.is_wet)
    txt = f"{space_type_id or ''} {room_id}".lower()
    if any(k in txt for k in ("bath", "toilet", "wc", "kitchen", "wash", "sanitary", "utility", "pantry", "worker_amenity")):
        return True
    return zone_cat == "service" and "store" not in txt and "server" not in txt and "electrical" not in txt


def _shared_wall_length(a: NormalizedRoom, b: NormalizedRoom, tol: float = 0.12) -> float:
    x_ov = min(a.x + a.width_m, b.x + b.width_m) - max(a.x, b.x)
    y_ov = min(a.y + a.depth_m, b.y + b.depth_m) - max(a.y, b.y)
    if y_ov > tol and (abs(a.x + a.width_m - b.x) <= tol or abs(b.x + b.width_m - a.x) <= tol):
        return round(y_ov, 3)
    if x_ov > tol and (abs(a.y + a.depth_m - b.y) <= tol or abs(b.y + b.depth_m - a.y) <= tol):
        return round(x_ov, 3)
    return 0.0


def _room_exterior_edges(r: NormalizedRoom, env_x: float, env_y: float, env_w: float, env_d: float, tol: float = 0.12) -> List[str]:
    if env_w <= 0 or env_d <= 0:
        return []
    edges: List[str] = []
    if abs(r.x - env_x) <= tol:
        edges.append("west")
    if abs((r.x + r.width_m) - (env_x + env_w)) <= tol:
        edges.append("east")
    if abs(r.y - env_y) <= tol:
        edges.append("north")
    if abs((r.y + r.depth_m) - (env_y + env_d)) <= tol:
        edges.append("south")
    return edges


def _compute_geometry_hash(floors: Sequence[FloorContext]) -> str:
    # Keep hash identical to certification_binding["geometry_hash"] in engine.py
    sig = [
        (
            fl.floor_index,
            [
                (r.room_id, round(r.x, 3), round(r.y, 3), round(r.width_m, 3), round(r.depth_m, 3))
                for r in fl.rooms
            ],
        )
        for fl in floors
    ]
    blob = json.dumps(sig, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()[:20]


def _normalize_single_floor(
    raw_fl: Any,
    typology: str,
    input_warnings: List[str],
    boundary_tol: float,
) -> FloorContext:
    fi = _safe_int(_get(raw_fl, "floor_index", 0), 0)
    fname = str(_get(raw_fl, "floor_name", f"Level F{fi}") or f"Level F{fi}")
    env = _get(raw_fl, "envelope", {}) or {}
    raw_env_x = _safe_float(_get(env, "x", 0.0), 0.0) or 0.0
    raw_env_y = _safe_float(_get(env, "y", 0.0), 0.0) or 0.0
    env_w = _safe_float(_get(env, "width", 0.0), 0.0) or 0.0
    env_d = _safe_float(_get(env, "depth", 0.0), 0.0) or 0.0
    env_area = _safe_float(_get(env, "area_sqm", 0.0), 0.0) or round(env_w * env_d, 2)
    wings = _get(env, "wings", None)
    is_multi_wing = isinstance(wings, list) and len(wings) > 1

    # Optional clear-dimension lookup from room_schedule
    clear_map: Dict[str, Dict[str, float]] = {}
    for row in (_get(raw_fl, "room_schedule", None) or []):
        if isinstance(row, dict) and row.get("room_id"):
            cw = _safe_float(row.get("clear_width_m"), None)
            cd = _safe_float(row.get("clear_depth_m"), None)
            ca = _safe_float(row.get("clear_area_sqm"), None)
            entry: Dict[str, float] = {}
            if cw is not None and cw > 0:
                entry["w"] = cw
            if cd is not None and cd > 0:
                entry["d"] = cd
            if ca is not None and ca > 0:
                entry["a"] = ca
            if entry:
                clear_map[str(row["room_id"])] = entry

    rooms: List[NormalizedRoom] = []
    room_by_id: Dict[str, NormalizedRoom] = {}
    dup_ids: List[str] = []

    for idx, rr in enumerate(_get(raw_fl, "rooms", None) or []):
        rid = str(_get(rr, "room_id", f"room_{idx}_F{fi}") or f"room_{idx}_F{fi}")
        rname = str(_get(rr, "room_name", _ident_value(rr, "name", rid)) or rid)
        x = _safe_float(_get(rr, "x"), None)
        y = _safe_float(_get(rr, "y"), None)
        w = _safe_float(_get(rr, "width_m", _get(rr, "width")), None)
        d = _safe_float(_get(rr, "depth_m", _get(rr, "depth", _get(rr, "height"))), None)
        if x is None or y is None or w is None or d is None:
            input_warnings.append(f"Skipped room '{rid}' on F{fi}: missing or non-finite coordinates/dimensions.")
            continue
        if w <= 0.0 or d <= 0.0:
            input_warnings.append(f"Room '{rid}' on F{fi} has non-positive dimension ({w} x {d} m).")
            w = max(0.0, w)
            d = max(0.0, d)
        raw_area = _safe_float(_get(rr, "area_sqm"), None)
        area = raw_area if (raw_area is not None and raw_area > 0) else round(w * d, 2)

        sid = _get(rr, "space_type_id") or _ident_value(rr, "space_type_id")
        if not sid:
            sid = ONTOLOGY.resolve_space_id(rid, typology)
        sid_str = str(sid) if sid else None
        spec = ONTOLOGY.get_space(sid_str) if sid_str else None
        zone_cat = str(_get(rr, "zone_category", _get(rr, "zone", "")) or "").lower()
        if zone_cat not in ("public", "private", "service", "circulation", "industrial_bay", "terrace"):
            zone_cat = spec.zone.value if spec else "public"
        zone = str(_get(rr, "zone", "CENTER") or "CENTER")
        is_core = bool(_get(rr, "is_vertical_core", False) or (spec and spec.is_vertical_core))
        is_wet = _is_wet_room(rr, sid_str, rid, zone_cat, spec)
        is_san = _is_sanitary_room(sid_str, rid, spec)
        req_ext = _get(rr, "requires_exterior_wall")
        if req_ext is None:
            req_ext = bool(spec.requires_exterior_wall) if spec else False
        daylight_req = _ident_value(rr, "daylight_req")
        if daylight_req is None:
            daylight_req = bool(spec.daylight_req) if spec else False
        cm = clear_map.get(rid, {})

        nr = NormalizedRoom(
            room_id=rid,
            room_name=rname,
            floor_index=fi,
            x=x,
            y=y,
            width_m=w,
            depth_m=d,
            area_sqm=area,
            zone=zone,
            zone_category=zone_cat,
            space_type_id=sid_str,
            spec=spec,
            unit_id=_get(rr, "unit_id"),
            dwelling_id=_get(rr, "dwelling_id"),
            is_vertical_core=is_core,
            is_wet=is_wet,
            is_sanitary=is_san,
            requires_exterior_wall=bool(req_ext),
            daylight_required=bool(daylight_req),
            relaxations=list(_get(rr, "relaxations", None) or []),
            fixtures=list(_get(rr, "fixtures", None) or []),
            furniture=list(_get(rr, "furniture", None) or []),
            clear_width_m=cm.get("w"),
            clear_depth_m=cm.get("d"),
            clear_area_sqm=cm.get("a"),
            raw=rr,
        )
        rooms.append(nr)
        if rid in room_by_id:
            dup_ids.append(rid)
        else:
            room_by_id[rid] = nr

    doors: List[NormalizedDoor] = []
    for idx, dr in enumerate(_get(raw_fl, "doors", None) or []):
        did = str(_get(dr, "door_id", f"D{idx + 1}_F{fi}") or f"D{idx + 1}_F{fi}")
        x1 = _safe_float(_get(dr, "x1"), None)
        y1 = _safe_float(_get(dr, "y1"), None)
        x2 = _safe_float(_get(dr, "x2"), None)
        y2 = _safe_float(_get(dr, "y2"), None)
        if None in (x1, y1, x2, y2):
            input_warnings.append(f"Skipped door '{did}' on F{fi}: missing or non-finite endpoints.")
            continue
        seg_len = math.hypot((x2 - x1), (y2 - y1))  # type: ignore[operator]
        dw = _safe_float(_get(dr, "width_m"), seg_len)
        if dw is None or dw <= 0.0:
            dw = seg_len if seg_len > 0.05 else 0.90
        hx = _safe_float(_get(dr, "hinge_x"), x1)
        hy = _safe_float(_get(dr, "hinge_y"), y1)
        doors.append(
            NormalizedDoor(
                door_id=did,
                floor_index=fi,
                from_room=str(_get(dr, "from_room", "") or ""),
                to_room=str(_get(dr, "to_room", "") or ""),
                wall_edge=str(_get(dr, "wall_edge", "horizontal") or "horizontal"),
                x1=x1,  # type: ignore[arg-type]
                y1=y1,  # type: ignore[arg-type]
                x2=x2,  # type: ignore[arg-type]
                y2=y2,  # type: ignore[arg-type]
                hinge_x=hx if hx is not None else x1,  # type: ignore[arg-type]
                hinge_y=hy if hy is not None else y1,  # type: ignore[arg-type]
                swing_direction=str(_get(dr, "swing_direction", "inward_right") or "inward_right"),
                width_m=dw,
                door_type=str(_get(dr, "door_type", "standard") or "standard"),
                raw=dr,
            )
        )

    windows: List[NormalizedWindow] = []
    for idx, wr in enumerate(_get(raw_fl, "windows", None) or []):
        wid = str(_get(wr, "window_id", f"W{idx + 1}_F{fi}") or f"W{idx + 1}_F{fi}")
        x1 = _safe_float(_get(wr, "x1"), None)
        y1 = _safe_float(_get(wr, "y1"), None)
        x2 = _safe_float(_get(wr, "x2"), None)
        y2 = _safe_float(_get(wr, "y2"), None)
        if None in (x1, y1, x2, y2):
            input_warnings.append(f"Skipped window '{wid}' on F{fi}: missing or non-finite endpoints.")
            continue
        seg_len = math.hypot((x2 - x1), (y2 - y1))  # type: ignore[operator]
        ww = _safe_float(_get(wr, "width_m"), seg_len)
        if ww is None or ww <= 0.0:
            ww = seg_len
        windows.append(
            NormalizedWindow(
                window_id=wid,
                floor_index=fi,
                room_id=str(_get(wr, "room_id", "") or ""),
                wall_edge=str(_get(wr, "wall_edge", "north") or "north"),
                x1=x1,  # type: ignore[arg-type]
                y1=y1,  # type: ignore[arg-type]
                x2=x2,  # type: ignore[arg-type]
                y2=y2,  # type: ignore[arg-type]
                width_m=ww,
                sill_height_m=_safe_float(_get(wr, "sill_height_m"), 0.90) or 0.90,
                raw=wr,
            )
        )

    # BuildWise stores plot setback offsets in envelope["x"]/envelope["y"] while
    # room, door, and window coordinates live in envelope-local [0, env_w] x [0, env_d]
    # (matching geometry_integrity.py). Only honor raw_env_x/raw_env_y when an
    # external payload supplies shifted world-space room coordinates.
    env_x = 0.0
    env_y = 0.0
    if rooms and env_w > 0 and env_d > 0 and (abs(raw_env_x) > 1e-6 or abs(raw_env_y) > 1e-6):
        outside_local = any(
            r.x < -boundary_tol
            or r.y < -boundary_tol
            or r.x + r.width_m > env_w + boundary_tol
            or r.y + r.depth_m > env_d + boundary_tol
            for r in rooms
        )
        inside_shifted = all(
            r.x >= raw_env_x - boundary_tol
            and r.y >= raw_env_y - boundary_tol
            and r.x + r.width_m <= raw_env_x + env_w + boundary_tol
            and r.y + r.depth_m <= raw_env_y + env_d + boundary_tol
            for r in rooms
        )
        if outside_local and inside_shifted:
            env_x = raw_env_x
            env_y = raw_env_y

    # Precompute spatial indices & adjacency once
    room_boxes: Dict[str, Polygon] = {}
    exterior_edges_by_room: Dict[str, List[str]] = {}
    for r in rooms:
        if r.width_m > 0 and r.depth_m > 0:
            room_boxes[r.room_id] = shp_box(r.x, r.y, r.x + r.width_m, r.y + r.depth_m)
        exterior_edges_by_room[r.room_id] = _room_exterior_edges(r, env_x, env_y, env_w, env_d, tol=boundary_tol)

    shared_walls: Dict[Tuple[str, str], float] = {}
    for i in range(len(rooms)):
        for j in range(i + 1, len(rooms)):
            slen = _shared_wall_length(rooms[i], rooms[j], tol=boundary_tol)
            if slen > 0.05:
                key = (rooms[i].room_id, rooms[j].room_id)
                shared_walls[key] = slen

    door_adj: Dict[str, Set[str]] = {r.room_id: set() for r in rooms}
    door_adj["exterior"] = set()
    doors_by_room: Dict[str, List[NormalizedDoor]] = {r.room_id: [] for r in rooms}
    swing_polys: Dict[str, Optional[Polygon]] = {}
    for d in doors:
        if d.from_room:
            door_adj.setdefault(d.from_room, set()).add(d.to_room)
            if d.from_room in doors_by_room:
                doors_by_room[d.from_room].append(d)
        if d.to_room:
            door_adj.setdefault(d.to_room, set()).add(d.from_room)
            if d.to_room in doors_by_room:
                doors_by_room[d.to_room].append(d)
        swing_polys[d.door_id] = d.swing_polygon()

    windows_by_room: Dict[str, List[NormalizedWindow]] = {r.room_id: [] for r in rooms}
    for w in windows:
        if w.room_id in windows_by_room:
            windows_by_room[w.room_id].append(w)

    # Reuse canonical wall builder from geometry_integrity.py
    wall_graph_raw = _get(raw_fl, "wall_graph")
    wall_graph_dict = wall_graph_raw if isinstance(wall_graph_raw, dict) else None
    stair_geom_raw = _get(raw_fl, "stair_geometry")
    if stair_geom_raw is None and wall_graph_dict:
        stair_geom_raw = wall_graph_dict.get("stair_geometry")
    stair_geom_dict = stair_geom_raw if isinstance(stair_geom_raw, dict) else None
    stair_sched = list(_get(raw_fl, "stair_schedule", None) or [])

    # Build canonical walls + opening bindings via a lightweight adapter
    class _FlAdapter:
        def __init__(self) -> None:
            self.floor_index = fi
            self.rooms = rooms
            self.doors = doors
            self.windows = windows
            self.envelope = {"x": env_x, "y": env_y, "width": env_w, "depth": env_d, "area_sqm": env_area}

    c_walls, bindings_list, _dup = build_canonical_walls_and_bind_openings([_FlAdapter()], tol=boundary_tol)
    bindings_map = {f"{b['kind']}:{b['opening_id']}": b for b in bindings_list}

    return FloorContext(
        floor_index=fi,
        floor_name=fname,
        env_x=env_x,
        env_y=env_y,
        env_w=env_w,
        env_d=env_d,
        env_area_sqm=env_area,
        is_multi_wing=is_multi_wing,
        rooms=rooms,
        doors=doors,
        windows=windows,
        room_by_id=room_by_id,
        duplicate_room_ids=dup_ids,
        stair_geometry=stair_geom_dict,
        stair_schedule=stair_sched,
        wall_graph=wall_graph_dict,
        room_boxes=room_boxes,
        shared_walls=shared_walls,
        door_adj=door_adj,
        windows_by_room=windows_by_room,
        doors_by_room=doors_by_room,
        exterior_edges_by_room=exterior_edges_by_room,
        swing_polys=swing_polys,
        canonical_walls=c_walls,
        opening_bindings=bindings_map,
        raw=raw_fl,
    )


def build_validation_context(
    floors: Sequence[Any],
    *,
    config: DesignValidationConfig,
    duct_shafts: Optional[Sequence[Any]] = None,
    vertical_cores: Optional[Sequence[Any]] = None,
    occupant_load: int = 0,
    is_duplex_variant: bool = False,
    egress_distances_satisfied: Optional[bool] = None,
    raw_certificate: Optional[Dict[str, Any]] = None,
    raw_plan: Optional[Dict[str, Any]] = None,
    geometry_hash: Optional[str] = None,
) -> ValidationContext:
    """Build a reusable ValidationContext from floor objects or serialized dicts."""
    warnings: List[str] = []
    norm_floors = [
        _normalize_single_floor(fl, config.building_typology, warnings, config.boundary_tolerance_m)
        for fl in (floors or [])
    ]
    norm_floors.sort(key=lambda f: f.floor_index)
    ghash = geometry_hash or _compute_geometry_hash(norm_floors)
    return ValidationContext(
        building_typology=config.building_typology,
        config=config,
        floors=norm_floors,
        duct_shafts=list(duct_shafts or []),
        vertical_cores=list(vertical_cores or []),
        geometry_hash=ghash,
        input_warnings=warnings,
        occupant_load=int(occupant_load or 0),
        is_duplex_variant=bool(is_duplex_variant),
        egress_distances_satisfied=egress_distances_satisfied,
        raw_certificate=raw_certificate,
        raw_plan=raw_plan,
    )


def is_segment_on_room_wall(seg: Tuple[float, float, float, float], room: NormalizedRoom, tol: float = 0.12) -> bool:
    """Check whether opening segment lies along one edge of `room` within `tol`."""
    return _segment_on_room_boundary(seg[0], seg[1], seg[2], seg[3], room, tol=tol)


def is_segment_on_envelope(seg: Tuple[float, float, float, float], fl: FloorContext, tol: float = 0.12) -> bool:
    """Check whether segment lies on the floor's rectangular exterior envelope."""
    if fl.env_w <= 0 or fl.env_d <= 0:
        return False
    return _segment_on_envelope_exterior(
        seg[0] - fl.env_x,
        seg[1] - fl.env_y,
        seg[2] - fl.env_x,
        seg[3] - fl.env_y,
        fl.env_w,
        fl.env_d,
        tol=tol,
    )
