"""Regression suite for multi-storey T2 layout integrity (G+1 -> G+2 -> G+3)."""
from __future__ import annotations

import pytest

from app.schemas.floorplan import FloorPlanRequest
from app.schemas.remediation import BaselineFacts, RecommendationExecuteIn, RemediationIn
from app.services.floorplan.engine import duplex_core_band_feasibility
from app.services.floorplan.floorplan_service import generate_floor_plan
from app.services.floorplan.remediation import build_options, execute_recommendation
from app.services.floorplan.strategy_escalation import clear_cache, solve_with_escalation


def _t2_req(width: float, depth: float, floors: int, **extra) -> FloorPlanRequest:
    base = dict(
        plot_width_m=width,
        plot_depth_m=depth,
        building_typology="T2_FAMILY_APARTMENT",
        floors=floors,
        ground_coverage_ratio=0.60,
        vastu_strictness="high",
        seed="ms-integrity-pin",
        ai_provider="mock",
        bypass_cache=True,
    )
    base.update(extra)
    return FloorPlanRequest(**base)


def test_duplex_core_band_feasibility_matches_real_plate_requirements():
    small = duplex_core_band_feasibility(
        plot_width_m=12.0, plot_depth_m=18.0, ground_coverage_ratio=0.60, floors=4
    )
    assert small["feasible"] is False
    assert small["min_width_m"] == 12.8
    assert small["min_depth_m"] == 17.72
    assert "12.80 x 17.72 m" in small["reason"]

    odd = duplex_core_band_feasibility(
        plot_width_m=18.0, plot_depth_m=24.0, ground_coverage_ratio=0.60, floors=3
    )
    assert odd["feasible"] is False
    assert "even number of storeys" in odd["reason"]

    mid = duplex_core_band_feasibility(
        plot_width_m=16.0, plot_depth_m=22.0, ground_coverage_ratio=0.60, floors=4
    )
    assert mid["feasible"] is False

    large = duplex_core_band_feasibility(
        plot_width_m=18.0, plot_depth_m=24.0, ground_coverage_ratio=0.60, floors=4
    )
    assert large["feasible"] is True


@pytest.mark.parametrize("floors", [2, 3, 4, 2])
def test_12x18_storey_transitions_preserve_layout_and_certification(floors):
    clear_cache()
    resp = solve_with_escalation(_t2_req(12.0, 18.0, floors))
    ms = resp.multi_storey
    assert ms is not None and ms.total_storeys == floors
    assert resp.plan_verdict == "CERTIFIED"
    assert (resp.mathematical_certificate or {}).get("is_valid") is True
    assert ms.strategy_selected == "S1"

    # Dwellings must scale strictly as 2 units/floor (never 4-unit compact fallback).
    for fl in ms.floors:
        units = sorted({r.unit_id for r in fl.rooms if r.unit_id})
        assert units == ["Unit_A", "Unit_B"]
        for r in fl.rooms:
            if r.space_type_id == "unit_living":
                assert r.area_sqm >= 16.0, f"{r.room_id} area {r.area_sqm} < 16"
            if r.space_type_id == "unit_kitchen":
                assert r.area_sqm >= 6.0, f"{r.room_id} area {r.area_sqm} < 6"
            if r.space_type_id == "unit_bath":
                assert min(r.width_m, r.depth_m) >= 1.20, f"{r.room_id} width {r.width_m}x{r.depth_m}"

    # Stair core must stay aligned identically on every floor (no duplicates/drift).
    stair_boxes = [
        (r.x, r.y, r.width_m, r.depth_m)
        for fl in ms.floors
        for r in fl.rooms
        if r.room_id.startswith("core_staircase_primary_")
    ]
    assert len(stair_boxes) == floors
    assert len(set(stair_boxes)) == 1


def test_12x18_4f_with_2000sqft_skips_s2_compact_fallback_automatically():
    clear_cache()
    resp = solve_with_escalation(_t2_req(12.0, 18.0, 4, built_up_area_sqft=2000.0))
    ms = resp.multi_storey
    assert ms is not None
    s2 = next(entry for entry in ms.strategy_chain if entry["id"] == "S2")
    assert s2["status"] == "skipped"
    assert "12.80 x 17.72 m" in s2["skip_reason"]
    assert ms.strategy_selected == "S1"
    # Zero geometric/dimensional validation errors on the selected 2-unit layout.
    dv_sum = (resp.design_validation or {}).get("summary", {})
    assert dv_sum.get("errors", 0) == 0


def test_s1_service_row_no_longer_overlaps_core_and_lobby_on_tight_plates():
    for width, depth, cov in [(12.0, 16.0, 0.60), (12.0, 18.0, 0.50)]:
        resp = generate_floor_plan(_t2_req(width, depth, 4, ground_coverage_ratio=cov, partition_variant="service_row"))
        assert resp.status != "failed", f"{width}x{depth} cov={cov}: {resp.warnings}"
        assert resp.multi_storey is not None
        assert not any("GEN-FAIL" in w or ("overlap" in w.lower() and "lobby_spine" in w.lower()) for w in resp.warnings)


def test_explicit_compact_duplex_no_longer_overlaps_core_and_kitchen():
    for width, depth, cov in [(14.0, 20.0, 0.60), (12.0, 18.0, 0.55)]:
        resp = generate_floor_plan(
            _t2_req(width, depth, 4, ground_coverage_ratio=cov, partition_variant="duplex", units_per_floor=4)
        )
        # Compact duplex on undersized plates still honestly fails certification,
        # but must not crash with a GEN-FAIL core/kitchen/stair overlap error.
        assert resp.multi_storey is not None, f"{width}x{depth} cov={cov}: {resp.warnings}"
        assert resp.plan_verdict == "NOT-CERTIFIED-FAIL-STAMP"
        assert not any("GEN-FAIL" in w or ("overlap" in w.lower() and ("kitchen" in w.lower() or "stair" in w.lower())) for w in resp.warnings)


def test_remediation_blocks_infeasible_duplex_on_12x18_4f():
    req = _t2_req(12.0, 18.0, 4)
    opts = build_options(
        RemediationIn(
            request=req,
            warnings=["PROP-HARD: F0 t2_unitA_bath_F0"],
            baseline=BaselineFacts(warning_count=1, failure_count=1),
        )
    )
    duplex_opt = next(o for o in opts.options if o.id == "duplex")
    assert duplex_opt.available is False
    assert duplex_opt.patch == {}
    assert "12.80 x 17.72 m" in (duplex_opt.constraint_reason or "")

    receipt = execute_recommendation(
        RecommendationExecuteIn(
            rec_id="rec_block_dup",
            strategy_id="duplex",
            request=req,
            patch={"partition_variant": "duplex", "units_per_floor": 4},
        )
    )
    assert receipt.applied is False
    assert receipt.status == "FAILED"
    assert "12.80 x 17.72 m" in (receipt.error or "")
