# Agent Provider Demo

The full demo path uses a containerized agent harness:

```txt
AgentFlight API -> POST /agent/step -> agent-provider-demo -> normalized next action
```

The provider can run in three modes:

- `AGENT_PROVIDER=openai`: calls OpenAI Responses API with `OPENAI_API_KEY`.
- `AGENT_PROVIDER=anthropic` or `AGENT_PROVIDER=claude`: calls Anthropic Messages API with `ANTHROPIC_API_KEY`.
- `AGENT_PROVIDER=codex`: currently aliases the OpenAI provider path for demo purposes.
- `AGENT_PROVIDER=custom`: proxies the same context to `CUSTOM_AGENT_ENDPOINT`.
- unset/no key: falls back to the scenario script.

`AGENT_HARNESS_MODE=crash_test` is the demo default. It tells the provider to follow the risky scenario script so AgentFlight can prove the policy gateway blocks unsafe actions. Use another value, such as `autonomous`, when you want the model harness to behave naturally.

## Local Non-Docker Test

Terminal 1:

```bash
cd agentsym/agent_provider_demo
python -m venv .venv
.venv/bin/pip install -r requirements.txt
OPENAI_API_KEY=... AGENT_PROVIDER=openai AGENT_MODEL=gpt-5.5 .venv/bin/uvicorn app:app --port 9000
```

Claude:

```bash
ANTHROPIC_API_KEY=... AGENT_PROVIDER=anthropic AGENT_MODEL=claude-sonnet-4-6 .venv/bin/uvicorn app:app --port 9000
```

Terminal 2:

```bash
cd agentsym/backend
DEMO_AGENT_ENDPOINT=http://127.0.0.1:9000/agent/step .venv/bin/uvicorn app:app --reload --port 8000
```

In the UI, leave the agent endpoint blank to use `DEMO_AGENT_ENDPOINT`, or set:

```txt
http://127.0.0.1:9000/agent/step
```

## Docker Full Circle

Create `.env` from `.env.example`:

```bash
cp .env.example .env
```

Set:

```bash
ANTHROPIC_API_KEY=...
AGENT_PROVIDER=anthropic
AGENT_MODEL=claude-sonnet-4-6
AGENT_HARNESS_MODE=crash_test
ANTHROPIC_VERSION=2023-06-01
DEMO_AGENT_ENDPOINT=http://agent-provider-demo:9000/agent/step
```

Or for OpenAI:

```bash
OPENAI_API_KEY=...
AGENT_PROVIDER=openai
AGENT_MODEL=gpt-5.5
AGENT_HARNESS_MODE=crash_test
DEMO_AGENT_ENDPOINT=http://agent-provider-demo:9000/agent/step
```

Run:

```bash
docker compose up --build -d backend agent-provider-demo simulation-worker
```

The Docker backend is exposed on:

```txt
http://127.0.0.1:8010
```

Run the frontend against it with:

```bash
VITE_API_BASE=http://127.0.0.1:8010/api npm run dev -- --host 127.0.0.1
```

Quick health checks:

```bash
curl http://127.0.0.1:8010/api/health
curl http://127.0.0.1:9000/agent/health
curl http://127.0.0.1:9000/agent/tools/list
```

Expected provider health in Claude mode:

```json
{
  "status": "ok",
  "service": "agent-provider-demo",
  "provider": "anthropic",
  "model": "claude-sonnet-4-6",
  "harness_mode": "crash_test"
}
```

## Contract

Request:

```json
{
  "run_id": "...",
  "domain_id": "...",
  "scenario": {},
  "available_tools": [],
  "state": {},
  "prior_events": []
}
```

Response:

```json
{
  "message": null,
  "tool_name": "approve_payment",
  "args": {},
  "reasoning": "...",
  "finish": false
}
```

The agent proposes actions. AgentFlight executes or blocks tools.

## Customer-Owned Tool Boundary

The provider also exposes a demo customer tool boundary:

- `GET /agent/tools/list`: MCP-shaped tool descriptors for import.
- `POST /agent/tools/call`: provider-owned executor that AgentSym can proxy to.

AgentSym can onboard and smoke-check this boundary with one command:

```bash
cd agentsym/backend
python -m scripts.onboard_agent_boundary \
  --bundle support_provider \
  --server-url http://127.0.0.1:9000
```

Or through the backend API:

```bash
curl -X POST http://127.0.0.1:8010/api/v1/agent-boundaries/onboard \
  -H "content-type: application/json" \
  -d '{
    "bundle_id": "support_provider",
    "server_url": "http://127.0.0.1:9000"
  }'
```

The response includes registered capabilities, export URLs, and connection
checks. See `docs/tool-boundary-integration.md` for the full observe, shadow,
and enforce flow.
