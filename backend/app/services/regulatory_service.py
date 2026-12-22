"""
regulatory_service.py — Transparent Jurisdiction & Override Regulatory Profile Resolver
=======================================================================================
Resolves applicable FAR, ground coverage, height, and setback parameters with
strict provenance:
- ``USER_OVERRIDE``        : explicit user-supplied bylaw values from local plan.
- ``VERIFIED_DCR``         : placeholder for externally synced official municipal DCR
                             datasets (NONE shipped in repo; we never fabricate
                             legally binding municipal rules as VERIFIED).
- ``ASSUMED_NBC_BASELINE`` : transparent NBC 2016 indicative reference profiles
                             keyed by broad Indian regional baseline / plot size.

IMPORTANT: Indicative regional baselines are ALWAYS labelled
``ASSUMED_NBC_BASELINE`` with ``is_legally_verified=False`` so users are never
misled into believing an assumed number is a legally certified permit limit.
"""
from __future__ import annotations

import re
from typing import Optional

from app.schemas.site_design_context import EnvironmentalContext, RegulatoryProfile

# Indicative baseline profiles (NOT legally certified DCRs — always marked ASSUMED_NBC_BASELINE).
_INDICATIVE_CITY_PROFILES = [
    {
        "profile_id": "in_bengaluru_indicative",
        "match_keywords": ("bengaluru", "bangalore"),
        "jurisdiction": "Bengaluru (BBMP Indicative Baseline — Verify Locally)",
        "far_limit": 1.75,
        "ground_coverage_limit": 0.65,
        "max_height_m": 11.5,
        "front_setback_m": 3.0,
        "rear_setback_m": 1.5,
        "side_setback_m": 1.2,
        "source_citation": (
            "Indicative reference based on typical Bengaluru RMP 2015 residential plot bands. "
            "NOT legally verified — confirm exact plot zoning, road width, and FAR with BBMP/BDA."
        ),
    },
    {
        "profile_id": "in_delhi_indicative",
        "match_keywords": ("delhi", "new delhi"),
        "jurisdiction": "Delhi NCT (MPD Indicative Baseline — Verify Locally)",
        "far_limit": 2.00,
        "ground_coverage_limit": 0.66,
        "max_height_m": 15.0,
        "front_setback_m": 3.0,
        "rear_setback_m": 2.0,
        "side_setback_m": 1.2,
        "source_citation": (
            "Indicative reference based on typical Delhi MPD residential plot norms. "
            "NOT legally verified — confirm exact category/plot size with MCD/DDA."
        ),
    },
    {
        "profile_id": "in_mumbai_indicative",
        "match_keywords": ("mumbai", "thane", "navi mumbai"),
        "jurisdiction": "Mumbai / MMR (DCPR Indicative Baseline — Verify Locally)",
        "far_limit": 2.00,
        "ground_coverage_limit": 0.50,
        "max_height_m": 18.0,
        "front_setback_m": 3.0,
        "rear_setback_m": 2.0,
        "side_setback_m": 1.5,
        "source_citation": (
            "Indicative reference based on typical Mumbai DCPR residential norms. "
            "NOT legally verified — confirm exact plot zoning, FSI incentives, and road width with BMC."
        ),
    },
    {
        "profile_id": "in_pune_maharashtra_indicative",
        "match_keywords": ("pune", "nagpur", "nashik", "maharashtra"),
        "jurisdiction": "Maharashtra (UDCPR Indicative Baseline — Verify Locally)",
        "far_limit": 1.80,
        "ground_coverage_limit": 0.55,
        "max_height_m": 15.0,
        "front_setback_m": 3.0,
        "rear_setback_m": 1.5,
        "side_setback_m": 1.5,
        "source_citation": (
            "Indicative reference based on typical Maharashtra UDCPR residential norms. "
            "NOT legally verified — confirm exact road width and zoning with the local ULB."
        ),
    },
    {
        "profile_id": "in_hyderabad_indicative",
        "match_keywords": ("hyderabad", "secunderabad", "telangana"),
        "jurisdiction": "Hyderabad (GHMC Indicative Baseline — Verify Locally)",
        "far_limit": 2.25,
        "ground_coverage_limit": 0.60,
        "max_height_m": 15.0,
        "front_setback_m": 2.5,
        "rear_setback_m": 1.5,
        "side_setback_m": 1.2,
        "source_citation": (
            "Indicative reference based on typical Telangana GO 168 residential norms. "
            "NOT legally verified — confirm exact plot size and road width with GHMC/HMDA."
        ),
    },
    {
        "profile_id": "in_chennai_indicative",
        "match_keywords": ("chennai", "tamil nadu"),
        "jurisdiction": "Chennai (TNCDBR Indicative Baseline — Verify Locally)",
        "far_limit": 2.00,
        "ground_coverage_limit": 0.65,
        "max_height_m": 12.0,
        "front_setback_m": 1.5,
        "rear_setback_m": 1.5,
        "side_setback_m": 1.0,
        "source_citation": (
            "Indicative reference based on typical TNCDBR residential norms. "
            "NOT legally verified — confirm exact plot zoning and road width with CMDA/GCC."
        ),
    },
]


