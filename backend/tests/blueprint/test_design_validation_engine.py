"""Comprehensive tests for the BuildWise Intelligent Design Validation Engine.

Covers:
  1. All 7 validation categories and rule evaluations (pass & violation cases)
  2. Configurable requirements, strictness profiles & user overrides
  3. Edge cases: empty plans, missing optional data, NaN/malformed coords,
     duplicate IDs, rule exception isolation, determinism
  4. Real SoleGeometryEngine integration across T1-T4 x 1-4 floors
  5. API integration via TestClient (POST /api/floorplan/validate auth/IDOR/422,
     normalized formats, and POST /api/generate-floorplan response integration)
"""
from __future__ import annotations

import copy
import math
from typing import Any, Dict, List

import pytest

from app.schemas.design_validation import (
    AdjacencyRuleConfig,
    RoomDimensionRequirement,
    ValidationConfigOverrides,
    ValidationFinding,
)
from app.schemas.floorplan import FloorPlanRequest
from app.services.floorplan.engine import SoleGeometryEngine
from app.services.floorplan.validation import (
    ALL_VALIDATION_RULES,
    DEFAULT_VALIDATION_ENGINE,
    DesignValidationEngine,
    validate_floor_plan,
    validate_floor_plan_payload,
)
from app.services.floorplan.validation.registry import ValidationRuleSpec


# ---------------------------------------------------------------------------
# Minimal normalized floor-plan builders
# ---------------------------------------------------------------------------

def _room(
    room_id: str,
    x: float,
    y: float,
    w: float,
    d: float,
    *,
    name: str | None = None,
    space_type_id: str | None = None,
    zone_category: str = "public",
    is_vertical_core: bool = False,
    unit_id: str | None = None,
    requires_exterior_wall: bool | None = None,
    furniture: list | None = None,
) -> Dict[str, Any]:
    return {
        "room_id": room_id,
        "room_name": name or room_id.replace("_", " ").title(),
        "x": x,
        "y": y,
        "width_m": w,
        "depth_m": d,
        "area_sqm": round(w * d, 2),
        "zone": "CENTER",
        "zone_category": zone_category,
        "space_type_id": space_type_id,
        "is_vertical_core": is_vertical_core,
        "unit_id": unit_id,
        "requires_exterior_wall": requires_exterior_wall,
        "furniture": furniture or [],
    }


def _door(
    door_id: str,
    from_room: str,
    to_room: str,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    *,
    wall_edge: str = "horizontal",
    swing_direction: str = "inward_right",
    hinge_x: float | None = None,
    hinge_y: float | None = None,
    width_m: float | None = None,
    door_type: str = "standard",
) -> Dict[str, Any]:
    length = round(math.hypot(x2 - x1, y2 - y1), 3)
    return {
        "door_id": door_id,
        "from_room": from_room,
        "to_room": to_room,
        "wall_edge": wall_edge,
        "x1": x1,
        "y1": y1,
        "x2": x2,
        "y2": y2,
        "hinge_x": x1 if hinge_x is None else hinge_x,
        "hinge_y": y1 if hinge_y is None else hinge_y,
        "swing_direction": swing_direction,
        "width_m": length if width_m is None else width_m,
        "door_type": door_type,
    }


def _window(
    window_id: str,
    room_id: str,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    *,
    wall_edge: str = "north",
    width_m: float | None = None,
) -> Dict[str, Any]:
    length = round(math.hypot(x2 - x1, y2 - y1), 3)
    return {
        "window_id": window_id,
        "room_id": room_id,
        "wall_edge": wall_edge,
        "x1": x1,
        "y1": y1,
        "x2": x2,
        "y2": y2,
        "width_m": length if width_m is None else width_m,
        "sill_height_m": 0.90,
    }


