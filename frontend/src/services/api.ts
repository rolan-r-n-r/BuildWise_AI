import type {
  AnalysisResponse,
  SiteVisionRequest,
  SiteVisionResponse,
  FloorPlanRequest,
  FloorPlanResponse,
  RemediationResponse,
  ExecutionReceipt,
  AdvisoryResponse,
  ReportRequestPayload,
  ExtractedClientConstraints,
  BlueprintAIAnalysisRequest,
  BlueprintAIAnalysisResponse,
  DesignValidationReport,
  ValidateFloorPlanRequest,
} from './types';

export const API_BASE_URL = (import.meta.env.VITE_API_URL || 'http://localhost:8000').replace(/\/+$/, '');

/**
 * A non-2xx response with the server's validation detail preserved.
 *
 * FastAPI returns 422 `detail` as an array of {loc, msg, type} objects.  The
 * old callers passed that array to `new Error(...)`, which stringified it as
 * "[object Object]" and hid every actionable field from the user.
 */
export class ApiRequestError extends Error {
  readonly status: number;
  readonly issues: string[];
  readonly detail: unknown;

  constructor(status: number, message: string, issues: string[], detail: unknown) {
    super(message);
    this.name = 'ApiRequestError';
    this.status = status;
    this.issues = issues;
    this.detail = detail;
  }
}

function formatIssue(entry: any): string {
  if (!entry || typeof entry !== 'object') return String(entry ?? '').trim();
  const loc = Array.isArray(entry.loc)
    ? entry.loc
        .filter((part: unknown) => part !== 'body' && part !== 'query' && part !== 'path')
        .map((part: unknown) => String(part))
        .join('.')
    : '';
  const msg = String(entry.msg ?? entry.message ?? entry.type ?? '').trim();
  return [loc, msg].filter(Boolean).join(': ');
}

/** Readable message + field issues from any FastAPI error `detail`. */
export function parseApiErrorDetail(detail: unknown, fallback: string): {
  message: string;
  issues: string[];
} {
  if (typeof detail === 'string' && detail.trim()) {
    return { message: detail.trim(), issues: [detail.trim()] };
  }
  if (Array.isArray(detail)) {
    const issues = detail.map(formatIssue).filter(Boolean);
    if (issues.length > 0) {
      return {
        message: issues.length === 1 ? issues[0] : `The engine rejected ${issues.length} inputs: ${issues.join('; ')}`,
        issues,
      };
    }
  }
  if (detail && typeof detail === 'object') {
    const message = String((detail as any).message ?? (detail as any).msg ?? '').trim();
    if (message) return { message, issues: [message] };
  }
  return { message: fallback, issues: [fallback] };
}

export async function apiErrorFromResponse(resp: Response, fallback: string): Promise<ApiRequestError> {
  let contextualFallback = fallback;
  if (resp.status === 502 || resp.status === 503 || resp.status === 504) {
    contextualFallback = resp.status === 504
      ? 'The server took too long to respond. The backend may be sleeping or restarting.'
      : 'BuildWise backend is temporarily unavailable (sleeping on free tier or restarting).';
  }

  const errorData = await resp.json().catch(() => ({}));
  const parsed = parseApiErrorDetail((errorData as any)?.detail, contextualFallback);
  return new ApiRequestError(resp.status, parsed.message, parsed.issues, (errorData as any)?.detail);
}

/** Determines if an error was caused by the backend being offline, sleeping, or returning 502/503/504 */
export function isBackendUnavailableError(error: unknown): boolean {
  if (!error) return false;
  if (error instanceof ApiRequestError) {
    return error.status === 502 || error.status === 503 || error.status === 504 || error.status === 0;
  }
  const msg = String(error instanceof Error ? error.message : error).toLowerCase();
  return (
    msg.includes('failed to fetch') ||
    msg.includes('network error') ||
    msg.includes('sleeping') ||
    msg.includes('unreachable') ||
    msg.includes('502') ||
    msg.includes('503') ||
    msg.includes('504') ||
    msg.includes('gateway')
  );
}

