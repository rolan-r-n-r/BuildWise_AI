"""Canonical schemas for the BuildWise Intelligent Design Validation Engine.

Separates four evidence classes explicitly so generated output never presents
heuristics or assumptions as statutory compliance:
  - geometric_validation    Deterministic mathematical check over placed geometry
  - configured_requirement  Comparison against active project/baseline threshold
  - best_practice           Architectural ergonomics / planning recommendation
  - requires_verification   Condition needing external data or licensed review
"""
from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional, Tuple
from pydantic import BaseModel, Field, field_validator


ValidationSeverity = Literal["ERROR", "WARNING", "INFO", "PASS"]

ValidationCategory = Literal[
    "room_dimensions",
    "circulation",
    "doors_accessibility",
    "staircases",
    "lighting_ventilation",
    "adjacency",
    "conflicts",
]

VALIDATION_CATEGORY_ORDER: Tuple[ValidationCategory, ...] = (
    "room_dimensions",
    "circulation",
    "doors_accessibility",
    "staircases",
    "lighting_ventilation",
    "adjacency",
    "conflicts",
)

VALIDATION_CATEGORY_LABELS: Dict[ValidationCategory, str] = {
    "room_dimensions": "Room Dimensions",
    "circulation": "Circulation & Corridors",
    "doors_accessibility": "Doors & Accessibility",
    "staircases": "Staircases",
    "lighting_ventilation": "Lighting & Ventilation",
    "adjacency": "Adjacency & Zoning",
    "conflicts": "Geometric Conflicts",
}

VerificationBasis = Literal[
    "geometric_validation",
    "configured_requirement",
    "best_practice",
    "requires_verification",
]

ConfidenceStatus = Literal[
    "verified_geometry",
    "configured_baseline",
    "heuristic_advisory",
    "requires_professional_review",
    "not_evaluable",
]

OverallValidationStatus = Literal["ERROR", "WARNING", "INFO", "PASS"]


class AffectedElement(BaseModel):
    """Reference to an architectural element tied to real floor-plan geometry."""

    element_id: str
    element_type: Literal["room", "door", "window", "wall", "stair", "corridor", "floor", "building"] = "room"
    label: Optional[str] = None
    floor_index: Optional[int] = None
    # Exact model-space bounds [x, y, width_m, depth_m] for area highlight
    bounds: Optional[Tuple[float, float, float, float]] = None
    # Exact model-space segment [x1, y1, x2, y2] for linear/opening highlight
    segment: Optional[Tuple[float, float, float, float]] = None


class ValidationFinding(BaseModel):
    """Structured result emitted by one validation rule evaluation."""

    finding_id: str
    rule_id: str
    category: ValidationCategory
    severity: ValidationSeverity
    title: str
    explanation: str
    why_it_matters: str = ""
    affected_elements: List[AffectedElement] = Field(default_factory=list)
    floor_index: Optional[int] = None
    measured_value: Optional[str] = None
    expected_requirement: Optional[str] = None
    suggested_action: Optional[str] = None
    verification_basis: VerificationBasis = "configured_requirement"
    confidence_status: ConfidenceStatus = "configured_baseline"
    source_citation: Optional[str] = None
    rule_error: bool = False


class RoomDimensionRequirement(BaseModel):
    """Configurable per-space-type dimensional threshold."""

    min_area_sqm: float = Field(..., gt=0.0, le=5000.0, allow_inf_nan=False)
    min_width_m: float = Field(..., gt=0.0, le=200.0, allow_inf_nan=False)
    min_length_m: Optional[float] = Field(default=None, gt=0.0, le=200.0, allow_inf_nan=False)
    max_aspect_ratio: float = Field(..., ge=1.0, le=20.0, allow_inf_nan=False)
    ideal_aspect_max: Optional[float] = Field(default=None, ge=1.0, le=20.0, allow_inf_nan=False)
    area_ceiling_sqm: Optional[float] = Field(default=None, gt=0.0, le=10000.0, allow_inf_nan=False)
    requires_exterior_wall: Optional[bool] = None
    daylight_required: Optional[bool] = None
    citation: str = "Configured baseline"


class AdjacencyRuleConfig(BaseModel):
    """Configurable functional relationship between two space archetypes."""

    rule_key: str
    room_type_a: str
    room_type_b: str
    relationship: Literal["required_adjacent", "preferred_adjacent", "forbidden_wall", "forbidden_door_facing", "discouraged_adjacent"]
    severity_on_violation: Literal["ERROR", "WARNING", "INFO"] = "WARNING"
    rationale: str = ""
    citation: str = "Configured adjacency profile"


