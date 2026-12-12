import React, { useState, useRef, useEffect } from 'react';
import { Icon } from './Icon';
import { useSession } from '../lib/auth-client';

interface AppHeaderProps {
  backendConnected: boolean;
  activeAiProvider: string;
  serverStatus?: { groq: boolean; gemini: boolean; openai?: boolean; anthropic?: boolean; ollama?: boolean } | null;
  onOpenMethodology: () => void;
  onReset: () => void;
  warnings?: string[];
  isWarningDismissed?: boolean;
  onRestoreWarning?: () => void;
  theme?: 'light' | 'dark';
  onToggleTheme?: () => void;
  isMobileControlOpen?: boolean;
  onToggleMobileControl?: () => void;
  isMobileResultsOpen?: boolean;
  onToggleMobileResults?: () => void;
  hasResults?: boolean;
  onOpenSavedProjects?: () => void;
  onOpenAccount?: () => void;
  onOpenAIProviders?: () => void;
  /** Focus-return targets for the compact-tier drawers. */
  headerControlToggleRef?: React.Ref<HTMLButtonElement>;
  headerResultsToggleRef?: React.Ref<HTMLButtonElement>;
}

export type EngineBadgeState = 'live' | 'deterministic' | 'offline' | 'unverified';

/**
 * What the header may claim about the authoring engine, derived at RENDER time
 * from the two probes the app actually has: `/api/status` (backend reachable +
 * which hosted keys are configured) and the selected provider. Nothing here is
 * a static label: if the backend stops answering, the badge says Offline; if the
 * selected hosted provider has no key, it says Deterministic (the engine that
 * really authors the text) instead of the old "Engine Offline (Local Mock)",
 * which called a working deterministic engine offline. Ollama has no probe, so
 * it is reported as Unverified rather than guessed either way.
 */
export function engineBadge(
  backendConnected: boolean,
  activeAiProvider: string,
  serverStatus?: { groq: boolean; gemini: boolean; openai?: boolean; anthropic?: boolean; ollama?: boolean } | null,
): { state: EngineBadgeState; label: string; dotClass: string; title: string } {
  if (!backendConnected) {
    return {
      state: 'offline',
      label: 'Offline',
      dotClass: 'bg-[var(--semantic-red)]',
      title: 'AI engine: Offline — the backend did not answer the health probe.',
    };
  }

  const hosted =
    activeAiProvider === 'groq'
      ? { name: 'Groq', available: Boolean(serverStatus?.groq) }
      : activeAiProvider === 'gemini'
        ? { name: 'Gemini', available: Boolean(serverStatus?.gemini) }
        : activeAiProvider === 'openai'
          ? { name: 'OpenAI', available: Boolean(serverStatus?.openai) }
          : activeAiProvider === 'anthropic'
            ? { name: 'Anthropic', available: Boolean(serverStatus?.anthropic) }
            : null;

  if (hosted?.available) {
    return {
      state: 'live',
      label: `Live · ${hosted.name}`,
      dotClass: 'bg-[var(--semantic-green)]',
      title: `AI engine: Live — the ${hosted.name} key is configured. Key presence is probed; upstream reachability is not.`,
    };
  }

  if (hosted) {
    return {
      state: 'deterministic',
      label: 'Deterministic',
      dotClass: 'bg-[var(--semantic-amber)]',
      title: `AI engine: Deterministic — no ${hosted.name} key is configured, so the built-in engine authors the commentary and programme.`,
    };
  }

  if (activeAiProvider === 'ollama') {
    if (serverStatus?.ollama) {
      return {
        state: 'live',
        label: 'Live · Ollama',
        dotClass: 'bg-[var(--semantic-green)]',
        title: 'AI engine: Live — your Ollama server endpoint is configured.',
      };
    }
    return {
      state: 'unverified',
      label: 'Unverified · Ollama',
      dotClass: 'bg-[var(--semantic-amber)]',
      title:
        'AI engine: Unverified — Ollama has no health probe. If it is unreachable the built-in engine authors the text and the response discloses the fallback.',
    };
  }

  return {
    state: 'deterministic',
    label: 'Deterministic',
    dotClass: 'bg-[var(--semantic-amber)]',
    title:
      'AI engine: Deterministic — the built-in engine authors the commentary and programme; no hosted key is in use.',
  };
}

