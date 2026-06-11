/**
 * OpsCanvas — AgentTimeline
 * Light mode, Linear-grade. Shows LangGraph node states.
 * Clean typography, subtle colour, maximum clarity.
 */

import type { Decision, PipelinePhase, RunStatus, Severity } from "../types/api";

interface AgentTimelineProps {
  status:         RunStatus | "idle";
  pipelinePhase?: PipelinePhase | null;
  severity:       Severity | null;
  humanDecision?: Decision | null;
  slackPosted?:   boolean;
}

type NodeState = "pending" | "running" | "complete" | "skipped";

const NODES = [
  { id: "triage",       label: "Triage",        sub: "Classifying severity…" },
  { id: "researcher",   label: "Researcher",    sub: "Querying Sourciq + Tavily…" },
  { id: "synthesiser",  label: "Synthesiser",   sub: "Drafting summary…" },
  { id: "human_review", label: "Human Review",  sub: "Awaiting your decision" },
  { id: "action",       label: "Action",        sub: "Posting to Slack…" },
] as const;

const PHASE_ORDER: PipelinePhase[] = [
  "triage",
  "researcher",
  "synthesiser",
  "human_review",
  "action",
];

function getStateFromPhase(
  nodeId:        string,
  pipelinePhase: PipelinePhase,
  severity:      Severity | null,
): NodeState {
  if (severity === "P4" && nodeId !== "triage") return "skipped";

  const activeIdx = PHASE_ORDER.indexOf(pipelinePhase);
  const nodeIdx   = PHASE_ORDER.indexOf(nodeId as PipelinePhase);
  if (nodeIdx < 0 || activeIdx < 0) return "pending";
  if (nodeIdx < activeIdx)  return "complete";
  if (nodeIdx === activeIdx) return "running";
  return "pending";
}

function getState(
  nodeId:        string,
  status:        RunStatus | "idle",
  severity:      Severity | null,
  humanDecision: Decision | null | undefined,
  pipelinePhase: PipelinePhase | null | undefined,
): NodeState {
  if (status === "idle") return "pending";
  if (severity === "P4" && nodeId !== "triage") return "skipped";

  if (status === "running" && pipelinePhase && !humanDecision) {
    return getStateFromPhase(nodeId, pipelinePhase, severity);
  }

  switch (status) {
    case "running":
      if (humanDecision === "approved") {
        if (nodeId === "action") return "running";
        if (nodeId === "triage" || nodeId === "researcher"
            || nodeId === "synthesiser" || nodeId === "human_review") {
          return "complete";
        }
        return "pending";
      }
      if (humanDecision === "rejected") {
        if (nodeId === "synthesiser") return "running";
        if (nodeId === "triage" || nodeId === "researcher"
            || nodeId === "human_review") {
          return "complete";
        }
        return "pending";
      }
      return nodeId === "triage" ? "running" : "pending";

    case "awaiting_review":
      if (nodeId === "triage")       return "complete";
      if (nodeId === "researcher")   return "complete";
      if (nodeId === "synthesiser")  return "complete";
      if (nodeId === "human_review") return "running";
      return "pending";

    case "completed":
      return "complete";

    case "failed":
      return "pending";

    default:
      return "pending";
  }
}

function nodeSub(
  nodeId: string,
  state:  NodeState,
  humanDecision: Decision | null | undefined,
  slackPosted: boolean | undefined,
): string {
  const node = NODES.find(n => n.id === nodeId);
  if (!node) return "";
  if (state === "skipped")  return "Auto-closed (P4)";
  if (state === "complete") {
    if (nodeId === "human_review" && humanDecision === "approved") return "Approved";
    if (nodeId === "human_review" && humanDecision === "rejected") return "Rejected — revising";
    if (nodeId === "action" && slackPosted) return "Posted to Slack";
    return "Complete";
  }
  if (state === "running") return node.sub;
  return "Pending";
}

const CONTAINER_CLS: Record<NodeState, string> = {
  pending:  "border-edge bg-canvas text-ink-tertiary",
  running:  "border-p2-border bg-p2-bg text-p2-text",
  complete: "border-green-200 bg-green-50 text-green-700",
  skipped:  "border-edge-subtle bg-surface text-ink-disabled",
};

const DOT_CLS: Record<NodeState, string> = {
  pending:  "bg-ink-disabled",
  running:  "bg-p2-dot animate-pulse-dot",
  complete: "bg-green-500",
  skipped:  "bg-edge",
};

function Spinner() {
  return (
    <svg className="animate-spin-fast w-3.5 h-3.5 flex-shrink-0"
         viewBox="0 0 24 24" fill="none" aria-hidden>
      <circle cx="12" cy="12" r="10"
              stroke="currentColor" strokeWidth="2.5" strokeOpacity="0.2"/>
      <path d="M12 2a10 10 0 0 1 10 10"
            stroke="currentColor" strokeWidth="2.5" strokeLinecap="round"/>
    </svg>
  );
}

export default function AgentTimeline({
  status, pipelinePhase, severity, humanDecision, slackPosted,
}: AgentTimelineProps) {
  return (
    <div>
      <p className="label-caps mb-3">Pipeline</p>
      <div className="space-y-1.5">
        {NODES.map(node => {
          const s = getState(node.id, status, severity, humanDecision, pipelinePhase);
          return (
            <div key={node.id}
                 className={`flex items-center gap-2.5 px-3 py-2.5
                             rounded-lg border transition-all duration-200
                             ${CONTAINER_CLS[s]}`}>
              <div className={`w-1.5 h-1.5 rounded-full flex-shrink-0
                               ${DOT_CLS[s]}`} aria-hidden />
              <div className="flex-1 min-w-0">
                <p className="text-xs font-medium leading-none mb-0.5">
                  {node.label}
                </p>
                <p className="text-2xs leading-none opacity-70">
                  {nodeSub(node.id, s, humanDecision, slackPosted)}
                </p>
              </div>
              {s === "running"  && <Spinner />}
              {s === "complete" && (
                <svg className="w-3.5 h-3.5 flex-shrink-0 text-green-500"
                     viewBox="0 0 16 16" fill="currentColor" aria-hidden>
                  <path d="M13.5 4.5L6.5 11.5L3 8"/>
                  <path fillRule="evenodd"
                        d="M6.5 12.207L2.293 8l.707-.707L6.5 10.793l6.5-6.5.707.707-7.207 7.207z"/>
                </svg>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
