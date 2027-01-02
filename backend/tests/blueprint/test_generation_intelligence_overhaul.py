"""Comprehensive regression, integration, and property tests for the BuildWise
blueprint generation intelligence, auto-repair, and resolution-aware reporting overhaul.
"""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from app.schemas.floorplan import FloorPlanRequest, PlotPolygonModel
from app.schemas.multi_floor_plan import (
    MultiFloorDoorGeometry,
    MultiFloorRoomRectangle,
    MultiFloorWindowGeometry,
)
from app.services.floorplan.geometry_integrity import resolve_opening_wall_clashes
from app.services.floorplan.issue_resolution import (
    build_resolution_report,
    run_bounded_auto_repair,
)
from app.services.floorplan.ontology import ONTOLOGY
from app.services.floorplan.strategy_escalation import solve_with_escalation


def _room(
    rid: str,
    name: str,
    space_type_id: str,
    x: float,
    y: float,
    w: float,
    d: float,
    *,
    floor_index: int = 0,
    zone_category: str = "public",
    is_vertical_core: bool = False,
    requires_exterior_wall: bool = True,
) -> MultiFloorRoomRectangle:
    return MultiFloorRoomRectangle(
        room_id=rid,
        room_name=name,
        space_type_id=space_type_id,
        floor_index=floor_index,
        x=x,
        y=y,
        width_m=w,
        depth_m=d,
        area_sqm=round(w * d, 2),
        zone="N",
        zone_category=zone_category,
        vastu_compliant=True,
        is_vertical_core=is_vertical_core,
        requires_exterior_wall=requires_exterior_wall,
        aspect_ratio=round(max(w, d) / max(min(w, d), 0.01), 2),
    )


class TestOntologyResolutionFixes:
    def test_corridor_resolves_per_typology(self):
        assert ONTOLOGY.resolve_space_id("corridor", "T1_SINGLE_FAMILY") == "central_lobby"
        assert ONTOLOGY.resolve_space_id("corridor", "T2_FAMILY_APARTMENT") == "floor_lobby"
        assert ONTOLOGY.resolve_space_id("corridor", "T3_LARGE_COMPLEX") == "spine_corridor"
        assert ONTOLOGY.resolve_space_id("corridor", "T4_WAREHOUSE") == "distribution_lobby"
        assert ONTOLOGY.resolve_space_id("corridor") == "central_lobby"

    def test_pooja_aliases_resolve_to_puja(self):
        for alias in ("pooja", "prayer", "prayer_room"):
            assert ONTOLOGY.resolve_space_id(alias, "T1_SINGLE_FAMILY") == "puja"

    def test_custom_t1_with_pooja_has_no_unresolved_identity(self):
        req = FloorPlanRequest(
            plot_width_m=10,
            plot_depth_m=12,
            floors=1,
            building_typology="T1_SINGLE_FAMILY",
            required_rooms=["living", "kitchen", "dining", "master_bed", "bed_2", "bath_1", "pooja"],
        )
        res = solve_with_escalation(req)
        assert not any("SPACE-IDENTITY:" in str(w) for w in res.warnings), res.warnings
        assert not any("pooja: no catalogue minimum" in str(w) for w in res.warnings), res.warnings


