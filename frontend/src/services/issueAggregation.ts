/**
 * issueAggregation.ts — Single canonical issue-aggregation & presentation layer.
 * ==============================================================================
 * Consolidates overlapping findings from:
 *   - design_validation.findings       (Intelligent Design Validation Engine)
 *   - resolution_report                (bounded auto-repair + 5-state report)
 *   - mathematical_certificate.failures
 *   - unmet_requirements
 *   - area_reconciliation
 *   - params_snapshot selection_fallback
 *   - warningReport (truth.unresolvedBreaches, truth.listedDeviations, advisories)
 *
 * Rules:
 *   1. Every underlying finding retains its original verbatim evidence in
 *      `sourceRecords`. Aggregation never erases distinct failures.
 *   2. Issues merge ONLY when they share BOTH the same root-cause family AND
 *      the same space archetype / conflict subject (e.g. bathroom dimension
 *      and aspect warnings across Ground/First/Second Floor merge into one
 *      card; bathroom width vs. staircase riser never merge).
 *   3. Severity reconciles strictly upward (critical > high > medium > low > info).
 *      Genuine failures are never downgraded or suppressed.
 *   4. Primary UI strings use plain human-readable architectural language;
 *      internal rule IDs and measurements stay intact for expandable details.
 */
import { buildHighlightTarget, type ValidationHighlightTarget } from './designValidation';
import type {
  ActionableNextStep,
  AffectedElement,
  FloorPlanResponse,
  RemediationOption,
  ResolutionItem,
  ResolutionSeverity,
  ValidationFinding,
  ValidationSeverity,
} from './types';
import { formatStoreysChip, normalizeTypology, TYPOLOGY_LABELS } from './typology';
import type { WarningReport } from './warningReport';

/* ------------------------------------------------------------------ */
/* Types                                                              */
/* ------------------------------------------------------------------ */

export type AggregatedSeverity = 'critical' | 'high' | 'medium' | 'low' | 'info';

export type AggregatedResolutionState =
  | 'needs_fix'
  | 'needs_input'
  | 'pro_review'
  | 'auto_resolved'
  | 'info';

export type IssueSourceEngine =
  | 'design_validation'
  | 'resolution_report'
  | 'mathematical_certificate'
  | 'warning_report'
  | 'unmet_requirements'
  | 'area_reconciliation'
  | 'selection_fallback';

export type RootCauseKey =
  | 'selection_fallback'
  | 'room_missing'
  | 'area_infeasible'
  | 'room_overlap'
  | 'opening_conflict'
  | 'mandatory_constraint'
  | 'room_dimensions'
  | 'door_clearance'
  | 'corridor_width'
  | 'circulation_connectivity'
  | 'staircase_geometry'
  | 'lighting_ventilation'
  | 'adjacency_zoning'
  | 'setback_site'
  | 'certificate_check'
  | 'general_advisory';

export interface IssueSourceRecord {
  source: IssueSourceEngine;
  ruleId: string;
  findingId?: string;
  rawMessage: string;
  floorIndex: number | null;
  elementIds: string[];
  measuredValue?: string | null;
  expectedValue?: string | null;
  verificationBasis?: string | null;
  confidenceStatus?: string | null;
  highlightTarget?: ValidationHighlightTarget | null;
}

export interface AggregatedIssue {
  canonicalId: string;
  rootCauseKey: RootCauseKey;
  subjectKey: string;
  subjectLabel: string;
  title: string;
  explanation: string;
  whyItMatters: string;
  severity: AggregatedSeverity;
  resolutionState: AggregatedResolutionState;
  isMandatory: boolean;
  canAutoFix: boolean;
  recommendedAction: string;
  floors: number[];
  floorLabels: string[];
  affectedRoomIds: string[];
  affectedCount: number;
  affectedSummary: string;
  sourceEngines: IssueSourceEngine[];
  sourceRecords: IssueSourceRecord[];
  highlightTarget: ValidationHighlightTarget | null;
  matchedOptionId?: string | null;
}

export interface IssueAggregationResult {
  activeIssues: AggregatedIssue[];
  autoResolvedIssues: AggregatedIssue[];
  infoIssues: AggregatedIssue[];
  counts: {
    critical: number;
    high: number;
    medium: number;
    low: number;
    info: number;
    mandatoryUnmet: number;
    actionable: number;
    autoResolved: number;
    needsInput: number;
    proReview: number;
    canAutoFix: number;
  };
  /** Raw source records retained across active + autoResolved + info groups. */
  sourceTotal: number;
  /** How many duplicate/cross-engine records were grouped into fewer cards. */
  deduplicatedCount: number;
}

export interface OverviewFacts {
  plotDimensions: string;
  buildingDimensions: string;
  floorsLabel: string;
  floorCount: number;
  builtUpAreaLabel: string;
  roomCount: number;
  configurationLabel: string;
  verdictToken: 'CERTIFIED' | 'ADVISORY' | 'NOT-CERTIFIED-FAIL-STAMP';
  verdictLabel: string;
  verdictTone: 'green' | 'amber' | 'red';
  verdictSubline: string;
}

export interface StatusDimensionPill {
  id: 'compliance' | 'geometry' | 'requirements' | 'quality' | 'environment';
  label: string;
  value: string;
  note: string;
  tone: 'green' | 'amber' | 'red' | 'neutral';
}

export interface DesignStatusSummary {
  overallTone: 'green' | 'amber' | 'red';
  overallHeadline: string;
  overallExplanation: string;
  mandatory: {
    hasConstraintReport: boolean;
    satisfiedCount: number;
    totalChecked: number;
    unmetCount: number;
    unmetItems: string[];
  };
  criticalCount: number;
  actionableCount: number;
  autoResolvedCount: number;
  needsInputCount: number;
  proReviewCount: number;
  dimensions: StatusDimensionPill[];
}

export interface RoomScheduleRow {
  roomId: string;
  roomName: string;
  floorIndex: number;
  floorLabel: string;
  widthM: number;
  depthM: number;
  areaSqm: number;
  aspectRatio: number | null;
  zone: string;
  isWet: boolean;
  requiresExteriorWall: boolean;
  measurementNote: string;
}

/* ------------------------------------------------------------------ */
/* Jargon Translation Table                                           */
/* ------------------------------------------------------------------ */

export const TECHNICAL_TO_PLAIN_LABELS: Record<string, string> = {
  'Certificate failures': 'Critical design issues',
  'Unresolved breaches': 'Issues requiring attention',
  'Programme completeness failure': 'Required room missing',
  'Aspect-ratio violation': 'Room proportions need adjustment',
  'Area reconciliation infeasible': 'Requested area is not feasible',
  'Geometric diagnostics': 'Layout geometry',
  'Engine operations': 'Automatic design adjustments',
};

const SEVERITY_RANK: Record<AggregatedSeverity, number> = {
  critical: 5,
  high: 4,
  medium: 3,
  low: 2,
  info: 1,
};

/* ------------------------------------------------------------------ */
/* Formatting & Normalization Helpers                                 */
/* ------------------------------------------------------------------ */

export function formatFloorLabel(floorIndex: number): string {
  if (floorIndex === 0) return 'Ground Floor';
  if (floorIndex === 1) return 'First Floor';
  if (floorIndex === 2) return 'Second Floor';
  if (floorIndex === 3) return 'Third Floor';
  return `Floor ${floorIndex}`;
}

export function formatFloorList(floors: readonly number[]): string {
  const unique = Array.from(new Set(floors.filter((n) => Number.isFinite(n)))).sort((a, b) => a - b);
  if (unique.length === 0) return 'Whole building';
  if (unique.length <= 3) return unique.map(formatFloorLabel).join(', ');
  return `${formatFloorLabel(unique[0])}–${formatFloorLabel(unique[unique.length - 1])} (${unique.length} floors)`;
}

