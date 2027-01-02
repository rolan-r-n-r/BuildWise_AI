import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Icon } from '../Icon';
import { Skeleton } from './Skeleton';
import { SchemePicker, type SchemeSelectionStatus } from '../SchemePicker';
import { TechnicalDetailsSection, type SubsectionId } from './TechnicalDetailsSection';
import { fetchRemediationOptions } from '../../services/api';
import {
  effectLine,
  hashPlan,
  readRemediationCache,
  writeRemediationCache,
} from '../../services/planAdvisor';
import {
  actionCategoryForOption,
  aggregateBlueprintIssues,
  buildDesignStatusSummary,
  buildOverviewFacts,
  matchRemediationOptions,
  type AggregatedIssue,
  type AggregatedResolutionState,
  type AggregatedSeverity,
} from '../../services/issueAggregation';
import type { ValidationHighlightTarget } from '../../services/designValidation';
import type {
  AttemptedActionRecord,
  DesignValidationReport,
  ExecutionReceipt,
  FloorPlanRequest,
  FloorPlanResponse,
  RemediationOption,
  RemediationOutcome,
  RemediationResponse,
  SchemeAlternative,
  ValidationConfigOverrides,
} from '../../services/types';
import type { RelaxationInput, WarningReport } from '../../services/warningReport';

const REMEDIATION_TIMEOUT_MS = 40000;
const REMEDIATION_ERROR_COOLDOWN_MS = 30000;
const REMEDIATION_RATE_LIMIT_COOLDOWN_MS = 60000;

// Module-level deduplication & failure cooldown keyed by planHash so StrictMode
// double-mounts, tab switches, or parent re-renders never spam /remediation.
const inFlightRemediation = new Map<string, Promise<RemediationResponse>>();
const failedRemediationCache = new Map<string, { until: number; message: string }>();

function withTimeout<T>(promise: Promise<T>, ms: number): Promise<T> {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error(`timeout after ${ms} ms`)), ms);
    promise.then(
      (value) => {
        clearTimeout(timer);
        resolve(value);
      },
      (error) => {
        clearTimeout(timer);
        reject(error);
      },
    );
  });
}

const SEVERITY_BADGE: Record<AggregatedSeverity, { label: string; cls: string }> = {
  critical: { label: 'Critical', cls: 'bg-[var(--semantic-red)]/12 text-[var(--semantic-red-ink)] border border-[var(--semantic-red)]/30' },
  high: { label: 'High', cls: 'bg-[var(--semantic-red)]/10 text-[var(--semantic-red-ink)] border border-[var(--semantic-red)]/25' },
  medium: { label: 'Medium', cls: 'bg-[var(--semantic-amber)]/12 text-[var(--semantic-amber-ink)] border border-[var(--semantic-amber)]/30' },
  low: { label: 'Low', cls: 'bg-[var(--fill)] text-[var(--text-2)] border border-[var(--hairline)]' },
  info: { label: 'Info', cls: 'bg-[var(--accent-tint)] text-[var(--accent-ink)] border border-[var(--accent)]/25' },
};

const STATE_BADGE: Record<AggregatedResolutionState, { label: string; cls: string }> = {
  needs_fix: { label: 'Action needed', cls: 'bg-[var(--surface)] text-[var(--text-2)] border border-[var(--hairline)]' },
  needs_input: { label: 'Needs your input', cls: 'bg-[var(--semantic-amber)]/10 text-[var(--semantic-amber-ink)] border border-[var(--semantic-amber)]/25' },
  pro_review: { label: 'Pro review', cls: 'bg-[var(--accent-tint)] text-[var(--accent-ink)] border border-[var(--accent)]/25' },
  auto_resolved: { label: 'Auto-resolved', cls: 'bg-[var(--semantic-green)]/12 text-[var(--semantic-green-ink)] border border-[var(--semantic-green)]/25' },
  info: { label: 'Note', cls: 'bg-[var(--fill)] text-[var(--text-3)] border border-[var(--hairline)]' },
};

const VERDICT_STYLE: Record<'green' | 'amber' | 'red', string> = {
  green: 'bg-[var(--semantic-green)] text-white',
  amber: 'bg-[var(--semantic-amber)] text-white',
  red: 'bg-[var(--semantic-red)] text-white',
};

const TONE_TEXT: Record<'green' | 'amber' | 'red' | 'neutral', string> = {
  green: 'text-[var(--semantic-green-ink)]',
  amber: 'text-[var(--semantic-amber-ink)]',
  red: 'text-[var(--semantic-red-ink)]',
  neutral: 'text-[var(--text-2)]',
};

const TONE_DOT: Record<'green' | 'amber' | 'red' | 'neutral', string> = {
  green: 'bg-[var(--semantic-green)]',
  amber: 'bg-[var(--semantic-amber)]',
  red: 'bg-[var(--semantic-red)]',
  neutral: 'bg-[var(--text-3)]',
};

export interface BlueprintResultsViewProps {
  floorPlan: FloorPlanResponse;
  warningReport: WarningReport;
  relaxations: readonly RelaxationInput[];
  planVerdict: 'CERTIFIED' | 'ADVISORY' | 'NOT-CERTIFIED-FAIL-STAMP';
  plotWidthM: number;
  plotDepthM: number;
  activeFloors: number;
  activeTypology: string;
  activeAreaSqft?: number;
  isGenerating: boolean;
  isPlanStale: boolean;
  selectionFallback?: { reason: string; unplaced: string[] } | null;
  viewerReady: boolean;
  viewerElement: React.ReactNode;
  schemeAlternatives: SchemeAlternative[];
  schemeProfile: string | null;
  schemeSelectionStatus: SchemeSelectionStatus;
  pendingSchemeProfile: string | null;
  schemeDisclosure: string | null;
  schemeFailingLayers: string[];
  onSelectScheme: (schemeId: string) => void;
  remediationRequest: Partial<FloorPlanRequest> | null;
  onApplyRemediation: (option: RemediationOption) => void;
  attemptedActions?: AttemptedActionRecord[];
  lastReceipt?: ExecutionReceipt | null;
  canRestorePrevious?: boolean;
  onRestorePrevious?: () => void;
  activeValidationReport: DesignValidationReport | null;
  activeValidationError: string | null;
  activeValidationHighlight: ValidationHighlightTarget | null;
  isRevalidating: boolean;
  onSelectValidationHighlight: (target: ValidationHighlightTarget | null) => void;
  onRevalidate: (overrides?: ValidationConfigOverrides) => void;
  showValidationGatePanel: boolean;
  aiProvider?: string;
  aiModel?: string;
  planKey: string | null;
  /** Test seams: bypass network for deterministic SSR/unit rendering. */
  testOptions?: RemediationOption[] | null;
  testOptionsError?: string | null;
  testLastReceipt?: ExecutionReceipt | null;
  testTechnicalOpen?: boolean;
  testOpenSubsection?: SubsectionId | null;
}