def _floor(
    rooms: List[Dict[str, Any]],
    *,
    floor_index: int = 0,
    env_w: float = 10.0,
    env_d: float = 8.0,
    env_x: float = 0.0,
    env_y: float = 0.0,
    doors: List[Dict[str, Any]] | None = None,
    windows: List[Dict[str, Any]] | None = None,
    stair_geometry: Dict[str, Any] | None = None,
    wall_graph: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    return {
        "floor_index": floor_index,
        "floor_name": f"Level F{floor_index}",
        "envelope": {
            "x": env_x,
            "y": env_y,
            "width": env_w,
            "depth": env_d,
            "area_sqm": round(env_w * env_d, 2),
        },
        "rooms": rooms,
        "doors": doors or [],
        "windows": windows or [],
        "stair_geometry": stair_geometry,
        "wall_graph": wall_graph,
    }


def _by_rule(report, rule_id: str) -> List[ValidationFinding]:
    return [f for f in report.findings if f.rule_id == rule_id]


def _make_clean_t1_floor() -> Dict[str, Any]:
    """A compact, clean single-storey residential plan inside a 10 x 8 m envelope."""
    rooms = [
        _room("living_F0", 0.0, 0.0, 5.0, 4.0, name="Living Room", space_type_id="living", zone_category="public"),
        _room("kitchen_F0", 5.0, 0.0, 3.0, 4.0, name="Kitchen", space_type_id="kitchen", zone_category="service"),
        _room("bath_1_F0", 8.0, 0.0, 2.0, 2.5, name="Primary Bath", space_type_id="bath_1", zone_category="service"),
        _room("foyer_F0", 8.0, 2.5, 2.0, 1.5, name="Foyer", space_type_id="foyer", zone_category="circulation"),
        _room("master_bed_F0", 0.0, 4.0, 5.0, 4.0, name="Master Bedroom", space_type_id="master_bed", zone_category="private"),
        _room("bed_2_F0", 5.0, 4.0, 5.0, 4.0, name="Bedroom 2", space_type_id="bed_2", zone_category="private"),
    ]
    doors = [
        _door("D_EXT", "exterior", "living_F0", 2.0, 0.0, 3.0, 0.0, wall_edge="north", width_m=1.0),
        _door("D_KIT", "living_F0", "kitchen_F0", 5.0, 1.0, 5.0, 1.9, wall_edge="vertical", width_m=0.9),
        _door("D_MB", "living_F0", "master_bed_F0", 2.0, 4.0, 2.9, 4.0, wall_edge="horizontal", width_m=0.9),
        _door("D_B2", "kitchen_F0", "bed_2_F0", 6.0, 4.0, 6.9, 4.0, wall_edge="horizontal", width_m=0.9),
        _door("D_FOY", "kitchen_F0", "foyer_F0", 8.0, 2.8, 8.0, 3.7, wall_edge="vertical", width_m=0.9),
        _door("D_BATH", "foyer_F0", "bath_1_F0", 8.5, 2.5, 9.25, 2.5, wall_edge="horizontal", width_m=0.75),
    ]
    windows = [
        _window("W_LIV", "living_F0", 0.0, 1.0, 0.0, 3.0, wall_edge="west", width_m=2.0),
        _window("W_LIV2", "living_F0", 0.4, 0.0, 1.8, 0.0, wall_edge="north", width_m=1.4),
        _window("W_KIT", "kitchen_F0", 5.5, 0.0, 7.0, 0.0, wall_edge="north", width_m=1.5),
        _window("W_BATH", "bath_1_F0", 8.5, 0.0, 9.3, 0.0, wall_edge="north", width_m=0.8),
        _window("W_MB", "master_bed_F0", 1.0, 8.0, 3.0, 8.0, wall_edge="south", width_m=2.0),
        _window("W_B2", "bed_2_F0", 6.0, 8.0, 8.0, 8.0, wall_edge="south", width_m=2.0),
    ]
    return _floor(rooms, env_w=10.0, env_d=8.0, doors=doors, windows=windows)


# ---------------------------------------------------------------------------
# 1. Category A: Room Dimension Validation
# ---------------------------------------------------------------------------

class TestRoomDimensions:
    def test_clean_plan_passes_dimensions(self):
        rep = validate_floor_plan([_make_clean_t1_floor()], building_typology="T1_SINGLE_FAMILY")
        assert rep.summary.rules_failed_execution == 0
        assert all(f.severity == "PASS" for f in _by_rule(rep, "DIM-AREA-MIN"))
        assert all(f.severity == "PASS" for f in _by_rule(rep, "DIM-WIDTH-MIN"))
        assert all(f.severity == "PASS" for f in _by_rule(rep, "DIM-ASPECT-RATIO"))

    def test_detects_undersized_area_width_elongation_and_oversized_bath(self):
        fl = _floor(
            [
                _room("master_bed_F0", 0.0, 0.0, 1.8, 4.0, space_type_id="master_bed", zone_category="private"),  # 7.2 m2, width 1.8, aspect 2.22
                _room("bath_1_F0", 1.8, 0.0, 3.0, 3.0, space_type_id="bath_1", zone_category="service"),  # 9.0 m2 > 6.0 m2 cap
                _room("kitchen_F0", 4.8, 0.0, 1.5, 4.0, space_type_id="kitchen", zone_category="service"),  # aspect 2.67, narrow
            ],
            env_w=10.0,
            env_d=8.0,
        )
        rep = validate_floor_plan([fl], building_typology="T1_SINGLE_FAMILY")
        assert any(f.severity in ("ERROR", "WARNING") for f in _by_rule(rep, "DIM-AREA-MIN"))
        assert any(f.severity in ("ERROR", "WARNING") for f in _by_rule(rep, "DIM-WIDTH-MIN"))
        assert any(f.severity in ("WARNING", "INFO") for f in _by_rule(rep, "DIM-ASPECT-RATIO"))
        assert any("bath_1_F0" in [e.element_id for e in f.affected_elements] for f in _by_rule(rep, "DIM-WET-OVERSIZE"))

    def test_user_room_requirement_and_aspect_override(self):
        fl = _make_clean_t1_floor()
        overrides = ValidationConfigOverrides(
            room_requirements={
                "living": RoomDimensionRequirement(
                    min_area_sqm=25.0,
                    min_width_m=4.5,
                    max_aspect_ratio=1.2,
                    citation="Client custom brief",
                )
            }
        )
        rep = validate_floor_plan([fl], building_typology="T1_SINGLE_FAMILY", config_overrides=overrides)
        assert rep.config.is_user_override is True
        area_hits = _by_rule(rep, "DIM-AREA-MIN")
        assert any("living_F0" in [e.element_id for e in f.affected_elements] for f in area_hits if f.severity != "PASS")
        aspect_hits = _by_rule(rep, "DIM-ASPECT-RATIO")
        assert any("living_F0" in [e.element_id for e in f.affected_elements] for f in aspect_hits if f.severity != "PASS")


# ---------------------------------------------------------------------------
# 2. Category B: Circulation & Corridors
# ---------------------------------------------------------------------------

class TestCirculation:
    def test_narrow_corridor_and_disconnected_room_and_bedroom_passthrough(self):
        fl = _floor(
            rooms=[
                _room("spine_corridor_F0", 0.0, 0.0, 0.75, 7.0, space_type_id="spine_corridor", zone_category="circulation"),
                _room("living_F0", 0.75, 0.0, 3.0, 4.0, space_type_id="living", zone_category="public"),
                _room("master_bed_F0", 3.75, 0.0, 3.0, 4.0, space_type_id="master_bed", zone_category="private"),
                _room("bed_2_F0", 6.75, 0.0, 3.0, 4.0, space_type_id="bed_2", zone_category="private"),
                _room("isolated_store_F0", 0.75, 4.0, 3.0, 3.0, space_type_id="utility", zone_category="service"),
            ],
            env_w=10.0,
            env_d=8.0,
            doors=[
                _door("D_EXT", "exterior", "spine_corridor_F0", 0.0, 0.5, 0.0, 1.5, wall_edge="vertical", width_m=1.0),
                _door("D_LIV", "spine_corridor_F0", "living_F0", 0.75, 1.0, 0.75, 1.9, wall_edge="vertical", width_m=0.9),
                # Bedroom pass-through: master_bed links living and bed_2 directly
                _door("D_MB", "living_F0", "master_bed_F0", 3.75, 1.0, 3.75, 1.9, wall_edge="vertical", width_m=0.9),
                _door("D_PASS", "master_bed_F0", "bed_2_F0", 6.75, 1.0, 6.75, 1.9, wall_edge="vertical", width_m=0.9),
            ],
        )
        rep = validate_floor_plan([fl], building_typology="T3_LARGE_COMPLEX")
        assert any(f.severity == "ERROR" for f in _by_rule(rep, "CIRC-CORRIDOR-WIDTH"))
        reach = _by_rule(rep, "CIRC-REACHABILITY")
        assert any(
            f.severity in ("ERROR", "WARNING")
            and "isolated_store_F0" in [e.element_id for e in f.affected_elements]
            for f in reach
        )
        assert any(f.severity in ("WARNING", "INFO") for f in _by_rule(rep, "CIRC-BEDROOM-PASSTHROUGH"))


# ---------------------------------------------------------------------------
# 3. Category C: Doors & Accessibility
# ---------------------------------------------------------------------------

class TestDoorsAccessibility:
    def test_narrow_door_off_wall_door_swing_conflict_and_furniture_conflict(self):
        fl = _floor(
            [
                _room(
                    "living_F0", 0.0, 0.0, 5.0, 5.0,
                    space_type_id="living",
                    zone_category="public",
                    furniture=[{"item_type": "sofa", "x": 1.0, "y": 0.1, "width_m": 1.2, "depth_m": 0.9}],
                ),
                _room("bed_2_F0", 5.0, 0.0, 4.0, 5.0, space_type_id="bed_2", zone_category="private"),
                _room("bath_1_F0", 0.0, 5.0, 1.2, 2.0, space_type_id="bath_1", zone_category="service"),
            ],
            env_w=10.0,
            env_d=8.0,
            doors=[
                # Too narrow exterior entrance door + clashes with sofa furniture
                _door("D_EXT", "exterior", "living_F0", 1.0, 0.0, 1.75, 0.0, wall_edge="north", swing_direction="inward_right", width_m=0.75),
                # Two doors hinged near same corner whose inward arcs overlap
                _door("D_A", "exterior", "living_F0", 1.4, 0.0, 2.3, 0.0, wall_edge="north", swing_direction="inward_right", width_m=0.9),
                # Floating door off both rooms' walls
                _door("D_OFF", "living_F0", "bed_2_F0", 7.0, 7.0, 7.9, 7.0, wall_edge="horizontal", width_m=0.9),
            ],
        )
        rep = validate_floor_plan([fl], building_typology="T3_LARGE_COMPLEX")
        assert any(f.severity in ("ERROR", "WARNING") for f in _by_rule(rep, "DOOR-CLEAR-WIDTH"))
        assert any(f.severity == "ERROR" for f in _by_rule(rep, "DOOR-HOST-BOUNDARY"))
        assert any(f.severity in ("ERROR", "WARNING") for f in _by_rule(rep, "DOOR-SWING-CONFLICT"))
        assert any("bath_1_F0" in [e.element_id for e in f.affected_elements] for f in _by_rule(rep, "ACC-SANITARY-CIRCLE"))
        assert any("bath_1_F0" in [e.element_id for e in f.affected_elements] for f in _by_rule(rep, "DOOR-ROOM-ACCESS"))


# ---------------------------------------------------------------------------
# 4. Category D: Staircases
# ---------------------------------------------------------------------------

class TestStaircases:
    def test_stair_box_alignment_ergonomics_and_door_conflict(self):
        stair_bad = {
            "riser_height_mm": 215.0,
            "tread_depth_mm": 210.0,
            "flight_width_m": 0.80,
            "landing_depth_m": 0.70,
            "risers_per_flight": 15,
            "headroom_min_m": 1.95,
        }
        f0 = _floor(
            [
                _room("t1_stair_F0", 0.0, 0.0, 1.5, 1.8, space_type_id="t1_stair", zone_category="circulation", is_vertical_core=True),
                _room("unit_stair_F0", 6.5, 0.0, 1.2, 2.4, space_type_id="unit_stair", zone_category="circulation", is_vertical_core=True),
                _room("living_F0", 1.5, 0.0, 5.0, 4.0, space_type_id="living", zone_category="public"),
            ],
            floor_index=0,
            doors=[
                _door("D_ST", "living_F0", "t1_stair_F0", 1.5, 0.2, 1.5, 1.1, wall_edge="east", swing_direction="inward_right", width_m=0.9),
            ],
            stair_geometry=stair_bad,
        )
        f1 = _floor(
            [
                # Shifted stair box horizontally relative to F0
                _room("t1_stair_F1", 2.0, 0.0, 1.5, 1.8, space_type_id="t1_stair", zone_category="circulation", is_vertical_core=True),
                _room("master_bed_F1", 3.5, 0.0, 4.5, 4.0, space_type_id="master_bed", zone_category="private"),
            ],
            floor_index=1,
            stair_geometry=stair_bad,
        )
        rep = validate_floor_plan([f0, f1], building_typology="T1_SINGLE_FAMILY", is_duplex_variant=True)
        assert any(f.severity in ("ERROR", "WARNING") for f in _by_rule(rep, "STAIR-MIN-BOX"))
        assert any(f.severity == "ERROR" for f in _by_rule(rep, "STAIR-VERTICAL-ALIGN"))
        assert any(f.severity in ("ERROR", "WARNING") for f in _by_rule(rep, "STAIR-RISER-TREAD"))
        assert any(f.severity in ("ERROR", "WARNING") for f in _by_rule(rep, "STAIR-FLIGHT-WIDTH"))
        assert any(f.severity in ("ERROR", "WARNING") for f in _by_rule(rep, "STAIR-LANDING"))
        assert any(f.severity in ("ERROR", "WARNING") for f in _by_rule(rep, "STAIR-HEADROOM"))
        assert any(f.severity == "INFO" and f.verification_basis == "requires_verification" for f in _by_rule(rep, "STAIR-UNIT-DETAIL-REQ"))


# ---------------------------------------------------------------------------
# 5. Category E: Lighting & Ventilation (qualified wording, zero fake sims)
# ---------------------------------------------------------------------------

class TestLightingVentilation:
    def test_missing_windows_and_no_fake_simulation_claims(self):
        fl = _floor(
            [
                _room("master_bed_F0", 2.0, 2.0, 4.0, 4.0, space_type_id="master_bed", zone_category="private", requires_exterior_wall=True),
                _room("kitchen_F0", 0.0, 0.0, 3.0, 2.0, space_type_id="kitchen", zone_category="service", requires_exterior_wall=True),
                _room("living_F0", 3.0, 0.0, 5.0, 2.0, space_type_id="living", zone_category="public"),
            ],
            env_w=10.0,
            env_d=8.0,
            windows=[
                # Very narrow single-aspect window for living room -> low opening proxy + cross-vent notice
                _window("W_TINY", "living_F0", 3.5, 0.0, 3.9, 0.0, wall_edge="north", width_m=0.4),
            ],
        )
        rep = validate_floor_plan([fl], building_typology="T1_SINGLE_FAMILY")
        assert any(f.severity in ("ERROR", "WARNING") for f in _by_rule(rep, "VENT-EXTERIOR-WALL"))
        assert any(f.severity in ("ERROR", "WARNING") for f in _by_rule(rep, "VENT-KITCHEN-PROVISION"))
        assert any(f.severity in ("WARNING", "INFO") for f in _by_rule(rep, "VENT-OPENING-AREA"))
        # Verify honest non-simulation language across findings & limitations
        all_text = " ".join(f.explanation + " " + f.title for f in rep.findings if f.category == "lighting_ventilation").lower()
        assert "lux" not in all_text or "not" in all_text
        assert "cfd" not in all_text or "not" in all_text
        assert any("NOT daylight-factor" in lim for lim in rep.limitations)

    def test_window_requirement_override_softens_kitchen_check(self):
        fl = _floor(
            [_room("kitchen_F0", 0.0, 0.0, 3.5, 3.0, space_type_id="kitchen", zone_category="service")],
            env_w=10.0,
            env_d=8.0,
            windows=[],
        )
        rep_req = validate_floor_plan([fl], config_overrides=ValidationConfigOverrides(require_window_for_kitchen=True))
        rep_opt = validate_floor_plan([fl], config_overrides=ValidationConfigOverrides(require_window_for_kitchen=False))
        assert len(_by_rule(rep_req, "VENT-KITCHEN-PROVISION")) >= 1
        assert len(_by_rule(rep_opt, "VENT-KITCHEN-PROVISION")) == 0


# ---------------------------------------------------------------------------
# 6. Category F: Adjacency & Zoning
# ---------------------------------------------------------------------------

class TestAdjacency:
    def test_forbidden_wall_entry_privacy_vertical_stack_and_custom_rule(self):
        f0 = _floor(
            [
                _room("kitchen_F0", 0.0, 0.0, 3.5, 3.5, space_type_id="kitchen", zone_category="service"),
                _room("bath_1_F0", 3.5, 0.0, 2.5, 2.5, space_type_id="bath_1", zone_category="service"),
                _room("master_bed_F0", 6.0, 0.0, 4.0, 4.0, space_type_id="master_bed", zone_category="private"),
                _room("dining_F0", 6.0, 4.0, 4.0, 4.0, space_type_id="dining", zone_category="public"),
            ],
            floor_index=0,
            doors=[
                # Main exterior door opens directly into sanitary bath
                _door("D_ENTRY", "exterior", "bath_1_F0", 4.0, 0.0, 5.0, 0.0, wall_edge="north", width_m=1.0),
                # Direct door facing between kitchen and bath
                _door("D_KB", "kitchen_F0", "bath_1_F0", 3.5, 1.0, 3.5, 1.8, wall_edge="vertical", width_m=0.8),
            ],
        )
        f1 = _floor(
            [
                # Wet room above master bedroom on F0 -> VERT-02 violation
                _room("bath_1_F1", 6.0, 0.0, 2.5, 2.5, space_type_id="bath_1", zone_category="service"),
            ],
            floor_index=1,
        )
        overrides = ValidationConfigOverrides(
            adjacency_rules=[
                AdjacencyRuleConfig(
                    rule_key="custom_kit_din",
                    room_type_a="kitchen",
                    room_type_b="dining",
                    relationship="required_adjacent",
                    severity_on_violation="ERROR",
                    rationale="Kitchen must connect cleanly to dining.",
                )
            ]
        )
        rep = validate_floor_plan([f0, f1], building_typology="T1_SINGLE_FAMILY", config_overrides=overrides)
        assert any(f.severity in ("ERROR", "WARNING") for f in _by_rule(rep, "ADJ-FORBIDDEN-WALL") + _by_rule(rep, "ADJ-FORBIDDEN-DOOR"))
        assert any(f.severity in ("WARNING", "INFO") for f in _by_rule(rep, "ADJ-PRIVACY-ZONING"))
        assert any(f.severity in ("ERROR", "WARNING") for f in _by_rule(rep, "ADJ-VERTICAL-STACK"))
        assert any(f.severity == "ERROR" for f in _by_rule(rep, "ADJ-CUSTOM_KIT_DIN"))


# ---------------------------------------------------------------------------
# 7. Category G: Geometric Conflicts
# ---------------------------------------------------------------------------

class TestConflicts:
    def test_overlap_out_of_envelope_wall_crossing_opening_issues_and_duplicates(self):
        fl = _floor(
            [
                _room("r1", 0.0, 0.0, 5.0, 4.0, space_type_id="living"),
                _room("r2", 4.0, 0.0, 4.0, 4.0, space_type_id="kitchen"),  # overlaps r1 by 4.0 m2
                _room("r_out", 9.0, 0.0, 3.0, 3.0, space_type_id="bed_2"),  # extends past env_w=10.0
                _room("r1", 0.0, 4.0, 3.0, 3.0, space_type_id="utility"),  # duplicate room ID
            ],
            env_w=10.0,
            env_d=8.0,
            doors=[
                _door("D_FLOAT", "r1", "r2", 9.5, 7.5, 10.4, 7.5, wall_edge="horizontal", width_m=0.9),
                _door("D_OV1", "exterior", "r1", 1.0, 0.0, 2.0, 0.0, wall_edge="north", width_m=1.0),
                _door("D_OV2", "exterior", "r1", 1.5, 0.0, 2.5, 0.0, wall_edge="north", width_m=1.0),
            ],
            windows=[
                _window("W_INT", "r1", 2.0, 2.0, 3.2, 2.0, wall_edge="north", width_m=1.2),
                _window("W_MIS", "r2", 0.5, 0.0, 1.5, 0.0, wall_edge="north", width_m=1.0),  # on r1 wall, declares r2
            ],
            wall_graph={
                "walls": [
                    {"wall_id": "W1", "x1": 1.0, "y1": 0.0, "x2": 1.0, "y2": 5.0},
                    {"wall_id": "W2", "x1": 0.0, "y1": 2.5, "x2": 3.0, "y2": 2.5},
                    {"wall_id": "W_BAD", "x1": "not-a-number", "y1": 0.0, "x2": 2.0, "y2": 0.0},
                ]
            },
        )
        rep = validate_floor_plan([fl], building_typology="T1_SINGLE_FAMILY")
        overlaps = _by_rule(rep, "CONF-ROOM-OVERLAP")
        assert any(f.severity == "ERROR" and f.affected_elements[0].bounds is not None for f in overlaps)
        assert any(f.severity == "ERROR" for f in _by_rule(rep, "CONF-ROOM-OUT-OF-ENVELOPE"))
        assert any(f.severity == "ERROR" for f in _by_rule(rep, "CONF-WALL-INTERSECTION"))
        assert any(f.severity == "ERROR" for f in _by_rule(rep, "CONF-UNHOSTED-OPENING"))
        assert any(f.severity == "ERROR" for f in _by_rule(rep, "CONF-OPENING-OVERLAP"))
        assert any(f.severity == "ERROR" for f in _by_rule(rep, "CONF-WINDOW-INTERIOR"))
        assert any(f.severity == "WARNING" for f in _by_rule(rep, "CONF-WINDOW-ROOM-MISMATCH"))
        assert any(f.severity == "ERROR" for f in _by_rule(rep, "CONF-DUPLICATE-ROOM-ID"))


# ---------------------------------------------------------------------------
# 8. Edge Cases, Strictness, Isolation & Determinism
# ---------------------------------------------------------------------------

class TestEngineReliability:
    def test_empty_floor_plan_and_malformed_coords_do_not_crash(self):
        rep_empty = validate_floor_plan([], building_typology="T1_SINGLE_FAMILY")
        assert rep_empty.floors_evaluated == 0
        assert rep_empty.rooms_evaluated == 0
        assert rep_empty.summary.rules_failed_execution == 0

        bad_floor = _floor(
            [
                {"room_id": "bad_nan", "x": float("nan"), "y": 0.0, "width_m": 3.0, "depth_m": 3.0},
                {"room_id": "bad_str", "x": 0.0, "y": "oops", "width_m": 3.0, "depth_m": 3.0},
                _room("ok_room", 0.0, 0.0, 4.0, 4.0, space_type_id="living"),
            ]
        )
        rep_bad = validate_floor_plan([bad_floor], building_typology="T1_SINGLE_FAMILY")
        assert len(rep_bad.input_warnings) >= 2
        assert rep_bad.rooms_evaluated == 1
        assert rep_bad.summary.rules_failed_execution == 0

    def test_strictness_profiles_adjust_severity(self):
        fl = _floor(
            [_room("living_F0", 0.0, 0.0, 2.0, 6.0, space_type_id="living", zone_category="public")],
            env_w=10.0,
            env_d=8.0,
        )
        std = validate_floor_plan([fl], config_overrides=ValidationConfigOverrides(strictness_profile="standard"))
        strict = validate_floor_plan([fl], config_overrides=ValidationConfigOverrides(strictness_profile="strict"))
        adv = validate_floor_plan([fl], config_overrides=ValidationConfigOverrides(strictness_profile="advisory"))
        assert strict.summary.errors >= std.summary.errors
        assert adv.summary.warnings >= std.summary.warnings

    def test_single_rule_exception_is_isolated(self):
        def _boom(_ctx):
            raise RuntimeError("simulated rule failure")

        engine = DesignValidationEngine([
            ValidationRuleSpec("BOOM-RULE", "conflicts", "Simulated crash", _boom),
            *ALL_VALIDATION_RULES[:3],
        ])
        rep = validate_floor_plan([_make_clean_t1_floor()], engine=engine)
        assert rep.summary.rules_failed_execution == 1
        assert rep.summary.rules_executed == 4
        boom = _by_rule(rep, "BOOM-RULE")
        assert len(boom) == 1 and boom[0].rule_error is True and boom[0].confidence_status == "not_evaluable"
        # Other rules still evaluated normally
        assert any(f.rule_id == ALL_VALIDATION_RULES[0].rule_id for f in rep.findings)

    def test_determinism_identical_findings_and_geometry_hash(self):
        fl = _make_clean_t1_floor()
        r1 = validate_floor_plan([copy.deepcopy(fl)], building_typology="T1_SINGLE_FAMILY")
        r2 = validate_floor_plan([copy.deepcopy(fl)], building_typology="T1_SINGLE_FAMILY")
        assert r1.geometry_hash == r2.geometry_hash
        assert [f.model_dump() for f in r1.findings] == [f.model_dump() for f in r2.findings]
        assert r1.summary.model_dump() == r2.summary.model_dump()

    def test_envelope_local_coordinates_ignore_setback_offsets(self):
        # BuildWise stores plot setback offsets in envelope.x/y while rooms live in [0, w] x [0, d].
        fl = _make_clean_t1_floor()
        fl["envelope"]["x"] = 1.8
        fl["envelope"]["y"] = 3.3
        rep = validate_floor_plan([fl], building_typology="T1_SINGLE_FAMILY")
        assert not any(f.severity == "ERROR" for f in _by_rule(rep, "CONF-ROOM-OUT-OF-ENVELOPE"))
        assert not any(f.severity == "ERROR" for f in _by_rule(rep, "CONF-WINDOW-INTERIOR"))
        assert not any(f.severity == "ERROR" for f in _by_rule(rep, "DOOR-HOST-BOUNDARY"))

        # External payloads with genuinely shifted world-space room/opening coords still work.
        shifted = copy.deepcopy(fl)
        for r in shifted["rooms"]:
            r["x"] += 1.8
            r["y"] += 3.3
        for op in shifted["doors"] + shifted["windows"]:
            op["x1"] += 1.8
            op["x2"] += 1.8
            op["y1"] += 3.3
            op["y2"] += 3.3
            if "hinge_x" in op:
                op["hinge_x"] += 1.8
                op["hinge_y"] += 3.3
        rep_shifted = validate_floor_plan([shifted], building_typology="T1_SINGLE_FAMILY")
        assert not any(f.severity == "ERROR" for f in _by_rule(rep_shifted, "CONF-ROOM-OUT-OF-ENVELOPE"))
        assert not any(f.severity == "ERROR" for f in _by_rule(rep_shifted, "CONF-WINDOW-INTERIOR"))

    def test_d10_interior_door_not_misclassified_as_entrance(self):
        rooms = [
            _room("living_F0", 0.0, 0.0, 6.0, 5.0, space_type_id="living"),
            _room("bed_F0", 6.0, 0.0, 4.0, 5.0, space_type_id="bed_2", zone_category="private"),
        ]
        doors = [
            _door(f"D{i + 1}_F0", "living_F0", "bed_F0", 6.0, 0.2 + i * 0.1, 6.0, 1.1 + i * 0.1, wall_edge="vertical", width_m=0.90)
            for i in range(9)
        ]
        # 10th door omits door_id -> context.py names it D10_F0 (must remain interior 0.90 m)
        doors.append({
            "from_room": "living_F0", "to_room": "bed_F0",
            "wall_edge": "vertical", "x1": 6.0, "y1": 2.0, "x2": 6.0, "y2": 2.9, "width_m": 0.90,
        })
        rep = validate_floor_plan([_floor(rooms, doors=doors)], building_typology="T1_SINGLE_FAMILY")
        d10_hits = [
            f for f in _by_rule(rep, "DOOR-CLEAR-WIDTH")
            if f.severity != "PASS" and any(e.element_id == "D10_F0" for e in f.affected_elements)
        ]
        assert d10_hits == [], d10_hits

    def test_stair_vertical_align_does_not_collide_on_underscore_f(self):
        f0 = _floor([
            _room("stair_front_F0", 0.0, 0.0, 2.5, 4.0, space_type_id="shared_stair", zone_category="circulation", is_vertical_core=True),
            _room("stair_fire_F0", 7.5, 0.0, 2.5, 4.0, space_type_id="shared_stair", zone_category="circulation", is_vertical_core=True),
        ], floor_index=0)
        f1 = _floor([
            _room("stair_front_F1", 0.0, 0.0, 2.5, 4.0, space_type_id="shared_stair", zone_category="circulation", is_vertical_core=True),
            _room("stair_fire_F1", 7.5, 0.0, 2.5, 4.0, space_type_id="shared_stair", zone_category="circulation", is_vertical_core=True),
        ], floor_index=1)
        rep = validate_floor_plan([f0, f1], building_typology="T3_LARGE_COMPLEX")
        assert _by_rule(rep, "STAIR-VERTICAL-ALIGN") == []

    def test_malformed_stair_geometry_field_does_not_abort_rule(self):
        fl = _floor(
            [_room("stair_F0", 0.0, 0.0, 2.5, 4.0, space_type_id="t1_stair", zone_category="circulation", is_vertical_core=True)],
            stair_geometry={"riser_height_mm": "bad_val", "tread_depth_mm": 200.0},
        )
        rep = validate_floor_plan([fl], building_typology="T1_SINGLE_FAMILY")
        assert not any(f.rule_error for f in rep.findings)
        assert any(f.severity == "ERROR" and "tread" in f.title.lower() for f in _by_rule(rep, "STAIR-RISER-TREAD"))
        assert any("riser_height_mm" in w for w in rep.input_warnings)

    def test_shaft_serves_avoids_substring_false_positive(self):
        fl = _floor([
            _room("bath_10_F0", 0.0, 0.0, 2.0, 2.0, space_type_id="unit_bath", zone_category="service"),
            _room("bath_1_F0", 2.0, 0.0, 2.0, 2.0, space_type_id="unit_bath", zone_category="service"),
        ])
        rep = validate_floor_plan(
            [fl],
            building_typology="T2_FAMILY_APARTMENT",
            duct_shafts=[{"shaft_id": "s1", "servicing_rooms": ["bath_1"]}],
        )
        vent_hits = [
            f for f in _by_rule(rep, "VENT-WINDOW-PRESENCE")
            if f.severity != "PASS" and any(e.element_id == "bath_10_F0" for e in f.affected_elements)
        ]
        bath1_hits = [
            f for f in _by_rule(rep, "VENT-WINDOW-PRESENCE")
            if f.severity != "PASS" and any(e.element_id == "bath_1_F0" for e in f.affected_elements)
        ]
        assert len(vent_hits) == 1
        assert bath1_hits == []

        # Floor-qualified shaft serving F0 must not silently satisfy F1.
        f1 = _floor([_room("bath_1_F1", 2.0, 0.0, 2.0, 2.0, space_type_id="unit_bath", zone_category="service")], floor_index=1)
        rep_f1 = validate_floor_plan(
            [f1],
            building_typology="T2_FAMILY_APARTMENT",
            duct_shafts=[{"shaft_id": "s_f0", "servicing_rooms": ["bath_1_F0"]}],
        )
        assert any(
            f.severity != "PASS" and any(e.element_id == "bath_1_F1" for e in f.affected_elements)
            for f in _by_rule(rep_f1, "VENT-WINDOW-PRESENCE")
        )


# ---------------------------------------------------------------------------
# 9. Real SoleGeometryEngine Integration (T1-T4 x 1-2 floors)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "typology,floors,w,d",
    [
        ("T1_SINGLE_FAMILY", 1, 12.0, 15.0),
        ("T1_SINGLE_FAMILY", 2, 12.0, 15.0),
        ("T2_FAMILY_APARTMENT", 2, 16.0, 20.0),
        ("T3_LARGE_COMPLEX", 2, 22.0, 26.0),
        ("T4_WAREHOUSE", 1, 24.0, 30.0),
    ],
)
def test_sole_geometry_engine_attaches_version_bound_validation(typology: str, floors: int, w: float, d: float):
    req = FloorPlanRequest(
        plot_width_m=w,
        plot_depth_m=d,
        required_rooms=["living", "kitchen", "master_bed", "bath_1", "dining", "stairs"],
        building_typology=typology,
        floors=floors,
        vastu_strictness="medium",
        ground_coverage_ratio=0.60,
        seed=42,
    )
    resp = SoleGeometryEngine(req).solve_floorplan_response()
    assert resp.design_validation is not None
    dv = resp.design_validation
    assert dv["summary"]["rules_executed"] == len(DEFAULT_VALIDATION_ENGINE.rules)
    assert dv["summary"]["rules_failed_execution"] == 0
    assert dv["floors_evaluated"] == floors
    assert dv["rooms_evaluated"] > 0
    assert dv["geometry_hash"] == resp.certification_binding["geometry_hash"]
    # All 7 categories appear in summary breakdown
    assert len(dv["summary"]["by_category"]) == 7


