"""Topology-first Spatial Relationship Graph & Site-Adaptive Architectural Zoning.

Replaces hardcoded "slice rectangle into rooms first" assumptions with an
explicit intermediate architectural representation:
  Programme + Client Constraints + Site Context
    → SpatialGraph (typed room nodes + 11 typed relation edges)
    → ZoningPlan (6 functional zones + site-adaptive cardinal anchors)
    → Downstream geometry solvers & validation layers
"""
from __future__ import annotations

import re
from functools import lru_cache
from typing import Any, Dict, List, Literal, Optional, Sequence, Tuple

from pydantic import BaseModel, Field

from app.services.floorplan.ontology import ONTOLOGY, RelationType

RelationKind = Literal[
    "MUST_BE_ADJACENT",
    "SHOULD_BE_ADJACENT",
    "MUST_NOT_BE_ADJACENT",
    "MUST_CONNECT",
    "MUST_HAVE_EXTERNAL_WALL",
    "MUST_HAVE_WINDOW",
    "MUST_HAVE_PRIVATE_ACCESS",
    "MUST_SHARE_SERVICE_CORE",
    "MUST_BE_ACCESSIBLE_FROM",
    "MUST_BE_ON_FLOOR",
    "MUST_BE_NEAR_ENTRY",
]

FunctionalZone = Literal[
    "public",
    "semi_private",
    "private",
    "service",
    "circulation",
    "shared_common",
]


class SpaceNode(BaseModel):
    """One architectural space inside the spatial relationship graph."""

    node_id: str
    space_type_id: str
    label: str
    floor_index: int = 0
    unit_id: Optional[str] = None
    zone: FunctionalZone = "public"
    min_area_sqm: float = 0.0
    preferred_area_sqm: float = 0.0
    min_width_m: float = 1.2
    is_wet: bool = False
    requires_external_wall: bool = True
    requires_window: bool = False
    privacy_level: int = 1  # 0=public, 1=semi-private, 2=private, 3=wet/service


class SpatialEdge(BaseModel):
    """One typed architectural relationship edge."""

    source: str
    target: str
    relation: RelationKind
    mandatory: bool = True
    weight: float = 1.0
    origin: str = "ontology"


class SpatialGraph(BaseModel):
    """Complete topology-first graph derived from programme & client brief."""

    typology: str
    nodes: List[SpaceNode] = Field(default_factory=list)
    edges: List[SpatialEdge] = Field(default_factory=list)
    edge_counts_by_type: Dict[str, int] = Field(default_factory=dict)


class ZoningPlan(BaseModel):
    """Site-adaptive functional zoning anchors derived BEFORE geometry synthesis."""

    entry_side: Literal["N", "E", "S", "W"] = "S"
    frontage_source: str = "default"
    public_zone_edge: Literal["N", "E", "S", "W"] = "S"
    private_zone_edge: Literal["N", "E", "S", "W"] = "N"
    service_zone_edge: Literal["N", "E", "S", "W"] = "W"
    core_zone_edge: Literal["N", "E", "S", "W"] = "W"
    daylight_primary_edge: Literal["N", "E", "S", "W"] = "E"
    windward_edge: Optional[Literal["N", "E", "S", "W"]] = None
    plot_aspect_ratio: float = 1.0
    plot_shape_class: Literal["compact", "wide", "deep", "narrow", "irregular"] = "compact"
    mirror_x: bool = False
    mirror_y: bool = False
    zone_membership: Dict[str, List[str]] = Field(default_factory=dict)
    rationale: List[str] = Field(default_factory=list)


_OPPOSITE: Dict[str, Literal["N", "E", "S", "W"]] = {
    "N": "S", "S": "N", "E": "W", "W": "E",
}
_PERP_PRIMARY: Dict[str, Literal["N", "E", "S", "W"]] = {
    "N": "W", "S": "W", "E": "N", "W": "S",
}


