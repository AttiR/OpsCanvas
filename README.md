# OpsCanvas

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.12-3776AB?style=for-the-badge&logo=python&logoColor=white"/>
  <img src="https://img.shields.io/badge/LangGraph-0.2-FF6B35?style=for-the-badge&logoColor=white"/>
  <img src="https://img.shields.io/badge/React-18-61DAFB?style=for-the-badge&logo=react&logoColor=black"/>
  <img src="https://img.shields.io/badge/TypeScript-5.5-3178C6?style=for-the-badge&logo=typescript&logoColor=white"/>
  <img src="https://img.shields.io/badge/AWS_Lambda-FF9900?style=for-the-badge&logo=awslambda&logoColor=white"/>
  <img src="https://img.shields.io/badge/Claude_Sonnet-6B4FBB?style=for-the-badge&logo=anthropic&logoColor=white"/>
</p>

<p align="center">
  <a href="https://github.com/AttiR/OpsCanvas/actions/workflows/ci.yml">
    <img src="https://github.com/AttiR/OpsCanvas/actions/workflows/ci.yml/badge.svg" alt="CI"/>
  </a>
  <a href="https://github.com/AttiR/OpsCanvas/actions/workflows/cd-backend.yml">
    <img src="https://github.com/AttiR/OpsCanvas/actions/workflows/cd-backend.yml/badge.svg" alt="CD Backend"/>
  </a>
  <a href="https://github.com/AttiR/OpsCanvas/actions/workflows/cd-frontend.yml">
    <img src="https://github.com/AttiR/OpsCanvas/actions/workflows/cd-frontend.yml/badge.svg" alt="CD Frontend"/>
  </a>
  <img src="https://img.shields.io/badge/Multi--Agent-LangGraph-FF6B35?style=flat"/>
  <img src="https://img.shields.io/badge/License-MIT-6B7280?style=flat"/>
</p>

**Multi-agent incident response orchestration.** When an alert fires, OpsCanvas deploys four specialised AI agents in a LangGraph state machine: Triage classifies severity, Researcher queries Sourciq runbooks and live status pages, Synthesiser drafts a structured incident summary, and human-in-the-loop approval gates every action before it executes.

