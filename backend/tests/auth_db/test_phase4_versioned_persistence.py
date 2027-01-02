"""Phase 4 tests: idempotent migrations, immutable blueprint versioning, restore, lean SVG storage, execution audit."""
import json
from app.db.database import init_db
from app.db.project_repository import (
    BlueprintVersionRepository,
    ProjectRepository,
    strip_redundant_alternative_svgs,
)
from app.schemas.floorplan import FloorPlanRequest
from app.schemas.project import ProjectCreate
from app.services.floorplan.floorplan_service import generate_floor_plan


def _sample_plan(rooms_count: int = 2, tag: str = "v1"):
    return {
        "status": "success",
        "plan_verdict": "CERTIFIED",
        "plan_hash": f"hash_{tag}",
        "qa": {"validation_gate_status": "PASS", "plan_verdict": "CERTIFIED"},
        "params_snapshot": {
            "programme_mode": "auto_from_brief",
            "top_vastu_entrances": ["N", "E"],
            "tag": tag,
        },
        "site_design_context": {"frontage_side": "N"},
        "constraint_compliance": {"total_checked": rooms_count, "satisfied": rooms_count},
        "multi_storey": {
            "floors": [
                {
                    "floor_index": 0,
                    "rooms": [{"room_id": f"r_{i}"} for i in range(rooms_count)],
                    "svg_blueprint_cad": "<svg>PRIMARY_CAD</svg>",
                    "svg_blueprint_paper": "<svg>PRIMARY_PAPER</svg>",
                }
            ]
        },
        "scheme_portfolio": {
            "selected_scheme_id": "max_area",
            "alternatives": [
                {
                    "scheme_id": "max_area",
                    "floors": [{"svg_blueprint_cad": "<svg>SEL_CAD</svg>", "svg_blueprint_paper": "<svg>SEL_PAPER</svg>"}],
                },
                {
                    "scheme_id": "max_vastu",
                    "floors": [{"svg_blueprint_cad": "<svg>DUP_CAD</svg>", "svg_blueprint_paper": "<svg>DUP_PAPER</svg>"}],
                },
            ],
        },
    }


def test_version_lifecycle_save_regenerate_restore_and_audit(tmp_path):
    from app.db.database import get_connection

    db_file = str(tmp_path / "phase4_test.db")
    # Idempotent init twice
    init_db(db_file)
    init_db(db_file)

    with get_connection(db_file) as conn:
        conn.execute(
            'INSERT INTO "user" (id, name, email, emailVerified, createdAt, updatedAt) VALUES (?, ?, ?, 1, ?, ?)',
            ("user_a", "Test Architect", "arch@example.com", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z"),
        )
        conn.commit()

    # Save creates v1 automatically
    proj = ProjectRepository.create(
        ProjectCreate(
            name="Phase4 Villa",
            latitude=12.97,
            longitude=77.59,
            parameters={"plot_width_m": 12, "plot_depth_m": 15},
            floor_plan_data=_sample_plan(rooms_count=3, tag="v1"),
        ),
        user_id="user_a",
        db_path=db_file,
    )
    versions = BlueprintVersionRepository.list_versions(proj.id, user_id="user_a", db_path=db_file)
    assert len(versions) == 1
    assert versions[0].version_number == 1
    assert versions[0].change_trigger == "project_save"
    assert versions[0].plan_hash == "hash_v1"

    # Regenerate appends immutable v2
    v2 = BlueprintVersionRepository.create_version(
        project_id=proj.id,
        floor_plan_data=_sample_plan(rooms_count=5, tag="v2"),
        user_id="user_a",
        change_trigger="regeneration",
        notes="Added study and dining",
        db_path=db_file,
    )
    assert v2.version_number == 2
    assert v2.parent_version_id == versions[0].id

    # Reload sees v2 active
    reloaded = ProjectRepository.get_by_id(proj.id, user_id="user_a", db_path=db_file)
    assert reloaded is not None
    assert reloaded.floor_plan_data["plan_hash"] == "hash_v2"
    assert reloaded.floor_plan_data["params_snapshot"]["programme_mode"] == "auto_from_brief"
    assert reloaded.floor_plan_data["params_snapshot"]["top_vastu_entrances"] == ["N", "E"]

    # Restore v1 appends immutable v3 referencing v1 (never deletes v2)
    v3 = BlueprintVersionRepository.restore_version(proj.id, versions[0].id, user_id="user_a", db_path=db_file)
    assert v3 is not None
    assert v3.version_number == 3
    assert v3.change_trigger == "restore"
    assert v3.parent_version_id == versions[0].id
    assert v3.floor_plan_data["plan_hash"] == "hash_v1"

    all_vers = BlueprintVersionRepository.list_versions(proj.id, user_id="user_a", db_path=db_file)
    assert [v.version_number for v in all_vers] == [3, 2, 1]

    # Audit log round-trip
    rec_exec = BlueprintVersionRepository.record_execution(
        rec_id="rec_001",
        execution_mode="auto_patch",
        status="VALIDATED",
        project_id=proj.id,
        user_id="user_a",
        plan_hash_before="hash_v1",
        plan_hash_after="hash_v2",
        strategy_id="service_row",
        before_summary={"verdict": "FAIL"},
        after_summary={"verdict": "CERTIFIED"},
        resulting_version_id=v2.id,
        duration_ms=145.2,
        db_path=db_file,
    )
    assert rec_exec.status == "VALIDATED"
    execs = BlueprintVersionRepository.list_executions(proj.id, user_id="user_a", db_path=db_file)
    assert len(execs) == 1
    assert execs[0].resulting_version_id == v2.id


def test_strip_redundant_svgs_and_max_payload_budget():
    lean = strip_redundant_alternative_svgs(_sample_plan())
    assert lean["multi_storey"]["floors"][0]["svg_blueprint_cad"] == "<svg>PRIMARY_CAD</svg>"
    alts = {a["scheme_id"]: a for a in lean["scheme_portfolio"]["alternatives"]}
    assert alts["max_area"]["floors"][0]["svg_blueprint_cad"] == "<svg>SEL_CAD</svg>"
    assert alts["max_vastu"]["floors"][0]["svg_blueprint_cad"] is None
    assert alts["max_vastu"]["floors"][0]["svg_blueprint_paper"] is None

    # SUS-003 measurement: 4-storey T2 apartment with scheme alternatives stays under 2 MB lean
    req = FloorPlanRequest(
        plot_width_m=18.0,
        plot_depth_m=22.0,
        building_typology="T2_FAMILY_APARTMENT",
        floors=4,
        required_rooms=["living", "kitchen", "master_bed", "bed_2", "bath_1", "bath_2"],
        include_scheme_alternatives=True,
    )
    resp = generate_floor_plan(req)
    lean_t2 = strip_redundant_alternative_svgs(resp.model_dump(mode="json"))
    size_bytes = len(json.dumps(lean_t2).encode("utf-8"))
    assert size_bytes < 2 * 1024 * 1024, f"Lean 4-storey T2 payload too large: {size_bytes} bytes"


def test_strip_redundant_svgs_deduplicates_deep_copied_scheme_alternatives():
    import copy
    plan = _sample_plan()
    plan["scheme_alternatives"] = copy.deepcopy(plan["scheme_portfolio"]["alternatives"])
    lean = strip_redundant_alternative_svgs(plan)
    assert "scheme_alternatives" not in lean
    alts = {a["scheme_id"]: a for a in lean["scheme_portfolio"]["alternatives"]}
    assert alts["max_vastu"]["floors"][0]["svg_blueprint_cad"] is None
