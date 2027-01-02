"""Comprehensive lifecycle & loop-prevention tests for verified issue remediation."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from app.schemas.floorplan import FloorPlanRequest
from app.schemas.remediation import (
    AttemptedActionRecord,
    BaselineFacts,
    RecommendationExecuteIn,
    RemediationIn,
)
from app.services.floorplan import remediation as rem_mod


def _t2_req(**overrides) -> FloorPlanRequest:
    base = dict(
        plot_width_m=12.0,
        plot_depth_m=18.0,
        building_typology="T2_FAMILY_APARTMENT",
        floors=2,
        built_up_area_sqft=2000.0,
        ground_coverage_ratio=0.60,
        vastu_strictness="high",
        units_per_floor=2,
        ai_provider="mock",
        bypass_cache=True,
    )
    base.update(overrides)
    return FloorPlanRequest(**base)


def _fake_plan(
    *,
    floors: int = 2,
    plate_area: float = 129.6,
    total_built: float = 259.2,
    warnings: list[str] | None = None,
    failures: list[str] | None = None,
    area_status: str = "MATCHED",
    variance_pct: float = 0.0,
    verdict: str = "CERTIFIED",
    status: str = "optimal",
    req_per_floor: float = 92.9,
    prog_need: float = 123.2,
    buildable_area: float = 140.0,
):
    dump = {
        "status": status,
        "generation_id": f"gen_{floors}f_{len(failures or [])}",
        "warnings": list(warnings or []),
        "multi_storey": {
            "total_storeys": floors,
            "floors": [{"envelope": {"area_sqm": plate_area}, "rooms": []}],
        },
        "site_plan": {
            "footprint": {"area_sqm": plate_area},
            "buildable_area_sqm": buildable_area,
        },
        "mathematical_certificate": {
            "is_valid": verdict != "NOT-CERTIFIED-FAIL-STAMP",
            "certificate_id": "cert_test",
            "failures": list(failures or []),
        },
        "qa": {"validation_gate_status": "PASS" if verdict == "CERTIFIED" else "FAIL"},
        "area_reconciliation": {
            "status": area_status,
            "requested_total_area_sqm": 185.8,
            "requested_per_floor_sqm": req_per_floor,
            "generated_total_built_up_sqm": total_built,
            "ground_footprint_sqm": plate_area,
            "buildable_area_sqm": buildable_area,
            "program_needed_per_floor_sqm": prog_need,
            "variance_pct": variance_pct,
        },
        "plan_verdict": verdict,
    }
    return SimpleNamespace(
        multi_storey=dump["multi_storey"],
        status=status,
        model_dump=lambda mode="json": dump,
    )


def test_1_action_resolves_targeted_issue(monkeypatch):
    req = _t2_req(floors=2)
    monkeypatch.setattr(
        rem_mod,
        "solve_with_escalation",
        lambda _r: _fake_plan(floors=2, warnings=[], failures=[], area_status="MATCHED", variance_pct=0.0, verdict="CERTIFIED"),
    )
    receipt = rem_mod.execute_recommendation(
        RecommendationExecuteIn(
            rec_id="rec_1",
            strategy_id="service_row",
            request=req,
            patch={"partition_variant": "service_row", "units_per_floor": 2},
            baseline=BaselineFacts(warning_count=2, failure_count=1, plate_area_m2=129.6),
            target_issue="room_dimensions",
            previous_plan={
                "warnings": ["PROP-HARD: F0 t2_unitA_bath_F0 aspect 1:4.2"],
                "certificate_failures": ["PROP-HARD: F0 t2_unitA_bath_F0 aspect 1:4.2"],
                "area_reconciliation": {"status": "MATCHED", "variance_pct": 0.0, "generated_total_built_up_sqm": 185.8},
                "plan_verdict": "NOT-CERTIFIED-FAIL-STAMP",
            },
        )
    )
    assert receipt.applied is True
    assert receipt.config_changed is True
    assert receipt.progress_made is True
    assert receipt.outcome == "resolved"
    assert receipt.execution_mode == "auto_patch"
    assert len(receipt.comparison_rows) >= 5
    assert receipt.new_issues == []


def test_2_action_produces_partial_improvement(monkeypatch):
    req = _t2_req(floors=2)
    monkeypatch.setattr(
        rem_mod,
        "solve_with_escalation",
        lambda _r: _fake_plan(
            floors=2,
            warnings=["AREA-MISMATCH (OVER_TARGET): +18%"],
            failures=[],
            area_status="OVER_TARGET",
            variance_pct=18.0,
            verdict="ADVISORY",
        ),
    )
    receipt = rem_mod.execute_recommendation(
        RecommendationExecuteIn(
            rec_id="rec_2",
            strategy_id="single_unit",
            request=req,
            patch={"partition_variant": "single_unit", "units_per_floor": 1, "confirm_dwelling_deficit": True},
            baseline=BaselineFacts(warning_count=3, failure_count=2, plate_area_m2=129.6),
            target_issue="area_infeasible",
            previous_plan={
                "warnings": ["AREA-MISMATCH (INFEASIBLE_TARGET): +39.5%"],
                "certificate_failures": ["PROP-HARD: F0 t2_unitA_bath_F0", "AREA-MISMATCH: +39.5%"],
                "area_reconciliation": {"status": "INFEASIBLE_TARGET", "variance_pct": 39.5, "generated_total_built_up_sqm": 259.2},
                "plan_verdict": "NOT-CERTIFIED-FAIL-STAMP",
            },
            confirm_dwelling_deficit=True,
        )
    )
    assert receipt.applied is True
    assert receipt.progress_made is True
    assert receipt.outcome == "partially_resolved"
    assert any("improved" in s for s in receipt.partially_resolved_issues)


def test_3_noop_patch_rejected_without_resolving():
    req = _t2_req(floors=2, ground_coverage_ratio=0.60)
    receipt = rem_mod.execute_recommendation(
        RecommendationExecuteIn(
            rec_id="rec_3",
            strategy_id="enlarge_plate",
            request=req,
            patch={"ground_coverage_ratio": 0.60},
            baseline=BaselineFacts(warning_count=1, failure_count=1),
        )
    )
    assert receipt.applied is False
    assert receipt.config_changed is False
    assert receipt.progress_made is False
    assert receipt.outcome == "failed"
    assert "does not change" in (receipt.error or "").lower()


def test_4_action_changes_config_but_worsens_area_reports_unresolved(monkeypatch):
    req = _t2_req(floors=2)
    monkeypatch.setattr(
        rem_mod,
        "solve_with_escalation",
        lambda _r: _fake_plan(
            floors=3,
            total_built=388.8,
            warnings=["AREA-MISMATCH (INFEASIBLE_TARGET): +109.3%", "PROP-HARD: F0 t2_unitA_bath_F0"],
            failures=["PROP-HARD: F0 t2_unitA_bath_F0"],
            area_status="INFEASIBLE_TARGET",
            variance_pct=109.3,
            verdict="NOT-CERTIFIED-FAIL-STAMP",
        ),
    )
    receipt = rem_mod.execute_recommendation(
        RecommendationExecuteIn(
            rec_id="rec_4",
            strategy_id="add_storey",
            request=req,
            patch={"floors": 3},
            baseline=BaselineFacts(warning_count=2, failure_count=1, plate_area_m2=129.6),
            previous_plan={
                "warnings": ["AREA-MISMATCH (INFEASIBLE_TARGET): +39.5%", "PROP-HARD: F0 t2_unitA_bath_F0"],
                "certificate_failures": ["PROP-HARD: F0 t2_unitA_bath_F0"],
                # Note: omit program_needed_per_floor_sqm to test post-execution verifier directly.
                "area_reconciliation": {"status": "OVER_TARGET", "variance_pct": 39.5, "generated_total_built_up_sqm": 259.2},
                "plan_verdict": "NOT-CERTIFIED-FAIL-STAMP",
            },
        )
    )
    assert receipt.applied is True
    assert receipt.config_changed is True
    assert receipt.progress_made is False
    assert receipt.outcome == "unresolved"
    assert receipt.ineffective_reason and "worsened" in receipt.ineffective_reason.lower()


def test_5_new_issues_distinguished_from_unresolved(monkeypatch):
    req = _t2_req(floors=2)
    monkeypatch.setattr(
        rem_mod,
        "solve_with_escalation",
        lambda _r: _fake_plan(
            floors=2,
            warnings=["PROP-HARD: F0 t2_unitA_bath_F0", "ROOM-OVERLAP: F0 living_F0 overlaps dining_F0"],
            failures=["PROP-HARD: F0 t2_unitA_bath_F0", "ROOM-OVERLAP: F0 living_F0"],
            verdict="NOT-CERTIFIED-FAIL-STAMP",
        ),
    )
    receipt = rem_mod.execute_recommendation(
        RecommendationExecuteIn(
            rec_id="rec_5",
            strategy_id="service_row",
            request=req,
            patch={"partition_variant": "service_row", "units_per_floor": 2},
            baseline=BaselineFacts(warning_count=1, failure_count=1),
            previous_plan={
                "warnings": ["PROP-HARD: F0 t2_unitA_bath_F0"],
                "certificate_failures": ["PROP-HARD: F0 t2_unitA_bath_F0"],
                "plan_verdict": "NOT-CERTIFIED-FAIL-STAMP",
            },
        )
    )
    assert receipt.outcome == "unresolved"
    assert receipt.progress_made is False
    assert any("ROOM-OVERLAP" in x for x in receipt.new_issues)
    assert any("unita bath" in x.lower() for x in receipt.unresolved_issues)


def test_6_preconditions_block_add_storey_and_enlarge_plate_on_area_conflict():
    req = _t2_req(floors=2, built_up_area_sqft=2000.0, ground_coverage_ratio=0.60)
    out = rem_mod.build_options(
        RemediationIn(
            request=req,
            warnings=["PROGRAMME-SQUEEZE: plate short", "AREA-MISMATCH (INFEASIBLE_TARGET): +39.5%"],
            plan_verdict="NOT-CERTIFIED-FAIL-STAMP",
            baseline=BaselineFacts(warning_count=2, failure_count=1, plate_area_m2=129.6),
            area_reconciliation={
                "status": "INFEASIBLE_TARGET",
                "requested_total_area_sqm": 185.8,
                "requested_per_floor_sqm": 92.9,
                "program_needed_per_floor_sqm": 123.2,
                "generated_total_built_up_sqm": 259.2,
                "ground_footprint_sqm": 129.6,
                "buildable_area_sqm": 150.0,
                "variance_pct": 39.5,
            },
        )
    )
    by_id = {o.id: o for o in out.options}
    assert by_id["add_storey"].available is False
    assert "61.9" in by_id["add_storey"].description
    assert "123.2" in by_id["add_storey"].description
    assert by_id["enlarge_plate"].available is False
    assert "39.5" in by_id["enlarge_plate"].description
    assert by_id["single_unit"].execution_mode == "assisted_input"
    assert by_id["single_unit"].requires_user_confirmation is True

    # Setback-capped footprint also blocks enlarge_plate.
    capped_out = rem_mod.build_options(
        RemediationIn(
            request=req,
            warnings=["PROGRAMME-SQUEEZE: plate short"],
            baseline=BaselineFacts(warning_count=1, failure_count=1, plate_area_m2=139.5),
            area_reconciliation={
                "status": "UNDER_TARGET",
                "ground_footprint_sqm": 139.5,
                "buildable_area_sqm": 140.0,
                "variance_pct": -15.0,
            },
        )
    )
    capped_by_id = {o.id: o for o in capped_out.options}
    assert capped_by_id["enlarge_plate"].available is False
    assert "setback" in (capped_by_id["enlarge_plate"].constraint_reason or "").lower()

    # Direct execute_recommendation call also enforces the area-conflict guard.
    direct = rem_mod.execute_recommendation(
        RecommendationExecuteIn(
            rec_id="rec_block_add",
            strategy_id="add_storey",
            request=req,
            patch={"floors": 3},
            previous_plan={
                "area_reconciliation": {
                    "status": "INFEASIBLE_TARGET",
                    "requested_total_area_sqm": 185.8,
                    "requested_per_floor_sqm": 92.9,
                    "program_needed_per_floor_sqm": 123.2,
                }
            },
        )
    )
    assert direct.applied is False
    assert direct.status == "FAILED"


def test_7_repeated_ineffective_action_is_blocked():
    req = _t2_req(floors=2)
    cur_sig = rem_mod.config_signature(req)
    patch = {"partition_variant": "service_row", "units_per_floor": 2}
    history = [
        AttemptedActionRecord(
            strategy_id="service_row",
            patch=patch,
            patch_sig=rem_mod.patch_signature(patch),
            config_signature_before=cur_sig,
            outcome="unresolved",
            progress_made=False,
        )
    ]
    out = rem_mod.build_options(
        RemediationIn(
            request=req,
            warnings=["PROP-HARD: F0 t2_unitA_bath_F0"],
            baseline=BaselineFacts(warning_count=1, failure_count=1),
            attempted_actions=history,
        )
    )
    by_id = {o.id: o for o in out.options}
    assert by_id["service_row"].available is False
    assert by_id["service_row"].blocked_by_history is True

    exec_res = rem_mod.execute_recommendation(
        RecommendationExecuteIn(
            rec_id="rec_repeat",
            strategy_id="service_row",
            request=req,
            patch=patch,
            attempted_actions=history,
        )
    )
    assert exec_res.applied is False
    assert exec_res.outcome == "failed"


def test_8_circular_remediation_cycle_detected():
    req_a = _t2_req(floors=2, partition_variant=None, units_per_floor=2)
    req_b = _t2_req(floors=2, partition_variant="service_row", units_per_floor=2)
    sig_a = rem_mod.config_signature(req_a)
    sig_b = rem_mod.config_signature(req_b)
    # History visited A -> B; attempting to go back to A is a cycle.
    history = [
        AttemptedActionRecord(
            strategy_id="service_row",
            patch={"partition_variant": "service_row", "units_per_floor": 2},
            config_signature_before=sig_a,
            config_signature_after=sig_b,
            outcome="unresolved",
            progress_made=False,
        )
    ]
    # Trying to apply `add_storey` backwards from B (e.g. floors=3->2) triggers cycle check.
    req_3f = _t2_req(floors=3)
    req_2f = _t2_req(floors=2)
    hist_cycle = [
        AttemptedActionRecord(
            strategy_id="add_storey",
            patch={"floors": 3},
            config_signature_before=rem_mod.config_signature(req_2f),
            config_signature_after=rem_mod.config_signature(req_3f),
            outcome="unresolved",
            progress_made=False,
        )
    ]
    reason, is_hist, is_cycle = rem_mod._check_history_guard(
        "reduce_storeys",
        {"floors": 2},
        req_3f,
        hist_cycle,
    )
    assert reason is not None
    assert is_hist is False
    assert is_cycle is True
    assert history[0].config_signature_before == sig_a


def test_9_different_floor_suffix_ids_still_match_same_unresolved_issue(monkeypatch):
    req = _t2_req(floors=2)
    monkeypatch.setattr(
        rem_mod,
        "solve_with_escalation",
        lambda _r: _fake_plan(
            floors=2,
            warnings=["PROP-HARD: F1 t2_unitA_bath_F1 aspect 1:4.2"],
            failures=["PROP-HARD: F1 t2_unitA_bath_F1 aspect 1:4.2"],
            verdict="NOT-CERTIFIED-FAIL-STAMP",
        ),
    )
    receipt = rem_mod.execute_recommendation(
        RecommendationExecuteIn(
            rec_id="rec_9",
            strategy_id="service_row",
            request=req,
            patch={"partition_variant": "service_row", "units_per_floor": 2},
            previous_plan={
                "warnings": ["PROP-HARD: F0 t2_unitA_bath_F0 aspect 1:4.2"],
                "certificate_failures": ["PROP-HARD: F0 t2_unitA_bath_F0 aspect 1:4.2"],
                "plan_verdict": "NOT-CERTIFIED-FAIL-STAMP",
            },
        )
    )
    assert receipt.outcome == "unresolved"
    assert receipt.resolved_issues == []
    assert any("unita bath" in x.lower() for x in receipt.unresolved_issues)


def test_10_changing_requirements_allows_legitimate_retry(monkeypatch):
    old_req = _t2_req(floors=2, built_up_area_sqft=2000.0)
    new_req = _t2_req(floors=2, built_up_area_sqft=2800.0)
    patch = {"partition_variant": "service_row", "units_per_floor": 2}
    history = [
        AttemptedActionRecord(
            strategy_id="service_row",
            patch=patch,
            patch_sig=rem_mod.patch_signature(patch),
            config_signature_before=rem_mod.config_signature(old_req),
            outcome="unresolved",
            progress_made=False,
        )
    ]
    monkeypatch.setattr(
        rem_mod,
        "solve_with_escalation",
        lambda _r: _fake_plan(floors=2, warnings=[], failures=[], area_status="MATCHED", verdict="CERTIFIED"),
    )
    receipt = rem_mod.execute_recommendation(
        RecommendationExecuteIn(
            rec_id="rec_10",
            strategy_id="service_row",
            request=new_req,
            patch=patch,
            attempted_actions=history,
            previous_plan={"warnings": ["PROP-HARD: F0 t2_unitA_bath_F0"], "certificate_failures": ["PROP-HARD: F0 t2_unitA_bath_F0"]},
        )
    )
    assert receipt.applied is True
    assert receipt.outcome == "resolved"


def test_11_solver_exception_rolls_back_safely(monkeypatch):
    req = _t2_req(floors=2)

    def _boom(_r):
        raise RuntimeError("mid-solve failure")

    monkeypatch.setattr(rem_mod, "solve_with_escalation", _boom)
    receipt = rem_mod.execute_recommendation(
        RecommendationExecuteIn(
            rec_id="rec_11",
            strategy_id="service_row",
            request=req,
            patch={"partition_variant": "service_row", "units_per_floor": 2},
        )
    )
    assert receipt.applied is False
    assert receipt.status == "ROLLED_BACK"
    assert receipt.outcome == "failed"
    assert receipt.floor_plan is None


def test_12_concurrent_executions_return_isolated_receipts(monkeypatch):
    req = _t2_req(floors=2)
    monkeypatch.setattr(
        rem_mod,
        "solve_with_escalation",
        lambda _r: _fake_plan(floors=2, warnings=[], failures=[], verdict="CERTIFIED"),
    )

    def _run(i: int):
        return rem_mod.execute_recommendation(
            RecommendationExecuteIn(
                rec_id=f"rec_conc_{i}",
                strategy_id="service_row",
                request=req,
                patch={"partition_variant": "service_row", "units_per_floor": 2},
            )
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        r1, r2 = list(pool.map(_run, [1, 2]))
    assert r1.execution_id != r2.execution_id
    assert r1.applied is True and r2.applied is True


def test_13_dwelling_and_storey_changes_require_confirmation_and_mark_superseded(monkeypatch):
    req = _t2_req(floors=2, units_per_floor=2)
    # Without confirm_dwelling_deficit, single_unit is rejected.
    blocked = rem_mod.execute_recommendation(
        RecommendationExecuteIn(
            rec_id="rec_13_block",
            strategy_id="single_unit",
            request=req,
            patch={"partition_variant": "single_unit", "units_per_floor": 1},
            confirm_dwelling_deficit=False,
        )
    )
    assert blocked.applied is False
    assert blocked.status == "FAILED"

    monkeypatch.setattr(
        rem_mod,
        "solve_with_escalation",
        lambda _r: _fake_plan(floors=2, warnings=[], failures=[], area_status="MATCHED", verdict="ADVISORY"),
    )
    ok = rem_mod.execute_recommendation(
        RecommendationExecuteIn(
            rec_id="rec_13_ok",
            strategy_id="single_unit",
            request=req,
            patch={"partition_variant": "single_unit", "units_per_floor": 1, "confirm_dwelling_deficit": True},
            confirm_dwelling_deficit=True,
            previous_plan={
                "warnings": ["PROP-HARD: F0 t2_unitB_bath_F0 aspect 1:4.2"],
                "certificate_failures": ["PROP-HARD: F0 t2_unitB_bath_F0 aspect 1:4.2"],
                "area_reconciliation": {"status": "MATCHED", "variance_pct": 0.0},
            },
        )
    )
    assert ok.execution_mode == "assisted_input"
    assert ok.applied is True
    assert any("superseded" in s.lower() for s in ok.superseded_issues)
    assert ok.resolved_issues == []

    # add_storey is also categorized as assisted_input requiring user confirmation.
    out = rem_mod.build_options(
        RemediationIn(
            request=_t2_req(floors=2, built_up_area_sqft=4000.0),
            warnings=[],
            baseline=BaselineFacts(),
        )
    )
    add_opt = next(o for o in out.options if o.id == "add_storey")
    assert add_opt.execution_mode == "assisted_input"
    assert add_opt.requires_user_confirmation is True


def test_14_real_t2_service_row_produces_verified_certified_receipt():
    req = FloorPlanRequest(
        plot_width_m=12.0,
        plot_depth_m=18.0,
        building_typology="residential_multi",
        floors=4,
        ground_coverage_ratio=0.60,
        vastu_strictness="high",
        seed="remediation-verified-14",
        ai_provider="mock",
        bypass_cache=True,
    )
    receipt = rem_mod.execute_recommendation(
        RecommendationExecuteIn(
            rec_id="rec_14_real",
            strategy_id="service_row",
            request=req,
            patch={"partition_variant": "service_row", "units_per_floor": 2},
            baseline=BaselineFacts(warning_count=5, failure_count=2),
        )
    )
    assert receipt.applied is True
    assert receipt.config_changed is True
    assert receipt.after_summary["failure_count"] == 0
    assert receipt.floor_plan is not None


def test_15_config_signature_distinguishes_vastu_entrance_and_frontage():
    from app.schemas.site_design_context import SiteDesignContext

    base = _t2_req(vastu_strictness="high", top_vastu_entrances=["N"], quality_grade="standard")
    diff_vastu = _t2_req(vastu_strictness="low", top_vastu_entrances=["N"], quality_grade="standard")
    diff_entry = _t2_req(vastu_strictness="high", top_vastu_entrances=["E"], quality_grade="standard")
    diff_frontage = _t2_req(
        vastu_strictness="high",
        top_vastu_entrances=["N"],
        site_design_context=SiteDesignContext(frontage_side="W", frontage_source="user_confirmed"),
    )
    sigs = {
        rem_mod.config_signature(base),
        rem_mod.config_signature(diff_vastu),
        rem_mod.config_signature(diff_entry),
        rem_mod.config_signature(diff_frontage),
    }
    assert len(sigs) == 4


def test_16_audit_trail_persists_assisted_input_execution_mode(monkeypatch, tmp_path):
    from app.db.database import get_connection, init_db
    from app.db.project_repository import BlueprintVersionRepository, ProjectRepository
    from app.schemas.project import ProjectCreate

    db_file = str(tmp_path / "audit_mode.db")
    init_db(db_file)
    with get_connection(db_file) as conn:
        conn.execute(
            'INSERT INTO "user" (id, name, email, emailVerified, createdAt, updatedAt) VALUES (?, ?, ?, 1, ?, ?)',
            ("user_audit", "Audit User", "audit@example.com", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z"),
        )
        conn.commit()
    proj = ProjectRepository.create(
        ProjectCreate(name="Audit Mode Test", latitude=12.9, longitude=77.6),
        user_id="user_audit",
        db_path=db_file,
    )
    monkeypatch.setattr(
        rem_mod,
        "solve_with_escalation",
        lambda _r: _fake_plan(floors=3, warnings=[], failures=[], verdict="CERTIFIED"),
    )
    req = _t2_req(floors=2, built_up_area_sqft=4000.0)
    receipt = rem_mod.execute_recommendation(
        RecommendationExecuteIn(
            rec_id="rec_16_audit",
            strategy_id="add_storey",
            request=req,
            patch={"floors": 3},
            project_id=proj.id,
        ),
        user_id="user_audit",
        db_path=db_file,
    )
    assert receipt.execution_mode == "assisted_input"
    execs = BlueprintVersionRepository.list_executions(proj.id, user_id="user_audit", db_path=db_file)
    assert len(execs) == 1
    assert execs[0].execution_mode == "assisted_input"