export const AppHeader: React.FC<AppHeaderProps> = ({
  backendConnected,
  activeAiProvider,
  serverStatus,
  onOpenMethodology,
  onReset,
  warnings = [],
  isWarningDismissed = false,
  onRestoreWarning,
  theme = 'light',
  onToggleTheme,
  isMobileControlOpen = false,
  onToggleMobileControl,
  isMobileResultsOpen = false,
  onToggleMobileResults,
  hasResults = false,
  onOpenSavedProjects,
  onOpenAccount,
  onOpenAIProviders,
  headerControlToggleRef,
  headerResultsToggleRef,
}) => {
  const { data: sessionData } = useSession();
  const user = sessionData?.user;
  const [isPopoverOpen, setIsPopoverOpen] = useState(false);
  const popoverRef = useRef<HTMLDivElement>(null);
  const triggerBtnRef = useRef<HTMLButtonElement>(null);

  // Close popover on outside click or Escape
  useEffect(() => {
    if (!isPopoverOpen) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setIsPopoverOpen(false);
        triggerBtnRef.current?.focus();
      }
    };
    const handleClickOutside = (e: MouseEvent) => {
      if (
        popoverRef.current &&
        !popoverRef.current.contains(e.target as Node) &&
        triggerBtnRef.current &&
        !triggerBtnRef.current.contains(e.target as Node)
      ) {
        setIsPopoverOpen(false);
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    document.addEventListener('mousedown', handleClickOutside);
    return () => {
      window.removeEventListener('keydown', handleKeyDown);
      document.removeEventListener('mousedown', handleClickOutside);
    };
  }, [isPopoverOpen]);

  return (
    <header
      className="fixed top-2 sm:top-3 left-2 sm:left-3 right-2 sm:right-3 h-[48px] sm:h-[52px] rounded-[16px] vibrancy-panel z-[1001] px-2 sm:px-4 flex items-center justify-between pointer-events-auto border border-[var(--panel-border-color)] shadow-md select-none"
    >
      {/* Brand identity: BuildWise AI Logo */}
      <div className="flex items-center gap-1.5 sm:gap-2.5 min-w-0 shrink">
        <div className="w-7 h-7 rounded-[8px] bg-white dark:bg-white/10 flex items-center justify-center shrink-0 border border-slate-200/90 dark:border-white/10 overflow-hidden shadow-xs">
          <img
            src={theme === 'dark' ? '/brand/BuildWise_logo_square_white.png' : '/brand/BuildWise_logo_square.png'}
            alt="BuildWise AI Logo"
            className="w-[21px] h-[21px] object-contain select-none"
          />
        </div>
        <div className="min-w-0 flex items-center gap-1.5 sm:gap-2">
          <h1 className="text-[13px] sm:text-[15px] font-semibold text-[var(--text-1)] tracking-tight whitespace-nowrap truncate">
            BuildWise AI
          </h1>
          <span className="hidden sm:inline-block text-[11px] font-medium bg-[var(--fill)] text-[var(--text-2)] px-2 py-0.5 rounded-full shrink-0">
            v1.0
          </span>
          <span className="text-[12px] text-[var(--text-2)] hidden xl:inline-block truncate max-w-xs">
            Geo-Based Feasibility & Site Planning
          </span>
        </div>
      </div>

      {/* Right controls: Theme toggle, Telemetry notice, Methodology, Reset, Engine Status */}
      <div className="flex items-center gap-1 sm:gap-2 shrink-0">
        {/* Mobile Panel Toggles (hidden on desktop >=1024px) */}
        <div className="flex lg:hidden items-center gap-0.5 xs:gap-1 sm:gap-1.5">
          {onToggleMobileControl && (
            <button
              type="button"
              id="controls-toggle"
              ref={headerControlToggleRef}
              onClick={onToggleMobileControl}
              aria-expanded={isMobileControlOpen}
              aria-controls="controls-drawer"
              className={`relative px-1.5 xs:px-2 sm:px-2.5 py-1.5 sm:py-2 text-[12px] font-medium rounded-[10px] transition-colors flex items-center justify-center gap-1 min-h-[32px] sm:min-h-[36px] min-w-[32px] bw-touch-target ${
                isMobileControlOpen
                  ? 'bg-[var(--accent)] text-white'
                  : 'bg-[var(--fill)] text-[var(--text-1)] hover:bg-[var(--fill-hover)]'
              }`}
              title="Toggle Parameters Panel"
              aria-label="Toggle Parameters Panel"
            >
              <Icon name="sliders" size={13} />
              <span className="hidden sm:inline">Controls</span>
            </button>
          )}

          {onToggleMobileResults && (
            <button
              type="button"
              id="results-toggle"
              ref={headerResultsToggleRef}
              onClick={onToggleMobileResults}
              aria-expanded={isMobileResultsOpen}
              aria-controls="results-drawer"
              className={`relative px-1.5 xs:px-2 sm:px-2.5 py-1.5 sm:py-2 text-[12px] font-medium rounded-[10px] transition-colors flex items-center justify-center gap-1 min-h-[32px] sm:min-h-[36px] min-w-[32px] bw-touch-target ${
                isMobileResultsOpen
                  ? 'bg-[var(--accent)] text-white'
                  : 'bg-[var(--fill)] text-[var(--text-1)] hover:bg-[var(--fill-hover)]'
              }`}
              title="Toggle Results Panel"
              aria-label="Toggle Results Panel"
            >
              <Icon name="layers" size={13} />
              <span className="hidden sm:inline">{hasResults ? 'Results' : 'Overview'}</span>
            </button>
          )}
        </div>

        {/* Warning Indicator Badge & Accessible Popover */}
        {warnings.length > 0 && (
          <div className="relative">
            <button
              ref={triggerBtnRef}
              type="button"
              onClick={() => setIsPopoverOpen(!isPopoverOpen)}
              aria-haspopup="dialog"
              aria-expanded={isPopoverOpen}
              className="bw-touch-target relative flex items-center justify-center gap-1 px-1.5 xs:px-2 sm:px-2.5 py-1 text-[11px] sm:text-[12px] font-medium text-[var(--semantic-amber-ink)] bg-[var(--fill)] hover:bg-[var(--fill-hover)] rounded-[10px] transition-colors focus:outline-none focus:ring-2 focus:ring-[var(--semantic-amber)]/30 min-h-[32px] min-w-[32px]"
              title={`Telemetry Notices (${warnings.length}): Click or press Enter to view details`}
              aria-label={`View ${warnings.length} telemetry notices`}
            >
              <Icon name="alert-triangle" size={13} className="text-[var(--semantic-amber-ink)] shrink-0" />
              <span className="font-semibold">{warnings.length}</span>
              <span className="hidden sm:inline">Notice{warnings.length > 1 ? 's' : ''}</span>
            </button>

            {/* Keyboard & Mouse Accessible Telemetry Popover */}
            {isPopoverOpen && (
              <div
                ref={popoverRef}
                role="dialog"
                aria-label="Telemetry Warning Details"
                className="fixed top-[56px] left-3 right-3 sm:absolute sm:top-full sm:left-auto sm:right-0 sm:w-96 sm:mt-2 max-w-none sm:max-w-[calc(100vw-32px)] vibrancy-panel rounded-[16px] shadow-2xl z-[1050] p-4 space-y-3 text-[12px] border border-[var(--panel-border-color)]"
              >
                <div className="flex items-center justify-between border-b border-[var(--hairline)] pb-2.5">
                  <div className="flex items-center gap-1.5 text-[var(--semantic-amber-ink)] font-semibold">
                    <Icon name="alert-triangle" size={14} />
                    <span>Active Telemetry Notices ({warnings.length})</span>
                  </div>
                  <button
                    type="button"
                    onClick={() => setIsPopoverOpen(false)}
                    className="text-[var(--text-3)] hover:text-[var(--text-1)] p-1 rounded transition-colors"
                    aria-label="Close telemetry details"
                  >
                    <Icon name="x" size={14} />
                  </button>
                </div>

                <div className="space-y-2 max-h-60 overflow-y-auto scrollbar-apple pr-1">
                  {warnings.map((w, idx) => (
                    <div
                      key={idx}
                      className="bg-[var(--fill)] p-2.5 rounded-[10px] text-[var(--text-1)] leading-relaxed whitespace-normal break-words flex items-start gap-2"
                    >
                      <span className="font-bold text-[11px] text-[var(--semantic-amber-ink)] mt-0.5 shrink-0">
                        {idx + 1}.
                      </span>
                      <p className="flex-1 text-[12px]">{w}</p>
                    </div>
                  ))}
                </div>

                {isWarningDismissed && onRestoreWarning && (
                  <div className="pt-2 border-t border-[var(--hairline)] flex justify-end">
                    <button
                      type="button"
                      onClick={() => {
                        onRestoreWarning();
                        setIsPopoverOpen(false);
                      }}
                      className="px-3 py-1 bg-[var(--fill)] hover:bg-[var(--fill-hover)] text-[var(--text-1)] font-medium rounded-[8px] transition-colors text-[12px]"
                    >
                      Restore Banner to Top
                    </button>
                  </div>
                )}
              </div>
            )}
          </div>
        )}

        {/* Theme toggle icon button */}
        {onToggleTheme && (
          <button
            type="button"
            onClick={onToggleTheme}
            className="bw-touch-target relative w-8 h-8 rounded-[10px] bg-[var(--fill)] hover:bg-[var(--fill-hover)] text-[var(--text-1)] flex items-center justify-center transition-colors active:brightness-95 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]"
            title="Toggle light / dark theme"
            aria-label="Toggle light / dark theme"
            aria-keyshortcuts="T"
          >
            <Icon name={theme === 'dark' ? 'sun' : 'moon'} size={15} />
          </button>
        )}

        {/* Secondary action: Saved Projects button */}
        {onOpenSavedProjects && (
          <button
            type="button"
            onClick={onOpenSavedProjects}
            className="bw-touch-target relative flex items-center justify-center gap-1.5 px-2.5 sm:px-3 py-1.5 text-[12px] font-medium text-[var(--text-1)] bg-[var(--fill)] hover:bg-[var(--fill-hover)] rounded-[10px] transition-colors shrink-0 active:brightness-95 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)] cursor-pointer"
            title="View saved feasibility studies"
            aria-label="View saved feasibility studies"
          >
            <Icon name="folder" size={14} className="text-[var(--text-2)] shrink-0" />
            <span className="hidden sm:inline">Projects</span>
          </button>
        )}

        {/* Secondary action: Methodology button */}
        <button
          type="button"
          onClick={onOpenMethodology}
          className="hidden sm:flex items-center gap-1.5 px-3 py-1.5 text-[12px] font-medium text-[var(--text-1)] bg-[var(--fill)] hover:bg-[var(--fill-hover)] rounded-[10px] transition-colors shrink-0 active:brightness-95"
          title="View engineering calculation methodology"
        >
          <Icon name="info" size={14} className="text-[var(--text-2)] shrink-0" />
          <span>Methodology</span>
        </button>

        {/* Secondary action: Reset button */}
        <button
          type="button"
          onClick={onReset}
          className="bw-touch-target relative flex items-center justify-center gap-1.5 w-8 h-8 sm:w-auto sm:px-3 sm:py-1.5 text-[12px] font-medium text-[var(--text-1)] bg-[var(--fill)] hover:bg-[var(--fill-hover)] rounded-[10px] transition-colors shrink-0 active:brightness-95 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]"
          title="Reset the site analysis"
          aria-label="Reset the site analysis"
          aria-keyshortcuts="R"
        >
          <Icon name="refresh" size={14} className="text-[var(--text-2)] shrink-0" />
          <span className="hidden sm:inline">Reset</span>
        </button>

        {/* Engine state pill: ONE derivation from the health/key probes at
            render time. If onOpenAIProviders is available, clickable to open BYOK settings. */}
        {(() => {
          const badge = engineBadge(backendConnected, activeAiProvider, serverStatus);
          const content = (
            <>
              <span className={`w-2 h-2 rounded-full shrink-0 ${badge.dotClass}`} />
              <span data-testid="engine-state-label" className="whitespace-nowrap">{badge.label}</span>
              {onOpenAIProviders && (
                <Icon name="key" size={11} className="text-[var(--text-3)] ml-0.5 opacity-60 group-hover:opacity-100 transition-opacity" />
              )}
            </>
          );

          if (onOpenAIProviders) {
            return (
              <button
                type="button"
                onClick={onOpenAIProviders}
                data-testid="engine-state"
                data-engine-state={badge.state}
                aria-label={`AI engine state: ${badge.state}. Click to configure AI provider settings.`}
                className="group hidden md:flex items-center gap-1.5 px-2.5 py-1.5 rounded-[10px] bg-[var(--fill)] hover:bg-[var(--fill-hover)] text-[12px] font-medium text-[var(--text-2)] hover:text-[var(--text-1)] shrink-0 transition-colors cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]"
                title={`${badge.title} Click to configure API keys (BYOK).`}
              >
                {content}
              </button>
            );
          }

          return (
            <div
              data-testid="engine-state"
              data-engine-state={badge.state}
              aria-label={`AI engine state: ${badge.state}`}
              className="hidden md:flex items-center gap-1.5 px-2.5 py-1.5 rounded-[10px] bg-[var(--fill)] text-[12px] font-medium text-[var(--text-2)] shrink-0"
              title={badge.title}
            >
              {content}
            </div>
          );
        })()}

        {/* User Account / Profile Button */}
        {user && onOpenAccount && (
          <button
            type="button"
            onClick={onOpenAccount}
            className="bw-touch-target relative flex items-center justify-center gap-1.5 px-2 sm:px-2.5 py-1 text-[12px] font-medium text-[var(--text-1)] bg-[var(--fill)] hover:bg-[var(--fill-hover)] rounded-[10px] transition-colors shrink-0 active:brightness-95 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)] cursor-pointer border border-transparent hover:border-[var(--hairline)]"
            title={`Account Settings: ${user.name || user.email}`}
            aria-label={`Open account settings for ${user.name || user.email}`}
          >
            <div className="w-5 h-5 rounded-full bg-slate-900 dark:bg-white text-white dark:text-slate-900 text-[10px] font-bold flex items-center justify-center shrink-0">
              {(user.name || user.email || 'U').charAt(0).toUpperCase()}
            </div>
            <span className="hidden xl:inline max-w-[100px] truncate text-left">
              {user.name || user.email.split('@')[0]}
            </span>
          </button>
        )}
      </div>
    </header>
  );
};
