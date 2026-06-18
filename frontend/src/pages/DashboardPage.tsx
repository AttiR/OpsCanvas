/**
 * OpsCanvas — Dashboard Page
 * Linear × Vercel aesthetic. White chrome, zinc text scale.
 */

import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "../api/client";
import { useAuth } from "../context/AuthContext";
import { usePollIncident } from "../hooks/usePollIncident";
import AgentTimeline from "../components/AgentTimeline";
import ApprovalPanel from "../components/ApprovalPanel";
import type { AppStatus, Decision, ExampleAlert, IncidentRun, RunStatus } from "../types/api";
import { EXAMPLE_ALERTS } from "../types/api";

interface QuotaInfo {
  runs_used:      number;
  runs_remaining: number;
  runs_limit:     number;
}

function Spinner({ size = 14 }: { size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      className="animate-spin-fast"
      aria-hidden
    >
      <circle cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="2.5" strokeOpacity="0.15" />
      <path d="M12 2a10 10 0 0 1 10 10" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" />
    </svg>
  );
}

function AlertInputForm({
  onSubmit,
  loading,
  disabled,
}: {
  onSubmit: (payload: Record<string, unknown>) => void;
  loading:  boolean;
  disabled?: boolean;
}) {
  const [mode, setMode]         = useState<"example" | "json">("example");
  const [selected, setSelected] = useState<ExampleAlert>(EXAMPLE_ALERTS[0]);
  const [jsonRaw, setJsonRaw]   = useState("");
  const [jsonErr, setJsonErr]   = useState<string | null>(null);

  const handleSubmit = () => {
    if (mode === "example") {
      onSubmit(selected.payload);
    } else {
      try {
        onSubmit(JSON.parse(jsonRaw));
        setJsonErr(null);
      } catch {
        setJsonErr("Invalid JSON — check syntax");
      }
    }
  };

  const SEV_CLS: Record<string, string> = {
    P1: "text-p1-text bg-p1-bg border-p1-border",
    P2: "text-p2-text bg-p2-bg border-p2-border",
    P3: "text-p3-text bg-p3-bg border-p3-border",
  };

  return (
    <div className="space-y-4">
      <div className="flex gap-1 p-1 bg-surface border border-edge rounded-lg w-fit">
        {(["example", "json"] as const).map(m => (
          <button
            key={m}
            onClick={() => setMode(m)}
            className={`px-3 py-1.5 rounded-md text-xs font-medium transition-all ${
              mode === m
                ? "bg-canvas shadow-xs text-ink border border-edge"
                : "text-ink-secondary hover:text-ink"
            }`}
          >
            {m === "example" ? "Example alerts" : "Custom JSON"}
          </button>
        ))}
      </div>

      {mode === "example" && (
        <div className="space-y-2">
          {EXAMPLE_ALERTS.map(alert => (
            <button
              key={alert.label}
              onClick={() => setSelected(alert)}
              className={`w-full text-left px-4 py-3.5 rounded-xl border transition-all duration-150 ${
                selected.label === alert.label
                  ? "border-brand bg-brand-muted shadow-xs"
                  : "border-edge bg-canvas hover:border-edge-strong hover:shadow-xs"
              }`}
            >
              <div className="flex items-center gap-2 mb-1">
                <span className={`text-2xs font-semibold px-2 py-0.5 rounded-full border ${SEV_CLS[alert.severity_hint] ?? SEV_CLS.P2}`}>
                  {alert.severity_hint}
                </span>
                <span className="text-sm font-semibold text-ink">{alert.label}</span>
              </div>
              <p className="text-xs text-ink-secondary">{alert.description}</p>
            </button>
          ))}
        </div>
      )}

      {mode === "json" && (
        <div>
          <textarea
            value={jsonRaw}
            onChange={e => { setJsonRaw(e.target.value); setJsonErr(null); }}
            placeholder={'{\n  "AlarmName": "HighErrorRate",\n  "AlarmDescription": "...",\n  "NewStateValue": "ALARM"\n}'}
            rows={8}
            className="w-full bg-canvas border border-edge rounded-xl px-4 py-3 text-sm font-mono text-ink placeholder:text-ink-disabled focus:outline-none focus:ring-2 focus:ring-brand focus:border-brand transition-all"
          />
          {jsonErr && (
            <p className="text-xs text-p1-text font-mono mt-1">{jsonErr}</p>
          )}
        </div>
      )}

      <button
        onClick={handleSubmit}
        disabled={disabled || loading || (mode === "json" && !jsonRaw.trim())}
        className="w-full px-4 py-3 rounded-xl bg-brand hover:bg-brand-hover text-white text-sm font-semibold active:scale-[0.99] disabled:opacity-40 disabled:cursor-not-allowed transition-all duration-150 shadow-xs flex items-center justify-center gap-2"
      >
        {loading && <Spinner size={13} />}
        {loading ? "Submitting…" : "Submit alert"}
      </button>
    </div>
  );
}

