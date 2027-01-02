#!/usr/bin/env node
/**
 * test_issue_aggregation.cjs — Unit & SSR pins for canonical issue aggregation
 * and the 4-section BlueprintResultsView information architecture.
 */
const React = require('react');
const { renderToStaticMarkup } = require('react-dom/server');
const path = require('path');

const ROOT = path.resolve(__dirname, '..');
let passes = 0;
let failures = 0;

function check(cond, label, detail) {
  if (cond) {
    passes += 1;
    console.log(`  ok   ${label}`);
  } else {
    failures += 1;
    console.log(`  FAIL ${label}${detail ? ` — ${detail}` : ''}`);
  }
}

function makeSamplePlan(overrides = {}) {
  return {
    status: 'compromise',
    grid_matrix: [],
    placements: [],
    svg_blueprint: '<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100"></svg>',
    metrics: {
      vastu_compliance_pct: 78,
      plumbing_adjacency_score: 82,
      space_utilization_pct: 74,
      plot_coverage_pct: 58,
      total_built_up_sqm: 280.4,
      circulation_efficiency_pct: 84,
      circulation_status: 'connected',
    },
    qa: {
      entry: 'verified',
      circulation: 'connected',
      critic: 'pass',
      critic_notes: ['Check kitchen ventilation shaft routing.'],
      violations: 0,
      invariants_verified: 8,
      invariants_total: 8,
      validation_gate_status: 'FAIL',
      validation_gate: {
        layer_ids: ['L1', 'L2'],
        layers: [
          { layer_id: 'L1', title: 'Geometry', status: 'PASS', summary: 'No overlap' },
          { layer_id: 'L2', title: 'Proportions', status: 'FAIL', summary: 'Bathroom narrow' },
        ],
        overall_status: 'FAIL',
        validated_layers: ['L1', 'L2'],
      },
    },
    warnings: [
      'PROP-HARD: F0 t2_unitA_bath_F0 aspect 1:4.48 exceeds hard band.',
      'PROP-HARD: F1 t2_unitA_bath_F1 aspect 1:4.48 exceeds hard band.',
      'ROOM-MIN: t2_unitB_bath_F2 is below minimum width.',
      'SWING: Door D1 swing adjusted.',
    ],
    timing_ms: 48,
    iterations: 2,
    plan_verdict: 'NOT-CERTIFIED-FAIL-STAMP',
    design_brief: 'Two-unit three-storey apartment layout with stacked wet cores.',
    multi_storey: {
      building_typology: 'T2_FAMILY_APARTMENT',
      total_storeys: 3,
      plot_width_m: 12,
      plot_depth_m: 18,
      ground_coverage_ratio: 0.6,
      total_built_up_area_sqm: 280.4,
      vertical_cores: [{ core_id: 'stair_1', core_type: 'staircase_dogleg', x: 0, y: 0, width_m: 2.2, depth_m: 4.0, tread_mm: 250, riser_mm: 175, continuous_across_floors: [0, 1, 2] }],
      duct_shafts: [{ shaft_id: 'shaft_1', shaft_type: 'plumbing_wet', x: 2, y: 0, width_m: 0.8, depth_m: 0.8, servicing_rooms: ['t2_unitA_bath_F0'] }],
      floors: [
        {
          floor_index: 0,
          floor_name: 'Ground Floor',
          envelope: { x: 0, y: 0, width: 9.0, depth: 12.0, area_sqm: 108 },
          rooms: [
            { room_id: 't2_unitA_bath_F0', room_name: 'Unit A Bath', floor_index: 0, x: 0, y: 0, width_m: 1.0, depth_m: 4.48, area_sqm: 4.48, zone: 'service', zone_category: 'service', vastu_compliant: true, identity: { is_wet: true, clear_area_basis: 'clear_face' } },
            { room_id: 't2_unitB_kitchen_F0', room_name: 'Unit B Kitchen', floor_index: 0, x: 2, y: 0, width_m: 2.0, depth_m: 3.0, area_sqm: 6.0, zone: 'service', zone_category: 'service', vastu_compliant: true, requires_exterior_wall: true },
          ],
          doors: [],
          windows: [],
          circulation_status: 'connected',
          vastu_score_pct: 78,
          plumbing_stack_alignment_pct: 82,
          built_up_area_sqm: 108,
          carpet_area_sqm: 95,
          svg_blueprint_cad: '',
          svg_blueprint_paper: '',
        },
        {
          floor_index: 1,
          floor_name: 'First Floor',
          envelope: { x: 0, y: 0, width: 9.0, depth: 12.0, area_sqm: 108 },
          rooms: [
            { room_id: 't2_unitA_bath_F1', room_name: 'Unit A Bath', floor_index: 1, x: 0, y: 0, width_m: 1.0, depth_m: 4.48, area_sqm: 4.48, zone: 'service', zone_category: 'service', vastu_compliant: true },
          ],
          doors: [],
          windows: [],
          circulation_status: 'connected',
          vastu_score_pct: 78,
          plumbing_stack_alignment_pct: 82,
          built_up_area_sqm: 108,
          carpet_area_sqm: 95,
          svg_blueprint_cad: '',
          svg_blueprint_paper: '',
        },
        {
          floor_index: 2,
          floor_name: 'Second Floor',
          envelope: { x: 0, y: 0, width: 9.0, depth: 12.0, area_sqm: 108 },
          rooms: [
            { room_id: 't2_unitB_bath_F2', room_name: 'Unit B Bath', floor_index: 2, x: 0, y: 0, width_m: 1.0, depth_m: 2.8, area_sqm: 2.8, zone: 'service', zone_category: 'service', vastu_compliant: true },
          ],
          doors: [],
          windows: [],
          circulation_status: 'connected',
          vastu_score_pct: 78,
          plumbing_stack_alignment_pct: 82,
          built_up_area_sqm: 108,
          carpet_area_sqm: 95,
          svg_blueprint_cad: '',
          svg_blueprint_paper: '',
        },
      ],
      strategy_chain: [
        { id: 'S0', label: 'Standard solve', status: 'fail', disclosure: 'Failed aspect ratio', failures: 2, warnings: 4, plate_area_m2: 108 },
        { id: 'S1', label: 'Rebalance bands', status: 'skipped', disclosure: 'Not applicable', skip_reason: 'Same envelope' },
      ],
      strategy_selected: 'S0',
      global_metrics: {},
      qa_report: {},
      warnings: [],
      unmet_requirements: [],
      seed: 1,
      solver_timing_ms: 48,
    },
    mathematical_certificate: {
      is_valid: false,
      non_overlap: true,
      containment: true,
      chain_sums_match: true,
      min_dimensions_satisfied: false,
      aspect_ratios_satisfied: false,
      connectivity_bfs: true,
      egress_distances_satisfied: true,
      zero_forbidden_violations: true,
      must_adjacency_satisfied: true,
      sanitation_wc_count_satisfied: true,
      vertical_stack_valid: true,
      certificate_id: 'CERT-TEST-001',
      certified_rules: ['REL-01', 'CIRC-01'],
      failures: [
        'PROP-HARD: F0 t2_unitA_bath_F0 aspect 1:4.48 exceeds hard band.',
        'PROP-HARD: F1 t2_unitA_bath_F1 aspect 1:4.48 exceeds hard band.',
        'SAN-01: Missing secondary WC on terrace.',
      ],
    },
    design_validation: {
      engine_version: '1.0.0',
      geometry_hash: 'hash123',
      building_typology: 'T2_FAMILY_APARTMENT',
      floors_evaluated: 3,
      rooms_evaluated: 4,
      evaluated_at: '2026-11-22T12:00:00Z',
      execution_ms: 3.1,
      input_warnings: [],
      summary: {
        overall_status: 'ERROR',
        total_checks: 6,
        total_issues: 5,
        errors: 3,
        warnings: 1,
        infos: 1,
        passes: 1,
        rules_executed: 29,
        rules_failed_execution: 0,
        basis_counts: {},
        by_category: [],
      },
      findings: [
        {
          finding_id: 'f_bath_aspect_0',
          rule_id: 'DIM-ASPECT-RATIO',
          category: 'room_dimensions',
          severity: 'WARNING',
          title: 'Bathroom aspect ratio too narrow',
          explanation: '1:4.48 exceeds 1:2.5.',
          why_it_matters: 'Narrow layout limits usability.',
          affected_elements: [{ element_id: 't2_unitA_bath_F0', element_type: 'room', label: 'Unit A Bath', floor_index: 0, bounds: [0, 0, 1, 4.48] }],
          floor_index: 0,
          measured_value: '1:4.48',
          expected_requirement: '<= 1:2.5',
          verification_basis: 'configured_requirement',
          confidence_status: 'configured_baseline',
        },
        {
          finding_id: 'f_bath_width_1',
          rule_id: 'DIM-WIDTH-MIN',
          category: 'room_dimensions',
          severity: 'ERROR',
          title: 'Bathroom width below min',
          explanation: 'Width 1.0 m < 1.2 m.',
          why_it_matters: 'Fixture clearance failed.',
          affected_elements: [{ element_id: 't2_unitA_bath_F1', element_type: 'room', label: 'Unit A Bath', floor_index: 1, bounds: [0, 0, 1, 4.48] }],
          floor_index: 1,
          measured_value: '1.00 m',
          expected_requirement: '>= 1.20 m',
          verification_basis: 'configured_requirement',
          confidence_status: 'configured_baseline',
        },
        {
          finding_id: 'f_bath_area_2',
          rule_id: 'DIM-AREA-MIN',
          category: 'room_dimensions',
          severity: 'ERROR',
          title: 'Bathroom area below min',
          explanation: 'Area 2.8 m2 < 3.0 m2.',
          why_it_matters: 'Insufficient fixture area.',
          affected_elements: [{ element_id: 't2_unitB_bath_F2', element_type: 'room', label: 'Unit B Bath', floor_index: 2, bounds: [0, 0, 1, 2.8] }],
          floor_index: 2,
          measured_value: '2.80 m2',
          expected_requirement: '>= 3.00 m2',
          verification_basis: 'configured_requirement',
          confidence_status: 'configured_baseline',
        },
        {
          finding_id: 'f_kit_vent',
          rule_id: 'VENT-EXTERIOR-WALL',
          category: 'lighting_ventilation',
          severity: 'WARNING',
          title: 'Kitchen lacks direct exterior window',
          explanation: 'Ventilated via shaft only.',
          why_it_matters: 'Reduces natural daylight.',
          affected_elements: [{ element_id: 't2_unitB_kitchen_F0', element_type: 'room', label: 'Unit B Kitchen', floor_index: 0, bounds: [2, 0, 2, 3] }],
          floor_index: 0,
          verification_basis: 'best_practice',
          confidence_status: 'heuristic_advisory',
        },
        {
          finding_id: 'f_stair_info',
          rule_id: 'STAIR-UNIT-DETAIL-REQ',
          category: 'staircases',
          severity: 'INFO',
          title: 'Internal stair detailing',
          explanation: 'Verify stair risers manually.',
          why_it_matters: 'Safety.',
          affected_elements: [{ element_id: 'building', element_type: 'building', label: 'Building' }],
          floor_index: null,
          verification_basis: 'requires_verification',
          confidence_status: 'requires_professional_review',
        },
        {
          finding_id: 'f_pass',
          rule_id: 'CIRC-REACHABILITY',
          category: 'circulation',
          severity: 'PASS',
          title: 'All rooms reachable',
          explanation: 'Connected.',
          why_it_matters: '',
          affected_elements: [],
          floor_index: 0,
          verification_basis: 'geometric_validation',
          confidence_status: 'verified_geometry',
        },
      ],
      config: {
        profile_id: 'nbc_2016',
        profile_name: 'NBC 2016',
        strictness_profile: 'standard',
        building_typology: 'T2_FAMILY_APARTMENT',
        standard_source: 'BuildWise',
        jurisdiction_note: 'Conceptual',
        is_user_override: false,
        applied_overrides: [],
        min_corridor_width_m: 1.0,
        min_interior_door_width_m: 0.9,
        min_sanitary_door_width_m: 0.75,
        min_entrance_door_width_m: 1.0,
        accessibility_turning_circle_m: 1.5,
        accessibility_mandatory: false,
        min_stair_box_width_m: 2.0,
        min_stair_box_depth_m: 4.0,
        min_stair_flight_width_m: 1.0,
        max_stair_riser_mm: 190,
        min_stair_tread_mm: 250,
        blondel_min_mm: 600,
        blondel_max_mm: 650,
        max_risers_per_flight: 12,
        min_stair_headroom_m: 2.2,
        require_window_for_kitchen: true,
        require_window_for_habitable: true,
        residential_bath_max_area_sqm: 6.0,
      },
      limitations: ['Not a daylight simulation.'],
    },
    resolution_report: {
      summary: {
        issues_detected: 5,
        issues_auto_resolved: 1,
        issues_remaining: 4,
        repairable_unresolved: 1,
        requires_user_input: 1,
        requires_professional_review: 1,
        informational: 1,
      },
      repair_iterations: 1,
      repairs_accepted: 1,
      repairs_reverted: 0,
      auto_resolved_items: [
        {
          issue_id: 'res_auto_1',
          rule_id: 'CONF-OPENING-OVERLAP',
          category: 'conflicts',
          severity: 'high',
          title: 'Separated overlapping entry door and window',
          affected_elements: ['win_guard_F0'],
          floor_index: 0,
          root_cause: 'Window overlapped entry door jamb.',
          auto_repairable: true,
          correction_strategies: ['relocate_exterior_wall'],
          correction_attempted: true,
          correction_succeeded: true,
          revalidated: true,
          resolution_status: 'auto_resolved',
          why_it_matters: 'Openings must not collide.',
          recommended_action: 'No action required.',
          verification_basis: 'geometric_validation',
          evidence: 'Moved to west wall.',
        },
      ],
      remaining_items: [],
      next_steps: [
        {
          step_id: 'step_bath',
          priority: 1,
          severity: 'high',
          rule_id: 'DIM-WIDTH-MIN',
          title: 'Widen narrow bathrooms',
          affected_elements: ['t2_unitA_bath_F0', 't2_unitA_bath_F1'],
          problem: 'Bathrooms below 1.20 m clear width.',
          why_it_matters: 'Limits fixture clearance.',
          suggested_fix: 'Expand floor plate width by 0.25 m.',
          can_auto_fix: true,
          resolution_status: 'repairable_unresolved',
        },
      ],
    },
    quality_scorecard: {
      composite_advisory_score: 88.0,
      statutory_hard_pass: false,
      dimensions: {
        geometry: { dimension: 'Geometry', score: 90, status: 'PASS', detail: 'No overlaps' },
      },
    },
    geometry_integrity: { opening_overlaps_fixed: 1, wall_graph_valid: true },
    placement_logic: { living: 'Placed near primary frontage for daylight.' },
    ...overrides,
  };
}

