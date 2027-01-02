import React, { useMemo, useState } from 'react';
import { Icon } from '../Icon';
import {
  BASIS_LABELS,
  buildHighlightTarget,
  CATEGORY_LABELS,
  collectAffectedElements,
  collectValidationFloors,
  CONFIDENCE_LABELS,
  DEFAULT_VALIDATION_FILTERS,
  filterValidationFindings,
  type ValidationFilterState,
  type ValidationHighlightTarget,
  type ValidationSeverityFilter,
} from '../../services/designValidation';
import type {
  ArchitecturalQualityScorecard,
  DesignValidationReport,
  ResolutionReport,
  ResolutionStatus,
  ValidationCategory,
  ValidationConfigOverrides,
  ValidationFinding,
  ValidationSeverity,
} from '../../services/types';

interface DesignValidationPanelProps {
  report: DesignValidationReport | null | undefined;
  resolutionReport?: ResolutionReport | null;
  qualityScorecard?: ArchitecturalQualityScorecard | null;
  geometryHash?: string | null;
  isRevalidating?: boolean;
  validationError?: string | null;
  activeFindingId?: string | null;
  onSelectFinding?: (target: ValidationHighlightTarget | null) => void;
  onRevalidate?: (overrides?: ValidationConfigOverrides) => void;
}

const RESOLUTION_STATUS_LABEL: Record<ResolutionStatus, string> = {
  auto_resolved: 'Auto-resolved',
  repairable_unresolved: 'Auto-fix constrained',
  requires_user_input: 'Needs your input',
  requires_professional_review: 'Pro review',
  informational: 'Info',
};

const SEVERITY_CHIP: Record<ValidationSeverity, string> = {
  ERROR: 'bg-[var(--semantic-red)]/12 text-[var(--semantic-red-ink)] border border-[var(--semantic-red)]/30',
  WARNING: 'bg-[var(--semantic-amber)]/12 text-[var(--semantic-amber-ink)] border border-[var(--semantic-amber)]/30',
  INFO: 'bg-[var(--accent-tint)] text-[var(--accent-ink)] border border-[var(--accent)]/25',
  PASS: 'bg-[var(--semantic-green)]/12 text-[var(--semantic-green-ink)] border border-[var(--semantic-green)]/30',
};

const OVERALL_BADGE: Record<ValidationSeverity, { label: string; cls: string }> = {
  ERROR: { label: 'Errors Detected', cls: 'bg-[var(--semantic-red)] text-white' },
  WARNING: { label: 'Review Recommended', cls: 'bg-[var(--semantic-amber)] text-white' },
  INFO: { label: 'Informational Notes', cls: 'bg-[var(--accent)] text-[var(--accent-fg)]' },
  PASS: { label: 'All Checks Passed', cls: 'bg-[var(--semantic-green)] text-white' },
};

const SEVERITY_FILTERS: Array<{ key: ValidationSeverityFilter; label: string }> = [
  { key: 'ISSUES', label: 'Issues' },
  { key: 'ERROR', label: 'Errors' },
  { key: 'WARNING', label: 'Warnings' },
  { key: 'INFO', label: 'Info' },
  { key: 'PASS', label: 'Passed' },
  { key: 'ALL', label: 'All' },
];

