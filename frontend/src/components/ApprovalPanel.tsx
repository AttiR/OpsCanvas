/**
 * OpsCanvas — ApprovalPanel
 * Light mode, enterprise grade. Maximum clarity under pressure.
 */

import { useState } from "react";
import type { IncidentRun } from "../types/api";

interface ApprovalPanelProps {
  run:          IncidentRun;
  onApprove:    () => void;
  onReject:     (feedback: string) => void;
  loading:      boolean;
  approveLabel?: string;
}

const SEV_BADGE: Record<string, string> = {
  P1: "sev-badge sev-p1",
  P2: "sev-badge sev-p2",
  P3: "sev-badge sev-p3",
  P4: "sev-badge sev-p4",
};

const SEV_DOT: Record<string, string> = {
  P1: "dot-p1", P2: "dot-p2", P3: "dot-p3", P4: "dot-p4",
};

const SEV_LABEL: Record<string, string> = {
  P1: "Critical", P2: "Major", P3: "Minor", P4: "Informational",
};

export default function ApprovalPanel({
  run, onApprove, onReject, loading, approveLabel = "Approve — post to Slack",
}: ApprovalPanelProps) {
  const [mode, setMode]         = useState<"idle" | "rejecting">("idle");
  const [feedback, setFeedback] = useState("");

  const sev      = run.severity ?? "P2";
  const badgeCls = SEV_BADGE[sev] ?? SEV_BADGE.P2;
  const dotCls   = SEV_DOT[sev]   ?? SEV_DOT.P2;

  const handleReject = () => {
    if (!feedback.trim()) return;
    onReject(feedback.trim());
    setFeedback("");
    setMode("idle");
  };

  return (
    <div className="space-y-4 animate-slide-up">

      <div className="flex items-center gap-2 flex-wrap">
        <span className={badgeCls}>
          <span className={`w-1.5 h-1.5 rounded-full ${dotCls}`} aria-hidden />
          {sev} — {SEV_LABEL[sev]}
        </span>
        {run.affected_services.map(svc => (
          <span
            key={svc}
            className="text-xs font-medium text-ink-secondary bg-surface border border-edge px-2.5 py-1 rounded-full"
          >
            {svc}
          </span>
        ))}
        {run.retry_count > 0 && (
          <span className="text-xs font-medium text-p2-text bg-p2-bg border border-p2-border px-2.5 py-1 rounded-full">
            Revision {run.retry_count}/3
          </span>
        )}
      </div>

      <div className="card p-5">
        <p className="label-caps mb-3">Incident Summary</p>
        <p className="text-sm text-ink leading-[1.75] whitespace-pre-wrap">
          {run.incident_summary || "Generating…"}
        </p>
      </div>

      {run.proposed_actions.length > 0 && (
        <div className="card p-5">
          <p className="label-caps mb-3">Proposed Actions</p>
          <ol className="space-y-2.5">
            {run.proposed_actions.map((action, i) => (
              <li key={i} className="flex gap-3 text-sm text-ink">
                <span className="font-mono text-xs text-ink-tertiary flex-shrink-0 mt-0.5 w-5 text-right">
                  {String(i + 1).padStart(2, "0")}
                </span>
                <span className="leading-relaxed">{action}</span>
              </li>
            ))}
          </ol>
        </div>
      )}

      {run.draft_slack_msg && (
        <div className="card p-5">
          <p className="label-caps mb-2">Draft Slack Message</p>
          <p className="text-sm font-mono text-ink-secondary leading-relaxed bg-surface border border-edge rounded-lg px-3 py-2.5">
            {run.draft_slack_msg}
          </p>
        </div>
      )}

      {mode === "rejecting" && (
        <div className="card p-5 border-p2-border animate-fade-in">
          <p className="label-caps mb-1">Rejection feedback</p>
          <p className="text-xs text-ink-secondary mb-3 leading-relaxed">
            The Synthesiser will rewrite the summary incorporating your notes.
          </p>
          <textarea
            value={feedback}
            onChange={e => setFeedback(e.target.value)}
            placeholder="e.g. Actions too generic — specify which pods to check and exact kubectl commands to run"
            rows={3}
            autoFocus
            className="w-full bg-surface border border-edge rounded-lg px-3 py-2.5 text-sm text-ink placeholder:text-ink-disabled focus:outline-none focus:ring-2 focus:ring-brand focus:border-brand transition-all"
          />
          <div className="flex gap-2 mt-3">
            <button
              onClick={handleReject}
              disabled={!feedback.trim() || loading}
              className="flex-1 px-4 py-2.5 rounded-lg bg-p2-bg border border-p2-border text-p2-text text-sm font-semibold hover:bg-orange-100 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
            >
              Send feedback
            </button>
            <button
              onClick={() => { setMode("idle"); setFeedback(""); }}
              className="px-4 py-2.5 rounded-lg border border-edge text-ink-secondary text-sm hover:bg-surface transition-colors"
            >
              Cancel
            </button>
          </div>
        </div>
      )}

      {mode === "idle" && (
        <div className="flex gap-3">
          <button
            onClick={onApprove}
            disabled={loading}
            className="flex-1 px-4 py-3 rounded-xl bg-green-50 border border-green-200 text-green-700 text-sm font-semibold hover:bg-green-100 active:scale-[0.99] disabled:opacity-40 disabled:cursor-not-allowed transition-all duration-150"
          >
            {loading ? "Processing…" : approveLabel}
          </button>
          <button
            onClick={() => setMode("rejecting")}
            disabled={loading}
            className="px-4 py-3 rounded-xl border border-edge text-ink-secondary text-sm font-medium hover:bg-surface hover:text-ink disabled:opacity-40 disabled:cursor-not-allowed transition-all duration-150"
          >
            Reject
          </button>
        </div>
      )}
    </div>
  );
}