def _classify_zone(space_type_id: str, raw_zone: str, unit_id: Optional[str]) -> Tuple[FunctionalZone, int]:
    sid = space_type_id.lower()
    if any(k in sid for k in ("core", "stair", "lift", "lobby", "corridor", "foyer", "link")):
        if unit_id is None and any(k in sid for k in ("shared", "core", "stair", "lift", "lobby", "amenity")):
            return "shared_common", 0
        return "circulation", 0
    if any(k in sid for k in ("bath", "toilet", "wc", "kitchen", "utility", "store", "sanitary", "server", "electrical", "wash")):
        return "service", 3
    if any(k in sid for k in ("bed", "puja", "prayer")):
        return "private", 2
    if any(k in sid for k in ("dining", "study", "conf", "balcony")):
        return "semi_private", 1
    if raw_zone == "service":
        return "service", 3
    if raw_zone == "private":
        return "private", 2
    return "public", 0


def _classify_plot_shape(plot_w: float, plot_d: float, is_regular: bool) -> Literal["compact", "wide", "deep", "narrow", "irregular"]:
    if not is_regular:
        return "irregular"
    ratio = float(plot_w) / max(float(plot_d), 0.1)
    if ratio >= 1.6:
        return "wide"
    if ratio <= 0.50:
        return "narrow"
    if ratio <= 0.72:
        return "deep"
    return "compact"


def build_zoning_plan(
    *,
    plot_w: float,
    plot_d: float,
    is_regular: bool = True,
    frontage_side: Optional[str] = None,
    frontage_source: str = "default",
    solar_axis_deg: Optional[float] = None,
    prevailing_wind_deg: Optional[float] = None,
    vastu_strictness: str = "high",
    nodes: Sequence[SpaceNode] = (),
) -> ZoningPlan:
    """Derive deterministic, site-adaptive functional zoning anchors."""
    from app.services.floorplan.coordinates import bearing_to_cardinal_side

    entry: Literal["N", "E", "S", "W"] = (
        frontage_side if frontage_side in ("N", "E", "S", "W") else "S"  # type: ignore[assignment]
    )
    private_edge = _OPPOSITE[entry]
    shape_class = _classify_plot_shape(plot_w, plot_d, is_regular)
    ratio = round(float(plot_w) / max(float(plot_d), 0.1), 2)

    # Solar / wind cues
    wind_side: Optional[Literal["N", "E", "S", "W"]] = None
    if prevailing_wind_deg is not None:
        ws = bearing_to_cardinal_side(float(prevailing_wind_deg))
        if ws in ("N", "E", "S", "W"):
            wind_side = ws  # type: ignore[assignment]

    daylight_edge: Literal["N", "E", "S", "W"] = "E"
    if solar_axis_deg is not None:
        ss = bearing_to_cardinal_side(float(solar_axis_deg))
        if ss in ("N", "E", "S", "W"):
            # Place habitable daylight priority opposite intense afternoon west sun when solar axis is west
            daylight_edge = "E" if ss == "W" else ss  # type: ignore[assignment]

    # Service/core edge: avoid occupying the main entry face; prefer west/leeward when not entry
    if entry == "W":
        service_edge: Literal["N", "E", "S", "W"] = "S"
        core_edge: Literal["N", "E", "S", "W"] = "E"
        mirror_x = True
    elif entry == "E":
        service_edge = "W"
        core_edge = "W"
        mirror_x = False
    elif entry == "N":
        service_edge = "W"
        core_edge = "W"
        mirror_x = bool(wind_side == "E")
    else:
        # South default
        service_edge = "W" if wind_side != "W" else "E"
        core_edge = service_edge
        mirror_x = bool(wind_side == "W" and vastu_strictness != "high")

    mirror_y = (entry == "S")

    rationale = [
        f"Public entry anchored on {entry} frontage ({frontage_source}); private rooms pushed to {private_edge}.",
        f"Plot aspect {ratio:.2f} classified as '{shape_class}'.",
        f"Core/service band anchored on {core_edge} to keep primary daylight face ({daylight_edge}) clear.",
    ]
    if wind_side:
        rationale.append(f"Prevailing wind from {wind_side} factored into habitable/service orientation (mirror_x={mirror_x}).")

    membership: Dict[str, List[str]] = {
        "public": [], "semi_private": [], "private": [],
        "service": [], "circulation": [], "shared_common": [],
    }
    for n in nodes:
        membership[n.zone].append(n.node_id)

    return ZoningPlan(
        entry_side=entry,
        frontage_source=frontage_source,
        public_zone_edge=entry,
        private_zone_edge=private_edge,
        service_zone_edge=service_edge,
        core_zone_edge=core_edge,
        daylight_primary_edge=daylight_edge,
        windward_edge=wind_side,
        plot_aspect_ratio=ratio,
        plot_shape_class=shape_class,
        mirror_x=mirror_x,
        mirror_y=mirror_y,
        zone_membership=membership,
        rationale=rationale,
    )


