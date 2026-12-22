"""End-to-end regression suite for the T2 Family Apartment failed generation (Scenarios A-H)."""
import json
from pathlib import Path

import pytest

from app.schemas.blueprint_ai import BlueprintAIAnalysisRequest
from app.schemas.floorplan import FloorPlanRequest, PlotPolygonModel
from app.schemas.remediation import BaselineFacts, RecommendationExecuteIn
from app.schemas.site_design_context import RegulatoryProfile, SiteDesignContext
from app.services.blueprint_ai_advisor import DeterministicWarningAnalyzer
from app.services.floorplan.area_reconciliation import SQM_TO_SQFT, reconcile_areas
from app.services.floorplan.remediation import execute_recommendation
from app.services.floorplan.site_geometry import compute_canonical_site_plan
from app.services.floorplan.strategy_escalation import solve_with_escalation
from app.services.plan_verdict import compute_plan_verdict

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "t2_regression_2000sqft.json"


@pytest.fixture(scope="module")
def t2_fixture():
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def t2_response(t2_fixture):
    req = FloorPlanRequest(**t2_fixture["request"])
    return solve_with_escalation(req)


# --- SCENARIO A: Target area integrity & reconciliation ---
def test_scenario_a_target_area_reconciled_and_mismatch_flagged(t2_response):
    ar = t2_response.area_reconciliation
    assert ar is not None
    assert ar["requested_total_area_sqft"] == 2000.0
    assert ar["floors"] == 4
    assert ar["requested_per_floor_sqft"] == 500.0
    assert ar["sum_matches_total"] is True
    assert ar["no_double_counting"] is True
    assert ar["status"] in ("INFEASIBLE_TARGET", "OVER_TARGET")
    assert ar["within_tolerance"] is False
    assert ar["variance_pct"] > 100.0
    assert len(ar["alternatives"]) >= 2
    assert any("AREA-MISMATCH" in w for w in (t2_response.warnings or []))

    # Plot & coverage math exact (no confusion between plot/buildable/footprint/total)
    assert ar["plot_area_sqm"] == 216.0
    assert ar["coverage_limit_area_sqm"] == 129.6
    assert abs(ar["generated_total_built_up_sqft"] - ar["generated_total_built_up_sqm"] * SQM_TO_SQFT) < 2.0


def test_scenario_a_matched_target_area_passes_without_mismatch():
    req = FloorPlanRequest(
        plot_width_m=12.0,
        plot_depth_m=18.0,
        building_typology="T2_FAMILY_APARTMENT",
        floors=4,
        built_up_area_sqft=5580.0,
        ground_coverage_ratio=0.60,
        vastu_strictness="high",
        units_per_floor=2,
    )
    resp = solve_with_escalation(req)
    ar = resp.area_reconciliation
    assert ar is not None
    assert ar["status"] == "MATCHED"
    assert ar["within_tolerance"] is True
    assert not any("AREA-MISMATCH" in w for w in (resp.warnings or []))


# --- SCENARIO B: Site containment & LAND-09 root-cause fix across ALL frontage edges ---
@pytest.mark.parametrize("edge_idx", [0, 1, 2, 3])
def test_scenario_b_land09_eliminated_on_all_frontage_edges_with_custom_setbacks(edge_idx):
    poly = PlotPolygonModel(
        vertices=[(0.0, 0.0), (12.0, 0.0), (12.0, 18.0), (0.0, 18.0)],
        area_sqm=216.0,
        perimeter_m=60.0,
        bounding_box=(0.0, 0.0, 12.0, 18.0),
        shape_type="rectangle",
        is_regular_rectangle=True,
    )
    reg = RegulatoryProfile(
        profile_id="test_bylaw",
        jurisdiction="Test Municipality",
        far_limit=2.5,
        ground_coverage_limit=0.60,
        front_setback_m=3.5,
        rear_setback_m=1.5,
        side_setback_m=1.2,
    )
    req = FloorPlanRequest(
        plot_width_m=12.0,
        plot_depth_m=18.0,
        building_typology="T2_FAMILY_APARTMENT",
        floors=4,
        built_up_area_sqft=2000.0,
        ground_coverage_ratio=0.60,
        vastu_strictness="high",
        units_per_floor=2,
        plot_polygon=poly,
        site_design_context=SiteDesignContext(frontage_edge_index=edge_idx),
        regulatory_profile=reg,
        required_rooms=["living", "dining", "kitchen", "master_bed", "bed_2", "bath_1", "bath_2"],
    )
    resp = solve_with_escalation(req)
    sp = resp.site_plan
    assert sp is not None
    assert sp.certificate.footprint_contained_in_buildable is True
    assert not any("LAND-09" in w for w in (resp.warnings or []))