class TestOpeningClashPreventionAndRepair:
    def test_t4_guard_house_window_does_not_overlap_entry_door(self):
        for w, d, f in ((20, 30, 1), (30, 40, 2)):
            res = solve_with_escalation(
                FloorPlanRequest(plot_width_m=w, plot_depth_m=d, floors=f, building_typology="T4_WAREHOUSE")
            )
            dv = res.design_validation or {}
            overlaps = [
                finding for finding in (dv.get("findings") or [])
                if finding.get("rule_id") == "CONF-OPENING-OVERLAP" and finding.get("severity") == "ERROR"
            ]
            assert overlaps == [], f"T4 {w}x{d} F{f} still has opening overlaps: {overlaps}"

    def test_resolve_opening_relocates_to_alternate_exterior_wall_when_front_full(self):
        rm = _room("guard_house_F0", "Guard House", "guard_house", 0.0, 0.0, 2.4, 6.0, zone_category="service")
        entry = MultiFloorDoorGeometry(
            door_id="main_entry_F0",
            floor_index=0,
            from_room="exterior",
            to_room="guard_house_F0",
            wall_edge="north",
            x1=0.60, y1=0.0, x2=1.80, y2=0.0,
            hinge_x=0.60, hinge_y=0.0,
            swing_direction="inward_right",
            width_m=1.20,
            door_type="standard",
        )
        win = MultiFloorWindowGeometry(
            window_id="win_guard_house_F0",
            floor_index=0,
            room_id="guard_house_F0",
            wall_edge="north",
            x1=0.60, y1=0.0, x2=1.80, y2=0.0,
            width_m=1.20,
            sill_height_m=1.20,
        )
        fl = SimpleNamespace(
            floor_index=0,
            envelope={"x": 0.0, "y": 0.0, "width": 10.0, "depth": 10.0},
            rooms=[rm],
            doors=[entry],
            windows=[win],
        )
        events = []
        moved = resolve_opening_wall_clashes([fl], events=events)
        assert moved == 1
        assert win.wall_edge == "west"
        assert abs(win.x1) <= 0.02 and abs(win.x2) <= 0.02
        assert len(events) == 1 and events[0]["strategy"] == "relocate_exterior_wall"

    def test_resolve_opening_separates_overlapping_windows_same_wall(self):
        rm = _room("living_F0", "Living Room", "living", 0.0, 0.0, 6.0, 4.0)
        w1 = MultiFloorWindowGeometry(
            window_id="w1", floor_index=0, room_id="living_F0",
            wall_edge="north", x1=1.0, y1=0.0, x2=2.5, y2=0.0, width_m=1.5, sill_height_m=0.9,
        )
        w2 = MultiFloorWindowGeometry(
            window_id="w2", floor_index=0, room_id="living_F0",
            wall_edge="north", x1=2.0, y1=0.0, x2=3.5, y2=0.0, width_m=1.5, sill_height_m=0.9,
        )
        fl = SimpleNamespace(
            floor_index=0,
            envelope={"x": 0.0, "y": 0.0, "width": 6.0, "depth": 4.0},
            rooms=[rm], doors=[], windows=[w1, w2],
        )
        moved = resolve_opening_wall_clashes([fl])
        assert moved >= 1
        overlap = min(max(w1.x1, w1.x2), max(w2.x1, w2.x2)) - max(min(w1.x1, w1.x2), min(w2.x1, w2.x2))
        assert overlap <= 0.02


class TestFalsePositiveAndLabelFixes:
    def test_no_bogus_8sqm_floor_for_t2_baths_and_stores_or_t1_stair(self):
        t2 = solve_with_escalation(
            FloorPlanRequest(plot_width_m=15, plot_depth_m=20, floors=2, building_typology="T2_FAMILY_APARTMENT")
        )
        bogus_t2 = [
            w for w in t2.warnings
            if "ROOM-MIN:" in str(w)
            and any(k in str(w) for k in ("t2_unitA_bath", "t2_unitB_bath", "t2_store_A", "t2_store_B"))
            and "8.0 m²" in str(w)
        ]
        assert bogus_t2 == [], bogus_t2

        t1 = solve_with_escalation(
            FloorPlanRequest(plot_width_m=12, plot_depth_m=15, floors=1, building_typology="T1_SINGLE_FAMILY")
        )
        bogus_t1 = [
            w for w in t1.warnings
            if "ROOM-MIN:" in str(w) and "core_staircase_primary_F0" in str(w) and "8.0 m²" in str(w)
        ]
        assert bogus_t1 == [], bogus_t1

    def test_gross_width_relaxation_is_not_mislabeled_as_clear_width(self):
        res = solve_with_escalation(
            FloorPlanRequest(
                plot_width_m=12, plot_depth_m=15, floors=1,
                building_typology="T1_SINGLE_FAMILY",
                required_rooms=["living", "kitchen", "dining", "master_bed", "bed_2", "bath_1"],
            )
        )
        # If both gross and wall-deducted warnings appear for a room, their labels must differ.
        living_lines = [w for w in res.warnings if "ROOM-MIN living:" in str(w)]
        if len(living_lines) >= 2:
            assert any("gross width" in w for w in living_lines), living_lines
            assert any("clear width" in w for w in living_lines), living_lines

    def test_vent_exterior_wall_acknowledges_linked_exhaust_shaft(self):
        t2 = solve_with_escalation(
            FloorPlanRequest(plot_width_m=15, plot_depth_m=20, floors=2, building_typology="T2_FAMILY_APARTMENT")
        )
        findings = (t2.design_validation or {}).get("findings") or []
        vent_ext = [
            f for f in findings
            if f.get("rule_id") == "VENT-EXTERIOR-WALL" and "t2_unitA_bath_F0" in str(f.get("explanation"))
        ]
        if vent_ext:
            assert "exhaust shaft is already linked" in vent_ext[0]["explanation"]