function AnswerSkeleton() {
  return (
    <div className="card p-5 space-y-3" role="status" aria-label="Loading…">
      <div className="skeleton h-4 w-20" />
      <div className="skeleton h-3.5 w-full" />
      <div className="skeleton h-3.5 w-5/6" />
      <div className="skeleton h-3.5 w-4/5" />
      <div className="pt-2 space-y-2">
        <div className="skeleton h-14 w-full rounded-xl" />
        <div className="skeleton h-14 w-full rounded-xl" />
      </div>
    </div>
  );
}

function CompletedCard({ run }: { run: IncidentRun }) {
  return (
    <div className="card p-5 border-green-200 animate-slide-up">
      <div className="flex items-center gap-2 mb-4">
        <div className="w-5 h-5 rounded-full bg-green-100 border border-green-200 flex items-center justify-center">
          <svg className="w-3 h-3 text-green-600" viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round">
            <path d="M10 3L5 8.5L2 5.5" />
          </svg>
        </div>
        <p className="text-sm font-semibold text-green-700">Incident resolved</p>
      </div>
      <div className="space-y-1.5 text-xs font-mono text-ink-tertiary">
        <p>run_id      <span className="text-ink ml-2">{run.run_id.slice(0, 12)}…</span></p>
        <p>severity    <span className="text-ink ml-2">{run.severity}</span></p>
        <p>decision    <span className="text-green-600 ml-2">{run.human_decision}</span></p>
        <p>
          slack_posted
          <span className={`ml-2 ${run.slack_posted ? "text-green-600" : "text-ink-disabled"}`}>
            {String(run.slack_posted)}
          </span>
        </p>
      </div>
    </div>
  );
}

function QuotaBadge({ quota }: { quota: QuotaInfo }) {
  const cls =
    quota.runs_remaining === 0
      ? "bg-p1-bg border-p1-border text-p1-text"
      : quota.runs_remaining === 1
        ? "bg-p2-bg border-p2-border text-p2-text"
        : "bg-surface border-edge text-ink-secondary";

  const dotCls =
    quota.runs_remaining === 0 ? "bg-p1-dot"
    : quota.runs_remaining === 1 ? "bg-p2-dot"
    : "bg-agent-complete";

  const label =
    quota.runs_remaining === 0
      ? `No runs left (${quota.runs_limit} max)`
      : `${quota.runs_remaining} of ${quota.runs_limit} runs left`;

  return (
    <div
      className={`flex items-center gap-1.5 px-2.5 py-1 rounded-full border text-xs font-medium transition-colors ${cls}`}
      title={`${quota.runs_used ?? quota.runs_limit - quota.runs_remaining} used · ${quota.runs_limit} lifetime limit`}
    >
      <span className={`w-1.5 h-1.5 rounded-full flex-shrink-0 ${dotCls}`} />
      {label}
    </div>
  );
}