const SAMPLE_OPTIONS = [
  {
    id: 'enlarge_plate',
    title: 'Enlarge the floor plate',
    description: 'Increase ground coverage slightly to widen narrow bathrooms.',
    patch: { ground_coverage_ratio: 0.65 },
    available: true,
    basis: { codes: ['DIM-WIDTH-MIN', 'PROP-HARD'], rooms: ['t2_unitA_bath_F0'] },
    effect: {
      verdict: 'CERTIFIED',
      certificate_valid: true,
      warning_count: 1,
      failure_count: 0,
      relaxation_count: 0,
      plate_area_m2: 118,
      rooms_placed: 4,
      floors: 3,
      delta_warnings: -3,
      delta_failures: -2,
      engine_ms: 42,
    },
    error: null,
    details: {},
  },
  {
    id: 'reduce_programme',
    title: 'Reduce dwelling count',
    description: 'Switch to one larger apartment per floor.',
    patch: { units_per_floor: 1 },
    available: true,
    basis: { codes: ['PROGRAMME-DEFICIT'], rooms: [] },
    effect: {
      verdict: 'CERTIFIED',
      certificate_valid: true,
      warning_count: 0,
      failure_count: 0,
      relaxation_count: 0,
      plate_area_m2: 108,
      rooms_placed: 4,
      floors: 3,
      delta_warnings: -4,
      delta_failures: -3,
      engine_ms: 35,
    },
    error: null,
    details: { requires_confirmation: true },
  },
  {
    id: 'add_storey',
    title: 'Add a storey',
    description: 'Blocked by height limit.',
    patch: {},
    available: false,
    constraint_reason: 'Maximum permissible storeys reached.',
    effect: null,
    error: null,
    details: {},
  },
];

