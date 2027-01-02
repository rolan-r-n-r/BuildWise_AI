"""Rule registry, error-isolated executor, and deterministic report builder."""
from __future__ import annotations

import hashlib
import logging
import time
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Sequence

from app.schemas.design_validation import (
    DesignValidationReport,
    DesignValidationSummary,
    OverallValidationStatus,
    VALIDATION_CATEGORY_LABELS,
    VALIDATION_CATEGORY_ORDER,
    ValidationCategory,
    ValidationCategorySummary,
    ValidationFinding,
    ValidationSeverity,
    VerificationBasis,
)
from app.services.floorplan.validation.context import ValidationContext

logger = logging.getLogger("buildwise.design_validation")

ENGINE_VERSION = "1.0.0"

_SEVERITY_RANK: Dict[ValidationSeverity, int] = {
    "ERROR": 0,
    "WARNING": 1,
    "INFO": 2,
    "PASS": 3,
}

_CATEGORY_RANK: Dict[ValidationCategory, int] = {
    cat: idx for idx, cat in enumerate(VALIDATION_CATEGORY_ORDER)
}

DEFAULT_LIMITATIONS: List[str] = [
    "Natural lighting and ventilation checks evaluate opening presence, exterior-wall adjacency, and static area ratios using assumed sash heights — they are NOT daylight-factor (lux) or CFD airflow simulations.",
    "Configured requirement thresholds are derived from BuildWise reference baselines (NBC 2016 / Neufert ergonomics) or user overrides and do NOT constitute statutory or municipal regulatory compliance certification.",
    "Staircase riser/tread/headroom checks verify computed metadata when present; internal unit stairs and unmodeled flights require manual architectural and building-code verification.",
    "Structural load paths, slab/foundation sizing, fire-rating details, and accessibility provisions beyond clear widths and turning circles require review by a licensed architect or structural engineer.",
]


def make_finding_id(
    rule_id: str,
    floor_index: Optional[int],
    element_ids: Sequence[str],
    measured: Optional[str] = None,
) -> str:
    raw = f"{rule_id}|{floor_index if floor_index is not None else 'all'}|{','.join(sorted(element_ids))}|{measured or ''}"
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]
    return f"dv_{digest}"


def apply_strictness_severity(base: ValidationSeverity, strictness: str, *, hard_geometry: bool = False) -> ValidationSeverity:
    """Adjust rule severity according to the active strictness profile without hiding geometry errors."""
    if base == "PASS" or hard_geometry:
        return base
    if strictness == "strict":
        if base == "WARNING":
            return "ERROR"
        return base
    if strictness == "advisory":
        if base == "ERROR":
            return "WARNING"
        return base
    return base


RuleFn = Callable[[ValidationContext], List[ValidationFinding]]


@dataclass(frozen=True)
class ValidationRuleSpec:
    rule_id: str
    category: ValidationCategory
    title: str
    evaluator: RuleFn
    description: str = ""


