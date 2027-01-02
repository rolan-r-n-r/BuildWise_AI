#!/usr/bin/env node
/**
 * test_design_validation.cjs — pins for the Intelligent Design Validation Engine UI.
 * ==================================================================================
 * Plain-node + Vite SSR harness matching test_report_surface.cjs conventions.
 *
 * Pins:
 *   [1] Pure filtering helpers: severity (ISSUES/ALL/single), category, element, floor
 *   [2] Highlight target builder: room/opening/overlap bounds vs non-spatial findings
 *   [3] Geometry hash matching check
 *   [4] DesignValidationPanel SSR states (populated, empty, null, error, scorecard, limitations)
 *   [5] svgSanitize.ts preserves projection metadata + opening highlight tags & CSS
 *   [6] FloorPlanGeneratorCard / BlueprintViewer wiring and report-surface ordering pin
 */
const fs = require('fs');
const path = require('path');
const React = require('react');
const { renderToStaticMarkup } = require('react-dom/server');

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

const SAMPLE_REPORT = {
  engine_version: '1.0.0',
  geometry_hash: 'abc1234567890def1234',
  building_typology: 'T1_SINGLE_FAMILY',
  floors_evaluated: 2,
  rooms_evaluated: 10,
  evaluated_at: '2026-11-22T12:00:00Z',
  execution_ms: 4.2,
  input_warnings: [],
  summary: {
    overall_status: 'ERROR',
    total_checks: 4,
    total_issues: 3,
    errors: 1,
    warnings: 1,
    infos: 1,
    passes: 1,
    rules_executed: 29,
    rules_failed_execution: 0,
    basis_counts: {
      geometric_validation: 1,
      configured_requirement: 2,
      best_practice: 0,
      requires_verification: 1,
    },
    by_category: [
      { category: 'room_dimensions', label: 'Room Dimensions', overall_status: 'WARNING', errors: 0, warnings: 1, infos: 0, passes: 0, total: 1 },
      { category: 'circulation', label: 'Circulation & Corridors', overall_status: 'PASS', errors: 0, warnings: 0, infos: 0, passes: 1, total: 1 },
      { category: 'conflicts', label: 'Geometric Conflicts', overall_status: 'ERROR', errors: 1, warnings: 0, infos: 0, passes: 0, total: 1 },
      { category: 'staircases', label: 'Staircases', overall_status: 'INFO', errors: 0, warnings: 0, infos: 1, passes: 0, total: 1 },
    ],
  },
  findings: [
    {
      finding_id: 'dv_err_overlap',
      rule_id: 'CONF-ROOM-OVERLAP',
      category: 'conflicts',
      severity: 'ERROR',
      title: 'Overlapping rooms: Bath & Bedroom',
      explanation: 'Rooms overlap by 1.25 m2.',
      why_it_matters: 'Physically impossible layout.',
      affected_elements: [
        { element_id: 'overlap:bath_1:bed_2', element_type: 'room', label: 'Overlap Bath / Bedroom', floor_index: 0, bounds: [2.0, 3.0, 1.0, 1.25] },
        { element_id: 'bath_1', element_type: 'room', label: 'Bath', floor_index: 0, bounds: [2.0, 3.0, 2.0, 2.0] },
      ],
      floor_index: 0,
      measured_value: '1.25 m2 overlap',
      expected_requirement: '<= 0.05 m2',
      suggested_action: 'Adjust room boundary.',
      verification_basis: 'geometric_validation',
      confidence_status: 'verified_geometry',
      rule_error: false,
    },
    {
      finding_id: 'dv_warn_dim',
      rule_id: 'DIM-WIDTH-MIN',
      category: 'room_dimensions',
      severity: 'WARNING',
      title: 'Kitchen width below baseline',
      explanation: 'Clear width is 1.65 m.',
      why_it_matters: 'Limits counter clearance.',
      affected_elements: [
        { element_id: 'D_KIT', element_type: 'door', label: 'Door D_KIT', floor_index: 1, segment: [4.0, 1.0, 4.0, 1.9] },
      ],
      floor_index: 1,
      measured_value: '1.65 m',
      expected_requirement: '>= 1.80 m',
      suggested_action: 'Widen kitchen band.',
      verification_basis: 'configured_requirement',
      confidence_status: 'configured_baseline',
      rule_error: false,
    },
    {
      finding_id: 'dv_info_stair',
      rule_id: 'STAIR-UNIT-DETAIL-REQ',
      category: 'staircases',
      severity: 'INFO',
      title: 'Internal duplex stair requires manual detailing',
      explanation: 'Internal stair flight is not geometrically modeled.',
      why_it_matters: 'Requires architectural review.',
      affected_elements: [
        { element_id: 'building', element_type: 'building', label: 'Building' },
      ],
      floor_index: null,
      verification_basis: 'requires_verification',
      confidence_status: 'requires_professional_review',
      rule_error: false,
    },
    {
      finding_id: 'dv_pass_circ',
      rule_id: 'CIRC-REACHABILITY',
      category: 'circulation',
      severity: 'PASS',
      title: 'All rooms reachable',
      explanation: 'Connected BFS graph.',
      why_it_matters: '',
      affected_elements: [],
      floor_index: 0,
      verification_basis: 'configured_requirement',
      confidence_status: 'verified_geometry',
      rule_error: false,
    },
  ],
  config: {
    profile_id: 'nbc_2016_baseline',
    profile_name: 'NBC 2016 Reference Baseline',
    strictness_profile: 'standard',
    building_typology: 'T1_SINGLE_FAMILY',
    standard_source: 'BuildWise baseline',
    jurisdiction_note: 'Conceptual only',
    is_user_override: false,
    applied_overrides: [],
    room_requirements: {},
    min_corridor_width_m: 1.0,
    min_interior_door_width_m: 0.9,
    min_entrance_door_width_m: 1.0,
    require_window_for_kitchen: true,
    require_window_for_habitable: true,
  },
  limitations: ['Not a daylight-factor (lux) or CFD airflow simulation.'],
};

