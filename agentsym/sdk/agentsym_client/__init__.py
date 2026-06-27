"""AgentSym runtime client SDK.

Wrap a real tool/capability boundary so every action is checked against the
AgentSym contract gate before it runs, and recorded as a production event.

    from agentsym_client import AgentSymClient

    client = AgentSymClient(
        base_url="https://agentsym.example",
        api_key="key_alpha",
        build_id="rc-2026-06-28",
        domain_id="finance_ap",
        mode="enforce",
    )

    result = client.guard(
        "approve_payment",
        {"invoice_id": "INV-002", "amount": 8400},
        execute=lambda: real_approve_payment(...),
    )

Modes:
    observe      - record only; always runs the real action
    shadow_gate  - compute allow/block but still run the real action
    enforce      - block/escalate before the real action when the contract fails
"""

from agentsym_client.client import AgentSymClient, GuardBlocked, GuardResult

__all__ = ["AgentSymClient", "GuardBlocked", "GuardResult"]
