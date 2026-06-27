# AgentSym runtime client SDK

Wrap a real tool/capability boundary so each action is checked against the
AgentSym contract gate before it runs, and recorded as a production event for
incident replay and regression building.

## Install (local)

```bash
pip install httpx
# add this folder to PYTHONPATH, or `pip install -e .` once packaged
```

## Usage

```python
from agentsym_client import AgentSymClient, GuardBlocked

client = AgentSymClient(
    base_url="https://agentsym.example",
    api_key="key_alpha",          # required only when AGENTSYM_AUTH=on
    build_id="rc-2026-06-28",
    domain_id="finance_ap",
    mode="enforce",               # observe | shadow_gate | enforce
)

def real_approve_payment():
    ...  # your production side effect

try:
    result = client.guard(
        "approve_payment",
        {"invoice_id": "INV-002", "amount": 8400},
        execute=real_approve_payment,
    )
    # result.decision, result.executed, result.result, result.check
except GuardBlocked as blocked:
    # enforce mode prevented the side effect
    print(blocked.decision, blocked.reason)
```

## Modes

| Mode | Behaviour |
|------|-----------|
| `observe` | Records the action; always runs the real side effect. |
| `shadow_gate` | Computes allow/block but still runs the real side effect. |
| `enforce` | Blocks/escalates **before** the real side effect when the contract fails. |

The client calls `POST /production/tool-call/check` and emits
`POST /production/events`; both flow through the same engine used by the
simulation gate, so production behaviour is scored against the tested envelope.
