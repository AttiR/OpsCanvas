# OpsCanvas — Full acceptance checklist (Layers 1–7)

Use this before calling the system production-ready. **Merge gate** vs **quality gate** are separate on purpose.

## CI gates

| Gate | Command | Blocks merge? | Cost |
|------|---------|---------------|------|
| **Merge gate** | `make test` | **Yes** (always) | Free — no LLM |
| **Quality gate** | `make eval` | Only when `EVAL_GATE_ENFORCED=true` | ~$0.02–0.04 / run |
| **CI agent-eval** | Same as `make eval` | Only on PRs that touch agent/eval paths (see below) | Skipped for README/docs/frontend-only |

`agent-eval` runs in CI only when the diff touches paths such as `backend/app/agents/`, `backend/app/graph/`, `evals/`, `tests/eval/`, guardrails, or agent-related requirements — **not** for README typos or frontend-only changes.

### Why `make eval` can fail while CI passes

`make test` runs **mocked** routing (threshold 1.0) and **mocked** golden e2e (≥ 0.80) — pure graph logic.

`make eval` calls the **real model** for triage accuracy (≥ 0.85), synthesis judge (≥ 0.80), and live e2e. Threshold failures mean the model or labels need tuning — not broken infrastructure.

**How to proceed:**

1. Ship with **`make test` green** — routing regressions still block merge.
2. Run `make eval` locally; download CI **agent-eval-results** artifact on every PR.
3. When eval passes consistently, set GitHub **Settings → Variables → `EVAL_GATE_ENFORCED` = `true`** to block merge on LLM quality (Sourciq-style).

---

## Layer 1 · Observability

| Check | Passing looks like |
|-------|-------------------|
| One trace per incident | Langfuse shows one trace tree for `run_id`, including resume after human pause |
| Node spans | `triage`, `researcher`, `synthesiser`, `human_review`, `action` visible |
| Cost on trace | `total_cost_usd` in trace metadata |

**Verify:** Run one incident locally with Langfuse keys → approve → same trace continues on `action`.

---

## Layer 2 · Evaluation

| Metric | Threshold | In `make test`? | In `make eval`? |
|--------|-----------|-----------------|-----------------|
| Routing correctness | 1.0 | Yes (mocked) | — |
| E2E golden (mocked) | ≥ 0.80 | Yes | — |
| Triage accuracy | ≥ 0.85 | No | Yes (LLM) |
| Synthesis judge | ≥ 0.80 | No | Yes (LLM) |
| E2E live triage | ≥ 0.80 | No | Yes (LLM) |

**Verify:** `make test` && `make eval` (optional strict gate).

---

## Layer 3 · Guardrails

| Check | Passing looks like |
|-------|-------------------|
| Injection | Injected alert blocked; no triage LLM call |
| Low confidence | P4 + low confidence → human path, not auto-close |
| Action auth | Slack without `human_decision=approved` → `GuardrailError` |
| Slack output | Secret-shaped text in payload → blocked |

**Verify:** `pytest tests/test_guardrails.py -v`

---

## Layer 4 · Cost

| Check | Passing looks like |
|-------|-------------------|
| Per-incident meter | `GET /api/incidents/{id}` shows `total_cost_usd`, `node_costs` |
| Circuit breaker | Trip at `MAX_INCIDENT_USD` → `_status=failed`, tag `cost_breaker` in Langfuse |

**Verify:** Local run; see `docs/COST.md` for screenshot.

---

## Layer 5 · Durability

| Check | Passing looks like |
|-------|-------------------|
| Checkpoint pause | Graph pauses before `action`; Redis + LangGraph checkpoint |
| Cold resume | Kill process at pause → new process → approve → continues |
| Idempotent Slack | Resume never double-posts (`opscanvas:sent:{run_id}`, 24h) |
| Approval / state TTL | Pending > `APPROVAL_TTL_HOURS` (default 10h) → `expired`; run keys ~12h (10h + 2h grace) |

**Verify:** `pytest tests/test_durability.py -v` + manual kill/resume smoke.

---

## Layer 6 · Reliability

| Check | Passing looks like |
|-------|-------------------|
| Loop cap | 3rd reject → `escalated`, DLQ, no infinite synth loop |
| Tavily degrade | Outage → `degraded=true`, synth continues |
| Timeouts / retry | `NODE_TIMEOUT_SECONDS`, tenacity on transient errors |
| Fallback model | Primary failure → one attempt on `FALLBACK_MODEL` |

**Verify:** `pytest tests/test_reliability.py -v`

---

## Layer 7 · Security & audit

| Check | Passing looks like |
|-------|-------------------|
| Audit log | `GET /api/incidents/{id}/audit` lists append-only entries |
| Approver | `review_approved` + `slack_post` name Google `sub` |
| Auto-close | P4 `auto_close` with `approver: system` |
| Redaction | No raw keys in audit payload |
| Auth | Unauthenticated `/review` → 401 |

**Verify:** `pytest tests/test_audit.py -v` + one live approve → audit GET.

---

## Pre-deploy smoke (all layers)

```bash
make test                    # must pass — merge gate
make eval                    # informational until EVAL_GATE_ENFORCED=true
make run                     # local API
# Submit P2 alert → awaiting_review → approve → Slack + audit entries
```
