/**
 * AIProviderSettingsModal.tsx — Apple HIG-grade AI Provider BYOK Management Modal.
 * Allows users to view, validate, connect, configure, and disconnect AI providers.
 * Enforces zero-key deterministic availability while providing secure user credential management.
 */
import React, { useState, useEffect, useRef, useCallback } from 'react';
import { Icon, type IconName } from './Icon';
import {
  fetchSupportedProviders,
  fetchUserAIConfig,
  validateProviderCredential,
  connectProvider,
  disconnectProvider,
  updateAIPreference,
  type ProviderCatalogItem,
  type UserAICredentialSummary,
  type UserAIConfigResponse,
} from '../services/aiProviderApi';

interface AIProviderSettingsModalProps {
  isOpen: boolean;
  onClose: () => void;
  onConfigChanged?: (preferredProvider: string, preferredModel?: string) => void;
}

function sanitizeApiKeyInput(val: string): string {
  if (!val) return '';
  // Strip whitespace, including zero-width spaces, BOM, and non-breaking spaces
  let cleaned = val.replace(/^[\s\u200B\uFEFF\u200E\u200F\u00A0]+|[\s\u200B\uFEFF\u200E\u200F\u00A0]+$/g, '');
  // Strip surrounding single or double quotes
  if ((cleaned.startsWith('"') && cleaned.endsWith('"')) || (cleaned.startsWith("'") && cleaned.endsWith("'"))) {
    cleaned = cleaned.slice(1, -1).trim();
  }
  // Strip redundant 'Bearer ' prefix
  if (cleaned.toLowerCase().startsWith('bearer ')) {
    cleaned = cleaned.slice(7).trim();
    if ((cleaned.startsWith('"') && cleaned.endsWith('"')) || (cleaned.startsWith("'") && cleaned.endsWith("'"))) {
      cleaned = cleaned.slice(1, -1).trim();
    }
  }
  return cleaned;
}

function isMaskedKey(val: string): boolean {
  if (!val) return true;
  const trimmed = val.trim();
  if (!trimmed) return true;
  if (/^[\u2022\u25cf*.\s]+$/.test(trimmed)) return true;
  if (trimmed.includes('...') || trimmed.includes('•••') || trimmed.includes('●●●') || trimmed.includes('***')) return true;
  return false;
}