export async function downloadFloorplanDossier(
  payload: Record<string, any>
): Promise<void> {
  const resp = await fetch(`${API_BASE_URL}/api/generate-floorplan?format=pdf`, {
    method: 'POST',
    credentials: 'include',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify(payload),
  });

  if (!resp.ok) {
    throw await apiErrorFromResponse(
      resp,
      `PDF dossier export failed with status: ${resp.status}`,
    );
  }

  const blob = await resp.blob();
  const downloadUrl = window.URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = downloadUrl;
  const typTag = payload.building_typology ? `_${payload.building_typology}` : '';
  const floorsTag = payload.floors ? `_${payload.floors}F` : '';
  link.download = `BuildWise_Architectural_Dossier${typTag}${floorsTag}.pdf`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => window.URL.revokeObjectURL(downloadUrl), 1000);
}

export async function submitSiteVision(
  request: SiteVisionRequest,
  signal?: AbortSignal
): Promise<SiteVisionResponse> {
  let resp: Response;
  try {
    resp = await fetch(`${API_BASE_URL}/api/site-vision`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(request),
      signal,
    });
  } catch (err: unknown) {
    if (signal?.aborted) throw err;
    throw new ApiRequestError(
      503,
      'BuildWise backend is currently unavailable or sleeping. Please wake up the server or retry shortly.',
      ['Backend server is offline or sleeping'],
      err
    );
  }

  if (!resp.ok) {
    throw await apiErrorFromResponse(
      resp,
      `Site vision request failed with status: ${resp.status}`,
    );
  }

  return resp.json();
}

export async function generateFloorPlan(
  request: FloorPlanRequest,
  signal?: AbortSignal
): Promise<FloorPlanResponse> {
  let resp: Response;
  try {
    resp = await fetch(`${API_BASE_URL}/api/generate-floorplan`, {
      method: 'POST',
      credentials: 'include',
      headers: {
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(request),
      signal,
    });
  } catch (err: unknown) {
    if (signal?.aborted) throw err;
    throw new ApiRequestError(
      503,
      'BuildWise backend is currently unavailable or sleeping. Please wake up the server or retry shortly.',
      ['Backend server is offline or sleeping'],
      err
    );
  }

  if (!resp.ok) {
    throw await apiErrorFromResponse(
      resp,
      `Floor plan generation failed with status: ${resp.status}`,
    );
  }

  return resp.json();
}

/**
 * Engine dry-runs for the plan's remediation options.
 *
 * The options' existence and every predicted number come from this response;
 * the advisor may word them, never change them.
 */
export async function fetchRemediationOptions(
  payload: {
    request: FloorPlanRequest;
    warnings: string[];
    plan_verdict?: string | null;
    placed_rooms?: string[];
    rotation_alternatives?: Array<Record<string, any>>;
    scheme_alternatives?: Array<Record<string, any>>;
    selected_scheme_id?: string | null;
    strategy_selected?: string | null;
    baseline?: { warning_count: number; failure_count: number; relaxation_count: number; plate_area_m2?: number | null };
    area_reconciliation?: Record<string, any> | null;
    attempted_actions?: Array<Record<string, any>>;
    plan_hash?: string;
  },
  signal?: AbortSignal,
): Promise<RemediationResponse> {
  let resp: Response;
  try {
    resp = await fetch(`${API_BASE_URL}/api/floorplan/remediation`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
      signal,
    });
  } catch (err: unknown) {
    if (signal?.aborted) throw err;
    throw new ApiRequestError(
      503,
      'BuildWise backend is currently unavailable or sleeping. Please wake up the server or retry shortly.',
      ['Backend server is offline or sleeping'],
      err
    );
  }
  if (!resp.ok) {
    throw await apiErrorFromResponse(
      resp,
      `Remediation dry-run failed with status: ${resp.status}`,
    );
  }
  return resp.json();
}

/**
 * Transactionally execute an engine-verified recommendation on the backend.
 * Returns an authoritative ExecutionReceipt proving whether the blueprint changed.
 */
