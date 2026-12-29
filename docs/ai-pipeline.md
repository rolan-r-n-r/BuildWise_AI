# AI Pipeline & Adapter Architecture

Architecture of the BuildWise AI reasoning layer (`backend/app/ai/`, `backend/app/services/ai_crypto.py`, `backend/app/services/ai_narrative.py`, and `backend/app/services/blueprint_ai_advisor.py`).

## Table of Contents

- [Design Principle: Deterministic Core, Advisory AI](#design-principle-deterministic-core-advisory-ai)
- [Hybrid Execution Resolver (`execution_resolver.py`)](#hybrid-execution-resolver-execution_resolverpy)
- [Provider Adapters](#provider-adapters)
- [BYOK Security & SSRF Protection](#byok-security--ssrf-protection)
- [Prompts & Narrative Boundary](#prompts--narrative-boundary)
- [Spatial & Planning AI Modules](#spatial--planning-ai-modules)
- [Fallback Matrix](#fallback-matrix)

---

## Design Principle: Deterministic Core, Advisory AI

BuildWise AI strictly separates **verified engineering numbers** from **AI language generation**:

1. **Deterministic Core:** MCDA scoring, slope bands, IS 1893 seismic zones, GloFAS flood discharge, CPWD cost estimates, Vastu scoring, and all floorplan geometry are computed deterministically without LLMs.
2. **AI Reasoning Layer:** Interprets deterministic data to write engineering summaries, parse client briefs into room constraints, review layouts, explain blocking warnings, and word remediation explanations.
3. **Hard Boundary & Fallback:** Any numeric/score/cost/seismic claim injected into narrative text is stripped by `services/ai_narrative.py`, and geometry fields are stripped from parsed LLM constraints by `validation_gate.sanitize_llm_constraints()`. Failures fall back transparently to deterministic logic.

---

## Hybrid Execution Resolver (`execution_resolver.py`)

`ExecutionResolver.resolve_plan(user, requested_provider, requested_model)` determines whether each request runs on the built-in deterministic engine or a user's BYOK provider:

1. **Anonymous requests:** Always resolve to `deterministic` (except in non-production dev environments when `GROQ_API_KEY` or `GEMINI_API_KEY` is explicitly configured).
2. **Authenticated requests:** Reads the user's `user_ai_preferences` and `user_ai_credentials`. If a connected BYOK credential exists, it is decrypted in memory with AES-256-GCM (bound to `user_id` and `provider`) and passed to `get_ai_adapter()`.
3. **Automatic Degradation:** Missing keys, `invalid_key` status, decryption errors, timeouts, rate limits (`429`), or malformed outputs fall back to `MockExplanationAdapter` and mark `fallback_used = true` with an explicit `fallback_reason`. Credential failures update the stored credential status to `invalid_key`; rate limits mark `rate_limited`.

Every AI-backed workflow (`feasibility_analysis`, `room_program_synthesis`, `requirements_parsing`, `floorplan_advisory`, `floorplan_remediation`, `layout_critic`, `placement_reasoner`) has full deterministic support.

---

## Provider Adapters

All adapters extend `BaseExplanationAdapter` (`backend/app/ai/base_adapter.py`) and are instantiated via `app.ai.get_ai_adapter(provider, api_key, model, base_url)`:

| Provider Key | Class & File | Default Model | Supported / Fallback Models |
| :--- | :--- | :--- | :--- |
| `mock` / `deterministic` | `MockExplanationAdapter` (`mock_adapter.py`) | `built-in-rules` | Local deterministic rules, zero API keys, zero network. |
| `groq` | `GroqExplanationAdapter` (`groq_adapter.py`) | `settings.GROQ_MODEL` (`openai/gpt-oss-120b` in `config.py`; `llama-3.3-70b-versatile` in `.env.example` / adapter default) | `llama-3.3-70b-versatile`, `llama-3.1-8b-instant`, `llama-3.1-70b-versatile`, `mixtral-8x7b-32768` (also prioritizes live discovered models). |
| `gemini` | `GeminiExplanationAdapter` (`gemini_adapter.py`) | `gemini-2.5-flash` | Validation catalog (`SUPPORTED_GEMINI_MODELS`): `gemini-2.5-flash`, `gemini-2.5-flash-lite`, `gemini-2.0-flash`, `gemini-2.5-pro`. Runtime fallback loop also tries `gemini-flash-latest`. Converts Pydantic schema to Gemini `responseSchema`. |
| `openai` | `OpenAIExplanationAdapter` (`openai_adapter.py`) | `gpt-4o-mini` | `gpt-4o-mini`, `gpt-4o`, `gpt-4-turbo`, `gpt-3.5-turbo` (plus live `gpt-4*`/`gpt-3.5*`/`o1*`/`o3*`). |
| `anthropic` | `AnthropicExplanationAdapter` (`anthropic_adapter.py`) | `claude-3-5-haiku-20241022` | `claude-3-5-haiku-20241022`, `claude-3-5-sonnet-20241022`, `claude-3-haiku-20240307`. |
| `ollama` | `OllamaExplanationAdapter` (`ollama_adapter.py`) | Configured / discovered | `llama3:latest`, `mistral:latest`, `qwen2.5:latest`, `phi3:latest` (calls `{base_url}/api/tags` and generation endpoint). |

---

## BYOK Security & SSRF Protection

- **Encryption at Rest (`backend/app/services/ai_crypto.py`):** Keys are sanitized (stripping whitespace, quotes, invisible Unicode chars, and leading `Bearer ` prefixes) and encrypted with **AES-256-GCM** using a 256-bit key derived from `AI_CREDENTIAL_ENCRYPTION_KEY` via domain-separated SHA-256 (`buildwise-byok-encryption-v1`), bound to the user ID and provider name as associated context. Only masked `key_hint` values are returned to clients.
- **SSRF Validation (`backend/app/ai/ssrf.py`):** Custom `ollama` base URLs are validated with `validate_outbound_url()` before making outbound validation or inference calls, blocking cloud metadata endpoints and unauthorized private networks.
- **Error Classification (`backend/app/ai/errors.py`):** Maps provider HTTP/network exceptions into typed `ProviderErrorCode` values (`invalid_key`, `rate_limited`, etc.) without leaking credentials.

---

## Prompts & Narrative Boundary

- **System Prompt (`backend/app/ai/prompts.py`):** `CIVIL_ENGINEER_SYSTEM_PROMPT` instructs the model to respect the already-certified deterministic dossier (suitability score, CPWD cost schedule, IS 1893 seismic zone, measured slope, orientation), reflect project storeys/typology/client brief, and return strict JSON only.
- **User Prompt Builder:** `build_rich_site_analysis_prompt()` passes the complete certified site metrics and top 8 severity-ranked recommendations.
- **Narrative Sanitizer (`backend/app/services/ai_narrative.py`):** `sanitize_narrative()`, `sanitize_narrative_list()`, and `sanitize_structured_narrative()` remove any currency/score/rate/seismic-zone claims from LLM text before returning it. Redactions are recorded in `ai_metadata.narrative_redactions`, and `ai_metadata.narrative_class` is set to `"advisory_non_certified"`.

---

## Spatial & Planning AI Modules

| Module | Role | Caching / Guard |
| :--- | :--- | :--- |
| `ai/blueprint_program.py` | Synthesizes a `RoomProgram` from project parameters and client notes before the solver runs. | Deterministic fallback programs (`FALLBACK_PROGRAMS`). |
| `ai/requirements_parser.py` | Parses free-text client notes into `ExtractedClientConstraints` (`POST /api/parse-requirements`). | Strips geometry fields; deterministic regex fallback (`parse_client_requirements_fallback`). |
| `ai/placement_reasoner.py` | Optional pre-solver placement reasoning (`temperature=0`) mapping room types to depth bands and zones. | Never trusted raw — validated and repaired by `app/placement/validator.py`. |
| `ai/layout_critic.py` | Post-solve architectural sanity review checking central wet rooms, strip rooms (< 2.4 m), exterior walls, and private through-traffic. | Thread-safe LRU cache (`max=256`, TTL `3600s`) keyed on SHA-256 of rounded layout geometry. |
| `ai/floorplan_advisor.py` | Writes plain-language `advisory_non_certified` text explaining why a plan failed and what measured remediation options change (`POST /api/floorplan/advisory`). Supports optional `GROQ_ADVISOR_MODEL` override. | Thread-safe LRU cache (`max=64`), `7.0s` timeout; strips digits, storey labels, and outcome promises. |
| `services/blueprint_ai_advisor.py` | Categorizes blueprint warnings into 7 categories (`Critical Issues`, `Structural & Engineering`, `Building Code & Compliance`, `Architectural & Layout`, `Space & Dimension`, `Circulation & Accessibility`, `Optimization Opportunities`), groups root causes, and outputs prioritized actions (`POST /api/floorplan/ai-analysis`). | Thread-safe LRU cache (`max=128`, TTL `3600s`); instant `DeterministicWarningAnalyzer` fallback. |

---

## Fallback Matrix

| Failure Mode | System Behavior | Response Signal |
| :--- | :--- | :--- |
| Missing key / anonymous user | Runs built-in deterministic engine | `execution_mode="deterministic"`, `provider_used="deterministic_engine"` (or `"mock"`) |
| Invalid key / `401` / `403` | Marks credential `invalid_key` and falls back | `fallback_used=true`, `fallback_reason` set |
| Rate limited (`429`) / timeout / `5xx` | Marks `rate_limited` (on `429`) and falls back | `fallback_used=true`, warning appended |
| Malformed JSON or Pydantic `ValidationError` | Discards LLM output and returns deterministic fallback | `provider_used="mock_fallback_validation_error"` |
| Advisor timeout or missing key | Leaves deterministic remediation summary authoritative | `narrative=null`, disclosed `meta.fallback_reason` |

---

[← Previous: Backend API Reference](backend-api.md) | [Next: Blueprint Engine →](blueprint-engine.md)
