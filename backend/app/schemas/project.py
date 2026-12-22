from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class ProjectCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120, description="Project or site title")
    description: Optional[str] = Field(default=None, max_length=1000, description="Optional project notes")
    latitude: float = Field(..., ge=-90.0, le=90.0, allow_inf_nan=False, description="Latitude (WGS84)")
    longitude: float = Field(..., ge=-180.0, le=180.0, allow_inf_nan=False, description="Longitude (WGS84)")
    formatted_address: Optional[str] = Field(default=None, description="Human-readable reverse-geocoded location")
    building_typology: Optional[str] = Field(default=None, description="Building typology identifier")
    floors: Optional[int] = Field(default=None, ge=1, le=100, description="Configured floor count")
    built_up_area_sqft: Optional[float] = Field(default=None, ge=0.0, le=5000000.0, allow_inf_nan=False, description="Built-up area in square feet")
    composite_score: Optional[float] = Field(default=None, ge=0.0, le=100.0, allow_inf_nan=False, description="Composite feasibility score")
    total_cost_inr: Optional[float] = Field(default=None, ge=0.0, le=1e13, allow_inf_nan=False, description="Estimated total project expenditure")
    is_bookmarked: bool = Field(default=False, description="Whether project is starred/favorited")
    boundary: Optional[Dict[str, Any]] = Field(default=None, description="Captured plot boundary / GeoJSON")
    parameters: Dict[str, Any] = Field(default_factory=dict, description="Analysis input parameters")
    analysis_summary: Optional[Dict[str, Any]] = Field(default=None, description="High-level summary indicators")
    analysis_data: Optional[Dict[str, Any]] = Field(default=None, description="Full analysis response")
    floor_plan_data: Optional[Dict[str, Any]] = Field(default=None, description="Generated floor plan response")
    site_vision_data: Optional[Dict[str, Any]] = Field(default=None, description="Site vision response")


class ProjectUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    description: Optional[str] = Field(default=None, max_length=1000)
    is_bookmarked: Optional[bool] = None


class ProjectSummary(BaseModel):
    id: str
    user_id: Optional[str] = None
    name: str
    description: Optional[str] = None
    latitude: float
    longitude: float
    formatted_address: Optional[str] = None
    building_typology: Optional[str] = None
    floors: Optional[int] = None
    built_up_area_sqft: Optional[float] = None
    composite_score: Optional[float] = None
    total_cost_inr: Optional[float] = None
    is_bookmarked: bool
    created_at: str
    updated_at: str


class ProjectDetail(ProjectSummary):
    boundary: Optional[Dict[str, Any]] = None
    parameters: Dict[str, Any] = Field(default_factory=dict)
    analysis_summary: Optional[Dict[str, Any]] = None
    analysis_data: Optional[Dict[str, Any]] = None
    floor_plan_data: Optional[Dict[str, Any]] = None
    site_vision_data: Optional[Dict[str, Any]] = None


class ProjectListResponse(BaseModel):
    items: List[ProjectSummary]
    total: int


class BlueprintVersionSummary(BaseModel):
    id: str
    project_id: str
    version_number: int
    parent_version_id: Optional[str] = None
    change_trigger: str = "generation"
    plan_hash: Optional[str] = None
    verdict: Optional[str] = None
    validation_gate_status: Optional[str] = None
    notes: Optional[str] = None
    created_at: str


class BlueprintVersionDetail(BlueprintVersionSummary):
    params_snapshot: Optional[Dict[str, Any]] = None
    floor_plan_data: Dict[str, Any] = Field(default_factory=dict)
    site_design_context: Optional[Dict[str, Any]] = None
    constraint_compliance: Optional[Dict[str, Any]] = None


class BlueprintVersionListResponse(BaseModel):
    items: List[BlueprintVersionSummary]
    total: int


class RecommendationExecutionSummary(BaseModel):
    id: str
    project_id: Optional[str] = None
    rec_id: str
    plan_hash_before: Optional[str] = None
    plan_hash_after: Optional[str] = None
    strategy_id: Optional[str] = None
    execution_mode: str
    status: str
    before_summary: Optional[Dict[str, Any]] = None
    after_summary: Optional[Dict[str, Any]] = None
    resulting_version_id: Optional[str] = None
    error_message: Optional[str] = None
    duration_ms: Optional[float] = None
    created_at: str


class RecommendationExecutionListResponse(BaseModel):
    items: List[RecommendationExecutionSummary]
    total: int