async function main() {
  const { createServer } = await import('vite');
  const vite = await createServer({
    root: ROOT,
    logLevel: 'error',
    appType: 'custom',
    server: { middlewareMode: true },
  });

  try {
    const agg = await vite.ssrLoadModule('/src/services/issueAggregation.ts');
    const wr = await vite.ssrLoadModule('/src/services/warningReport.ts');
    const { BlueprintResultsView } = await vite.ssrLoadModule('/src/components/report/BlueprintResultsView.tsx');

    console.log('\n[1] Duplicate detection, cross-engine grouping & floor consolidation');
    const plan = makeSamplePlan();
    const report = wr.buildWarningReport(plan.warnings, wr.collectRelaxations(plan), wr.truthInputForPlan(plan));
    const res = agg.aggregateBlueprintIssues(plan, report);

    const bathGroup = res.activeIssues.find((i) => i.rootCauseKey === 'room_dimensions' && i.subjectKey === 'bathroom');
    check(Boolean(bathGroup), 'bathroom issues merged into one canonical group');
    check(bathGroup.title === 'Bathroom dimensions need adjustment', 'primary title uses plain language', bathGroup.title);
    check(!/PROP-HARD|DIM-ASPECT|DIM-WIDTH/.test(bathGroup.title), 'primary title hides internal rule IDs');
    check(bathGroup.severity === 'critical', 'severity reconciles upward to critical from certificate failure', bathGroup.severity);
    check(bathGroup.floors.join(',') === '0,1,2', 'floor grouping consolidates Ground/First/Second Floor', bathGroup.floors.join(','));
    check(bathGroup.affectedSummary.includes('Ground Floor') && bathGroup.affectedSummary.includes('Second Floor'), 'affectedSummary lists human floor labels', bathGroup.affectedSummary);
    check(bathGroup.sourceRecords.length >= 5, 'all cross-engine source records preserved verbatim', String(bathGroup.sourceRecords.length));
    check(Boolean(bathGroup.highlightTarget), 'bathroom group retains highlight target for Locate button');
    check(bathGroup.canAutoFix === true, 'resolution next_step propagates canAutoFix flag');
    check(res.deduplicatedCount > 0, 'deduplication count reflects collapsed duplicates', String(res.deduplicatedCount));

    console.log('\n[2] Preservation of distinct findings & resolution states');
    const kitVent = res.activeIssues.find((i) => i.rootCauseKey === 'lighting_ventilation' && i.subjectKey === 'kitchen');
    check(Boolean(kitVent), 'kitchen ventilation stays distinct from bathroom dimensions');
    const sanCert = res.activeIssues.find((i) => i.rootCauseKey === 'certificate_check');
    check(Boolean(sanCert), 'unrelated certificate failure (SAN-01) is never lost or merged into bathroom');
    const stairPro = res.activeIssues.find((i) => i.rootCauseKey === 'staircase_geometry');
    check(Boolean(stairPro) && stairPro.resolutionState === 'pro_review', 'professional review finding keeps pro_review status');
    check(res.autoResolvedIssues.length === 1 && res.autoResolvedIssues[0].resolutionState === 'auto_resolved', 'auto-resolved issue stays separate from active issues');

    console.log('\n[3] Jargon translation & non-conflated status dimensions');
    check(agg.TECHNICAL_TO_PLAIN_LABELS['Certificate failures'] === 'Critical design issues', 'jargon table maps Certificate failures');
    check(agg.TECHNICAL_TO_PLAIN_LABELS['Area reconciliation infeasible'] === 'Requested area is not feasible', 'jargon table maps Area reconciliation infeasible');
    const status = agg.buildDesignStatusSummary(plan, report, res, 'NOT-CERTIFIED-FAIL-STAMP');
    check(status.overallTone === 'red', 'high advisory score (88) never overrides NOT-CERTIFIED-FAIL-STAMP');
    const qualityDim = status.dimensions.find((d) => d.id === 'quality');
    const compDim = status.dimensions.find((d) => d.id === 'compliance');
    check(compDim.value === 'Not certified' && qualityDim.note.includes('does not override'), 'compliance and advisory quality dimensions clearly separated');
    check(status.criticalCount === res.counts.critical, 'criticalCount matches grouped active critical cards');

    console.log('\n[4] Remediation option matching & unmatched preservation');
    const matched = agg.matchRemediationOptions(res.activeIssues, SAMPLE_OPTIONS);
    check(matched.byIssueId[bathGroup.canonicalId]?.id === 'enlarge_plate', 'bathroom issue matches enlarge_plate via rule/room basis');
    check(matched.unmatchedOptions.some((o) => o.id === 'reduce_programme'), 'unmatched actionable option (reduce_programme) is preserved');
    check(matched.unmatchedOptions.some((o) => o.id === 'add_storey'), 'unmatched constraint option (add_storey) is preserved');

    console.log('\n[5] Legacy null-report safety');
    const legacyPlan = { ...plan, design_validation: null, resolution_report: null, mathematical_certificate: null, warnings: [] };
    const legacyRes = agg.aggregateBlueprintIssues(legacyPlan, wr.buildWarningReport([], [], {}));
    check(legacyRes.activeIssues.length === 0 && legacyRes.autoResolvedIssues.length === 0, 'legacy plan without reports aggregates cleanly with zero errors');

    console.log('\n[6] Room schedule helper');
    const schedule = agg.collectRoomSchedule(plan);
    check(schedule.length === 4 && schedule[0].floorLabel === 'Ground Floor', 'collectRoomSchedule gathers all 4 rooms across floors');

    console.log('\n[7] BlueprintResultsView SSR — 4 sections & collapsed-by-default Technical Details');
    const baseProps = {
      floorPlan: plan,
      warningReport: report,
      relaxations: wr.collectRelaxations(plan),
      planVerdict: 'NOT-CERTIFIED-FAIL-STAMP',
      plotWidthM: 12,
      plotDepthM: 18,
      activeFloors: 3,
      activeTypology: 'T2_FAMILY_APARTMENT',
      activeAreaSqft: 3018,
      isGenerating: false,
      isPlanStale: false,
      selectionFallback: null,
      viewerReady: true,
      viewerElement: React.createElement('div', { 'data-testid': 'mock-viewer' }, 'SVG'),
      schemeAlternatives: [],
      schemeProfile: null,
      schemeSelectionStatus: 'unselected',
      pendingSchemeProfile: null,
      schemeDisclosure: null,
      schemeFailingLayers: [],
      onSelectScheme: () => {},
      remediationRequest: { plot_width_m: 12, plot_depth_m: 18, floors: 3 },
      onApplyRemediation: () => {},
      activeValidationReport: plan.design_validation,
      activeValidationError: null,
      activeValidationHighlight: null,
      isRevalidating: false,
      onSelectValidationHighlight: () => {},
      onRevalidate: () => {},
      showValidationGatePanel: true,
      planKey: 'p1',
      testOptions: SAMPLE_OPTIONS,
    };

    const html = renderToStaticMarkup(React.createElement(BlueprintResultsView, baseProps));
    const idxA = html.indexOf('data-testid="section-blueprint-overview"');
    const idxB = html.indexOf('data-testid="section-design-status"');
    const idxC = html.indexOf('data-testid="section-fix-improve"');
    const idxD = html.indexOf('data-testid="section-technical-details"');
    check(idxA !== -1 && idxA < idxB && idxB < idxC && idxC < idxD, 'all 4 sections render in strict A → B → C → D order');
    check(html.includes('data-testid="plan-verdict"') && html.includes('data-verdict-token="NOT-CERTIFIED-FAIL-STAMP"'), 'Section A renders plan-verdict token verbatim');
    check(!html.includes('data-testid="technical-details-body"'), 'Technical Details is collapsed by default');
    check(html.includes('Bathroom dimensions need adjustment'), 'Section C renders grouped plain-language bathroom card');
    check(html.includes('data-testid="apply-enlarge_plate"'), 'matched real option renders Apply & re-run button');
    check(html.includes('data-testid="confirm-checkbox-reduce_programme"'), 'requires_confirmation option renders checkbox');
    check(html.includes('data-testid="apply-unavailable-add_storey"') && html.includes('Not available'), 'constraint option renders disabled Not available state');
    check(html.includes('data-testid="locate-issue-room_dimensions"'), 'Locate on plan button renders for spatial issue');
    check(html.includes('data-testid="status-auto-resolved-toggle"'), 'auto-resolved toggle renders in Design Status');

    console.log('\n[8] Technical Details expanded shows all 9 subsections');
    const techOpenHtml = renderToStaticMarkup(
      React.createElement(BlueprintResultsView, { ...baseProps, testTechnicalOpen: true, testOpenSubsection: 'dimensions' }),
    );
    for (const sub of ['certificate', 'validation', 'geometry', 'dimensions', 'deviations', 'operations', 'optimization', 'metrics', 'evidence']) {
      check(techOpenHtml.includes(`data-testid="tech-sub-${sub}"`), `Technical Details includes subsection ${sub}`);
    }
    check(techOpenHtml.includes('Unit A Bath') && techOpenHtml.includes('1:4.48'), 'dimensions subsection renders room schedule rows');
    check(!techOpenHtml.includes('BlueprintAIInsightsPanel'), 'AI panel is not eagerly mounted when subsection 9 is closed');

    console.log('\n[9] Empty, error, stale, fallback, and unmet states');
    const cleanPlan = makeSamplePlan({
      plan_verdict: 'CERTIFIED',
      warnings: [],
      mathematical_certificate: { ...plan.mathematical_certificate, is_valid: true, failures: [] },
      design_validation: { ...plan.design_validation, findings: [], summary: { ...plan.design_validation.summary, total_issues: 0, errors: 0, warnings: 0 } },
      resolution_report: null,
    });
    const cleanHtml = renderToStaticMarkup(
      React.createElement(BlueprintResultsView, {
        ...baseProps,
        floorPlan: cleanPlan,
        warningReport: wr.buildWarningReport([], [], {}),
        planVerdict: 'CERTIFIED',
        testOptions: [],
        isPlanStale: true,
        selectionFallback: { reason: 'Too narrow', unplaced: ['study_room'] },
      }),
    );
    check(cleanHtml.includes('data-testid="fix-improve-empty"'), 'clean plan renders Fix & Improve empty state');
    check(cleanHtml.includes('data-testid="results-stale-warning"'), 'stale warning renders when isPlanStale is true');
    check(cleanHtml.includes('data-testid="selection-fallback-notice"') && cleanHtml.includes('data-testid="selection-unplaced-ledger"'), 'selection fallback notice renders prominently in Section A');

    const errHtml = renderToStaticMarkup(
      React.createElement(BlueprintResultsView, {
        ...baseProps,
        testOptions: null,
        testOptionsError: 'Preview API offline',
      }),
    );
    check(errHtml.includes('data-testid="remediation-unavailable"') && errHtml.includes('Preview API offline'), 'remediation API error state renders clearly without hiding issues');
    check(errHtml.includes('Bathroom dimensions need adjustment'), 'issues remain visible even when remediation preview fails');

    const unmetPlan = makeSamplePlan({
      unmet_requirements: [{ room_id: 'home_office', reason: 'Plot footprint full.' }],
    });
    const unmetHtml = renderToStaticMarkup(
      React.createElement(BlueprintResultsView, { ...baseProps, floorPlan: unmetPlan }),
    );
    check(unmetHtml.includes('data-testid="unmet-ledger"') && unmetHtml.includes('data-testid="unmet-room-home_office"'), 'unmet requirements ledger renders in Section B');

    console.log('\n[10] Remediation loop & 429 cooldown guards');
    const fs = require('fs');
    const resultsSrc = fs.readFileSync(path.join(ROOT, 'src', 'components', 'report', 'BlueprintResultsView.tsx'), 'utf8');
    const sheetSrc = fs.readFileSync(path.join(ROOT, 'src', 'components', 'ReportSheet.tsx'), 'utf8');
    const cardSrc = fs.readFileSync(path.join(ROOT, 'src', 'components', 'FloorPlanGeneratorCard.tsx'), 'utf8');
    check(resultsSrc.includes('inFlightRemediation') && resultsSrc.includes('failedRemediationCache'), 'BlueprintResultsView deduplicates in-flight requests and caches failures');
    check(resultsSrc.includes('REMEDIATION_RATE_LIMIT_COOLDOWN_MS') && resultsSrc.includes('error?.status === 429'), 'HTTP 429 enters cooldown with explicit message');
    check(resultsSrc.includes('[planHash, hasRemediationRequest, remediationCacheKey, testOptions, testOptionsError, retryNonce]'), 'remediation fetch effect depends strictly on primitive planHash keys (not object refs)');
    check(resultsSrc.includes('data-testid="remediation-retry"'), 'failed live remediation preview exposes manual Retry button');
    check(sheetSrc.includes('const siteDesignContext = useMemo(') && sheetSrc.includes('siteDesignContext={siteDesignContext}'), 'ReportSheet memoizes siteDesignContext to avoid churning remediationRequest');

    console.log('\n[11] Area-conflict consolidation, action categories & outcome card');
    const areaConflictPlan = makeSamplePlan({
      unmet_requirements: [
        { room_id: 'target_area', reason: 'Requested 185.8 m² across 2 floors = 92.9 m²/floor, below 123.2 m²/floor min.' },
        { room_id: 'exclude_puja', reason: 'Excluded room puja appeared.' },
      ],
      area_reconciliation: {
        status: 'INFEASIBLE_TARGET',
        requested_total_area_sqft: 2000,
        generated_total_built_up_sqft: 2790,
        variance_pct: 39.5,
        discrepancy_cause: 'Requested 185.8 m² across 2 floors = 92.9 m²/floor, below 123.2 m²/floor min.',
      },
      warnings: [],
      mathematical_certificate: { ...plan.mathematical_certificate, is_valid: false, failures: [] },
      design_validation: { ...plan.design_validation, findings: [] },
      resolution_report: null,
    });
    const areaAgg = agg.aggregateBlueprintIssues(areaConflictPlan, wr.buildWarningReport([], [], {}));
    const areaCards = areaAgg.activeIssues.filter((i) => i.rootCauseKey === 'area_infeasible');
    check(areaCards.length === 1, 'target_area unmet requirement merges with INFEASIBLE_TARGET into ONE card');
    check(!areaAgg.activeIssues.some((i) => /Required room missing: Target area/i.test(i.title)), 'never produces bogus "Required room missing: Target area" card');
    check(areaAgg.activeIssues.some((i) => /Excluded room appeared/i.test(i.title)), 'exclusion violation keeps distinct non-missing-room title');

    check(agg.actionCategoryForOption({ id: 'service_row', patch: { partition_variant: 'service_row' }, available: true, execution_mode: 'auto_patch', effect: null, error: null, details: {}, title: '', description: '' }) === 'auto', 'service_row categorized as auto');
    check(agg.actionCategoryForOption({ id: 'add_storey', patch: { floors: 3 }, available: true, execution_mode: 'assisted_input', requires_user_confirmation: true, effect: null, error: null, details: {}, title: '', description: '' }) === 'user_confirmation', 'add_storey categorized as user_confirmation');
    check(agg.actionCategoryForOption({ id: 'add_storey', patch: { floors: 3 }, available: false, blocked_by_history: true, effect: null, error: null, details: {}, title: '', description: '' }) === 'manual_review', 'history-blocked option categorized as manual_review');
    check(agg.actionCategoryForOption({ id: 'service_row', patch: { partition_variant: 'service_row' }, available: false, cycle_detected: true, effect: null, error: null, details: {}, title: '', description: '' }) === 'manual_review', 'cycle-detected option categorized as manual_review');

    const sampleReceipt = {
      execution_id: 'rex_1',
      rec_id: 'rec_1',
      strategy_id: 'add_storey',
      execution_mode: 'assisted_input',
      status: 'VALIDATED',
      state_trail: ['SUGGESTED', 'APPROVED', 'DRY_RUN', 'EXECUTING', 'APPLIED', 'VALIDATED'],
      applied: true,
      config_changed: true,
      progress_made: false,
      outcome: 'unresolved',
      outcome_explanation: 'Target area overrun worsened.',
      ineffective_reason: 'No meaningful progress: target area overrun worsened (+39.5% → +109.3%).',
      cycle_detected: true,
      comparison_rows: [
        { label: 'Storeys', before: '2', after: '3', improved: null },
        { label: 'Total built-up area', before: '259.2 m² (+39.5%)', after: '388.8 m² (+109.3%)', improved: false },
      ],
      resolved_issues: [],
      partially_resolved_issues: [],
      unresolved_issues: ['Target area infeasible'],
      new_issues: ['ROOM-OVERLAP: living'],
      superseded_issues: [],
      before_summary: {},
      after_summary: {},
      diff: {},
      applied_patch: { floors: 3 },
      duration_ms: 40,
    };
    const outcomeHtml = renderToStaticMarkup(
      React.createElement(BlueprintResultsView, {
        ...baseProps,
        testLastReceipt: sampleReceipt,
        canRestorePrevious: true,
        onRestorePrevious: () => {},
        testOptions: [
          {
            id: 'add_storey',
            title: 'Add a storey',
            description: 'Changes storeys.',
            patch: { floors: 3 },
            available: true,
            execution_mode: 'assisted_input',
            requires_user_confirmation: true,
            success_criteria: 'Improves area match.',
            effect: { verdict: 'ADVISORY', certificate_valid: true, warning_count: 1, failure_count: 0, relaxation_count: 0, rooms_placed: 4, floors: 3, delta_warnings: 0, delta_failures: 0, engine_ms: 10 },
            error: null,
            details: {},
          },
        ],
      }),
    );
    check(outcomeHtml.includes('data-testid="remediation-outcome-card"') && outcomeHtml.includes('data-outcome="unresolved"'), 'outcome card displays honest unresolved status');
    check(outcomeHtml.includes('Cycle detected'), 'outcome card surfaces cycle detection badge');
    check(outcomeHtml.includes('data-testid="remediation-comparison-table"') && outcomeHtml.includes('259.2 m²'), 'before/after comparison table renders actual measurements');
    check(outcomeHtml.includes('1 new issue') && outcomeHtml.includes('1 still unresolved'), 'new issues distinguished from unresolved issues');
    check(outcomeHtml.includes('data-testid="restore-previous-blueprint"'), 'Restore previous blueprint button renders when previousRevision exists');
    check(outcomeHtml.includes('Requires your confirmation') && outcomeHtml.includes('data-action-category="user_confirmation"'), 'brief-changing option displays user_confirmation category');
    check(cardSrc.includes("else if (outcome === 'resolved')") && cardSrc.includes('previous_plan:') && cardSrc.includes('attempted_actions: remediationHistory'), 'FloorPlanGeneratorCard only celebrates resolved outcome and passes previous_plan + history');

    console.log('\n[12] Certified plan with DV errors never labeled optional improvements');
    const certWithDvErr = makeSamplePlan({
      plan_verdict: 'CERTIFIED',
      mathematical_certificate: { ...plan.mathematical_certificate, is_valid: true, failures: [] },
      warnings: [],
    });
    const certWithDvAgg = agg.aggregateBlueprintIssues(certWithDvErr, wr.buildWarningReport([], [], {}));
    const certWithDvStatus = agg.buildDesignStatusSummary(certWithDvErr, wr.buildWarningReport([], [], {}), certWithDvAgg, 'CERTIFIED');
    check(!certWithDvStatus.overallHeadline.toLowerCase().includes('optional improvements'), 'headline does not downgrade DV errors to optional improvements', certWithDvStatus.overallHeadline);
    check(certWithDvStatus.overallHeadline.includes('validation errors'), 'headline accurately surfaces flagged validation errors', certWithDvStatus.overallHeadline);
    check(cardSrc.includes('if (receipt.applied)') && cardSrc.includes('setLastReceipt(null)'), 'FloorPlanGeneratorCard guards history push on applied receipts and clears receipt on restore');

    console.log('\n[13] sourceTotal avoids double-counting overlapping resolution_report records');
    const overlapPlan = makeSamplePlan({
      warnings: [],
      mathematical_certificate: { ...plan.mathematical_certificate, is_valid: true, failures: [] },
      unmet_requirements: [],
      area_reconciliation: null,
      design_validation: {
        ...plan.design_validation,
        findings: [
          {
            finding_id: 'dv_1',
            rule_id: 'DIM-WIDTH-MIN',
            category: 'dimensions',
            severity: 'ERROR',
            title: 'Narrow bathroom',
            explanation: 'Width below 1.20 m.',
            why_it_matters: 'Fixture clearance.',
            suggested_action: 'Widen bath.',
            floor_index: 0,
            affected_elements: [{ element_id: 't2_unitA_bath_F0', element_type: 'room', label: 'Unit A Bath', floor_index: 0 }],
            verification_basis: 'geometric_validation',
            confidence_status: 'verified',
          },
        ],
      },
      resolution_report: {
        summary: { issues_detected: 1, issues_auto_resolved: 0, issues_remaining: 2, requires_user_input: 0, requires_professional_review: 0 },
        auto_resolved_items: [],
        remaining_items: [
          {
            issue_id: 'rem_dup',
            rule_id: 'DIM-WIDTH-MIN',
            category: 'dimensions',
            severity: 'high',
            title: 'Narrow bathroom',
            root_cause: 'Below 1.20 m.',
            why_it_matters: 'Clearance.',
            recommended_action: 'Widen.',
            auto_repairable: true,
            resolution_status: 'repairable_unresolved',
            affected_elements: ['Unit A Bath'],
            floor_index: 0,
            verification_basis: 'geometric_validation',
          },
          {
            issue_id: 'rem_unique',
            rule_id: 'CIRC-EGRESS-EXTRA',
            category: 'circulation',
            severity: 'medium',
            title: 'Extra egress note',
            root_cause: 'Check exit corridor.',
            why_it_matters: 'Safety.',
            recommended_action: 'Verify.',
            auto_repairable: false,
            resolution_status: 'requires_professional_review',
            affected_elements: ['Lobby'],
            floor_index: 0,
            verification_basis: 'best_practice',
          },
        ],
        next_steps: [
          {
            step_id: 'step_dup',
            priority: 1,
            severity: 'high',
            rule_id: 'DIM-WIDTH-MIN',
            title: 'Narrow bathroom',
            problem: 'Below 1.20 m.',
            why_it_matters: 'Clearance.',
            suggested_fix: 'Widen.',
            can_auto_fix: true,
            resolution_status: 'repairable_unresolved',
            affected_elements: ['Unit A Bath'],
          },
        ],
      },
    });
    const overlapAgg = agg.aggregateBlueprintIssues(overlapPlan, wr.buildWarningReport([], [], {}));
    const overlapBath = overlapAgg.activeIssues.find((i) => i.rootCauseKey === 'room_dimensions' && i.subjectKey === 'bathroom');
    check(overlapAgg.sourceTotal === 2, 'sourceTotal counts 1 DV finding + 1 unique resolution item (not 4)', `got ${overlapAgg.sourceTotal}`);
    check(Boolean(overlapBath) && overlapBath.sourceRecords.length === 3, 'all overlapping sourceRecords remain preserved verbatim inside the group', `got ${overlapBath?.sourceRecords.length}`);
  } finally {
    await vite.close();
  }

  console.log(`\n=== issue aggregation pins: ${passes} passed, ${failures} failed ===`);
  process.exit(failures ? 1 : 0);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
