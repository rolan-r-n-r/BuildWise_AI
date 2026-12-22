"""Phase 5 tests: actionable recommendation execution, caps, rotation bbox recompute, numeric allow-list, advisory IDs."""
from app.ai.floorplan_advisor import strip_unlisted_numbers
from app.db.database import get_connection, init_db
from app.db.project_repository import BlueprintVersionRepository, ProjectRepository
from app.schemas.floorplan import FloorPlanRequest, PlotPolygonModel, max_storeys_for_typology
from app.schemas.project import ProjectCreate
from app.schemas.remediation import AdvisoryIn, AdvisoryOption, BaselineFacts, RecommendationExecuteIn, RemediationIn
from app.services.blueprint_ai_advisor import DeterministicWarningAnalyzer
from app.schemas.blueprint_ai import BlueprintAIAnalysisRequest
from app.services.floorplan.remediation import _apply_patch, _rotate_polygon, build_options, execute_recommendation


def test_ai008_add_storey_respects_typology_cap():
    assert max_storeys_for_typology("T1_SINGLE_FAMILY") == 3
    assert max_storeys_for_typology("T2_FAMILY_APARTMENT") == 4
    assert max_storeys_for_typology("T4_WAREHOUSE") == 2

    req_at_cap = FloorPlanRequest(
        plot_width_m=12.0,
        plot_depth_m=14.0,
        building_typology="T1_SINGLE_FAMILY",
        floors=3,
        required_rooms=["living", "kitchen", "master_bed", "bath_1"],
    )
    out = build_options(RemediationIn(request=req_at_cap, warnings=["PLATE-SHORT: tight"]), budget_seconds=5.0)
    add_opt = next((o for o in out.options if o.id == "add_storey"), None)
    assert add_opt is not None
    assert add_opt.available is False
    assert add_opt.execution_mode == "manual_review"
    assert add_opt.rec_id is not None
    assert "3" in (add_opt.constraint_reason or "")

    receipt = execute_recommendation(
        RecommendationExecuteIn(
            rec_id="rec_test_cap",
            strategy_id="add_storey",
            request=req_at_cap,
            patch={"floors": 4},
        )
    )
    assert receipt.applied is False
    assert receipt.status == "FAILED"


def test_ai009_reduce_programme_guards_typology_and_min_rooms():
    req_t2 = FloorPlanRequest(
        plot_width_m=16.0,
        plot_depth_m=20.0,
        building_typology="T2_FAMILY_APARTMENT",
        floors=2,
        required_rooms=["living", "kitchen", "master_bed", "study", "bath_1"],
    )
    out = build_options(
        RemediationIn(
            request=req_t2,
            warnings=["ROOM-MIN: study_F0 is below minimum"],
            placed_rooms=["living", "kitchen", "master_bed", "study", "bath_1"],
        ),
        budget_seconds=5.0,
    )
    red_opt = next((o for o in out.options if o.id == "reduce_programme"), None)
    assert red_opt is not None
    assert red_opt.available is False
    assert red_opt.execution_mode == "manual_review"

    receipt = execute_recommendation(
        RecommendationExecuteIn(
            rec_id="rec_test_t2_red",
            strategy_id="reduce_programme",
            request=req_t2,
            patch={"required_rooms": ["living", "kitchen", "master_bed"]},
        )
    )
    assert receipt.applied is False
    assert receipt.status == "FAILED"

    req_t1_small = FloorPlanRequest(
        plot_width_m=10.0,
        plot_depth_m=12.0,
        building_typology="T1_SINGLE_FAMILY",
        floors=1,
        required_rooms=["living", "kitchen", "study"],
    )
    receipt_small = execute_recommendation(
        RecommendationExecuteIn(
            rec_id="rec_test_small_red",
            strategy_id="reduce_programme",
            request=req_t1_small,
            patch={"required_rooms": ["living", "kitchen"]},
        )
    )
    assert receipt_small.applied is False
    assert receipt_small.status == "FAILED"


