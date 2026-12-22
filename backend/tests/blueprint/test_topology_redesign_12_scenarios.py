"""Permanent 12-scenario + diversity benchmark suite for the Topology-First Planning Engine."""
import time
import pytest

from app.schemas.floorplan import FloorPlanRequest, PlotPolygonModel
from app.schemas.multi_floor_plan import ExtractedClientConstraints
from app.schemas.site_design_context import EnvironmentalContext, SiteDesignContext
from app.services.floorplan.floorplan_service import generate_floor_plan
from app.services.floorplan.geometry_integrity import RECOMMENDED_BATH_MAX_AREA_SQM
from app.services.floorplan.strategy_escalation import solve_with_escalation


def _run_and_assert_contracts(req: FloorPlanRequest, *, expect_feasible: bool = True):
    t0 = time.perf_counter()
    resp = solve_with_escalation(req)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    # Every solve emits the full topology-first diagnostic stack
    assert resp.feasibility_report is not None
    assert resp.spatial_graph is not None
    assert resp.zoning_plan is not None
    assert resp.geometry_integrity is not None
    assert resp.quality_scorecard is not None
    assert resp.area_reconciliation is not None
    assert resp.certification_binding is not None
    assert resp.plan_verdict is not None

    # Spatial graph has typed nodes & edges
    assert len(resp.spatial_graph["nodes"]) >= 1
    assert len(resp.spatial_graph["edges"]) >= 1

    # Area balance invariants
    ar = resp.area_reconciliation
    assert ar["sum_matches_total"] is True
    assert ar["no_double_counting"] is True

    # 13 quality dimensions present
    assert len(resp.quality_scorecard["dimensions"]) == 13

    # High composite score never overrides statutory fail
    if resp.plan_verdict != "CERTIFIED":
        assert resp.quality_scorecard["statutory_hard_pass"] is False

    # Geometry integrity zero overlaps on valid generated floors
    if expect_feasible and resp.multi_storey and resp.multi_storey.floors:
        assert resp.geometry_integrity["room_overlaps"] == 0, resp.geometry_integrity["findings"]
    return resp, elapsed_ms


def test_01_small_rectangular_residential_plot():
    resp, _ = _run_and_assert_contracts(
        FloorPlanRequest(
            plot_width_m=10.0, plot_depth_m=12.0, building_typology="T1_SINGLE_FAMILY",
            floors=1, required_rooms=["living", "kitchen", "master_bed", "bath_1"],
        )
    )
    assert resp.zoning_plan["plot_shape_class"] == "compact"
    assert resp.multi_storey.floors[0].rooms


def test_02_narrow_rectangular_residential_plot():
    resp, _ = _run_and_assert_contracts(
        FloorPlanRequest(
            plot_width_m=8.0, plot_depth_m=20.0, building_typology="T1_SINGLE_FAMILY",
            floors=2, required_rooms=["living", "kitchen", "master_bed", "bed_2", "bath_1"],
        )
    )
    assert resp.zoning_plan["plot_shape_class"] == "narrow"


def test_03_deep_rectangular_plot():
    resp, _ = _run_and_assert_contracts(
        FloorPlanRequest(
            plot_width_m=12.0, plot_depth_m=19.0, building_typology="T1_SINGLE_FAMILY",
            floors=1, required_rooms=["living", "dining", "kitchen", "master_bed", "bath_1"],
        )
    )
    assert resp.zoning_plan["plot_shape_class"] == "deep"


def test_04_irregular_polygon_plot():
    poly = PlotPolygonModel(
        vertices=[(0.0, 0.0), (14.0, 0.0), (16.0, 12.0), (10.0, 16.0), (0.0, 15.0)],
        area_sqm=210.0, perimeter_m=58.0, bounding_box=(0.0, 0.0, 16.0, 16.0),
        shape_type="irregular", is_regular_rectangle=False,
    )
    resp, _ = _run_and_assert_contracts(
        FloorPlanRequest(
            plot_width_m=16.0, plot_depth_m=16.0, building_typology="T1_SINGLE_FAMILY",
            floors=1, plot_polygon=poly,
            required_rooms=["living", "kitchen", "master_bed", "bath_1"],
        )
    )
    assert resp.zoning_plan["plot_shape_class"] == "irregular"


def test_05_two_bedroom_apartment_fixture_sized_baths():
    resp, _ = _run_and_assert_contracts(
        FloorPlanRequest(
            plot_width_m=12.0, plot_depth_m=18.0, building_typology="T2_FAMILY_APARTMENT",
            floors=4, ground_coverage_ratio=0.60, units_per_floor=2,
            partition_variant="service_row",
        )
    )
    f0 = resp.multi_storey.floors[0]
    baths = [r for r in f0.rooms if "bath" in r.room_id and "chase" not in r.room_id]
    assert len(baths) == 2
    for b in baths:
        assert b.area_sqm <= RECOMMENDED_BATH_MAX_AREA_SQM + 0.15, (b.room_id, b.area_sqm)
    assert resp.geometry_integrity["bathrooms_oversized"] == 0