export default function DashboardPage() {
  const { credential, user, signOut } = useAuth();
  const [appStatus, setAppStatus]     = useState<AppStatus>({ type: "idle" });
  const [pollSeed, setPollSeed]       = useState<IncidentRun | null>(null);
  const [quota, setQuota]             = useState<QuotaInfo | null>(null);
  const [quotaLoading, setQuotaLoading] = useState(false);
  const [quotaError, setQuotaError]     = useState(false);

  const refreshQuota = useCallback(() => {
    if (!credential) return;
    setQuotaLoading(true);
    setQuotaError(false);
    api.getQuota(credential)
      .then((data) => {
        setQuota({
          runs_used:      data.runs_used,
          runs_remaining: data.runs_remaining,
          runs_limit:     data.runs_limit,
        });
      })
      .catch(() => {
        setQuota(null);
        setQuotaError(true);
      })
      .finally(() => setQuotaLoading(false));
  }, [credential]);

  useEffect(() => {
    refreshQuota();
  }, [refreshQuota]);

  const runId =
    appStatus.type === "polling"   ? appStatus.run_id :
    appStatus.type === "reviewing" ? appStatus.run_id :
    null;

  const shouldPoll =
    appStatus.type === "polling" ||
    appStatus.type === "submitting" ||
    appStatus.type === "reviewing";

  const { run } = usePollIncident(runId, credential, pollSeed, shouldPoll);

  useEffect(() => {
    if (!run) return;

    if (
      run.status === "completed" &&
      (appStatus.type === "polling" || appStatus.type === "reviewing")
    ) {
      setPollSeed(null);
      setAppStatus({ type: "completed", run });
      return;
    }

    if (appStatus.type !== "polling" && appStatus.type !== "reviewing") return;
    if (run.status === "awaiting_review" && !run.human_decision) {
      const approvedPending =
        (appStatus.type === "polling" && appStatus.pendingDecision === "approved") ||
        (appStatus.type === "reviewing" && appStatus.decision === "approved");
      if (approvedPending) return;
      // Wait for synthesiser retry — stale poll data still has retry_count from before reject
      if (
        appStatus.type === "polling" &&
        appStatus.pendingDecision === "rejected" &&
        appStatus.minRetryAfterReject != null &&
        run.retry_count < appStatus.minRetryAfterReject
      ) return;
      setPollSeed(null);
      setAppStatus({ type: "awaiting_review", run });
    }

    if (
      run.human_decision === "approved" &&
      !run.slack_posted &&
      (run.status === "failed" || run.status === "escalated")
    ) {
      setPollSeed(null);
      setAppStatus({ type: "action_failed", run });
    }
  }, [run, appStatus]);

  const currentRun =
    appStatus.type === "awaiting_review" ? appStatus.run :
    appStatus.type === "completed"       ? appStatus.run :
    run ?? pollSeed;

  const pendingDecision: Decision | null =
    appStatus.type === "reviewing" ? appStatus.decision :
    appStatus.type === "polling"   ? (appStatus.pendingDecision ?? null) :
    null;

  const timelineStatus: RunStatus | "idle" =
    appStatus.type === "idle"            ? "idle"            :
    appStatus.type === "completed"       ? "completed"       :
    appStatus.type === "failed"          ? "failed"          :
    appStatus.type === "action_failed"   ? "failed"          :
    appStatus.type === "awaiting_review" ? "awaiting_review" :
    currentRun?.status === "completed"     ? "completed"       :
    pendingDecision === "approved"         ? "running"         :
    currentRun?.status === "awaiting_review" ? "awaiting_review" :
    pendingDecision                        ? "running"         :
    currentRun?.status === "escalated"     ? "failed"          :
    currentRun?.status === "expired"       ? "failed"          :
    currentRun?.status                     ?? "running";

  const timelineDecision = pendingDecision ?? currentRun?.human_decision ?? null;

  const handleSubmit = useCallback(async (payload: Record<string, unknown>) => {
    if (!credential) return;
    setAppStatus({ type: "submitting" });
    try {
      const res = await api.submitAlert(
        { alert_source: "cloudwatch", alert_payload: payload },
        credential,
      );
      setPollSeed(null);
      setAppStatus({ type: "polling", run_id: res.run_id });
      refreshQuota();
    } catch (err) {
      const message =
        err instanceof ApiError ? err.message :
        err instanceof Error      ? err.message :
        "Submission failed";
      setAppStatus({ type: "failed", message });
    }
  }, [credential, refreshQuota]);

  const handleRetrySlack = useCallback(async () => {
    if (!credential || appStatus.type !== "action_failed") return;
    const run_id = appStatus.run.run_id;
    setAppStatus({ type: "reviewing", run_id, decision: "approved" });
    try {
      const updated = await api.reviewIncident(run_id, { decision: "approved" }, credential);
      setPollSeed(updated);
      if (updated.status === "completed" && updated.slack_posted) {
        setAppStatus({ type: "completed", run: updated });
      } else {
        setAppStatus({ type: "polling", run_id, pendingDecision: "approved" });
      }
    } catch (err) {
      setAppStatus({
        type:    "failed",
        message: err instanceof ApiError ? err.message : "Slack retry failed",
      });
    }
  }, [credential, appStatus]);

  const handleApprove = useCallback(async () => {
    if (!credential || appStatus.type !== "awaiting_review") return;
    const run_id = appStatus.run.run_id;
    setAppStatus({ type: "reviewing", run_id, decision: "approved" });
    try {
      const updated = await api.reviewIncident(run_id, { decision: "approved" }, credential);
      setPollSeed(updated);
      if (updated.status === "completed") {
        setAppStatus({ type: "completed", run: updated });
      } else {
        setAppStatus({ type: "polling", run_id, pendingDecision: "approved" });
      }
    } catch (err) {
      setAppStatus({
        type:    "failed",
        message: err instanceof ApiError ? err.message : "Approval failed",
      });
    }
  }, [credential, appStatus]);

  const handleReject = useCallback(async (feedback: string) => {
    if (!credential || appStatus.type !== "awaiting_review") return;
    const run_id = appStatus.run.run_id;
    setAppStatus({ type: "reviewing", run_id, decision: "rejected" });
    try {
      const updated = await api.reviewIncident(
        run_id, { decision: "rejected", feedback }, credential,
      );
      setPollSeed(updated);
      setAppStatus({
        type:                "polling",
        run_id,
        pendingDecision:     "rejected",
        minRetryAfterReject: updated.retry_count,
      });
    } catch (err) {
      setAppStatus({
        type:    "failed",
        message: err instanceof ApiError ? err.message : "Rejection failed",
      });
    }
  }, [credential, appStatus]);

  const isLoading = appStatus.type === "submitting" || appStatus.type === "reviewing";
  const initial   = (user?.name ?? user?.email ?? "?")[0].toUpperCase();
  const quotaExhausted = quota !== null && quota.runs_remaining === 0;

  return (
    <div className="flex h-screen bg-surface overflow-hidden">

      <aside className="w-[220px] flex-shrink-0 bg-canvas border-r border-edge flex flex-col h-full" aria-label="Navigation">

        <div className="h-[52px] px-4 flex items-center gap-2.5 border-b border-edge">
          <div className="w-6 h-6 rounded-md bg-brand flex items-center justify-center flex-shrink-0">
            <svg width="12" height="12" viewBox="0 0 14 14" fill="none">
              <path d="M7 1L13 4V10L7 13L1 10V4L7 1Z" stroke="white" strokeWidth="1.5" strokeLinejoin="round" />
              <circle cx="7" cy="7" r="1.5" fill="white" />
            </svg>
          </div>
          <span className="text-base font-semibold text-ink tracking-tight">OpsCanvas</span>
        </div>

        <div className="flex-1 overflow-y-auto scrollbar-none px-3 py-4">
          <AgentTimeline
            status={timelineStatus}
            pipelinePhase={currentRun?.pipeline_phase ?? null}
            severity={currentRun?.severity ?? null}
            humanDecision={timelineDecision}
            slackPosted={currentRun?.slack_posted}
          />

          {currentRun && (
            <div className="mt-5 pt-4 border-t border-edge">
              <p className="label-caps mb-2">Current run</p>
              <p className="text-xs font-mono text-ink-tertiary break-all">
                {currentRun.run_id.slice(0, 16)}…
              </p>
            </div>
          )}
        </div>

        <div className="border-t border-edge px-3 py-3 flex items-center gap-2.5">
          {user?.picture
            ? <img src={user.picture} alt="" className="w-6 h-6 rounded-full flex-shrink-0" />
            : <div className="w-6 h-6 rounded-full bg-brand-muted border border-brand-border flex items-center justify-center text-xs font-semibold text-brand-text flex-shrink-0">
                {initial}
              </div>
          }
          <div className="flex-1 min-w-0">
            <p className="text-xs font-medium text-ink truncate">{user?.name ?? user?.email}</p>
            <button
              onClick={signOut}
              className="text-2xs text-ink-tertiary hover:text-brand transition-colors"
            >
              Sign out
            </button>
          </div>
        </div>
      </aside>

      <main className="flex-1 flex flex-col min-w-0">

        <div className="h-[52px] bg-canvas border-b border-edge flex items-center px-6 gap-4 flex-shrink-0">
          <h1 className="text-base font-semibold text-ink flex-1">
            {appStatus.type === "idle"            && "Incident Response"}
            {appStatus.type === "submitting"      && "Submitting…"}
            {appStatus.type === "polling"         && "Processing"}
            {appStatus.type === "awaiting_review" && "Awaiting Review"}
            {appStatus.type === "reviewing"      && "Processing decision…"}
            {appStatus.type === "completed"       && "Resolved"}
            {appStatus.type === "failed"          && "Error"}
          </h1>

          {(appStatus.type === "polling" || appStatus.type === "submitting") && (
            <div className="flex items-center gap-1.5">
              <div className="w-1.5 h-1.5 rounded-full bg-p2-dot animate-pulse-dot" />
              <span className="text-xs font-medium text-p2-text">Live</span>
            </div>
          )}

          {quotaLoading && (
            <span className="text-xs text-ink-tertiary">Loading quota…</span>
          )}
          {!quotaLoading && quota !== null && <QuotaBadge quota={quota} />}
          {!quotaLoading && quota === null && quotaError && (
            <span
              className="text-xs text-p1-text border border-p1-border bg-p1-bg px-2 py-1 rounded-full"
              title="Could not reach GET /api/quota — redeploy backend or check API URL"
            >
              Quota unavailable
            </span>
          )}

          {(appStatus.type === "completed" || appStatus.type === "failed") && (
            <button
              onClick={() => { setPollSeed(null); setAppStatus({ type: "idle" }); }}
              className="text-xs font-medium text-ink-secondary hover:text-ink border border-edge hover:border-edge-strong px-3 py-1.5 rounded-lg bg-canvas hover:bg-surface transition-all duration-150"
            >
              ← New incident
            </button>
          )}
        </div>

        <div className="flex-1 overflow-y-auto bg-surface">
          <div className="max-w-[680px] mx-auto px-6 py-8 space-y-5">

            {appStatus.type === "idle" && (
              <div className="animate-fade-in">
                <div className="mb-6">
                  <h2 className="text-2xl font-semibold text-ink tracking-tight mb-2">
                    Submit an alert
                  </h2>
                  <p className="text-sm text-ink-secondary leading-relaxed">
                    The agent pipeline triages severity, researches runbooks,
                    and drafts an incident summary. You review before any action executes.
                  </p>
                </div>
                {quotaExhausted && (
                  <div className="card p-4 mb-4 border-p1-border bg-p1-bg animate-fade-in">
                    <p className="text-sm font-semibold text-p1-text mb-1">Run limit reached</p>
                    <p className="text-xs text-ink-secondary">
                      You have used all {quota?.runs_limit ?? 5} incident runs for this account.
                    </p>
                  </div>
                )}
                <AlertInputForm
                  onSubmit={handleSubmit}
                  loading={isLoading}
                  disabled={quotaExhausted}
                />
              </div>
            )}

            {appStatus.type === "submitting" && (
              <div className="card p-6 animate-fade-in">
                <div className="flex items-center gap-3 mb-3">
                  <Spinner size={16} />
                  <p className="text-sm font-medium text-ink">Starting agent pipeline…</p>
                </div>
                <p className="text-xs text-ink-secondary">
                  Triage agent is classifying severity and identifying affected services.
                </p>
              </div>
            )}

            {appStatus.type === "polling" && <AnswerSkeleton />}

            {appStatus.type === "awaiting_review" && (
              <div className="animate-slide-up">
                <div className="flex items-center gap-2 mb-5">
                  <div className="w-1.5 h-1.5 rounded-full bg-p2-dot animate-pulse-dot" />
                  <p className="label-caps text-p2-text">Awaiting your review</p>
                </div>
                <ApprovalPanel
                  run={appStatus.run}
                  onApprove={handleApprove}
                  onReject={handleReject}
                  loading={isLoading}
                />
              </div>
            )}

            {appStatus.type === "reviewing" && (
              <div className="card p-6 animate-fade-in">
                <div className="flex items-center gap-3">
                  <Spinner size={16} />
                  <p className="text-sm text-ink">
                    {appStatus.decision === "approved"
                      ? "Approved — running action agent…"
                      : "Feedback sent — Synthesiser rewriting…"}
                  </p>
                </div>
              </div>
            )}

            {appStatus.type === "completed" && (
              <CompletedCard run={appStatus.run} />
            )}

            {appStatus.type === "action_failed" && (
              <div className="card p-5 border-p2-border animate-fade-in space-y-4">
                <div>
                  <p className="text-sm font-semibold text-p2-text mb-1">
                    Approved — Slack post did not complete
                  </p>
                  <p className="text-xs text-ink-secondary">
                    Your approval was recorded but the Slack action failed or was blocked.
                    Check <code className="text-xs">SLACK_WEBHOOK_URL</code> in Lambda env, then retry.
                  </p>
                </div>
                <ApprovalPanel
                  run={appStatus.run}
                  onApprove={handleRetrySlack}
                  onReject={handleReject}
                  loading={isLoading}
                  approveLabel="Retry Slack post"
                />
              </div>
            )}

            {appStatus.type === "failed" && (
              <div className="card p-5 border-p1-border animate-fade-in">
                <p className="text-sm font-semibold text-p1-text mb-1">Error</p>
                <p className="text-xs text-ink-secondary font-mono">{appStatus.message}</p>
              </div>
            )}

          </div>
        </div>
      </main>
    </div>
  );
}
