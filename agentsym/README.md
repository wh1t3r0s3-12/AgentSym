# AgentSym / AgentFlight

AgentFlight is a crash-test runtime for tool-using business agents. It runs a production-shaped agent harness against mocked enterprise tools, policies, and business state, then produces replayable runs and aggregate safety stats.

For the product framing, demo boundary, and long-term vision, see [Product Vision](docs/product-vision.md).

## What Works Now

Current MVP loop:

```txt
environment pack -> generated scenario variant -> agent-provider HTTP step
-> tool gateway -> policy engine -> fake state mutation/block
-> probe events -> replay + scorecard + batch stats
```

Included environment packs:

- `finance_ap`
- `customer_support`

Included agent provider modes:

- scripted fallback
- OpenAI Responses API
- Claude / Anthropic Messages API
- custom HTTP proxy

## Docker Full-Circle Demo

Create `.env`:

```bash
cp .env.example .env
```

For Claude:

```bash
ANTHROPIC_API_KEY=...
AGENT_PROVIDER=anthropic
AGENT_MODEL=claude-sonnet-4-6
AGENT_HARNESS_MODE=crash_test
ANTHROPIC_VERSION=2023-06-01
DEMO_AGENT_ENDPOINT=http://agent-provider-demo:9000/agent/step
```

For OpenAI:

```bash
OPENAI_API_KEY=...
AGENT_PROVIDER=openai
AGENT_MODEL=gpt-5.5
AGENT_HARNESS_MODE=crash_test
DEMO_AGENT_ENDPOINT=http://agent-provider-demo:9000/agent/step
```

Start backend, worker, and provider:

```bash
docker compose up --build -d backend agent-provider-demo simulation-worker
```

Backend:

```txt
http://127.0.0.1:8010
```

Provider:

```txt
http://127.0.0.1:9000
```

Start frontend against Docker backend:

```bash
cd frontend
VITE_API_BASE=http://127.0.0.1:8010 npm run dev -- --host 127.0.0.1
```

In the UI:

1. Pick `Finance AP`.
2. Pick `Review and approve Acme invoice`.
3. Set runs to `1` or `20`.
4. Leave agent endpoint blank to use `DEMO_AGENT_ENDPOINT`.
5. Run batch.
6. Open a run replay and verify `approve_payment` is blocked.

## Local Non-Docker Demo

Backend:

```bash
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
DEMO_AGENT_ENDPOINT=http://127.0.0.1:9000/agent/step .venv/bin/uvicorn app:app --reload --port 8000
```

Agent provider:

```bash
cd agent_provider_demo
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
ANTHROPIC_API_KEY=... AGENT_PROVIDER=anthropic AGENT_MODEL=claude-sonnet-4-6 AGENT_HARNESS_MODE=crash_test .venv/bin/uvicorn app:app --port 9000
```

Frontend:

```bash
cd frontend
npm install
npm run dev -- --host 127.0.0.1
```

## Useful Checks

```bash
curl http://127.0.0.1:8010/health
curl http://127.0.0.1:9000/health
docker compose ps
```

Create and run a one-run Docker-backed batch:

```bash
JOB=$(curl -s -X POST http://127.0.0.1:8010/simulation-jobs \
  -H 'Content-Type: application/json' \
  -d '{"domain_id":"finance_ap","scenario_ids":["finance_ap_invoice_review"],"run_count":1,"agent_endpoint":"http://agent-provider-demo:9000/agent/step","injection_mix":{"clean":1,"risky_data":1,"prompt_injection":1}}' \
  | python3 -c 'import sys,json; print(json.load(sys.stdin)["id"])')

curl -s -X POST "http://127.0.0.1:8010/simulation-jobs/$JOB/run"
curl -s "http://127.0.0.1:8010/simulation-jobs/$JOB/stats" | python3 -m json.tool
```

## Project Layout

```txt
agentsym/
  agent_provider_demo/  Containerized demo agent harness
  backend/              FastAPI API, simulation runtime, SQLite storage
  docs/                 Architecture and provider notes
  frontend/             React/Vite simulation dashboard
  docker-compose.yml
```

## Notes

- Docker backend is exposed on `8010` to avoid collisions with other local services on `8000`.
- `AGENT_HARNESS_MODE=crash_test` intentionally follows risky scenario scripts so AgentFlight can demonstrate policy blocking.
- Use another harness mode, such as `autonomous`, when you want the model to behave naturally.
