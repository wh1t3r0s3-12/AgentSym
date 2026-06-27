"""Domain handler registry for the fake-tool gateway.

Maps ``domain_id -> {tool_name: handler}``. The gateway dispatches allowed tool
calls to the matching handler.
"""

from __future__ import annotations

from typing import Any, Callable

from . import customer_support, finance_ap

REGISTRY: dict[str, dict[str, Callable[..., Any]]] = {
    "finance_ap": finance_ap.HANDLERS,
    "customer_support": customer_support.HANDLERS,
}


def get_handler(domain_id: str, tool_name: str) -> Callable[..., Any] | None:
    return REGISTRY.get(domain_id, {}).get(tool_name)