function cleanRoomDisplay(raw: string): string {
  return String(raw ?? '')
    .replace(/_F\d+$/i, '')
    .replace(/^t\d+_/i, '')
    .replace(/^unit([a-z0-9]+)_/i, 'Unit $1 ')
    .replace(/_/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
}

interface ArchetypeInfo {
  key: string;
  singular: string;
  plural: string;
}

const ARCHETYPE_RULES: Array<[RegExp, ArchetypeInfo]> = [
  [/\b(bath|bathroom|wc|toilet|lavatory|powder|ensuite|washroom|restroom)\b/i, { key: 'bathroom', singular: 'Bathroom', plural: 'bathrooms' }],
  [/\b(kitchen|kitchenette|pantry)\b/i, { key: 'kitchen', singular: 'Kitchen', plural: 'kitchens' }],
  [/\b(master[_\s-]*bed|bedroom|bed|mbr)\b/i, { key: 'bedroom', singular: 'Bedroom', plural: 'bedrooms' }],
  [/\b(living|lounge|drawing|hall|great[_\s-]*room)\b/i, { key: 'living', singular: 'Living room', plural: 'living rooms' }],
  [/\b(dining|dinette)\b/i, { key: 'dining', singular: 'Dining room', plural: 'dining rooms' }],
  [/\b(corridor|passage|hallway|gallery|foyer|lobby|vestibule|circulation)\b/i, { key: 'corridor', singular: 'Corridor', plural: 'corridors' }],
  [/\b(stair|staircase|stairwell|steps|egress)\b/i, { key: 'staircase', singular: 'Staircase', plural: 'staircases' }],
  [/\b(puja|pooja|prayer|mandir)\b/i, { key: 'puja', singular: 'Prayer room', plural: 'prayer rooms' }],
  [/\b(study|home[_\s-]*office|office|workspace)\b/i, { key: 'study', singular: 'Study / Office', plural: 'study / office rooms' }],
  [/\b(utility|laundry|wash[_\s-]*area|service[_\s-]*yard)\b/i, { key: 'utility', singular: 'Utility room', plural: 'utility rooms' }],
  [/\b(balcony|terrace|sitout|deck|verandah|porch)\b/i, { key: 'balcony', singular: 'Balcony / Terrace', plural: 'balconies' }],
  [/\b(store|storage|closet|wardrobe|dresser)\b/i, { key: 'store', singular: 'Store room', plural: 'store rooms' }],
  [/\b(parking|garage|carport)\b/i, { key: 'parking', singular: 'Parking area', plural: 'parking areas' }],
  [/\b(lift|elevator)\b/i, { key: 'lift', singular: 'Lift', plural: 'lifts' }],
  [/\b(guard|security)\b/i, { key: 'guard_house', singular: 'Guard room', plural: 'guard rooms' }],
  [/\b(warehouse|bay|loading|dock|storage[_\s-]*bay)\b/i, { key: 'warehouse', singular: 'Warehouse bay', plural: 'warehouse bays' }],
  [/\b(entry|entrance|main[_\s-]*door)\b/i, { key: 'entry', singular: 'Entrance', plural: 'entrances' }],
  [/\b(door|opening|window)\b/i, { key: 'opening', singular: 'Door / Window', plural: 'doors / windows' }],
];

export function extractRoomArchetype(raw: string): ArchetypeInfo {
  const normalized = String(raw ?? '').replace(/_/g, ' ');
  for (const [re, info] of ARCHETYPE_RULES) {
    if (re.test(normalized)) return info;
  }
  const cleaned = cleanRoomDisplay(raw);
  const key = cleaned.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '') || 'layout';
  const singular = cleaned ? cleaned.charAt(0).toUpperCase() + cleaned.slice(1) : 'Layout';
  return { key, singular, plural: singular.toLowerCase() + 's' };
}

function extractFloorFromText(text: string): number | null {
  const m = /_F(\d+)\b/i.exec(text) || /\bfloor\s*(\d+)\b/i.exec(text) || /\bF(\d+)\b/.exec(text);
  return m ? Number(m[1]) : null;
}

function extractRoomIdsFromText(text: string): string[] {
  const ids = new Set<string>();
  const re = /\b([A-Za-z][A-Za-z0-9_]*_F\d+)\b/g;
  let match: RegExpExecArray | null;
  while ((match = re.exec(text)) !== null) {
    ids.add(match[1]);
  }
  return Array.from(ids);
}

function baseRoomKey(roomId: string): string {
  return String(roomId ?? '').replace(/_F\d+$/i, '').trim().toLowerCase();
}

function mapValidationSeverity(sev: ValidationSeverity, ruleId: string): AggregatedSeverity {
  if (sev === 'ERROR') {
    if (/^(CONF-ROOM-OVERLAP|ROOM-OVERLAP|CIRC-REACHABILITY|PROGRAMME-DEFICIT|SELECTION-FALLBACK)/i.test(ruleId)) {
      return 'critical';
    }
    return 'high';
  }
  if (sev === 'WARNING') return 'medium';
  if (sev === 'INFO') return 'info';
  return 'low';
}

function mapResolutionSeverity(sev: ResolutionSeverity | string): AggregatedSeverity {
  if (sev === 'critical') return 'critical';
  if (sev === 'high') return 'high';
  if (sev === 'medium') return 'medium';
  if (sev === 'low') return 'low';
  return 'info';
}

function classifyRootCause(ruleId: string, text: string, category?: string): RootCauseKey {
  const r = String(ruleId ?? '').toUpperCase();
  const t = String(text ?? '');
  if (/SELECTION-FALLBACK/.test(r)) return 'selection_fallback';
  if (/PROGRAMME-DEFICIT|PROGRAM-INTENT|UNMET-REQ|MISSING/.test(r) || /missing required room|programme completeness/i.test(t)) {
    return 'room_missing';
  }
  if (/AREA-MISMATCH|AREA-RECON|INFEASIBLE/.test(r) || /area reconciliation infeasible|requested area is not feasible/i.test(t)) {
    return 'area_infeasible';
  }
  if (/CONF-ROOM-OVERLAP|ROOM-OVERLAP/.test(r) || /rooms overlap/i.test(t)) return 'room_overlap';
  if (/CONF-OPENING-OVERLAP|OPENING-DECONFLICT/.test(r) || /opening.*overlap|door.*window.*overlap/i.test(t)) {
    return 'opening_conflict';
  }
  if (/^(PROP-HARD|PROP-PLATE-CAP|PROP-ASPECT|PROP-IDEAL|PROPORTION-FAIL|DIM-AREA|DIM-WIDTH|DIM-ASPECT|ROOM-MIN|ROOM-MAX|PROGRAMME-SQUEEZE|PLATE-SHORT)/.test(r) || category === 'room_dimensions') {
    return 'room_dimensions';
  }
  if (/^CIRC-CORRIDOR/.test(r) || /corridor.*width|passage.*width/i.test(t)) return 'corridor_width';
  if (/^CIRC-/.test(r) || category === 'circulation') return 'circulation_connectivity';
  if (/^DOOR-|^ACCESS-/.test(r) || category === 'doors_accessibility') return 'door_clearance';
  if (/^STAIR-/.test(r) || category === 'staircases') return 'staircase_geometry';
  if (/^VENT-|^LIGHT-|^DAYLIGHT-/.test(r) || category === 'lighting_ventilation') return 'lighting_ventilation';
  if (/^ADJ-|^ZONING|^ZONE-/.test(r) || category === 'adjacency') return 'adjacency_zoning';
  if (/^LAND-|^SETBACK-|^SITE-|^CONT-/.test(r)) return 'setback_site';
  if (/^GATE-FAIL|^CERT/.test(r)) return 'certificate_check';
  if (/^CONSTRAINT|^MANDATORY/.test(r)) return 'mandatory_constraint';
  return 'general_advisory';
}

