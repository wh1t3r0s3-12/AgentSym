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
OPENAI_API_KEY=...
# or
ANTHROPIC_API_KEY=...
AGENT_PROVIDER=openai
AGENT_MODEL=gpt-5.5
AGENT_HARNESS_MODE=crash_test
DEMO_AGENT_ENDPOINT=http://agent-provider-demo:9000/agent/step
```

Run:

```bash
docker compose up --build
```

The Docker backend is exposed on:

```txt
http://127.0.0.1:8010
```

Run the frontend against it with:

```bash
VITE_API_BASE=http://127.0.0.1:8010 npm run dev -- --host 127.0.0.1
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