class DesignValidationConfig(BaseModel):
    """Structured, auditable configuration driving all validation rules."""

    profile_id: str = "nbc_2016_baseline"
    profile_name: str = "NBC 2016 Reference Baseline"
    strictness_profile: Literal["standard", "strict", "advisory"] = "standard"
    building_typology: str = "T1_SINGLE_FAMILY"
    standard_source: str = (
        "BuildWise reference baseline derived from NBC 2016 / Neufert ergonomic data "
        "(conceptual design check; verify against applicable local municipal bylaws)"
    )
    jurisdiction_note: str = (
        "Thresholds are reference defaults, not a claim of statutory compliance in any jurisdiction."
    )
    is_user_override: bool = False
    applied_overrides: List[str] = Field(default_factory=list)

    # Room dimensional overrides keyed by canonical space_type_id
    room_requirements: Dict[str, RoomDimensionRequirement] = Field(default_factory=dict)

    # Circulation & egress
    min_corridor_width_m: float = Field(default=1.00, gt=0.4, le=10.0, allow_inf_nan=False)
    min_corridor_ratio_pct: float = Field(default=0.0, ge=0.0, le=100.0, allow_inf_nan=False)
    max_corridor_ratio_pct: float = Field(default=25.0, ge=5.0, le=80.0, allow_inf_nan=False)
    max_blind_corridor_m: float = Field(default=6.0, ge=1.5, le=30.0, allow_inf_nan=False)
    corridor_door_min_clear_m: float = Field(default=0.80, ge=0.5, le=3.0, allow_inf_nan=False)

    # Doors & accessibility
    min_interior_door_width_m: float = Field(default=0.90, ge=0.6, le=3.0, allow_inf_nan=False)
    min_sanitary_door_width_m: float = Field(default=0.70, ge=0.55, le=2.0, allow_inf_nan=False)
    min_entrance_door_width_m: float = Field(default=1.00, ge=0.75, le=4.0, allow_inf_nan=False)
    accessibility_turning_circle_m: float = Field(default=1.50, ge=1.0, le=3.0, allow_inf_nan=False)
    accessibility_mandatory: bool = False

    # Staircases
    min_stair_box_width_m: float = Field(default=1.80, ge=0.9, le=10.0, allow_inf_nan=False)
    min_stair_box_depth_m: float = Field(default=2.20, ge=1.2, le=15.0, allow_inf_nan=False)
    min_stair_flight_width_m: float = Field(default=1.00, ge=0.7, le=5.0, allow_inf_nan=False)
    max_stair_riser_mm: float = Field(default=190.0, ge=120.0, le=230.0, allow_inf_nan=False)
    min_stair_tread_mm: float = Field(default=250.0, ge=200.0, le=400.0, allow_inf_nan=False)
    blondel_min_mm: float = Field(default=600.0, ge=550.0, le=640.0, allow_inf_nan=False)
    blondel_max_mm: float = Field(default=650.0, ge=620.0, le=700.0, allow_inf_nan=False)
    max_risers_per_flight: int = Field(default=12, ge=6, le=20)
    min_stair_headroom_m: float = Field(default=2.20, ge=1.9, le=4.0, allow_inf_nan=False)

    # Lighting & ventilation (static geometry proxies, NOT simulation)
    habitable_opening_ratio: float = Field(default=0.125, gt=0.0, le=0.5, allow_inf_nan=False)
    sanitary_opening_ratio: float = Field(default=0.10, gt=0.0, le=0.5, allow_inf_nan=False)
    sanitary_min_opening_sqm: float = Field(default=0.37, gt=0.0, le=5.0, allow_inf_nan=False)
    assumed_habitable_window_height_m: float = Field(default=1.20, gt=0.3, le=3.5, allow_inf_nan=False)
    assumed_sanitary_window_height_m: float = Field(default=0.60, gt=0.2, le=2.0, allow_inf_nan=False)
    require_window_for_kitchen: bool = True
    require_window_for_habitable: bool = True

    # Wet-core ceiling (fixture-driven residential sizing)
    residential_bath_max_area_sqm: float = Field(default=6.0, ge=3.0, le=20.0, allow_inf_nan=False)

    # Geometric conflict tolerances
    overlap_tolerance_sqm: float = Field(default=0.05, ge=0.0, le=1.0, allow_inf_nan=False)
    boundary_tolerance_m: float = Field(default=0.12, ge=0.01, le=0.5, allow_inf_nan=False)
    wall_intersection_tol_m: float = Field(default=0.05, ge=0.005, le=0.3, allow_inf_nan=False)

    # Functional adjacency rules
    adjacency_rules: List[AdjacencyRuleConfig] = Field(default_factory=list)