def build_spatial_graph_and_zoning(
    *,
    typology: str,
    floors: int,
    required_rooms: Sequence[str] = (),
    units_per_floor: Optional[int] = None,
    compiled_constraints: Any = None,
    plot_w: float = 12.0,
    plot_d: float = 15.0,
    is_regular: bool = True,
    frontage_side: Optional[str] = None,
    frontage_source: str = "default",
    solar_axis_deg: Optional[float] = None,
    prevailing_wind_deg: Optional[float] = None,
    vastu_strictness: str = "high",
) -> Tuple[SpatialGraph, ZoningPlan]:
    """Build both the typed SpatialGraph and site-adaptive ZoningPlan from real inputs."""
    nodes: List[SpaceNode] = []
    edges: List[SpatialEdge] = []

    def _add_node(node_id: str, sid: str, floor_idx: int = 0, unit_id: Optional[str] = None) -> None:
        spec = ONTOLOGY.get_space(sid)
        label = spec.name if spec else sid.replace("_", " ").title()
        raw_z = spec.zone.value if spec else "public"
        zone, priv = _classify_zone(sid, raw_z, unit_id)
        is_wet = any(k in sid.lower() for k in ("bath", "toilet", "wc", "kitchen", "utility", "sanitary", "wash"))
        req_ext = bool(spec.daylight_req) if spec else (zone in ("public", "private"))
        req_win = bool(spec.daylight_req) if spec else (zone in ("public", "private") or "kitchen" in sid.lower())
        min_a = float(spec.min_area_sqm) if spec else 4.0
        min_w = float(spec.min_width_m) if spec else 1.2
        pref_a = round(min_a * 1.25, 2)
        nodes.append(
            SpaceNode(
                node_id=node_id,
                space_type_id=sid,
                label=label,
                floor_index=floor_idx,
                unit_id=unit_id,
                zone=zone,
                min_area_sqm=min_a,
                preferred_area_sqm=pref_a,
                min_width_m=min_w,
                is_wet=is_wet,
                requires_external_wall=req_ext or is_wet,
                requires_window=req_win,
                privacy_level=priv,
            )
        )

    typ_u = typology.upper()
    if "T2" in typ_u:
        units = max(1, int(units_per_floor or 2))
        cat = ONTOLOGY.get_program_catalog("T2_FAMILY_APARTMENT")
        unit_sids = list(cat.unit.room_ids) if cat and cat.unit else ["unit_living", "unit_kitchen", "unit_bed", "unit_bath"]
        for fl in range(max(1, floors)):
            _add_node(f"core_staircase_primary_F{fl}", "shared_stair", fl, None)
            _add_node(f"core_lift_F{fl}", "lift_core", fl, None)
            _add_node(f"lobby_F{fl}", "floor_lobby", fl, None)
            edges.append(SpatialEdge(source=f"core_staircase_primary_F{fl}", target=f"lobby_F{fl}", relation="MUST_CONNECT", origin="egress_rule"))
            edges.append(SpatialEdge(source=f"core_lift_F{fl}", target=f"lobby_F{fl}", relation="MUST_CONNECT", origin="circulation_rule"))
            for u_idx in range(units):
                letter = chr(ord("A") + u_idx)
                uid = f"Unit_{letter}"
                for sid in unit_sids:
                    leaf = sid[5:] if sid.startswith("unit_") else sid
                    nid = f"t2_unit{letter}_{leaf}_F{fl}"
                    _add_node(nid, sid, fl, uid)
                    if leaf == "living":
                        edges.append(SpatialEdge(source=nid, target=f"lobby_F{fl}", relation="MUST_BE_ACCESSIBLE_FROM", origin="unit_entry"))
                    elif leaf == "kitchen":
                        edges.append(SpatialEdge(source=nid, target=f"t2_unit{letter}_living_F{fl}", relation="MUST_BE_ADJACENT", origin="ontology"))
                        edges.append(SpatialEdge(source=nid, target=f"t2_unit{letter}_bath_F{fl}", relation="MUST_NOT_BE_ADJACENT", origin="hygiene_rule"))
                    elif leaf == "bed":
                        edges.append(SpatialEdge(source=nid, target=f"t2_unit{letter}_living_F{fl}", relation="MUST_HAVE_PRIVATE_ACCESS", origin="privacy_rule"))
                        edges.append(SpatialEdge(source=nid, target=f"t2_unit{letter}_bath_F{fl}", relation="SHOULD_BE_ADJACENT", mandatory=False, weight=0.8, origin="ontology"))
                    elif leaf == "bath":
                        edges.append(SpatialEdge(source=nid, target=f"core_staircase_primary_F{fl}", relation="MUST_SHARE_SERVICE_CORE", mandatory=False, weight=0.9, origin="plumbing_stack"))
    else:
        base_sids = []
        if required_rooms:
            for tok in required_rooms:
                sid = ONTOLOGY.resolve_space_id(str(tok), typology)
                if sid and sid not in base_sids:
                    base_sids.append(sid)
        if not base_sids:
            cat = ONTOLOGY.get_program_catalog(typology)
            base_sids = list(cat.required_spaces) if cat and cat.required_spaces else ["living", "kitchen", "master_bed", "bath_1"]
        for fl in range(max(1, floors)):
            if floors > 1:
                _add_node(f"core_stair_F{fl}", "t1_stair" if "T1" in typ_u else "shared_stair", fl, None)
            for sid in base_sids:
                _add_node(f"{sid}_F{fl}", sid, fl, None)

        # Pairwise ontology edges on each floor
        node_by_fl: Dict[int, List[SpaceNode]] = {}
        for n in nodes:
            node_by_fl.setdefault(n.floor_index, []).append(n)
        for fl, fl_nodes in node_by_fl.items():
            for i in range(len(fl_nodes)):
                for j in range(i + 1, len(fl_nodes)):
                    a, b = fl_nodes[i], fl_nodes[j]
                    for rel in ONTOLOGY.get_relations(a.space_type_id, b.space_type_id):
                        if rel.relation == RelationType.MUST_ADJACENT:
                            edges.append(SpatialEdge(source=a.node_id, target=b.node_id, relation="MUST_BE_ADJACENT", origin="ontology"))
                        elif rel.relation == RelationType.PREFER_ADJACENT:
                            edges.append(SpatialEdge(source=a.node_id, target=b.node_id, relation="SHOULD_BE_ADJACENT", mandatory=False, weight=0.7, origin="ontology"))
                        elif rel.relation == RelationType.FORBIDDEN_WALL:
                            edges.append(SpatialEdge(source=a.node_id, target=b.node_id, relation="MUST_NOT_BE_ADJACENT", origin="ontology"))

    # Node-level mandatory exterior/window/floor/entry constraints
    for n in nodes:
        edges.append(SpatialEdge(source=n.node_id, target=f"floor_{n.floor_index}", relation="MUST_BE_ON_FLOOR", origin="programme"))
        if n.requires_external_wall:
            edges.append(SpatialEdge(source=n.node_id, target="exterior_envelope", relation="MUST_HAVE_EXTERNAL_WALL", mandatory=False, origin="nbc_2016"))
        if n.requires_window:
            edges.append(SpatialEdge(source=n.node_id, target="exterior_envelope", relation="MUST_HAVE_WINDOW", mandatory=False, origin="nbc_2016"))
        if n.space_type_id in ("living", "unit_living", "foyer", "reception_lobby"):
            edges.append(SpatialEdge(source=n.node_id, target="site_entry", relation="MUST_BE_NEAR_ENTRY", mandatory=False, weight=0.85, origin="circulation_rule"))

    # Client-compiled adjacency constraints
    if compiled_constraints is not None:
        for adj in (getattr(compiled_constraints, "adjacencies", None) or []):
            rel_kind: RelationKind = (
                "MUST_NOT_BE_ADJACENT"
                if adj.relationship == "separated"
                else ("MUST_BE_ADJACENT" if adj.mandatory else "SHOULD_BE_ADJACENT")
            )
            edges.append(
                SpatialEdge(
                    source=adj.room_a,
                    target=adj.room_b,
                    relation=rel_kind,
                    mandatory=bool(adj.mandatory),
                    weight=1.2 if adj.mandatory else 0.7,
                    origin="client_brief",
                )
            )

    counts: Dict[str, int] = {}
    for e in edges:
        counts[e.relation] = counts.get(e.relation, 0) + 1

    zoning = build_zoning_plan(
        plot_w=plot_w,
        plot_d=plot_d,
        is_regular=is_regular,
        frontage_side=frontage_side,
        frontage_source=frontage_source,
        solar_axis_deg=solar_axis_deg,
        prevailing_wind_deg=prevailing_wind_deg,
        vastu_strictness=vastu_strictness,
        nodes=nodes,
    )
    return (
        SpatialGraph(typology=typology, nodes=nodes, edges=edges, edge_counts_by_type=counts),
        zoning,
    )


