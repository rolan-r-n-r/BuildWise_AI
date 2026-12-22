"""Phase 3 tests: context-aware spatial scoring, diversity metrics, Matrix A/B originality, cache fingerprints."""
from app.schemas.floorplan import FloorPlanRequest
from app.schemas.site_design_context import EnvironmentalContext, RegulatoryProfile, SiteDesignContext
from app.services.floorplan.constraint_compiler import (
    CompiledAdjacency,
    CompiledConstraints,
    CompiledOrientationPref,
)
from app.services.floorplan.constrained_solver import (
    _order_value,
    build_plate_context,
    expand_program,
)
from app.services.floorplan.engine import SoleGeometryEngine
from app.services.floorplan.scheme_solver import (
    _measure_portfolio_diversity,
    generate_ranked_schemes,
)
from app.services.floorplan.strategy_escalation import CACHE_KEY_VERSION, _plate_hash


def _room_signature(resp):
    return {
        r.room_id: (round(r.x, 2), round(r.y, 2), round(r.width_m, 2), round(r.depth_m, 2))
        for r in resp.multi_storey.floors[0].rooms
    }


def test_cache_key_version_and_fingerprint_sensitivity():
    assert CACHE_KEY_VERSION >= 3

    base = FloorPlanRequest(
        plot_width_m=12.0,
        plot_depth_m=15.0,
        required_rooms=["living", "master_bed", "kitchen", "bath_1", "dining"],
    )
    h_base = _plate_hash(base)

    # Identical request -> identical hash
    assert _plate_hash(base.model_copy(deep=True)) == h_base

    # Changing site design context changes hash
    sdc = SiteDesignContext(frontage_side="E", environment=EnvironmentalContext(prevailing_wind_deg=180.0))
    assert _plate_hash(base.model_copy(update={"site_design_context": sdc})) != h_base

    # Changing regulatory profile changes hash
    reg = RegulatoryProfile(
        profile_id="alt", jurisdiction="Alt", far_limit=1.4,
        ground_coverage_limit=0.5, front_setback_m=3.0, rear_setback_m=2.0, side_setback_m=1.5,
    )
    assert _plate_hash(base.model_copy(update={"regulatory_profile": reg})) != h_base

    # Changing programme_mode changes hash
    assert _plate_hash(base.model_copy(update={"programme_mode": "auto_from_brief"})) != h_base


def test_order_value_responds_to_site_and_compiled_constraints():
    req = FloorPlanRequest(
        plot_width_m=14.0,
        plot_depth_m=16.0,
        required_rooms=["living", "kitchen", "dining", "master_bed", "bath_1", "study"],
    )
    engine = SoleGeometryEngine(req)
    rooms = expand_program(engine, 0)
    by_id = {r.spec.id: r for r in rooms}
    living = by_id.get("living")
    study = by_id.get("study")
    kitchen = by_id.get("kitchen")
    assert living and study and kitchen

    blocks_a = [[living], [kitchen], [study]]
    blocks_b = [[study], [kitchen], [living]]

    # West frontage rewards having living on West edge (x=0)
    val_a_w = _order_value(
        blocks_a, depth=5.0, total_width=12.0, start_x=0.0, y=0.0,
        plate_w=12.0, plate_d=14.0, profile_id="max_area", area_bias={},
        frontage_side="W",
    )
    val_b_w = _order_value(
        blocks_b, depth=5.0, total_width=12.0, start_x=0.0, y=0.0,
        plate_w=12.0, plate_d=14.0, profile_id="max_area", area_bias={},
        frontage_side="W",
    )
    assert val_a_w > val_b_w

    # Compiled adjacency (living <-> kitchen) vs (study <-> kitchen)
    cc_pref = CompiledConstraints(
        adjacencies=[CompiledAdjacency(room_a="living", room_b="kitchen", relationship="adjacent", mandatory=True)],
        orientation_preferences=[
            CompiledOrientationPref(
                room_token="living",
                preferred_zone="NW",
                preferred_facing="north-west",
                effective_zone="NW",
            )
        ],
    )
    val_a_cc = _order_value(
        blocks_a, depth=5.0, total_width=12.0, start_x=0.0, y=0.0,
        plate_w=12.0, plate_d=14.0, profile_id="max_area", area_bias={},
        compiled_constraints=cc_pref,
    )
    val_b_cc = _order_value(
        blocks_b, depth=5.0, total_width=12.0, start_x=0.0, y=0.0,
        plate_w=12.0, plate_d=14.0, profile_id="max_area", area_bias={},
        compiled_constraints=cc_pref,
    )
    assert val_a_cc > val_b_cc


def test_matrix_a_and_b_scheme_portfolio_diversity_and_hash():
    req_base = FloorPlanRequest(
        plot_width_m=15.0,
        plot_depth_m=18.0,
        required_rooms=["living", "dining", "kitchen", "master_bed", "bed_2", "bath_1", "bath_2", "study"],
        include_scheme_alternatives=True,
    )
    portfolio_a = generate_ranked_schemes(req_base)
    div = portfolio_a.provenance.get("diversity")
    assert isinstance(div, dict)
    assert "diversity_score" in div
    assert "distinct_pair_count" in div

    # Matrix A: same brief, changed frontage/wind -> different portfolio request_hash
    req_site_b = req_base.model_copy(update={
        "site_design_context": SiteDesignContext(
            frontage_side="E",
            environment=EnvironmentalContext(prevailing_wind_deg=180.0, solar_axis_deg=90.0),
        ),
    })
    portfolio_site_b = generate_ranked_schemes(req_site_b)
    assert portfolio_site_b.provenance["request_hash"] != portfolio_a.provenance["request_hash"]

    # Matrix B: same site, different brief -> different request_hash & layout
    req_brief_b = req_base.model_copy(update={
        "required_rooms": ["living", "kitchen", "master_bed", "bed_2", "bath_1", "puja", "store"],
    })
    portfolio_brief_b = generate_ranked_schemes(req_brief_b)
    assert portfolio_brief_b.provenance["request_hash"] != portfolio_a.provenance["request_hash"]

    # Direct diversity helper on single alt returns honest 0
    single_div = _measure_portfolio_diversity(portfolio_a.alternatives[:1])
    assert single_div["distinct_pair_count"] == 0
    assert single_div["diversity_score"] == 0.0
