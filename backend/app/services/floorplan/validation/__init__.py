"""Public entry points for the BuildWise Intelligent Design Validation Engine."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

from app.schemas.design_validation import (
    DesignValidationConfig,
    DesignValidationReport,
    ValidationConfigOverrides,
)
from app.services.floorplan.validation.config import build_validation_config
from app.services.floorplan.validation.context import build_validation_context
from app.services.floorplan.validation.registry import DesignValidationEngine, ENGINE_VERSION
from app.services.floorplan.validation.rules import ALL_VALIDATION_RULES

DEFAULT_VALIDATION_ENGINE = DesignValidationEngine(ALL_VALIDATION_RULES)


def validate_floor_plan(
    floors: Sequence[Any],
    *,
    building_typology: Optional[str] = None,
    duct_shafts: Optional[Sequence[Any]] = None,
    vertical_cores: Optional[Sequence[Any]] = None,
    occupant_load: int = 0,
    is_duplex_variant: bool = False,
    egress_distances_satisfied: Optional[bool] = None,
    raw_certificate: Optional[Dict[str, Any]] = None,
    geometry_hash: Optional[str] = None,
    config: Optional[DesignValidationConfig] = None,
    config_overrides: Optional[ValidationConfigOverrides] = None,
    engine: Optional[DesignValidationEngine] = None,
) -> DesignValidationReport:
    """Validate structured floor models against configurable architectural rules."""
    active_config = config or build_validation_config(building_typology, overrides=config_overrides)
    ctx = build_validation_context(
        floors,
        config=active_config,
        duct_shafts=duct_shafts,
        vertical_cores=vertical_cores,
        occupant_load=occupant_load,
        is_duplex_variant=is_duplex_variant,
        egress_distances_satisfied=egress_distances_satisfied,
        raw_certificate=raw_certificate,
        geometry_hash=geometry_hash,
    )
    return (engine or DEFAULT_VALIDATION_ENGINE).evaluate(ctx)


def validate_floor_plan_payload(
    payload: Dict[str, Any],
    *,
    building_typology: Optional[str] = None,
    config_overrides: Optional[ValidationConfigOverrides] = None,
    engine: Optional[DesignValidationEngine] = None,
) -> DesignValidationReport:
    """Validate a serialized FloorPlanResponse or normalized geometry payload.

    Accepts either:
      - a full FloorPlanResponse dict (`multi_storey.floors`), OR
      - a normalized building dict (`floors: [...]`), OR
      - a single-floor rectangles payload (`rectangles: {envelope, rooms, doors, windows}`).

    Raises ValueError only when no recognizable floor-plan structure is present.
    """
    if not isinstance(payload, dict):
        raise ValueError("floor_plan must be a JSON object.")

    ms = payload.get("multi_storey") if isinstance(payload.get("multi_storey"), dict) else None
    params = payload.get("params_snapshot") if isinstance(payload.get("params_snapshot"), dict) else {}

    floors: List[Any] = []
    duct_shafts: Sequence[Any] = ()
    vertical_cores: Sequence[Any] = ()
    inferred_typology = building_typology

    if ms is not None and isinstance(ms.get("floors"), list):
        floors = ms["floors"]
        duct_shafts = ms.get("duct_shafts") or ()
        vertical_cores = ms.get("vertical_cores") or ()
        inferred_typology = inferred_typology or ms.get("building_typology")
    elif isinstance(payload.get("floors"), list):
        floors = payload["floors"]
        duct_shafts = payload.get("duct_shafts") or ()
        vertical_cores = payload.get("vertical_cores") or ()
        inferred_typology = inferred_typology or payload.get("building_typology")
    elif isinstance(payload.get("rectangles"), dict):
        rects = payload["rectangles"]
        floors = [
            {
                "floor_index": 0,
                "floor_name": "Ground Floor (G)",
                "envelope": rects.get("envelope") or {},
                "rooms": rects.get("rooms") or [],
                "doors": rects.get("doors") or [],
                "windows": rects.get("windows") or [],
            }
        ]
    else:
        raise ValueError(
            "floor_plan must include 'multi_storey.floors', 'floors', or 'rectangles'."
        )

    inferred_typology = (
        inferred_typology
        or params.get("building_typology")
        or "T1_SINGLE_FAMILY"
    )
    binding = payload.get("certification_binding") if isinstance(payload.get("certification_binding"), dict) else {}
    cert = payload.get("mathematical_certificate") if isinstance(payload.get("mathematical_certificate"), dict) else None
    is_duplex = str(params.get("partition_variant") or "").lower() == "duplex"
    egress_ok = cert.get("egress_distances_satisfied") if cert else None

    return validate_floor_plan(
        floors,
        building_typology=str(inferred_typology),
        duct_shafts=duct_shafts,
        vertical_cores=vertical_cores,
        is_duplex_variant=is_duplex,
        egress_distances_satisfied=egress_ok if isinstance(egress_ok, bool) else None,
        raw_certificate=cert,
        geometry_hash=binding.get("geometry_hash") if isinstance(binding.get("geometry_hash"), str) else None,
        config_overrides=config_overrides,
        engine=engine,
    )


__all__ = [
    "ALL_VALIDATION_RULES",
    "DEFAULT_VALIDATION_ENGINE",
    "DesignValidationEngine",
    "ENGINE_VERSION",
    "build_validation_config",
    "build_validation_context",
    "validate_floor_plan",
    "validate_floor_plan_payload",
]