def classify_climate_zone(
    temp_max_c: Optional[float],
    temp_min_c: Optional[float],
    annual_precip_mm: Optional[float],
) -> Optional[str]:
    """Classify broad Indian ECBC/NBC climate zone from real climate metrics.

    Returns None when insufficient telemetry exists (never invents a zone).
    """
    if temp_max_c is None or annual_precip_mm is None:
        return None
    precip = annual_precip_mm
    if temp_max_c <= 22.0:
        return "cold"
    if temp_max_c >= 36.0 and precip < 600.0:
        return "hot_dry"
    if precip >= 1500.0:
        return "warm_humid"
    if temp_max_c >= 33.0:
        return "composite"
    return "temperate"


def build_environmental_context(
    *,
    solar_axis_deg: Optional[float] = None,
    prevailing_wind_deg: Optional[float] = None,
    temperature_max_c: Optional[float] = None,
    temperature_min_c: Optional[float] = None,
    annual_precipitation_mm: Optional[float] = None,
    wind_speed_kmh: Optional[float] = None,
    elevation_m: Optional[float] = None,
    slope_pct: Optional[float] = None,
    seismic_zone: Optional[str] = None,
    flood_pressure: Optional[str] = None,
    climate_is_fallback: bool = True,
    terrain_is_fallback: bool = True,
    hazard_is_fallback: bool = True,
) -> EnvironmentalContext:
    zone = classify_climate_zone(temperature_max_c, temperature_min_c, annual_precipitation_mm)
    return EnvironmentalContext(
        temperature_max_c=temperature_max_c,
        temperature_min_c=temperature_min_c,
        annual_precipitation_mm=annual_precipitation_mm,
        climate_zone=zone,  # type: ignore[arg-type]
        prevailing_wind_deg=prevailing_wind_deg,
        solar_axis_deg=solar_axis_deg,
        wind_speed_kmh=wind_speed_kmh,
        elevation_m=elevation_m,
        slope_pct=slope_pct,
        seismic_zone=seismic_zone,
        flood_pressure=flood_pressure if flood_pressure in ("low", "moderate", "high") else None,  # type: ignore[arg-type]
        climate_confidence=(
            "unavailable"
            if all(
                v is None
                for v in (
                    temperature_max_c,
                    temperature_min_c,
                    annual_precipitation_mm,
                    prevailing_wind_deg,
                    wind_speed_kmh,
                    solar_axis_deg,
                )
            )
            else ("assumed" if climate_is_fallback else "measured")
        ),
        terrain_confidence=(
            "unavailable" if elevation_m is None and slope_pct is None
            else ("assumed" if terrain_is_fallback else "measured")
        ),
        hazard_confidence=(
            "unavailable" if seismic_zone is None and flood_pressure is None
            else ("assumed" if hazard_is_fallback else "measured")
        ),
    )


def resolve_regulatory_profile(
    *,
    formatted_address: Optional[str] = None,
    user_override: Optional[RegulatoryProfile] = None,
    ground_coverage_ratio: Optional[float] = None,
    typology: str = "T1_SINGLE_FAMILY",
) -> RegulatoryProfile:
    """Resolve the active RegulatoryProfile with transparent provenance.

    Precedence: explicit ``USER_OVERRIDE`` -> indicative regional baseline
    (labelled ``ASSUMED_NBC_BASELINE``) -> universal NBC 2016 baseline.
    """
    if user_override is not None:
        citation = (
            user_override.source_citation
            if "source_citation" in user_override.model_fields_set and user_override.source_citation
            else "User-supplied local regulatory override — verify with local planning authority."
        )
        return user_override.model_copy(
            update={
                "provenance": "USER_OVERRIDE",
                "is_legally_verified": False,
                "source_citation": citation,
            }
        )

    addr_lc = (formatted_address or "").strip().lower()
    if addr_lc:
        for entry in _INDICATIVE_CITY_PROFILES:
            if any(re.search(rf"\b{re.escape(k)}\b", addr_lc) for k in entry["match_keywords"]):
                cov = entry["ground_coverage_limit"]
                if ground_coverage_ratio is not None:
                    cov = min(cov, float(ground_coverage_ratio))
                return RegulatoryProfile(
                    profile_id=entry["profile_id"],
                    jurisdiction=entry["jurisdiction"],
                    provenance="ASSUMED_NBC_BASELINE",
                    far_limit=entry["far_limit"],
                    ground_coverage_limit=round(max(0.10, min(0.95, cov)), 3),
                    max_height_m=entry["max_height_m"],
                    front_setback_m=entry["front_setback_m"],
                    rear_setback_m=entry["rear_setback_m"],
                    side_setback_m=entry["side_setback_m"],
                    source_citation=entry["source_citation"],
                    is_legally_verified=False,
                )

    return RegulatoryProfile(
        profile_id="nbc_2016_baseline",
        jurisdiction="National Building Code 2016 (Default Indicative Baseline)",
        provenance="ASSUMED_NBC_BASELINE",
        far_limit=2.5,
        ground_coverage_limit=round(max(0.10, min(0.95, float(ground_coverage_ratio or 0.60))), 3),
        max_height_m=15.0,
        source_citation=(
            "NBC 2016 Part 3 indicative baseline — local municipal DCR bylaws are NOT "
            "integrated for this location. Supply a User Override or verify locally."
        ),
        is_legally_verified=False,
    )
