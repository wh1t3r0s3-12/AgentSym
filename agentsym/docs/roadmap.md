# AgentSym product roadmap (intentional scope)

## Shipped in this repo

| Capability | Status |
|------------|--------|
| Domain scenario simulation | Done |
| Improvement loop + policy learning | Done |
| Replay hub + scorecard + counterfactual | Done |
| Deploy gate + certification artifact | Done |
| Policy workbench (list/apply) | Done |
| Tool bundle onboard API + UI | Done |
| Production incident ingest | Done |
| Production incident replay/timeline | Done |
| Rich production state/evidence contract checks | Done |
| GitHub Actions CI + PR gate comment | Done |
| Contract enforcement in sims | Done |
| Inbound webhooks (Sentry/Datadog/PagerDuty) + outbound notify | Done |
| Runtime SDK (observe/shadow_gate/enforce) | Done |
| Postgres backend (`DATABASE_URL`) | Done |
| Multi-tenant isolation + API-key auth (default-off) | Done |
| Bundle → runnable domain without YAML | Done |
| Policy suggestion dismiss API | Done |

## Out of scope

- **LLM fine-tuning** — policy learning remains the safety mechanism (by design)
- **Billing / metering** — auth + tenant isolation shipped; commercial metering is not
- **Alembic migrations** — current schema bootstraps via `CREATE TABLE IF NOT EXISTS`; add when destructive migrations are needed

## Near-term extensions

1. Full react-router deep links (hash router sufficient for demo)
2. Printable certification markdown in browser

See `docs/deployment.md` for the SQLite → Docker → hosted Postgres path.
