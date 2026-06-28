from __future__ import annotations

from fastapi.testclient import TestClient

from app import app


def test_agent_routes_are_prefixed_only():
    client = TestClient(app)

    health = client.get("/agent/health")
    step = client.post("/agent/step", json={"domain_id": "finance_ap"})

    assert health.status_code == 200
    assert health.json()["service"] == "agent-provider-demo"
    assert step.status_code == 200
    assert client.get("/health").status_code == 404
