// OpsCanvas — usePollIncident hook
// Polls GET /incidents/:run_id every 3 seconds until
// status reaches awaiting_review, completed, or failed.

import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "../api/client";
import type { IncidentRun, RunStatus } from "../types/api";

const POLL_INTERVAL_MS = 3_000;
const TERMINAL_STATUSES: RunStatus[] = [
  "awaiting_review",
  "completed",
  "failed",
  "escalated",
  "expired",
];

interface PollState {
  run:     IncidentRun | null;
  error:   string | null;
  polling: boolean;
}

export function usePollIncident(
  run_id:     string | null,
  credential: string | null,
  seedRun:    IncidentRun | null = null,
  enabled:    boolean = true,
) {
  const [state, setState] = useState<PollState>({
    run:     null,
    error:   null,
    polling: false,
  });

  const timerRef  = useRef<ReturnType<typeof setInterval> | null>(null);
  const activeRef = useRef(false);

  const stopPolling = useCallback(() => {
    activeRef.current = false;
    if (timerRef.current) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }
    setState(s => ({ ...s, polling: false }));
  }, []);

  // Apply seed run immediately (e.g. review API response) without waiting for poll
  useEffect(() => {
    if (seedRun && seedRun.run_id === run_id) {
      setState(s => ({ ...s, run: seedRun }));
    }
  }, [seedRun, run_id]);

  useEffect(() => {
    if (!run_id || !credential || !enabled) {
      stopPolling();
      return;
    }

    activeRef.current = true;
    setState(s => {
      const cached = s.run?.run_id === run_id ? s.run : null;
      // After reject, drop a stale awaiting_review snapshot so we don't flash the old summary
      const run =
        cached &&
        seedRun?.run_id === run_id &&
        seedRun.status === "running" &&
        cached.status === "awaiting_review"
          ? seedRun
          : cached;
      return { run, error: null, polling: true };
    });

    const poll = async () => {
      if (!activeRef.current) return;
      try {
        const run = await api.getIncident(run_id, credential);
        if (!activeRef.current) return;
        setState({ run, error: null, polling: true });
        if (TERMINAL_STATUSES.includes(run.status)) {
          stopPolling();
        }
      } catch (err) {
        if (!activeRef.current) return;
        const msg = err instanceof ApiError ? err.message : "Polling failed";
        setState({ run: null, error: msg, polling: false });
        stopPolling();
      }
    };

    void poll();
    timerRef.current = setInterval(poll, POLL_INTERVAL_MS);

    return () => stopPolling();
  }, [run_id, credential, stopPolling, enabled, seedRun]);

  return { ...state, stopPolling };
}