export const AIProviderSettingsModal: React.FC<AIProviderSettingsModalProps> = ({
  isOpen,
  onClose,
  onConfigChanged,
}) => {
  const modalRef = useRef<HTMLDivElement>(null);
  const [catalog, setCatalog] = useState<ProviderCatalogItem[]>([]);
  const [config, setConfig] = useState<UserAIConfigResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Active provider being edited/configured
  const [editingProvider, setEditingProvider] = useState<ProviderCatalogItem | null>(null);
  const [apiKeyInput, setApiKeyInput] = useState<string>('');
  const [showApiKey, setShowApiKey] = useState<boolean>(false);
  const [selectedModel, setSelectedModel] = useState<string>('');
  const [baseUrlInput, setBaseUrlInput] = useState<string>('');

  // Validation & Saving states
  const [isValidating, setIsValidating] = useState<boolean>(false);
  const [validationResult, setValidationResult] = useState<{ valid: boolean; message: string; available_models?: string[] } | null>(null);
  const [isSaving, setIsSaving] = useState<boolean>(false);
  const [isDisconnecting, setIsDisconnecting] = useState<string | null>(null);
  const [confirmDisconnect, setConfirmDisconnect] = useState<string | null>(null);

  // Load catalog and current config
  const loadData = useCallback(async (): Promise<UserAIConfigResponse | null> => {
    setLoading(true);
    setErrorMsg(null);
    let userConf: UserAIConfigResponse | null = null;
    try {
      const cat = await fetchSupportedProviders().catch(() => []);
      setCatalog(cat);
      try {
        userConf = await fetchUserAIConfig();
        setConfig(userConf);
      } catch {
        // User is a guest or not yet authenticated; catalog still operates deterministically
        setConfig(null);
      }
    } catch (err: any) {
      setErrorMsg(err.message || 'Failed to load AI provider settings.');
    } finally {
      setLoading(false);
    }
    return userConf;
  }, []);

  useEffect(() => {
    if (isOpen) {
      loadData();
      setEditingProvider(null);
      setValidationResult(null);
    }
  }, [isOpen, loadData]);

  // Focus trap & Escape key
  useEffect(() => {
    if (!isOpen) return;
    modalRef.current?.focus();
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        if (editingProvider) {
          setEditingProvider(null);
        } else if (confirmDisconnect) {
          setConfirmDisconnect(null);
        } else {
          onClose();
        }
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [isOpen, editingProvider, confirmDisconnect, onClose]);

  // Body scroll lock
  useEffect(() => {
    if (!isOpen) return;
    const original = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => {
      document.body.style.overflow = original;
    };
  }, [isOpen]);

  if (!isOpen) return null;

  const handleStartConfigure = (provider: ProviderCatalogItem) => {
    setEditingProvider(provider);
    setValidationResult(null);
    setApiKeyInput('');
    setShowApiKey(false);

    const cred = config?.configured_providers.find((c) => c.provider === provider.id);
    setSelectedModel(cred?.selected_model || provider.models[0] || '');
    setBaseUrlInput(cred?.base_url || (provider.id === 'ollama' ? 'http://localhost:11434' : ''));
  };

  const handleValidate = async (overrideKey?: string) => {
    if (!editingProvider) return;
    const rawKey = typeof overrideKey === 'string' ? overrideKey : apiKeyInput;
    const cleaned = sanitizeApiKeyInput(rawKey);
    const isMaskedOrEmpty = isMaskedKey(cleaned);
    const keyToTest = isMaskedOrEmpty ? undefined : cleaned;
    if (!keyToTest && editingProvider.requires_api_key && !getProviderCred(editingProvider.id)) {
      setValidationResult({ valid: false, message: 'Please enter an API key to test connection.' });
      return;
    }

    setIsValidating(true);
    setValidationResult(null);
    try {
      const res = await validateProviderCredential({
        provider: editingProvider.id,
        api_key: keyToTest,
        base_url: baseUrlInput.trim() || undefined,
        model: selectedModel,
      });
      setValidationResult({ valid: res.valid, message: res.message, available_models: res.available_models });
      if (res.available_models && res.available_models.length > 0) {
        if (!selectedModel || !res.available_models.includes(selectedModel)) {
          setSelectedModel(res.available_models[0]);
        }
      }
      return res;
    } catch (err: any) {
      setValidationResult({ valid: false, message: err.message || 'Validation request failed.' });
      return null;
    } finally {
      setIsValidating(false);
    }
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editingProvider) return;

    const cleaned = sanitizeApiKeyInput(apiKeyInput);
    const isMaskedOrEmpty = isMaskedKey(cleaned);
    const keyToSave = isMaskedOrEmpty ? undefined : cleaned;

    const cred = config?.configured_providers.find((c) => c.provider === editingProvider.id);
    if (!cred && editingProvider.requires_api_key && !keyToSave) {
      setValidationResult({ valid: false, message: 'Please enter an API key to connect this provider.' });
      return;
    }

    setIsSaving(true);
    setValidationResult(null);
    try {
      let modelToSave = selectedModel;
      if (validationResult?.available_models && validationResult.available_models.length > 0) {
        if (!modelToSave || !validationResult.available_models.includes(modelToSave)) {
          modelToSave = validationResult.available_models[0];
          setSelectedModel(modelToSave);
        }
      }

      const saved = await connectProvider({
        provider: editingProvider.id,
        api_key: keyToSave,
        base_url: baseUrlInput.trim() || undefined,
        selected_model: modelToSave || undefined,
        validate_first: Boolean(keyToSave || (editingProvider.id === 'ollama' && baseUrlInput.trim())),
      });
      try {
        await updateAIPreference({
          preferred_provider: editingProvider.id,
          preferred_model: saved.selected_model || modelToSave || null,
          fallback_to_deterministic: true,
        });
      } catch (prefErr) {
        console.warn('Could not set preferred provider after save', prefErr);
      }
      await loadData();
      setEditingProvider(null);
      if (onConfigChanged) {
        onConfigChanged(editingProvider.id, saved.selected_model || modelToSave);
      }
    } catch (err: any) {
      setValidationResult({ valid: false, message: err.message || 'Failed to save configuration.' });
    } finally {
      setIsSaving(false);
    }
  };

  const handleDisconnect = async (providerId: string) => {
    setIsDisconnecting(providerId);
    try {
      await disconnectProvider(providerId);
      const updated = await loadData();
      setConfirmDisconnect(null);
      if (onConfigChanged) {
        const nextPref = updated?.preference?.preferred_provider || 'deterministic';
        const nextModel =
          nextPref === 'deterministic' ? undefined : updated?.preference?.preferred_model || undefined;
        onConfigChanged(nextPref, nextModel);
      }
    } catch (err: any) {
      setErrorMsg(err.message || 'Failed to disconnect provider.');
    } finally {
      setIsDisconnecting(null);
    }
  };

  const handleSetPreferred = async (providerId: string, model?: string) => {
    try {
      await updateAIPreference({
        preferred_provider: providerId,
        preferred_model: model || null,
        fallback_to_deterministic: true,
      });
      await loadData();
      if (onConfigChanged) {
        onConfigChanged(providerId, model);
      }
    } catch (err: any) {
      setErrorMsg(err.message || 'Failed to update preferred provider.');
    }
  };

  const getProviderCred = (providerId: string): UserAICredentialSummary | undefined => {
    return config?.configured_providers.find((c) => c.provider === providerId);
  };

  const preferredProvider = config?.preference?.preferred_provider || 'deterministic';

  const mapIconName = (raw: string): IconName => {
    switch (raw) {
      case 'shield':
        return 'shield-check';
      case 'zap':
        return 'zap';
      case 'sparkles':
        return 'sparkles';
      case 'cpu':
        return 'cpu';
      case 'server':
        return 'server';
      default:
        return 'settings';
    }
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="byok-settings-title"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
      className="fixed inset-0 z-[1250] flex items-center justify-center p-4 bg-black/55 select-none"
    >
      <div
        ref={modalRef}
        tabIndex={-1}
        className="w-full max-w-[620px] vibrancy-panel rounded-[16px] border border-[var(--panel-border-color)] shadow-2xl p-6 relative overflow-hidden animate-in fade-in zoom-in-95 duration-150 outline-none max-h-[90vh] flex flex-col"
      >
        {/* Header */}
        <div className="flex items-center justify-between pb-4 border-b border-[var(--hairline)] shrink-0">
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-[9px] bg-[var(--accent-tint)] text-[var(--accent-ink)] border border-[var(--accent)]/25 flex items-center justify-center">
              <Icon name="key" size={17} />
            </div>
            <div>
              <h2 id="byok-settings-title" className="text-[16px] font-bold text-[var(--text-1)]">
                AI Provider Management (BYOK)
              </h2>
              <p className="text-[12px] text-[var(--text-2)]">
                Connect your personal API keys or use the built-in deterministic engine.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close AI Settings"
            className="w-8 h-8 rounded-[9px] border border-[var(--hairline)] bg-[var(--surface-secondary)] text-[var(--text-2)] hover:text-[var(--text-1)] hover:bg-[var(--fill-hover)] flex items-center justify-center transition-colors cursor-pointer"
          >
            <Icon name="x" size={16} />
          </button>
        </div>

        {/* Error notification banner */}
        {errorMsg && (
          <div className="mt-3 p-3 rounded-[9px] bg-[var(--semantic-red)]/10 border border-[var(--semantic-red)]/30 text-[var(--semantic-red-ink)] text-[12px] flex items-center justify-between shrink-0">
            <span>{errorMsg}</span>
            <button
              type="button"
              onClick={() => setErrorMsg(null)}
              className="text-[var(--semantic-red-ink)] font-bold ml-2 cursor-pointer"
            >
              ×
            </button>
          </div>
        )}

        {/* Content Area */}
        <div className="overflow-y-auto pr-1 py-4 flex-1 scrollbar-apple space-y-4">
          {loading ? (
            <div className="py-12 flex flex-col items-center justify-center gap-3 text-[var(--text-3)]">
              <span className="w-6 h-6 border-2 border-[var(--hairline)] border-t-[var(--accent)] rounded-full animate-spin" />
              <span className="text-[12px]">Loading providers and security credentials...</span>
            </div>
          ) : editingProvider ? (
            /* Configure / Connect Provider Form */
            <form onSubmit={handleSave} className="space-y-4 animate-in fade-in duration-150">
              <div className="flex items-center gap-3 p-3.5 bg-[var(--surface-secondary)] rounded-[12px] border border-[var(--hairline)]">
                <div className="w-8 h-8 rounded-lg bg-[var(--fill)] flex items-center justify-center text-[var(--accent)] shrink-0">
                  <Icon name={mapIconName(editingProvider.icon)} size={16} />
                </div>
                <div className="min-w-0 flex-1">
                  <h3 className="text-[14px] font-bold text-[var(--text-1)]">{editingProvider.name}</h3>
                  <p className="text-[11px] text-[var(--text-2)]">{editingProvider.description}</p>
                </div>
              </div>

              {/* API Key Input */}
              {editingProvider.requires_api_key && (
                <div className="space-y-1.5">
                  <div className="flex items-center justify-between">
                    <label
                      htmlFor="byok-api-key"
                      className="text-[12px] font-semibold text-[var(--text-1)]"
                    >
                      API Key {getProviderCred(editingProvider.id) && '(Leave blank to keep existing key)'}
                    </label>
                    {getProviderCred(editingProvider.id) && (
                      <span className="text-[11px] font-mono text-[var(--text-2)]">
                        Current: {getProviderCred(editingProvider.id)?.key_hint}
                      </span>
                    )}
                  </div>
                  <div className="relative">
                    <input
                      id="byok-api-key"
                      name="byok_vault_key_input"
                      type={showApiKey ? 'text' : 'password'}
                      value={apiKeyInput}
                      onChange={(e) => setApiKeyInput(e.target.value)}
                      onPaste={(e) => {
                        e.preventDefault();
                        const rawPasted = e.clipboardData.getData('text');
                        const cleaned = sanitizeApiKeyInput(rawPasted);
                        if (cleaned) {
                          setApiKeyInput(cleaned);
                        }
                      }}
                      placeholder={
                        getProviderCred(editingProvider.id)
                          ? 'Leave empty to keep saved key, or paste new key...'
                          : `Paste your ${editingProvider.name} API key...`
                      }
                      autoComplete="new-password"
                      data-lpignore="true"
                      data-1p-ignore="true"
                      data-form-type="other"
                      className="w-full h-9 px-3 pr-10 text-[13px] font-mono bg-[var(--input-bg)] border border-[var(--hairline-strong)] rounded-[9px] text-[var(--text-1)] focus:outline-none focus:ring-2 focus:ring-[var(--accent)]/40 transition-colors"
                    />
                    <button
                      type="button"
                      onClick={() => setShowApiKey(!showApiKey)}
                      aria-label={showApiKey ? 'Hide API key' : 'Show API key'}
                      className="absolute right-2.5 top-1/2 -translate-y-1/2 p-1 text-[var(--text-3)] hover:text-[var(--text-1)] transition-colors cursor-pointer"
                    >
                      <Icon name={showApiKey ? 'eye-off' : 'eye'} size={15} />
                    </button>
                  </div>
                  <p className="text-[11px] text-[var(--text-3)]">
                    Encrypted at rest using AES-256-GCM. Keys are decrypted only server-side during authorized execution.
                  </p>
                </div>
              )}

              {/* Base URL Input for Ollama / Self-hosted */}
              {editingProvider.supports_custom_url && (
                <div className="space-y-1.5">
                  <label htmlFor="byok-base-url" className="text-[12px] font-semibold text-[var(--text-1)]">
                    Ollama Endpoint URL
                  </label>
                  <input
                    id="byok-base-url"
                    type="url"
                    value={baseUrlInput}
                    onChange={(e) => setBaseUrlInput(e.target.value)}
                    placeholder="http://localhost:11434"
                    className="w-full h-9 px-3 text-[13px] font-mono bg-[var(--input-bg)] border border-[var(--hairline-strong)] rounded-[9px] text-[var(--text-1)] focus:outline-none focus:ring-2 focus:ring-[var(--accent)]/40 transition-colors"
                  />
                  <p className="text-[11px] text-[var(--text-3)]">
                    Local instances use http://localhost:11434. In production, use a public HTTPS tunnel (e.g. ngrok).
                  </p>
                </div>
              )}

              {/* Model Selection Dropdown */}
              <div className="space-y-1.5">
                <label htmlFor="byok-model-select" className="text-[12px] font-semibold text-[var(--text-1)]">
                  Preferred Model
                </label>
                <select
                  id="byok-model-select"
                  value={selectedModel}
                  onChange={(e) => setSelectedModel(e.target.value)}
                  className="w-full h-9 px-3 text-[13px] bg-[var(--input-bg)] border border-[var(--hairline-strong)] rounded-[9px] text-[var(--text-1)] focus:outline-none focus:ring-2 focus:ring-[var(--accent)]/40 transition-colors cursor-pointer"
                >
                  {Array.from(new Set([
                    ...(validationResult?.available_models || []),
                    ...(editingProvider.models || []),
                    ...(selectedModel ? [selectedModel] : [])
                  ])).filter(Boolean).map((m) => (
                    <option key={m} value={m}>
                      {m}
                    </option>
                  ))}
                </select>
              </div>

              {/* Validation Feedback */}
              {validationResult && (
                <div
                  className={`p-3 rounded-[9px] text-[12px] flex items-start gap-2 ${validationResult.valid
                    ? 'bg-[var(--semantic-green)]/10 border border-[var(--semantic-green)]/30 text-[var(--semantic-green-ink)]'
                    : 'bg-[var(--semantic-red)]/10 border border-[var(--semantic-red)]/30 text-[var(--semantic-red-ink)]'
                    }`}
                >
                  <Icon
                    name={validationResult.valid ? 'check-circle' : 'alert-triangle'}
                    size={15}
                    className="shrink-0 mt-0.5"
                  />
                  <span>{validationResult.message}</span>
                </div>
              )}

              {/* Form Action Buttons */}
              <div className="flex items-center gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => handleValidate()}
                  disabled={
                    isValidating ||
                    (editingProvider.requires_api_key && !apiKeyInput.trim() && !getProviderCred(editingProvider.id))
                  }
                  className="px-3.5 h-9 rounded-[9px] border border-[var(--hairline)] bg-[var(--surface-secondary)] hover:bg-[var(--fill-hover)] text-[12px] font-semibold text-[var(--text-1)] flex items-center gap-1.5 transition-colors cursor-pointer disabled:opacity-40"
                >
                  {isValidating ? (
                    <>
                      <span className="w-3.5 h-3.5 border-2 border-[var(--text-3)] border-t-transparent rounded-full animate-spin" />
                      <span>Verifying...</span>
                    </>
                  ) : (
                    <>
                      <Icon name="refresh" size={13} />
                      <span>Test Connection</span>
                    </>
                  )}
                </button>

                <div className="flex-1" />

                <button
                  type="button"
                  onClick={() => setEditingProvider(null)}
                  className="px-3.5 h-9 rounded-[9px] text-[12px] font-medium text-[var(--text-2)] hover:bg-[var(--fill)] transition-colors cursor-pointer"
                >
                  Cancel
                </button>

                <button
                  type="submit"
                  disabled={isSaving}
                  className="px-4 h-9 rounded-[9px] bg-[var(--accent)] hover:brightness-110 active:brightness-95 text-white text-[12px] font-semibold flex items-center gap-1.5 transition-[background-color,filter,opacity] cursor-pointer disabled:opacity-50"
                >
                  {isSaving ? (
                    <>
                      <span className="w-3.5 h-3.5 border-2 border-white/40 border-t-white rounded-full animate-spin" />
                      <span>Encrypting & Saving...</span>
                    </>
                  ) : (
                    <span>Save Configuration</span>
                  )}
                </button>
              </div>
            </form>
          ) : (
            /* Provider List Overview */
            <div className="space-y-3">
              {/* Active Strategy Card */}
              <div className="p-3.5 rounded-[12px] bg-[var(--accent-tint)] border border-[var(--accent)]/25 flex items-center justify-between gap-2">
                <div className="flex items-center gap-2.5">
                  <div className="w-8 h-8 rounded-[6px] bg-[var(--card-bg-subtle)] border border-[var(--accent)]/20 text-[var(--accent-ink)] flex items-center justify-center shrink-0">
                    <Icon name="sparkles" size={15} />
                  </div>
                  <div>
                    <div className="text-[11px] font-semibold tracking-wide text-[var(--accent-ink)] uppercase">
                      Active Execution Strategy
                    </div>
                    <div className="text-[13px] font-bold text-[var(--text-1)]">
                      {preferredProvider === 'deterministic'
                        ? 'Built-in Deterministic Engine'
                        : `${catalog.find((c) => c.id === preferredProvider)?.name || preferredProvider} (BYOK)`}
                    </div>
                  </div>
                </div>
                <span className="px-2 py-0.5 rounded-[4px] text-[10px] font-bold bg-[var(--card-bg-subtle)] text-[var(--accent-ink)] border border-[var(--accent)]/25">
                  {preferredProvider === 'deterministic' ? '100% Free · No Key Required' : 'BYOK Active'}
                </span>
              </div>

              {/* Provider List */}
              <div className="space-y-2">
                {catalog.map((provider) => {
                  const cred = getProviderCred(provider.id);
                  const isConfigured = Boolean(cred);
                  const isPreferred = preferredProvider === provider.id;

                  return (
                    <div
                      key={provider.id}
                      className={`p-3.5 rounded-[12px] border transition-[background-color,border-color] ${isPreferred
                        ? 'border-[var(--accent)]/50 bg-[var(--accent-tint)]/35'
                        : 'border-[var(--hairline)] bg-[var(--surface-secondary)] hover:border-[var(--hairline-strong)]'
                        }`}
                    >
                      <div className="flex items-start justify-between gap-3">
                        <div className="flex items-start gap-3 min-w-0">
                          <div className="w-8 h-8 rounded-[6px] bg-[var(--fill)] flex items-center justify-center text-[var(--text-1)] shrink-0 mt-0.5">
                            <Icon name={mapIconName(provider.icon)} size={16} />
                          </div>
                          <div className="min-w-0">
                            <div className="flex items-center gap-2 flex-wrap">
                              <span className="text-[13px] font-bold text-[var(--text-1)]">
                                {provider.name}
                              </span>

                              {/* Status Badge */}
                              {provider.id === 'deterministic' ? (
                                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-[6px] text-[10px] font-semibold bg-[var(--semantic-green)]/12 text-[var(--semantic-green-ink)] border border-[var(--semantic-green)]/25">
                                  <span className="w-1.5 h-1.5 rounded-full bg-[var(--semantic-green)]" />
                                  Built-in Core
                                </span>
                              ) : isConfigured ? (
                                cred?.status === 'invalid_key' ? (
                                  <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-[6px] text-[10px] font-semibold bg-[var(--semantic-red)]/12 text-[var(--semantic-red-ink)] border border-[var(--semantic-red)]/25">
                                    <span className="w-1.5 h-1.5 rounded-full bg-[var(--semantic-red)]" />
                                    Invalid Key
                                  </span>
                                ) : cred?.status === 'rate_limited' ? (
                                  <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-[6px] text-[10px] font-semibold bg-[var(--semantic-amber)]/12 text-[var(--semantic-amber-ink)] border border-[var(--semantic-amber)]/25">
                                    <span className="w-1.5 h-1.5 rounded-full bg-[var(--semantic-amber)]" />
                                    Rate Limited
                                  </span>
                                ) : cred?.status && cred.status !== 'connected' ? (
                                  <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-[6px] text-[10px] font-semibold bg-[var(--semantic-red)]/12 text-[var(--semantic-red-ink)] border border-[var(--semantic-red)]/25">
                                    <span className="w-1.5 h-1.5 rounded-full bg-[var(--semantic-red)]" />
                                    Connection Error
                                  </span>
                                ) : (
                                  <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-[6px] text-[10px] font-semibold bg-[var(--semantic-green)]/12 text-[var(--semantic-green-ink)] border border-[var(--semantic-green)]/25">
                                    <span className="w-1.5 h-1.5 rounded-full bg-[var(--semantic-green)]" />
                                    Connected ({cred?.key_hint})
                                  </span>
                                )
                              ) : (
                                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-[6px] text-[10px] font-semibold bg-[var(--fill)] text-[var(--text-3)] border border-[var(--hairline)]">
                                  Not Configured
                                </span>
                              )}

                              {isPreferred && (
                                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-[6px] text-[10px] font-bold bg-[var(--accent)] text-white">
                                  Preferred
                                </span>
                              )}
                            </div>

                            <p className="text-[11px] text-[var(--text-2)] mt-1 line-clamp-2">
                              {provider.description}
                            </p>

                            {isConfigured && cred?.selected_model && (
                              <div className="mt-1.5 flex items-center gap-2 text-[11px] font-mono text-[var(--text-2)]">
                                <span>Model: {cred.selected_model}</span>
                              </div>
                            )}
                          </div>
                        </div>

                        {/* Actions */}
                        <div className="flex items-center gap-1.5 shrink-0">
                          {provider.id !== 'deterministic' && (
                            <>
                              <button
                                type="button"
                                onClick={() => handleStartConfigure(provider)}
                                className="px-2.5 py-1 rounded-[9px] text-[11px] font-semibold text-[var(--text-1)] border border-[var(--hairline)] bg-[var(--card-bg-subtle)] hover:bg-[var(--fill-hover)] transition-colors cursor-pointer"
                              >
                                {isConfigured ? 'Edit' : 'Configure'}
                              </button>

                              {isConfigured && (
                                <>
                                  {confirmDisconnect === provider.id ? (
                                    <div className="flex items-center gap-1">
                                      <button
                                        type="button"
                                        onClick={() => handleDisconnect(provider.id)}
                                        disabled={isDisconnecting === provider.id}
                                        className="px-2 py-1 rounded-[6px] text-[10px] font-bold text-white bg-[var(--semantic-red)] hover:brightness-110 transition-colors cursor-pointer"
                                      >
                                        Confirm
                                      </button>
                                      <button
                                        type="button"
                                        onClick={() => setConfirmDisconnect(null)}
                                        className="px-1.5 py-1 rounded-[6px] text-[10px] text-[var(--text-3)] hover:text-[var(--text-1)] cursor-pointer"
                                      >
                                        Cancel
                                      </button>
                                    </div>
                                  ) : (
                                    <button
                                      type="button"
                                      onClick={() => setConfirmDisconnect(provider.id)}
                                      title="Remove API key"
                                      aria-label={`Disconnect ${provider.name}`}
                                      className="p-1.5 rounded-[6px] text-[var(--text-3)] hover:text-[var(--semantic-red-ink)] hover:bg-[var(--semantic-red)]/10 transition-colors cursor-pointer"
                                    >
                                      <Icon name="trash-2" size={13} />
                                    </button>
                                  )}
                                </>
                              )}
                            </>
                          )}

                          {/* Set as preferred button */}
                          {(isConfigured || provider.id === 'deterministic') && !isPreferred && (
                            <button
                              type="button"
                              onClick={() => handleSetPreferred(provider.id, cred?.selected_model || undefined)}
                              className="px-2.5 py-1 rounded-[9px] text-[11px] font-semibold text-[var(--accent-ink)] hover:bg-[var(--accent-tint)] transition-colors cursor-pointer"
                            >
                              Use
                            </button>
                          )}
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>

              {/* Security Assurance Card */}
              <div className="p-3 bg-[var(--surface-secondary)] rounded-[12px] border border-[var(--hairline)] text-[11px] text-[var(--text-3)] flex items-start gap-2">
                <Icon name="shield-check" size={14} className="text-[var(--semantic-green-ink)] shrink-0 mt-0.5" />
                <span>
                  <strong>Zero Mandate Guarantee:</strong> Providing an API key is completely optional. BuildWise
                  operates immediately with its built-in deterministic civil engineering engine without any key.
                </span>
              </div>
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="pt-3 border-t border-[var(--hairline)] flex justify-end shrink-0">
          <button
            type="button"
            onClick={onClose}
            className="px-4 h-8 rounded-[9px] border border-[var(--hairline)] bg-[var(--surface-secondary)] hover:bg-[var(--fill-hover)] text-[var(--text-1)] text-[12px] font-medium transition-colors cursor-pointer"
          >
            Close Settings
          </button>
        </div>
      </div>
    </div>
  );
};

export default AIProviderSettingsModal;