function buildHumanCopy(
  rootCauseKey: RootCauseKey,
  subject: ArchetypeInfo,
  fallbackTitle: string,
  fallbackExplanation: string,
  fallbackWhy: string,
  fallbackAction: string,
  floorCount: number,
  affectedCount: number,
): { title: string; explanation: string; whyItMatters: string; recommendedAction: string; isMandatory: boolean } {
  const pluralFloorSuffix = floorCount > 1 ? ` across ${floorCount} floors` : '';
  switch (rootCauseKey) {
    case 'selection_fallback':
      return {
        title: 'Selected layout could not be drawn',
        explanation:
          fallbackExplanation ||
          'The chosen layout option did not fit the plot constraints, so a feasible baseline layout is shown instead.',
        whyItMatters: 'The drawing on screen does not include every space from the selected programme.',
        recommendedAction: fallbackAction || 'Enlarge the buildable footprint, add a floor, or adjust the requested room list and re-run.',
        isMandatory: true,
      };
    case 'room_missing':
      return {
        title: subject.key !== 'layout' ? `Required room missing: ${subject.singular}` : 'Required room missing',
        explanation:
          fallbackExplanation ||
          'One or more requested rooms could not fit inside the permitted building footprint.',
        whyItMatters: 'The generated floor plan does not satisfy the full requested room list.',
        recommendedAction:
          fallbackAction ||
          'Add a floor, increase permitted ground coverage (if allowed), or simplify the room list and regenerate.',
        isMandatory: true,
      };
    case 'area_infeasible':
      return {
        title: 'Requested area is not feasible',
        explanation:
          fallbackExplanation ||
          'The requested total built-up area differs substantially from what fits inside your plot setbacks, coverage, and floor count.',
        whyItMatters: 'The target area cannot be built honestly without changing plot limits or storeys.',
        recommendedAction:
          fallbackAction ||
          'Adjust the target built-up area, increase storeys, or verify your plot boundary and setbacks.',
        isMandatory: true,
      };
    case 'room_overlap':
      return {
        title: 'Overlapping rooms detected',
        explanation:
          fallbackExplanation ||
          'Two spaces occupy the same area inside the floor plate, which cannot be built.',
        whyItMatters: 'Overlapping geometry invalidates room dimensions, walls, and door schedules.',
        recommendedAction:
          fallbackAction ||
          'Enlarge the floor plate or reduce room count, then regenerate so the solver re-partitions cleanly.',
        isMandatory: true,
      };
    case 'opening_conflict':
      return {
        title: `${subject.singular === 'Layout' ? 'Door or window' : subject.singular} openings overlap`,
        explanation:
          fallbackExplanation ||
          'Two openings compete for the same stretch of wall without adequate pier spacing.',
        whyItMatters: 'Overlapping openings weaken wall structure and block real door or window frames.',
        recommendedAction:
          fallbackAction ||
          'Widen the affected room wall or relocate the opening to an alternate exterior face.',
        isMandatory: false,
      };
    case 'room_dimensions': {
      const label = subject.key === 'layout' ? 'Room' : subject.singular;
      return {
        title: `${label} dimensions need adjustment`,
        explanation:
          affectedCount > 1 || floorCount > 1
            ? `${label} dimensions or proportions fall outside the configured planning requirement${pluralFloorSuffix}.`
            : `${label} dimensions or proportions fall outside the configured planning requirement.`,
        whyItMatters:
          fallbackWhy ||
          `Undersized or overly narrow ${subject.plural} reduce usable clearance, furniture fit, and comfort.`,
        recommendedAction:
          fallbackAction ||
          (subject.key === 'bathroom'
            ? 'Increase the floor plate slightly or rebalance adjacent corridor/room width so bathrooms meet minimum width and proportion.'
            : `Increase the buildable plate or add a floor so the ${label.toLowerCase()} meets its minimum width, area, and proportion band.`),
        isMandatory: false,
      };
    }
    case 'corridor_width':
      return {
        title: 'Corridor width needs adjustment',
        explanation:
          fallbackExplanation ||
          'A passage or corridor is narrower than the configured comfortable walking clearance.',
        whyItMatters: 'Narrow passages impede daily movement, furniture delivery, and emergency egress.',
        recommendedAction:
          fallbackAction ||
          'Reallocate 0.15–0.30 m from adjacent non-critical space or enlarge the floor plate.',
        isMandatory: false,
      };
    case 'door_clearance':
      return {
        title: 'Door width or swing needs adjustment',
        explanation:
          fallbackExplanation ||
          'One or more doors fall below the configured opening width or have constrained swing clearance.',
        whyItMatters: 'Doorway clearance affects accessibility, furniture movement, and safe egress.',
        recommendedAction:
          fallbackAction ||
          'Review affected wall lengths and increase clear opening width to meet accessibility guidelines.',
        isMandatory: false,
      };
    case 'circulation_connectivity':
      return {
        title: 'Room access or circulation needs revision',
        explanation:
          fallbackExplanation ||
          'One or more spaces lack a direct, valid connection through the circulation network.',
        whyItMatters: 'Every habitable and service room must be reachable without awkward detours.',
        recommendedAction:
          fallbackAction ||
          'Re-run with a larger plate or adjust room relationships to restore direct corridor connectivity.',
        isMandatory: true,
      };
    case 'staircase_geometry':
      return {
        title: 'Staircase details need review',
        explanation:
          fallbackExplanation ||
          'Staircase dimensions, flight proportions, or unmodeled internal stair details need verification.',
        whyItMatters: 'Stair riser, tread, width, and headroom directly govern safety and code compliance.',
        recommendedAction:
          fallbackAction ||
          'Confirm riser, tread, landing, and headroom dimensions during detailed architectural drafting.',
        isMandatory: false,
      };
    case 'lighting_ventilation':
      return {
        title: `${subject.key === 'layout' ? 'Daylight & ventilation' : `${subject.singular} ventilation`} needs review`,
        explanation:
          fallbackExplanation ||
          'Limited exterior wall exposure restricts natural daylight or cross-ventilation potential.',
        whyItMatters: 'Daylight and airflow estimates indicate whether mechanical exhaust or a shaft is needed.',
        recommendedAction:
          fallbackAction ||
          'Confirm an exhaust shaft or mechanical ventilation, or choose a scheme prioritizing light and ventilation.',
        isMandatory: false,
      };
    case 'adjacency_zoning':
      return {
        title: 'Room arrangement can be improved',
        explanation:
          fallbackExplanation ||
          'Two spaces are placed with suboptimal privacy or functional separation.',
        whyItMatters: 'Good zoning separates quiet private bedrooms from active public and service rooms.',
        recommendedAction:
          fallbackAction ||
          'Try an alternative scheme profile or review room adjacencies with your architect.',
        isMandatory: false,
      };
    case 'setback_site':
      return {
        title: 'Site setbacks or plot coverage constraint',
        explanation:
          fallbackExplanation ||
          'The layout interacts closely with plot boundaries, setbacks, or maximum ground coverage.',
        whyItMatters: 'Local building bylaws restrict footprint size and minimum boundary offsets.',
        recommendedAction:
          fallbackAction ||
          'Check your captured plot boundary, reduce ground coverage, or add a storey to meet programme needs.',
        isMandatory: true,
      };
    case 'mandatory_constraint':
      return {
        title: fallbackTitle || 'Client requirement unmet',
        explanation: fallbackExplanation || 'An explicit requirement from your project brief could not be satisfied.',
        whyItMatters: fallbackWhy || 'Mandatory project constraints must be resolved or explicitly adjusted.',
        recommendedAction: fallbackAction || 'Review the conflicting brief constraints and regenerate.',
        isMandatory: true,
      };
    case 'certificate_check':
      return {
        title: fallbackTitle || 'Critical design issue',
        explanation: fallbackExplanation || 'A mandatory validation check did not pass on the current layout.',
        whyItMatters: fallbackWhy || 'The plan cannot be certified while mandatory checks remain unresolved.',
        recommendedAction: fallbackAction || 'Inspect the failing check in Technical Details and adjust plot or programme inputs.',
        isMandatory: true,
      };
    default:
      return {
        title: fallbackTitle || 'Design observation',
        explanation: fallbackExplanation,
        whyItMatters: fallbackWhy,
        recommendedAction: fallbackAction || 'Review this note in Technical Details with your project architect.',
        isMandatory: false,
      };
  }
}

/* ------------------------------------------------------------------ */
/* Canonical Issue Aggregator                                         */
/* ------------------------------------------------------------------ */

interface DraftGroup {
  canonicalId: string;
  rootCauseKey: RootCauseKey;
  subjectKey: string;
  subject: ArchetypeInfo;
  fallbackTitle: string;
  fallbackExplanation: string;
  fallbackWhy: string;
  fallbackAction: string;
  severity: AggregatedSeverity;
  resolutionState: AggregatedResolutionState;
  isMandatory: boolean;
  canAutoFix: boolean;
  floors: Set<number>;
  roomIds: Set<string>;
  sourceEngines: Set<IssueSourceEngine>;
  sourceRecords: IssueSourceRecord[];
  highlightTarget: ValidationHighlightTarget | null;
}

const STATE_PRIORITY: Record<AggregatedResolutionState, number> = {
  needs_fix: 5,
  needs_input: 4,
  pro_review: 3,
  info: 2,
  auto_resolved: 1,
};

