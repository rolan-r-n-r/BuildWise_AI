"""BW-003 regression: BlueprintViewer PDF export fidelity for polygonal & rectangular plots."""
from fastapi.testclient import TestClient

from app.main import app


def test_bw003_pdf_export_preserves_polygonal_and_rectangular_plans_without_resolving(monkeypatch):
    client = TestClient(app)

    # 1. Solve a real L-shaped polygonal plot with custom coordinates & coverage
    poly_req = {
        "plot_width_m": 14.0,
        "plot_depth_m": 16.0,
        "floors": 1,
        "building_typology": "residential_single",
        "ground_coverage_ratio": 0.45,
        "vastu_strictness": "medium",
        "required_rooms": ["living", "kitchen", "master_bed", "bath_1", "study"],
        "ai_provider": "mock",
        "latitude": 13.0827,
        "longitude": 80.2707,
        "plot_polygon": {
            "vertices": [
                [0.0, 0.0],
                [14.0, 0.0],
                [14.0, 9.0],
                [8.0, 9.0],
                [8.0, 16.0],
                [0.0, 16.0],
            ],
            "shape_type": "l_shape",
            "area_sqm": 170.0,
            "perimeter_m": 60.0,
            "bounding_box": [0.0, 0.0, 14.0, 16.0],
            "is_regular_rectangle": False,
        },
    }
    solved_poly_resp = client.post("/api/generate-floorplan", json=poly_req)
    assert solved_poly_resp.status_code == 200, solved_poly_resp.text
    solved_poly = solved_poly_resp.json()

    # 2. Solve a rectangular plot with DIFFERENT coverage / rooms on same 14x16 dims
    rect_req = {
        "plot_width_m": 14.0,
        "plot_depth_m": 16.0,
        "floors": 2,
        "building_typology": "residential_single",
        "ground_coverage_ratio": 0.60,
        "vastu_strictness": "high",
        "required_rooms": ["living", "kitchen", "master_bed", "bath_1", "stairs"],
        "ai_provider": "mock",
        "latitude": 13.0827,
        "longitude": 80.2707,
    }
    solved_rect_resp = client.post("/api/generate-floorplan", json=rect_req)
    assert solved_rect_resp.status_code == 200, solved_rect_resp.text
    solved_rect = solved_rect_resp.json()

    # 3. Guard: direct PDF export with exported_plan MUST NOT call solve_with_escalation again
    import app.services.floorplan.strategy_escalation as esc_mod

    def _forbid_resolve(*args, **kwargs):
        raise AssertionError("solve_with_escalation must NOT be re-invoked when exported_plan is supplied")

    monkeypatch.setattr(esc_mod, "solve_with_escalation", _forbid_resolve)

    captured_calls = []
    from app.services import report_service as rs

    orig_gen = rs.generate_pdf_report_with_cache

    def _spy_pdf(analysis_data, **kwargs):
        captured_calls.append({"analysis_data": analysis_data, "kwargs": kwargs})
        return orig_gen(analysis_data, **kwargs)

    monkeypatch.setattr("app.main.generate_pdf_report_with_cache", _spy_pdf)

    poly_pdf_payload = {
        **poly_req,
        "formatted_address": "Adyar Custom Polygon, Chennai",
        "multi_storey": solved_poly.get("multi_storey"),
        "exported_plan": solved_poly,
    }
    pdf_poly = client.post("/api/generate-floorplan?format=pdf", json=poly_pdf_payload)
    assert pdf_poly.status_code == 200, pdf_poly.text
    assert pdf_poly.headers["content-type"] == "application/pdf"
    assert len(pdf_poly.content) > 1000
    assert pdf_poly.headers.get("x-buildwise-report-cache") == "miss"

    call1 = captured_calls[-1]
    assert call1["analysis_data"]["coordinates"] == {"latitude": 13.0827, "longitude": 80.2707}
    assert call1["analysis_data"]["formatted_address"] == "Adyar Custom Polygon, Chennai"
    fp1 = call1["kwargs"]["floor_plan"]
    assert fp1["plot_polygon"]["shape_type"] == "l_shape"
    assert fp1["plan_verdict"] == solved_poly["plan_verdict"]
    assert fp1["warnings"] == solved_poly["warnings"]

    # 4. Exporting rectangular plot must NOT collide with poly PDF cache even if same dims/seed
    rect_pdf_payload = {
        **rect_req,
        "formatted_address": "Adyar Rectangular Plot, Chennai",
        "multi_storey": solved_rect.get("multi_storey"),
        "exported_plan": solved_rect,
    }
    pdf_rect = client.post("/api/generate-floorplan?format=pdf", json=rect_pdf_payload)
    assert pdf_rect.status_code == 200, pdf_rect.text
    assert pdf_rect.headers["content-type"] == "application/pdf"
    assert pdf_rect.headers.get("x-buildwise-report-cache") == "miss"

    call2 = captured_calls[-1]
    assert call2["kwargs"]["cache_key_data"]["floor_plan_hash"] != call1["kwargs"]["cache_key_data"]["floor_plan_hash"]
    fp2 = call2["kwargs"]["floor_plan"]
    assert fp2["multi_storey"]["total_storeys"] == 2
    assert fp2["plan_verdict"] == solved_rect["plan_verdict"]
