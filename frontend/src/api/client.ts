// OpsCanvas — API Client
// Typed fetch wrapper for all backend endpoints.

import type {
  IncidentRun,
  ListIncidentsResponse,
  ReviewRequest,
  SubmitAlertRequest,
  SubmitAlertResponse,
} from "../types/api";

const BASE_URL = (
  import.meta.env.VITE_API_BASE_URL?.trim() || "http://localhost:8001"
).replace(/\/$/, "");

export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

async function request<T>(
  path:       string,
  options:    RequestInit = {},
  credential: string | null = null,
): Promise<T> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(options.headers as Record<string, string> ?? {}),
  };

  if (credential) {
    headers["Authorization"] = `Bearer ${credential}`;
  }

  let res: Response;
  try {
    res = await fetch(`${BASE_URL}${path}`, {
      ...options,
      headers,
    });
  } catch (err) {
    const detail = err instanceof Error ? err.message : "Network error";
    throw new ApiError(
      0,
      `Cannot reach API (${BASE_URL}): ${detail}. Check VITE_API_BASE_URL and CORS/ALLOWED_ORIGINS.`,
    );
  }

  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const body = await res.json();
      detail = body.detail ?? detail;
    } catch {
      // ignore parse error
    }
    throw new ApiError(res.status, detail);
  }

  return res.json() as Promise<T>;
}

// ── Incident API ──────────────────────────────────────────────────

export const api = {
  health(): Promise<{ status: string }> {
    return request("/health");
  },

  submitAlert(
    body:       SubmitAlertRequest,
    credential: string,
  ): Promise<SubmitAlertResponse> {
    return request("/api/incidents", {
      method: "POST",
      body:   JSON.stringify(body),
    }, credential);
  },

  getIncident(
    run_id:     string,
    credential: string,
  ): Promise<IncidentRun> {
    return request(`/api/incidents/${run_id}`, {}, credential);
  },

  reviewIncident(
    run_id:     string,
    body:       ReviewRequest,
    credential: string,
  ): Promise<IncidentRun> {
    return request(`/api/incidents/${run_id}/review`, {
      method: "POST",
      body:   JSON.stringify(body),
    }, credential);
  },

  listIncidents(credential: string): Promise<ListIncidentsResponse> {
    return request("/api/incidents", {}, credential);
  },
};
