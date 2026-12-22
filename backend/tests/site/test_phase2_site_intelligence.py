"""Phase 2 tests: SiteDesignContext, frontage alignment, wind/climate adaptations, RegulatoryProfile provenance."""
from app.schemas.floorplan import FloorPlanRequest
from app.schemas.site_design_context import EnvironmentalContext, RegulatoryProfile, SiteDesignContext
from app.schemas.site_plan import PlotPolygonModel
from app.services.floorplan.floorplan_service import generate_floor_plan
from app.services.regulatory_service import classify_climate_zone, resolve_regulatory_profile
from app.services.site_preview_service import compute_site_preview
from app.schemas.site_intelligence import SitePreviewRequest
from app.schemas.request import BoundarySummary, PlotVertex


def test_regulatory_profile_provenance_and_city_baselines():
    blr = resolve_regulatory_profile(formatted_address="Whitefield, Bengaluru, Karnataka")
    assert blr.profile_id == "in_bengaluru_indicative"
    assert blr.provenance == "ASSUMED_NBC_BASELINE"
    assert blr.is_legally_verified is False
    assert blr.far_limit == 1.75

    override = resolve_regulatory_profile(
        formatted_address="Whitefield, Bengaluru",
        user_override=RegulatoryProfile(
            profile_id="custom",
            jurisdiction="Local Approved Plan",
            far_limit=1.5,
            ground_coverage_limit=0.50,
            front_setback_m=4.0,
            rear_setback_m=2.0,
            side_setback_m=1.5,
        ),
    )
    assert override.provenance == "USER_OVERRIDE"
    assert override.is_legally_verified is False
    assert override.far_limit == 1.5
    assert override.front_setback_m == 4.0

    default = resolve_regulatory_profile(formatted_address="Small Town, Unknown State")
    assert default.profile_id == "nbc_2016_baseline"
    assert default.provenance == "ASSUMED_NBC_BASELINE"


def test_climate_zone_classification_honest_none():
    assert classify_climate_zone(None, None, None) is None
    assert classify_climate_zone(40.0, 26.0, 250.0) == "hot_dry"
    assert classify_climate_zone(32.0, 24.0, 2400.0) == "warm_humid"
    assert classify_climate_zone(18.0, 4.0, 800.0) == "cold"


def test_site_preview_threads_frontage_edge_index():
    req = SitePreviewRequest(
        boundary=BoundarySummary(
            vertices=[
                PlotVertex(x=0.0, y=0.0),
                PlotVertex(x=12.0, y=0.0),
                PlotVertex(x=12.0, y=15.0),
                PlotVertex(x=0.0, y=15.0),
            ],
            area_sqm=180.0,
            perimeter_m=54.0,
            origin_lat=12.9716,
            origin_lon=77.5946,
            source="trace",
            frontage_edge_index=1,  # East edge
        ),
        ground_coverage_ratio=0.60,
    )
    resp = compute_site_preview(req)
    assert resp.ok is True
    assert resp.provenance.get("frontage_edge_index") == 1
    assert resp.setbacks.get("frontage_side") == "E"


def test_matrix_a_frontage_and_regulatory_affect_blueprint():
    base_kwargs = dict(
        plot_width_m=12.0,
        plot_depth_m=14.0,
        required_rooms=["living", "master_bed", "kitchen", "bath_1", "puja"],
        vastu_strictness="high",
    )
    sdc_n = SiteDesignContext(
        frontage_side="N",
        frontage_source="user_confirmed",
        environment=EnvironmentalContext(
            solar_axis_deg=90.0,
            prevailing_wind_deg=270.0,
            temperature_max_c=41.0,
            annual_precipitation_mm=220.0,
            climate_zone="hot_dry",
            flood_pressure="high",
            seismic_zone="IV",
            climate_confidence="measured",
        ),
    )
    sdc_e = sdc_n.model_copy(update={"frontage_side": "E"})
    reg_override = RegulatoryProfile(
        profile_id="strict_bylaw",
        jurisdiction="Test Override",
        far_limit=1.2,
        ground_coverage_limit=0.50,
        front_setback_m=3.5,
        rear_setback_m=2.0,
        side_setback_m=1.5,
    )

    resp_n = generate_floor_plan(FloorPlanRequest(**base_kwargs, site_design_context=sdc_n, regulatory_profile=reg_override))
    resp_e = generate_floor_plan(FloorPlanRequest(**base_kwargs, site_design_context=sdc_e, regulatory_profile=reg_override))

    assert resp_n.regulatory_profile is not None
    assert resp_n.regulatory_profile.far_limit == 1.2
    assert resp_n.regulatory_profile.provenance == "USER_OVERRIDE"
    assert any("FLOOD-PLINTH" in n for n in (resp_n.environmental_design_notes or []))
    assert any("SEISMIC-IS1893" in n for n in (resp_n.environmental_design_notes or []))
    assert any("CLIMATE-HOT-DRY" in n for n in (resp_n.environmental_design_notes or []))

    # Confirm main entry moved between North and East frontage when room touches each wall
    entry_n = next((d for d in resp_n.multi_storey.floors[0].doors if d.from_room == "exterior"), None)
    entry_e = next((d for d in resp_e.multi_storey.floors[0].doors if d.from_room == "exterior"), None)
    assert entry_n is not None and entry_e is not None
    assert entry_n.wall_edge == "north"
    assert entry_e.wall_edge == "east"


def test_frontage_edge_index_syncs_frontage_side_into_context_and_zero_setback():
    from app.services.floorplan.site_geometry import compute_canonical_site_plan

    # Regular plot with ONLY frontage_edge_index=1 (East in CCW rect), no frontage_side
    poly = PlotPolygonModel(
        vertices=[(0.0, 0.0), (12.0, 0.0), (12.0, 14.0), (0.0, 14.0)],
        area_sqm=168.0,
        perimeter_m=52.0,
        bounding_box=(0.0, 0.0, 12.0, 14.0),
        shape_type="rectangle",
        is_regular_rectangle=True,
    )
    resp = generate_floor_plan(
        FloorPlanRequest(
            plot_width_m=12.0,
            plot_depth_m=14.0,
            plot_polygon=poly,
            required_rooms=["living", "master_bed", "kitchen", "bath_1"],
            site_design_context=SiteDesignContext(
                frontage_edge_index=1,
                frontage_source="user_confirmed",
            ),
        )
    )
    assert resp.site_design_context is not None
    assert resp.site_design_context.frontage_side == "E"
    assert resp.zoning_plan is not None
    assert resp.zoning_plan["entry_side"] == "E"

    # Irregular plot with explicit 0.0 m setback overrides must not fall back to defaults
    irr_poly = PlotPolygonModel(
        vertices=[(0.0, 0.0), (14.0, 0.0), (15.0, 12.0), (9.0, 15.0), (0.0, 14.0)],
        area_sqm=190.0,
        perimeter_m=54.0,
        bounding_box=(0.0, 0.0, 15.0, 15.0),
        shape_type="irregular",
        is_regular_rectangle=False,
    )
    ok, sp, _w = compute_canonical_site_plan(
        plot_width_m=15.0,
        plot_depth_m=15.0,
        coverage=0.60,
        plot_polygon=irr_poly,
        regulatory_profile=RegulatoryProfile(
            profile_id="zero_sb",
            jurisdiction="Test Zero Setback",
            far_limit=2.0,
            ground_coverage_limit=0.60,
            front_setback_m=0.0,
            rear_setback_m=0.0,
            side_setback_m=0.0,
        ),
    )
    assert ok and sp is not None
    assert sp.nominal_setback_m == 1.0