def test_ai010_rotation_recomputes_polygon_metrics_and_dimensions():
    verts = [(0.0, 0.0), (10.0, 0.0), (10.0, 20.0), (0.0, 20.0)]
    req = FloorPlanRequest(
        plot_width_m=10.0,
        plot_depth_m=20.0,
        required_rooms=["living", "kitchen", "master_bed", "bath_1"],
        plot_polygon=PlotPolygonModel(
            vertices=verts,
            shape_type="rectangle",
            area_sqm=200.0,
            perimeter_m=60.0,
            bounding_box=(0.0, 0.0, 10.0, 20.0),
        ),
    )
    rotated = _rotate_polygon(verts, 90.0)
    patched = _apply_patch(req, {"plot_polygon": rotated})
    assert patched.plot_width_m == 20.0
    assert patched.plot_depth_m == 10.0
    assert patched.plot_polygon is not None
    assert abs(patched.plot_polygon.area_sqm - 200.0) < 0.2
    assert abs(patched.plot_polygon.perimeter_m - 60.0) < 0.2
    assert patched.plot_polygon.bounding_box[2] - patched.plot_polygon.bounding_box[0] == 20.0


def test_ai017_numeric_allowlist_keeps_facts_strips_fabricated():
    payload = AdvisoryIn(
        plan_hash="abc123",
        plan_verdict="NOT-CERTIFIED-FAIL-STAMP",
        summary_line="Plate area is 144.0 m2 with 2 failures.",
        blocking_reasons=["Narrow bedroom width 2.4 m"],
        warning_counts={"T1": 2},
        options=[AdvisoryOption(id="add_storey", title="Add a storey (G+0 to G+1)", effect_line="Plate 144.0 m2, 0 failures")],
        allowed_numbers=["144.0", "2.4"],
    )
    cleaned, removed = strip_unlisted_numbers(
        "The plate area is 144.0 m2 with 2 failures, not 999 m2 or 47 rooms.",
        payload,
    )
    assert "144.0" in cleaned
    assert "2" in cleaned
    assert "999" not in cleaned
    assert "47" not in cleaned
    assert removed == ["999", "47"]


def test_ai001_advisory_actions_have_rec_id_room_ids_and_manual_review_mode():
    res = DeterministicWarningAnalyzer.analyze_deterministic(
        BlueprintAIAnalysisRequest(
            warnings=["ROOM-MIN: master_bed_F0 width below minimum (2.3m)"],
            plan_verdict="NOT-CERTIFIED-FAIL-STAMP",
        )
    )
    assert len(res.prioritized_actions) >= 1
    act = res.prioritized_actions[0]
    assert act.rec_id and act.rec_id.startswith("adv_")
    assert act.execution_mode == "manual_review"
    assert "master_bed_F0" in act.target_room_ids