const OUTCOME_BADGE: Record<RemediationOutcome, { label: string; cls: string }> = {
  resolved: { label: 'Resolved', cls: 'bg-[var(--semantic-green)]/12 text-[var(--semantic-green-ink)] border border-[var(--semantic-green)]/30' },
  partially_resolved: { label: 'Partially resolved', cls: 'bg-[var(--accent-tint)] text-[var(--accent-ink)] border border-[var(--accent)]/30' },
  unresolved: { label: 'Unresolved', cls: 'bg-[var(--semantic-amber)]/15 text-[var(--semantic-amber-ink)] border border-[var(--semantic-amber)]/35' },
  failed: { label: 'Failed', cls: 'bg-[var(--semantic-red)]/12 text-[var(--semantic-red-ink)] border border-[var(--semantic-red)]/30' },
  superseded: { label: 'Superseded', cls: 'bg-[var(--fill)] text-[var(--text-2)] border border-[var(--hairline)]' },
};

function confirmationCopyForOption(option: RemediationOption): string {
  switch (option.id) {
    case 'add_storey':
      return 'I understand this changes the requested storey count and will re-run certification.';
    case 'single_unit':
      return 'I understand this changes the dwelling count and will re-run certification.';
    case 'reduce_programme':
      return 'I understand this removes the listed rooms from the requested programme.';
    case 'enlarge_plate':
      return 'I understand this increases permitted ground coverage and may change total built-up area.';
    default:
      return 'I understand this updates a project requirement and will re-run certification.';
  }
}