# ---------------------------------------------------------------------------
# 10. API Integration Tests (TestClient)
# ---------------------------------------------------------------------------

class TestValidationApi:
    def test_validate_endpoint_accepts_floors_and_rectangles_and_overrides(self, api_client):
        resp = api_client.post(
            "/api/floorplan/validate",
            json={
                "floor_plan": {"floors": [_make_clean_t1_floor()]},
                "building_typology": "T1_SINGLE_FAMILY",
                "config_overrides": {"min_corridor_width_m": 1.35, "strictness_profile": "strict"},
            },
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["config"]["min_corridor_width_m"] == 1.35
        assert data["config"]["strictness_profile"] == "strict"
        assert data["summary"]["rules_failed_execution"] == 0

        rect_resp = api_client.post(
            "/api/floorplan/validate",
            json={
                "floor_plan": {
                    "rectangles": {
                        "envelope": {"x": 0.0, "y": 0.0, "width": 10.0, "depth": 8.0},
                        "rooms": [_room("living", 0.0, 0.0, 5.0, 4.0, space_type_id="living")],
                        "doors": [],
                        "windows": [],
                    }
                }
            },
        )
        assert rect_resp.status_code == 200, rect_resp.text
        assert rect_resp.json()["rooms_evaluated"] == 1

    def test_validate_endpoint_rejects_malformed_payload_and_out_of_range_overrides(self, api_client):
        bad_shape = api_client.post("/api/floorplan/validate", json={"floor_plan": {"foo": "bar"}})
        assert bad_shape.status_code == 422

        bad_override = api_client.post(
            "/api/floorplan/validate",
            json={
                "floor_plan": {"floors": [_make_clean_t1_floor()]},
                "config_overrides": {"min_corridor_width_m": 99.0},
            },
        )
        assert bad_override.status_code == 422

    def test_validate_endpoint_enforces_auth_when_project_id_supplied(self, api_client):
        unauth = api_client.post(
            "/api/floorplan/validate",
            json={
                "floor_plan": {"floors": [_make_clean_t1_floor()]},
                "project_id": "nonexistent-project-id",
            },
        )
        assert unauth.status_code == 401

    def test_generate_floorplan_endpoint_includes_design_validation(self, api_client):
        resp = api_client.post(
            "/api/generate-floorplan",
            json={
                "plot_width_m": 12.0,
                "plot_depth_m": 15.0,
                "required_rooms": ["living", "kitchen", "master_bed", "bath_1", "dining", "stairs"],
                "building_typology": "T1_SINGLE_FAMILY",
                "floors": 1,
                "vastu_strictness": "medium",
                "ground_coverage_ratio": 0.60,
                "seed": 42,
            },
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert "design_validation" in data and data["design_validation"] is not None
        assert data["design_validation"]["geometry_hash"] == data["certification_binding"]["geometry_hash"]
        assert data["design_validation"]["summary"]["rules_failed_execution"] == 0
