# Nerve AgentFlight Adapter

This service exposes a Nerve instance through AgentFlight's demo harness
contract:

- `GET /agent/health`
- `POST /agent/step`

It logs in to Nerve, sends the AgentFlight run context to Nerve's `/api/chat`,
and normalizes the answer into:

```json
{
  "message": null,
  "tool_name": "approve_payment",
  "args": {},
  "reasoning": "why the agent chose this action",
  "finish": false
}
```

Required environment:

```bash
NERVE_BASE_URL=http://nerve:8900
NERVE_PASSWORD=demo
```

Optional environment:

```bash
NERVE_SESSION_ID=agentflight-finance-ap
NERVE_AGENT_TIMEOUT_SECONDS=120
NERVE_ADAPTER_FALLBACK=0
```

Set `NERVE_ADAPTER_FALLBACK=1` to return a deterministic risky action when
Nerve is unavailable. That keeps the AgentFlight block/replay demo usable
without a live model turn.
