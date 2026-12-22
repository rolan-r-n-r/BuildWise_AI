"""Phase 1 tests: ENU coordinates, ConstraintCompiler, provenance round-trip, hardcoded metrics removal, portfolio recovery."""
import pytest
from app.schemas.floorplan import FloorPlanRequest
from app.schemas.multi_floor_plan import ExtractedClientConstraints, OrientationPreferenceConstraint, SpatialAdjacencyConstraint
from app.schemas.room_program import RoomProgram, RoomSpec, SolverHints, VastuZone
from app.services.floorplan.constraint_compiler import ConstraintCompiler, detect_constraint_conflicts
from app.services.floorplan.coordinates import (
    enu_rect_to_model,
    frontage_edge_cardinal_enu,
    model_rect_to_enu,
    verify_room_zone_enu_alignment,
    zone_from_enu_rect,
    zone_from_model_rect,
)
from app.services.floorplan.floorplan_service import generate_floor_plan


def test_coordinate_round_trip_and_zones():
    env_w, env_d = 10.0, 12.0
    # Model Y-down: y=0 is North, y=8..12 is South
    ex, ey, ew, ed = model_rect_to_enu(0.0, 0.0, 4.0, 3.0, env_d)
    assert (ex, ey, ew, ed) == (0.0, 9.0, 4.0, 3.0)
    assert zone_from_model_rect(0.0, 0.0, 4.0, 3.0, env_w, env_d) == "NW"
    assert zone_from_enu_rect(ex, ey, ew, ed, env_w, env_d) == "NW"

    mx, my, mw, md = enu_rect_to_model(ex, ey, ew, ed, env_d)
    assert (mx, my, mw, md) == (0.0, 0.0, 4.0, 3.0)

    # Bottom edge in model Y-down is South
    assert zone_from_model_rect(6.5, 9.0, 3.5, 3.0, env_w, env_d) == "SE"
    assert verify_room_zone_enu_alignment(0.0, 0.0, 4.0, 3.0, "NW", env_w, env_d, frame="model_y_down")
    assert not verify_room_zone_enu_alignment(0.0, 0.0, 4.0, 3.0, "SW", env_w, env_d, frame="model_y_down")


def test_frontage_edge_outward_normal_enu():
    # CCW rectangle: bottom edge (idx 0) faces South (180°), right edge (idx 1) faces East (90°),
    # top edge (idx 2) faces North (0°), left edge (idx 3) faces West (270°)
    verts = [(0.0, 0.0), (10.0, 0.0), (10.0, 12.0), (0.0, 12.0)]
    assert frontage_edge_cardinal_enu(verts, 0) == ("S", 180.0)
    assert frontage_edge_cardinal_enu(verts, 1) == ("E", 90.0)
    assert frontage_edge_cardinal_enu(verts, 2) == ("N", 0.0)
    assert frontage_edge_cardinal_enu(verts, 3) == ("W", 270.0)


def test_detect_constraint_conflicts():
    c = ExtractedClientConstraints(
        target_bedroom_count=5,
        target_bathroom_count=2,
        specialized_spaces=["pooja_room", "open_kitchen"],
        spatial_adjacencies=[
            SpatialAdjacencyConstraint(room_a="kitchen", room_b="dining", relationship="separated")
        ],
        orientation_preferences=[
            OrientationPreferenceConstraint(space="kitchen", preferred_facing="North-East"),
            OrientationPreferenceConstraint(space="pooja_room", preferred_facing="East"),
        ],
        explicit_exclusions=["no_pooja"],
        raw_notes="5 BHK with 2 bhk guest wing, no pooja, open kitchen",
    )
    conflicts = detect_constraint_conflicts(
        c, built_up_area_sqft=450, floors=1, typology="T1_SINGLE_FAMILY", vastu_strictness="high"
    )
    ids = {cf.conflict_id for cf in conflicts}
    assert "CONF-EXCL-PUJA" in ids
    assert "CONF-OPEN-VS-SEP-KITCHEN" in ids
    assert "CONF-VASTU-KITCHEN" in ids
    assert "CONF-AREA-INFEASIBLE" in ids
    assert "CONF-MULTI-BEDCOUNT" in ids


def test_program_source_and_design_brief_forwarded():
    prog = RoomProgram(
        rooms=[
            RoomSpec(name="Living Room", min_area_pct=20.0, max_area_pct=35.0, vastu_zone=VastuZone.N),
            RoomSpec(name="Master Bedroom", min_area_pct=20.0, max_area_pct=35.0, vastu_zone=VastuZone.SW),
            RoomSpec(name="Kitchen", min_area_pct=12.0, max_area_pct=25.0, vastu_zone=VastuZone.SE),
            RoomSpec(name="Primary Bath", min_area_pct=8.0, max_area_pct=18.0, vastu_zone=VastuZone.W),
        ],
        design_intent="Custom north-lit brief from LLM test.",
        solver_hints=SolverHints(target_utilization=0.95, allow_corridors=True),
    )
    req = FloorPlanRequest(
        plot_width_m=12.0,
        plot_depth_m=14.0,
        required_rooms=["living", "master_bed", "kitchen", "bath_1"],
        room_program=prog,
        program_source="llm",
        ai_metadata={"provider_used": "groq", "model": "test-model"},
        vastu_strictness="high",
    )
    resp = generate_floor_plan(req)
    assert resp.program_source == "llm"
    assert resp.design_brief == "Custom north-lit brief from LLM test."
    assert resp.room_program is not None
    assert resp.ai_metadata.get("provider_used") == "groq"
    assert resp.coordinate_frame == "model_y_down_ir_enu_y_up"


def test_global_metrics_not_hardcoded():
    req = FloorPlanRequest(
        plot_width_m=12.0,
        plot_depth_m=14.0,
        required_rooms=["living", "master_bed", "kitchen", "bath_1", "puja"],
        vastu_strictness="high",
    )
    resp = generate_floor_plan(req)
    assert resp.multi_storey is not None
    gm = resp.multi_storey.global_metrics
    assert gm["plumbing_stack_alignment_avg_pct"] == resp.metrics.plumbing_adjacency_score
    assert gm["vastu_compliance_score"] == resp.metrics.vastu_compliance_pct


def test_client_constraints_compliance_audit_and_exclusions():
    c = ExtractedClientConstraints(
        target_bedroom_count=2,
        target_bathroom_count=2,
        specialized_spaces=["study"],
        explicit_exclusions=["no_pooja"],
        raw_notes="2 BHK 2 bath with study, no pooja",
    )
    req = FloorPlanRequest(
        plot_width_m=12.0,
        plot_depth_m=14.0,
        programme_mode="auto_from_brief",
        extracted_constraints=c,
        vastu_strictness="high",
    )
    resp = generate_floor_plan(req)
    assert resp.constraint_compliance is not None
    assert resp.constraint_compliance["total_checked"] >= 3
    # No puja room should appear because it was explicitly excluded
    for fl in resp.multi_storey.floors:
        for r in fl.rooms:
            assert "puja" not in r.room_id.lower()
            assert "pooja" not in r.room_id.lower()
