#!/usr/bin/env bash
# =================================================================
# OpsCanvas — GitHub Secrets Reference
# Settings → Secrets and variables → Actions → New repository secret
# =================================================================

cat << 'GUIDE'
================================================================
 OpsCanvas — GitHub Secrets Checklist (Day 4)
================================================================

── AWS (reuse documind-deploy IAM user from Sourciq) ─────────

  AWS_ACCESS_KEY_ID
    documind-deploy access key (same user as Sourciq)

  AWS_SECRET_ACCESS_KEY
    documind-deploy secret key

  AWS_REGION
    eu-north-1

── LLM + services ────────────────────────────────────────────

  ANTHROPIC_API_KEY
    sk-ant-... from console.anthropic.com

  TAVILY_API_KEY
    tvly-... from app.tavily.com

  UPSTASH_REDIS_URL
    rediss://...upstash.io from upstash.com dashboard

  UPSTASH_REDIS_TOKEN
    From upstash.com dashboard

  SLACK_WEBHOOK_URL
    https://hooks.slack.com/services/... from api.slack.com

── Sourciq integration ────────────────────────────────────────

  SOURCIQ_API_URL
    https://pqgvdsz0wc.execute-api.eu-north-1.amazonaws.com/prod
    (Sourciq Agent 2 — used as knowledge retrieval tool)

── Auth ──────────────────────────────────────────────────────

  GOOGLE_CLIENT_ID
    ...apps.googleusercontent.com (same as Sourciq)

── Frontend build ────────────────────────────────────────────

  VITE_GOOGLE_CLIENT_ID
    Same as GOOGLE_CLIENT_ID (baked into Vite bundle)

  VITE_API_BASE_URL
    https://your-lambda.execute-api.eu-north-1.amazonaws.com/prod
    Set after first SAM deploy

── Vercel ────────────────────────────────────────────────────

  VERCEL_TOKEN
    vercel.com → Settings → Tokens → Create (1 year, non-SAML)

  VERCEL_ORG_ID
    From .vercel/project.json after: cd frontend && vercel link

  VERCEL_PROJECT_ID
    From .vercel/project.json

── Lambda CORS ───────────────────────────────────────────────

  ALLOWED_ORIGINS
    https://opscanvas-pi.vercel.app
    Production frontend (Vercel)

  QUOTA_OVERRIDE_EMAIL  (optional)
    you@gmail.com:20
    Raises lifetime run cap for one Google account in production Lambda.
    Must match the email on the id_token exactly (lowercase). Not in git.

================================================================
 Total: 16 secrets (15 required + 1 optional quota override).
================================================================

Security:
  ✓ AWS IAM user scoped to opscanvas-* + documind-* resources
  ✓ NoEcho on all SAM parameters
  ✓ VITE_ vars baked in at build time (no runtime exposure)
  ✓ Upstash Redis — TLS required (rediss:// protocol)
  ✓ Slack webhook — HTTPS only, no auth token needed
GUIDE