class TestTypologyProportionImprovements:
    def test_t3_service_spine_clears_1_50m_corridor_width(self):
        for w, d, f in ((18, 24, 2), (24, 30, 3)):
            res = solve_with_escalation(
                FloorPlanRequest(plot_width_m=w, plot_depth_m=d, floors=f, building_typology="T3_LARGE_COMPLEX")
            )
            f0 = res.multi_storey.floors[0]
            spine = next(r for r in f0.rooms if r.room_id == "t3_service_spine_F0")
            assert spine.width_m >= 1.50 - 1e-3, (w, d, spine.width_m)
            dv_errs = [
                x for x in ((res.design_validation or {}).get("findings") or [])
                if x.get("rule_id") == "CIRC-CORRIDOR-WIDTH" and x.get("severity") == "ERROR"
            ]
            assert dv_errs == [], dv_errs

    def test_t2_service_row_kitchen_aspect_fixed_without_shrinking_living_below_min(self):
        res = solve_with_escalation(
            FloorPlanRequest(plot_width_m=15, plot_depth_m=20, floors=2, building_typology="T2_FAMILY_APARTMENT")
        )
        f0 = res.multi_storey.floors[0]
        by_id = {r.room_id: r for r in f0.rooms}
        kb = by_id["t2_unitB_kitchen_F0"]
        la = by_id["t2_unitA_living_F0"]
        assert kb.aspect_ratio <= 1.90 + 0.02, (kb.width_m, kb.depth_m, kb.aspect_ratio)
        assert la.width_m >= 3.40 - 0.01
        assert (la.width_m - 0.29) * (la.depth_m - 0.29) >= 16.0 - 0.05