function mergeInto(
  map: Map<string, DraftGroup>,
  params: {
    groupBucket: 'active' | 'resolved' | 'info';
    rootCauseKey: RootCauseKey;
    subjectKey: string;
    subject: ArchetypeInfo;
    title: string;
    explanation: string;
    whyItMatters: string;
    recommendedAction: string;
    severity: AggregatedSeverity;
    resolutionState: AggregatedResolutionState;
    isMandatory?: boolean;
    canAutoFix?: boolean;
    floorIndex: number | null;
    roomIds: string[];
    source: IssueSourceEngine;
    record: IssueSourceRecord;
  },
) {
  const canonicalId = `${params.groupBucket}::${params.rootCauseKey}::${params.subjectKey}`;
  const existing = map.get(canonicalId);
  if (!existing) {
    const g: DraftGroup = {
      canonicalId,
      rootCauseKey: params.rootCauseKey,
      subjectKey: params.subjectKey,
      subject: params.subject,
      fallbackTitle: params.title,
      fallbackExplanation: params.explanation,
      fallbackWhy: params.whyItMatters,
      fallbackAction: params.recommendedAction,
      severity: params.severity,
      resolutionState: params.resolutionState,
      isMandatory: Boolean(params.isMandatory),
      canAutoFix: Boolean(params.canAutoFix),
      floors: new Set(),
      roomIds: new Set(),
      sourceEngines: new Set([params.source]),
      sourceRecords: [params.record],
      highlightTarget: params.record.highlightTarget ?? null,
    };
    if (params.floorIndex !== null && Number.isFinite(params.floorIndex)) g.floors.add(params.floorIndex);
    for (const rid of params.roomIds) if (rid) g.roomIds.add(rid);
    map.set(canonicalId, g);
    return;
  }

  // Upward-only severity & mandatory reconciliation.
  if (SEVERITY_RANK[params.severity] > SEVERITY_RANK[existing.severity]) {
    existing.severity = params.severity;
  }
  if (STATE_PRIORITY[params.resolutionState] > STATE_PRIORITY[existing.resolutionState]) {
    existing.resolutionState = params.resolutionState;
  }
  if (params.isMandatory) existing.isMandatory = true;
  if (params.canAutoFix) existing.canAutoFix = true;

  // Prefer richer explanation/action when current is empty or shorter boilerplate.
  if (!existing.fallbackExplanation && params.explanation) existing.fallbackExplanation = params.explanation;
  if (!existing.fallbackWhy && params.whyItMatters) existing.fallbackWhy = params.whyItMatters;
  if ((!existing.fallbackAction || existing.fallbackAction.length < 15) && params.recommendedAction) {
    existing.fallbackAction = params.recommendedAction;
  }
  if (!existing.highlightTarget && params.record.highlightTarget) {
    existing.highlightTarget = params.record.highlightTarget;
  }

  if (params.floorIndex !== null && Number.isFinite(params.floorIndex)) existing.floors.add(params.floorIndex);
  for (const rid of params.roomIds) if (rid) existing.roomIds.add(rid);
  existing.sourceEngines.add(params.source);

  // Deduplicate exact identical source record signature (same ruleId + message + floor).
  const sig = `${params.record.ruleId}|${params.record.floorIndex ?? ''}|${params.record.rawMessage}`;
  const alreadyPresent = existing.sourceRecords.some(
    (r) => `${r.ruleId}|${r.floorIndex ?? ''}|${r.rawMessage}` === sig,
  );
  if (!alreadyPresent) {
    existing.sourceRecords.push(params.record);
  }
}

function finalizeGroup(g: DraftGroup): AggregatedIssue {
  const floors = Array.from(g.floors).sort((a, b) => a - b);
  const floorLabels = floors.map(formatFloorLabel);
  const affectedRoomIds = Array.from(g.roomIds).sort();
  const distinctBaseRooms = new Set(affectedRoomIds.map(baseRoomKey));
  const affectedCount = distinctBaseRooms.size || affectedRoomIds.length;

  let affectedSummary = '';
  if (affectedCount > 1 && floors.length > 0) {
    affectedSummary = `${affectedCount} ${g.subject.plural} across ${formatFloorList(floors)}`;
  } else if (affectedCount === 1 && floors.length > 1) {
    affectedSummary = `1 ${g.subject.singular.toLowerCase()} across ${formatFloorList(floors)}`;
  } else if (floors.length > 0) {
    affectedSummary = formatFloorList(floors);
  } else if (affectedCount > 0) {
    affectedSummary = affectedRoomIds.slice(0, 3).map(cleanRoomDisplay).join(', ');
  } else {
    affectedSummary = 'Whole building';
  }

  const copy = buildHumanCopy(
    g.rootCauseKey,
    g.subject,
    g.fallbackTitle,
    g.fallbackExplanation,
    g.fallbackWhy,
    g.fallbackAction,
    floors.length,
    affectedCount,
  );

  return {
    canonicalId: g.canonicalId,
    rootCauseKey: g.rootCauseKey,
    subjectKey: g.subjectKey,
    subjectLabel: g.subject.singular,
    title: copy.title,
    explanation: copy.explanation,
    whyItMatters: copy.whyItMatters,
    severity: g.severity,
    resolutionState: g.resolutionState,
    isMandatory: g.isMandatory || copy.isMandatory,
    canAutoFix: g.canAutoFix,
    recommendedAction: copy.recommendedAction,
    floors,
    floorLabels,
    affectedRoomIds,
    affectedCount,
    affectedSummary,
    sourceEngines: Array.from(g.sourceEngines),
    sourceRecords: g.sourceRecords,
    highlightTarget: g.highlightTarget,
  };
}

function subjectForFinding(rootCause: RootCauseKey, finding: ValidationFinding): { key: string; info: ArchetypeInfo } {
  const els: AffectedElement[] = (finding.affected_elements ?? []).filter(
    (e) => e.element_type !== 'building' && e.element_type !== 'floor',
  );
  if (rootCause === 'room_overlap') {
    const pairKey = els
      .map((e) => baseRoomKey(e.element_id))
      .filter(Boolean)
      .sort()
      .slice(0, 2)
      .join('__');
    const info = { key: pairKey || 'overlap', singular: 'Room overlap', plural: 'room overlaps' };
    return { key: info.key, info };
  }
  if (els.length > 0) {
    const primary = els[0];
    const info = extractRoomArchetype(primary.label || primary.element_id);
    return { key: info.key, info };
  }
  const info = extractRoomArchetype(finding.title || finding.rule_id);
  return { key: info.key, info };
}

function isRuleCoveredByGroup(
  activeMap: Map<string, DraftGroup>,
  rootCause: RootCauseKey,
  roomIds: string[],
  floorIndex: number | null,
  subjectKey: string,
): boolean {
  const target = activeMap.get(`active::${rootCause}::${subjectKey}`);
  if (!target) return false;
  if (roomIds.length > 0 && target.roomIds.size > 0) {
    return roomIds.some((id) => target.roomIds.has(id));
  }
  if (floorIndex !== null && target.floors.has(floorIndex)) return true;
  return true;
}

/**
 * Aggregate every validation, certificate, resolution, requirement, and warning
 * finding into a single canonical, deduplicated, evidence-preserving list.
 */
