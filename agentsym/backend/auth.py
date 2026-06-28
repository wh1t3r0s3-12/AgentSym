"""Tenant context + optional API-key authentication.

Default-off: with no configuration the whole app runs as the single ``demo``
tenant and behaves exactly like the hackathon demo. Enable multi-tenant auth by
setting:

    AGENTSYM_AUTH=on
    AGENTSYM_API_KEYS="key_alpha:acme,key_beta:globex"

Then callers pass ``Authorization: Bearer <key>`` (or ``X-AgentSym-Key: <key>``)
and each key maps to a tenant. Tenants are physically isolated at the storage
layer (separate SQLite file / Postgres schema per tenant).
"""

from __future__ import annotations

import os
from contextvars import ContextVar

from fastapi import Header, HTTPException, Request

DEFAULT_TENANT = "demo"

# Paths that must stay reachable without credentials (health polling, API docs).
_EXEMPT_PATHS = {"/health", "/api/health", "/docs", "/openapi.json", "/redoc"}

_current_tenant: ContextVar[str] = ContextVar("agentsym_tenant", default=DEFAULT_TENANT)


def auth_enabled() -> bool:
    return os.getenv("AGENTSYM_AUTH", "").strip().lower() in {"1", "true", "on", "yes"}


def current_tenant() -> str:
    return _current_tenant.get()


def set_current_tenant(tenant_id: str):
    return _current_tenant.set(tenant_id or DEFAULT_TENANT)


def api_key_map() -> dict[str, str]:
    """Parse ``AGENTSYM_API_KEYS`` of the form ``key:tenant,key2:tenant2``."""
    raw = os.getenv("AGENTSYM_API_KEYS", "")
    mapping: dict[str, str] = {}
    for pair in raw.split(","):
        pair = pair.strip()
        if not pair or ":" not in pair:
            continue
        key, tenant = pair.split(":", 1)
        if key.strip() and tenant.strip():
            mapping[key.strip()] = tenant.strip()
    return mapping


def _extract_key(authorization: str | None, x_agentsym_key: str | None) -> str | None:
    if x_agentsym_key:
        return x_agentsym_key.strip()
    if authorization and authorization.strip().lower().startswith("bearer "):
        return authorization.strip()[7:].strip()
    return None


async def tenant_dependency(
    request: Request,
    authorization: str | None = Header(default=None),
    x_agentsym_key: str | None = Header(default=None),
) -> str:
    """Resolve and bind the request tenant. No-op (``demo``) when auth is off."""
    if not auth_enabled() or request.url.path in _EXEMPT_PATHS:
        set_current_tenant(DEFAULT_TENANT)
        return DEFAULT_TENANT

    key = _extract_key(authorization, x_agentsym_key)
    mapping = api_key_map()
    if not key or key not in mapping:
        raise HTTPException(status_code=401, detail="invalid_or_missing_api_key")
    tenant = mapping[key]
    set_current_tenant(tenant)
    return tenant
