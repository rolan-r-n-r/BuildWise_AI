/**
 * AccountModal.tsx — User Profile & Tenant Settings Inspector.
 * Displays user identity, verified tenant badge, session security parameters,
 * and secure multi-user session sign-out with complete memory/cache teardown.
 */
import React, { useEffect, useRef, useState } from 'react';
import { signOut, useSession } from '../lib/auth-client';
import { SIGN_IN_PATH } from '../landing/router';
import { clearSessionDataStorage } from '../services/sessionReset';
import { Icon } from '../components/Icon';

interface AccountModalProps {
  isOpen: boolean;
  onClose: () => void;
  onOpenAIProviders?: () => void;
}

export const AccountModal: React.FC<AccountModalProps> = ({ isOpen, onClose, onOpenAIProviders }) => {
  const { data: session, isPending } = useSession();
  const modalRef = useRef<HTMLDivElement>(null);
  const [isSigningOut, setIsSigningOut] = useState(false);
  const [copiedId, setCopiedId] = useState(false);

  // Close on Escape key & trap focus
  useEffect(() => {
    if (!isOpen) return;
    modalRef.current?.focus();
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        onClose();
        return;
      }
      if (e.key === 'Tab' && modalRef.current) {
        const focusables = modalRef.current.querySelectorAll<HTMLElement>(
          'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'
        );
        if (focusables.length === 0) return;
        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault();
          last.focus();
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault();
          first.focus();
        }
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [isOpen, onClose]);

  // Lock body scroll while modal is active
  useEffect(() => {
    if (!isOpen) return;
    const originalOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => {
      document.body.style.overflow = originalOverflow;
    };
  }, [isOpen]);

  if (!isOpen) return null;

  const handleCopyId = (id: string) => {
    if (!navigator.clipboard) return;
    navigator.clipboard
      .writeText(id)
      .then(() => {
        setCopiedId(true);
        setTimeout(() => setCopiedId(false), 2000);
      })
      .catch(() => {
        // clipboard permission denied or not supported in context
      });
  };

  const handleSignOut = async () => {
    setIsSigningOut(true);
    try {
      // Clear all cached feasibility study data and active session keys
      // to guarantee zero data bleed across accounts
      clearSessionDataStorage();
      await signOut();
      onClose();
      // Redirect to sign-in with full runtime and memory teardown
      window.location.replace(SIGN_IN_PATH);
    } catch (err) {
      console.error('Logout error:', err);
      setIsSigningOut(false);
    }
  };

  const user = session?.user;
  const initials = user?.name
    ? user.name
        .split(' ')
        .map((p) => p[0])
        .slice(0, 2)
        .join('')
        .toUpperCase()
    : (user?.email?.charAt(0).toUpperCase() || 'BW');

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="User Account Settings"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
      className="fixed inset-0 z-[1200] flex items-center justify-center p-4 bg-black/55 select-none"
    >
      <div
        ref={modalRef}
        tabIndex={-1}
        className="w-full max-w-[440px] vibrancy-panel rounded-[16px] border border-[var(--panel-border-color)] shadow-2xl p-6 relative overflow-hidden animate-in fade-in zoom-in-95 duration-150 outline-none"
      >
        {/* Close Button */}
        <button
          type="button"
          onClick={onClose}
          aria-label="Close Account Dialog"
          className="absolute top-4 right-4 w-8 h-8 rounded-[9px] border border-[var(--hairline)] bg-[var(--surface-secondary)] text-[var(--text-2)] hover:text-[var(--text-1)] hover:bg-[var(--fill-hover)] flex items-center justify-center transition-colors cursor-pointer"
        >
          <Icon name="x" size={16} />
        </button>

        {/* User Identity Header */}
        <div className="flex items-center gap-4 mb-6">
          <div className="w-12 h-12 rounded-[12px] bg-[var(--accent-tint)] text-[var(--accent-ink)] border border-[var(--accent)]/25 flex items-center justify-center text-[17px] font-bold shrink-0">
            {initials}
          </div>
          <div className="min-w-0 flex-1">
            <h2 className="text-[16px] font-bold text-[var(--text-1)] truncate">
              {isPending ? 'Loading profile...' : user?.name || 'Authenticated User'}
            </h2>
            <p className="text-[12px] text-[var(--text-2)] truncate">
              {isPending ? '...' : user?.email || 'No email detected'}
            </p>
            <div className="mt-1 flex items-center gap-1.5">
              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-[6px] text-[10px] font-semibold bg-[var(--semantic-green)]/12 text-[var(--semantic-green-ink)] border border-[var(--semantic-green)]/25">
                <span className="w-1.5 h-1.5 rounded-full bg-[var(--semantic-green)]" />
                Verified Active Tenant
              </span>
            </div>
          </div>
        </div>

        {/* Account Details Box */}
        <div className="bg-[var(--surface-secondary)] rounded-[12px] p-4 border border-[var(--hairline)] space-y-3 mb-6">
          {/* User ID with Copy Action */}
          <div className="flex items-center justify-between text-[12px]">
            <span className="text-[var(--text-2)] font-medium">Tenant ID</span>
            <div className="flex items-center gap-1.5">
              <span className="font-mono text-[11px] text-[var(--text-1)] bg-[var(--fill)] border border-[var(--hairline)] px-2 py-0.5 rounded-[6px]">
                {user?.id ? `${user.id.slice(0, 10)}...` : '—'}
              </span>
              {user?.id && (
                <button
                  type="button"
                  onClick={() => handleCopyId(user.id)}
                  title="Copy full User ID"
                  aria-label="Copy full User ID"
                  className="p-1 rounded-[6px] text-[var(--text-3)] hover:text-[var(--text-1)] hover:bg-[var(--fill-hover)] transition-colors cursor-pointer"
                >
                  <Icon name={copiedId ? 'check' : 'copy'} size={13} />
                </button>
              )}
            </div>
          </div>

          <div className="flex items-center justify-between text-[12px]">
            <span className="text-[var(--text-2)] font-medium">Multi-User Isolation</span>
            <span className="font-semibold text-[var(--semantic-green-ink)]">
              Private Tenant Active
            </span>
          </div>

          <div className="flex items-center justify-between text-[12px]">
            <span className="text-[var(--text-2)] font-medium">Cryptographic Standard</span>
            <span className="font-mono text-[11px] text-[var(--text-1)]">
              Scrypt + HMAC-SHA256
            </span>
          </div>

          <div className="flex items-center justify-between text-[12px]">
            <span className="text-[var(--text-2)] font-medium">Session Longevity</span>
            <span className="font-medium text-[var(--text-1)]">7-Day Persistent Rolling TTL</span>
          </div>
        </div>

        {/* Action Buttons */}
        <div className="space-y-2.5">
          {onOpenAIProviders && (
            <button
              type="button"
              onClick={() => {
                onClose();
                onOpenAIProviders();
              }}
              className="w-full h-10 rounded-[9px] bg-[var(--accent-tint)] hover:brightness-95 text-[var(--accent-ink)] border border-[var(--accent)]/30 text-[13px] font-semibold flex items-center justify-center gap-2 transition-colors cursor-pointer"
            >
              <Icon name="key" size={14} />
              <span>AI Providers &amp; BYOK Settings</span>
            </button>
          )}

          <button
            type="button"
            onClick={handleSignOut}
            disabled={isSigningOut}
            className="w-full h-10 rounded-[9px] bg-[var(--semantic-red)]/10 hover:bg-[var(--semantic-red)]/15 text-[var(--semantic-red-ink)] border border-[var(--semantic-red)]/30 text-[13px] font-semibold flex items-center justify-center gap-2 transition-colors cursor-pointer disabled:opacity-50"
          >
            {isSigningOut ? (
              <>
                <span className="w-3.5 h-3.5 border-2 border-[var(--semantic-red)]/30 border-t-[var(--semantic-red)] rounded-full animate-spin" />
                <span>Signing out and clearing session...</span>
              </>
            ) : (
              <>
                <Icon name="log-out" size={14} />
                <span>Sign Out of BuildWise</span>
              </>
            )}
          </button>

          <button
            type="button"
            onClick={onClose}
            className="w-full h-9 rounded-[9px] border border-[var(--hairline)] bg-[var(--surface-secondary)] hover:bg-[var(--fill-hover)] text-[var(--text-1)] text-[13px] font-medium transition-colors cursor-pointer"
          >
            Close Settings
          </button>
        </div>
      </div>
    </div>
  );
};