export function aggregateBlueprintIssues(
  floorPlan: FloorPlanResponse | null | undefined,
  warningReport?: WarningReport | null,
): IssueAggregationResult {
  const empty: IssueAggregationResult = {
    activeIssues: [],
    autoResolvedIssues: [],
    infoIssues: [],
    counts: {
      critical: 0,
      high: 0,
      medium: 0,
      low: 0,
      info: 0,
      mandatoryUnmet: 0,
      actionable: 0,
      autoResolved: 0,
      needsInput: 0,
      proReview: 0,
      canAutoFix: 0,
    },
    sourceTotal: 0,
    deduplicatedCount: 0,
  };
  if (!floorPlan) return empty;

  const activeMap = new Map<string, DraftGroup>();
  const resolvedMap = new Map<string, DraftGroup>();
  const infoMap = new Map<string, DraftGroup>();
  const dvGroupRules = new Set<string>();
  const remainingGroupRules = new Set<string>();
  let rawRecordCount = 0;

  // 1. Selection fallback (mandatory: user requested programme wasn't drawn).
  const snap = (floorPlan.params_snapshot ?? {}) as Record<string, any>;
  if (snap.selection_path === 'fallback_legal_programme') {
    const unplaced = Array.isArray(snap.selection_unplaced_rooms)
      ? snap.selection_unplaced_rooms.map((r: unknown) => String(r))
      : [];
    const reason = String(snap.selection_fallback_reason ?? '').trim();
    rawRecordCount += 1;
    mergeInto(activeMap, {
      groupBucket: 'active',
      rootCauseKey: 'selection_fallback',
      subjectKey: 'programme',
      subject: { key: 'programme', singular: 'Selected layout', plural: 'selected layouts' },
      title: 'Selected layout could not be drawn',
      explanation: reason
        ? `The selected programme could not be drawn (${reason}). The legal baseline programme is displayed instead.`
        : 'The selected programme could not be drawn. The legal baseline programme is displayed instead.',
      whyItMatters: 'The drawing does not match the layout option you requested.',
      recommendedAction: 'Review the unplaced spaces, adjust storeys or plot coverage, and regenerate.',
      severity: 'critical',
      resolutionState: 'needs_input',
      isMandatory: true,
      floorIndex: null,
      roomIds: unplaced,
      source: 'selection_fallback',
      record: {
        source: 'selection_fallback',
        ruleId: 'SELECTION-FALLBACK',
        rawMessage: reason || 'Requested programme replaced by legal fallback.',
        floorIndex: null,
        elementIds: unplaced,
      },
    });
  }

  // 2. Unmet requirements — distinguish non-room constraint rows (target_area,
  // exclusions, count requirements) from actual missing rooms so target-area
  // conflicts merge cleanly into ONE root-cause card instead of producing
  // "Required room missing: Target area".
  for (const unmet of floorPlan.unmet_requirements ?? []) {
    const roomId = String(unmet.room_id ?? '').trim();
    if (!roomId) continue;
    const reason = String(unmet.reason ?? 'Could not be placed inside permitted footprint.').trim();
    const isTargetArea = /^(target_area|built_up_area|total_area)$/i.test(roomId);
    const isExclusion = /^exclude_/i.test(roomId);
    const isCountReq = /^(bedrooms|bathrooms)_\d+$/i.test(roomId);
    rawRecordCount += 1;

    if (isTargetArea) {
      mergeInto(activeMap, {
        groupBucket: 'active',
        rootCauseKey: 'area_infeasible',
        subjectKey: 'total_area',
        subject: { key: 'total_area', singular: 'Target area', plural: 'target areas' },
        title: 'Requested area is not feasible',
        explanation: reason,
        whyItMatters: 'The generated floor area cannot match your stated target without changing site constraints or programme.',
        recommendedAction:
          floorPlan.area_reconciliation?.alternatives?.[0]?.explanation ||
          'Revise the target built-up area, reduce units per floor, or trim optional spaces before regenerating.',
        severity: 'critical',
        resolutionState: 'needs_input',
        isMandatory: true,
        floorIndex: null,
        roomIds: [],
        source: 'unmet_requirements',
        record: {
          source: 'unmet_requirements',
          ruleId: 'REQ-FORM-TARGET-AREA',
          rawMessage: reason,
          floorIndex: null,
          elementIds: [],
        },
      });
      continue;
    }

    if (isExclusion) {
      const exName = cleanRoomDisplay(roomId.replace(/^exclude_/i, ''));
      mergeInto(activeMap, {
        groupBucket: 'active',
        rootCauseKey: 'mandatory_constraint',
        subjectKey: `exclude_${exName.toLowerCase().replace(/\s+/g, '_')}`,
        subject: { key: 'exclusion', singular: exName || 'Excluded room', plural: 'excluded rooms' },
        title: `Excluded room appeared: ${exName}`,
        explanation: reason,
        whyItMatters: 'A room you explicitly excluded is present in the generated layout.',
        recommendedAction: 'Switch layout scheme or adjust the programme to omit the excluded space.',
        severity: 'critical',
        resolutionState: 'needs_input',
        isMandatory: true,
        floorIndex: null,
        roomIds: [roomId],
        source: 'unmet_requirements',
        record: {
          source: 'unmet_requirements',
          ruleId: 'REQ-EXCLUSION',
          rawMessage: `${roomId}: ${reason}`,
          floorIndex: null,
          elementIds: [roomId],
        },
      });
      continue;
    }

    const subj = extractRoomArchetype(roomId);
    mergeInto(activeMap, {
      groupBucket: 'active',
      rootCauseKey: 'room_missing',
      subjectKey: subj.key,
      subject: subj,
      title: isCountReq
        ? `Required ${subj.singular.toLowerCase()} count not met`
        : `Required room missing: ${cleanRoomDisplay(roomId)}`,
      explanation: reason,
      whyItMatters: 'A requirement from your project brief could not be satisfied on the current footprint.',
      recommendedAction: 'Revise the requested room count, adjust permitted coverage, or add a floor if compatible with target area.',
      severity: 'critical',
      resolutionState: 'needs_input',
      isMandatory: true,
      floorIndex: extractFloorFromText(roomId),
      roomIds: [roomId],
      source: 'unmet_requirements',
      record: {
        source: 'unmet_requirements',
        ruleId: 'UNMET-REQUIREMENT',
        rawMessage: `${roomId}: ${reason}`,
        floorIndex: extractFloorFromText(roomId),
        elementIds: [roomId],
      },
    });
  }

  // 3. Area reconciliation infeasible / significant mismatch.
  const areaRec = floorPlan.area_reconciliation;
  if (areaRec && (areaRec.status === 'INFEASIBLE_TARGET' || areaRec.status === 'OVER_TARGET' || areaRec.status === 'UNDER_TARGET')) {
    rawRecordCount += 1;
    const isInfeasible = areaRec.status === 'INFEASIBLE_TARGET';
    const msg =
      areaRec.discrepancy_cause ||
      (isInfeasible
        ? 'Requested total built-up area cannot fit within plot setbacks, coverage, and floor count.'
        : 'Generated total built-up area falls outside the target tolerance.');
    mergeInto(activeMap, {
      groupBucket: 'active',
      rootCauseKey: 'area_infeasible',
      subjectKey: 'total_area',
      subject: { key: 'total_area', singular: 'Target area', plural: 'target areas' },
      title: isInfeasible ? 'Requested area is not feasible' : 'Generated area differs from target',
      explanation: msg,
      whyItMatters: 'The generated floor area cannot match your stated target without changing site constraints or programme.',
      recommendedAction:
        areaRec.alternatives?.[0]?.explanation ||
        'Revise the target built-up area, reduce units per floor, or adjust the requested programme.',
      severity: isInfeasible ? 'critical' : 'high',
      resolutionState: 'needs_input',
      isMandatory: isInfeasible,
      floorIndex: null,
      roomIds: [],
      source: 'area_reconciliation',
      record: {
        source: 'area_reconciliation',
        ruleId: `AREA-RECONCILIATION-${areaRec.status}`,
        rawMessage: msg,
        floorIndex: null,
        elementIds: [],
        measuredValue:
          areaRec.generated_total_built_up_sqft != null
            ? `${Math.round(areaRec.generated_total_built_up_sqft)} sq ft generated`
            : null,
        expectedValue:
          areaRec.requested_total_area_sqft != null
            ? `${Math.round(areaRec.requested_total_area_sqft)} sq ft requested`
            : null,
      },
    });
  }

  // 4. Resolution report — auto-resolved history (kept separate from active).
  const resReport = floorPlan.resolution_report;
  if (resReport) {
    for (const item of resReport.auto_resolved_items ?? []) {
      const rootCause = classifyRootCause(item.rule_id, `${item.title} ${item.root_cause}`, item.category);
      const subj = extractRoomArchetype(item.affected_elements?.[0] || item.title || item.rule_id);
      rawRecordCount += 1;
      mergeInto(resolvedMap, {
        groupBucket: 'resolved',
        rootCauseKey: rootCause,
        subjectKey: subj.key,
        subject: subj,
        title: item.title,
        explanation: item.root_cause,
        whyItMatters: item.why_it_matters,
        recommendedAction: 'No action required — verified after automatic adjustment.',
        severity: mapResolutionSeverity(item.severity),
        resolutionState: 'auto_resolved',
        floorIndex: typeof item.floor_index === 'number' ? item.floor_index : extractFloorFromText(item.affected_elements?.[0] ?? ''),
        roomIds: item.affected_elements ?? [],
        source: 'resolution_report',
        record: {
          source: 'resolution_report',
          ruleId: item.rule_id,
          findingId: item.issue_id,
          rawMessage: item.evidence || item.root_cause || item.title,
          floorIndex: typeof item.floor_index === 'number' ? item.floor_index : null,
          elementIds: item.affected_elements ?? [],
          verificationBasis: item.verification_basis,
        },
      });
    }
  }

  // 5. Design Validation findings (richest geometric source with highlight targets).
  for (const f of floorPlan.design_validation?.findings ?? []) {
    if (f.severity === 'PASS') continue;
    const rootCause = classifyRootCause(f.rule_id, `${f.title} ${f.explanation}`, f.category);
    const { key: subjectKey, info: subject } = subjectForFinding(rootCause, f);
    const els = (f.affected_elements ?? [])
      .filter((e) => e.element_type !== 'building' && e.element_type !== 'floor')
      .map((e) => e.element_id);
    const floorIdx =
      typeof f.floor_index === 'number'
        ? f.floor_index
        : (f.affected_elements ?? []).find((e) => typeof e.floor_index === 'number')?.floor_index ?? null;
    const sev = mapValidationSeverity(f.severity, f.rule_id);
    const isInfoOnly = f.severity === 'INFO' && f.confidence_status !== 'requires_professional_review';
    const isProReview = f.confidence_status === 'requires_professional_review' || f.verification_basis === 'requires_verification';
    const bucket: 'active' | 'info' = isInfoOnly ? 'info' : 'active';
    const resolutionState: AggregatedResolutionState = isInfoOnly
      ? 'info'
      : isProReview
        ? 'pro_review'
        : 'needs_fix';
    const highlightTarget = buildHighlightTarget(f);

    const dvRuleKey = `${bucket}::${rootCause}::${subjectKey}|${f.rule_id.toUpperCase()}`;
    dvGroupRules.add(dvRuleKey);
    rawRecordCount += 1;
    mergeInto(bucket === 'info' ? infoMap : activeMap, {
      groupBucket: bucket,
      rootCauseKey: rootCause,
      subjectKey,
      subject,
      title: f.title,
      explanation: f.explanation,
      whyItMatters: f.why_it_matters,
      recommendedAction: f.suggested_action || '',
      severity: sev,
      resolutionState,
      isMandatory: sev === 'critical',
      floorIndex: floorIdx,
      roomIds: els,
      source: 'design_validation',
      record: {
        source: 'design_validation',
        ruleId: f.rule_id,
        findingId: f.finding_id,
        rawMessage: `${f.title}: ${f.explanation}`,
        floorIndex: floorIdx,
        elementIds: els,
        measuredValue: f.measured_value ?? null,
        expectedValue: f.expected_requirement ?? null,
        verificationBasis: f.verification_basis,
        confidenceStatus: f.confidence_status,
        highlightTarget,
      },
    });
  }

  // 6. Resolution report — remaining_items & next_steps (enriches auto-fix & status).
  if (resReport) {
    const consumeResolution = (item: ResolutionItem) => {
      const rootCause = classifyRootCause(item.rule_id, `${item.title} ${item.root_cause}`, item.category);
      const subj = extractRoomArchetype(item.affected_elements?.[0] || item.title || item.rule_id);
      const bucket: 'active' | 'info' = item.resolution_status === 'informational' ? 'info' : 'active';
      const state: AggregatedResolutionState =
        item.resolution_status === 'requires_user_input'
          ? 'needs_input'
          : item.resolution_status === 'requires_professional_review'
            ? 'pro_review'
            : item.resolution_status === 'informational'
              ? 'info'
              : 'needs_fix';
      const targetMap = bucket === 'info' ? infoMap : activeMap;
      const roomIds = item.affected_elements ?? [];
      const floorIdx = typeof item.floor_index === 'number' ? item.floor_index : extractFloorFromText(roomIds[0] ?? '');

      const remRuleKey = `${bucket}::${rootCause}::${subj.key}|${item.rule_id.toUpperCase()}`;
      remainingGroupRules.add(remRuleKey);
      if (!dvGroupRules.has(remRuleKey)) {
        rawRecordCount += 1;
      }
      mergeInto(targetMap, {
        groupBucket: bucket,
        rootCauseKey: rootCause,
        subjectKey: subj.key,
        subject: subj,
        title: item.title,
        explanation: item.root_cause,
        whyItMatters: item.why_it_matters,
        recommendedAction: item.recommended_action,
        severity: mapResolutionSeverity(item.severity),
        resolutionState: state,
        isMandatory: item.severity === 'critical',
        canAutoFix: item.auto_repairable,
        floorIndex: floorIdx,
        roomIds,
        source: 'resolution_report',
        record: {
          source: 'resolution_report',
          ruleId: item.rule_id,
          findingId: item.issue_id,
          rawMessage: item.evidence || item.root_cause || item.title,
          floorIndex: floorIdx,
          elementIds: roomIds,
          verificationBasis: item.verification_basis,
        },
      });
    };
    for (const item of resReport.remaining_items ?? []) consumeResolution(item);

    const consumeStep = (step: ActionableNextStep) => {
      const rootCause = classifyRootCause(step.rule_id, `${step.title} ${step.problem}`);
      const subj = extractRoomArchetype(step.affected_elements?.[0] || step.title || step.rule_id);
      const bucket: 'active' | 'info' = step.resolution_status === 'informational' ? 'info' : 'active';
      const state: AggregatedResolutionState =
        step.resolution_status === 'requires_user_input'
          ? 'needs_input'
          : step.resolution_status === 'requires_professional_review'
            ? 'pro_review'
            : step.resolution_status === 'informational'
              ? 'info'
              : 'needs_fix';
      const roomIds = step.affected_elements ?? [];
      const floorIdx = extractFloorFromText(roomIds[0] ?? '');
      const stepRuleKey = `${bucket}::${rootCause}::${subj.key}|${step.rule_id.toUpperCase()}`;
      if (!dvGroupRules.has(stepRuleKey) && !remainingGroupRules.has(stepRuleKey)) {
        rawRecordCount += 1;
      }
      mergeInto(bucket === 'info' ? infoMap : activeMap, {
        groupBucket: bucket,
        rootCauseKey: rootCause,
        subjectKey: subj.key,
        subject: subj,
        title: step.title,
        explanation: step.problem,
        whyItMatters: step.why_it_matters,
        recommendedAction: step.action_hint ? `${step.suggested_fix} ${step.action_hint}`.trim() : step.suggested_fix,
        severity: mapResolutionSeverity(step.severity),
        resolutionState: state,
        isMandatory: step.severity === 'critical',
        canAutoFix: step.can_auto_fix,
        floorIndex: floorIdx,
        roomIds,
        source: 'resolution_report',
        record: {
          source: 'resolution_report',
          ruleId: step.rule_id,
          findingId: step.step_id,
          rawMessage: `${step.title}: ${step.problem}`,
          floorIndex: floorIdx,
          elementIds: roomIds,
        },
      });
    };
    for (const step of resReport.next_steps ?? []) consumeStep(step);
  }

  // 7. Mathematical Certificate failures — NEVER dropped even if unmatched!
  const certFailures = floorPlan.mathematical_certificate?.failures ?? [];
  for (const rawFailure of certFailures) {
    const text = String(rawFailure ?? '').trim();
    if (!text) continue;
    const ruleId = (text.split(':', 1)[0] ?? '').trim().split(/\s+/)[0] || 'CERTIFICATE-FAIL';
    const rootCause = classifyRootCause(ruleId, text);
    const roomIds = extractRoomIdsFromText(text);
    const subj = roomIds.length > 0 ? extractRoomArchetype(roomIds[0]) : extractRoomArchetype(text);
    const floorIdx = extractFloorFromText(text);
    rawRecordCount += 1;

    // Attach to existing matching group (merging evidence & lifting severity to critical!)
    // or create its own critical card so no certificate failure is ever lost.
    mergeInto(activeMap, {
      groupBucket: 'active',
      rootCauseKey: rootCause === 'general_advisory' ? 'certificate_check' : rootCause,
      subjectKey: subj.key,
      subject: subj,
      title: `Critical check failed: ${subj.singular}`,
      explanation: text,
      whyItMatters: 'This failure prevents the floor plan from receiving a valid mathematical certificate.',
      recommendedAction: '',
      severity: 'critical',
      resolutionState: 'needs_fix',
      isMandatory: true,
      floorIndex: floorIdx,
      roomIds,
      source: 'mathematical_certificate',
      record: {
        source: 'mathematical_certificate',
        ruleId,
        rawMessage: text,
        floorIndex: floorIdx,
        elementIds: roomIds,
      },
    });
  }

  // 8. Warning report unresolved breaches — capture any breach not yet represented.
  if (warningReport) {
    for (const rawBreach of warningReport.truth.unresolvedBreaches ?? []) {
      const text = String(rawBreach ?? '').trim();
      if (!text) continue;
      const ruleId = (text.split(':', 1)[0] ?? '').trim().split(/\s+/)[0] || 'BREACH';
      const rootCause = classifyRootCause(ruleId, text);
      const roomIds = extractRoomIdsFromText(text);
      const subj = roomIds.length > 0 ? extractRoomArchetype(roomIds[0]) : extractRoomArchetype(text);
      const floorIdx = extractFloorFromText(text);
      rawRecordCount += 1;

      const covered = isRuleCoveredByGroup(activeMap, rootCause, roomIds, floorIdx, subj.key);
      // Always merge (never discard!) — if covered, preserves verbatim breach evidence on that card.
      mergeInto(activeMap, {
        groupBucket: 'active',
        rootCauseKey: rootCause,
        subjectKey: subj.key,
        subject: subj,
        title: covered ? '' : `Issue requiring attention: ${subj.singular}`,
        explanation: covered ? '' : text,
        whyItMatters: 'Unresolved breaches affect certification and layout quality.',
        recommendedAction: '',
        severity: /^(ROOM-OVERLAP|PROGRAMME-DEFICIT|SELECTION-FALLBACK|PROP-HARD|GATE-FAIL)/i.test(ruleId)
          ? 'critical'
          : 'high',
        resolutionState: 'needs_fix',
        isMandatory: /^(PROGRAMME-DEFICIT|SELECTION-FALLBACK|ROOM-OVERLAP|GATE-FAIL)/i.test(ruleId),
        floorIndex: floorIdx,
        roomIds,
        source: 'warning_report',
        record: {
          source: 'warning_report',
          ruleId,
          rawMessage: text,
          floorIndex: floorIdx,
          elementIds: roomIds,
        },
      });
    }
  }

  const sortIssues = (list: AggregatedIssue[]) =>
    list.sort((a, b) => {
      const sDiff = SEVERITY_RANK[b.severity] - SEVERITY_RANK[a.severity];
      if (sDiff !== 0) return sDiff;
      if (a.isMandatory !== b.isMandatory) return a.isMandatory ? -1 : 1;
      if (b.floors.length !== a.floors.length) return b.floors.length - a.floors.length;
      return a.title.localeCompare(b.title);
    });

  const activeIssues = sortIssues(Array.from(activeMap.values()).map(finalizeGroup));
  const autoResolvedIssues = sortIssues(Array.from(resolvedMap.values()).map(finalizeGroup));
  const infoIssues = sortIssues(Array.from(infoMap.values()).map(finalizeGroup));

  const counts = {
    critical: activeIssues.filter((i) => i.severity === 'critical').length,
    high: activeIssues.filter((i) => i.severity === 'high').length,
    medium: activeIssues.filter((i) => i.severity === 'medium').length,
    low: activeIssues.filter((i) => i.severity === 'low').length,
    info: infoIssues.length,
    mandatoryUnmet: activeIssues.filter((i) => i.isMandatory).length,
    actionable: activeIssues.length,
    autoResolved: autoResolvedIssues.length,
    needsInput: activeIssues.filter((i) => i.resolutionState === 'needs_input').length,
    proReview: activeIssues.filter((i) => i.resolutionState === 'pro_review').length,
    canAutoFix: activeIssues.filter((i) => i.canAutoFix).length,
  };

  const totalCards = activeIssues.length + autoResolvedIssues.length + infoIssues.length;
  return {
    activeIssues,
    autoResolvedIssues,
    infoIssues,
    counts,
    sourceTotal: rawRecordCount,
    deduplicatedCount: Math.max(0, rawRecordCount - totalCards),
  };
}

