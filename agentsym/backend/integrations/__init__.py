"""External production integrations.

Inbound: translate Sentry / Datadog / PagerDuty webhook payloads into AgentSym
production capability events (fed to ``production_monitor.ingest_event``).
Outbound: notify Slack / PagerDuty when a critical incident is created.

All adapters are best-effort and optional; the demo runs without any external
account using recorded sample payloads (see ``backend/seed_data`` and tests).
"""

from integrations import inbound, outbound

__all__ = ["inbound", "outbound"]