export const BlueprintResultsView: React.FC<BlueprintResultsViewProps> = ({
  floorPlan,
  warningReport,
  relaxations,
  planVerdict,
  plotWidthM,
  plotDepthM,
  activeFloors,
  activeTypology,
  activeAreaSqft,
  isGenerating,
  isPlanStale,
  selectionFallback = null,
  viewerReady,
  viewerElement,
  schemeAlternatives,
  schemeProfile,
  schemeSelectionStatus,
  pendingSchemeProfile,
  schemeDisclosure,
  schemeFailingLayers,
  onSelectScheme,
  remediationRequest,
  onApplyRemediation,
  attemptedActions = [],
  lastReceipt = null,
  canRestorePrevious = false,
  onRestorePrevious,
  activeValidationReport,
  activeValidationError,
  activeValidationHighlight,
  isRevalidating,
  onSelectValidationHighlight,
  onRevalidate,
  showValidationGatePanel,
  aiProvider,
  aiModel,
  planKey,
  testOptions,
  testOptionsError = null,
  testLastReceipt = null,
  testTechnicalOpen = false,
  testOpenSubsection = null,
}) => {
  const overviewRef = useRef<HTMLElement | null>(null);
  const planHash = useMemo(() => hashPlan(floorPlan, remediationRequest), [floorPlan, remediationRequest]);

  // Core pure derivations — single source of truth across Sections A–D.
  const aggregated = useMemo(
    () => aggregateBlueprintIssues(floorPlan, warningReport),
    [floorPlan, warningReport],
  );
  const overview = useMemo(
    () => buildOverviewFacts(floorPlan, plotWidthM, plotDepthM, activeFloors, activeTypology, planVerdict),
    [floorPlan, plotWidthM, plotDepthM, activeFloors, activeTypology, planVerdict],
  );
  const status = useMemo(
    () => buildDesignStatusSummary(floorPlan, warningReport, aggregated, planVerdict),
    [floorPlan, warningReport, aggregated, planVerdict],
  );

  // Guard state reset cleanly when switching to a different generated plan.
  const [options, setOptions] = useState<RemediationOption[] | null>(testOptions ?? null);
  const [optionsState, setOptionsState] = useState<'loading' | 'ready' | 'failed'>(
    testOptionsError ? 'failed' : testOptions !== undefined && testOptions !== null ? 'ready' : 'loading',
  );
  const [optionsNote, setOptionsNote] = useState<string | null>(testOptionsError);
  const [retryNonce, setRetryNonce] = useState(0);
  const [confirmed, setConfirmed] = useState<Record<string, boolean>>({});
  const [expandedIssueIds, setExpandedIssueIds] = useState<Record<string, boolean>>({});
  const [showAutoFixedPreview, setShowAutoFixedPreview] = useState(false);
  const [prevPlanHash, setPrevPlanHash] = useState<string>(planHash);

  if (prevPlanHash !== planHash) {
    setPrevPlanHash(planHash);
    setConfirmed({});
    setExpandedIssueIds({});
    setShowAutoFixedPreview(false);
    setRetryNonce(0);
    if (testOptions === undefined) {
      setOptions(null);
      setOptionsState(testOptionsError ? 'failed' : 'loading');
      setOptionsNote(testOptionsError);
    }
  }

  const hasRemediationRequest = Boolean(remediationRequest);
  const historyKey = `${attemptedActions.length}:${attemptedActions.map((a) => `${a.strategy_id}:${a.outcome ?? ''}`).join(',')}`;
  const remediationCacheKey = `${planHash}:h${historyKey}`;
  const latestPayloadRef = useRef({
    floorPlan,
    remediationRequest,
    warningReport,
    planVerdict,
    attemptedActions,
  });
  useEffect(() => {
    latestPayloadRef.current = {
      floorPlan,
      remediationRequest,
      warningReport,
      planVerdict,
      attemptedActions,
    };
  });

  // Fetch engine-measured remediation options at most once per (planHash, historyKey).
  // Keyed strictly on primitives so unrelated parent re-renders never trigger
  // duplicate POSTs or 429 retry loops; failures enter a short cooldown.
  useEffect(() => {
    if (testOptions !== undefined || testOptionsError !== null) return;
    let cancelled = false;

    const load = async () => {
      const {
        floorPlan: currentPlan,
        remediationRequest: currentRequest,
        warningReport: currentReport,
        planVerdict: currentVerdict,
        attemptedActions: currentHistory,
      } = latestPayloadRef.current;

      if (!hasRemediationRequest || !currentRequest) {
        setOptionsState('failed');
        setOptionsNote('No input snapshot is available for automatic fix previews on this plan.');
        return;
      }

      const cached = currentHistory.length === 0 ? readRemediationCache(planHash) : null;
      if (cached) {
        setOptions(cached.options);
        setOptionsState('ready');
        setOptionsNote(null);
        return;
      }

      const recentFailure = failedRemediationCache.get(remediationCacheKey);
      if (recentFailure && Date.now() < recentFailure.until) {
        setOptionsState('failed');
        setOptionsNote(recentFailure.message);
        return;
      }
      if (recentFailure) {
        failedRemediationCache.delete(remediationCacheKey);
      }

      setOptionsState('loading');
      setOptionsNote(null);

      let requestPromise = inFlightRemediation.get(remediationCacheKey);
      if (!requestPromise) {
        const placedRooms = Array.from(
          new Set(
            (currentPlan.multi_storey?.floors ?? [])
              .flatMap((fl) => fl.rooms ?? [])
              .map((room: any) => String(room.room_id).replace(/_F\d+$/, '')),
          ),
        );
        requestPromise = withTimeout(
          fetchRemediationOptions({
            request: currentRequest as FloorPlanRequest,
            warnings: currentPlan.warnings ?? [],
            plan_verdict: currentVerdict,
            placed_rooms: placedRooms,
            rotation_alternatives: (currentPlan.site_plan?.rotation_alternatives ??
              (currentPlan.qa as any)?.rotation_alternatives ??
              []) as Array<Record<string, any>>,
            scheme_alternatives: (currentPlan.scheme_alternatives ?? []).map((alt) => ({
              scheme_id: alt.scheme_id,
              label: alt.label,
              feasible: alt.feasible,
              score: alt.score,
            })),
            selected_scheme_id: currentPlan.selected_scheme_id ?? currentRequest.selected_scheme_id ?? null,
            strategy_selected: currentPlan.multi_storey?.strategy_selected ?? null,
            baseline: {
              warning_count: currentReport.totalMessages,
              failure_count: currentReport.tiers.T1.messages,
              relaxation_count: currentReport.relaxations.total,
              plate_area_m2:
                currentPlan.site_plan?.footprint?.area_sqm ??
                currentPlan.area_reconciliation?.ground_footprint_sqm ??
                null,
            },
            area_reconciliation: currentPlan.area_reconciliation ?? null,
            attempted_actions: currentHistory,
            plan_hash: planHash,
          }),
          REMEDIATION_TIMEOUT_MS,
        );
        inFlightRemediation.set(remediationCacheKey, requestPromise);
        void requestPromise.finally(() => {
          if (inFlightRemediation.get(remediationCacheKey) === requestPromise) {
            inFlightRemediation.delete(remediationCacheKey);
          }
        });
      }

      try {
        const response = await requestPromise;
        if (currentHistory.length === 0) {
          writeRemediationCache(planHash, response);
        }
        failedRemediationCache.delete(remediationCacheKey);
        if (cancelled) return;
        setOptions(response.options);
        setOptionsState('ready');
        setOptionsNote(null);
      } catch (error: any) {
        const isRateLimited = error?.status === 429;
        const message = isRateLimited
          ? 'Fix preview rate limit reached (HTTP 429). Wait about a minute and click Retry. The blueprint and its status above remain accurate.'
          : `Fix previews could not be measured${error?.status ? ` (HTTP ${error.status})` : ''}. The blueprint and its status above remain accurate.`;
        failedRemediationCache.set(remediationCacheKey, {
          until: Date.now() + (isRateLimited ? REMEDIATION_RATE_LIMIT_COOLDOWN_MS : REMEDIATION_ERROR_COOLDOWN_MS),
          message,
        });
        if (cancelled) return;
        setOptionsState('failed');
        setOptionsNote(message);
      }
    };

    void load();
    return () => {
      cancelled = true;
    };
  }, [planHash, hasRemediationRequest, remediationCacheKey, testOptions, testOptionsError, retryNonce]);

  const handleRetryRemediation = useCallback(() => {
    failedRemediationCache.delete(remediationCacheKey);
    setOptionsState('loading');
    setOptionsNote(null);
    setRetryNonce((n) => n + 1);
  }, [remediationCacheKey]);

  const { byIssueId, unmatchedOptions } = useMemo(
    () => matchRemediationOptions(aggregated.activeIssues, options),
    [aggregated.activeIssues, options],
  );

  const handleApplyOption = useCallback(
    (option: RemediationOption) => {
      if (isGenerating || option.available === false || !Object.keys(option.patch ?? {}).length) return;
      if (!option.effect) return;
      onApplyRemediation(option);
    },
    [isGenerating, onApplyRemediation],
  );

  const handleLocate = (target: ValidationHighlightTarget) => {
    onSelectValidationHighlight(target);
    if (overviewRef.current && typeof overviewRef.current.scrollIntoView === 'function') {
      overviewRef.current.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  };

  const renderOptionAction = (option: RemediationOption, compact = false) => {
    const isCurrent = Boolean(option.details?.current);
    const category = actionCategoryForOption(option);
    const needsConfirmation = category === 'user_confirmation';
    const isConfirmed = Boolean(confirmed[option.id]);
    const isConstraint = category === 'manual_review';
    const categoryBadge = option.cycle_detected
      ? { label: 'Cycle prevented', cls: 'bg-[var(--semantic-red)]/10 text-[var(--semantic-red-ink)] border border-[var(--semantic-red)]/30' }
      : option.blocked_by_history
        ? { label: 'Already tried · no progress', cls: 'bg-[var(--semantic-amber)]/12 text-[var(--semantic-amber-ink)] border border-[var(--semantic-amber)]/35' }
        : category === 'auto'
          ? { label: 'Automatically executable', cls: 'bg-[var(--accent-tint)] text-[var(--accent-ink)] border border-[var(--accent)]/25' }
          : category === 'user_confirmation'
            ? { label: 'Requires your confirmation', cls: 'bg-[var(--semantic-amber)]/12 text-[var(--semantic-amber-ink)] border border-[var(--semantic-amber)]/30' }
            : { label: 'Not auto-applicable', cls: 'bg-[var(--fill)] text-[var(--text-2)] border border-[var(--hairline)]' };

    return (
      <div
        data-testid="remediation-action-block"
        data-option={option.id}
        data-action-category={category}
        className={`${compact ? 'pt-1.5 border-t border-[var(--hairline)]' : 'mt-2 pt-2 border-t border-[var(--hairline)]'} space-y-1.5`}
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="min-w-0 text-[11px] text-[var(--text-2)] space-y-0.5">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="font-semibold text-[var(--text-1)]">{option.title}</span>
              <span className={`px-1.5 py-0.5 rounded-[4px] text-[9.5px] font-semibold ${categoryBadge.cls}`}>
                {categoryBadge.label}
              </span>
            </div>
            <p className="leading-snug">
              {isConstraint
                ? option.constraint_reason || 'Blocked by site or input constraint.'
                : option.error
                  ? `Preview unavailable: ${option.error}`
                  : effectLine(option)}
            </p>
            {option.success_criteria && !isConstraint && (
              <p className="text-[10px] text-[var(--text-3)]">
                Verification target: {option.success_criteria}
              </p>
            )}
          </div>
          {isConstraint ? (
            <span
              data-testid={`apply-unavailable-${option.id}`}
              className="shrink-0 rounded-[7px] border border-[var(--semantic-amber)]/35 bg-[var(--semantic-amber)]/10 px-2.5 py-1 text-[11px] font-semibold text-[var(--semantic-amber-ink)]"
            >
              Not available
            </span>
          ) : (
            <button
              type="button"
              data-testid={`apply-${option.id}`}
              onClick={() => handleApplyOption(option)}
              disabled={isGenerating || !option.effect || isCurrent || (needsConfirmation && !isConfirmed)}
              className="shrink-0 rounded-[7px] border border-[var(--accent)]/40 bg-[var(--accent)]/10 px-2.5 py-1 text-[11px] font-semibold text-[var(--accent-ink)] hover:bg-[var(--accent)]/20 disabled:cursor-not-allowed disabled:opacity-50 cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]/40"
            >
              {isCurrent
                ? 'Current layout'
                : isGenerating
                  ? 'Re-solving...'
                  : needsConfirmation
                    ? 'Confirm & re-run'
                    : 'Apply & re-run'}
            </button>
          )}
        </div>
        {!isConstraint && needsConfirmation && !isCurrent && (
          <label
            data-testid={`confirm-${option.id}`}
            className="flex items-start gap-1.5 rounded-[6px] border border-[var(--semantic-amber)]/30 bg-[var(--semantic-amber)]/8 px-2 py-1.5 text-[10.5px] text-[var(--semantic-amber-ink)] cursor-pointer"
          >
            <input
              type="checkbox"
              data-testid={`confirm-checkbox-${option.id}`}
              checked={isConfirmed}
              onChange={(e) => setConfirmed((prev) => ({ ...prev, [option.id]: e.target.checked }))}
              className="mt-0.5 shrink-0"
            />
            <span>{confirmationCopyForOption(option)}</span>
          </label>
        )}
      </div>
    );
  };

  const renderIssueCard = (issue: AggregatedIssue) => {
    const sev = SEVERITY_BADGE[issue.severity];
    const matchedOption = byIssueId[issue.canonicalId];
    const matchedCategory = matchedOption ? actionCategoryForOption(matchedOption) : null;
    const isCanAutoFix =
      matchedCategory === 'auto' && Boolean(matchedOption?.effect);
    const stateBadge = isCanAutoFix
      ? { label: 'Can auto-fix', cls: 'bg-[var(--accent-tint)] text-[var(--accent-ink)] border border-[var(--accent)]/25' }
      : matchedCategory === 'user_confirmation'
        ? { label: 'Needs confirmation', cls: 'bg-[var(--semantic-amber)]/12 text-[var(--semantic-amber-ink)] border border-[var(--semantic-amber)]/30' }
        : STATE_BADGE[issue.resolutionState];
    const isOpen = Boolean(expandedIssueIds[issue.canonicalId]);
    const locateTarget = issue.highlightTarget;

    return (
      <article
        key={issue.canonicalId}
        data-testid="aggregated-issue-card"
        data-root-cause={issue.rootCauseKey}
        data-severity={issue.severity}
        data-source-count={issue.sourceRecords.length}
        className="rounded-[10px] border border-[var(--hairline)] bg-[var(--surface)] p-3.5 space-y-2"
      >
        <div className="flex items-start justify-between gap-2.5 flex-wrap">
          <div className="min-w-0 space-y-0.5">
            <h3 className="text-[13.5px] font-semibold text-[var(--text-1)] leading-snug">
              {issue.title}
            </h3>
            <p className="text-[11.5px] text-[var(--text-3)]">
              Affected: <span className="text-[var(--text-2)] font-medium">{issue.affectedSummary}</span>
            </p>
          </div>
          <div className="flex items-center gap-1.5 shrink-0 flex-wrap">
            <span className={`px-2 py-0.5 rounded-[5px] text-[10.5px] font-semibold ${sev.cls}`}>
              {sev.label}
            </span>
            <span className={`px-2 py-0.5 rounded-[5px] text-[10.5px] font-medium ${stateBadge.cls}`}>
              {stateBadge.label}
            </span>
          </div>
        </div>

        <p className="text-[12.5px] text-[var(--text-2)] leading-relaxed">{issue.explanation}</p>

        <div className="rounded-[7px] bg-[var(--card-bg-subtle)] px-2.5 py-2 text-[12px] text-[var(--text-1)]">
          <span className="font-semibold">Recommended action: </span>
          <span className="text-[var(--text-2)]">{issue.recommendedAction}</span>
        </div>

        <div className="flex flex-wrap items-center gap-3 pt-0.5">
          {locateTarget && (
            <button
              type="button"
              data-testid={`locate-issue-${issue.rootCauseKey}`}
              onClick={() => handleLocate(locateTarget)}
              className="inline-flex items-center gap-1 text-[11.5px] font-medium text-[var(--accent-ink)] hover:underline cursor-pointer"
            >
              <Icon name="crosshair" size={12} />
              <span>Locate on plan</span>
            </button>
          )}
          <button
            type="button"
            aria-expanded={isOpen}
            data-testid={`issue-details-toggle-${issue.canonicalId}`}
            onClick={() =>
              setExpandedIssueIds((prev) => ({
                ...prev,
                [issue.canonicalId]: !prev[issue.canonicalId],
              }))
            }
            className="inline-flex items-center gap-1 text-[11.5px] font-medium text-[var(--text-2)] hover:text-[var(--text-1)] cursor-pointer"
          >
            <span>
              {isOpen ? 'Hide' : 'View'} technical measurements ({issue.sourceRecords.length})
            </span>
            <Icon
              name="chevron-down"
              size={12}
              className={`transition-transform ${isOpen ? 'rotate-180' : ''}`}
            />
          </button>
        </div>

        {isOpen && (
          <div className="rounded-[7px] border border-[var(--hairline)] bg-[var(--card-bg-subtle)] p-2.5 space-y-1.5 text-[11px]">
            {issue.whyItMatters && (
              <p className="text-[var(--text-2)]">
                <span className="font-semibold text-[var(--text-1)]">Why it matters: </span>
                {issue.whyItMatters}
              </p>
            )}
            <ul className="space-y-1 divide-y divide-[var(--hairline)]">
              {issue.sourceRecords.map((rec, idx) => (
                <li key={`${rec.source}-${rec.ruleId}-${idx}`} className="pt-1 first:pt-0 space-y-0.5">
                  <div className="flex flex-wrap items-center gap-1.5 font-mono text-[10px] text-[var(--text-3)]">
                    <span className="font-semibold text-[var(--text-1)]">{rec.ruleId}</span>
                    <span>·</span>
                    <span>{rec.source.replace(/_/g, ' ')}</span>
                    {rec.measuredValue && (
                      <>
                        <span>·</span>
                        <span className="text-[var(--text-2)]">Measured: {rec.measuredValue}</span>
                      </>
                    )}
                    {rec.expectedValue && (
                      <>
                        <span>·</span>
                        <span className="text-[var(--text-2)]">Required: {rec.expectedValue}</span>
                      </>
                    )}
                  </div>
                  <p className="text-[var(--text-2)] leading-snug break-words">{rec.rawMessage}</p>
                </li>
              ))}
            </ul>
          </div>
        )}

        {matchedOption && renderOptionAction(matchedOption, true)}
      </article>
    );
  };

  const designBriefText = floorPlan.design_brief || floorPlan.design_intent;

  return (
    <div className="space-y-5 pt-1" data-testid="blueprint-results-view">
      {/* ================================================================
          SECTION A — BLUEPRINT OVERVIEW (Primary hero & key facts)
          ================================================================ */}
      <section
        ref={overviewRef}
        data-testid="section-blueprint-overview"
        aria-label="Blueprint overview"
        className="space-y-3"
      >
        <div className="flex items-start justify-between gap-3 flex-wrap">
          <div className="min-w-0 space-y-0.5">
            <h2 className="text-[15px] font-semibold text-[var(--text-1)] tracking-tight">
              Blueprint Overview
            </h2>
            <p className="text-[12px] text-[var(--text-2)] leading-snug">
              {overview.verdictSubline}
            </p>
          </div>
          <span
            data-testid="plan-verdict"
            data-verdict-token={planVerdict}
            title={`Server verdict: ${planVerdict}`}
            className={`shrink-0 inline-flex items-center px-2.5 py-1 rounded-[6px] text-[11px] font-semibold tracking-wide ${VERDICT_STYLE[overview.verdictTone]}`}
          >
            {overview.verdictLabel}
          </span>
        </div>

        {/* Clean compact facts strip — only high-value architectural specs */}
        <dl className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-px bg-[var(--hairline)] border border-[var(--hairline)] rounded-[10px] overflow-hidden">
          {[
            ['Plot', overview.plotDimensions],
            ['Building', overview.buildingDimensions],
            ['Floors', overview.floorsLabel],
            ['Built-up area', overview.builtUpAreaLabel],
            ['Rooms', `${overview.roomCount}`],
            ['Configuration', overview.configurationLabel],
          ].map(([label, value]) => (
            <div key={label} className="bg-[var(--surface)] px-3 py-2 min-w-0">
              <dt className="text-[10px] uppercase tracking-wider text-[var(--text-3)]">{label}</dt>
              <dd className="text-[12.5px] font-semibold text-[var(--text-1)] tabular-nums truncate mt-0.5" title={value}>
                {value}
              </dd>
            </div>
          ))}
        </dl>

        {/* Stale-plan warning if project inputs changed after generation */}
        {isPlanStale && (
          <div
            role="status"
            data-testid="results-stale-warning"
            className="rounded-[8px] border border-[var(--semantic-amber)]/35 bg-[var(--semantic-amber)]/10 px-3 py-2 text-[12px] text-[var(--semantic-amber-ink)] flex items-center gap-2"
          >
            <Icon name="alert-triangle" size={14} className="shrink-0" />
            <span>Inputs changed since this blueprint was generated. Regenerate to refresh validation results.</span>
          </div>
        )}

        {/* Prominent notice when requested selection could not be drawn */}
        {selectionFallback && (
          <div
            data-testid="selection-fallback-notice"
            role="alert"
            className="rounded-[9px] bg-[var(--semantic-red)]/8 border border-[var(--semantic-red)]/30 px-3 py-2.5 text-[var(--semantic-red-ink)] space-y-1.5"
          >
            <div className="flex items-center gap-1.5 font-semibold text-[12px]">
              <Icon name="shield-alert" size={13} className="shrink-0" />
              <span>Requested selection not drawn</span>
            </div>
            <p className="text-[11.5px] leading-snug">
              {selectionFallback.reason
                ? `The selected programme could not be drawn (${selectionFallback.reason}). `
                : 'The selected programme could not be drawn. '}
              The plan shown below is the legal programme — not the layout you selected.
            </p>
            {selectionFallback.unplaced.length > 0 && (
              <div data-testid="selection-unplaced-ledger" className="flex flex-wrap items-center gap-1.5 pt-0.5">
                <span className="text-[11px] font-semibold">
                  Not drawn ({selectionFallback.unplaced.length}):
                </span>
                {selectionFallback.unplaced.map((rid) => (
                  <span
                    key={rid}
                    className="inline-flex items-center px-2 py-0.5 rounded-[4px] bg-[var(--semantic-red)]/12 border border-[var(--semantic-red)]/30 text-[11px] font-medium capitalize"
                  >
                    {rid.replace(/_/g, ' ')}
                  </span>
                ))}
              </div>
            )}
          </div>
        )}

        {/* Prominent Blueprint Viewer Hero */}
        <div>
          {viewerReady ? (
            <React.Suspense
              fallback={
                <Skeleton
                  className="h-[360px] w-full rounded-[16px]"
                  label="Rendering architectural blueprint"
                />
              }
            >
              {viewerElement}
            </React.Suspense>
          ) : (
            <Skeleton
              className="h-[360px] w-full rounded-[16px]"
              label="Rendering architectural blueprint"
            />
          )}
        </div>

        {/* Optional concise design intent line */}
        {designBriefText && (
          <p className="text-[12px] text-[var(--text-2)] leading-relaxed px-0.5">
            {designBriefText}
          </p>
        )}

        {/* Alternative layout schemes (only rendered when multiple exist) */}
        {schemeAlternatives.length > 0 && (
          <div className="space-y-1.5">
            <SchemePicker
              alternatives={schemeAlternatives}
              selectedSchemeId={schemeProfile}
              selectionStatus={schemeSelectionStatus}
              pendingProfile={pendingSchemeProfile}
              disclosure={schemeDisclosure}
              onSelect={onSelectScheme}
              disabled={isGenerating}
            />
            {schemeSelectionStatus === 'rejected_non_compliant' && schemeFailingLayers.length > 0 && (
              <p className="text-[11px] text-[var(--semantic-red-ink)]" data-testid="scheme-rejected-layers">
                Failing layers: {schemeFailingLayers.join(', ')}
              </p>
            )}
          </div>
        )}
      </section>

      {/* ================================================================
          SECTION B — DESIGN STATUS (Consolidated, plain-language summary)
          ================================================================ */}
      <section
        data-testid="section-design-status"
        aria-label="Design status"
        className="rounded-[12px] border border-[var(--hairline)] bg-[var(--card-bg-subtle)] p-4 space-y-3"
      >
        <div className="flex items-start justify-between gap-3 flex-wrap">
          <div className="min-w-0 space-y-0.5">
            <h2 className="text-[14px] font-semibold text-[var(--text-1)] tracking-tight">
              Design Status
            </h2>
            <p className={`text-[13px] font-medium ${TONE_TEXT[status.overallTone]}`}>
              {status.overallHeadline}
            </p>
            <p className="text-[12px] text-[var(--text-2)] leading-snug">
              {status.overallExplanation}
            </p>
          </div>
        </div>

        {/* Distinct status counters — no misleading combined score */}
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
          <div className="rounded-[8px] border border-[var(--hairline)] bg-[var(--surface)] px-3 py-2">
            <span className="block text-[10.5px] text-[var(--text-3)]">Mandatory requirements</span>
            <span className={`text-[14px] font-semibold tabular-nums ${status.mandatory.unmetCount > 0 ? 'text-[var(--semantic-red-ink)]' : 'text-[var(--semantic-green-ink)]'}`}>
              {status.mandatory.unmetCount > 0
                ? `${status.mandatory.unmetCount} unmet`
                : status.mandatory.hasConstraintReport
                  ? `${status.mandatory.satisfiedCount}/${status.mandatory.totalChecked} met`
                  : 'All met'}
            </span>
          </div>
          <div className="rounded-[8px] border border-[var(--hairline)] bg-[var(--surface)] px-3 py-2">
            <span className="block text-[10.5px] text-[var(--text-3)]">Critical design issues</span>
            <span className={`text-[14px] font-semibold tabular-nums ${status.criticalCount > 0 ? 'text-[var(--semantic-red-ink)]' : 'text-[var(--semantic-green-ink)]'}`}>
              {status.criticalCount}
            </span>
          </div>
          <div className="rounded-[8px] border border-[var(--hairline)] bg-[var(--surface)] px-3 py-2">
            <span className="block text-[10.5px] text-[var(--text-3)]">Issues requiring attention</span>
            <span className={`text-[14px] font-semibold tabular-nums ${status.actionableCount > 0 ? 'text-[var(--text-1)]' : 'text-[var(--semantic-green-ink)]'}`}>
              {status.actionableCount}
            </span>
          </div>
          <div className="rounded-[8px] border border-[var(--hairline)] bg-[var(--surface)] px-3 py-2">
            <span className="block text-[10.5px] text-[var(--text-3)]">Automatically resolved</span>
            <span className="text-[14px] font-semibold tabular-nums text-[var(--semantic-green-ink)]">
              {status.autoResolvedCount}
            </span>
          </div>
        </div>

        {/* Separated assessment dimensions (never merged into one score) */}
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-2 pt-0.5">
          {status.dimensions.map((dim) => (
            <div
              key={dim.id}
              data-testid={`status-dim-${dim.id}`}
              className="rounded-[8px] bg-[var(--surface)]/70 border border-[var(--hairline)] px-2.5 py-2 space-y-0.5"
              title={dim.note}
            >
              <div className="flex items-center gap-1.5 text-[10.5px] text-[var(--text-3)]">
                <span className={`w-1.5 h-1.5 rounded-full shrink-0 ${TONE_DOT[dim.tone]}`} />
                <span className="truncate">{dim.label}</span>
              </div>
              <div className={`text-[12px] font-semibold ${TONE_TEXT[dim.tone]}`}>{dim.value}</div>
              <div className="text-[10px] text-[var(--text-3)] leading-tight">{dim.note}</div>
            </div>
          ))}
        </div>

        {/* Compact unmet requirements ledger when mandatory rooms could not be placed */}
        {floorPlan.unmet_requirements && floorPlan.unmet_requirements.length > 0 && (
          <div
            data-testid="unmet-ledger"
            className="rounded-[8px] border border-[var(--semantic-red)]/30 bg-[var(--semantic-red)]/6 px-3 py-2 space-y-1 text-[var(--semantic-red-ink)]"
          >
            <div className="text-[11.5px] font-semibold">
              Required rooms not placed ({floorPlan.unmet_requirements.length})
            </div>
            <ul className="text-[11.5px] space-y-0.5 pl-4 list-disc opacity-95">
              {floorPlan.unmet_requirements.map((u, idx) => (
                <li
                  key={`${u.room_id}-${idx}`}
                  data-testid={`unmet-room-${u.room_id}`}
                  data-reason={u.reason}
                  className="leading-snug"
                >
                  <span className="capitalize font-semibold mr-1">{u.room_id.replace(/_/g, ' ')}:</span>
                  {u.reason}
                </li>
              ))}
            </ul>
          </div>
        )}

        {/* Optional concise toggle showing what BuildWise already repaired */}
        {aggregated.autoResolvedIssues.length > 0 && (
          <div className="pt-1 border-t border-[var(--hairline)]">
            <button
              type="button"
              data-testid="status-auto-resolved-toggle"
              aria-expanded={showAutoFixedPreview}
              onClick={() => setShowAutoFixedPreview((v) => !v)}
              className="inline-flex items-center gap-1.5 text-[11.5px] font-medium text-[var(--semantic-green-ink)] hover:underline cursor-pointer"
            >
              <Icon name="check-circle" size={13} />
              <span>
                {showAutoFixedPreview ? 'Hide' : 'View'} {aggregated.autoResolvedIssues.length} issue group
                {aggregated.autoResolvedIssues.length === 1 ? '' : 's'} BuildWise fixed automatically
              </span>
            </button>
            {showAutoFixedPreview && (
              <ul className="mt-2 space-y-1 pl-5 list-disc text-[12px] text-[var(--text-2)]">
                {aggregated.autoResolvedIssues.map((item) => (
                  <li key={item.canonicalId}>
                    <span className="font-medium text-[var(--text-1)]">{item.title}</span> — {item.affectedSummary}
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </section>

      {/* ================================================================
          SECTION C — FIX & IMPROVE (Single root-cause-grouped action list)
          ================================================================ */}
      <section
        data-testid="section-fix-improve"
        aria-label="Fix and improve"
        className="rounded-[12px] border border-[var(--hairline)] bg-[var(--card-bg-subtle)] p-4 space-y-3"
      >
        <div className="flex items-start justify-between gap-2 flex-wrap">
          <div className="space-y-0.5">
            <h2 className="text-[14px] font-semibold text-[var(--text-1)] tracking-tight">
              Fix &amp; Improve
            </h2>
            <p className="text-[12px] text-[var(--text-3)]">
              {aggregated.activeIssues.length > 0
                ? `${aggregated.activeIssues.length} grouped root cause${aggregated.activeIssues.length === 1 ? '' : 's'}${aggregated.deduplicatedCount > 0 ? ` consolidated from ${aggregated.sourceTotal} checks` : ''}, prioritized by impact.`
                : 'No unresolved issues require action on this layout.'}
            </p>
          </div>
          {optionsState === 'loading' && (
            <span className="text-[11px] text-[var(--text-3)]">Checking automatic fix previews...</span>
          )}
        </div>

        {/* Verified outcome of the most recent remediation attempt */}
        {(() => {
          const activeReceipt = testLastReceipt ?? lastReceipt;
          if (!activeReceipt) return null;
          const outcomeKey: RemediationOutcome = activeReceipt.outcome ?? (activeReceipt.applied ? 'unresolved' : 'failed');
          const badge = OUTCOME_BADGE[outcomeKey];
          const compRows = activeReceipt.comparison_rows ?? [];
          const hasNew = (activeReceipt.new_issues?.length ?? 0) > 0;
          const hasResolved = (activeReceipt.resolved_issues?.length ?? 0) > 0;
          const hasPartial = (activeReceipt.partially_resolved_issues?.length ?? 0) > 0;
          const hasUnresolved = (activeReceipt.unresolved_issues?.length ?? 0) > 0;
          const hasSuperseded = (activeReceipt.superseded_issues?.length ?? 0) > 0;
          const lifecycle = activeReceipt.applied
            ? `Proposed → Validated → Applied → Regenerated → Revalidated → ${badge.label}`
            : `Proposed → Validated → ${badge.label}`;
          return (
            <div
              data-testid="remediation-outcome-card"
              data-outcome={outcomeKey}
              className="rounded-[10px] border border-[var(--hairline)] bg-[var(--surface)] p-3.5 space-y-2.5"
            >
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div className="min-w-0 space-y-0.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-[12.5px] font-semibold text-[var(--text-1)]">
                      Last action: {activeReceipt.strategy_id.replace(/_/g, ' ')}
                    </span>
                    <span className={`px-2 py-0.5 rounded-[5px] text-[10.5px] font-semibold ${badge.cls}`}>
                      {badge.label}
                    </span>
                    {activeReceipt.cycle_detected && (
                      <span className="px-2 py-0.5 rounded-[5px] text-[10px] font-semibold bg-[var(--semantic-red)]/10 text-[var(--semantic-red-ink)] border border-[var(--semantic-red)]/30">
                        Cycle detected
                      </span>
                    )}
                  </div>
                  <p className="text-[10.5px] font-mono text-[var(--text-3)]">{lifecycle}</p>
                </div>
                {canRestorePrevious && onRestorePrevious && activeReceipt.applied && (
                  <button
                    type="button"
                    data-testid="restore-previous-blueprint"
                    onClick={onRestorePrevious}
                    disabled={isGenerating}
                    className="shrink-0 rounded-[7px] border border-[var(--hairline)] bg-[var(--card-bg-subtle)] px-2.5 py-1 text-[11px] font-medium text-[var(--text-1)] hover:bg-[var(--fill)] cursor-pointer disabled:opacity-50"
                  >
                    Restore previous blueprint
                  </button>
                )}
              </div>

              {(activeReceipt.outcome_explanation || activeReceipt.ineffective_reason || activeReceipt.error) && (
                <p className="text-[12px] text-[var(--text-2)] leading-snug">
                  {activeReceipt.ineffective_reason || activeReceipt.outcome_explanation || activeReceipt.error}
                </p>
              )}

              {compRows.length > 0 && (
                <div className="overflow-x-auto rounded-[7px] border border-[var(--hairline)]">
                  <table className="w-full text-left text-[11px] border-collapse" data-testid="remediation-comparison-table">
                    <thead className="bg-[var(--card-bg-subtle)] text-[var(--text-3)] uppercase tracking-wider text-[9.5px]">
                      <tr>
                        <th className="px-2.5 py-1.5 font-semibold">Measurement</th>
                        <th className="px-2.5 py-1.5 font-semibold text-right">Before</th>
                        <th className="px-2.5 py-1.5 font-semibold text-right">After</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[var(--hairline)]">
                      {compRows.map((row) => (
                        <tr key={row.label}>
                          <td className="px-2.5 py-1.5 text-[var(--text-2)]">{row.label}</td>
                          <td className="px-2.5 py-1.5 font-mono tabular-nums text-right text-[var(--text-2)]">{row.before}</td>
                          <td
                            className={`px-2.5 py-1.5 font-mono tabular-nums text-right font-semibold ${
                              row.improved === true
                                ? 'text-[var(--semantic-green-ink)]'
                                : row.improved === false
                                  ? 'text-[var(--semantic-red-ink)]'
                                  : 'text-[var(--text-1)]'
                            }`}
                          >
                            {row.after}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}

              {(hasResolved || hasPartial || hasUnresolved || hasNew || hasSuperseded) && (
                <div className="flex flex-wrap gap-2 text-[11px]">
                  {hasResolved && (
                    <span className="px-2 py-0.5 rounded-[5px] bg-[var(--semantic-green)]/10 text-[var(--semantic-green-ink)]">
                      {activeReceipt.resolved_issues!.length} resolved
                    </span>
                  )}
                  {hasPartial && (
                    <span className="px-2 py-0.5 rounded-[5px] bg-[var(--accent-tint)] text-[var(--accent-ink)]">
                      {activeReceipt.partially_resolved_issues!.length} improved
                    </span>
                  )}
                  {hasUnresolved && (
                    <span className="px-2 py-0.5 rounded-[5px] bg-[var(--semantic-amber)]/12 text-[var(--semantic-amber-ink)]">
                      {activeReceipt.unresolved_issues!.length} still unresolved
                    </span>
                  )}
                  {hasNew && (
                    <span className="px-2 py-0.5 rounded-[5px] bg-[var(--semantic-red)]/10 text-[var(--semantic-red-ink)]">
                      {activeReceipt.new_issues!.length} new issue{activeReceipt.new_issues!.length === 1 ? '' : 's'}
                    </span>
                  )}
                  {hasSuperseded && (
                    <span className="px-2 py-0.5 rounded-[5px] bg-[var(--fill)] text-[var(--text-2)]">
                      {activeReceipt.superseded_issues!.length} superseded
                    </span>
                  )}
                </div>
              )}
            </div>
          );
        })()}

        {aggregated.activeIssues.length === 0 ? (
          <div
            data-testid="fix-improve-empty"
            className="rounded-[9px] border border-[var(--semantic-green)]/25 bg-[var(--semantic-green)]/6 px-3.5 py-3 flex items-center gap-2.5 text-[12.5px] text-[var(--semantic-green-ink)]"
          >
            <Icon name="check-circle" size={16} className="shrink-0" />
            <span>No issues require attention. Open Technical Details below if you want to inspect measurements or validation evidence.</span>
          </div>
        ) : (
          <div className="space-y-2.5">
            {aggregated.activeIssues.map(renderIssueCard)}
          </div>
        )}

        {/* Loading or error state for remediation preview API (never hides issues) */}
        {optionsState === 'loading' && (
          <div data-testid="remediation-skeleton" aria-busy="true" className="space-y-1.5">
            <Skeleton className="h-10 rounded-[8px]" label="Measuring engine fix previews" />
          </div>
        )}
        {optionsState === 'failed' && optionsNote && (
          <div
            data-testid="remediation-unavailable"
            role="status"
            className="rounded-[8px] border border-[var(--hairline)] bg-[var(--surface)] px-3 py-2 text-[11.5px] text-[var(--text-3)] flex flex-wrap items-center justify-between gap-2"
          >
            <span>{optionsNote}</span>
            {hasRemediationRequest && testOptionsError === null && (
              <button
                type="button"
                data-testid="remediation-retry"
                onClick={handleRetryRemediation}
                className="shrink-0 rounded-[6px] border border-[var(--hairline)] bg-[var(--card-bg-subtle)] px-2.5 py-1 text-[11px] font-medium text-[var(--text-1)] hover:bg-[var(--fill)] cursor-pointer"
              >
                Retry
              </button>
            )}
          </div>
        )}

        {/* Any real backend remediation options not tied to a single card above */}
        {optionsState === 'ready' && unmatchedOptions.length > 0 && (
          <div className="pt-2 border-t border-[var(--hairline)] space-y-2" data-testid="additional-fix-options">
            <h3 className="text-[12px] font-semibold text-[var(--text-1)]">
              Additional layout options
            </h3>
            <div className="space-y-2">
              {unmatchedOptions.map((option) => (
                <div
                  key={option.id}
                  data-testid="remediation-card"
                  data-option={option.id}
                  className="rounded-[9px] border border-[var(--hairline)] bg-[var(--surface)] px-3 py-2"
                >
                  <p className="text-[12px] font-semibold text-[var(--text-1)]">{option.title}</p>
                  <p className="text-[11.5px] text-[var(--text-2)]">{option.description}</p>
                  {renderOptionAction(option, true)}
                </div>
              ))}
            </div>
          </div>
        )}

        <p className="text-[10.5px] text-[var(--text-3)] leading-snug">
          Applying an action re-runs the BuildWise engine with that validated change. The new certificate determines whether the plan passes.
        </p>
      </section>

      {/* ================================================================
          SECTION D — TECHNICAL DETAILS (Collapsed by default, 9 sections)
          ================================================================ */}
      <TechnicalDetailsSection
        floorPlan={floorPlan}
        warningReport={warningReport}
        relaxations={relaxations}
        aggregated={aggregated}
        planVerdict={planVerdict}
        activeValidationReport={activeValidationReport}
        activeValidationError={activeValidationError}
        activeValidationHighlight={activeValidationHighlight}
        isRevalidating={isRevalidating}
        onSelectFinding={onSelectValidationHighlight}
        onRevalidate={onRevalidate}
        showValidationGatePanel={showValidationGatePanel}
        activeTypology={activeTypology}
        activeAreaSqft={activeAreaSqft}
        activeFloors={activeFloors}
        aiProvider={aiProvider}
        aiModel={aiModel}
        remediationRequest={remediationRequest}
        planKey={planKey}
        defaultExpanded={testTechnicalOpen}
        defaultOpenSubsection={testOpenSubsection}
      />
    </div>
  );
};
