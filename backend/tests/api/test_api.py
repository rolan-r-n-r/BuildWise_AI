import io
import time
from unittest.mock import patch

import pypdf
import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_endpoint():
    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"
    assert "mock" in data["ai_adapters_available"]
    assert data["active_default_ai"] == "mock"
    assert data.get("message") == "BuildWise backend is operational"


def test_wakeup_endpoint():
    # Test GET /api/wake-up
    get_resp = client.get("/api/wake-up")
    assert get_resp.status_code == 200
    data = get_resp.json()
    assert data["status"] == "online"
    assert data["message"] == "BuildWise backend is operational"
    assert data["service"] == "buildwise-api"
    assert "timestamp" in data

    # Test POST /api/wake-up
    post_resp = client.post("/api/wake-up")
    assert post_resp.status_code == 200
    assert post_resp.json()["status"] == "online"


def test_wakeup_rate_limiter():
    from app.main import check_wakeup_rate_limit, _wakeup_request_history, WAKEUP_RATE_LIMIT_MAX_REQUESTS
    from fastapi import HTTPException

    ip = "88.88.88.88"
    _wakeup_request_history[ip] = []

    # Maximum allowed requests succeed
    for _ in range(WAKEUP_RATE_LIMIT_MAX_REQUESTS):
        check_wakeup_rate_limit(ip)

    # Subsequent request triggers 429
    with pytest.raises(HTTPException) as exc_info:
        check_wakeup_rate_limit(ip)
    assert exc_info.value.status_code == 429


def test_status_endpoint():
    response = client.get("/api/status")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "online"
    assert "groq" in data
    assert "gemini" in data
    assert "default_provider" in data


def test_rate_limiter():
    from app.main import check_rate_limit, _client_request_history
    from fastapi import HTTPException

    ip = "99.99.99.99"
    _client_request_history[ip] = []

    # 30 requests should succeed
    for _ in range(30):
        check_rate_limit(ip)

    # 31st request should trigger 429
    with pytest.raises(HTTPException) as exc_info:
        check_rate_limit(ip)
    assert exc_info.value.status_code == 429