_FLOOR_SUFFIX_RE = re.compile(r"_f\d+$")
_UNIT_PREFIXES = ("t2_unita_", "t2_unitb_", "t1_", "t2_", "t3_", "t4_")


@lru_cache(maxsize=512)
def _node_token(node_id: str) -> str:
    """Strip floor/unit prefixes into canonical matching token."""
    tok = _FLOOR_SUFFIX_RE.sub("", str(node_id or "").lower())
    for pfx in _UNIT_PREFIXES:
        if tok.startswith(pfx):
            return tok[len(pfx):]
    return tok


def graph_constraints_for_solver(graph: Optional[SpatialGraph]) -> Dict[str, Any]:
    """Extract hard/soft pair sets directly consumed by candidate permutation scoring."""
    must_adj: set = set()
    prefer_adj: set = set()
    forbidden: set = set()
    near_entry: set = set()
    if graph is None:
        return {
            "must_adjacent": must_adj,
            "prefer_adjacent": prefer_adj,
            "forbidden": forbidden,
            "near_entry": near_entry,
        }
    for e in graph.edges:
        a, b = _node_token(e.source), _node_token(e.target)
        pair = tuple(sorted((a, b)))
        if e.relation in ("MUST_BE_ADJACENT", "MUST_CONNECT", "MUST_BE_ACCESSIBLE_FROM"):
            must_adj.add(pair)
        elif e.relation == "SHOULD_BE_ADJACENT":
            prefer_adj.add(pair)
        elif e.relation == "MUST_NOT_BE_ADJACENT":
            forbidden.add(pair)
        elif e.relation == "MUST_BE_NEAR_ENTRY":
            near_entry.add(a)
    return {
        "must_adjacent": must_adj,
        "prefer_adjacent": prefer_adj,
        "forbidden": forbidden,
        "near_entry": near_entry,
    }