**Live:** [opscanvas.vercel.app](https://opscanvas.vercel.app) &nbsp;·&nbsp; **API:** [Health check](https://your-lambda-url.execute-api.eu-north-1.amazonaws.com/prod/health)

---

## The problem

Incident response is the most time-critical activity in software operations. When a production system degrades at 2am, the on-call engineer must:

1. Parse the alert and classify its severity
2. Find the relevant runbook across distributed documentation systems
3. Check external dependency status pages for upstream failures
4. Synthesise all context into a coherent incident summary
5. Decide on immediate actions and communicate to stakeholders
6. Create a ticket and post to the incident Slack channel

Each of these steps requires context from a different source. A senior SRE does this efficiently because they have accumulated institutional knowledge — they know where the runbooks live, which dependencies are flaky, what worked last time. A junior engineer does not. Even senior engineers make mistakes at 2am under pressure.

OpsCanvas automates the information gathering and synthesis stages while keeping humans in control of decisions. The system does not act autonomously — it prepares and presents, then waits for human approval before any external action executes.

---

## What makes this a senior-level system

Most "AI for incident response" demos pass an alert to an LLM and display the output. OpsCanvas is architecturally different in three ways:

**Explicit state management with LangGraph.** The agent workflow is a typed state machine with named nodes and conditional edges. The graph structure is visible, debuggable, and testable independently of the LLMs driving it. This is the key difference from CrewAI or AutoGen: state transitions are explicit, not emergent.

**Structured output at every agent boundary.** Each agent returns a Pydantic model, not a string. The Triage agent returns `TriageResult(severity, affected_services, initial_assessment)`. The Researcher agent returns `ResearchResult(runbooks_found, status_page_data, similar_incidents)`. These typed boundaries mean failures are caught at agent handoffs, not silently propagated as hallucinated strings.

**Human-in-the-loop as a first-class workflow node.** The approval gate is not an afterthought — it is a named node in the LangGraph state machine with a defined interrupt mechanism. The graph literally pauses and waits for human input. This models the correct pattern for AI systems with real-world consequences: automation with oversight, not automation instead of oversight.

---

## Agent architecture

```
Incoming alert (PagerDuty webhook / CloudWatch alarm / manual)
         │
         ▼
┌────────────────────────────────────────────────────────────┐
│              LangGraph State Machine                        │
│                                                            │
│  ┌─────────────┐                                           │
│  │   TRIAGE    │  Classify severity (P1/P2/P3/P4)          │
│  │   AGENT     │  Identify affected services               │
│  │             │  Output: TriageResult (typed Pydantic)    │
│  └──────┬──────┘                                           │
│         │ conditional edge: P4 → auto-close               │
│         │ P1/P2/P3 → research                             │
│         ▼                                                  │
│  ┌─────────────┐                                           │
│  │ RESEARCHER  │  Query Sourciq for relevant runbooks      │
│  │   AGENT     │  Search web: status pages, GitHub issues  │
│  │             │  Cross-reference similar past incidents   │
│  │             │  Output: ResearchResult (typed Pydantic)  │
│  └──────┬──────┘                                           │
│         ▼                                                  │
│  ┌─────────────┐                                           │
│  │ SYNTHESISER │  Merge triage + research context          │
│  │   AGENT     │  Draft incident summary (structured)      │
│  │             │  Propose immediate actions                │
│  │             │  Output: IncidentSummary (typed Pydantic) │
│  └──────┬──────┘                                           │
│         ▼                                                  │
│  ┌─────────────┐                                           │
│  │   HUMAN     │  ← React UI: approve / reject / edit     │
│  │   REVIEW    │  Graph pauses here (LangGraph interrupt)  │
│  │ (interrupt) │  Human can modify summary before approve  │
│  └──────┬──────┘                                           │
│         │ approve → execute                                │
│         │ reject  → loop back to Synthesiser + feedback   │
│         ▼                                                  │
│  ┌─────────────┐                                           │
│  │   ACTION    │  Post approved summary to Slack           │
│  │   AGENT     │  Create JIRA incident ticket              │
│  │             │  Update incident status                   │
│  └─────────────┘                                           │
└────────────────────────────────────────────────────────────┘
```

---

## Why LangGraph over CrewAI

| Concern | LangGraph | CrewAI |
|---------|-----------|--------|
| State management | Explicit typed state object passed between nodes | Implicit — agents share memory through framework abstractions |
| Control flow | Conditional edges defined in code — visible and testable | Role-based — emergent from agent prompts |
| Human-in-the-loop | First-class interrupt mechanism built into the graph | Bolted on via callbacks |
| Debugging | Single state object at every node — inspectable | Hard to trace which agent produced which output |
| Production suitability | Deterministic graph structure — same input = same path | Non-deterministic by design |
| Portfolio signal | Shows understanding of state machine theory | Shows ability to use a framework |

The correct choice for production incident response is LangGraph. Determinism, traceability, and human oversight are not optional in a system that posts to Slack and creates tickets.

---

## Tech stack

| Layer | Technology | Rationale |
|-------|-----------|-----------|
| Agent orchestration | LangGraph 0.2 | Explicit state machine; human-in-the-loop interrupt; production-grade |
| LLM | Claude Sonnet | All 4 agents; structured output via tool_use; consistent instruction following |
| Web search | Tavily API | Structured web search for status pages and known issues; free tier |
| Knowledge base | Sourciq (Agent 2) | Runbook retrieval via the RAG system built in this portfolio |
| Backend | FastAPI + Python 3.12 | Async; Lambda via Mangum; same pattern as Sourciq |
| Compute | AWS Lambda (eu-north-1) | Scale to zero; consistent with portfolio |
| Frontend | React 18 + TypeScript strict | Approval UI; real-time graph state via WebSocket |
| Frontend hosting | Vercel | HTTPS; CDN; free tier |
| Auth | Google OAuth | Same pattern as Sourciq; 3 lifetime runs per account |
| Task queue | Redis (Upstash free tier) | Agent run state persisted across Lambda invocations |
| Notifications | Slack Webhook | Action agent output channel |

---

## Integration with Sourciq (Agent 2)

OpsCanvas calls Sourciq's `/api/query` endpoint as a tool available to the Researcher agent. When a Kubernetes pod crash-loops, the Researcher queries:

```
"What is the recovery procedure for a pod in CrashLoopBackOff?"
```

Sourciq returns a cited answer from the indexed runbooks. The Researcher includes this in its `ResearchResult` and the Synthesiser incorporates it into the incident summary with proper attribution.

This is the portfolio coherence story: Agent 2 is the knowledge base, Agent 3 is the operational intelligence layer that uses it.

---

## State schema

```python
class IncidentState(TypedDict):
    # Input
    alert_id:         str
    alert_source:     Literal["pagerduty", "cloudwatch", "manual"]
    alert_payload:    dict[str, Any]

    # Triage output
    severity:         Literal["P1", "P2", "P3", "P4"] | None
    affected_services: list[str]
    triage_reasoning: str

    # Research output
    runbooks_found:   list[RunbookResult]
    status_page_data: list[StatusPageResult]
    similar_incidents: list[SimilarIncident]

    # Synthesis output
    incident_summary: str
    proposed_actions: list[str]
    draft_slack_message: str

    # Human review
    human_decision:   Literal["approved", "rejected"] | None
    human_feedback:   str | None
    human_edits:      dict[str, str] | None

    # Action output
    slack_posted:     bool
    jira_ticket_id:   str | None

    # Metadata
    run_id:           str
    created_at:       str
    completed_at:     str | None
    retry_count:      int
```

---

## Secrets and cost

**Secrets:** Google OAuth client ID, Anthropic API key, Tavily API key, Sourciq API URL, Slack webhook URL, Upstash Redis URL. All via GitHub Secrets — zero in repository.

**Cost at portfolio scale:**

| Service | Cost |
|---------|------|
| AWS Lambda + API Gateway | $0 (free tier) |
| Vercel | $0 (free tier) |
| Upstash Redis | $0 (free tier — 10K commands/day) |
| Tavily | $0 (free tier — 1K searches/month) |
| Slack webhooks | $0 |
| **Total infrastructure** | **$0/month** |

Anthropic API: ~$0.02 per incident run (4 agent calls × ~500 tokens each at Sonnet pricing).

---

## Build plan

| Day | Deliverable |
|-----|------------|
| 1 | LangGraph state machine, Triage + Researcher agents, Sourciq integration |
| 2 | Synthesiser agent, human-in-the-loop interrupt, structured Pydantic outputs |
| 3 | Action agent (Slack), React approval UI, Google Auth, WebSocket state updates |
| 4 | AWS Lambda deploy, GitHub Actions CI/CD, production README |

---

## Project structure

```
OpsCanvas/
├── backend/
│   ├── app/
│   │   ├── agents/
│   │   │   ├── triage.py          Severity classification agent
│   │   │   ├── researcher.py      Runbook + status page research agent
│   │   │   ├── synthesiser.py     Incident summary generation agent
│   │   │   └── action.py          Slack + JIRA action agent
│   │   ├── graph/
│   │   │   ├── state.py           IncidentState TypedDict
│   │   │   ├── nodes.py           LangGraph node functions
│   │   │   ├── edges.py           Conditional edge logic
│   │   │   └── builder.py         StateGraph assembly
│   │   ├── api/
│   │   │   ├── incidents.py       POST /incidents · GET /incidents/:id
│   │   │   └── review.py          POST /incidents/:id/approve|reject
│   │   ├── auth/                  Google OAuth (same as Sourciq)
│   │   ├── core/                  config · models · exceptions
│   │   └── integrations/
│   │       ├── sourciq.py         Sourciq RAG client
│   │       ├── tavily.py          Web search client
│   │       └── slack.py           Slack webhook client
│   ├── lambda_handler.py          Mangum ASGI adapter
│   ├── main.py                    FastAPI app
│   ├── requirements.txt
│   └── template.yaml              AWS SAM
├── frontend/
│   └── src/
│       ├── components/
│       │   ├── IncidentCard.tsx   Incident summary display
│       │   ├── ApprovalPanel.tsx  Human review + edit interface
│       │   ├── AgentTimeline.tsx  Real-time graph state display
│       │   └── AlertInput.tsx     Manual alert submission
│       ├── pages/
│       │   ├── LoginPage.tsx
│       │   └── DashboardPage.tsx
│       ├── context/
│       │   └── AuthContext.tsx
│       └── api/
│           └── client.ts
├── tests/
│   ├── test_agents.py             Agent output validation
│   ├── test_graph.py              State machine flow tests
│   └── test_state.py              State schema tests
├── .github/workflows/
│   ├── ci.yml
│   ├── cd-backend.yml
│   └── cd-frontend.yml
└── Makefile
```


---

*Built by Attiu Rehman &nbsp;·&nbsp; [LinkedIn](https://linkedin.com/in/attiu-rehman) &nbsp;·&nbsp; [GitHub](https://github.com/AttiR)*