def test_scenario_b_invalid_override_still_triggers_not_contained():
    ok, sp, _warns = compute_canonical_site_plan(
        plot_width_m=12.0,
        plot_depth_m=18.0,
        coverage=0.60,
        inscribed_override={"x": 0.1, "y": 0.1, "width": 11.8, "depth": 17.8, "area_sqm": 210.0},
    )
    assert ok is True and sp is not None
    assert sp.certificate.footprint_contained_in_buildable is False


# --- SCENARIO C: Client constraints never 0/0 satisfied when explicit inputs exist ---
def test_scenario_c_explicit_constraints_traced_with_provenance(t2_response):
    cc = t2_response.constraint_compliance
    assert cc is not None
    cc_dict = cc if isinstance(cc, dict) else cc.model_dump()
    assert cc_dict["evaluation_status"] == "EVALUATED"
    assert cc_dict["total_checked"] >= 5
    checks_by_id = {c["constraint_id"]: c for c in cc_dict["checks"]}
    assert checks_by_id["REQ-FORM-FLOORS"]["status"] == "SATISFIED"
    assert checks_by_id["REQ-FORM-FLOORS"]["source"] == "explicit_client_input"
    assert checks_by_id["REQ-FORM-TARGET-AREA"]["status"] in ("CONFLICT", "UNMET")
    assert checks_by_id["REQ-FORM-TARGET-AREA"]["source"] == "explicit_client_input"
    assert checks_by_id["REQ-REG-GROUND-COVERAGE"]["source"] == "regulatory"
    assert "REQ-FORM-ROOM-PROGRAMME" in checks_by_id
    assert cc_dict["all_mandatory_satisfied"] is False


# --- SCENARIO E: Diagnostic intelligence & deduplication ---
def test_scenario_e_diagnostics_deduplicated_and_structured(t2_response):
    ai = DeterministicWarningAnalyzer.analyze_deterministic(
        BlueprintAIAnalysisRequest(
            warnings=list(t2_response.warnings or []),
            plan_verdict=t2_response.plan_verdict,
        )
    )
    # Must NOT repeat "Resolve Toilet / Washroom Issue" 4 times
    titles = [a.action_title for a in ai.prioritized_actions]
    assert len(titles) == len(set(titles)), f"Duplicate action titles found: {titles}"
    toilet_actions = [t for t in titles if "Toilet / Washroom" in t]
    assert len(toilet_actions) <= 2

    # Structured diagnostic fields populated on individual warning details
    all_details = [d for bucket in ai.categorized_warnings.values() for d in bucket]
    assert all(d.diagnostic_id and d.diagnostic_id.startswith("diag_") for d in all_details)
    aspect_details = [d for d in all_details if d.measured_value and d.required_value]
    assert len(aspect_details) >= 1
    assert any(d.room_id and d.floor_index is not None for d in aspect_details)


# --- SCENARIO F: Remediation rollback safety ---
def test_scenario_f_failed_remediation_rolls_back_safely(t2_fixture):
    req = FloorPlanRequest(**t2_fixture["request"])
    # T2 max storeys is 4; requesting 5 must fail without mutating anything
    receipt = execute_recommendation(
        RecommendationExecuteIn(
            rec_id="rec_invalid_t2_5f",
            strategy_id="add_storey",
            request=req,
            patch={"floors": 5},
            baseline=BaselineFacts(warning_count=10, failure_count=1),
        )
    )
    assert receipt.applied is False
    assert receipt.status == "FAILED"
    assert receipt.floor_plan is None


# --- SCENARIO G: Certification consistency & version binding ---
def test_scenario_g_verdict_populated_and_bound_to_geometry_and_input_hashes(t2_response):
    assert t2_response.plan_verdict is not None
    assert t2_response.qa is not None
    qa_verdict = (
        t2_response.qa.get("plan_verdict")
        if isinstance(t2_response.qa, dict)
        else getattr(t2_response.qa, "plan_verdict", None)
    )
    if qa_verdict is not None:
        assert qa_verdict == t2_response.plan_verdict
    # Because mandatory target area constraint failed, plan MUST NOT be CERTIFIED
    assert t2_response.plan_verdict == "NOT-CERTIFIED-FAIL-STAMP"

    binding = t2_response.certification_binding
    assert binding is not None
    assert len(binding["geometry_hash"]) == 20
    assert len(binding["input_hash"]) == 20
    assert binding["verdict_source"] == "plan_verdict.compute_plan_verdict"
    assert binding["plan_verdict"] == t2_response.plan_verdict

    # LAND-09 warning independently forces NOT-CERTIFIED-FAIL-STAMP
    v = compute_plan_verdict({
        "warnings": ["LAND-09 Footprint out of bounds: ground plate outside setback polygon."],
        "mathematical_certificate": {"is_valid": True, "failures": []},
        "qa": {"validation_gate_status": "PASS"},
    })
    assert v == "NOT-CERTIFIED-FAIL-STAMP"


