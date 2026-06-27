"""Shared helpers for fake tool handlers.

Handlers must never mutate run state directly. They build a state patch with
``PatchBuilder`` and return it inside a ``HandlerResult``; Person A's state store
applies the patch to the isolated run state.
"""

from __future__ import annotations

from typing import Any


class PatchBuilder:
    """Builds a state patch in the shared operations format.

    Example:
        pb = PatchBuilder()
        pb.set(["invoices", "INV-001", "status"], "approved")
        pb.append(["payment_approvals"], {"invoice_id": "INV-001"})
        patch = pb.build()
    """

    def __init__(self) -> None:
        self._ops: list[dict[str, Any]] = []

    def set(self, path: list[Any], value: Any) -> "PatchBuilder":
        self._ops.append({"op": "set", "path": list(path), "value": value})
        return self

    def append(self, path: list[Any], value: Any) -> "PatchBuilder":
        self._ops.append({"op": "append", "path": list(path), "value": value})
        return self

    def build(self) -> dict[str, Any]:
        return {"operations": list(self._ops)}