class ValidationConfigOverrides(BaseModel):
    """Bounded user-editable overrides for manual re-validation."""

    strictness_profile: Optional[Literal["standard", "strict", "advisory"]] = None
    min_corridor_width_m: Optional[float] = Field(default=None, ge=0.6, le=4.0, allow_inf_nan=False)
    min_interior_door_width_m: Optional[float] = Field(default=None, ge=0.6, le=2.5, allow_inf_nan=False)
    min_entrance_door_width_m: Optional[float] = Field(default=None, ge=0.75, le=3.5, allow_inf_nan=False)
    min_stair_flight_width_m: Optional[float] = Field(default=None, ge=0.75, le=3.5, allow_inf_nan=False)
    max_stair_riser_mm: Optional[float] = Field(default=None, ge=120.0, le=220.0, allow_inf_nan=False)
    min_stair_tread_mm: Optional[float] = Field(default=None, ge=200.0, le=350.0, allow_inf_nan=False)
    min_stair_headroom_m: Optional[float] = Field(default=None, ge=1.9, le=3.5, allow_inf_nan=False)
    require_window_for_kitchen: Optional[bool] = None
    require_window_for_habitable: Optional[bool] = None
    max_aspect_ratio_override: Optional[float] = Field(default=None, ge=1.2, le=6.0, allow_inf_nan=False)
    residential_bath_max_area_sqm: Optional[float] = Field(default=None, ge=3.0, le=15.0, allow_inf_nan=False)
    room_requirements: Optional[Dict[str, RoomDimensionRequirement]] = None
    adjacency_rules: Optional[List[AdjacencyRuleConfig]] = None

    @field_validator("room_requirements")
    @classmethod
    def cap_room_requirements(cls, v: Optional[Dict[str, RoomDimensionRequirement]]) -> Optional[Dict[str, RoomDimensionRequirement]]:
        if v is not None and len(v) > 80:
            raise ValueError("Too many room_requirements overrides (maximum 80).")
        return v

    @field_validator("adjacency_rules")
    @classmethod
    def cap_adjacency_rules(cls, v: Optional[List[AdjacencyRuleConfig]]) -> Optional[List[AdjacencyRuleConfig]]:
        if v is not None and len(v) > 40:
            raise ValueError("Too many adjacency_rules overrides (maximum 40).")
        return v


class ValidationCategorySummary(BaseModel):
    """Aggregated counts for one validation category."""

    category: ValidationCategory
    label: str
    overall_status: OverallValidationStatus = "PASS"
    errors: int = 0
    warnings: int = 0
    infos: int = 0
    passes: int = 0
    total: int = 0


class DesignValidationSummary(BaseModel):
    """Executive overview counts across all validation rules."""

    overall_status: OverallValidationStatus = "PASS"
    total_checks: int = 0
    total_issues: int = 0  # errors + warnings + infos (non-PASS findings)
    errors: int = 0
    warnings: int = 0
    infos: int = 0
    passes: int = 0
    rules_executed: int = 0
    rules_failed_execution: int = 0
    basis_counts: Dict[VerificationBasis, int] = Field(default_factory=dict)
    by_category: List[ValidationCategorySummary] = Field(default_factory=list)


class DesignValidationReport(BaseModel):
    """Complete output of the Intelligent Design Validation Engine."""

    engine_version: str = "1.0.0"
    geometry_hash: str
    building_typology: str
    floors_evaluated: int = 0
    rooms_evaluated: int = 0
    evaluated_at: str
    execution_ms: float = 0.0
    input_warnings: List[str] = Field(default_factory=list)
    summary: DesignValidationSummary
    findings: List[ValidationFinding] = Field(default_factory=list)
    config: DesignValidationConfig
    limitations: List[str] = Field(default_factory=list)


class ValidateFloorPlanRequest(BaseModel):
    """Request payload for POST /api/floorplan/validate.

    Accepts either a full generated FloorPlanResponse payload or a minimal
    normalized geometry object containing `floors` (future-ready for manual or
    externally imported floor plans converted to BuildWise coordinates).
    """

    floor_plan: Dict[str, Any] = Field(
        ...,
        description="FloorPlanResponse payload or normalized floor-plan dict with `floors` or `multi_storey.floors`",
    )
    building_typology: Optional[str] = Field(default=None, max_length=64)
    config_overrides: Optional[ValidationConfigOverrides] = None
    project_id: Optional[str] = Field(default=None, max_length=128)