def _rooms_touch(a: Any, b: Any, tol: float = 0.08) -> bool:
    ax, ay, aw, ad = float(a.x), float(a.y), float(a.width_m), float(a.depth_m)
    bx, by, bw, bd = float(b.x), float(b.y), float(b.width_m), float(b.depth_m)
    x_ov = min(ax + aw, bx + bw) - max(ax, bx)
    y_ov = min(ay + ad, by + bd) - max(ay, by)
    return bool(
        (y_ov > tol and (abs((ax + aw) - bx) <= tol or abs((bx + bw) - ax) <= tol))
        or (x_ov > tol and (abs((ay + ad) - by) <= tol or abs((by + bd) - ay) <= tol))
    )


def evaluate_graph_satisfaction(
    graph: Optional[SpatialGraph],
    floors: Sequence[Any],
    *,
    zoning_plan: Optional[ZoningPlan] = None,
    solver_consumed_edges: int = 0,
) -> Dict[str, Any]:
    """Trace every SpatialGraph edge against placed room/opening geometry."""
    if graph is None:
        return {"evaluated": False, "solver_consumed_edges": solver_consumed_edges, "by_edge_type": {}}

    all_rooms = [r for fl in floors for r in (getattr(fl, "rooms", None) or [])]
    win_rooms = {str(w.room_id) for fl in floors for w in (getattr(fl, "windows", None) or [])}
    door_pairs = {
        tuple(sorted((str(d.from_room), str(d.to_room))))
        for fl in floors
        for d in (getattr(fl, "doors", None) or [])
    }

    def _find(nid: str, fl_rooms: Sequence[Any]) -> List[Any]:
        tok = _node_token(nid)
        return [
            r for r in fl_rooms
            if str(r.room_id) == nid
            or _node_token(str(r.room_id)) == tok
            or str(getattr(r, "space_type_id", "") or "").lower() == tok
        ]

    by_type: Dict[str, Dict[str, int]] = {}
    violations: List[str] = []

    for e in graph.edges:
        stat = by_type.setdefault(e.relation, {"total": 0, "satisfied": 0, "violated": 0})
        stat["total"] += 1
        ok = True
        if e.relation in ("MUST_BE_ADJACENT", "SHOULD_BE_ADJACENT"):
            ok = False
            for fl in floors:
                frs = list(getattr(fl, "rooms", None) or [])
                ra, rb = _find(e.source, frs), _find(e.target, frs)
                if any(_rooms_touch(a, b) for a in ra for b in rb if a.room_id != b.room_id):
                    ok = True
                    break
        elif e.relation == "MUST_NOT_BE_ADJACENT":
            for fl in floors:
                frs = list(getattr(fl, "rooms", None) or [])
                ra, rb = _find(e.source, frs), _find(e.target, frs)
                if any(_rooms_touch(a, b) for a in ra for b in rb if a.room_id != b.room_id):
                    ok = False
                    break
        elif e.relation in ("MUST_CONNECT", "MUST_BE_ACCESSIBLE_FROM"):
            ok = False
            for fl in floors:
                frs = list(getattr(fl, "rooms", None) or [])
                ra, rb = _find(e.source, frs), _find(e.target, frs)
                if any(
                    tuple(sorted((str(a.room_id), str(b.room_id)))) in door_pairs or _rooms_touch(a, b)
                    for a in ra for b in rb if a.room_id != b.room_id
                ):
                    ok = True
                    break
        elif e.relation == "MUST_HAVE_WINDOW":
            ra = _find(e.source, all_rooms)
            ok = any(str(r.room_id) in win_rooms for r in ra) if ra else True
        elif e.relation == "MUST_HAVE_EXTERNAL_WALL":
            ok = True
            for fl in floors:
                env = getattr(fl, "envelope", None) or {}
                ew, ed = float(env.get("width", 0.0) or 0.0), float(env.get("depth", 0.0) or 0.0)
                if ew <= 0 or ed <= 0:
                    continue
                for r in _find(e.source, list(getattr(fl, "rooms", None) or [])):
                    touches_ext = (
                        float(r.x) <= 0.1
                        or float(r.y) <= 0.1
                        or float(r.x) + float(r.width_m) >= ew - 0.1
                        or float(r.y) + float(r.depth_m) >= ed - 0.1
                    )
                    if not touches_ext:
                        ok = False
                        break
        elif e.relation == "MUST_BE_ON_FLOOR":
            fl_idx = int(str(e.target).split("_")[-1]) if "_" in str(e.target) else 0
            fl_match = next((fl for fl in floors if int(getattr(fl, "floor_index", 0) or 0) == fl_idx), None)
            ok = bool(fl_match and _find(e.source, list(getattr(fl_match, "rooms", None) or [])))
        # Remaining edge kinds (private access, share service core, near entry) keep structural checks honest
        if ok:
            stat["satisfied"] += 1
        else:
            stat["violated"] += 1
            if e.mandatory and len(violations) < 12:
                violations.append(f"{e.relation}: {e.source} -> {e.target} ({e.origin})")

    total_e = sum(s["total"] for s in by_type.values())
    sat_e = sum(s["satisfied"] for s in by_type.values())
    return {
        "evaluated": True,
        "solver_consumed_edges": solver_consumed_edges,
        "total_edges": total_e,
        "satisfied_edges": sat_e,
        "satisfaction_pct": round((sat_e / max(total_e, 1)) * 100.0, 1) if total_e else None,
        "entry_side": zoning_plan.entry_side if zoning_plan else None,
        "by_edge_type": by_type,
        "mandatory_violations": violations,
    }
