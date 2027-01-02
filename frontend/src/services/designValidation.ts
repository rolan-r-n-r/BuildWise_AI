/**
 * designValidation.ts — pure filtering, labeling & highlight helpers for the
 * BuildWise Intelligent Design Validation Engine UI.
 */
import type {
  AffectedElement,
  DesignValidationReport,
  ValidationCategory,
  ValidationFinding,
  ValidationSeverity,
  VerificationBasis,
} from './types';

export type ValidationSeverityFilter = 'ISSUES' | 'ALL' | ValidationSeverity;

export interface ValidationFilterState {
  severity: ValidationSeverityFilter;
  category: ValidationCategory | 'ALL';
  elementId: string; // 'ALL' or specific element_id
  floor: number | 'ALL';
}

export interface ValidationHighlightTarget {
  findingId: string;
  ruleId: string;
  title: string;
  severity: ValidationSeverity;
  floorIndex: number;
  roomIds: string[];
  openingIds: string[];
  elements: AffectedElement[];
}

export const CATEGORY_LABELS: Record<ValidationCategory, string> = {
  room_dimensions: 'Room Dimensions',
  circulation: 'Circulation & Corridors',
  doors_accessibility: 'Doors & Accessibility',
  staircases: 'Staircases',
  lighting_ventilation: 'Lighting & Ventilation',
  adjacency: 'Adjacency & Zoning',
  conflicts: 'Geometric Conflicts',
};

export const BASIS_LABELS: Record<VerificationBasis, string> = {
  geometric_validation: 'Geometric',
  configured_requirement: 'Requirement',
  best_practice: 'Best Practice',
  requires_verification: 'Verify Manually',
};

export const CONFIDENCE_LABELS: Record<string, string> = {
  verified_geometry: 'Verified from geometry',
  configured_baseline: 'Configured reference baseline',
  heuristic_advisory: 'Heuristic proxy (non-simulation)',
  requires_professional_review: 'Requires professional review',
  not_evaluable: 'Not evaluable',
};

export const DEFAULT_VALIDATION_FILTERS: ValidationFilterState = {
  severity: 'ISSUES',
  category: 'ALL',
  elementId: 'ALL',
  floor: 'ALL',
};

/** Collect unique filterable affected elements from findings, sorted cleanly. */
export function collectAffectedElements(
  findings: readonly ValidationFinding[],
): Array<{ id: string; label: string; type: string }> {
  const seen = new Map<string, { id: string; label: string; type: string }>();
  for (const f of findings) {
    for (const el of f.affected_elements || []) {
      if (!el.element_id || seen.has(el.element_id)) continue;
      if (el.element_type === 'building' || el.element_type === 'floor') continue;
      seen.set(el.element_id, {
        id: el.element_id,
        label: el.label || el.element_id,
        type: el.element_type,
      });
    }
  }
  return Array.from(seen.values()).sort((a, b) => a.label.localeCompare(b.label));
}

/** Collect unique floor indices present in findings. */
export function collectValidationFloors(findings: readonly ValidationFinding[]): number[] {
  const floors = new Set<number>();
  for (const f of findings) {
    if (typeof f.floor_index === 'number' && Number.isFinite(f.floor_index)) {
      floors.add(f.floor_index);
    }
    for (const el of f.affected_elements || []) {
      if (typeof el.floor_index === 'number' && Number.isFinite(el.floor_index)) {
        floors.add(el.floor_index);
      }
    }
  }
  return Array.from(floors).sort((a, b) => a - b);
}

/** Apply active severity, category, element, and floor filters deterministically. */
export function filterValidationFindings(
  findings: readonly ValidationFinding[],
  filters: ValidationFilterState,
): ValidationFinding[] {
  return findings.filter((f) => {
    if (filters.severity === 'ISSUES') {
      if (f.severity === 'PASS') return false;
    } else if (filters.severity !== 'ALL') {
      if (f.severity !== filters.severity) return false;
    }
    if (filters.category !== 'ALL' && f.category !== filters.category) {
      return false;
    }
    if (filters.floor !== 'ALL') {
      const matchesTop = f.floor_index === filters.floor;
      const matchesEl = (f.affected_elements || []).some((e) => e.floor_index === filters.floor);
      if (!matchesTop && !matchesEl) return false;
    }
    if (filters.elementId !== 'ALL') {
      const matches = (f.affected_elements || []).some((e) => e.element_id === filters.elementId);
      if (!matches) return false;
    }
    return true;
  });
}

/** Build a geometrically faithful highlight target from a finding (or null if non-spatial). */
export function buildHighlightTarget(
  finding: ValidationFinding,
  preferredElementId?: string,
): ValidationHighlightTarget | null {
  const allEls = finding.affected_elements || [];
  const chosenEls = preferredElementId
    ? allEls.filter((e) => e.element_id === preferredElementId)
    : allEls;
  const elements = (chosenEls.length > 0 ? chosenEls : allEls).filter(
    (e) => e.element_type !== 'building' && e.element_type !== 'floor',
  );
  if (elements.length === 0) return null;

  const floorIndex =
    elements.find((e) => typeof e.floor_index === 'number')?.floor_index ??
    (typeof finding.floor_index === 'number' ? finding.floor_index : 0);

  const floorEls = elements.filter(
    (e) => e.floor_index === null || e.floor_index === undefined || e.floor_index === floorIndex,
  );
  const effectiveEls = floorEls.length > 0 ? floorEls : elements;

  const roomIds = Array.from(
    new Set(
      effectiveEls
        .filter((e) => (e.element_type === 'room' || e.element_type === 'corridor' || e.element_type === 'stair') && !e.element_id.startsWith('overlap:'))
        .map((e) => e.element_id),
    ),
  );
  const openingIds = Array.from(
    new Set(
      effectiveEls
        .filter((e) => e.element_type === 'door' || e.element_type === 'window')
        .map((e) => e.element_id),
    ),
  );

  const hasSpatialCoords = effectiveEls.some((e) => Boolean(e.bounds) || Boolean(e.segment));
  if (roomIds.length === 0 && openingIds.length === 0 && !hasSpatialCoords) {
    return null;
  }

  return {
    findingId: finding.finding_id,
    ruleId: finding.rule_id,
    title: finding.title,
    severity: finding.severity,
    floorIndex,
    roomIds,
    openingIds,
    elements: effectiveEls,
  };
}

/** True when a validation report matches the displayed plan's geometry hash. */
export function validationMatchesGeometry(
  report: DesignValidationReport | null | undefined,
  geometryHash: string | null | undefined,
): boolean {
  if (!report || !geometryHash) return Boolean(report);
  return report.geometry_hash === geometryHash;
}
