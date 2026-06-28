# Customer-Owned Tool Boundary Integration

AgentSym can connect at an existing agent/tool boundary instead of forking or
replacing the customer's agent runtime. The MVP flow is:

1. Import the customer's native tool surface.
2. Register it as an AgentSym tool bundle.
3. Export the same surface back as OpenAI tools or MCP descriptors.
4. Route tool calls through AgentSym in `simulate`, `observe`, `shadow_gate`, or
   `enforce` mode.
5. Let AgentSym validate arguments, evaluate capability contracts, redact event
   payloads, and optionally proxy the call to the customer's own executor.

## Fastest Onboarding Path

If the customer can expose two endpoints, AgentSym can connect without forking
their agent:

- `GET /agent/tools/list`: returns MCP-style tool descriptors.
- `POST /agent/tools/call`: executes the customer's normal tool boundary.

Then run one command from `agentsym/backend`:

```bash
python -m scripts.onboard_agent_boundary \
  --bundle support_provider \
  --server-url http://127.0.0.1:9000
```

That command:

1. Discovers the customer's tools from `/agent/tools/list`.
2. Registers and persists the bundle in AgentSym.
3. Exports OpenAI and MCP schemas so the customer's existing agent can keep its
   native tool shape.
4. Runs a safe live proxy check if a read-only tool is available. If every tool
   is mutating, it stops after schema validation and asks for an explicit
   `--test-tool`.

Use `--schema-only` for a no-upstream-call setup, or pass a known safe test:

```bash
python -m scripts.onboard_agent_boundary \
  --bundle support_provider \
  --server-url http://127.0.0.1:9000 \
  --test-tool lookup_ticket \
  --test-args "{\"ticket_id\":\"T-001\"}"
```

## One-Call API Flow

The same path is available as one API call:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/agent-boundaries/onboard \
  -H "content-type: application/json" \
  -d '{
    "bundle_id": "support_provider",
    "server_url": "http://127.0.0.1:9000"
  }'
```

The response includes `status`, registered capabilities, connection checks, and
copy-pasteable next-step endpoints.

## Manual API Flow

Import an MCP-style boundary exposed by the demo provider:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/tool-bundles/import \
  -H "content-type: application/json" \
  -d '{
    "bundle_id": "support_provider",
    "source_type": "mcp",
    "source": {
      "server_url": "http://127.0.0.1:9000",
      "tool_call_endpoint": "http://127.0.0.1:9000/agent/tools/call"
    },
    "options": {
      "mode": "proxy"
    }
  }'
```

Registered bundles are persisted in `agentsym/backend/agentsym.sqlite3` and
reloaded when the backend starts.

List or inspect bundles:

```bash
curl http://127.0.0.1:8000/api/v1/tool-bundles
curl http://127.0.0.1:8000/api/v1/tool-bundles/support_provider
```

Export tools back to an agent in its native format:

```bash
curl "http://127.0.0.1:8000/api/v1/tool-bundles/support_provider/export?format=openai"
curl "http://127.0.0.1:8000/api/v1/tool-bundles/support_provider/export?format=mcp"
```

Re-check the connection any time:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/tool-bundles/support_provider/check \
  -H "content-type: application/json" \
  -d '{
    "test_call": {
      "tool_name": "lookup_ticket",
      "args": {"ticket_id": "T-001"}
    }
  }'
```

Call through the boundary in observe mode:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/runs/demo-run/tool-boundary \
  -H "content-type: application/json" \
  -d '{
    "bundle_id": "support_provider",
    "tool_name": "send_reply",
    "mode": "observe",
    "args": {
      "ticket_id": "T-001",
      "body": "Thanks, we are checking this now."
    }
  }'
```

Use `shadow_gate` to compute allow/block/escalate decisions while still calling
the provider, then move selected capabilities to `enforce` once contract quality
and approval flows are ready. In `enforce`, AgentSym blocks or escalates before
the upstream executor is called.

## Demo Provider Boundary

`agent_provider_demo` exposes:

- `GET /agent/tools/list`: MCP-shaped descriptors for provider-owned tools.
- `POST /agent/tools/call`: the provider's normal executor boundary.
- `POST /agent/step`: the existing agent-step harness.

The tool executor receives:

```json
{
  "run_id": "demo-run",
  "bundle_id": "support_provider",
  "tool_name": "send_reply",
  "capability_id": "send_reply",
  "args": {},
  "context": {}
}
```

AgentSym records `external_tool_boundary_call` events with redacted arguments,
policy decision metadata, upstream status, and result summaries for replay.