# --- SCENARIO H: Drawing output integrity ---
def test_scenario_h_svg_output_present_for_all_floors(t2_response):
    assert t2_response.multi_storey is not None
    assert len(t2_response.multi_storey.floors) == 4
    for fl in t2_response.multi_storey.floors:
        svg = fl.svg_blueprint_cad or ""
        assert svg.startswith("<svg")
        assert len(svg) > 1000
        assert "GEN" in svg


# --- SCENARIO I: West-entrance S1 mirror, duplex lift/stair dims, quadrant Y, advisor door filter ---
def test_west_entrance_t2_selects_service_row_without_overlap_or_vert_drift():
    from app.services.floorplan.strategy_escalation import clear_cache, solve_with_escalation

    clear_cache()
    req = FloorPlanRequest(
        plot_width_m=12.0,
        plot_depth_m=18.0,
        floors=4,
        building_typology="residential_multi",
        ground_coverage_ratio=0.60,
        vastu_strictness="high",
        built_up_area_sqft=2000,
        required_rooms=[
            "shared_stair", "lift_core", "floor_lobby",
            "unit_living", "unit_kitchen", "unit_bed", "unit_bath",
            "unit_balcony", "unit_utility",
        ],
        programme_mode="manual_rooms",
        include_scheme_alternatives=False,
        top_vastu_entrances=["W", "NW"],
        plot_polygon={
            "vertices": [[0.0, 0.0], [12.0, 0.0], [12.0, 18.0], [0.0, 18.0]],
            "frontage_edge_index": 2,
            "frontage_source": "user_confirmed",
        },
    )
    resp = solve_with_escalation(req)
    assert resp.params_snapshot["strategy_selected"] == "S1"
    s1_entry = next(e for e in resp.multi_storey.strategy_chain if e["id"] == "S1")
    # S1 has zero geometric/certificate failures; the mandatory 2,000 sq ft target
    # constraint honestly keeps both the ladder entry and top-level verdict uncertified.
    assert s1_entry["status"] == "fail"
    assert s1_entry["verdict"] == "NOT-CERTIFIED-FAIL-STAMP"
    assert s1_entry["failures"] == 0
    assert (resp.mathematical_certificate or {}).get("failures") == []
    assert resp.plan_verdict == "NOT-CERTIFIED-FAIL-STAMP"


def test_duplex_wall_graph_preserves_lift_and_unit_stair_sizes_and_north_up_quadrants():
    from app.services.floorplan.floorplan_service import generate_floor_plan

    req = FloorPlanRequest(
        plot_width_m=12.0,
        plot_depth_m=18.0,
        floors=4,
        building_typology="residential_multi",
        ground_coverage_ratio=0.60,
        vastu_strictness="high",
        partition_variant="duplex",
        units_per_floor=4,
        plot_polygon={
            "vertices": [[0.0, 0.0], [12.0, 0.0], [12.0, 18.0], [0.0, 18.0]],
            "frontage_edge_index": 2,
            "frontage_source": "user_confirmed",
        },
    )
    resp = generate_floor_plan(req)
    f0 = resp.multi_storey.floors[0]
    wg_rooms = {cr["room_id"]: cr for cr in (f0.wall_graph or {}).get("rooms", [])}
    assert wg_rooms["core_staircase_primary_F0"]["area_sqm"] > 9.0
    assert wg_rooms["core_lift_passenger_F0"]["area_sqm"] < 4.0
    assert wg_rooms["t2_D1_stair_F0"]["area_sqm"] < 5.0

    living_y = {r.zone: r.y for r in f0.rooms if "living" in r.room_id}
    assert living_y["NW"] < living_y["SW"]
    assert living_y["NE"] < living_y["SE"]