def test_analyze_endpoint(mock_external_http):
    payload = {
        "latitude": 12.9716,
        "longitude": 77.5946,
        "built_up_area_sqft": 1500.0,
        "quality_grade": "standard",
        "building_typology": "residential_single",
        "floors": 1,
        "ai_provider": "mock"
    }
    response = client.post("/api/analyze", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert "request_id" in data
    assert 0.0 <= data["overall_suitability_score"] <= 100.0
    assert len(data["factors"]) == 5
    assert "optimal_axis_degrees" in data["orientation"]
    assert data["cost_estimate"]["total_estimated_cost_inr"] > 0
    assert len(data["detailed_recommendations"]) > 0
    assert data["ai_metadata"]["provider_used"] == "mock"
    # The popover text is generated from the slope band table and served
    # with the analysis, so the report never re-states a hand-copied formula.
    assert data["methodology"]["slope"].startswith("Piecewise linear score:")
    assert "3.5 × (grade − 8)" in data["methodology"]["slope"]

    # New modules verification
    assert "hazard_profile" in data
    assert data["hazard_profile"]["seismic"]["zone"] in ["Zone II", "Zone III", "Zone IV", "Zone V"]
    assert "land_value" in data
    assert data["land_value"]["locality_multiplier"] >= 0.85
    assert "vastu_advisory" in data
    assert len(data["vastu_advisory"]["ranked_entrances"]) == 3
    assert "recommendation_items" in data
    assert len(data["recommendation_items"]) > 0


def test_differential_bengaluru_vs_guwahati(mock_external_http):
    """
    Deterministic differential check (Amendment 11 fixture-backed):
    Bengaluru site returns Zone II with low seismic history.
    Guwahati site returns Zone V with non-empty event list / high seismic hazard.
    """
    # 1. Bengaluru site
    blr_resp = client.post("/api/analyze", json={
        "latitude": 12.9716,
        "longitude": 77.5946,
        "built_up_area_sqft": 2000.0,
        "quality_grade": "standard",
        "floors": 1,
        "ai_provider": "mock"
    })
    assert blr_resp.status_code == 200
    blr_data = blr_resp.json()
    blr_seismic = blr_data["hazard_profile"]["seismic"]
    assert blr_seismic["zone"] == "Zone II"
    assert blr_seismic["zone_factor"] == 0.10

    # 2. Guwahati site
    gau_resp = client.post("/api/analyze", json={
        "latitude": 26.1445,
        "longitude": 91.7362,
        "built_up_area_sqft": 2000.0,
        "quality_grade": "standard",
        "floors": 1,
        "ai_provider": "mock"
    })
    assert gau_resp.status_code == 200
    gau_data = gau_resp.json()
    gau_seismic = gau_data["hazard_profile"]["seismic"]
    assert gau_seismic["zone"] == "Zone V"
    assert gau_seismic["zone_factor"] == 0.36
    # Guwahati has significant tectonic history
    assert gau_seismic["zone_factor"] > blr_seismic["zone_factor"]


def test_differential_river_adjacent_vs_upland(mock_external_http):
    """
    Flood indicator check: river-adjacent site (Patna Ganga bank, ~50m AMSL)
    exhibits higher flood pressure than upland Deccan plateau (Bengaluru, ~920m AMSL).
    """
    blr_resp = client.post("/api/analyze", json={
        "latitude": 12.9716,
        "longitude": 77.5946,
        "built_up_area_sqft": 2000.0,
        "quality_grade": "standard",
        "floors": 1,
        "ai_provider": "mock"
    })
    blr_flood = blr_resp.json()["hazard_profile"]["flood"]

    patna_resp = client.post("/api/analyze", json={
        "latitude": 25.5941,
        "longitude": 85.1376,
        "built_up_area_sqft": 2000.0,
        "quality_grade": "standard",
        "floors": 1,
        "ai_provider": "mock"
    })
    patna_flood = patna_resp.json()["hazard_profile"]["flood"]

    # Patna is flood-prone Gangetic lowlands; Bengaluru is Deccan upland
    assert patna_flood["elevation_amsl_m"] < blr_flood["elevation_amsl_m"]
    assert patna_flood["ndma_flood_prone"] is True
    assert blr_flood["ndma_flood_prone"] is False


def test_pdf_report_endpoint_and_timing(mock_external_http):
    """
    Tests vector PDF generation and asserts compilation remains strictly under 3.0 seconds.
    """
    analyze_payload = {
        "latitude": 12.9716,
        "longitude": 77.5946,
        "built_up_area_sqft": 2000.0,
        "quality_grade": "standard",
        "building_typology": "residential_single",
        "floors": 1,
        "ai_provider": "mock"
    }
    analyze_resp = client.post("/api/analyze", json=analyze_payload)
    assert analyze_resp.status_code == 200
    analysis_data = analyze_resp.json()

    # Time report generation
    t0 = time.time()
    report_resp = client.post("/api/report", json={"analysis_data": analysis_data})
    duration = time.time() - t0

    assert report_resp.status_code == 200
    assert report_resp.headers["content-type"] == "application/pdf"
    assert len(report_resp.content) > 1000
    assert report_resp.content.startswith(b"%PDF")
    assert duration < 3.0  # Must be strictly under 3.0 seconds


def test_pdf_report_with_unlisted_and_null_land_values(mock_external_http):
    """
    Verifies vector PDF compiles cleanly when land rates are unlisted, zero, or null.
    Prevents regressions on unsupported format string passed to NoneType.__format__.
    """
    analyze_resp = client.post("/api/analyze", json={
        "latitude": 12.9716,
        "longitude": 77.5946,
        "built_up_area_sqft": 2000.0,
        "quality_grade": "standard",
        "floors": 1,
        "ai_provider": "mock"
    })
    base_data = analyze_resp.json()

    # Case 1: Unlisted rate (rate is None, land_cost is None)
    data_unlisted = dict(base_data)
    data_unlisted["land_value"] = {
        "indicative_rate_per_sqft": None,
        "locality_multiplier": 1.05,
        "land_cost_inr": None,
        "plot_area_sqft": 3333.3,
        "combined_project_total_inr": None,
        "source_publication": "Unlisted Location",
        "disclaimer": "Rate verification required.",
        "is_user_override": False
    }
    resp1 = client.post("/api/report", json={"analysis_data": data_unlisted})
    assert resp1.status_code == 200
    assert resp1.content.startswith(b"%PDF")

    # Case 2: Zero rate passed from client
    data_zero = dict(base_data)
    data_zero["land_value"] = {
        "indicative_rate_per_sqft": 0,
        "locality_multiplier": 1.0,
        "land_cost_inr": None,
        "plot_area_sqft": 3000.0,
        "combined_project_total_inr": None,
        "is_user_override": False
    }
    resp2 = client.post("/api/report", json={"analysis_data": data_zero})
    assert resp2.status_code == 200
    assert resp2.content.startswith(b"%PDF")

    # Case 3: land_value is None entirely
    data_no_land = dict(base_data)
    data_no_land["land_value"] = None
    resp3 = client.post("/api/report", json={"analysis_data": data_no_land})
    assert resp3.status_code == 200
    assert resp3.content.startswith(b"%PDF")

    # Case 4: Hazard null fields
    data_null_hazards = dict(base_data)
    data_null_hazards["hazard_profile"]["flood"]["discharge_peak_to_mean_ratio"] = None
    data_null_hazards["hazard_profile"]["seismic"]["zone_factor"] = None
    data_null_hazards["hazard_profile"]["storm_cyclone"]["max_annual_gust_kmh"] = None
    data_null_hazards["hazard_profile"]["storm_cyclone"]["extreme_rainfall_days"] = None
    resp4 = client.post("/api/report", json={"analysis_data": data_null_hazards})
    assert resp4.status_code == 200
    assert resp4.content.startswith(b"%PDF")


def test_offline_resilience():
    """
    Verifies that when all external network calls fail, the system completes
    a full analysis with deterministic warnings and degraded_mode set to True.
    """
    with patch("httpx.AsyncClient.get", side_effect=Exception("Connection refused")), \
         patch("httpx.AsyncClient.post", side_effect=Exception("Connection refused")):
        resp = client.post("/api/analyze", json={
            "latitude": 12.9716,
            "longitude": 77.5946,
            "built_up_area_sqft": 2000.0,
            "quality_grade": "standard",
            "floors": 1,
            "ai_provider": "mock"
        })
        assert resp.status_code == 200
        data = resp.json()
        assert data["degraded_mode"] is True
        assert len(data["warnings"]) > 0
        assert data["overall_suitability_score"] > 0
        assert data["hazard_profile"]["seismic"]["zone"] == "Zone II"


@pytest.mark.skip_when_offline
def test_live_api_integration():
    """
    Amendment 11: Exactly one live-API integration test marked skip-when-offline.
    Tests live external network endpoints when online.
    """
    resp = client.post("/api/analyze", json={
        "latitude": 12.9716,
        "longitude": 77.5946,
        "built_up_area_sqft": 1500.0,
        "quality_grade": "standard",
        "floors": 1,
        "ai_provider": "mock"
    })
    assert resp.status_code == 200
    data = resp.json()
    assert "hazard_profile" in data
    assert data["hazard_profile"]["seismic"]["zone"] == "Zone II"


def test_full_user_journey_unified_report(mock_external_http):
    """
    Simulates the full user journey:
    1. POST /api/analyze -> analysis_data
    2. POST /api/site-vision -> site_vision
    3. POST /api/generate-floorplan -> floor_plan
    4. POST /api/report with baseline (no site_vision, no floor_plan) vs unified
    Extracts text using pypdf to assert section presence and page count metrics.
    """
    # a. Analyze
    analyze_resp = client.post("/api/analyze", json={
        "latitude": 12.9716,
        "longitude": 77.5946,
        "built_up_area_sqft": 2000.0,
        "quality_grade": "standard",
        "floors": 1,
        "ai_provider": "mock"
    })
    assert analyze_resp.status_code == 200
    analysis_data = analyze_resp.json()

    # b. Site Vision
    import numpy as np
    mock_bands = {
        "B02": np.full((24, 24), 1000, dtype=np.float32),
        "B03": np.full((24, 24), 2000, dtype=np.float32),
        "B04": np.full((24, 24), 1500, dtype=np.float32),
        "B08": np.full((24, 24), 5000, dtype=np.float32),
        "B11": np.full((24, 24), 2500, dtype=np.float32)
    }
    mock_imagery = {
        "bands": mock_bands,
        "valid_mask": np.ones((24, 24), dtype=bool),
        "affine_transform": None,
        "crs": "EPSG:32643",
        "shape": (24, 24)
    }

    with patch("app.services.vision.site_vision_service.search_latest_sentinel_scene") as mock_stac, \
         patch("app.services.vision.site_vision_service.fetch_site_imagery") as mock_fetch:

        mock_stac.return_value = {
            "scene_id": "MOCK_S2_SCENE",
            "datetime": "2026-03-31T05:34:56Z",
            "cloud_cover_pct": 0.5,
            "source": "Copernicus Sentinel-2",
            "assets": {"B02": "url", "B03": "url", "B04": "url", "B08": "url"}
        }
        mock_fetch.return_value = mock_imagery

        sv_resp = client.post("/api/site-vision", json={
            "latitude": 12.9716,
            "longitude": 77.5946,
            "plot_area_sqft": 2000.0
        })
        assert sv_resp.status_code == 200
        site_vision = sv_resp.json()

    # c. Floor Plan
    fp_resp = client.post("/api/generate-floorplan", json={
        "plot_width_m": 10.0,
        "plot_depth_m": 12.0,
        "required_rooms": ["master_bed", "kitchen", "living", "puja", "bath_1"],
        "vastu_strictness": "high"
    })
    assert fp_resp.status_code == 200
    floor_plan = fp_resp.json()

    # Baseline report (omitting both site_vision and floor_plan)
    resp_base = client.post("/api/report", json={
        "analysis_data": analysis_data,
        "site_vision": None,
        "floor_plan": None
    })
    assert resp_base.status_code == 200
    assert resp_base.content.startswith(b"%PDF-1.4")
    base_size = len(resp_base.content)

    # d. Unified report with ALL THREE objects combined
    resp_full = client.post("/api/report", json={
        "analysis_data": analysis_data,
        "site_vision": site_vision,
        "floor_plan": floor_plan
    })
    assert resp_full.status_code == 200
    assert resp_full.content.startswith(b"%PDF-1.4")
    full_size = len(resp_full.content)

    # Assert significant size increase due to vector blueprint drawing and section additions
    assert full_size > base_size + 1000, f"Expected size increase with floor_plan, got {full_size} vs {base_size}"

    # Extract text from both PDFs using pypdf
    reader_base = pypdf.PdfReader(io.BytesIO(resp_base.content))
    base_text = "".join(page.extract_text() or "" for page in reader_base.pages)

    reader_full = pypdf.PdfReader(io.BytesIO(resp_full.content))
    full_text = "".join(page.extract_text() or "" for page in reader_full.pages)

    # Assert baseline text does NOT contain Sections 9 or 10
    assert "Ecological Site Vision" not in base_text
    assert "Generative Architectural Blueprint" not in base_text

    # Assert unified text contains both sections
    assert "Ecological Site Vision" in full_text
    assert "Generative Architectural Blueprint" in full_text

    # Assert unified page count is greater than or equal to baseline page count
    assert len(reader_full.pages) >= len(reader_base.pages)


def test_generate_floorplan_pdf_streaming(mock_external_http):
    """
    Verifies that /api/generate-floorplan streams a multi-page PDF dossier when format='pdf',
    and /api/report includes multi-storey Sheet 10.0 and floor sheets when multi_storey is present.
    """
    # 1. Test /api/generate-floorplan?format=pdf directly
    fp_payload = {
        "plot_width_m": 22.0,
        "plot_depth_m": 18.0,
        "floors": 4,
        "building_typology": "T2_FAMILY_APARTMENT",
        "vastu_strictness": "medium",
        "required_rooms": ["living", "kitchen", "master_bed", "bath_1", "dining", "stairs", "lift"]
    }
    pdf_resp = client.post("/api/generate-floorplan?format=pdf", json=fp_payload)
    assert pdf_resp.status_code == 200
    assert pdf_resp.headers["content-type"] == "application/pdf"
    assert pdf_resp.content.startswith(b"%PDF")

    reader = pypdf.PdfReader(io.BytesIO(pdf_resp.content))
    assert len(reader.pages) >= 5
    full_text = "".join(page.extract_text() or "" for page in reader.pages)
    assert "10.0" in full_text
    assert "Multi-Storey Architectural Dossier" in full_text
    assert "10.1" in full_text
    assert "10.2" in full_text
    assert "10.3" in full_text
    assert "10.4" in full_text

    # 2. Test /api/report with multi_storey floor plan payload
    json_resp = client.post("/api/generate-floorplan", json=fp_payload)
    assert json_resp.status_code == 200
    fp_json = json_resp.json()
    assert "multi_storey" in fp_json
    assert len(fp_json["multi_storey"]["floors"]) == 4

    analyze_resp = client.post("/api/analyze", json={
        "latitude": 12.9716,
        "longitude": 77.5946,
        "built_up_area_sqft": 4000.0,
        "quality_grade": "premium",
        "building_typology": "T2_FAMILY_APARTMENT",
        "floors": 4,
        "ai_provider": "mock"
    })
    analysis_data = analyze_resp.json()

    report_resp = client.post("/api/report", json={
        "analysis_data": analysis_data,
        "floor_plan": fp_json
    })
    assert report_resp.status_code == 200
    assert report_resp.headers["content-type"] == "application/pdf"
    assert report_resp.content.startswith(b"%PDF")

    rep_reader = pypdf.PdfReader(io.BytesIO(report_resp.content))
    rep_text = "".join(page.extract_text() or "" for page in rep_reader.pages)
    assert "Multi-Storey Architectural Dossier & Core Stacking Analysis" in rep_text
    assert "Sheet 10.1" in rep_text
    assert "100% Locked" in rep_text or "Vertical Cores Locked" in rep_text


def test_llm_metadata_cannot_override_deterministic_scores(mock_external_http):
    """
    AI adapters narrate only. A malicious/hallucinating
    LLM metadata block must never change feasibility_score, cost_breakdown, or
    vastu_compliance - those fields always mirror the deterministic engines.
    """
    resp = client.post("/api/analyze", json={
        "latitude": 12.9716,
        "longitude": 77.5946,
        "built_up_area_sqft": 2000.0,
        "quality_grade": "standard",
        "floors": 1,
        "ai_provider": "mock"
    })
    assert resp.status_code == 200
    data = resp.json()

    # feasibility_score must equal the deterministic MCDA score
    assert data["feasibility_score"] == int(round(data["overall_suitability_score"]))

    # cost/vastu blocks must equal the deterministic engines
    assert data["cost_breakdown"] == data["cost_estimate"]
    assert data["vastu_compliance"] == data["vastu_advisory"]


def test_analyze_rejects_self_intersecting_boundary(mock_external_http):
    """Bow-tie polygons are rejected (422), not silently accepted."""
    payload = {
        "latitude": 12.9716,
        "longitude": 77.5946,
        "built_up_area_sqft": 1500.0,
        "quality_grade": "standard",
        "floors": 1,
        "ai_provider": "mock",
        "boundary": {
            # Asymmetric bow-tie: shoelace area is 150 m2 (>= 36), all edges
            # >= 1 m, but the outline genuinely crosses itself.
            "vertices": [
                {"x": 0.0, "y": 0.0},
                {"x": 30.0, "y": 10.0},
                {"x": 30.0, "y": 0.0},
                {"x": 0.0, "y": 20.0},
            ],
            "origin_lat": 12.9716,
            "origin_lon": 77.5946,
            "shape_type": "irregular",
            "area_sqm": 150.0,
            "perimeter_m": 97.7,
            "source": "trace",
            "frontage_edge_index": None,
        },
    }
    resp = client.post("/api/analyze", json=payload)
    assert resp.status_code == 422
    assert "self-intersecting" in resp.json()["detail"]


def test_report_endpoint_rejects_invalid_payload(mock_external_http):
    """/api/report validates payload structure instead of rendering garbage."""
    # Non-numeric latitude in coordinates
    resp1 = client.post("/api/report", json={
        "analysis_data": {
            "coordinates": {"latitude": "12.5; DROP TABLE", "longitude": 77.59},
            "overall_suitability_score": 80.0,
        }
    })
    assert resp1.status_code == 422

    # Non-numeric overall_suitability_score
    resp2 = client.post("/api/report", json={
        "analysis_data": {
            "coordinates": {"latitude": 12.5, "longitude": 77.59},
            "overall_suitability_score": "excellent",
        }
    })
    assert resp2.status_code == 422

    # Out-of-range latitude
    resp3 = client.post("/api/report", json={
        "analysis_data": {
            "coordinates": {"latitude": 999.0, "longitude": 77.59},
            "overall_suitability_score": 80.0,
        }
    })
    assert resp3.status_code == 422

    # Non-object analysis_data
    resp4 = client.post("/api/report", json={"analysis_data": [1, 2, 3]})
    assert resp4.status_code == 422


def test_rate_limiter_prunes_idle_ips():
    """Idle IP buckets are removed so the history map cannot grow unboundedly."""
    from app.main import check_rate_limit, _client_request_history, _analysis_limiter

    target_ip = "98.76.54.32"
    idle_ip = "11.22.33.44"
    # Reset the prune gate so this test's call definitely sweeps
    _analysis_limiter._last_prune = 0.0
    # Age both buckets beyond the window
    _client_request_history[target_ip] = [time.time() - 3600.0]
    _client_request_history[idle_ip] = [time.time() - 3600.0]

    check_rate_limit(target_ip)  # triggers global prune, then a fresh visit

    # The unrelated idle bucket must be gone entirely
    assert idle_ip not in _client_request_history
    # The target bucket was re-created by the fresh visit (only fresh timestamps)
    fresh = _client_request_history[target_ip]
    assert fresh and all(time.time() - t < 60.0 for t in fresh)


def test_client_ip_trusted_proxy_verification():
    """Verify that unverified direct client connections cannot spoof X-Forwarded-For."""
    from unittest.mock import MagicMock
    from app.main import _client_ip

    # 1. Untrusted direct client IP should NOT honor X-Forwarded-For
    req_untrusted = MagicMock()
    req_untrusted.client.host = "203.0.113.195"
    req_untrusted.headers = {"x-forwarded-for": "10.0.0.1"}
    assert _client_ip(req_untrusted) == "203.0.113.195"

    # 2. Trusted proxy (e.g. 127.0.0.1) DOES honor X-Forwarded-For
    req_trusted = MagicMock()
    req_trusted.client.host = "127.0.0.1"
    req_trusted.headers = {"x-forwarded-for": "198.51.100.22, 127.0.0.1"}
    assert _client_ip(req_trusted) == "198.51.100.22"


def test_cors_origins_json_array_parsing():
    """Verify that CORS_ORIGINS parses JSON array syntax without leaving quotes or brackets."""
    from app.config import _parse_cors_origins

    raw_json = '["https://buildwise.yourdomain.com", "https://app.yourdomain.com"]'
    parsed = _parse_cors_origins(raw_json)
    assert parsed == ["https://buildwise.yourdomain.com", "https://app.yourdomain.com"]

    raw_single_quotes = "['https://example.com']"
    parsed_single = _parse_cors_origins(raw_single_quotes)
    assert parsed_single == ["https://example.com"]


def test_cors_vercel_origin_allowed():
    """Verify that explicitly allowlisted origins pass preflight with credentials."""
    from fastapi import FastAPI
    from fastapi.middleware.cors import CORSMiddleware
    from app.config import Settings

    # Default Settings.CORS_ORIGIN_REGEX must be disabled (no permissive Vercel wildcard).
    # Evaluate config.py freshly with CORS_ORIGIN_REGEX unset so class-import caching cannot mask it.
    import os
    import runpy
    from pathlib import Path
    from unittest.mock import patch as _patch
    with _patch.dict(os.environ, {}, clear=False):
        os.environ.pop("CORS_ORIGIN_REGEX", None)
        with _patch("dotenv.load_dotenv"):
            fresh_cfg = runpy.run_path(str(Path(__file__).resolve().parents[2] / "app" / "config.py"))
        assert fresh_cfg["Settings"].CORS_ORIGIN_REGEX is None

    # Current app allows explicitly configured localhost origin
    c = TestClient(app)
    resp_local = c.options(
        "/api/floorplan/remediation",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert resp_local.status_code == 200
    assert resp_local.headers.get("access-control-allow-origin") == "http://localhost:5173"
    assert resp_local.headers.get("access-control-allow-credentials") == "true"

    # Explicit production origin works when listed in CORS_ORIGINS
    mini = FastAPI()
    mini.add_middleware(
        CORSMiddleware,
        allow_origins=["https://buildwise-studio.vercel.app"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    mini.post("/api/floorplan/remediation")(lambda: {"ok": True})
    c_prod = TestClient(mini)
    resp = c_prod.options(
        "/api/floorplan/remediation",
        headers={
            "Origin": "https://buildwise-studio.vercel.app",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert resp.status_code == 200
    assert resp.headers.get("access-control-allow-origin") == "https://buildwise-studio.vercel.app"
    assert resp.headers.get("access-control-allow-credentials") == "true"


@pytest.mark.parametrize(
    "evil_origin",
    [
        "https://buildwise-evil-attacker.vercel.app",
        "https://buildwise-studio-phish.vercel.app",
        "https://buildwise.vercel.app.evil.com",
        "https://buildwise-studio.vercel.app:8443",
        "null",
        "not-a-url",
    ],
)
def test_cors_and_csrf_reject_untrusted_origins(evil_origin):
    """BW-AUD-01 regression: untrusted lookalike Vercel subdomains/origins must fail CORS and CSRF."""
    c = TestClient(app)
    # 1. Credentialed CORS preflight must NOT echo the untrusted origin
    preflight = c.options(
        "/api/projects",
        headers={
            "Origin": evil_origin,
            "Access-Control-Request-Method": "DELETE",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert preflight.headers.get("access-control-allow-origin") != evil_origin

    # 2. Cookie-authenticated mutation must be blocked with 403 by CSRF guard
    c.cookies.set("better-auth.session_token", "fake-session-token")
    try:
        mut = c.post(
            "/api/projects",
            json={"name": "csrf"},
            headers={"Origin": evil_origin},
        )
    finally:
        c.cookies.clear()
    assert mut.status_code == 403
    assert "CSRF" in mut.json()["detail"]


def test_csrf_regex_uses_fullmatch():
    """BW-AUD-01 regression: an unanchored CORS_ORIGIN_REGEX must not match suffix lookalikes."""
    import re
    import app.main as main_mod
    from unittest.mock import MagicMock

    orig = main_mod._CORS_ORIGIN_REGEX_COMPILED
    try:
        main_mod._CORS_ORIGIN_REGEX_COMPILED = re.compile(r"^https://preview\.buildwise\.app")
        req = MagicMock()
        req.base_url = "https://api.buildwise.app/"
        assert main_mod._is_trusted_csrf_origin("https://preview.buildwise.app", req) is True
        assert main_mod._is_trusted_csrf_origin("https://preview.buildwise.app.evil.com", req) is False
    finally:
        main_mod._CORS_ORIGIN_REGEX_COMPILED = orig


def test_request_body_size_limit_rejection():
    """Verify that oversized requests are rejected with HTTP 413."""
    from app.main import MAX_REQUEST_BODY_BYTES

    c = TestClient(app)

    # 1. Header-based rejection (Content-Length > MAX_REQUEST_BODY_BYTES)
    oversized_length = MAX_REQUEST_BODY_BYTES + 1024
    resp = c.post(
        "/api/analyze",
        headers={"content-length": str(oversized_length)},
        content=b"x"
    )
    assert resp.status_code == 413
    assert "Request body too large" in resp.json()["detail"]

    # 2. Streaming rejection when chunks exceed MAX_REQUEST_BODY_BYTES
    import app.main as main_mod
    original_max = main_mod.MAX_REQUEST_BODY_BYTES
    try:
        main_mod.MAX_REQUEST_BODY_BYTES = 500
        def chunk_generator():
            for _ in range(5):
                yield b"A" * 200

        resp_stream = c.post(
            "/api/analyze",
            content=chunk_generator(),
            headers={"transfer-encoding": "chunked"}
        )
        assert resp_stream.status_code == 413
        assert "Request body exceeds maximum size limit" in resp_stream.json()["detail"]
    finally:
        main_mod.MAX_REQUEST_BODY_BYTES = original_max


def test_app_lifespan_startup_and_shutdown(isolated_db):
    """Ensure the FastAPI lifespan context manager starts up and shuts down cleanly."""
    with TestClient(app) as test_client:
        resp = test_client.get("/api/health")
        assert resp.status_code == 200
        assert resp.json()["status"] == "healthy"