def test_06_three_bedroom_programme():
    resp, _ = _run_and_assert_contracts(
        FloorPlanRequest(
            plot_width_m=16.0, plot_depth_m=18.0, building_typology="T1_SINGLE_FAMILY",
            floors=2, required_rooms=["living", "dining", "kitchen", "master_bed", "bed_2", "bath_1", "bath_2", "study"],
        )
    )
    assert len(resp.multi_storey.floors) == 2


def test_07_multi_unit_residential_building():
    resp, _ = _run_and_assert_contracts(
        FloorPlanRequest(
            plot_width_m=14.0, plot_depth_m=20.0, building_typology="T2_FAMILY_APARTMENT",
            floors=3, units_per_floor=2,
        )
    )
    assert resp.feasibility_report["typology"] == "T2_FAMILY_APARTMENT"
    assert len(resp.multi_storey.floors) == 3


def test_08_single_floor_house():
    resp, _ = _run_and_assert_contracts(
        FloorPlanRequest(
            plot_width_m=12.0, plot_depth_m=15.0, building_typology="T1_SINGLE_FAMILY",
            floors=1, required_rooms=["living", "dining", "kitchen", "master_bed", "bath_1", "puja"],
        )
    )
    assert len(resp.multi_storey.floors) == 1


def test_09_multi_storey_house():
    resp, _ = _run_and_assert_contracts(
        FloorPlanRequest(
            plot_width_m=12.0, plot_depth_m=15.0, building_typology="T1_SINGLE_FAMILY",
            floors=3, required_rooms=["living", "kitchen", "master_bed", "bed_2", "bath_1"],
        )
    )
    assert len(resp.multi_storey.floors) == 3
    assert resp.geometry_integrity["stairs_checked"] >= 3


def test_10_shared_staircase_and_lift_t2():
    resp, _ = _run_and_assert_contracts(
        FloorPlanRequest(
            plot_width_m=12.0, plot_depth_m=18.0, building_typology="T2_FAMILY_APARTMENT",
            floors=4, built_up_area_sqft=2000.0, ground_coverage_ratio=0.60, units_per_floor=2,
        )
    )
    # Pre-solve feasibility honestly flags 2,000 sq ft / 4 floors as INFEASIBLE_TARGET_AREA
    assert resp.feasibility_report["status"] == "INFEASIBLE_TARGET_AREA"
    assert resp.feasibility_report["can_generate_as_requested"] is False
    assert resp.plan_verdict == "NOT-CERTIFIED-FAIL-STAMP"
    assert any("FEASIBILITY-INFEASIBLE_TARGET_AREA" in w for w in resp.warnings)


def test_11_special_rooms_puja_study_utility():
    resp, _ = _run_and_assert_contracts(
        FloorPlanRequest(
            plot_width_m=15.0, plot_depth_m=16.0, building_typology="T1_SINGLE_FAMILY",
            floors=1, required_rooms=["living", "dining", "kitchen", "master_bed", "bath_1", "puja", "study", "utility"],
        )
    )
    edge_types = resp.spatial_graph["edge_counts_by_type"]
    assert edge_types.get("MUST_BE_ON_FLOOR", 0) >= 6


def test_12_conflicting_client_requirements():
    cc = ExtractedClientConstraints(
        target_bedroom_count=2,
        specialized_spaces=["puja"],
        explicit_exclusions=["no_pooja"],
        raw_notes="Want a pooja room, actually no pooja room.",
    )
    resp, _ = _run_and_assert_contracts(
        FloorPlanRequest(
            plot_width_m=12.0, plot_depth_m=15.0, building_typology="T1_SINGLE_FAMILY",
            floors=1, extracted_constraints=cc,
            required_rooms=["living", "kitchen", "master_bed", "bath_1"],
        )
    )
    assert resp.constraint_conflicts
    assert resp.feasibility_report["status"] == "CONFLICT"


def test_diversity_same_programme_different_frontage_and_wind():
    base = dict(
        plot_width_m=12.0, plot_depth_m=18.0, building_typology="T2_FAMILY_APARTMENT",
        floors=2, ground_coverage_ratio=0.60, units_per_floor=2,
    )
    resp_east = generate_floor_plan(
        FloorPlanRequest(
            **base,
            site_design_context=SiteDesignContext(
                frontage_side="E",
                frontage_source="user_confirmed",
                environment=EnvironmentalContext(prevailing_wind_deg=90.0),
            ),
        )
    )
    resp_west = generate_floor_plan(
        FloorPlanRequest(
            **base,
            site_design_context=SiteDesignContext(
                frontage_side="W",
                frontage_source="user_confirmed",
                environment=EnvironmentalContext(prevailing_wind_deg=270.0),
            ),
        )
    )
    assert resp_east.zoning_plan["mirror_x"] is False
    assert resp_west.zoning_plan["mirror_x"] is True
    pos_e = {r.room_id: (r.x, r.y) for r in resp_east.multi_storey.floors[0].rooms if r.unit_id == "Unit_A"}
    pos_w = {r.room_id: (r.x, r.y) for r in resp_west.multi_storey.floors[0].rooms if r.unit_id == "Unit_A"}
    assert pos_e != pos_w, "East and West frontage sites must yield distinct site-justified unit layouts"
    assert resp_east.geometry_integrity["room_overlaps"] == 0
    assert resp_west.geometry_integrity["room_overlaps"] == 0
