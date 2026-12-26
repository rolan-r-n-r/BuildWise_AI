"""Focused tests for pre-solve feasibility_gate and 13-dimension quality_scoring."""

from types import SimpleNamespace

from app.services.floorplan.feasibility_gate import evaluate_pre_solve_feasibility
from app.services.floorplan.quality_scoring import score_blueprint_quality


def test_feasibility_gate_feasible_single_family():
    rep = evaluate_pre_solve_feasibility(
        typology="T1_SINGLE_FAMILY",
        floors=2,
        max_storeys_allowed=3,
        plot_area_sqm=250.0,
        buildable_area_sqm=180.0,
        ground_coverage_ratio=0.60,
        requested_total_area_sqft=2800,
    )
    assert rep.status == "FEASIBLE"
    assert rep.can_generate_as_requested is True
    assert rep.additional_area_needed_per_floor_sqm == 0.0
    assert rep.available_per_floor_sqm == 150.0  # min(180, 250*0.6)


def test_feasibility_gate_tight_above_90_pct_utilization():
    # First discover exact requirement for T1 2F
    base = evaluate_pre_solve_feasibility(
        typology="T1_SINGLE_FAMILY",
        floors=2,
        max_storeys_allowed=3,
        plot_area_sqm=300.0,
        buildable_area_sqm=300.0,
        ground_coverage_ratio=1.0,
    )
    avail = round(base.total_required_per_floor_sqm / 0.95, 2)
    rep = evaluate_pre_solve_feasibility(
        typology="T1_SINGLE_FAMILY",
        floors=2,
        max_storeys_allowed=3,
        plot_area_sqm=avail,
        buildable_area_sqm=avail,
        ground_coverage_ratio=1.0,
    )
    assert rep.status == "TIGHT"
    assert rep.can_generate_as_requested is True


def test_feasibility_gate_rejects_excess_storeys():
    rep = evaluate_pre_solve_feasibility(
        typology="T1_SINGLE_FAMILY",
        floors=5,
        max_storeys_allowed=3,
        plot_area_sqm=300.0,
        buildable_area_sqm=200.0,
        ground_coverage_ratio=0.60,
    )
    assert rep.status == "INFEASIBLE_PROGRAMME"
    assert rep.can_generate_as_requested is False
    assert any(a.option_id == "reduce_storeys" for a in rep.alternatives)


def test_feasibility_gate_infeasible_target_area_t2_suggests_single_unit():
    rep = evaluate_pre_solve_feasibility(
        typology="T2_FAMILY_APARTMENT",
        floors=3,
        max_storeys_allowed=5,
        plot_area_sqm=400.0,
        buildable_area_sqm=300.0,
        ground_coverage_ratio=0.60,
        requested_total_area_sqft=1800,
        units_per_floor=2,
    )
    assert rep.status == "INFEASIBLE_TARGET_AREA"
    assert rep.can_generate_as_requested is False
    assert rep.additional_area_needed_per_floor_sqm > 0
    ids = {a.option_id for a in rep.alternatives}
    assert "increase_target_area" in ids
    assert "single_unit_per_floor" in ids
    assert "fewer_storeys" in ids


def test_feasibility_gate_conflict_blocks_generation():
    rep = evaluate_pre_solve_feasibility(
        typology="T1_SINGLE_FAMILY",
        floors=2,
        max_storeys_allowed=3,
        plot_area_sqm=300.0,
        buildable_area_sqm=200.0,
        ground_coverage_ratio=0.60,
        conflict_count=2,
    )
    assert rep.status == "CONFLICT"
    assert rep.can_generate_as_requested is False
    assert any("2 contradictory" in c for c in rep.responsible_constraints)


