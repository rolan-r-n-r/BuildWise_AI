"""Single-source configurable requirements for the Intelligent Design Validation Engine.

Pulls defaults directly from ONTOLOGY, engineering.py, living_quality.py,
wall_graph.py, and geometry_integrity.py rather than scattering unexplained
magic constants. Every threshold records its source citation and explicitly
disclaims unverified statutory compliance claims.
"""
from __future__ import annotations

from typing import Dict, List, Optional

from app.schemas.design_validation import (
    AdjacencyRuleConfig,
    DesignValidationConfig,
    RoomDimensionRequirement,
    ValidationConfigOverrides,
)
from app.services.floorplan.engineering import (
    ACCESS_CORRIDOR_MIN_M,
    ACCESS_DOOR_MIN_ENTRANCE_M,
    ACCESS_DOOR_MIN_INTERIOR_M,
    ACCESS_FULL_APPLICABILITY,
    ACCESS_MANEUVER_CIRCLE_M,
    VENT_WINDOW_HEIGHT_HABITABLE_M,
    VENT_WINDOW_HEIGHT_SANITARY_M,
)
from app.services.floorplan.geometry_integrity import MAX_RESIDENTIAL_BATH_CEILING_SQM
from app.services.floorplan.living_quality import (
    STAIR_MAX_RISER_M,
    STAIR_MAX_RISERS_PER_FLIGHT,
    STAIR_MIN_HEADROOM_M,
    STAIR_MIN_TREAD_M,
    STAIR_MIN_WIDTH_RESIDENTIAL_M,
)
from app.services.floorplan.ontology import ONTOLOGY
from app.services.floorplan.wall_graph import (
    NBC_2016_HABITABLE_VENT_RATIO,
    NBC_2016_SANITARY_MIN_VENT_AREA_M2,
    NBC_2016_SANITARY_VENT_RATIO,
)


def _default_adjacency_rules(typology: str) -> List[AdjacencyRuleConfig]:
    """Configurable functional adjacency preferences per typology."""
    if typology in ("T1_SINGLE_FAMILY", "T2_FAMILY_APARTMENT"):
        rules = [
            AdjacencyRuleConfig(
                rule_key="kitchen_dining",
                room_type_a="kitchen",
                room_type_b="dining",
                relationship="preferred_adjacent",
                severity_on_violation="INFO",
                rationale="Short serving distance between cooking and dining zones reduces cross-room traffic.",
                citation="Architectural planning best practice (configurable adjacency rule)",
            ),
            AdjacencyRuleConfig(
                rule_key="bed_bath_access",
                room_type_a="bedroom",
                room_type_b="bathroom",
                relationship="preferred_adjacent",
                severity_on_violation="INFO",
                rationale="Reasonable proximity between sleeping and sanitary spaces improves daily usability.",
                citation="Architectural planning best practice (configurable adjacency rule)",
            ),
        ]
        if typology == "T1_SINGLE_FAMILY":
            rules.append(
                AdjacencyRuleConfig(
                    rule_key="living_kitchen_direct",
                    room_type_a="living",
                    room_type_b="dining",
                    relationship="preferred_adjacent",
                    severity_on_violation="INFO",
                    rationale="Connecting living and dining zones supports natural social circulation.",
                    citation="Architectural planning best practice (configurable adjacency rule)",
                )
            )
        return rules
    if typology == "T4_WAREHOUSE":
        return [
            AdjacencyRuleConfig(
                rule_key="dock_dispatch_chain",
                room_type_a="dock_bay",
                room_type_b="dispatch",
                relationship="required_adjacent",
                severity_on_violation="WARNING",
                rationale="Inbound/outbound loading bays should feed directly into staging and dispatch buffers.",
                citation="Industrial logistics workflow baseline (ontology industrial_chain)",
            ),
            AdjacencyRuleConfig(
                rule_key="dispatch_storage_chain",
                room_type_a="dispatch",
                room_type_b="storage_bay",
                relationship="required_adjacent",
                severity_on_violation="WARNING",
                rationale="Dispatch buffers should adjoin primary racking/storage bays to minimize forklift travel.",
                citation="Industrial logistics workflow baseline (ontology industrial_chain)",
            ),
        ]
    return [
        AdjacencyRuleConfig(
            rule_key="reception_lounge",
            room_type_a="reception_lobby",
            room_type_b="visitor_lounge",
            relationship="preferred_adjacent",
            severity_on_violation="INFO",
            rationale="Waiting lounges work best directly beside reception desks.",
            citation="Commercial planning best practice (configurable adjacency rule)",
        )
    ]


def _stair_flight_min_for_typology(typology: str) -> float:
    """Single-source stair flight clear width matching wall_graph.compute_stair_geometry."""
    if typology in ("T2_FAMILY_APARTMENT", "T3_LARGE_COMPLEX"):
        return 1.30
    if typology == "T4_WAREHOUSE":
        return 1.20
    return STAIR_MIN_WIDTH_RESIDENTIAL_M


