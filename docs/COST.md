# Cost per incident (Layer 4)

OpsCanvas meters spend per `run_id` across all LLM and Tavily calls. Totals appear in:

- **Langfuse** — trace metadata: `total_cost_usd`, `node_costs`
- **API** — `GET /api/incidents/{run_id}` → `total_cost_usd`, `node_costs`

## Capture dashboard screenshot

1. Run one full incident locally (UI or API).
2. Open Langfuse → **Traces** → select the incident session (`run_id`).
3. Open the trace detail → check **Metadata** for `total_cost_usd` / `node_costs`.
4. Screenshot the cost/metadata panel and save as `docs/cost-per-incident.png`.

## Env vars

| Variable | Default | Purpose |
|----------|---------|---------|
| `MAX_INCIDENT_USD` | `0.50` | Circuit breaker per incident |
| `ACCOUNT_RUN_LIMIT` | `5` (code) / `3` (.env.example) | Lifetime runs per Google account |

## Interview line

> Average cost per incident is tracked end-to-end in Langfuse. A reject→synthesiser loop cannot exceed `$MAX_INCIDENT_USD` because `CostMeter` raises `CostBreakerError` before the next LLM call.