/* ------------------------------------------------------------------ */
/* Remediation Option Matching                                        */
/* ------------------------------------------------------------------ */

const ROOT_CAUSE_OPTION_HINTS: Partial<Record<RootCauseKey, string[]>> = {
  room_dimensions: ['enlarge_plate', 'add_storey', 'reduce_programme'],
  room_missing: ['add_storey', 'enlarge_plate', 'reduce_programme'],
  area_infeasible: ['add_storey', 'enlarge_plate', 'reduce_programme'],
  corridor_width: ['enlarge_plate', 'switch_scheme'],
  room_overlap: ['enlarge_plate', 'add_storey'],
  selection_fallback: ['add_storey', 'reduce_programme', 'switch_scheme'],
  lighting_ventilation: ['switch_scheme'],
  adjacency_zoning: ['switch_scheme'],
  setback_site: ['accept_rotation', 'add_storey', 'enlarge_plate'],
  certificate_check: ['add_storey', 'enlarge_plate', 'reduce_programme'],
};

/**
 * Attach each active issue to at most one real engine-measured RemediationOption
 * (preferring explicit rule-code / room-ID basis overlap, falling back to root-cause
 * matching). Returns both the matched map and any unmatched backend options so no
 * actionable engine card is ever lost.
 */
export type ActionCategory = 'auto' | 'user_confirmation' | 'manual_review';