class DesignValidationEngine:
    """Executes an ordered set of independent validation rules with error isolation."""

    def __init__(self, rules: Sequence[ValidationRuleSpec]):
        seen: set[str] = set()
        deduped: List[ValidationRuleSpec] = []
        for rule in rules:
            if rule.rule_id in seen:
                raise ValueError(f"Duplicate validation rule_id registered: {rule.rule_id}")
            seen.add(rule.rule_id)
            deduped.append(rule)
        self._rules = tuple(deduped)

    @property
    def rules(self) -> tuple[ValidationRuleSpec, ...]:
        return self._rules

    def evaluate(self, ctx: ValidationContext) -> DesignValidationReport:
        t0 = time.perf_counter()
        findings: List[ValidationFinding] = []
        failed_rules = 0

        for spec in self._rules:
            try:
                rule_findings = spec.evaluator(ctx)
                if rule_findings:
                    findings.extend(rule_findings)
            except Exception as exc:  # noqa: BLE001 - isolate individual rule failures
                failed_rules += 1
                logger.exception("Validation rule %s failed during evaluation", spec.rule_id)
                findings.append(
                    ValidationFinding(
                        finding_id=make_finding_id(f"{spec.rule_id}_EXEC_ERR", None, [spec.rule_id]),
                        rule_id=spec.rule_id,
                        category=spec.category,
                        severity="WARNING",
                        title=f"Rule evaluation error: {spec.title}",
                        explanation=(
                            f"Rule '{spec.rule_id}' encountered an unexpected error and could not complete: "
                            f"{type(exc).__name__}. Other validation checks completed normally."
                        ),
                        why_it_matters="An interrupted check means this specific condition was not verified for the current floor plan.",
                        suggested_action="Inspect the floor-plan geometry input or retry validation. Report persistent rule errors.",
                        verification_basis="requires_verification",
                        confidence_status="not_evaluable",
                        rule_error=True,
                    )
                )

        # Deterministic ordering independent of dict/set iteration or hash seeds
        findings.sort(
            key=lambda f: (
                _SEVERITY_RANK.get(f.severity, 9),
                _CATEGORY_RANK.get(f.category, 99),
                f.rule_id,
                f.floor_index if f.floor_index is not None else -1,
                ",".join(e.element_id for e in f.affected_elements),
                f.finding_id,
            )
        )

        summary = _build_summary(findings, len(self._rules), failed_rules)
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        total_rooms = sum(len(fl.rooms) for fl in ctx.floors)

        return DesignValidationReport(
            engine_version=ENGINE_VERSION,
            geometry_hash=ctx.geometry_hash,
            building_typology=ctx.building_typology,
            floors_evaluated=len(ctx.floors),
            rooms_evaluated=total_rooms,
            evaluated_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            execution_ms=elapsed_ms,
            input_warnings=list(ctx.input_warnings),
            summary=summary,
            findings=findings,
            config=ctx.config,
            limitations=list(DEFAULT_LIMITATIONS),
        )


def _worst_status(errors: int, warnings: int, infos: int) -> OverallValidationStatus:
    if errors > 0:
        return "ERROR"
    if warnings > 0:
        return "WARNING"
    if infos > 0:
        return "INFO"
    return "PASS"


def _build_summary(
    findings: Sequence[ValidationFinding],
    rules_executed: int,
    rules_failed: int,
) -> DesignValidationSummary:
    errors = sum(1 for f in findings if f.severity == "ERROR")
    warnings = sum(1 for f in findings if f.severity == "WARNING")
    infos = sum(1 for f in findings if f.severity == "INFO")
    passes = sum(1 for f in findings if f.severity == "PASS")

    basis_counts: Dict[VerificationBasis, int] = {
        "geometric_validation": 0,
        "configured_requirement": 0,
        "best_practice": 0,
        "requires_verification": 0,
    }
    for f in findings:
        basis_counts[f.verification_basis] = basis_counts.get(f.verification_basis, 0) + 1

    by_category: List[ValidationCategorySummary] = []
    for cat in VALIDATION_CATEGORY_ORDER:
        cat_findings = [f for f in findings if f.category == cat]
        ce = sum(1 for f in cat_findings if f.severity == "ERROR")
        cw = sum(1 for f in cat_findings if f.severity == "WARNING")
        ci = sum(1 for f in cat_findings if f.severity == "INFO")
        cp = sum(1 for f in cat_findings if f.severity == "PASS")
        by_category.append(
            ValidationCategorySummary(
                category=cat,
                label=VALIDATION_CATEGORY_LABELS[cat],
                overall_status=_worst_status(ce, cw, ci),
                errors=ce,
                warnings=cw,
                infos=ci,
                passes=cp,
                total=len(cat_findings),
            )
        )

    return DesignValidationSummary(
        overall_status=_worst_status(errors, warnings, infos),
        total_checks=len(findings),
        total_issues=errors + warnings + infos,
        errors=errors,
        warnings=warnings,
        infos=infos,
        passes=passes,
        rules_executed=rules_executed,
        rules_failed_execution=rules_failed,
        basis_counts=basis_counts,
        by_category=by_category,
    )
