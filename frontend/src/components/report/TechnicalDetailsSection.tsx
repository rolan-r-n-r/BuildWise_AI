import React, { useMemo, useState } from 'react';
import { Icon } from '../Icon';
import { CertificatePanel } from './CertificatePanel';
import { DesignValidationPanel } from './DesignValidationPanel';
import { WarningReportView } from './WarningReportView';
import { BlueprintAIInsightsPanel } from './BlueprintAIInsightsPanel';
import {
  collectRoomSchedule,
  type IssueAggregationResult,
} from '../../services/issueAggregation';
import type { ValidationHighlightTarget } from '../../services/designValidation';
import { planVerdictBadge } from '../../services/planWarnings';
import type {
  DesignValidationReport,
  FloorPlanRequest,
  FloorPlanResponse,
  ValidationConfigOverrides,
} from '../../services/types';
import type { RelaxationInput, WarningReport } from '../../services/warningReport';

interface TechnicalDetailsSectionProps {
  floorPlan: FloorPlanResponse;
  warningReport: WarningReport;
  relaxations: readonly RelaxationInput[];
  aggregated: IssueAggregationResult;
  planVerdict: 'CERTIFIED' | 'ADVISORY' | 'NOT-CERTIFIED-FAIL-STAMP';
  activeValidationReport: DesignValidationReport | null;
  activeValidationError: string | null;
  activeValidationHighlight: ValidationHighlightTarget | null;
  isRevalidating: boolean;
  onSelectFinding: (target: ValidationHighlightTarget | null) => void;
  onRevalidate: (overrides?: ValidationConfigOverrides) => void;
  showValidationGatePanel: boolean;
  activeTypology: string;
  activeAreaSqft: number | undefined;
  activeFloors: number;
  aiProvider?: string;
  aiModel?: string;
  remediationRequest?: Partial<FloorPlanRequest> | null;
  planKey: string | null;
  /** Default collapsed in production; test seam may open specific views. */
  defaultExpanded?: boolean;
  defaultOpenSubsection?: SubsectionId | null;
}

export type SubsectionId =
  | 'certificate'
  | 'validation'
  | 'geometry'
  | 'dimensions'
  | 'deviations'
  | 'operations'
  | 'optimization'
  | 'metrics'
  | 'evidence';

const SUBSECTION_META: Array<{ id: SubsectionId; label: string; summary: string }> = [
  { id: 'certificate', label: '1. Mathematical Validity Certificate', summary: 'Invariant checks, ID, and certified rule set' },
  { id: 'validation', label: '2. Detailed Building-Code Validation', summary: 'Full rule-by-rule engine checks and L1–L16 gate' },
  { id: 'geometry', label: '3. Geometric Diagnostics', summary: 'Layout geometry, overlap checks, and multi-storey cores' },
  { id: 'dimensions', label: '4. Room Dimension Details', summary: 'Per-floor room schedule, aspect ratios, and area basis' },
  { id: 'deviations', label: '5. Listed Deviations', summary: 'Accepted relaxations and truth-grouped deviations' },
  { id: 'operations', label: '6. Automatic Design Adjustments', summary: 'Auto-repaired issues and internal engine operations' },
  { id: 'optimization', label: '7. Optimization Attempts', summary: 'Strategy ladder steps and measured candidate outcomes' },
  { id: 'metrics', label: '8. Advanced Quality Metrics', summary: '13-dimension scorecard, Vastu, coverage, and timing' },
  { id: 'evidence', label: '9. Validation Evidence', summary: 'Verbatim solver log, critic notes, placement rules, and AI advisory' },
];