def test_transactional_execute_recommendation_and_version_audit(tmp_path):
    db_file = str(tmp_path / "phase5_exec.db")
    init_db(db_file)
    with get_connection(db_file) as conn:
        conn.execute(
            'INSERT INTO "user" (id, name, email, emailVerified, createdAt, updatedAt) VALUES (?, ?, ?, 1, ?, ?)',
            ("u1", "Arch", "a@b.com", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z"),
        )
        conn.commit()
    proj = ProjectRepository.create(
        ProjectCreate(
            name="P5 Study",
            latitude=12.97,
            longitude=77.59,
            parameters={"plot_width_m": 12.0, "plot_depth_m": 14.0},
        ),
        user_id="u1",
        db_path=db_file,
    )

    req = FloorPlanRequest(
        plot_width_m=12.0,
        plot_depth_m=14.0,
        building_typology="T1_SINGLE_FAMILY",
        floors=1,
        required_rooms=["living", "kitchen", "master_bed", "bath_1"],
    )
    receipt = execute_recommendation(
        RecommendationExecuteIn(
            rec_id="rec_test_add_storey",
            strategy_id="add_storey",
            request=req,
            patch={"floors": 2},
            baseline=BaselineFacts(warning_count=1, failure_count=0, relaxation_count=0),
            project_id=proj.id,
        ),
        user_id="u1",
        db_path=db_file,
    )
    assert receipt.applied is True
    assert receipt.status == "VALIDATED"
    assert receipt.state_trail == ["SUGGESTED", "APPROVED", "DRY_RUN", "EXECUTING", "APPLIED", "VALIDATED"]
    assert receipt.floor_plan is not None
    assert receipt.after_summary["floors"] == 2
    assert receipt.resulting_version_id is not None

    vers = BlueprintVersionRepository.list_versions(proj.id, user_id="u1", db_path=db_file)
    assert len(vers) == 1
    assert vers[0].change_trigger == "remediation:add_storey"

    execs = BlueprintVersionRepository.list_executions(proj.id, user_id="u1", db_path=db_file)
    assert len(execs) == 1
    assert execs[0].status == "VALIDATED"


def test_p0_idor_and_p1_patch_injection_blocked(tmp_path):
    db_file = str(tmp_path / "phase5_sec.db")
    init_db(db_file)
    with get_connection(db_file) as conn:
        conn.execute(
            'INSERT INTO "user" (id, name, email, emailVerified, createdAt, updatedAt) VALUES (?, ?, ?, 1, ?, ?)',
            ("victim", "Victim", "v@b.com", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z"),
        )
        conn.execute(
            'INSERT INTO "user" (id, name, email, emailVerified, createdAt, updatedAt) VALUES (?, ?, ?, 1, ?, ?)',
            ("attacker", "Attacker", "x@b.com", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z"),
        )
        conn.commit()
    proj = ProjectRepository.create(
        ProjectCreate(
            name="Victim Study",
            latitude=12.97,
            longitude=77.59,
            parameters={"plot_width_m": 12.0, "plot_depth_m": 14.0},
            floor_plan_data={"status": "success", "tag": "original"},
        ),
        user_id="victim",
        db_path=db_file,
    )
    req = FloorPlanRequest(
        plot_width_m=12.0,
        plot_depth_m=14.0,
        building_typology="T1_SINGLE_FAMILY",
        floors=1,
        required_rooms=["living", "kitchen", "master_bed", "bath_1"],
    )

    # P0: Cross-user & unauthenticated execution must NOT mutate victim project or append versions
    execute_recommendation(
        RecommendationExecuteIn(
            rec_id="rec_idor",
            strategy_id="add_storey",
            request=req,
            patch={"floors": 2},
            project_id=proj.id,
        ),
        user_id="attacker",
        db_path=db_file,
    )
    execute_recommendation(
        RecommendationExecuteIn(
            rec_id="rec_unauth",
            strategy_id="add_storey",
            request=req,
            patch={"floors": 2},
            project_id=proj.id,
        ),
        user_id=None,
        db_path=db_file,
    )
    reloaded = ProjectRepository.get_by_id(proj.id, user_id="victim", db_path=db_file)
    assert reloaded is not None and reloaded.floor_plan_data.get("tag") == "original"
    assert len(BlueprintVersionRepository.list_versions(proj.id, user_id="victim", db_path=db_file)) == 1
    assert len(BlueprintVersionRepository.list_executions(proj.id, user_id="victim", db_path=db_file)) == 0

    # P1: Unexpected injected patch key rejected
    inj = execute_recommendation(
        RecommendationExecuteIn(
            rec_id="rec_inj",
            strategy_id="add_storey",
            request=req,
            patch={"floors": 2, "plot_width_m": 500.0},
        ),
        user_id="victim",
        db_path=db_file,
    )
    assert inj.applied is False
    assert inj.status == "FAILED"
    assert "Unexpected patch field" in (inj.error or "")

    # P1: Out-of-bounds patch values rejected via Pydantic validation (no model_copy bypass)
    bad_cov = execute_recommendation(
        RecommendationExecuteIn(
            rec_id="rec_bad_cov",
            strategy_id="enlarge_plate",
            request=req,
            patch={"ground_coverage_ratio": 5.0},
        ),
        user_id="victim",
        db_path=db_file,
    )
    assert bad_cov.applied is False
    assert bad_cov.status == "FAILED"
    assert "Invalid patch payload" in (bad_cov.error or "")

    # P2: Stale expected_plan_hash rejected before overwriting saved project
    BlueprintVersionRepository.create_version(
        project_id=proj.id,
        floor_plan_data={"status": "success", "plan_hash": "current_hash_v2"},
        user_id="victim",
        change_trigger="generation",
        plan_hash="current_hash_v2",
        db_path=db_file,
    )
    stale = execute_recommendation(
        RecommendationExecuteIn(
            rec_id="rec_stale",
            strategy_id="add_storey",
            expected_plan_hash="old_hash_v1",
            request=req,
            patch={"floors": 2},
            project_id=proj.id,
        ),
        user_id="victim",
        db_path=db_file,
    )
    assert stale.applied is False
    assert stale.status == "FAILED"
    assert "Stale recommendation" in (stale.error or "")


def test_audit_regression_guards():
    from types import SimpleNamespace
    from app.services.floorplan.constraint_compiler import _match_rooms
    from app.services.floorplan.geometry_integrity import (
        carve_oversized_bathrooms,
        evaluate_circulation_organization,
    )
    from app.schemas.multi_floor_plan import MultiFloorRoomRectangle

    # 1. Numeric allow-list must NOT accept rounded hallucinations like 144.04 for 144.0
    payload = AdvisoryIn(
        plan_hash="abc",
        plan_verdict="NOT-CERTIFIED-FAIL-STAMP",
        summary_line="Plate area is 144.0 m2.",
        blocking_reasons=[],
        warning_counts={},
        options=[],
        allowed_numbers=["144.0"],
    )
    cleaned, removed = strip_unlisted_numbers("Area is 144.0 m2, not 144.04 m2.", payload)
    assert "144.0" in cleaned
    assert "144.04" not in cleaned
    assert removed == ["144.04"]

    # 2. _match_rooms must not match substring false positives (bath_1 vs bath_10, bed vs store)
    r_bath10 = SimpleNamespace(room_id="bath_10_F0", space_type_id="bath_10", room_name="Bath 10")
    r_store = SimpleNamespace(room_id="linen_store_1_F0", space_type_id="store", room_name="Primary Bath Linen Niche")
    assert _match_rooms([r_bath10, r_store], "bath_1") == []

    # 3. evaluate_circulation_organization must catch disconnected two-room islands
    fl = SimpleNamespace(
        floor_index=0,
        rooms=[
            SimpleNamespace(room_id="living_F0", space_type_id="living", area_sqm=20.0),
            SimpleNamespace(room_id="island_a_F0", space_type_id="bed_2", area_sqm=12.0),
            SimpleNamespace(room_id="island_b_F0", space_type_id="bath_1", area_sqm=4.0),
        ],
        doors=[
            SimpleNamespace(from_room="exterior", to_room="living_F0"),
            SimpleNamespace(from_room="island_a_F0", to_room="island_b_F0"),
        ],
    )
    circ = evaluate_circulation_organization([fl], typology="T1_SINGLE_FAMILY")
    assert set(circ["dead_end_rooms"]) == {"island_a_F0", "island_b_F0"}

    # 4. carve_oversized_bathrooms must NOT carve an illegal <1.25m gross sliver niche
    bath = MultiFloorRoomRectangle(
        room_id="bath_1_F0", room_name="Primary Bath", floor_index=0,
        x=0.0, y=0.0, width_m=2.1, depth_m=3.6, area_sqm=7.56,
        aspect_ratio=1.71, zone="W", zone_category="service", space_type_id="bath_1",
    )
    rooms = [bath]
    assert carve_oversized_bathrooms(rooms, 0, typology="T1_SINGLE_FAMILY") == 0
    assert len(rooms) == 1

