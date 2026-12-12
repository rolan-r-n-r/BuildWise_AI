import { env } from '../config/env';

export interface BackendStatus {
  status: string;
  groq: boolean;
  gemini: boolean;
  openai?: boolean;
  anthropic?: boolean;
  ollama?: boolean;
  default_provider: string;
  deterministic_engine?: boolean;
  byok_supported?: boolean;
  user_configured_providers?: string[];
  user_preferred_provider?: string;
  user_preferred_model?: string;
  configured_models?: Record<string, string>;
}

/**
 * Checks server health and which LLM providers have API keys configured.
 */
export async function fetchBackendStatus(): Promise<BackendStatus> {
  const resp = await fetch(`${env.VITE_API_URL}/api/status`, {
    credentials: 'include',
  });
  if (!resp.ok) {
    throw new Error(`Failed to fetch backend status: ${resp.status}`);
  }
  return resp.json();
}