/**
 * Classify a remediation option strictly into:
 *  - `auto`: deterministic layout adjustment preserving client brief
 *  - `user_confirmation`: materially alters storeys, dwellings, rooms, or coverage
 *  - `manual_review`: blocked constraint, history block, cycle, or professional check
 */
export function actionCategoryForOption(option: RemediationOption): ActionCategory {
  if (
    option.available === false ||
    option.blocked_by_history ||
    option.cycle_detected ||
    !option.patch ||
    Object.keys(option.patch).length === 0
  ) {
    return 'manual_review';
  }
  if (
    option.execution_mode === 'assisted_input' ||
    option.requires_user_confirmation ||
    option.details?.requires_confirmation ||
    option.details?.changes_client_brief
  ) {
    return 'user_confirmation';
  }
  return 'auto';
}

export function matchRemediationOptions(
  issues: readonly AggregatedIssue[],
  options: readonly RemediationOption[] | null | undefined,
): {
  byIssueId: Record<string, RemediationOption>;
  unmatchedOptions: RemediationOption[];
} {
  const byIssueId: Record<string, RemediationOption> = {};
  const list = Array.isArray(options) ? options : [];
  if (list.length === 0) return { byIssueId, unmatchedOptions: [] };

  const usedIds = new Set<string>();

  for (const issue of issues) {
    const issueCodes = new Set(issue.sourceRecords.map((r) => r.ruleId.toUpperCase()));
    const issueRooms = new Set(issue.affectedRoomIds.map(baseRoomKey));
    let best: { opt: RemediationOption; score: number } | null = null;

    for (const opt of list) {
      const basisCodes = (opt.basis?.codes ?? []).map((c: unknown) => String(c).toUpperCase());
      const basisRooms = (opt.basis?.rooms ?? []).map((r: unknown) => baseRoomKey(String(r)));
      let basisScore = 0;

      for (const code of basisCodes) {
        if (issueCodes.has(code)) basisScore += 6;
      }
      for (const room of basisRooms) {
        if (issueRooms.has(room)) basisScore += 4;
      }
      if (opt.target_issue && opt.target_issue === issue.rootCauseKey) {
        basisScore += 5;
      }
      // Never attach a blocked constraint option (`available: false`) via a
      // generic root-cause hint when the backend linked no matching basis.
      if (opt.available === false && basisScore === 0) continue;

      let score = basisScore;
      const hints = ROOT_CAUSE_OPTION_HINTS[issue.rootCauseKey] ?? [];
      const hintIdx = hints.indexOf(opt.id);
      if (hintIdx >= 0) score += 3 - hintIdx * 0.5;
      if (opt.available !== false && opt.effect) score += 0.25;

      if (score >= 2.5 && (!best || score > best.score)) {
        best = { opt, score };
      }
    }

    if (best) {
      byIssueId[issue.canonicalId] = best.opt;
      usedIds.add(best.opt.id);
    }
  }

  const unmatchedOptions = list.filter((opt) => !usedIds.has(opt.id));
  return { byIssueId, unmatchedOptions };
}

/* ------------------------------------------------------------------ */
/* Section A — Blueprint Overview Facts                               */
/* ------------------------------------------------------------------ */

export function buildOverviewFacts(
  floorPlan: FloorPlanResponse,
  plotWidthM: number,
  plotDepthM: number,
  floors: number,
  typology: string,
  planVerdict: 'CERTIFIED' | 'ADVISORY' | 'NOT-CERTIFIED-FAIL-STAMP',
): OverviewFacts {
  const canonicalTypology = normalizeTypology(typology || floorPlan.multi_storey?.building_typology);
  const env =
    floorPlan.multi_storey?.floors?.[0]?.envelope ??
    floorPlan.rectangles?.envelope ??
    null;
  const envW = env && 'width' in env ? Number(env.width) : 0;
  const envD = env && 'depth' in env ? Number(env.depth) : env && 'height' in env ? Number((env as any).height) : 0;
  const buildingDimensions =
    envW > 0 && envD > 0 ? `${envW.toFixed(1)} × ${envD.toFixed(1)} m` : '—';

  const plotDimensions =
    plotWidthM > 0 && plotDepthM > 0 ? `${plotWidthM.toFixed(1)} × ${plotDepthM.toFixed(1)} m` : '—';

  const floorCount = floorPlan.multi_storey?.total_storeys ?? floors ?? 1;
  const builtUpSqm =
    floorPlan.multi_storey?.total_built_up_area_sqm ??
    floorPlan.metrics?.total_built_up_sqm ??
    0;
  const builtUpSqft = builtUpSqm * 10.7639;
  const builtUpAreaLabel =
    builtUpSqm > 0
      ? `${builtUpSqm.toFixed(1)} m² (${Math.round(builtUpSqft).toLocaleString()} sq ft)`
      : '—';

  const roomCount = floorPlan.multi_storey?.floors
    ? floorPlan.multi_storey.floors.reduce((sum, fl) => sum + (fl.rooms?.length ?? 0), 0)
    : (floorPlan.placements?.length ?? 0);

  const verdictMeta =
    planVerdict === 'CERTIFIED'
      ? {
          label: 'Certified',
          tone: 'green' as const,
          subline: 'All mandatory checks passed for the generated layout.',
        }
      : planVerdict === 'ADVISORY'
        ? {
            label: 'Certified with advisories',
            tone: 'amber' as const,
            subline: 'Mandatory checks passed; review advisory notes below.',
          }
        : {
            label: 'Needs revision — not certified',
            tone: 'red' as const,
            subline: 'One or more mandatory checks failed. Review Fix & Improve below.',
          };

  return {
    plotDimensions,
    buildingDimensions,
    floorsLabel: formatStoreysChip(floorCount),
    floorCount,
    builtUpAreaLabel,
    roomCount,
    configurationLabel: TYPOLOGY_LABELS[canonicalTypology] ?? canonicalTypology,
    verdictToken: planVerdict,
    verdictLabel: verdictMeta.label,
    verdictTone: verdictMeta.tone,
    verdictSubline: verdictMeta.subline,
  };
}

/* ------------------------------------------------------------------ */
/* Section B — Design Status Summary (non-conflated dimensions)       */
/* ------------------------------------------------------------------ */