class TestBoundedAutoRepairAndResolutionReport:
    def test_auto_repair_rebalances_row_and_preserves_unaffected_room(self):
        # Kitchen is 1.60 m wide (< 1.80 m min) beside an oversized living room (5.40 m wide).
        # Bedroom sits in a separate row and must remain untouched.
        kitchen = _room("unit_kitchen_F0", "Kitchen", "unit_kitchen", 0.0, 0.0, 1.60, 4.00, zone_category="service")
        living = _room("unit_living_F0", "Living Room", "unit_living", 1.60, 0.0, 5.40, 4.00, zone_category="public")
        bed = _room("unit_bed_F0", "Bedroom", "unit_bed", 0.0, 4.00, 7.00, 4.00, zone_category="private")
        fl = SimpleNamespace(
            floor_index=0,
            envelope={"x": 0.0, "y": 0.0, "width": 7.0, "depth": 8.0},
            rooms=[kitchen, living, bed],
            doors=[],
            windows=[],
        )
        meta = run_bounded_auto_repair([fl], building_typology="T2_FAMILY_APARTMENT")
        assert kitchen.width_m >= 1.80 - 1e-3
        assert abs(kitchen.width_m + living.width_m - 7.0) <= 0.02
        assert (bed.x, bed.y, bed.width_m, bed.depth_m) == (0.0, 4.00, 7.00, 4.00)
        assert meta["accepted"] and meta["accepted"][0]["revalidated"] is True
        assert meta["final_errors"] <= meta["baseline_errors"]

    def test_auto_repair_does_not_move_vertical_core(self):
        core = _room(
            "core_staircase_primary_F0", "Stair", "t1_stair",
            0.0, 0.0, 3.00, 4.00, zone_category="circulation", is_vertical_core=True, requires_exterior_wall=False,
        )
        bath = _room("bath_1_F0", "Bath", "bath_1", 3.00, 0.0, 1.10, 4.00, zone_category="service")
        fl = SimpleNamespace(
            floor_index=0,
            envelope={"x": 0.0, "y": 0.0, "width": 4.10, "depth": 4.00},
            rooms=[core, bath], doors=[], windows=[],
        )
        run_bounded_auto_repair([fl], building_typology="T1_SINGLE_FAMILY")
        assert (core.x, core.y, core.width_m, core.depth_m) == (0.0, 0.0, 3.00, 4.00)

    def test_resolution_report_counts_and_serialization_consistency(self):
        req = FloorPlanRequest(plot_width_m=15, plot_depth_m=20, floors=2, building_typology="T2_FAMILY_APARTMENT")
        res = solve_with_escalation(req)
        rr = res.resolution_report
        assert rr is not None
        s = rr["summary"]
        assert s["issues_auto_resolved"] == len(rr["auto_resolved_items"])
        assert s["issues_detected"] == len(rr["auto_resolved_items"]) + len(rr["remaining_items"])
        assert s["issues_remaining"] == sum(
            1 for it in rr["remaining_items"] if it["resolution_status"] != "informational"
        )
        assert len(rr["next_steps"]) <= 8
        # Ensure clean JSON roundtrip
        parsed = json.loads(json.dumps(res.model_dump(mode="json")))
        assert parsed["resolution_report"]["summary"] == s
        assert parsed["design_validation"]["geometry_hash"] == parsed["certification_binding"]["geometry_hash"]

    def test_resolution_report_maps_circ_corridor_width_to_circulation_category(self):
        rr = build_resolution_report(
            design_validation={"findings": []},
            warnings=[],
            repair_meta={
                "iterations": 1,
                "accepted": [
                    {
                        "rule_id": "CIRC-CORRIDOR-WIDTH",
                        "floor_index": 0,
                        "elements": ["corridor_F0", "living_F0"],
                        "strategy": "same_row_width_rebalance",
                    }
                ],
                "reverted": [],
            },
        )
        assert rr.auto_resolved_items[0].category == "circulation"

    def test_auto_repair_rejects_upper_floor_wet_room_widening_over_habitable_room(self):
        # In ONTOLOGY, bath over kitchen is FORBIDDEN_ABOVE (VERT-02).
        # Auto-repair must NOT trade a DIM-WIDTH-MIN error for a new VERT-02 error.
        f0 = SimpleNamespace(
            floor_index=0,
            envelope={"x": 0.0, "y": 0.0, "width": 7.0, "depth": 3.2},
            rooms=[
                _room("unit_bath_F0", "Bath", "unit_bath", 0.0, 0.0, 1.0, 3.2, floor_index=0, zone_category="service"),
                _room("unit_kitchen_F0", "Kitchen", "unit_kitchen", 1.0, 0.0, 6.0, 3.2, floor_index=0, zone_category="service"),
            ],
            doors=[],
            windows=[],
        )
        bath_f1 = _room("unit_bath_F1", "Bath", "unit_bath", 0.0, 0.0, 1.0, 3.2, floor_index=1, zone_category="service")
        bed_f1 = _room("unit_bed_F1", "Bed", "unit_bed", 1.0, 0.0, 6.0, 3.2, floor_index=1, zone_category="private")
        f1 = SimpleNamespace(
            floor_index=1,
            envelope={"x": 0.0, "y": 0.0, "width": 7.0, "depth": 3.2},
            rooms=[bath_f1, bed_f1],
            doors=[],
            windows=[],
        )
        meta = run_bounded_auto_repair([f1], building_typology="T2_FAMILY_APARTMENT", lower_floor=f0)
        # Re-read from f1.rooms because rollback restores deep-copied snapshots into f1.rooms[:].
        assert f1.rooms[0].width_m == 1.0, f"Wet room widened over lower kitchen: {f1.rooms[0].width_m}"
        assert meta["accepted"] == []
        assert meta["reverted"]


