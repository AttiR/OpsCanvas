/**
 * OpsCanvas — Login Page
 *
 * Design: Enterprise light. Linear × Vercel × Anthropic Console.
 * Pure white, maximum whitespace. Rose accent for severity signal.
 * Left panel: product proof — what this does, why it matters.
 * Right panel: minimal auth — Google sign in, nothing else.
 *
 * Not a marketing page. This is what on-call engineers see at 2am.
 * Every pixel must earn its place.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { useAuth } from "../context/AuthContext";

declare global {
  interface Window {
    google?: {
      accounts: {
        id: {
          initialize:   (c: object) => void;
          renderButton: (el: HTMLElement, c: object) => void;
        };
      };
    };
  }
}

const CLIENT_ID = import.meta.env.VITE_GOOGLE_CLIENT_ID ?? "";

const PROOF_POINTS = [
  {
    number: "01",
    title:  "Four-agent pipeline",
    body:   "Triage classifies severity. Researcher queries your runbooks via Sourciq and searches live status pages. Synthesiser drafts the summary.",
  },
  {
    number: "02",
    title:  "Human approval gate",
    body:   "The graph pauses. You review the summary, proposed actions, and Slack draft. Approve or reject with feedback. Nothing executes without you.",
  },
  {
    number: "03",
    title:  "Verified actions only",
    body:   "Approval posts to Slack with a cited incident summary. Every action is traceable to a human decision. No autonomous execution.",
  },
] as const;

export default function LoginPage() {
  const { signIn }  = useAuth();
  const btnRef      = useRef<HTMLDivElement>(null);
  const [error, setError]     = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const handleCredential = useCallback(
    (res: { credential: string }) => {
      setError(null);
      setLoading(true);
      try {
        signIn(res.credential);
      } catch {
        setError("Sign-in failed. Please try again.");
        setLoading(false);
      }
    },
    [signIn],
  );

  useEffect(() => {
    function init() {
      if (!window.google || !btnRef.current) return;
      window.google.accounts.id.initialize({
        client_id:   CLIENT_ID,
        callback:    handleCredential,
        auto_select: false,
      });
      window.google.accounts.id.renderButton(btnRef.current, {
        type:  "standard",
        theme: "outline",
        size:  "large",
        text:  "continue_with",
        width: 280,
      });
    }
    if (window.google) { init(); return; }
    const id = setInterval(() => {
      if (window.google) { init(); clearInterval(id); }
    }, 100);
    return () => clearInterval(id);
  }, [handleCredential]);

  return (
    <div className="min-h-screen bg-canvas flex">

      {/* ── Left panel — product proof ──────────────────────────── */}
      <div className="hidden lg:flex flex-col justify-between
                      w-[500px] flex-shrink-0 border-r border-edge
                      bg-canvas px-12 py-12">

        {/* Wordmark */}
        <div className="flex items-center gap-2.5">
          <div className="w-7 h-7 rounded-lg bg-brand flex items-center
                          justify-center flex-shrink-0">
            <svg width="14" height="14" viewBox="0 0 14 14" fill="none">
              <path d="M7 1L13 4V10L7 13L1 10V4L7 1Z"
                    stroke="white" strokeWidth="1.5"
                    strokeLinejoin="round" fill="none"/>
              <circle cx="7" cy="7" r="2" fill="white"/>
            </svg>
          </div>
          <span className="text-md font-semibold text-ink tracking-tight">
            OpsCanvas
          </span>
          <span className="ml-auto text-xs font-mono text-ink-tertiary
                           bg-surface border border-edge px-2 py-0.5 rounded-full">
            Agent 3 of 3
          </span>
        </div>

        {/* Headline */}
        <div>
          <p className="label-caps mb-4">Incident response</p>
          <h1 className="text-5xl font-semibold text-ink leading-tight
                         tracking-tight mb-5">
            AI agents that<br />
            <span className="text-brand">wait for you.</span>
          </h1>
          <p className="text-lg text-ink-secondary leading-relaxed mb-12 max-w-sm">
            Four agents triage, research, and synthesise your incident.
            Every action requires your explicit approval before it executes.
          </p>

          {/* Proof points */}
          <div className="space-y-7">
            {PROOF_POINTS.map(p => (
              <div key={p.number} className="flex gap-4">
                <span className="font-mono text-xs text-ink-disabled mt-0.5
                                 w-6 flex-shrink-0 font-medium">
                  {p.number}
                </span>
                <div>
                  <p className="text-md font-semibold text-ink mb-1">{p.title}</p>
                  <p className="text-sm text-ink-secondary leading-relaxed">
                    {p.body}
                  </p>
                </div>
              </div>
            ))}
          </div>
        </div>

        {/* Powered by */}
        <div>
          <p className="label-caps mb-3">Powered by</p>
          <div className="flex flex-wrap gap-2">
            {["LangGraph", "Claude Sonnet", "Sourciq RAG", "Tavily"].map(t => (
              <span key={t}
                    className="text-xs font-medium text-ink-secondary
                               bg-surface border border-edge px-3 py-1.5
                               rounded-full">
                {t}
              </span>
            ))}
          </div>
        </div>
      </div>

      {/* ── Right panel — auth ──────────────────────────────────── */}
      <div className="flex-1 flex items-center justify-center
                      px-8 py-12 bg-surface">
        <div className="w-full max-w-[320px]">

          {/* Mobile wordmark */}
          <div className="flex items-center gap-2 mb-10 lg:hidden">
            <div className="w-6 h-6 rounded-md bg-brand flex items-center
                            justify-center">
              <div className="w-2 h-2 bg-white rounded-sm" />
            </div>
            <span className="text-base font-semibold text-ink">OpsCanvas</span>
          </div>

          <h2 className="text-3xl font-semibold text-ink tracking-tight mb-2">
            Sign in
          </h2>
          <p className="text-sm text-ink-secondary mb-8">
            5 incident runs included. No card required.
          </p>

          {/* Google button */}
          <div ref={btnRef} className="mb-4" />

          {loading && (
            <div className="flex items-center gap-2 mt-3 animate-fade-in">
              <div className="w-3.5 h-3.5 border-2 border-brand
                              border-t-transparent rounded-full animate-spin-fast" />
              <span className="text-xs text-ink-secondary">Signing in…</span>
            </div>
          )}

          {error !== null && (
            <div role="alert"
                 className="mt-4 px-4 py-3 rounded-lg bg-p1-bg border
                            border-p1-border text-sm text-p1-text animate-fade-in">
              {error}
            </div>
          )}

          {/* Divider */}
          <div className="flex items-center gap-3 my-8">
            <div className="flex-1 h-px bg-edge" />
            <span className="text-xs text-ink-disabled">secure via Google OAuth</span>
            <div className="flex-1 h-px bg-edge" />
          </div>

          {/* Trust */}
          <p className="text-xs text-ink-tertiary leading-relaxed text-center">
            Credentials stored in memory only — never in localStorage.
            Verified server-side on every request.
          </p>
        </div>
      </div>
    </div>
  );
}