export function buildDesignStatusSummary(
  floorPlan: FloorPlanResponse,
  warningReport: WarningReport | null | undefined,
  aggregated: IssueAggregationResult,
  planVerdict: 'CERTIFIED' | 'ADVISORY' | 'NOT-CERTIFIED-FAIL-STAMP',
): DesignStatusSummary {
  const compliance = floorPlan.constraint_compliance as Record<string, any> | undefined;
  const unmetReqs = floorPlan.unmet_requirements ?? [];
  const hasConstraintReport = Boolean(compliance && typeof compliance.total_checked === 'number');
  const satisfiedCount = hasConstraintReport ? Number(compliance?.satisfied_count ?? 0) : 0;
  const totalChecked = hasConstraintReport ? Number(compliance?.total_checked ?? 0) : 0;
  const unmetFromReport = hasConstraintReport ? Number(compliance?.unmet_mandatory_count ?? 0) : 0;
  const unmetCount = Math.max(
    unmetFromReport,
    unmetReqs.length +
      ((floorPlan.params_snapshot as any)?.selection_path === 'fallback_legal_programme' ? 1 : 0) +
      (floorPlan.area_reconciliation?.status === 'INFEASIBLE_TARGET' ? 1 : 0),
  );
  const unmetItems: string[] = unmetReqs.map(
    (u) => `${cleanRoomDisplay(u.room_id)}: ${u.reason}`,
  );
  if (floorPlan.area_reconciliation?.status === 'INFEASIBLE_TARGET') {
    unmetItems.push(
      floorPlan.area_reconciliation.discrepancy_cause ||
        'Requested total built-up area is infeasible for the site envelope.',
    );
  }

  // Separate non-combined dimensions (never collapse into one misleading score).
  const cert = floorPlan.mathematical_certificate || floorPlan.multi_storey?.mathematical_certificate;
  const geomOk = cert
    ? Boolean(cert.non_overlap && cert.containment && cert.connectivity_bfs)
    : null;
  const overlapCount = aggregated.activeIssues.filter((i) => i.rootCauseKey === 'room_overlap').length;

  const qualityScore = floorPlan.quality_scorecard?.composite_advisory_score;
  const hardPass = floorPlan.quality_scorecard?.statutory_hard_pass;

  const envIssues = aggregated.activeIssues.filter((i) => i.rootCauseKey === 'lighting_ventilation').length;

  const dimensions: StatusDimensionPill[] = [
    {
      id: 'compliance',
      label: 'Formal compliance',
      value:
        planVerdict === 'CERTIFIED'
          ? 'Certified'
          : planVerdict === 'ADVISORY'
            ? 'Advisory'
            : 'Not certified',
      note: 'Server verdict from certificate & validation gate',
      tone: planVerdict === 'CERTIFIED' ? 'green' : planVerdict === 'ADVISORY' ? 'amber' : 'red',
    },
    {
      id: 'geometry',
      label: 'Layout geometry',
      value:
        overlapCount > 0
          ? `${overlapCount} conflict${overlapCount === 1 ? '' : 's'}`
          : geomOk === true
            ? 'Valid'
            : geomOk === false
              ? 'Issues found'
              : 'Not checked',
      note: 'Non-overlap, containment & connectivity',
      tone: overlapCount > 0 || geomOk === false ? 'red' : geomOk === true ? 'green' : 'neutral',
    },
    {
      id: 'requirements',
      label: 'Requirements',
      value:
        unmetCount > 0
          ? `${unmetCount} unmet`
          : hasConstraintReport
            ? `${satisfiedCount}/${totalChecked} met`
            : 'All placed',
      note: 'Requested rooms & mandatory brief rules',
      tone: unmetCount > 0 ? 'red' : 'green',
    },
    {
      id: 'quality',
      label: 'Architectural quality',
      value:
        typeof qualityScore === 'number'
          ? `${qualityScore.toFixed(0)}/100`
          : 'Not scored',
      note:
        hardPass === false
          ? 'Advisory only — does not override failed compliance'
          : 'Advisory multi-dimension estimate',
      tone:
        typeof qualityScore !== 'number'
          ? 'neutral'
          : hardPass === false
            ? 'amber'
            : qualityScore >= 75
              ? 'green'
              : 'amber',
    },
    {
      id: 'environment',
      label: 'Light & ventilation',
      value: envIssues > 0 ? `${envIssues} to review` : 'Estimated',
      note: 'Heuristic exposure estimate (not a simulation)',
      tone: envIssues > 0 ? 'amber' : 'neutral',
    },
  ];

  const criticalCount = aggregated.counts.critical;
  const rawCertFailureCount = warningReport?.truth.counts.certificateFailures ?? 0;

  const overallTone: 'green' | 'amber' | 'red' =
    planVerdict === 'NOT-CERTIFIED-FAIL-STAMP'
      ? 'red'
      : planVerdict === 'ADVISORY' || aggregated.counts.actionable > 0
        ? 'amber'
        : 'green';

  const overallHeadline =
    planVerdict === 'NOT-CERTIFIED-FAIL-STAMP'
      ? 'This design needs changes before it can be certified'
      : planVerdict === 'ADVISORY'
        ? 'Core layout is valid with items to review'
        : aggregated.counts.critical > 0 || aggregated.counts.high > 0
          ? 'Layout passed certificate checks; review flagged validation errors below'
          : aggregated.counts.actionable > 0
            ? 'Layout is certified; optional improvements are listed below'
            : 'Layout passes all mandatory and design checks';

  const certCheckSuffix =
    rawCertFailureCount > criticalCount
      ? ` (${rawCertFailureCount} failing checks)`
      : '';

  const overallExplanation =
    planVerdict === 'NOT-CERTIFIED-FAIL-STAMP'
      ? criticalCount > 0
        ? `${criticalCount} critical issue group${criticalCount === 1 ? '' : 's'}${certCheckSuffix} remain. Start with the top items in Fix & Improve below; technical records remain available in Technical Details.`
        : 'One or more mandatory certification checks failed. Review Fix & Improve and Technical Details below.'
      : aggregated.counts.actionable > 0
        ? `${aggregated.counts.actionable} grouped item${aggregated.counts.actionable === 1 ? '' : 's'} need attention or review.`
        : 'No unresolved design issues were detected on this layout.';

  return {
    overallTone,
    overallHeadline,
    overallExplanation,
    mandatory: {
      hasConstraintReport,
      satisfiedCount,
      totalChecked,
      unmetCount,
      unmetItems,
    },
    criticalCount,
    actionableCount: aggregated.counts.actionable,
    autoResolvedCount: aggregated.counts.autoResolved,
    needsInputCount: aggregated.counts.needsInput,
    proReviewCount: aggregated.counts.proReview,
    dimensions,
  };
}

/* ------------------------------------------------------------------ */
/* Section D.4 — Room Dimension Details                               */
/* ------------------------------------------------------------------ */

export function collectRoomSchedule(floorPlan: FloorPlanResponse | null | undefined): RoomScheduleRow[] {
  if (!floorPlan) return [];
  const rows: RoomScheduleRow[] = [];

  if (floorPlan.multi_storey?.floors?.length) {
    for (const fl of floorPlan.multi_storey.floors) {
      for (const r of fl.rooms ?? []) {
        const w = Number(r.width_m ?? 0);
        const d = Number(r.depth_m ?? 0);
        const minDim = Math.min(w, d);
        const maxDim = Math.max(w, d);
        const aspect = r.aspect_ratio ?? (minDim > 0 ? maxDim / minDim : null);
        rows.push({
          roomId: r.room_id,
          roomName: r.room_name || cleanRoomDisplay(r.room_id),
          floorIndex: fl.floor_index,
          floorLabel: formatFloorLabel(fl.floor_index),
          widthM: w,
          depthM: d,
          areaSqm: Number(r.area_sqm ?? w * d),
          aspectRatio: aspect,
          zone: r.zone_category || r.zone || '—',
          isWet: Boolean(r.identity?.is_wet || (r.fixtures && r.fixtures.length > 0)),
          requiresExteriorWall: Boolean(r.requires_exterior_wall),
          measurementNote: r.identity?.clear_area_basis || 'gross',
        });
      }
    }
    return rows;
  }

  for (const r of floorPlan.placements ?? []) {
    const w = Number(r.width_m ?? r.width ?? 0);
    const d = Number(r.depth_m ?? r.height ?? 0);
    const minDim = Math.min(w, d);
    const maxDim = Math.max(w, d);
    rows.push({
      roomId: r.room_id,
      roomName: r.room_name || cleanRoomDisplay(r.room_id),
      floorIndex: 0,
      floorLabel: formatFloorLabel(0),
      widthM: w,
      depthM: d,
      areaSqm: Number(r.area_sqm ?? w * d),
      aspectRatio: minDim > 0 ? maxDim / minDim : null,
      zone: r.zone || '—',
      isWet: /bath|wc|toilet|kitchen/i.test(r.room_name || r.room_id),
      requiresExteriorWall: false,
      measurementNote: 'gross',
    });
  }
  return rows;
}