export const TechnicalDetailsSection: React.FC<TechnicalDetailsSectionProps> = ({
  floorPlan,
  warningReport,
  relaxations,
  aggregated,
  planVerdict,
  activeValidationReport,
  activeValidationError,
  activeValidationHighlight,
  isRevalidating,
  onSelectFinding,
  onRevalidate,
  showValidationGatePanel,
  activeTypology,
  activeAreaSqft,
  activeFloors,
  aiProvider,
  aiModel,
  remediationRequest,
  planKey,
  defaultExpanded = false,
  defaultOpenSubsection = null,
}) => {
  const [expanded, setExpanded] = useState(defaultExpanded);
  const [openSubs, setOpenSubs] = useState<Partial<Record<SubsectionId, boolean>>>(() =>
    defaultOpenSubsection ? { [defaultOpenSubsection]: true } : {},
  );

  const toggleSub = (id: SubsectionId) => {
    setOpenSubs((prev) => ({ ...prev, [id]: !prev[id] }));
  };

  const roomSchedule = useMemo(() => collectRoomSchedule(floorPlan), [floorPlan]);
  const cert = floorPlan.mathematical_certificate || floorPlan.multi_storey?.mathematical_certificate;
  const gateReport =
    floorPlan.qa?.validation_gate ||
    floorPlan.mathematical_certificate?.details?.validation_gate ||
    floorPlan.multi_storey?.validation_gate;
  const gateStatus = floorPlan.qa?.validation_gate_status || gateReport?.overall_status;
  const gateWarnCount = Array.isArray(gateReport?.layers)
    ? gateReport.layers.filter((l: any) => l.status === 'WARN').length
    : 0;
  const gateFailCount = Array.isArray(gateReport?.layers)
    ? gateReport.layers.filter((l: any) => l.status === 'FAIL').length
    : 0;

  const placementLogicList = useMemo(() => {
    const out: Array<{ room?: string; text: string }> = [];
    if (Array.isArray(floorPlan.placement_logic)) {
      floorPlan.placement_logic.forEach((item: any) => out.push({ text: String(item) }));
    } else if (floorPlan.placement_logic && typeof floorPlan.placement_logic === 'object') {
      Object.entries(floorPlan.placement_logic).forEach(([room, text]) => {
        out.push({ room, text: String(text) });
      });
    }
    return out;
  }, [floorPlan.placement_logic]);

  const geomIntegrity = floorPlan.geometry_integrity as Record<string, any> | null | undefined;
  const strategyChain = floorPlan.multi_storey?.strategy_chain ?? [];
  const autoResolved = floorPlan.resolution_report?.auto_resolved_items ?? [];
  const scorecard = floorPlan.quality_scorecard;

  const badgeCount = (id: SubsectionId): string | null => {
    switch (id) {
      case 'certificate':
        return cert ? (cert.is_valid ? 'PASS' : `${cert.failures?.length ?? 0} failed`) : 'Not present';
      case 'validation':
        return activeValidationReport ? `${activeValidationReport.summary.total_checks} checks` : null;
      case 'dimensions':
        return roomSchedule.length > 0 ? `${roomSchedule.length} spaces` : null;
      case 'deviations':
        return `${warningReport.truth.counts.listedDeviations}`;
      case 'operations':
        return `${autoResolved.length + warningReport.tiers.T4.messages}`;
      case 'optimization':
        return strategyChain.length > 0 ? `${strategyChain.length} steps` : null;
      case 'evidence':
        return `${warningReport.totalMessages} log lines`;
      default:
        return null;
    }
  };

  return (
    <section
      data-testid="section-technical-details"
      aria-label="Technical details"
      className="rounded-[12px] border border-[var(--hairline)] bg-[var(--card-bg-subtle)] overflow-hidden"
    >
      <button
        type="button"
        data-testid="technical-details-toggle"
        aria-expanded={expanded}
        onClick={() => setExpanded((v) => !v)}
        className="w-full px-4 py-3 flex items-center justify-between gap-3 text-left hover:bg-[var(--fill)]/40 transition-colors cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-[var(--accent)]/40"
      >
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <Icon name="sliders" size={14} className="text-[var(--text-2)] shrink-0" />
            <h2 className="text-[13px] font-semibold text-[var(--text-1)]">
              Technical Details
            </h2>
            <span className="text-[11px] text-[var(--text-3)]">
              {aggregated.sourceTotal} raw record{aggregated.sourceTotal === 1 ? '' : 's'} preserved
            </span>
          </div>
          <p className="text-[11.5px] text-[var(--text-3)] mt-0.5">
            Certificate invariants, building-code validation, geometry diagnostics, room schedules, engine logs, and AI advisory.
          </p>
        </div>
        <span className="shrink-0 inline-flex items-center gap-1 text-[11px] font-medium text-[var(--text-2)]">
          <span>{expanded ? 'Hide' : 'Expand'}</span>
          <Icon
            name="chevron-down"
            size={14}
            className={`transition-transform ${expanded ? 'rotate-180' : ''}`}
          />
        </span>
      </button>

      {expanded && (
        <div
          data-testid="technical-details-body"
          className="border-t border-[var(--hairline)] divide-y divide-[var(--hairline)]"
        >
          {SUBSECTION_META.map((sub) => {
            const isOpen = Boolean(openSubs[sub.id]);
            const countText = badgeCount(sub.id);
            return (
              <div key={sub.id} data-testid={`tech-sub-${sub.id}`}>
                <button
                  type="button"
                  aria-expanded={isOpen}
                  onClick={() => toggleSub(sub.id)}
                  className="w-full px-4 py-2.5 flex items-center justify-between gap-2 text-left hover:bg-[var(--fill)]/30 transition-colors cursor-pointer"
                >
                  <div className="min-w-0">
                    <span className="text-[12.5px] font-semibold text-[var(--text-1)]">{sub.label}</span>
                    <span className="block text-[11px] text-[var(--text-3)]">{sub.summary}</span>
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    {countText && (
                      <span className="px-2 py-0.5 rounded-[5px] bg-[var(--fill)] text-[10.5px] font-mono text-[var(--text-2)]">
                        {countText}
                      </span>
                    )}
                    <Icon
                      name="chevron-down"
                      size={13}
                      className={`text-[var(--text-3)] transition-transform ${isOpen ? 'rotate-180' : ''}`}
                    />
                  </div>
                </button>

                {isOpen && (
                  <div className="px-4 pb-3.5 pt-1 space-y-2.5 text-[12px]">
                    {/* 1. Mathematical Validity Certificate */}
                    {sub.id === 'certificate' && (() => {
                      if (!cert) {
                        return (
                          <p className="text-[11.5px] text-[var(--text-3)]">
                            No mathematical validity certificate was attached to this layout.
                          </p>
                        );
                      }
                      const certId = cert.certificate_id || 'CERT-MATH-VALID-2026';
                      const certChecks = [
                        { name: 'Non-Overlap & Containment', pass: cert.non_overlap && cert.containment, ref: 'REL-01 / CONT-01' },
                        { name: 'Zero Forbidden Wall Pairs', pass: cert.zero_forbidden_violations, ref: 'REL-02 / FORBIDDEN' },
                        { name: 'BFS Circulation Reachability', pass: cert.connectivity_bfs, ref: 'CIRC-01 / BFS-GRAPH' },
                        { name: 'Dimension Chains Sum (<=1mm)', pass: cert.chain_sums_match, ref: 'DIM-01 / NBC-TOLERANCE' },
                        { name: 'NBC Egress Travel Distance', pass: cert.egress_distances_satisfied, ref: 'NBC-03 / EGRESS-30M' },
                        { name: 'Vertical Stack Alignment', pass: cert.vertical_stack_valid, ref: 'VERT-01..05 / CORE-STACK' },
                        { name: 'NBC Room Minimums', pass: cert.min_dimensions_satisfied, ref: 'NBC-01 / ROOM-MIN' },
                        { name: 'Aspect Ratio Limits', pass: cert.aspect_ratios_satisfied, ref: 'NBC-02 / ASPECT' },
                        { name: 'NBC Sanitation Count', pass: cert.sanitation_wc_count_satisfied, ref: 'SAN-01 / NBC-TABLE-12' },
                      ];
                      const certFailures: string[] = Array.isArray(cert.failures) ? cert.failures : [];
                      const certifiedRules: string[] = cert.certified_rules || [];
                      const verdictBadge = planVerdictBadge(planVerdict);
                      const badgeCls =
                        verdictBadge.tone === 'red'
                          ? 'bg-[var(--semantic-red)] text-white'
                          : verdictBadge.tone === 'amber'
                            ? 'bg-[var(--semantic-amber)] text-white'
                            : 'bg-[var(--semantic-green)] text-white';

                      return (
                        <div className="space-y-2.5">
                          <div className="flex items-center justify-between gap-2 flex-wrap">
                            <span className="font-mono text-[10.5px] px-1.5 py-0.5 rounded-[4px] bg-[var(--fill)] text-[var(--text-2)]">
                              {certId}
                            </span>
                            <span
                              className={`px-2 py-0.5 rounded-[4px] text-[10px] font-bold uppercase tracking-wider ${badgeCls}`}
                              data-testid="certificate-verdict"
                            >
                              {verdictBadge.text}
                            </span>
                          </div>
                          <div className="grid grid-cols-1 sm:grid-cols-2 gap-1.5">
                            {certChecks.map((chk) => (
                              <div
                                key={chk.ref}
                                className="p-1.5 px-2 rounded-[6px] bg-[var(--surface)] border border-[var(--hairline)] flex items-center justify-between text-[11px]"
                              >
                                <span className="font-medium text-[var(--text-1)] truncate mr-1.5">{chk.name}</span>
                                <div className="flex items-center gap-1 shrink-0 font-mono text-[10px]">
                                  <span className="text-[var(--text-3)]">{chk.ref}</span>
                                  <span className={`font-bold px-1.5 py-0.5 rounded-[3px] ${
                                    chk.pass === true
                                      ? 'bg-[var(--semantic-green)]/12 text-[var(--semantic-green-ink)]'
                                      : chk.pass === false
                                        ? 'bg-[var(--semantic-red)]/12 text-[var(--semantic-red-ink)]'
                                        : 'bg-[var(--fill)] text-[var(--text-3)]'
                                  }`}>
                                    {chk.pass === true ? 'PASS' : chk.pass === false ? 'FAIL' : 'NOT RUN'}
                                  </span>
                                </div>
                              </div>
                            ))}
                          </div>
                          {(!cert.is_valid || certFailures.length > 0) && (
                            <div
                              data-testid="certificate-failures"
                              className="p-2.5 rounded-[8px] bg-[var(--semantic-red)]/8 border border-[var(--semantic-red)]/30 text-[11px] text-[var(--semantic-red-ink)] space-y-1"
                            >
                              <div className="font-semibold">Non-compliance reasons ({certFailures.length})</div>
                              {certFailures.length > 0 ? (
                                <ul className="space-y-0.5 pl-4 list-disc">
                                  {certFailures.map((f, idx) => (
                                    <li key={idx} className="leading-snug">{f}</li>
                                  ))}
                                </ul>
                              ) : (
                                <p>The certificate was withheld without a stated invariant — treat this plan as unverified.</p>
                              )}
                            </div>
                          )}
                          {certifiedRules.length > 0 && (
                            <div className="text-[11px] text-[var(--text-2)] flex items-baseline gap-1.5 flex-wrap">
                              <span className="font-semibold text-[var(--text-1)]">Certified Rule IDs:</span>
                              <span className="font-mono text-[10px] text-[var(--text-3)]">{certifiedRules.join(', ')}</span>
                            </div>
                          )}
                        </div>
                      );
                    })()}

                    {/* 2. Detailed Building-Code Validation */}
                    {sub.id === 'validation' && (
                      <div className="space-y-3">
                        {showValidationGatePanel && gateReport && Array.isArray(gateReport.layers) && gateReport.layers.length > 0 && (
                          <CertificatePanel
                            qa={{ ...(floorPlan.qa || {}), validation_gate: gateReport } as any}
                            relaxationsCount={relaxations.length}
                            planVerdict={planVerdict}
                          />
                        )}
                        <DesignValidationPanel
                          key={`${planKey ?? 'empty'}-${floorPlan.certification_binding?.geometry_hash ?? ''}`}
                          report={activeValidationReport}
                          resolutionReport={floorPlan.resolution_report ?? null}
                          qualityScorecard={floorPlan.quality_scorecard ?? null}
                          geometryHash={floorPlan.certification_binding?.geometry_hash ?? null}
                          isRevalidating={isRevalidating}
                          validationError={activeValidationError}
                          activeFindingId={activeValidationHighlight?.findingId ?? null}
                          onSelectFinding={onSelectFinding}
                          onRevalidate={onRevalidate}
                        />
                      </div>
                    )}

                    {/* 3. Geometric Diagnostics */}
                    {sub.id === 'geometry' && (
                      <div className="space-y-2.5">
                        {floorPlan.multi_storey && (
                          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-[11px]">
                            <div className="p-2 rounded-[6px] bg-[var(--surface)] border border-[var(--hairline)]">
                              <span className="block text-[10px] text-[var(--text-3)]">Anchor cores</span>
                              <span className="font-semibold font-mono text-[var(--text-1)]">
                                {floorPlan.multi_storey.vertical_cores.length} locked
                              </span>
                            </div>
                            <div className="p-2 rounded-[6px] bg-[var(--surface)] border border-[var(--hairline)]">
                              <span className="block text-[10px] text-[var(--text-3)]">Wet stacks</span>
                              <span className="font-semibold font-mono text-[var(--text-1)]">
                                {floorPlan.multi_storey.duct_shafts.length} MEP shafts
                              </span>
                            </div>
                            <div className="p-2 rounded-[6px] bg-[var(--surface)] border border-[var(--hairline)]">
                              <span className="block text-[10px] text-[var(--text-3)]">Storeys</span>
                              <span className="font-semibold font-mono text-[var(--text-1)]">
                                {floorPlan.multi_storey.total_storeys}
                              </span>
                            </div>
                            <div className="p-2 rounded-[6px] bg-[var(--surface)] border border-[var(--hairline)]">
                              <span className="block text-[10px] text-[var(--text-3)]">Geometry hash</span>
                              <span className="font-semibold font-mono text-[var(--text-1)] truncate block">
                                {floorPlan.certification_binding?.geometry_hash?.slice(0, 12) || '—'}
                              </span>
                            </div>
                          </div>
                        )}
                        {geomIntegrity ? (
                          <pre className="p-2.5 rounded-[6px] bg-[var(--surface)] border border-[var(--hairline)] text-[10.5px] font-mono text-[var(--text-2)] overflow-x-auto whitespace-pre-wrap break-words max-h-60">
                            {JSON.stringify(geomIntegrity, null, 2)}
                          </pre>
                        ) : (
                          <p className="text-[11.5px] text-[var(--text-3)]">
                            Detailed geometry integrity metadata was not emitted for this plan.
                          </p>
                        )}
                      </div>
                    )}

                    {/* 4. Room Dimension Details */}
                    {sub.id === 'dimensions' && (
                      roomSchedule.length === 0 ? (
                        <p className="text-[11.5px] text-[var(--text-3)]">No room schedule available.</p>
                      ) : (
                        <div className="overflow-x-auto rounded-[6px] border border-[var(--hairline)]">
                          <table className="w-full text-left text-[11px] border-collapse">
                            <thead className="bg-[var(--surface)] text-[var(--text-3)] uppercase tracking-wider text-[10px]">
                              <tr>
                                <th className="px-2.5 py-2 font-semibold">Room</th>
                                <th className="px-2.5 py-2 font-semibold">Floor</th>
                                <th className="px-2.5 py-2 font-semibold">Width × Depth</th>
                                <th className="px-2.5 py-2 font-semibold">Area</th>
                                <th className="px-2.5 py-2 font-semibold">Aspect</th>
                                <th className="px-2.5 py-2 font-semibold">Basis</th>
                                <th className="px-2.5 py-2 font-semibold">Flags</th>
                              </tr>
                            </thead>
                            <tbody className="divide-y divide-[var(--hairline)] bg-[var(--card-bg-subtle)]">
                              {roomSchedule.map((row) => (
                                <tr key={`${row.floorIndex}-${row.roomId}`}>
                                  <td className="px-2.5 py-1.5 text-[var(--text-1)] font-medium">
                                    {row.roomName}
                                    <span className="block font-mono text-[9.5px] text-[var(--text-3)]">{row.roomId}</span>
                                  </td>
                                  <td className="px-2.5 py-1.5 text-[var(--text-2)] whitespace-nowrap">{row.floorLabel}</td>
                                  <td className="px-2.5 py-1.5 font-mono tabular-nums text-[var(--text-1)] whitespace-nowrap">
                                    {row.widthM.toFixed(2)} × {row.depthM.toFixed(2)} m
                                  </td>
                                  <td className="px-2.5 py-1.5 font-mono tabular-nums text-[var(--text-1)] whitespace-nowrap">
                                    {row.areaSqm.toFixed(2)} m²
                                  </td>
                                  <td className="px-2.5 py-1.5 font-mono tabular-nums text-[var(--text-2)] whitespace-nowrap">
                                    {row.aspectRatio != null ? `1:${row.aspectRatio.toFixed(2)}` : '—'}
                                  </td>
                                  <td className="px-2.5 py-1.5 text-[var(--text-3)] capitalize whitespace-nowrap">
                                    {row.measurementNote.replace(/_/g, ' ')}
                                  </td>
                                  <td className="px-2.5 py-1.5 text-[10px] text-[var(--text-2)] whitespace-nowrap">
                                    {[row.isWet ? 'Wet' : '', row.requiresExteriorWall ? 'Ext wall' : ''].filter(Boolean).join(' · ') || '—'}
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      )
                    )}

                    {/* 5. Listed Deviations */}
                    {sub.id === 'deviations' && (
                      <WarningReportView
                        warnings={floorPlan.warnings ?? []}
                        relaxations={relaxations}
                        planVerdict={planVerdict}
                        certificateFailures={floorPlan.mathematical_certificate?.failures ?? []}
                        prebuiltReport={warningReport}
                      />
                    )}

                    {/* 6. Engine Operations (Automatic Design Adjustments) */}
                    {sub.id === 'operations' && (
                      <div className="space-y-2.5">
                        {autoResolved.length > 0 ? (
                          <div className="space-y-1.5">
                            <div className="text-[11px] font-semibold text-[var(--semantic-green-ink)]">
                              Automatically resolved and revalidated ({autoResolved.length})
                            </div>
                            <ul className="space-y-1.5">
                              {autoResolved.map((item) => (
                                <li
                                  key={item.issue_id}
                                  className="p-2 rounded-[6px] border border-[var(--semantic-green)]/25 bg-[var(--semantic-green)]/5 text-[11px]"
                                >
                                  <div className="font-semibold text-[var(--text-1)]">{item.title}</div>
                                  <p className="text-[var(--text-2)] mt-0.5">{item.root_cause}</p>
                                  {item.evidence && (
                                    <p className="font-mono text-[10px] text-[var(--text-3)] mt-0.5">{item.evidence}</p>
                                  )}
                                </li>
                              ))}
                            </ul>
                          </div>
                        ) : (
                          <p className="text-[11.5px] text-[var(--text-3)]">
                            No automatic repairs were needed during generation.
                          </p>
                        )}
                        {warningReport.operations.length > 0 && (
                          <div className="space-y-1">
                            <div className="text-[11px] font-semibold text-[var(--text-2)]">
                              Internal solver operations ({warningReport.tiers.T4.messages})
                            </div>
                            <ul className="space-y-0.5 pl-4 list-disc text-[11px] text-[var(--text-2)] font-mono">
                              {warningReport.operations.map((op) => (
                                <li key={op.key} className="break-words">{op.raw}</li>
                              ))}
                            </ul>
                          </div>
                        )}
                      </div>
                    )}

                    {/* 7. Optimization Attempts */}
                    {sub.id === 'optimization' && (
                      strategyChain.length === 0 ? (
                        <p className="text-[11.5px] text-[var(--text-3)]">
                          Single-pass solve; no escalation ladder attempts were recorded.
                        </p>
                      ) : (
                        <div className="space-y-1.5">
                          <div className="text-[11px] text-[var(--text-2)]">
                            Selected strategy:{' '}
                            <span className="font-mono font-semibold text-[var(--text-1)]">
                              {floorPlan.multi_storey?.strategy_selected ?? 'S0'}
                            </span>
                          </div>
                          <ul className="space-y-1">
                            {strategyChain.map((step) => (
                              <li
                                key={step.id}
                                className="p-2 rounded-[6px] border border-[var(--hairline)] bg-[var(--surface)] flex flex-wrap items-baseline justify-between gap-2 text-[11px]"
                              >
                                <div className="min-w-0">
                                  <span className="font-mono font-semibold text-[var(--text-1)] mr-1.5">{step.id}</span>
                                  <span className="text-[var(--text-2)]">{step.label}</span>
                                </div>
                                <span className={`font-mono text-[10px] font-semibold ${
                                  step.status === 'certified'
                                    ? 'text-[var(--semantic-green-ink)]'
                                    : step.status === 'fail'
                                      ? 'text-[var(--semantic-red-ink)]'
                                      : 'text-[var(--text-3)]'
                                }`}>
                                  {step.status}
                                  {step.status === 'fail' || step.status === 'certified'
                                    ? ` · ${step.failures ?? 0} fail / ${step.warnings ?? 0} warn`
                                    : step.skip_reason
                                      ? ` · ${step.skip_reason}`
                                      : ''}
                                </span>
                              </li>
                            ))}
                          </ul>
                        </div>
                      )
                    )}

                    {/* 8. Advanced Quality Metrics */}
                    {sub.id === 'metrics' && (
                      <div className="space-y-2.5">
                        <div className="divide-y divide-[var(--hairline)] border border-[var(--hairline)] rounded-[6px] bg-[var(--surface)] px-3">
                          {[
                            ['Vastu compliance', floorPlan.metrics.vastu_compliance_pct != null ? `${floorPlan.metrics.vastu_compliance_pct.toFixed(0)}%` : '—'],
                            ['Plumbing adjacency efficiency', floorPlan.metrics.plumbing_adjacency_score != null ? `${floorPlan.metrics.plumbing_adjacency_score.toFixed(0)}%` : '—'],
                            ['Space utilization', floorPlan.metrics.space_utilization_pct != null ? `${floorPlan.metrics.space_utilization_pct.toFixed(0)}%` : '—'],
                            ['Plot coverage ratio', floorPlan.metrics.plot_coverage_pct ? `${floorPlan.metrics.plot_coverage_pct.toFixed(0)}%` : '—'],
                            ['Circulation status', floorPlan.metrics.circulation_status || floorPlan.qa?.circulation || 'Connected'],
                            [
                              'Validation gate',
                              `${gateStatus || 'NOT RUN'}${gateStatus === 'WARN' && gateWarnCount > 0 ? ` (${gateWarnCount} advisory)` : ''}${gateStatus === 'FAIL' && gateFailCount > 0 ? ` (${gateFailCount} failed)` : ''}`,
                            ],
                            ...(typeof floorPlan.qa?.invariants_total === 'number' && floorPlan.qa.invariants_total > 0
                              ? [['Solver invariants', `${floorPlan.qa.invariants_verified ?? 0}/${floorPlan.qa.invariants_total} verified`]]
                              : []),
                            ...(floorPlan.qa?.critic
                              ? [['Architect critic (advisory)', floorPlan.qa.critic === 'pass' ? 'Passed' : floorPlan.qa.critic === 'skipped' ? 'Not run' : 'Flagged']]
                              : []),
                            ['Engine latency', `${floorPlan.timing_ms.toFixed(0)} ms`],
                          ].map(([k, v]) => (
                            <div key={k} className="h-9 flex items-center justify-between text-[12px]">
                              <span className="text-[var(--text-2)]">{k}</span>
                              <span className="font-semibold text-[var(--text-1)] tabular-nums capitalize">{v}</span>
                            </div>
                          ))}
                        </div>
                        {scorecard?.dimensions && (
                          <div className="space-y-1.5">
                            <div className="flex items-center justify-between text-[11px]">
                              <span className="font-semibold text-[var(--text-1)]">13-Dimension Quality Scorecard (advisory)</span>
                              <span className="font-mono text-[var(--text-2)]">
                                {scorecard.composite_advisory_score != null ? `${scorecard.composite_advisory_score.toFixed(1)}/100` : '—'}
                              </span>
                            </div>
                            <p className="text-[10.5px] text-[var(--text-3)]">
                              Advisory breakdown only — never overrides mandatory compliance or certificate status.
                            </p>
                            <div className="grid grid-cols-1 sm:grid-cols-2 gap-1.5">
                              {Object.values(scorecard.dimensions).map((dim) => (
                                <div
                                  key={dim.dimension}
                                  className="p-2 rounded-[6px] bg-[var(--surface)] border border-[var(--hairline)] flex items-center justify-between gap-2 text-[11px]"
                                >
                                  <div className="min-w-0">
                                    <div className="font-medium text-[var(--text-1)] truncate">{dim.dimension}</div>
                                    <div className="text-[10px] text-[var(--text-3)] truncate">{dim.detail}</div>
                                  </div>
                                  <span className="font-mono font-semibold text-[var(--text-1)] shrink-0">
                                    {dim.score != null ? `${Math.round(dim.score)}` : dim.status}
                                  </span>
                                </div>
                              ))}
                            </div>
                          </div>
                        )}
                      </div>
                    )}

                    {/* 9. Validation Evidence (lazy-mounts AI Advisory only when opened) */}
                    {sub.id === 'evidence' && (
                      <div className="space-y-3">
                        {floorPlan.qa?.critic_notes && floorPlan.qa.critic_notes.length > 0 && (
                          <div className="p-2.5 rounded-[6px] bg-[var(--accent-tint)] border border-[var(--accent)]/25 text-[11px] text-[var(--accent-ink)]">
                            <span className="font-semibold mr-1">Architect Critic Notes:</span>
                            <span>{floorPlan.qa.critic_notes.join('; ')}</span>
                          </div>
                        )}
                        {placementLogicList.length > 0 && (
                          <div className="space-y-1">
                            <div className="text-[11px] font-semibold text-[var(--text-1)]">
                              Placement Logic ({placementLogicList.length} rules applied)
                            </div>
                            <ul className="space-y-0.5 pl-4 list-disc text-[11px] text-[var(--text-2)]">
                              {placementLogicList.map((item, idx) => (
                                <li key={idx}>
                                  {item.room && <span className="font-semibold capitalize mr-1">{item.room.replace(/_/g, ' ')}:</span>}
                                  {item.text}
                                </li>
                              ))}
                            </ul>
                          </div>
                        )}
                        <div className="space-y-1">
                          <div className="text-[11px] font-semibold text-[var(--text-1)]">
                            Full solver log ({warningReport.fullList.length})
                          </div>
                          {warningReport.fullList.length === 0 ? (
                            <p className="text-[11px] text-[var(--text-3)]">No engine warnings emitted.</p>
                          ) : (
                            <ul className="max-h-56 overflow-y-auto space-y-1 p-2.5 rounded-[6px] bg-[var(--surface)] border border-[var(--hairline)] font-mono text-[10.5px] text-[var(--text-2)]">
                              {warningReport.fullList.map((entry) => (
                                <li key={entry.index} className="break-words">
                                  <span className="text-[var(--text-3)] mr-1.5">[{entry.tier}]</span>
                                  {entry.raw}
                                </li>
                              ))}
                            </ul>
                          )}
                        </div>
                        <BlueprintAIInsightsPanel
                          floorPlan={floorPlan}
                          warnings={floorPlan.warnings ?? []}
                          planVerdict={planVerdict}
                          buildingTypology={activeTypology}
                          builtUpAreaSqft={activeAreaSqft}
                          floors={activeFloors}
                          aiProvider={remediationRequest?.ai_provider ?? aiProvider}
                          aiModel={remediationRequest?.ai_model ?? aiModel}
                        />
                      </div>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
};