def test_feasibility_gate_envelope_override_raises_requirement():
    base = evaluate_pre_solve_feasibility(
        typology="T1_SINGLE_FAMILY",
        floors=2,
        max_storeys_allowed=3,
        plot_area_sqm=120.0,
        buildable_area_sqm=100.0,
        ground_coverage_ratio=0.80,
    )
    rep = evaluate_pre_solve_feasibility(
        typology="T1_SINGLE_FAMILY",
        floors=2,
        max_storeys_allowed=3,
        plot_area_sqm=120.0,
        buildable_area_sqm=100.0,
        ground_coverage_ratio=0.80,
        program_needed_per_floor_override=base.total_required_per_floor_sqm + 40.0,
    )
    assert rep.status == "INFEASIBLE_PROGRAMME"
    assert rep.total_required_per_floor_sqm == round(base.total_required_per_floor_sqm + 40.0, 2)


def _sample_floor():
    room = SimpleNamespace(
        room_id="master_bed_F0",
        zone_category="private",
        aspect_ratio=1.3,
        requires_exterior_wall=True,
        furniture=[SimpleNamespace(is_satisfied=True)],
    )
    win = SimpleNamespace(room_id="master_bed_F0")
    return SimpleNamespace(rooms=[room], windows=[win])


def test_quality_scoring_emits_all_13_dimensions_and_passes_when_certified():
    sc = score_blueprint_quality(
        floors=[_sample_floor()],
        constraint_compliance={"compliance_pct": 100.0, "all_mandatory_satisfied": True, "satisfied_count": 3, "total_checked": 3, "unmet_mandatory_count": 0},
        area_reconciliation={"ground_coverage_actual_pct": 52.0, "ground_coverage_limit_pct": 60.0},
        geometry_integrity={"room_overlaps": 0, "doors_checked": 4, "doors_hosted_valid": 4, "windows_checked": 2, "windows_hosted_valid": 2, "stairs_checked": 1, "stairs_compliant": 1},
        derived_metrics={"plumbing_adjacency_score": 90.0, "circulation_efficiency_pct": 85.0},
        site_plan=SimpleNamespace(certificate=SimpleNamespace(footprint_contained_in_buildable=True)),
        gate_status="PASS",
        plan_verdict="CERTIFIED",
    )
    assert len(sc.dimensions) == 13
    assert sc.statutory_hard_pass is True
    assert sc.composite_advisory_score is not None and sc.composite_advisory_score >= 90.0


def test_quality_scoring_high_composite_never_overrides_hard_fail():
    sc = score_blueprint_quality(
        floors=[_sample_floor()],
        constraint_compliance={"compliance_pct": 100.0, "all_mandatory_satisfied": True},
        area_reconciliation={"ground_coverage_actual_pct": 50.0, "ground_coverage_limit_pct": 60.0},
        geometry_integrity={"room_overlaps": 1, "doors_checked": 4, "doors_hosted_valid": 4, "windows_checked": 2, "windows_hosted_valid": 2, "stairs_checked": 1, "stairs_compliant": 1},
        derived_metrics={"plumbing_adjacency_score": 95.0, "circulation_efficiency_pct": 92.0},
        site_plan=SimpleNamespace(certificate=SimpleNamespace(footprint_contained_in_buildable=True)),
        gate_status="FAIL",
        plan_verdict="NOT-CERTIFIED-FAIL-STAMP",
    )
    assert sc.composite_advisory_score is not None and sc.composite_advisory_score > 75.0
    assert sc.statutory_hard_pass is False
    assert sc.dimensions["geometric_consistency"].status == "FAIL"
    assert sc.dimensions["regulatory_compliance"].status == "FAIL"


def test_quality_scoring_marks_missing_metrics_na():
    sc = score_blueprint_quality(floors=[SimpleNamespace(rooms=[], windows=[])])
    assert len(sc.dimensions) == 13
    assert sc.dimensions["client_requirements"].status == "N/A"
    assert sc.dimensions["adjacency_quality"].status == "N/A"
    assert sc.dimensions["circulation"].status == "N/A"
    assert sc.dimensions["daylight"].status == "N/A"
    assert sc.statutory_hard_pass is False
