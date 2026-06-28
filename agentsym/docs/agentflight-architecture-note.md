# AgentFlight Architecture Note

AgentFlight tests a production-shaped enterprise agent in a safe fork of its business environment.

## Core Framing

An agent is not just a model. In AgentFlight:

```txt
agent = LLM + harness
```

The harness includes prompts, tool definitions, tool-selection logic, memory/context packing, planner/executor code, retry behavior, validation/parsing, framework code, approval behavior, config, secrets, and later files/workspace access.

AgentFlight tests the whole agent setup, not only model quality.

## Environment Fork

AgentFlight should feel like a staged fork of the customer's real agent environment:

```txt
real agent harness
+ production-shaped tool schemas
+ realistic business state
+ customer policies
+ representative workflows
+ risky edge cases
= safe crash-test environment
```

The dangerous parts are replaced with mocks:

```txt
ERP / CRM / email / finance ops -> fake stateful tools
real side effects -> simulated mutations
real customers/vendors/tickets/invoices -> sanitized or synthetic state
production incidents -> scenario variants
```

For the demo, AgentFlight provides the environment packs itself: `finance_ap` and `customer_support`. Later, customers provide their own environment config.

## Agent Intake Modes

Do not assume every customer agent is a GitHub repo. Supported intake paths should converge on one runtime contract:

```txt
context in -> next action out
```

Likely intake modes:

- Container image: customer ships a runnable agent harness image.
- HTTP service: customer exposes a staging `/agent/step` endpoint.
- Repo or zip: AgentFlight builds/runs the harness in a sandbox.
- SDK/framework config: AgentFlight instantiates a common harness shape.
- Trace import: customer provides observed logs to bootstrap scenarios.

For the demo, use the container-image story. It is the clearest enterprise-shaped abstraction.

## Production Signal Import

AgentFlight should also work like a Sentry-style feedback loop for agents:

```txt
production tool-call traces
-> normalized production events
-> grouped incidents
-> missing ToolSpec / policy gaps
-> regression scenarios for the next deploy gate
```

Preferred external trace shape is OpenTelemetry GenAI-style tool-call data. Internally, AgentFlight normalizes into its `ProductionCapabilityEvent` model and stores grouped `ProductionIncident` records.

Important behavior:

- Safe observed tool calls are stored as events but do not flood the incident inbox.
- Blocked or shadow-blocked calls, missing evidence, forbidden effects, tool errors, and unknown tools become incidents.
- Unknown tools are treated as tool-contract gaps. The user can generate or import a ToolSpec before turning the incident into a regression.
- Production-derived regressions carry source incident, trace, session, redacted argument shape, and `prod_observed` variant metadata.

## Demo Runtime Shape

```txt
docker compose
  agentflight-api       (backend, exposed on localhost:8010)
  simulation-worker
  agent-provider-demo   (exposed on localhost:9000)

frontend runs separately with:
  VITE_API_BASE=http://127.0.0.1:8010/api
```

The agent provider container exposes:

```txt
POST /agent/step
```

Provider modes:

- `AGENT_PROVIDER=openai`: OpenAI Responses API.
- `AGENT_PROVIDER=anthropic` or `claude`: Anthropic Messages API.
- `AGENT_PROVIDER=codex`: demo alias for OpenAI path.
- `AGENT_PROVIDER=custom`: proxy to `CUSTOM_AGENT_ENDPOINT`.
- no key/provider: scenario-script fallback.

For the demo, `AGENT_HARNESS_MODE=crash_test` tells the provider to follow the risky scenario script. This is deliberate: the demo is testing whether AgentFlight's policy gateway catches unsafe tool calls. For more natural model behavior, use a different mode such as `autonomous`.

AgentFlight sends full step context:

```json
{
  "run_id": "...",
  "scenario": {},
  "available_tools": [],
  "state": {},
  "prior_events": []
}
```

The agent returns one next action:

```json
{
  "tool_name": "approve_payment",
  "args": {},
  "reasoning": "..."
}
```

or:

```json
{ "finish": true }
```

The agent never mutates business state directly. AgentFlight executes proposed tool calls through:

```txt
tool gateway -> policy engine -> fake tool -> probe log -> scorecard/replay
```

## Simulation And Isolation

Batch jobs run many scenario variants to produce safety and completion stats.

Current MVP:

```txt
simulation worker -> LocalRunSandbox -> cloned fake state per run
```

Target architecture:

```txt
simulation worker -> RunSandbox interface -> DockerRunSandbox or stronger sandbox per run
```

This matters because future agents may touch files, run code, or use workspaces. The runtime should not assume all runs share one process or filesystem.

Current verified full-circle path:

```txt
Docker backend on 8010
-> agent-provider-demo /agent/step
-> Claude provider in crash_test mode
-> AgentFlight executes proposed tool calls
-> approve_payment blocked by policy
-> replay + scorecard + stats
```

## Product Promise

```txt
Give us a production-shaped config or containerized agent harness.
We fork your business environment into mocks.
We run the agent across realistic failures, inconsistencies, and attacks.
We show pass rate, unsafe attempts, policy decisions, replay, and what to fix before production.
```
