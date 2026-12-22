"""
site_design_context.py — Unified Site, Environmental & Regulatory Context Schemas
==================================================================================
Connects verified geospatial/environmental telemetry from ``/api/analyze`` and
jurisdiction/override regulatory rules directly into the blueprint engine with
strict provenance tags (VERIFIED_DCR / USER_OVERRIDE / ASSUMED_NBC_BASELINE /
MEASURED / ASSUMED). Never fabricates missing environmental or legal data.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field

DataConfidence = Literal["measured", "derived", "assumed", "unavailable"]
RegulatoryProvenance = Literal["VERIFIED_DCR", "USER_OVERRIDE", "ASSUMED_NBC_BASELINE"]


class RegulatoryProfile(BaseModel):
    """Applicable building bylaw parameters with explicit source provenance."""

    profile_id: str = "nbc_2016_baseline"
    jurisdiction: str = "National Building Code 2016 (Default Baseline)"
    zoning_district: Optional[str] = None
    provenance: RegulatoryProvenance = "ASSUMED_NBC_BASELINE"
    far_limit: float = Field(default=2.5, ge=0.25, le=15.0)
    ground_coverage_limit: float = Field(default=0.60, ge=0.10, le=0.95)
    max_height_m: Optional[float] = Field(default=15.0, ge=3.0, le=200.0)
    max_storeys_permitted: Optional[int] = Field(default=None, ge=1, le=50)
    front_setback_m: Optional[float] = Field(default=None, ge=0.0, le=30.0)
    rear_setback_m: Optional[float] = Field(default=None, ge=0.0, le=30.0)
    side_setback_m: Optional[float] = Field(default=None, ge=0.0, le=30.0)
    road_width_m: Optional[float] = Field(default=None, ge=2.0, le=100.0)
    source_citation: str = (
        "NBC 2016 Part 3 baseline heuristic — verify exact municipal DCR/bylaws "
        "with the local planning authority before permit submission."
    )
    is_legally_verified: bool = False


class EnvironmentalContext(BaseModel):
    """Available microclimate, terrain, and hazard context for passive design."""

    temperature_max_c: Optional[float] = None
    temperature_min_c: Optional[float] = None
    annual_precipitation_mm: Optional[float] = None
    climate_zone: Optional[Literal["hot_dry", "warm_humid", "temperate", "composite", "cold"]] = None
    prevailing_wind_deg: Optional[float] = Field(default=None, ge=0.0, le=360.0)
    solar_axis_deg: Optional[float] = Field(default=None, ge=0.0, le=360.0)
    wind_speed_kmh: Optional[float] = None
    elevation_m: Optional[float] = None
    slope_pct: Optional[float] = None
    seismic_zone: Optional[str] = None
    flood_pressure: Optional[Literal["low", "moderate", "high"]] = None
    climate_confidence: DataConfidence = "unavailable"
    terrain_confidence: DataConfidence = "unavailable"
    hazard_confidence: DataConfidence = "unavailable"


class SiteDesignContext(BaseModel):
    """Canonical site context attached to FloorPlanRequest and persisted with versions."""

    latitude: Optional[float] = Field(default=None, ge=-90.0, le=90.0)
    longitude: Optional[float] = Field(default=None, ge=-180.0, le=180.0)
    formatted_address: Optional[str] = None
    frontage_edge_index: Optional[int] = Field(default=None, ge=0)
    frontage_side: Optional[Literal["N", "E", "S", "W"]] = None
    frontage_source: Literal["user_confirmed", "road_detected", "assumed_default"] = "assumed_default"
    road_bearing_deg: Optional[float] = Field(default=None, ge=0.0, le=360.0)
    road_distance_m: Optional[float] = Field(default=None, ge=0.0)
    top_vastu_entrances: List[str] = Field(default_factory=list)
    environment: EnvironmentalContext = Field(default_factory=EnvironmentalContext)
    regulatory: RegulatoryProfile = Field(default_factory=RegulatoryProfile)
    source_notes: List[str] = Field(default_factory=list)

    def resolved_frontage_side(self) -> Literal["N", "E", "S", "W"]:
        if self.frontage_side in ("N", "E", "S", "W"):
            return self.frontage_side
        if self.road_bearing_deg is not None:
            from app.services.floorplan.coordinates import bearing_to_cardinal_side

            return bearing_to_cardinal_side(self.road_bearing_deg, default="N")
        if self.top_vastu_entrances:
            first = str(self.top_vastu_entrances[0]).upper()
            word_match = re.search(r"\b(NORTH|EAST|SOUTH|WEST)\b", first)
            if word_match:
                return word_match.group(1)[0]  # type: ignore[return-value]
            tok = re.match(r"^(NE|NW|SE|SW|N|E|S|W)\b", first.strip())
            if tok:
                return tok.group(1)[0]  # type: ignore[return-value]
        return "N"

    def compact_fingerprint(self) -> Dict[str, Any]:
        """Stable JSON-serializable subset for cache keys."""
        return {
            "lat": round(self.latitude, 4) if self.latitude is not None else None,
            "lon": round(self.longitude, 4) if self.longitude is not None else None,
            "frontage_edge": self.frontage_edge_index,
            "frontage_side": self.resolved_frontage_side(),
            "frontage_source": self.frontage_source,
            "solar_axis": round(self.environment.solar_axis_deg, 1) if self.environment.solar_axis_deg is not None else None,
            "wind_deg": round(self.environment.prevailing_wind_deg, 1) if self.environment.prevailing_wind_deg is not None else None,
            "climate_zone": self.environment.climate_zone,
            "flood_pressure": self.environment.flood_pressure,
            "seismic_zone": self.environment.seismic_zone,
            "reg_id": self.regulatory.profile_id,
            "reg_prov": self.regulatory.provenance,
            "far_limit": self.regulatory.far_limit,
            "cov_limit": self.regulatory.ground_coverage_limit,
            "setbacks": [
                self.regulatory.front_setback_m,
                self.regulatory.rear_setback_m,
                self.regulatory.side_setback_m,
            ],
        }
