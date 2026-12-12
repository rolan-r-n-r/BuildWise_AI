/**
 * NotFoundPage.tsx — Fallback 404 route so unknown paths never masquerade as
 * the landing page or inherit its canonical SEO identity.
 */
import React from 'react';
import { APP_PATH, LANDING_PATH, navigate } from '../landing/router';

export const NotFoundPage: React.FC = () => {
  return (
    <main
      role="main"
      className="min-h-screen flex items-center justify-center px-6 py-16 bg-[var(--bg-page)] text-[var(--text-1)]"
    >
            <div className="max-w-md w-full rounded-[12px] p-8 bg-[var(--card-bg-subtle)] border border-[var(--hairline)] shadow-md text-center space-y-5">
        <div className="inline-flex items-center px-2.5 py-0.5 rounded-[6px] border border-[var(--hairline)] text-[11px] font-semibold uppercase tracking-[0.08em] bg-[var(--surface-secondary)] text-[var(--text-2)]">
          404 · Page Not Found
        </div>
        <h1 className="text-[24px] font-bold tracking-tight text-[var(--text-1)]">
          We could not find that page
        </h1>
        <p className="text-[14px] leading-relaxed text-[var(--text-2)]">
          The URL you entered does not match an active BuildWise page or workspace route.
        </p>
        <div className="flex flex-col sm:flex-row items-center justify-center gap-3 pt-2">
          <a
            href={LANDING_PATH}
            onClick={(e) => {
              e.preventDefault();
              navigate(LANDING_PATH);
            }}
            className="w-full sm:w-auto px-5 h-10 rounded-[9px] bg-[var(--accent)] hover:bg-[var(--accent-hover)] active:bg-[var(--accent-press)] text-white text-[13px] font-semibold inline-flex items-center justify-center transition-colors"
          >
            Back to Home
          </a>
          <a
            href={APP_PATH}
            onClick={(e) => {
              e.preventDefault();
              navigate(APP_PATH);
            }}
            className="w-full sm:w-auto px-5 h-10 rounded-[9px] border border-[var(--hairline)] bg-[var(--surface-secondary)] hover:bg-[var(--fill-hover)] text-[var(--text-1)] text-[13px] font-medium inline-flex items-center justify-center transition-colors"
          >
            Open Planner
          </a>
        </div>
      </div>
    </main>
  );
};

export default NotFoundPage;
