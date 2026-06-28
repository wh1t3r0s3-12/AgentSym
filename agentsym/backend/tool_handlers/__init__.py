"""Domain handler registry for the fake-tool gateway.

Maps ``domain_id -> {tool_name: handler}``. The gateway dispatches allowed tool
calls to the matching handler.
"""

from __future__ import annotations

from typing import Any, Callable

from . import clickhouse_finance, customer_support, finance_ap

REGISTRY: dict[str, dict[str, Callable[..., Any]]] = {
    "finance_ap": finance_ap.HANDLERS,
    "customer_support": customer_support.HANDLERS,
    "clickhouse_finance": clickhouse_finance.HANDLERS,
}


def get_handler(domain_id: str, tool_name: str) -> Callable[..., Any] | None:
    return REGISTRY.get(domain_id, {}).get(tool_name)


def make_generic_handler(tool_name: str) -> Callable[..., Any]:
    """A deterministic, side-effect-free simulated handler for onboarded bundle
    tools that have no hand-written fake implementation. Returns a benign result
    and no state patch, so allowed calls succeed while high-risk calls are still
    gated upstream by the policy/contract layer."""

    def handler(_state: dict[str, Any], args: dict[str, Any]) -> dict[str, Any]:
        return {
            "result": {
                "ok": True,
                "simulated": True,
                "tool": tool_name,
                "business_outcome": "simulated",
                "echo_args": args or {},
            },
            "evidence": [f"simulated execution of {tool_name}"],
        }

    return handler


def register_domain_handlers(domain_id: str, handlers: dict[str, Callable[..., Any]]) -> None:
    """Register (or merge) handlers for a domain/bundle at runtime."""
    REGISTRY[domain_id] = {**REGISTRY.get(domain_id, {}), **handlers}


def register_generic_handlers(domain_id: str, tool_names: list[str]) -> None:
    """Register generic simulated handlers for an onboarded bundle's tools."""
    register_domain_handlers(domain_id, {name: make_generic_handler(name) for name in tool_names})
