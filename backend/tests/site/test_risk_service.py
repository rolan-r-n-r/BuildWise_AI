"""Focused unit tests for deterministic site risk classification."""

from app.services.risk_service import identify_site_risks


def _by_cat(risks):
    return {r.category: r for r in risks}


def test_flat_dry_site_emits_low_baseline_risks():
    risks = _by_cat(
        identify_site_risks(
            slope_pct=2.0,
            elevation_m=50.0,
            climate={"annual_precipitation_mm": 800.0, "temperature_max_c": 30.0, "wind_speed_kmh": 10.0},
            road_score=85.0,
            floors=2,
            road_score_measured=True,
        )
    )
    assert risks["slope"].severity == "low"
    assert risks["flood"].severity == "low"
    assert "access" not in risks
    assert "climate" not in risks
    assert "structural" not in risks


def test_steep_low_elevation_hot_multistorey_triggers_all_risks():
    risks = _by_cat(
        identify_site_risks(
            slope_pct=18.0,
            elevation_m=8.0,
            climate={
                "annual_precipitation_mm": 1800.0,
                "temperature_max_c": 39.5,
                "wind_speed_kmh": 30.0,
                "annual_precipitation_source": "latitudinal_synthetic_fallback",
            },
            road_score=40.0,
            floors=4,
            road_score_measured=True,
        )
    )
    assert risks["slope"].severity == "high"
    assert risks["flood"].severity == "high"
    assert "modelled climate baseline" in risks["flood"].description
    assert risks["access"].severity == "high"
    assert risks["climate"].severity == "medium"
    assert "modelled climate baseline" in risks["climate"].description
    assert risks["structural"].severity == "medium"


def test_unmeasured_road_score_never_fabricates_access_risk():
    risks = _by_cat(
        identify_site_risks(
            slope_pct=8.0,
            elevation_m=12.0,
            climate={"annual_precipitation_mm": 1200.0, "temperature_max_c": 31.0},
            road_score=0.0,
            floors=1,
            road_score_measured=False,
        )
    )
    assert risks["slope"].severity == "medium"
    assert risks["flood"].severity == "medium"
    assert "access" not in risks
