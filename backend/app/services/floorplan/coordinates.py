"""
coordinates.py — Canonical Coordinate Frame & Compass Utilities for BuildWise
=============================================================================
Documents and enforces the exact spatial coordinate frames across BuildWise so
site geometry, floor partitioning, Vastu zoning, and rendering never disagree:

1. ENU Frame (World / Site / Drawing IR / ReportLab PDF):
   - Origin (0, 0): South-West corner of local bounding box (or tangent origin).
   - +X axis: East  (increasing eastward).
   - +Y axis: North (increasing northward).
   - Therefore y = min_y is SOUTH, y = max_y is NORTH.

2. Model Frame (Single-Rect Floor Plate / SpatialGrid / MultiFloorRoomRectangle):
   - Origin (0, 0): North-West corner of the building envelope.
   - +X axis: East  (increasing eastward).
   - +Y axis: South (increasing southward, matching SpatialGrid row 0 = North).
   - Converted ONCE to ENU at the Drawing IR boundary:
       y_enu = env_depth_m - (y_model + depth_m)

3. SVG Frame (Web Viewport):
   - Canvas origin at top-left, +Y downward.
   - Converted ONCE from ENU at SVG emission:
       y_svg = margin_y + (env_depth_m - y_enu) * scale_px

Multi-wing plots in ``site_geometry.py`` already operate directly in ENU.
All helpers below are pure, deterministic, and side-effect free.
"""
from __future__ import annotations

import math
from typing import Dict, List, Literal, Optional, Tuple

CardinalSide = Literal["N", "E", "S", "W"]
CoordinateFrame = Literal["enu_y_up", "model_y_down"]

OPPOSITE_SIDE: Dict[str, CardinalSide] = {"N": "S", "S": "N", "E": "W", "W": "E"}


def model_to_enu_y(y_model: float, depth_m: float, env_depth_m: float) -> float:
    """Convert a rectangle's top-left Y (model Y-down) to bottom-left Y (ENU Y-up)."""
    return round(float(env_depth_m) - (float(y_model) + float(depth_m)), 4)


def enu_to_model_y(y_enu: float, depth_m: float, env_depth_m: float) -> float:
    """Convert a rectangle's bottom-left Y (ENU Y-up) to top-left Y (model Y-down)."""
    return round(float(env_depth_m) - (float(y_enu) + float(depth_m)), 4)


def model_point_to_enu_y(y_model: float, env_depth_m: float) -> float:
    """Convert a point Y coordinate from model Y-down to ENU Y-up."""
    return round(float(env_depth_m) - float(y_model), 4)


def enu_point_to_model_y(y_enu: float, env_depth_m: float) -> float:
    """Convert a point Y coordinate from ENU Y-up to model Y-down."""
    return round(float(env_depth_m) - float(y_enu), 4)


def model_rect_to_enu(
    x: float,
    y_model: float,
    width_m: float,
    depth_m: float,
    env_depth_m: float,
) -> Tuple[float, float, float, float]:
    """Convert (x, y, w, d) rectangle from model Y-down to ENU Y-up."""
    return (round(float(x), 4), model_to_enu_y(y_model, depth_m, env_depth_m), round(float(width_m), 4), round(float(depth_m), 4))


def enu_rect_to_model(
    x: float,
    y_enu: float,
    width_m: float,
    depth_m: float,
    env_depth_m: float,
) -> Tuple[float, float, float, float]:
    """Convert (x, y, w, d) rectangle from ENU Y-up to model Y-down."""
    return (round(float(x), 4), enu_to_model_y(y_enu, depth_m, env_depth_m), round(float(width_m), 4), round(float(depth_m), 4))


def zone_from_enu_rect(
    x: float,
    y_enu: float,
    width_m: float,
    depth_m: float,
    env_width_m: float,
    env_depth_m: float,
    *,
    min_x: float = 0.0,
    min_y: float = 0.0,
) -> str:
    """Compute 9-zone Vastu quadrant string (N/NE/E/SE/S/SW/W/NW/CENTER) in ENU Y-up."""
    fx = ((float(x) + float(width_m) / 2.0) - float(min_x)) / max(float(env_width_m), 0.01)
    fy = ((float(y_enu) + float(depth_m) / 2.0) - float(min_y)) / max(float(env_depth_m), 0.01)
    ns = "N" if fy >= 0.63 else ("S" if fy <= 0.37 else "")
    ew = "E" if fx >= 0.63 else ("W" if fx <= 0.37 else "")
    if not ns and not ew:
        return "CENTER"
    return f"{ns}{ew}" if ns and ew else (ns or ew)


