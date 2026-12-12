import type { AnalysisRequest, AnalysisResponse } from './types';
import { env } from '../config/env';
import { apiErrorFromResponse } from './api';
export { fetchBackendStatus, type BackendStatus } from './backendStatus';

export interface FeasibilityResult {
  data: AnalysisResponse;
  fallbackTriggered: boolean;
  fallbackReason?: string;
}

/**
 * Dispatches feasibility analysis request to the secure backend proxy
 */
export async function generateFeasibilityReport(
  request: AnalysisRequest,
  signal?: AbortSignal
): Promise<FeasibilityResult> {
  let resp: Response;
  try {
    resp = await fetch(`${env.VITE_API_URL}/api/analyze`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
      },
      credentials: 'include',
      body: JSON.stringify(request),
      signal,
    });
  } catch (err: unknown) {
    if (signal?.aborted) throw err;
    throw new Error(
      'BuildWise backend is currently sleeping or unreachable. Please wake up the server or retry shortly.'
    );
  }

  if (!resp.ok) {
    throw await apiErrorFromResponse(resp, `Analysis request failed with status: ${resp.status}`);
  }

  const data: AnalysisResponse = await resp.json();
  const providerUsed = String(data.ai_metadata?.provider_used || '').toLowerCase();
  const executionMode = String(data.ai_metadata?.execution_mode || '').toLowerCase();
  const isDeterministicRequest =
    !request.ai_provider || request.ai_provider === 'mock' || request.ai_provider === 'deterministic';
  const fallbackTriggered = Boolean(
    data.ai_metadata?.fallback_used ||
    (!isDeterministicRequest &&
      (providerUsed.includes('mock_fallback') ||
        providerUsed.includes('deterministic_fallback') ||
        executionMode === 'deterministic'))
  );
  const fallbackReason = data.ai_metadata?.fallback_reason;

  return {
    data,
    fallbackTriggered,
    fallbackReason,
  };
}