SCENARIOS = [
    ("T1-small", FloorPlanRequest(plot_width_m=9, plot_depth_m=12, floors=1, building_typology="T1_SINGLE_FAMILY")),
    ("T1-med", FloorPlanRequest(plot_width_m=12, plot_depth_m=15, floors=2, building_typology="T1_SINGLE_FAMILY")),
    ("T1-large", FloorPlanRequest(plot_width_m=18, plot_depth_m=24, floors=3, building_typology="T1_SINGLE_FAMILY")),
    ("T2-compact", FloorPlanRequest(plot_width_m=12, plot_depth_m=15, floors=2, building_typology="T2_FAMILY_APARTMENT")),
    ("T2-med", FloorPlanRequest(plot_width_m=15, plot_depth_m=20, floors=2, building_typology="T2_FAMILY_APARTMENT")),
    ("T2-4F", FloorPlanRequest(plot_width_m=18, plot_depth_m=24, floors=4, building_typology="T2_FAMILY_APARTMENT")),
    ("T3-med", FloorPlanRequest(plot_width_m=18, plot_depth_m=24, floors=2, building_typology="T3_LARGE_COMPLEX")),
    ("T3-large", FloorPlanRequest(plot_width_m=24, plot_depth_m=30, floors=3, building_typology="T3_LARGE_COMPLEX")),
    ("T4-med", FloorPlanRequest(plot_width_m=20, plot_depth_m=30, floors=1, building_typology="T4_WAREHOUSE")),
    ("T4-large", FloorPlanRequest(plot_width_m=30, plot_depth_m=40, floors=2, building_typology="T4_WAREHOUSE")),
    (
        "T1-trapezoid",
        FloorPlanRequest(
            plot_width_m=14,
            plot_depth_m=16,
            floors=2,
            building_typology="T1_SINGLE_FAMILY",
            plot_polygon=PlotPolygonModel(
                vertices=[(0, 0), (14, 0), (11, 16), (2, 16)],
                shape_type="trapezoid",
                is_regular_rectangle=False,
                area_sqm=184.0,
                perimeter_m=56.2,
                bounding_box=(0, 0, 14, 16),
            ),
        ),
    ),
]


@pytest.mark.parametrize("name,req", SCENARIOS)
def test_architectural_scenario_geometric_invariants(name, req):
    res = solve_with_escalation(req)
    assert res.resolution_report is not None, name
    assert res.design_validation is not None, name
    assert res.certification_binding is not None, name
    assert res.design_validation["geometry_hash"] == res.certification_binding["geometry_hash"]
    if res.status == "failed" or not (res.multi_storey and res.multi_storey.floors):
        # Failed/infeasible briefs must explicitly state why.
        assert res.unmet_requirements or res.warnings
        return
    for fl in res.multi_storey.floors:
        env = fl.envelope or {}
        ew = float(env.get("width", 0.0) or 0.0)
        ed = float(env.get("depth", 0.0) or 0.0)
        rooms = list(fl.rooms)
        for i, a in enumerate(rooms):
            assert abs(a.area_sqm - (a.width_m * a.depth_m)) <= 0.08, (name, a.room_id, a.area_sqm, a.width_m * a.depth_m)
            if ew > 0 and ed > 0:
                assert a.x >= -0.05 and a.y >= -0.05, (name, a.room_id)
                assert a.x + a.width_m <= ew + 0.05 and a.y + a.depth_m <= ed + 0.05, (name, a.room_id)
            for b in rooms[i + 1:]:
                ox = min(a.x + a.width_m, b.x + b.width_m) - max(a.x, b.x)
                oy = min(a.y + a.depth_m, b.y + b.depth_m) - max(a.y, b.y)
                assert not (ox > 0 and oy > 0 and ox * oy > 0.05), (name, a.room_id, b.room_id, ox * oy)
        assert fl.circulation_status == "connected", (name, fl.floor_index, fl.circulation_status)
