"""Ordered catalog of all Intelligent Design Validation Engine rules."""
from __future__ import annotations

from typing import List

from app.services.floorplan.validation.registry import ValidationRuleSpec
from app.services.floorplan.validation.rules.adjacency import ADJACENCY_RULES
from app.services.floorplan.validation.rules.circulation import CIRCULATION_RULES
from app.services.floorplan.validation.rules.conflicts import CONFLICT_RULES
from app.services.floorplan.validation.rules.dimensions import DIMENSION_RULES
from app.services.floorplan.validation.rules.doors_accessibility import DOOR_ACCESSIBILITY_RULES
from app.services.floorplan.validation.rules.lighting_ventilation import LIGHTING_VENTILATION_RULES
from app.services.floorplan.validation.rules.staircases import STAIRCASE_RULES

ALL_VALIDATION_RULES: List[ValidationRuleSpec] = [
    *DIMENSION_RULES,
    *CIRCULATION_RULES,
    *DOOR_ACCESSIBILITY_RULES,
    *STAIRCASE_RULES,
    *LIGHTING_VENTILATION_RULES,
    *ADJACENCY_RULES,
    *CONFLICT_RULES,
]

__all__ = [
    "ALL_VALIDATION_RULES",
    "DIMENSION_RULES",
    "CIRCULATION_RULES",
    "DOOR_ACCESSIBILITY_RULES",
    "STAIRCASE_RULES",
    "LIGHTING_VENTILATION_RULES",
    "ADJACENCY_RULES",
    "CONFLICT_RULES",
]