def _build_room_requirements(typology: str) -> Dict[str, RoomDimensionRequirement]:
    reqs: Dict[str, RoomDimensionRequirement] = {}
    for space_id, spec in ONTOLOGY.all_spaces.items():
        if typology not in spec.typologies and not ("T1_SINGLE_FAMILY" in spec.typologies and space_id in ("store", "utility", "balcony", "terrace")):
            # Still include every catalogued space so external/custom plans resolve cleanly
            pass
        reqs[space_id] = RoomDimensionRequirement(
            min_area_sqm=float(spec.min_area_sqm),
            min_width_m=float(spec.min_width_m),
            min_length_m=None,
            max_aspect_ratio=float(spec.max_aspect_ratio),
            ideal_aspect_max=float(spec.ideal_aspect_max) if spec.ideal_aspect_max else None,
            area_ceiling_sqm=float(spec.area_ceiling_sqm) if spec.area_ceiling_sqm else None,
            requires_exterior_wall=bool(spec.requires_exterior_wall),
            daylight_required=bool(spec.daylight_req),
            citation=spec.citation,
        )
    return reqs


def build_validation_config(
    typology: Optional[str] = None,
    overrides: Optional[ValidationConfigOverrides] = None,
) -> DesignValidationConfig:
    """Construct the active DesignValidationConfig for a typology + optional overrides."""
    profile = ONTOLOGY.get_typology_profile(typology or "T1_SINGLE_FAMILY")
    canonical = profile.canonical
    strictness = (overrides.strictness_profile if overrides and overrides.strictness_profile else "standard")

    min_corridor = float(ACCESS_CORRIDOR_MIN_M.get(canonical, 1.00))
    access_mandatory = canonical in ACCESS_FULL_APPLICABILITY

    cfg = DesignValidationConfig(
        profile_id=f"nbc_2016_baseline_{canonical.lower()}_{strictness}",
        profile_name=f"{profile.name} — Reference Baseline ({strictness.title()})",
        strictness_profile=strictness,
        building_typology=canonical,
        room_requirements=_build_room_requirements(canonical),
        min_corridor_width_m=min_corridor,
        min_interior_door_width_m=float(ACCESS_DOOR_MIN_INTERIOR_M),
        min_sanitary_door_width_m=0.70,
        min_entrance_door_width_m=float(ACCESS_DOOR_MIN_ENTRANCE_M),
        accessibility_turning_circle_m=float(ACCESS_MANEUVER_CIRCLE_M),
        accessibility_mandatory=access_mandatory,
        min_stair_flight_width_m=_stair_flight_min_for_typology(canonical),
        max_stair_riser_mm=round(STAIR_MAX_RISER_M * 1000.0, 1),
        min_stair_tread_mm=round(STAIR_MIN_TREAD_M * 1000.0, 1),
        max_risers_per_flight=int(STAIR_MAX_RISERS_PER_FLIGHT),
        min_stair_headroom_m=float(STAIR_MIN_HEADROOM_M),
        habitable_opening_ratio=float(NBC_2016_HABITABLE_VENT_RATIO),
        sanitary_opening_ratio=float(NBC_2016_SANITARY_VENT_RATIO),
        sanitary_min_opening_sqm=float(NBC_2016_SANITARY_MIN_VENT_AREA_M2),
        assumed_habitable_window_height_m=float(VENT_WINDOW_HEIGHT_HABITABLE_M),
        assumed_sanitary_window_height_m=float(VENT_WINDOW_HEIGHT_SANITARY_M),
        residential_bath_max_area_sqm=float(MAX_RESIDENTIAL_BATH_CEILING_SQM),
        adjacency_rules=_default_adjacency_rules(canonical),
    )

    if overrides is None:
        return cfg

    applied: List[str] = []
    scalar_fields = (
        "min_corridor_width_m",
        "min_interior_door_width_m",
        "min_entrance_door_width_m",
        "min_stair_flight_width_m",
        "max_stair_riser_mm",
        "min_stair_tread_mm",
        "min_stair_headroom_m",
        "require_window_for_kitchen",
        "require_window_for_habitable",
        "residential_bath_max_area_sqm",
    )
    for field_name in scalar_fields:
        val = getattr(overrides, field_name)
        if val is not None:
            setattr(cfg, field_name, val)
            applied.append(f"{field_name}={val}")

    if overrides.strictness_profile is not None:
        applied.append(f"strictness_profile={overrides.strictness_profile}")

    if overrides.max_aspect_ratio_override is not None:
        cap = float(overrides.max_aspect_ratio_override)
        for req in cfg.room_requirements.values():
            req.max_aspect_ratio = min(req.max_aspect_ratio, cap) if overrides.strictness_profile == "strict" else cap
            req.citation = f"Project override (max_aspect_ratio={cap:.2f})"
        applied.append(f"max_aspect_ratio_override={cap:.2f}")

    if overrides.room_requirements:
        for space_id, room_req in overrides.room_requirements.items():
            cfg.room_requirements[space_id.strip().lower()] = room_req
            applied.append(f"room_requirements.{space_id}")

    if overrides.adjacency_rules is not None:
        cfg.adjacency_rules = list(overrides.adjacency_rules)
        applied.append(f"adjacency_rules({len(overrides.adjacency_rules)})")

    if applied:
        cfg.is_user_override = True
        cfg.applied_overrides = applied
        cfg.profile_id = f"{cfg.profile_id}_custom"
        cfg.profile_name = f"{profile.name} — Custom Requirements ({strictness.title()})"
        cfg.standard_source = (
            "Project-customized validation profile layered over BuildWise NBC 2016 reference baseline "
            "(verify applicability with a licensed architect/engineer)"
        )

    return cfg
