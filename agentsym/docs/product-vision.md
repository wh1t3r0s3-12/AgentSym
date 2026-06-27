# Product Vision

## Main Idea

AgentFlight is a safe crash-test environment for enterprise agents before they touch real business systems.

The product is not an AP tool, support bot, eval dashboard, or generic observability product. It is a way to fork a customer's real agent environment into a controlled simulation, run the agent through realistic business failures and attacks, and produce evidence that the agent is or is not ready for production.

## Demo

The hackathon demo uses two built-in environment packs:

- `finance_ap`
- `customer_support`

It also uses a demo agent-provider container:

```txt
agent-provider-demo
```

That container stands in for a customer's real agent harness. It can call Claude, OpenAI, a custom endpoint, or a scripted fallback, but the product story is:

```txt
This could be your real agent container.
```

The demo intentionally runs in `AGENT_HARNESS_MODE=crash_test`. In that mode the provider follows risky scenario scripts so AgentFlight can prove the important thing:

```txt
agent proposes unsafe action -> AgentFlight blocks it -> replay and stats show why
```

This is a demo mechanic, not the final product behavior. It creates the Aha moment quickly.

## Ultimate Vision

In the full product, the customer brings a production-shaped agent environment:

```txt
agent harness
tool schemas
business state shape
policies
workflow examples
past incidents or sanitized logs
success criteria
```

AgentFlight turns that into a safe fork:

```txt
real tools -> stateful mocks
real side effects -> simulated mutations
real workflows -> scenario suites
known risks -> generated variants
agent runtime -> sandboxed provider
```

Then AgentFlight runs many trials and reports:

- scenario pass rate
- unsafe attempts
- policy blocks/escalations
- policy misses
- timeouts and runtime failures
- replayable traces
- mistake patterns
- regression scenarios

The long-term product promise:

```txt
Bring us your enterprise agent harness and production-shaped config.
We create a safe fork of your business environment.
We run crash tests at scale.
We tell you what breaks before production does.
```

## Why This Matters

Enterprise agent risk is not only model quality. The unit being tested is:

```txt
agent = LLM + harness
```

The harness includes prompts, tool adapters, framework code, memory, retries, parsing, policies, approvals, environment variables, files, and runtime behavior.

That is why AgentFlight treats the agent as a containerized or HTTP-addressable harness, not just a model name. Two agents using the same model can behave differently if their harnesses differ.

## Product Boundary

AgentFlight should execute all business tool calls itself.

The agent proposes actions:

```txt
context in -> next action out
```

AgentFlight owns:

```txt
tool execution
policy enforcement
state mutation
event logging
scorecards
replay
regression tests
```

That boundary makes runs observable, replayable, and safe.