def zone_from_model_rect(
    x: float,
    y_model: float,
    width_m: float,
    depth_m: float,
    env_width_m: float,
    env_depth_m: float,
) -> str:
    """Compute 9-zone Vastu quadrant string from a model Y-down rectangle.

    Converts the rectangle to ENU Y-up first so model space and site space
    always agree on North vs South.
    """
    ex, ey, ew, ed = model_rect_to_enu(x, y_model, width_m, depth_m, env_depth_m)
    return zone_from_enu_rect(ex, ey, ew, ed, env_width_m, env_depth_m)


def bearing_to_cardinal_side(bearing_deg: Optional[float], default: CardinalSide = "N") -> CardinalSide:
    """Map an outward azimuth bearing (0=N, 90=E, 180=S, 270=W) to nearest cardinal edge."""
    if bearing_deg is None or not math.isfinite(bearing_deg):
        return default
    b = float(bearing_deg) % 360.0
    if b >= 315.0 or b < 45.0:
        return "N"
    if 45.0 <= b < 135.0:
        return "E"
    if 135.0 <= b < 225.0:
        return "S"
    return "W"


def frontage_edge_cardinal_enu(
    vertices: List[Tuple[float, float]],
    frontage_edge_index: Optional[int],
) -> Optional[Tuple[CardinalSide, float]]:
    """Compute outward normal cardinal side and azimuth (0=N clockwise) of a polygon edge in ENU.

    Assumes CCW polygon winding (guaranteed by ``validate_and_canonicalize_polygon``).
    For a CCW edge vector (dx, dy), the outward normal is (dy, -dx).
    """
    if frontage_edge_index is None or not vertices or len(vertices) < 3:
        return None
    n = len(vertices)
    idx = int(frontage_edge_index) % n
    p1 = vertices[idx]
    p2 = vertices[(idx + 1) % n]
    dx = float(p2[0]) - float(p1[0])
    dy = float(p2[1]) - float(p1[1])
    if math.hypot(dx, dy) < 1e-6:
        return None
    # Outward normal for CCW winding in ENU Y-up
    nx, ny = dy, -dx
    azimuth = (math.degrees(math.atan2(nx, ny)) + 360.0) % 360.0
    return bearing_to_cardinal_side(azimuth), round(azimuth, 1)


def boundary_y_of_cardinal_edge(
    side: CardinalSide,
    env_depth_m: float,
    frame: CoordinateFrame = "model_y_down",
) -> float:
    """Return the Y coordinate of a North or South envelope edge in the chosen frame."""
    if frame == "enu_y_up":
        return float(env_depth_m) if side == "N" else 0.0
    # model_y_down
    return 0.0 if side == "N" else float(env_depth_m)


def verify_room_zone_enu_alignment(
    room_x: float,
    room_y: float,
    room_w: float,
    room_d: float,
    declared_zone: str,
    env_w: float,
    env_d: float,
    *,
    frame: CoordinateFrame = "model_y_down",
) -> bool:
    """Check whether a room's declared compass zone matches its geometric position.

    Returns True if exact match or adjacent quadrant (center/shared edge tolerance);
    False when North and South are strictly inverted (e.g., declared N in S band).
    """
    z_decl = str(declared_zone or "").upper().strip()
    if not z_decl or z_decl in ("CENTER", "BRAHMASTHANA"):
        return True
    actual = (
        zone_from_enu_rect(room_x, room_y, room_w, room_d, env_w, env_d)
        if frame == "enu_y_up"
        else zone_from_model_rect(room_x, room_y, room_w, room_d, env_w, env_d)
    )
    if actual == "CENTER":
        return True
    if "N" in z_decl and "S" in actual:
        return False
    if "S" in z_decl and "N" in actual:
        return False
    return True
