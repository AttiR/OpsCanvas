// OpsCanvas — API Types
// Complete type definitions for all API responses and state.

export type AlertSource = "cloudwatch" | "pagerduty" | "manual";
export type Severity    = "P1" | "P2" | "P3" | "P4";
export type RunStatus   = "running" | "awaiting_review" | "completed" | "failed" | "escalated" | "expired";
export type Decision    = "approved" | "rejected";
export type PipelinePhase =
  | "triage"
  | "researcher"
  | "synthesiser"
  | "human_review"
  | "action";

// ── API Request types ─────────────────────────────────────────────

export interface SubmitAlertRequest {
  alert_source:  AlertSource;
  alert_payload: Record<string, unknown>;
  alert_id?:     string;
}

export interface ReviewRequest {
  decision: Decision;
  feedback?: string;
}

// ── API Response types ────────────────────────────────────────────

export interface SubmitAlertResponse {
  run_id:  string;
  status:  string;
  message: string;
}

export interface IncidentRun {
  run_id:             string;
  status:             RunStatus;
  pipeline_phase:     PipelinePhase | null;
  severity:           Severity | null;
  affected_services:  string[];
  incident_summary:   string;
  proposed_actions:   string[];
  draft_slack_msg:    string;
  human_decision:     Decision | null;
  retry_count:        number;
  slack_posted:       boolean;
}

export interface ListIncidentsResponse {
  run_ids: string[];
  count:   number;
}

// ── UI state types ────────────────────────────────────────────────

export type AppStatus =
  | { type: "idle" }
  | { type: "submitting" }
  | { type: "polling"; run_id: string; pendingDecision?: Decision; minRetryAfterReject?: number }
  | { type: "awaiting_review"; run: IncidentRun }
  | { type: "reviewing"; run_id: string; decision: Decision }
  | { type: "completed"; run: IncidentRun }
  | { type: "action_failed"; run: IncidentRun }
  | { type: "failed"; message: string };

export interface User {
  email:      string;
  name:       string | null;
  avatar_url: string | null;
}

// ── Example alert payloads ────────────────────────────────────────

export interface ExampleAlert {
  label:        string;
  description:  string;
  severity_hint: string;
  payload:      Record<string, unknown>;
}

export const EXAMPLE_ALERTS: ExampleAlert[] = [
  {
    label:        "Payment service down",
    description:  "Critical — revenue impact, full outage",
    severity_hint:"P1",
    payload: {
      AlarmName:        "CRITICAL-PaymentService-FullOutage",
      AlarmDescription: "Payment service returning 100% errors. Revenue impact. All transactions failing.",
      NewStateValue:    "ALARM",
      Region:           "eu-north-1",
      Trigger: {
        MetricName: "5XXError",
        Namespace:  "AWS/ApiGateway",
        Threshold:  100,
      },
    },
  },
  {
    label:        "High error rate",
    description:  "Major — error rate > 25% for 10 minutes",
    severity_hint:"P2",
    payload: {
      AlarmName:        "HighErrorRate-PaymentService",
      AlarmDescription: "Payment service error rate exceeded 25% for 10 minutes. Significant user impact.",
      NewStateValue:    "ALARM",
      Region:           "eu-north-1",
      Trigger: {
        MetricName: "5XXError",
        Namespace:  "AWS/ApiGateway",
        Threshold:  25,
        Period:     600,
      },
    },
  },
  {
    label:        "Elevated latency",
    description:  "Minor — p95 latency > 2s",
    severity_hint:"P3",
    payload: {
      AlarmName:        "HighLatency-APIGateway",
      AlarmDescription: "API Gateway p95 latency exceeded 2000ms. Limited user impact.",
      NewStateValue:    "ALARM",
      Region:           "eu-north-1",
      Trigger: {
        MetricName:        "Latency",
        ExtendedStatistic: "p95",
        Threshold:         2000,
      },
    },
  },
];