export const DesignValidationPanel: React.FC<DesignValidationPanelProps> = ({
  report,
  resolutionReport = null,
  qualityScorecard = null,
  geometryHash = null,
  isRevalidating = false,
  validationError = null,
  activeFindingId = null,
  onSelectFinding,
  onRevalidate,
}) => {
  const [filters, setFilters] = useState<ValidationFilterState>(DEFAULT_VALIDATION_FILTERS);
  const [expandedIds, setExpandedIds] = useState<Record<string, boolean>>({});
  const [showConfig, setShowConfig] = useState(false);
  const [showScorecard, setShowScorecard] = useState(false);
  const [showLimitations, setShowLimitations] = useState(false);
  const [showAutoResolved, setShowAutoResolved] = useState(false);

  // Editable override draft state initialized from active report config when toggled
  const [draftStrictness, setDraftStrictness] = useState<'standard' | 'strict' | 'advisory'>(
    report?.config?.strictness_profile ?? 'standard',
  );
  const [draftCorridor, setDraftCorridor] = useState<string>(
    report?.config?.min_corridor_width_m != null ? String(report.config.min_corridor_width_m) : '',
  );
  const [draftInteriorDoor, setDraftInteriorDoor] = useState<string>(
    report?.config?.min_interior_door_width_m != null ? String(report.config.min_interior_door_width_m) : '',
  );
  const [draftEntranceDoor, setDraftEntranceDoor] = useState<string>(
    report?.config?.min_entrance_door_width_m != null ? String(report.config.min_entrance_door_width_m) : '',
  );
  const [draftMaxAspect, setDraftMaxAspect] = useState<string>('');
  const [draftKitchenWin, setDraftKitchenWin] = useState<boolean>(
    report?.config?.require_window_for_kitchen ?? true,
  );
  const [draftHabWin, setDraftHabWin] = useState<boolean>(
    report?.config?.require_window_for_habitable ?? true,
  );

  const findings = useMemo(() => report?.findings ?? [], [report?.findings]);
  const elements = useMemo(() => collectAffectedElements(findings), [findings]);
  const floors = useMemo(() => collectValidationFloors(findings), [findings]);
  const filtered = useMemo(() => filterValidationFindings(findings, filters), [findings, filters]);

  const hashMismatch = Boolean(
    report && geometryHash && report.geometry_hash && report.geometry_hash !== geometryHash,
  );

  const syncDraftFromReport = () => {
    if (!report?.config) return;
    setDraftStrictness(report.config.strictness_profile);
    setDraftCorridor(String(report.config.min_corridor_width_m));
    setDraftInteriorDoor(String(report.config.min_interior_door_width_m));
    setDraftEntranceDoor(String(report.config.min_entrance_door_width_m));
    setDraftKitchenWin(report.config.require_window_for_kitchen);
    setDraftHabWin(report.config.require_window_for_habitable);
  };

  const handleToggleConfig = () => {
    if (!showConfig) syncDraftFromReport();
    setShowConfig((prev) => !prev);
  };

  const buildOverrides = (): ValidationConfigOverrides => {
    const out: ValidationConfigOverrides = {
      strictness_profile: draftStrictness,
      require_window_for_kitchen: draftKitchenWin,
      require_window_for_habitable: draftHabWin,
    };
    const corr = parseFloat(draftCorridor);
    if (Number.isFinite(corr) && corr >= 0.6 && corr <= 4.0) out.min_corridor_width_m = corr;
    const idoor = parseFloat(draftInteriorDoor);
    if (Number.isFinite(idoor) && idoor >= 0.6 && idoor <= 2.5) out.min_interior_door_width_m = idoor;
    const edoor = parseFloat(draftEntranceDoor);
    if (Number.isFinite(edoor) && edoor >= 0.75 && edoor <= 3.5) out.min_entrance_door_width_m = edoor;
    const aspect = parseFloat(draftMaxAspect);
    if (Number.isFinite(aspect) && aspect >= 1.2 && aspect <= 6.0) out.max_aspect_ratio_override = aspect;
    return out;
  };

  const toggleExpand = (id: string) =>
    setExpandedIds((prev) => ({ ...prev, [id]: !prev[id] }));

  const handleSelectRow = (finding: ValidationFinding, preferredElementId?: string) => {
    if (!onSelectFinding) return;
    if (!preferredElementId && activeFindingId === finding.finding_id) {
      onSelectFinding(null);
      return;
    }
    const target = buildHighlightTarget(finding, preferredElementId);
    onSelectFinding(target);
  };

  // Empty state (e.g. legacy saved project without stored validation report)
  if (!report) {
    return (
      <section
        data-testid="design-validation-panel"
        aria-label="Design validation engine"
        className="w-full min-w-0 rounded-[12px] border border-[var(--hairline)] bg-[var(--card-bg-subtle)] p-4 space-y-2.5"
      >
        <div className="flex items-center justify-between gap-2 flex-wrap">
          <div className="flex items-center gap-2 min-w-0">
            <Icon name="shield-check" size={15} className="text-[var(--text-2)] shrink-0" />
            <h3 className="text-[13.5px] font-semibold text-[var(--text-1)] tracking-tight">
              Design Validation Engine
            </h3>
          </div>
          {onRevalidate && (
            <button
              type="button"
              onClick={() => onRevalidate()}
              disabled={isRevalidating}
              className="h-7 px-3 rounded-[9px] bg-[var(--accent)] hover:bg-[var(--accent-hover)] disabled:opacity-50 text-[var(--accent-fg)] text-[11px] font-semibold inline-flex items-center gap-1.5 cursor-pointer transition-ui"
            >
              <Icon name={isRevalidating ? 'loader' : 'refresh'} size={12} />
              <span>{isRevalidating ? 'Validating...' : 'Run validation'}</span>
            </button>
          )}
        </div>
        {validationError ? (
          <p role="alert" className="text-[11.5px] text-[var(--semantic-red-ink)]">
            {validationError}
          </p>
        ) : (
          <p className="text-[11.5px] text-[var(--text-3)]">
            No structured validation report is attached to this plan yet. Run validation to inspect room dimensions, circulation, doors, staircases, lighting/ventilation proxies, adjacency, and geometric conflicts.
          </p>
        )}
      </section>
    );
  }

  const { summary } = report;
  const badge = OVERALL_BADGE[summary.overall_status] ?? OVERALL_BADGE.INFO;
  const scorecardDims = qualityScorecard?.dimensions ? Object.entries(qualityScorecard.dimensions) : [];

  return (
    <section
      data-testid="design-validation-panel"
      data-overall-status={summary.overall_status}
      data-geometry-hash={report.geometry_hash}
      aria-label="Design validation engine report"
      className="w-full min-w-0 rounded-[12px] border border-[var(--hairline)] bg-[var(--card-bg-subtle)] p-3.5 sm:p-4 space-y-3"
    >
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-2 border-b border-[var(--hairline)] pb-2.5">
        <div className="min-w-0 space-y-0.5">
          <div className="flex flex-wrap items-center gap-2">
            <Icon name="shield-check" size={15} className="text-[var(--accent-ink)] shrink-0" />
            <h3 className="text-[13.5px] font-semibold text-[var(--text-1)] tracking-tight">
              Design Validation Engine
            </h3>
            <span
              data-testid="dv-overall-badge"
              className={`inline-flex items-center px-2 py-0.5 rounded-[6px] text-[10px] font-bold uppercase tracking-wider ${badge.cls}`}
            >
              {badge.label}
            </span>
            {report.config.is_user_override && (
              <span className="inline-flex items-center px-1.5 py-0.5 rounded-[6px] text-[9.5px] font-semibold bg-[var(--accent-tint)] text-[var(--accent-ink)] border border-[var(--accent)]/25">
                Custom profile
              </span>
            )}
          </div>
          <p className="text-[10.5px] text-[var(--text-3)] ui-font-tabular">
            {report.config.profile_name} · {report.floors_evaluated} floor{report.floors_evaluated === 1 ? '' : 's'} · {report.rooms_evaluated} rooms · {report.execution_ms.toFixed(1)} ms
            {report.geometry_hash ? ` · hash ${report.geometry_hash.slice(0, 8)}` : ''}
          </p>
        </div>

        <div className="flex items-center gap-1.5 shrink-0">
          {onRevalidate && (
            <>
              <button
                type="button"
                data-testid="dv-config-toggle"
                onClick={handleToggleConfig}
                aria-expanded={showConfig}
                className="h-7 px-2.5 rounded-[9px] border border-[var(--hairline)] bg-[var(--surface)] hover:bg-[var(--fill)] text-[var(--text-2)] text-[11px] font-medium inline-flex items-center gap-1 cursor-pointer transition-ui"
              >
                <Icon name="sliders" size={12} />
                <span>Requirements</span>
              </button>
              <button
                type="button"
                data-testid="dv-revalidate-btn"
                onClick={() => onRevalidate(showConfig ? buildOverrides() : undefined)}
                disabled={isRevalidating}
                className="h-7 px-2.5 rounded-[9px] bg-[var(--accent)] hover:bg-[var(--accent-hover)] disabled:opacity-50 text-[var(--accent-fg)] text-[11px] font-semibold inline-flex items-center gap-1 cursor-pointer transition-ui"
              >
                <Icon name={isRevalidating ? 'loader' : 'refresh'} size={12} />
                <span>{isRevalidating ? 'Validating...' : 'Re-validate'}</span>
              </button>
            </>
          )}
        </div>
      </div>

      {/* Stale hash or independent validation error */}
      {hashMismatch && (
        <div
          role="status"
          className="rounded-[9px] border border-[var(--semantic-amber)]/35 bg-[var(--semantic-amber)]/10 px-2.5 py-1.5 text-[11px] text-[var(--semantic-amber-ink)] flex items-center gap-1.5"
        >
          <Icon name="alert-triangle" size={13} className="shrink-0" />
          <span>Validation results belong to a different geometry revision. Click Re-validate to refresh.</span>
        </div>
      )}

      {validationError && (
        <div
          role="alert"
          data-testid="dv-error-banner"
          className="rounded-[9px] border border-[var(--semantic-red)]/35 bg-[var(--semantic-red)]/10 px-2.5 py-2 text-[11px] text-[var(--semantic-red-ink)] flex items-center justify-between gap-2"
        >
          <span>{validationError}</span>
          {onRevalidate && (
            <button
              type="button"
              onClick={() => onRevalidate()}
              className="underline font-semibold shrink-0 cursor-pointer"
            >
              Retry
            </button>
          )}
        </div>
      )}

      {report.input_warnings.length > 0 && (
        <div className="rounded-[9px] border border-[var(--semantic-amber)]/25 bg-[var(--semantic-amber)]/8 px-2.5 py-1.5 text-[10.5px] text-[var(--semantic-amber-ink)] space-y-0.5">
          <div className="font-semibold">Input normalization notices ({report.input_warnings.length})</div>
          {report.input_warnings.slice(0, 3).map((w, idx) => (
            <div key={idx}>{w}</div>
          ))}
        </div>
      )}

      {/* Configurable requirements override panel */}
      {showConfig && onRevalidate && (
        <div
          data-testid="dv-config-drawer"
          className="rounded-[9px] border border-[var(--hairline)] bg-[var(--surface)] p-3 space-y-2.5 text-[11px]"
        >
          <div className="flex items-center justify-between gap-2 flex-wrap">
            <span className="font-semibold text-[var(--text-1)]">Validation Profile Overrides</span>
            <span className="text-[10px] text-[var(--text-3)]">Re-evaluates current geometry without re-solving</span>
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
            <label className="space-y-1">
              <span className="text-[10px] text-[var(--text-3)] uppercase tracking-wider font-medium block">Strictness</span>
              <select
                value={draftStrictness}
                onChange={(e) => setDraftStrictness(e.target.value as 'standard' | 'strict' | 'advisory')}
                className="w-full h-8 px-2 rounded-[6px] border border-[var(--hairline)] bg-[var(--input-bg)] text-[var(--text-1)] text-[11px]"
              >
                <option value="standard">Standard</option>
                <option value="strict">Strict (escalate warnings)</option>
                <option value="advisory">Advisory (soften errors)</option>
              </select>
            </label>
            <label className="space-y-1">
              <span className="text-[10px] text-[var(--text-3)] uppercase tracking-wider font-medium block">Min corridor (m)</span>
              <input
                type="number"
                step="0.05"
                min="0.6"
                max="4.0"
                value={draftCorridor}
                onChange={(e) => setDraftCorridor(e.target.value)}
                className="w-full h-8 px-2 rounded-[6px] border border-[var(--hairline)] bg-[var(--input-bg)] text-[var(--text-1)] text-[11px] ui-font-tabular"
              />
            </label>
            <label className="space-y-1">
              <span className="text-[10px] text-[var(--text-3)] uppercase tracking-wider font-medium block">Min interior door (m)</span>
              <input
                type="number"
                step="0.05"
                min="0.6"
                max="2.5"
                value={draftInteriorDoor}
                onChange={(e) => setDraftInteriorDoor(e.target.value)}
                className="w-full h-8 px-2 rounded-[6px] border border-[var(--hairline)] bg-[var(--input-bg)] text-[var(--text-1)] text-[11px] ui-font-tabular"
              />
            </label>
            <label className="space-y-1">
              <span className="text-[10px] text-[var(--text-3)] uppercase tracking-wider font-medium block">Min entrance door (m)</span>
              <input
                type="number"
                step="0.05"
                min="0.75"
                max="3.5"
                value={draftEntranceDoor}
                onChange={(e) => setDraftEntranceDoor(e.target.value)}
                className="w-full h-8 px-2 rounded-[6px] border border-[var(--hairline)] bg-[var(--input-bg)] text-[var(--text-1)] text-[11px] ui-font-tabular"
              />
            </label>
            <label className="space-y-1">
              <span className="text-[10px] text-[var(--text-3)] uppercase tracking-wider font-medium block">Max aspect cap (1:x)</span>
              <input
                type="number"
                step="0.1"
                min="1.2"
                max="6.0"
                placeholder="Default"
                value={draftMaxAspect}
                onChange={(e) => setDraftMaxAspect(e.target.value)}
                className="w-full h-8 px-2 rounded-[6px] border border-[var(--hairline)] bg-[var(--input-bg)] text-[var(--text-1)] text-[11px] ui-font-tabular"
              />
            </label>
          </div>
          <div className="flex flex-wrap items-center gap-4 pt-1">
            <label className="inline-flex items-center gap-1.5 text-[var(--text-2)] cursor-pointer">
              <input
                type="checkbox"
                checked={draftKitchenWin}
                onChange={(e) => setDraftKitchenWin(e.target.checked)}
              />
              <span>Require kitchen exterior window</span>
            </label>
            <label className="inline-flex items-center gap-1.5 text-[var(--text-2)] cursor-pointer">
              <input
                type="checkbox"
                checked={draftHabWin}
                onChange={(e) => setDraftHabWin(e.target.checked)}
              />
              <span>Require habitable room windows</span>
            </label>
          </div>
          <div className="flex items-center justify-end gap-2 pt-1">
            <button
              type="button"
              onClick={() => {
                setDraftMaxAspect('');
                onRevalidate({});
              }}
              disabled={isRevalidating}
              className="h-7 px-2.5 rounded-[9px] border border-[var(--hairline)] text-[var(--text-2)] hover:bg-[var(--fill)] cursor-pointer text-[11px]"
            >
              Reset defaults
            </button>
            <button
              type="button"
              onClick={() => onRevalidate(buildOverrides())}
              disabled={isRevalidating}
              className="h-7 px-3 rounded-[9px] bg-[var(--accent)] text-[var(--accent-fg)] hover:bg-[var(--accent-hover)] disabled:opacity-50 font-semibold cursor-pointer text-[11px]"
            >
              Apply &amp; Re-validate
            </button>
          </div>
        </div>
      )}

      {/* Resolution-aware summary: what BuildWise fixed vs what genuinely remains */}
      {resolutionReport && (
        <div
          data-testid="dv-resolution-summary"
          className="rounded-[9px] border border-[var(--hairline)] bg-[var(--surface)] p-2.5 space-y-2 text-[10.5px]"
        >
          <div className="flex flex-wrap items-center justify-between gap-2 ui-font-tabular">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[var(--text-2)]">
              <span>Detected: <strong className="text-[var(--text-1)]">{resolutionReport.summary.issues_detected}</strong></span>
              <span className="text-[var(--semantic-green-ink)]">
                Auto-resolved: <strong>{resolutionReport.summary.issues_auto_resolved}</strong>
              </span>
              <span>Remaining: <strong className="text-[var(--text-1)]">{resolutionReport.summary.issues_remaining}</strong></span>
              {resolutionReport.summary.requires_user_input > 0 && (
                <span className="text-[var(--semantic-amber-ink)]">
                  Needs input: <strong>{resolutionReport.summary.requires_user_input}</strong>
                </span>
              )}
              {resolutionReport.summary.requires_professional_review > 0 && (
                <span>
                  Pro review: <strong className="text-[var(--text-1)]">{resolutionReport.summary.requires_professional_review}</strong>
                </span>
              )}
            </div>
            {resolutionReport.auto_resolved_items.length > 0 && (
              <button
                type="button"
                data-testid="dv-auto-resolved-toggle"
                onClick={() => setShowAutoResolved((v) => !v)}
                aria-expanded={showAutoResolved}
                className="text-[10.5px] font-semibold text-[var(--semantic-green-ink)] hover:underline cursor-pointer"
              >
                {showAutoResolved ? 'Hide auto-resolved' : `View ${resolutionReport.auto_resolved_items.length} fixed`}
              </button>
            )}
          </div>

          {showAutoResolved && resolutionReport.auto_resolved_items.length > 0 && (
            <ul
              data-testid="dv-auto-resolved-list"
              className="space-y-1 border-t border-[var(--hairline)] pt-2"
            >
              {resolutionReport.auto_resolved_items.map((item) => (
                <li
                  key={item.issue_id}
                  className="rounded-[6px] bg-[var(--semantic-green)]/8 border border-[var(--semantic-green)]/20 px-2 py-1.5 space-y-0.5"
                >
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="font-mono text-[9.5px] font-bold text-[var(--semantic-green-ink)]">
                      {item.rule_id}
                    </span>
                    <span className="font-semibold text-[var(--text-1)]">{item.title}</span>
                    {item.revalidated && (
                      <span className="px-1 py-0.5 rounded-[4px] bg-[var(--semantic-green)]/15 text-[9px] font-semibold text-[var(--semantic-green-ink)]">
                        Revalidated
                      </span>
                    )}
                  </div>
                  <p className="text-[10px] text-[var(--text-2)]">{item.evidence || item.root_cause}</p>
                </li>
              ))}
            </ul>
          )}

          {resolutionReport.next_steps.length > 0 && (
            <div data-testid="dv-next-steps" className="border-t border-[var(--hairline)] pt-2 space-y-1.5">
              <div className="text-[10px] font-bold uppercase tracking-[0.06em] text-[var(--text-2)]">
                What to do next ({resolutionReport.next_steps.length})
              </div>
              <ol className="space-y-1.5">
                {resolutionReport.next_steps.slice(0, 5).map((step) => (
                  <li
                    key={step.step_id}
                    className="rounded-[6px] border border-[var(--hairline)] bg-[var(--card-bg-subtle)] px-2 py-1.5 space-y-0.5"
                  >
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="font-mono text-[9.5px] font-bold text-[var(--text-2)]">
                        {step.priority}. {step.rule_id}
                      </span>
                      <span className="font-semibold text-[var(--text-1)]">{step.title}</span>
                      <span className="px-1.5 py-0.5 rounded-[4px] bg-[var(--fill)] text-[9px] font-semibold text-[var(--text-2)]">
                        {RESOLUTION_STATUS_LABEL[step.resolution_status]}
                      </span>
                    </div>
                    <p className="text-[10px] text-[var(--text-2)] leading-snug">{step.suggested_fix}</p>
                    {step.action_hint && (
                      <p className="text-[9.5px] text-[var(--accent-ink)] leading-snug">{step.action_hint}</p>
                    )}
                  </li>
                ))}
              </ol>
            </div>
          )}
        </div>
      )}

      {/* Overview KPI Strip */}
      <div
        data-testid="dv-summary-strip"
        className="grid grid-cols-5 gap-px bg-[var(--hairline)] border border-[var(--hairline)] rounded-[9px] overflow-hidden text-center ui-font-tabular"
      >
        <div className="bg-[var(--surface)] py-2 px-1">
          <div className="text-[15px] font-semibold text-[var(--text-1)] leading-none">{summary.total_issues}</div>
          <div className="text-[9.5px] text-[var(--text-3)] mt-1 uppercase tracking-wider">Issues</div>
        </div>
        <div className="bg-[var(--surface)] py-2 px-1">
          <div className={`text-[15px] font-semibold leading-none ${summary.errors > 0 ? 'text-[var(--semantic-red-ink)]' : 'text-[var(--text-2)]'}`}>
            {summary.errors}
          </div>
          <div className="text-[9.5px] text-[var(--text-3)] mt-1 uppercase tracking-wider">Errors</div>
        </div>
        <div className="bg-[var(--surface)] py-2 px-1">
          <div className={`text-[15px] font-semibold leading-none ${summary.warnings > 0 ? 'text-[var(--semantic-amber-ink)]' : 'text-[var(--text-2)]'}`}>
            {summary.warnings}
          </div>
          <div className="text-[9.5px] text-[var(--text-3)] mt-1 uppercase tracking-wider">Warnings</div>
        </div>
        <div className="bg-[var(--surface)] py-2 px-1">
          <div className={`text-[15px] font-semibold leading-none ${summary.infos > 0 ? 'text-[var(--accent-ink)]' : 'text-[var(--text-2)]'}`}>
            {summary.infos}
          </div>
          <div className="text-[9.5px] text-[var(--text-3)] mt-1 uppercase tracking-wider">Info</div>
        </div>
        <div className="bg-[var(--surface)] py-2 px-1">
          <div className="text-[15px] font-semibold text-[var(--semantic-green-ink)] leading-none">{summary.passes}</div>
          <div className="text-[9.5px] text-[var(--text-3)] mt-1 uppercase tracking-wider">Passed</div>
        </div>
      </div>

      {/* Category Summary Chips (clickable quick-filter) */}
      <div className="flex flex-wrap gap-1.5" data-testid="dv-category-chips">
        {summary.by_category.map((cat) => {
          const active = filters.category === cat.category;
          const tone =
            cat.errors > 0
              ? 'border-[var(--semantic-red)]/35 text-[var(--semantic-red-ink)]'
              : cat.warnings > 0
                ? 'border-[var(--semantic-amber)]/35 text-[var(--semantic-amber-ink)]'
                : cat.infos > 0
                  ? 'border-[var(--accent)]/30 text-[var(--accent-ink)]'
                  : 'border-[var(--semantic-green)]/30 text-[var(--semantic-green-ink)]';
          const count = cat.errors + cat.warnings + cat.infos;
          return (
            <button
              key={cat.category}
              type="button"
              onClick={() =>
                setFilters((prev) => ({
                  ...prev,
                  category: prev.category === cat.category ? 'ALL' : cat.category,
                }))
              }
              aria-pressed={active}
              className={`px-2 py-1 rounded-[6px] border text-[10.5px] font-medium inline-flex items-center gap-1.5 cursor-pointer transition-ui ui-font-tabular ${
                active ? 'bg-[var(--accent-tint)] border-[var(--accent)]/60 text-[var(--accent-ink)] font-semibold' : `bg-[var(--surface)] hover:bg-[var(--fill)] ${tone}`
              }`}
            >
              <span>{cat.label}</span>
              <span className="font-mono text-[9.5px] opacity-80">
                {count > 0 ? count : 'OK'}
              </span>
            </button>
          );
        })}
      </div>

      {/* Evidence basis breakdown */}
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[10px] text-[var(--text-3)] ui-font-tabular">
        <span>Evidence basis:</span>
        <span>Geometric: <strong className="text-[var(--text-2)]">{summary.basis_counts.geometric_validation ?? 0}</strong></span>
        <span>Requirement: <strong className="text-[var(--text-2)]">{summary.basis_counts.configured_requirement ?? 0}</strong></span>
        <span>Best practice: <strong className="text-[var(--text-2)]">{summary.basis_counts.best_practice ?? 0}</strong></span>
        <span>Verify manually: <strong className="text-[var(--text-2)]">{summary.basis_counts.requires_verification ?? 0}</strong></span>
      </div>

      {/* Filter Controls */}
      <div className="flex flex-wrap items-center gap-2 pt-1 border-t border-[var(--hairline)]">
        <div className="flex flex-wrap items-center gap-1" role="group" aria-label="Filter validation findings by severity">
          {SEVERITY_FILTERS.map((opt) => (
            <button
              key={opt.key}
              type="button"
              data-testid={`dv-filter-${opt.key.toLowerCase()}`}
              onClick={() => setFilters((prev) => ({ ...prev, severity: opt.key }))}
              aria-pressed={filters.severity === opt.key}
              className={`h-6 px-2 rounded-[6px] text-[10.5px] font-semibold cursor-pointer transition-ui ${
                filters.severity === opt.key
                  ? 'bg-[var(--text-1)] text-[var(--bg-page)]'
                  : 'bg-[var(--fill)] text-[var(--text-2)] hover:text-[var(--text-1)]'
              }`}
            >
              {opt.label}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-1.5 ml-auto">
          <select
            aria-label="Filter by validation category"
            data-testid="dv-filter-category"
            value={filters.category}
            onChange={(e) => setFilters((prev) => ({ ...prev, category: e.target.value as ValidationCategory | 'ALL' }))}
            className="h-6 px-2 rounded-[6px] border border-[var(--hairline)] bg-[var(--surface)] text-[10.5px] text-[var(--text-1)]"
          >
            <option value="ALL">All categories</option>
            {Object.entries(CATEGORY_LABELS).map(([key, label]) => (
              <option key={key} value={key}>{label}</option>
            ))}
          </select>

          {elements.length > 0 && (
            <select
              aria-label="Filter by affected element"
              data-testid="dv-filter-element"
              value={filters.elementId}
              onChange={(e) => setFilters((prev) => ({ ...prev, elementId: e.target.value }))}
              className="h-6 px-2 rounded-[6px] border border-[var(--hairline)] bg-[var(--surface)] text-[10.5px] text-[var(--text-1)] max-w-[160px]"
            >
              <option value="ALL">All elements</option>
              {elements.map((el) => (
                <option key={el.id} value={el.id}>
                  {el.label} ({el.type})
                </option>
              ))}
            </select>
          )}

          {floors.length > 1 && (
            <select
              aria-label="Filter by floor"
              value={filters.floor}
              onChange={(e) => setFilters((prev) => ({ ...prev, floor: e.target.value === 'ALL' ? 'ALL' : Number(e.target.value) }))}
              className="h-6 px-2 rounded-[6px] border border-[var(--hairline)] bg-[var(--surface)] text-[10.5px] text-[var(--text-1)]"
            >
              <option value="ALL">All floors</option>
              {floors.map((fi) => (
                <option key={fi} value={fi}>Floor F{fi}</option>
              ))}
            </select>
          )}
        </div>
      </div>

      {/* Findings List */}
      <div className="space-y-1.5 max-h-[380px] overflow-y-auto overflow-x-clip overscroll-contain pr-0.5" data-testid="dv-findings-list">
        {filtered.length === 0 ? (
          <div
            data-testid="dv-empty-filtered"
            className="rounded-[9px] border border-[var(--hairline)] bg-[var(--surface)] py-5 px-3 text-center space-y-1"
          >
            <Icon name="check-circle" size={18} className="mx-auto text-[var(--semantic-green-ink)]" />
            <p className="text-[12px] font-medium text-[var(--text-1)]">
              {filters.severity === 'ISSUES' && summary.total_issues === 0
                ? 'No validation issues detected across all evaluated rules.'
                : 'No findings match the current filter selection.'}
            </p>
            {(filters.severity !== 'ISSUES' || filters.category !== 'ALL' || filters.elementId !== 'ALL' || filters.floor !== 'ALL') && (
              <button
                type="button"
                onClick={() => setFilters(DEFAULT_VALIDATION_FILTERS)}
                className="text-[11px] font-semibold text-[var(--accent-ink)] hover:underline cursor-pointer"
              >
                Reset filters
              </button>
            )}
          </div>
        ) : (
          filtered.map((finding) => {
            const isExpanded = Boolean(expandedIds[finding.finding_id]);
            const isHighlighted = activeFindingId === finding.finding_id;
            const highlightTarget = buildHighlightTarget(finding);
            return (
              <article
                key={finding.finding_id}
                data-testid="dv-finding-row"
                data-rule-id={finding.rule_id}
                data-severity={finding.severity}
                className={`rounded-[9px] border p-2.5 space-y-1.5 transition-ui ${
                  isHighlighted
                    ? 'border-[var(--accent)] bg-[var(--accent-tint)]/50'
                    : 'border-[var(--hairline)] bg-[var(--surface)]'
                }`}
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="min-w-0 flex-1 space-y-1">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className={`px-1.5 py-0.5 rounded-[5px] font-mono text-[9.5px] font-bold uppercase tracking-wider ${SEVERITY_CHIP[finding.severity]}`}>
                        {finding.severity}
                      </span>
                      <span className="font-mono text-[10px] font-semibold text-[var(--text-2)]">{finding.rule_id}</span>
                      <span className="text-[10px] text-[var(--text-3)]">{CATEGORY_LABELS[finding.category]}</span>
                      <span className="px-1.5 py-0.5 rounded-[5px] bg-[var(--fill)] text-[9.5px] text-[var(--text-2)]">
                        {BASIS_LABELS[finding.verification_basis]}
                      </span>
                      {typeof finding.floor_index === 'number' && (
                        <span className="px-1.5 py-0.5 rounded-[5px] bg-[var(--fill)] font-mono text-[9.5px] text-[var(--text-3)]">
                          F{finding.floor_index}
                        </span>
                      )}
                    </div>
                    <h4 className="text-[12px] font-semibold text-[var(--text-1)] leading-snug">
                      {finding.title}
                    </h4>
                  </div>

                  <div className="flex items-center gap-1 shrink-0">
                    {highlightTarget && onSelectFinding && (
                      <button
                        type="button"
                        data-testid={`dv-locate-${finding.rule_id}`}
                        onClick={() => handleSelectRow(finding)}
                        aria-pressed={isHighlighted}
                        title="Highlight affected element on the floor plan"
                        className={`h-6 px-2 rounded-[6px] text-[10px] font-semibold inline-flex items-center gap-1 cursor-pointer transition-ui ${
                          isHighlighted
                            ? 'bg-[var(--accent)] text-[var(--accent-fg)]'
                            : 'border border-[var(--hairline)] bg-[var(--fill)] text-[var(--text-1)] hover:border-[var(--accent)]/50'
                        }`}
                      >
                        <Icon name="crosshair" size={11} />
                        <span>{isHighlighted ? 'Highlighted' : 'Locate'}</span>
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => toggleExpand(finding.finding_id)}
                      aria-expanded={isExpanded}
                      className="h-6 px-1.5 rounded-[6px] text-[10px] font-semibold text-[var(--accent-ink)] hover:bg-[var(--fill)] cursor-pointer"
                    >
                      {isExpanded ? 'Less' : 'Details'}
                    </button>
                  </div>
                </div>

                {(finding.measured_value || finding.expected_requirement) && (
                  <div className="flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[10.5px] ui-font-tabular text-[var(--text-2)]">
                    {finding.measured_value && (
                      <span>Measured: <strong className="font-mono text-[var(--text-1)]">{finding.measured_value}</strong></span>
                    )}
                    {finding.expected_requirement && (
                      <span>Expected: <strong className="font-mono text-[var(--text-1)]">{finding.expected_requirement}</strong></span>
                    )}
                  </div>
                )}

                {finding.affected_elements.length > 0 && (
                  <div className="flex flex-wrap items-center gap-1">
                    {finding.affected_elements.slice(0, 6).map((el) => (
                      <button
                        key={`${finding.finding_id}-${el.element_id}`}
                        type="button"
                        onClick={() => handleSelectRow(finding, el.element_id)}
                        disabled={!onSelectFinding || el.element_type === 'building' || el.element_type === 'floor'}
                        className="px-1.5 py-0.5 rounded-[5px] bg-[var(--fill)] hover:bg-[var(--fill-hover)] text-[10px] font-mono text-[var(--text-2)] cursor-pointer disabled:cursor-default"
                      >
                        {el.label || el.element_id}
                      </button>
                    ))}
                  </div>
                )}

                {isExpanded && (
                  <div className="pt-2 border-t border-[var(--hairline)] space-y-1.5 text-[11px] leading-snug">
                    <p className="text-[var(--text-1)]">{finding.explanation}</p>
                    {finding.why_it_matters && (
                      <p className="text-[var(--text-2)]">
                        <strong className="text-[var(--text-1)]">Why it matters:</strong> {finding.why_it_matters}
                      </p>
                    )}
                    {finding.suggested_action && (
                      <p className="text-[var(--text-2)]">
                        <strong className="text-[var(--semantic-green-ink)]">Suggested action:</strong> {finding.suggested_action}
                      </p>
                    )}
                    <div className="flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[10px] text-[var(--text-3)]">
                      <span>Status: {CONFIDENCE_LABELS[finding.confidence_status] || finding.confidence_status}</span>
                      {finding.source_citation && <span>Source: {finding.source_citation}</span>}
                    </div>
                  </div>
                )}
              </article>
            );
          })
        )}
      </div>

      {/* Collapsible 13-dimension Quality Scorecard (previously unrendered backend data) */}
      {scorecardDims.length > 0 && (
        <div className="border-t border-[var(--hairline)] pt-2">
          <button
            type="button"
            onClick={() => setShowScorecard((v) => !v)}
            aria-expanded={showScorecard}
            className="w-full flex items-center justify-between text-[11px] font-semibold text-[var(--text-2)] hover:text-[var(--text-1)] cursor-pointer"
          >
            <span className="inline-flex items-center gap-1.5">
              <Icon name="chevron-down" size={12} className={`transition-transform ${showScorecard ? 'rotate-180' : ''}`} />
              <span>13-Dimension Quality Scorecard</span>
            </span>
            <span className="font-mono text-[10px] text-[var(--text-3)] ui-font-tabular">
              {qualityScorecard?.composite_advisory_score != null ? `Advisory avg ${qualityScorecard.composite_advisory_score.toFixed(1)}/100` : 'See breakdown'}
            </span>
          </button>
          {showScorecard && (
            <div className="mt-2 grid grid-cols-1 sm:grid-cols-2 gap-1.5 ui-font-tabular">
              {scorecardDims.map(([key, dim]) => (
                <div
                  key={key}
                  className="rounded-[6px] border border-[var(--hairline)] bg-[var(--surface)] px-2 py-1.5 flex items-center justify-between gap-2 text-[10.5px]"
                  title={dim.detail}
                >
                  <span className="text-[var(--text-1)] truncate">{dim.dimension}</span>
                  <span className="font-mono shrink-0 text-[var(--text-2)]">
                    {dim.score != null ? `${Math.round(dim.score)}` : 'N/A'} · {dim.status}
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Honest Limitations Disclosure */}
      {report.limitations.length > 0 && (
        <div className="border-t border-[var(--hairline)] pt-2">
          <button
            type="button"
            onClick={() => setShowLimitations((v) => !v)}
            aria-expanded={showLimitations}
            className="inline-flex items-center gap-1.5 text-[10.5px] font-medium text-[var(--text-3)] hover:text-[var(--text-2)] cursor-pointer"
          >
            <Icon name="info" size={11} />
            <span>Scope &amp; validation limitations ({report.limitations.length})</span>
          </button>
          {showLimitations && (
            <ul className="mt-1.5 space-y-1 pl-4 list-disc text-[10.5px] text-[var(--text-3)] leading-snug">
              {report.limitations.map((lim, idx) => (
                <li key={idx}>{lim}</li>
              ))}
            </ul>
          )}
        </div>
      )}
    </section>
  );
};