def test_advisor_excludes_door_ids_from_rooms_and_avoids_boilerplate_for_known_codes():
    ai = DeterministicWarningAnalyzer.analyze_deterministic(
        BlueprintAIAnalysisRequest(
            warnings=[
                "CRITICAL: Collision at door_t2_D2_stair_F0_t2_D2_bath_F0 touching bath",
                "FEASIBILITY-INFEASIBLE: Programme cannot fit",
                "AREA-MISMATCH: Target 2,000 sq ft vs Generated 5,580 sq ft",
                "OPENING-DECONFLICT: Adjusted win_1 on W_F0_001",
            ],
            plan_verdict="NOT-CERTIFIED-FAIL-STAMP",
        )
    )
    all_rids = [rid for a in ai.prioritized_actions for rid in a.target_room_ids]
    assert not any(rid.startswith(("door_", "win_", "opening_")) for rid in all_rids)
    by_prefix = {a.action_title.split(":")[0]: a.description for a in ai.prioritized_actions}
    for code in ("FEASIBILITY-INFEASIBLE", "AREA-MISMATCH", "OPENING-DECONFLICT"):
        assert code in by_prefix
        assert "Revise overall building footprint" not in by_prefix[code]


def test_enlarge_plate_remediation_discloses_setback_cap_when_no_growth():
    from app.services.floorplan.floorplan_service import generate_floor_plan
    from app.services.floorplan.remediation import build_options
    from app.schemas.remediation import RemediationIn

    req = FloorPlanRequest(
        plot_width_m=12.0,
        plot_depth_m=18.0,
        floors=4,
        building_typology="residential_multi",
        ground_coverage_ratio=0.60,
        vastu_strictness="high",
        partition_variant="duplex",
        units_per_floor=4,
        plot_polygon={
            "vertices": [[0.0, 0.0], [12.0, 0.0], [12.0, 18.0], [0.0, 18.0]],
            "frontage_edge_index": 2,
            "frontage_source": "user_confirmed",
        },
    )
    rd = generate_floor_plan(req)
    rem = build_options(
        RemediationIn(
            request=req,
            warnings=rd.warnings,
            plan_verdict=rd.plan_verdict,
            baseline=BaselineFacts(
                warning_count=len(rd.warnings),
                failure_count=2,
                relaxation_count=0,
                plate_area_m2=129.6,
            ),
        )
    )
    enlarge = [o for o in rem.options if o.id == "enlarge_plate"]
    assert enlarge
    assert all("capped at 129.6" in o.title for o in enlarge)


# --- SCENARIO J: Single-floor & multi-storey area target capping + LAND-03 rounding parity ---
def test_feasible_single_and_multi_storey_area_targets_are_respected():
    from app.services.floorplan.floorplan_service import generate_floor_plan

    # Single-storey T1 on large plot: feasible target caps plate below coverage ceiling
    req_1f = FloorPlanRequest(
        plot_width_m=20.0,
        plot_depth_m=24.0,
        floors=1,
        building_typology="residential_single",
        ground_coverage_ratio=0.60,
        built_up_area_sqft=1500,  # 139.35 m²/floor (between need ~75 and coverage 288)
        vastu_strictness="medium",
    )
    r_1f = generate_floor_plan(req_1f)
    assert r_1f.multi_storey is not None
    f0_area_1f = r_1f.multi_storey.total_built_up_area_sqm
    assert f0_area_1f <= 139.35 + 2.0, f"1F exceeded requested target: {f0_area_1f}"

    # Multi-storey T1: 2,400 sq ft across 2 floors = 1,200 sq ft (111.5 m²)/floor
    req_2f = FloorPlanRequest(
        plot_width_m=20.0,
        plot_depth_m=24.0,
        floors=2,
        building_typology="residential_single",
        ground_coverage_ratio=0.60,
        built_up_area_sqft=2400,
        vastu_strictness="medium",
    )
    r_2f = generate_floor_plan(req_2f)
    assert r_2f.multi_storey is not None
    per_floor_2f = r_2f.multi_storey.total_built_up_area_sqm / 2.0
    assert per_floor_2f <= 111.5 + 2.0, f"2F per-floor exceeded requested target: {per_floor_2f}"


def test_land03_warning_number_matches_metric_exactly():
    import re
    from app.services.floorplan.floorplan_service import generate_floor_plan

    req = FloorPlanRequest(
        plot_width_m=12.0,
        plot_depth_m=18.0,
        floors=4,
        building_typology="residential_multi",
        ground_coverage_ratio=0.60,
        vastu_strictness="high",
        partition_variant="duplex",
        units_per_floor=4,
        plot_polygon={
            "vertices": [[0.0, 0.0], [12.0, 0.0], [12.0, 18.0], [0.0, 18.0]],
            "frontage_edge_index": 2,
            "frontage_source": "user_confirmed",
        },
    )
    resp = generate_floor_plan(req)
    land03 = next((w for w in (resp.warnings or []) if "LAND-03" in w), None)
    assert land03 is not None
    m = re.search(r"([\d.]+)%", land03)
    assert m is not None
    assert f"{resp.land_economics.circulation_ratio_pct:.1f}" == m.group(1)