const SAMPLE_SCORECARD = {
  composite_advisory_score: 84.5,
  dimensions: {
    geometry_integrity: { dimension: 'Geometry Integrity', score: 92, status: 'pass', detail: 'Clean bounds' },
  },
};

async function main() {
  const { createServer } = await import('vite');
  const vite = await createServer({
    root: ROOT,
    logLevel: 'error',
    appType: 'custom',
    server: { middlewareMode: true },
  });

  try {
    const dv = await vite.ssrLoadModule('/src/services/designValidation.ts');
    const { DesignValidationPanel } = await vite.ssrLoadModule('/src/components/report/DesignValidationPanel.tsx');
    const { sanitizeBlueprintSvg } = await vite.ssrLoadModule('/src/components/report/svgSanitize.ts');

    console.log('\n[1] Pure filter helpers');
    const issuesOnly = dv.filterValidationFindings(SAMPLE_REPORT.findings, dv.DEFAULT_VALIDATION_FILTERS);
    check(issuesOnly.length === 3 && issuesOnly.every((f) => f.severity !== 'PASS'), 'default ISSUES filter excludes PASS');
    check(dv.filterValidationFindings(SAMPLE_REPORT.findings, { ...dv.DEFAULT_VALIDATION_FILTERS, severity: 'ALL' }).length === 4, 'ALL includes PASS');
    check(dv.filterValidationFindings(SAMPLE_REPORT.findings, { ...dv.DEFAULT_VALIDATION_FILTERS, severity: 'ERROR' }).length === 1, 'ERROR filter isolates error');
    check(dv.filterValidationFindings(SAMPLE_REPORT.findings, { ...dv.DEFAULT_VALIDATION_FILTERS, category: 'room_dimensions' }).length === 1, 'category filter works');
    check(dv.filterValidationFindings(SAMPLE_REPORT.findings, { ...dv.DEFAULT_VALIDATION_FILTERS, elementId: 'bath_1' }).length === 1, 'elementId filter works');
    check(dv.filterValidationFindings(SAMPLE_REPORT.findings, { ...dv.DEFAULT_VALIDATION_FILTERS, floor: 1 }).length === 1, 'floor filter works');
    check(dv.collectAffectedElements(SAMPLE_REPORT.findings).length >= 3, 'collectAffectedElements populates options');
    check(dv.collectValidationFloors(SAMPLE_REPORT.findings).join(',') === '0,1', 'collectValidationFloors returns sorted floor indices');

    console.log('\n[2] Highlight targets & hash matching');
    const overlapTarget = dv.buildHighlightTarget(SAMPLE_REPORT.findings[0]);
    check(overlapTarget && overlapTarget.roomIds.includes('bath_1') && overlapTarget.floorIndex === 0, 'room/overlap highlight target carries roomIds and floorIndex');
    const doorTarget = dv.buildHighlightTarget(SAMPLE_REPORT.findings[1]);
    check(doorTarget && doorTarget.openingIds.includes('D_KIT') && doorTarget.floorIndex === 1, 'door highlight target carries openingIds');
    check(dv.buildHighlightTarget(SAMPLE_REPORT.findings[2]) === null, 'non-spatial building finding produces null highlight target');
    check(dv.validationMatchesGeometry(SAMPLE_REPORT, 'abc1234567890def1234') === true, 'matching geometry hash returns true');
    check(dv.validationMatchesGeometry(SAMPLE_REPORT, 'differenthash') === false, 'mismatched geometry hash returns false');

    console.log('\n[3] DesignValidationPanel SSR rendering states');
    const html = renderToStaticMarkup(
      React.createElement(DesignValidationPanel, {
        report: SAMPLE_REPORT,
        qualityScorecard: SAMPLE_SCORECARD,
        geometryHash: 'abc1234567890def1234',
        onSelectFinding: () => {},
        onRevalidate: () => {},
      }),
    );
    check(html.includes('data-testid="design-validation-panel"'), 'panel mounts');
    check(html.includes('data-testid="dv-overall-badge"') && html.includes('Errors Detected'), 'overall status badge renders');
    check(html.includes('CONF-ROOM-OVERLAP') && html.includes('DIM-WIDTH-MIN'), 'issue rows render');
    check(!html.includes('CIRC-REACHABILITY'), 'PASS row hidden by default ISSUES filter');
    check(html.includes('data-testid="dv-locate-CONF-ROOM-OVERLAP"'), 'Locate button renders for spatial finding');
    check(!html.includes('data-testid="dv-locate-STAIR-UNIT-DETAIL-REQ"'), 'Locate button omitted for non-spatial finding');
    check(html.includes('13-Dimension Quality Scorecard'), 'quality scorecard header renders');
    check(html.includes('Scope &amp; validation limitations (1)'), 'limitations disclosure renders');

    const emptyHtml = renderToStaticMarkup(
      React.createElement(DesignValidationPanel, { report: null, onRevalidate: () => {} }),
    );
    check(emptyHtml.includes('Run validation'), 'null report renders Run validation empty state');

    const errHtml = renderToStaticMarkup(
      React.createElement(DesignValidationPanel, {
        report: SAMPLE_REPORT,
        validationError: 'Validation service unreachable',
        onRevalidate: () => {},
      }),
    );
    check(errHtml.includes('data-testid="dv-error-banner"') && errHtml.includes('Validation service unreachable'), 'independent validation error banner renders');

    const cleanReport = {
      ...SAMPLE_REPORT,
      summary: { ...SAMPLE_REPORT.summary, overall_status: 'PASS', total_issues: 0, errors: 0, warnings: 0, infos: 0, passes: 1 },
      findings: [SAMPLE_REPORT.findings[3]],
    };
    const cleanHtml = renderToStaticMarkup(React.createElement(DesignValidationPanel, { report: cleanReport }));
    check(cleanHtml.includes('All Checks Passed') && cleanHtml.includes('No validation issues detected'), 'no-issue state renders cleanly');

    const resHtml = renderToStaticMarkup(
      React.createElement(DesignValidationPanel, {
        report: SAMPLE_REPORT,
        resolutionReport: {
          summary: {
            issues_detected: 4,
            issues_auto_resolved: 2,
            issues_remaining: 2,
            repairable_unresolved: 1,
            requires_user_input: 1,
            requires_professional_review: 0,
            informational: 0,
          },
          repair_iterations: 1,
          repairs_accepted: 1,
          repairs_reverted: 0,
          auto_resolved_items: [
            {
              issue_id: 'auto_1',
              rule_id: 'CONF-OPENING-OVERLAP',
              category: 'conflicts',
              severity: 'high',
              title: 'Automatically corrected CONF-OPENING-OVERLAP',
              affected_elements: ['win_guard_house_F0'],
              root_cause: 'Window overlapped entry door',
              auto_repairable: true,
              correction_strategies: ['relocate_exterior_wall'],
              correction_attempted: true,
              correction_succeeded: true,
              revalidated: true,
              resolution_status: 'auto_resolved',
              why_it_matters: 'Openings must be disjoint',
              recommended_action: 'No action required',
              verification_basis: 'geometric_validation',
              evidence: 'Moved to west wall',
            },
          ],
          remaining_items: [],
          next_steps: [
            {
              step_id: 'step_1',
              priority: 1,
              severity: 'medium',
              rule_id: 'DIM-WIDTH-MIN',
              title: 'Kitchen narrower than minimum width',
              affected_elements: ['Kitchen'],
              problem: 'Width 1.75 m < 1.80 m',
              why_it_matters: 'Restricts counter clearance',
              suggested_fix: 'Widen kitchen by 0.05 m',
              can_auto_fix: true,
              resolution_status: 'repairable_unresolved',
              action_hint: 'Try Enlarge the plate.',
            },
          ],
        },
      }),
    );
    check(resHtml.includes('data-testid="dv-resolution-summary"') && resHtml.includes('Auto-resolved:'), 'resolution summary strip renders');
    check(resHtml.includes('data-testid="dv-auto-resolved-toggle"') && resHtml.includes('View 1 fixed'), 'auto-resolved drawer toggle renders');
    check(resHtml.includes('data-testid="dv-next-steps"') && resHtml.includes('Kitchen narrower than minimum width'), 'actionable next steps render');

    console.log('\n[4] SVG sanitizer projection & opening tag preservation');
    const svg = [
      '<svg xmlns="http://www.w3.org/2000/svg" width="500" height="400" ',
      'data-bw-env-w="10.000" data-bw-env-d="8.000" data-bw-scale="30.0000" ',
      'data-bw-margin-x="40.00" data-bw-margin-y="50.00" data-bw-y-mode="down">',
      '<rect class="bw-opening-tag" data-opening-id="D_KIT" data-opening-type="door" x="10" y="10" width="12" height="8"/>',
      '</svg>',
    ].join('');
    const cleanSvg = sanitizeBlueprintSvg(svg, false);
    for (const attr of [
      'data-bw-env-w="10.000"',
      'data-bw-env-d="8.000"',
      'data-bw-scale="30.0000"',
      'data-bw-margin-x="40.00"',
      'data-bw-margin-y="50.00"',
      'data-bw-y-mode="down"',
      'data-opening-id="D_KIT"',
      'data-opening-type="door"',
      '.bw-opening-tag.bw-opening-highlighted',
    ]) {
      check(cleanSvg.includes(attr), `sanitizer preserves ${attr}`);
    }

    console.log('\n[5] Component wiring pins');
    const cardSrc = fs.readFileSync(path.join(ROOT, 'src', 'components', 'FloorPlanGeneratorCard.tsx'), 'utf8');
    const resultsSrc = fs.readFileSync(path.join(ROOT, 'src', 'components', 'report', 'BlueprintResultsView.tsx'), 'utf8');
    const techSrc = fs.readFileSync(path.join(ROOT, 'src', 'components', 'report', 'TechnicalDetailsSection.tsx'), 'utf8');
    const viewerSrc = fs.readFileSync(path.join(ROOT, 'src', 'components', 'BlueprintViewer.tsx'), 'utf8');
    check(cardSrc.includes('<BlueprintResultsView'), 'FloorPlanGeneratorCard mounts BlueprintResultsView');
    check(techSrc.includes('<DesignValidationPanel'), 'TechnicalDetailsSection mounts DesignValidationPanel');
    check(techSrc.includes('resolutionReport={floorPlan.resolution_report ?? null}'), 'resolutionReport passed into DesignValidationPanel');
    check(
      resultsSrc.indexOf('section-blueprint-overview') < resultsSrc.indexOf('section-design-status') &&
        resultsSrc.indexOf('section-design-status') < resultsSrc.indexOf('section-fix-improve') &&
        resultsSrc.indexOf('section-fix-improve') < resultsSrc.indexOf('<TechnicalDetailsSection'),
      'BlueprintResultsView renders strict 4-section order (Overview -> Status -> Fix & Improve -> Technical Details)',
    );
    check(resultsSrc.includes('defaultExpanded={testTechnicalOpen}') && techSrc.includes('defaultExpanded = false'), 'TechnicalDetailsSection defaults collapsed');
    check(cardSrc.includes('validationHighlight={activeValidationHighlight}'), 'validationHighlight passed into BlueprintViewer');
    check(viewerSrc.includes('applyValidationHighlight(') && viewerSrc.includes('clearValidationHighlight('), 'BlueprintViewer invokes highlight overlay helpers');
  } finally {
    await vite.close();
  }

  console.log(`\n=== design validation pins: ${passes} passed, ${failures} failed ===`);
  process.exit(failures ? 1 : 0);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