export async function executeRecommendation(
  payload: {
    rec_id: string;
    strategy_id: string;
    expected_plan_hash?: string | null;
    request: FloorPlanRequest;
    patch: Record<string, any>;
    baseline?: { warning_count: number; failure_count: number; relaxation_count: number; plate_area_m2?: number | null };
    target_issue?: string | null;
    previous_plan?: Record<string, any> | null;
    attempted_actions?: Array<Record<string, any>>;
    project_id?: string | null;
    confirm_dwelling_deficit?: boolean;
  },
  signal?: AbortSignal,
): Promise<ExecutionReceipt> {
  let resp: Response;
  try {
    resp = await fetch(`${API_BASE_URL}/api/floorplan/recommendations/execute`, {
      method: 'POST',
      credentials: 'include',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
      signal,
    });
  } catch (err: unknown) {
    if (signal?.aborted) throw err;
    throw new ApiRequestError(
      503,
      'Backend unavailable while executing recommendation; previous blueprint preserved.',
      ['Backend server offline or unreachable'],
      err,
    );
  }
  if (!resp.ok) {
    throw await apiErrorFromResponse(
      resp,
      `Recommendation execution failed with status: ${resp.status}`,
    );
  }
  return resp.json();
}

/** Advisory wording for the plan's blocking reasons and measured options. */
export async function fetchPlanAdvisory(
  payload: {
    plan_hash: string;
    plan_verdict: string;
    summary_line: string;
    blocking_reasons: string[];
    warning_counts: Record<string, number>;
    options: Array<{ id: string; title: string; effect_line: string }>;
    provider?: string;
  },
  signal?: AbortSignal,
): Promise<AdvisoryResponse> {
  const resp = await fetch(`${API_BASE_URL}/api/floorplan/advisory`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
    signal,
  });
  if (!resp.ok) {
    throw await apiErrorFromResponse(
      resp,
      `Advisor unavailable (HTTP ${resp.status})`,
    );
  }
  return resp.json();
}


export async function downloadPdfReport(
  payloadOrAnalysis: ReportRequestPayload | AnalysisResponse,
  floorplanData?: FloorPlanResponse | null
): Promise<void> {
  const isUnified = 'analysis_data' in payloadOrAnalysis;
  const analysisData = isUnified ? payloadOrAnalysis.analysis_data : payloadOrAnalysis;
  const siteVision = isUnified
    ? (payloadOrAnalysis.site_vision ?? null)
    : (payloadOrAnalysis.site_vision ?? null);
  const floorPlan = isUnified
    ? (payloadOrAnalysis.floor_plan ?? null)
    : (floorplanData ?? payloadOrAnalysis.floorplan ?? null);

  const requestBody = {
    analysis_data: analysisData,
    site_vision: siteVision,
    floor_plan: floorPlan,
  };

  const resp = await fetch(`${API_BASE_URL}/api/report`, {
    method: 'POST',
    credentials: 'include',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify(requestBody),
  });

  if (!resp.ok) {
    throw await apiErrorFromResponse(
      resp,
      `Report generation failed with status: ${resp.status}`,
    );
  }

  const blob = await resp.blob();
  const downloadUrl = window.URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = downloadUrl;
  const lat = analysisData.coordinates?.latitude != null ? analysisData.coordinates.latitude.toFixed(2) : '0.00';
  const lon = analysisData.coordinates?.longitude != null ? analysisData.coordinates.longitude.toFixed(2) : '0.00';
  link.download = `BuildWise_Report_${lat}_${lon}.pdf`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => window.URL.revokeObjectURL(downloadUrl), 1000);
}

export async function parseRequirements(
  requirementsText: string,
  aiProvider?: string,
  signal?: AbortSignal
): Promise<ExtractedClientConstraints> {
  try {
    const body: Record<string, string> = { requirements_text: requirementsText };
    if (aiProvider) body.ai_provider = aiProvider;
    const resp = await fetch(`${API_BASE_URL}/api/parse-requirements`, {
      method: 'POST',
      credentials: 'include',
      headers: {
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(body),
      signal,
    });

    if (resp.ok) {
      return await resp.json();
    }
  } catch {
    // Network or server error: fall through to client-side fallback
  }

  // Client-side fallback if backend unreachable
  return parseRequirementsClientFallback(requirementsText);
}

export function parseRequirementsClientFallback(text: string): ExtractedClientConstraints {
  const clean = text.toLowerCase();

  // Bedroom count
  const bedMatch = clean.match(/(\d+)\s*(?:bhk|bed|bedroom|br)/);
  let bedCount = bedMatch ? parseInt(bedMatch[1], 10) : 2;
  bedCount = Math.max(1, Math.min(6, bedCount));

  // Bathroom count
  const bathMatch = clean.match(/(\d+)\s*(?:bath|bathroom|toilet|wc)/);
  let bathCount = bathMatch ? parseInt(bathMatch[1], 10) : (bedCount >= 2 ? 2 : 1);
  if (clean.includes('powder room') || clean.includes('powder') || clean.includes('guest toilet')) {
    bathCount += 1;
  }
  bathCount = Math.max(1, Math.min(6, bathCount));

  // Specialized spaces
  const spaces: string[] = [];
  if (clean.includes('office') || clean.includes('wfh') || clean.includes('work from home')) spaces.push('home_office');
  if (clean.includes('study') || clean.includes('library')) spaces.push('study');
  if ((clean.includes('pooja') || clean.includes('puja') || clean.includes('mandir')) && !clean.includes('no puja') && !clean.includes('no pooja')) spaces.push('pooja_room');
  if (clean.includes('powder') || clean.includes('guest bath')) spaces.push('powder_room');
  if (clean.includes('utility') || clean.includes('laundry') || clean.includes('wash area')) spaces.push('utility_room');
  if (clean.includes('servant') || clean.includes('maid')) spaces.push('servant_room');
  if (clean.includes('gym') || clean.includes('fitness')) spaces.push('gym');
  if (clean.includes('theatre') || clean.includes('theater')) spaces.push('home_theatre');
  if ((clean.includes('balcony') || clean.includes('deck')) && !clean.includes('no balcony')) spaces.push('balcony');
  if (clean.includes('terrace')) spaces.push('terrace');
  if (clean.includes('open kitchen')) spaces.push('open_kitchen');

  const adjacencies: { room_a: string; room_b: string; relationship: 'connected' | 'adjacent' | 'separated' }[] = [];
  if (spaces.includes('open_kitchen') || clean.includes('open kitchen')) {
    adjacencies.push({ room_a: 'kitchen', room_b: 'dining', relationship: 'connected' });
  }

  const orientations: { space: string; preferred_facing: 'North' | 'East' | 'South' | 'West' | 'North-East' | 'South-East' | 'South-West' | 'North-West' }[] = [];
  if (clean.includes('north') && (clean.includes('study') || clean.includes('office'))) {
    orientations.push({ space: 'study', preferred_facing: 'North' });
  }
  if (clean.includes('east') && clean.includes('kitchen')) {
    orientations.push({ space: 'kitchen', preferred_facing: 'East' });
  }

  return {
    target_bedroom_count: bedCount,
    target_bathroom_count: bathCount,
    specialized_spaces: Array.from(new Set(spaces)),
    spatial_adjacencies: adjacencies,
    orientation_preferences: orientations,
    explicit_exclusions: clean.includes('no puja') ? ['no_pooja'] : [],
    raw_notes: text,
    extraction_source: 'regex_fallback',
  };
}

/**
 * Requests AI-powered architectural review and plan warning analysis for a generated floor plan.
 * Categorizes warnings into 7 standard categories, explains root causes, groups related issues,
 * and provides prioritized action recommendations.
 */
export async function fetchBlueprintAIAnalysis(
  payload: BlueprintAIAnalysisRequest,
  signal?: AbortSignal,
): Promise<BlueprintAIAnalysisResponse> {
  const url = `${API_BASE_URL}/api/floorplan/ai-analysis`;
  const response = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
    credentials: 'include',
    signal,
  });

  if (!response.ok) {
    throw await apiErrorFromResponse(
      response,
      `Blueprint AI analysis failed with HTTP ${response.status}`
    );
  }

  return response.json();
}

/**
 * Re-run the Intelligent Design Validation Engine on a floor plan without
 * regenerating geometry. Supports bounded requirement overrides.
 */
export async function validateFloorPlan(
  payload: ValidateFloorPlanRequest,
  signal?: AbortSignal,
): Promise<DesignValidationReport> {
  const url = `${API_BASE_URL}/api/floorplan/validate`;
  const response = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
    credentials: 'include',
    signal,
  });

  if (!response.ok) {
    throw await apiErrorFromResponse(
      response,
      `Design validation failed with HTTP ${response.status}`
    );
  }

  return response.json();
}
