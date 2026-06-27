"""Phase 1: DB dialect seam, tenant isolation, and optional API-key auth.

SQLite multi-tenancy (separate file per tenant) and auth on/off are verified
here. The Postgres adapter's SQL translation is unit-tested; the live Postgres
path requires a running database and is exercised in deployment, not unit tests.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest

import auth
import db
import storage
from fastapi.testclient import TestClient

import app as backend_app
from models import AgentBuild


@pytest.fixture
def temp_db_base():
    """A throwaway base DB path in a private temp dir (avoids pytest tmp_path,
    which can hit Windows permission issues on this machine)."""
    tmpdir = tempfile.mkdtemp(prefix="agentsym_pt_")
    base = Path(tmpdir) / "agentsym.sqlite3"
    yield base
    for leftover in Path(tmpdir).glob("agentsym*"):
        try:
            leftover.unlink()
        except OSError:
            pass
    try:
        Path(tmpdir).rmdir()
    except OSError:
        pass


# --------------------------------------------------------------------------- #
# DB dialect seam
# --------------------------------------------------------------------------- #


def test_dialect_defaults_to_sqlite(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert db.dialect() == "sqlite"


def test_dialect_detects_postgres(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@localhost:5432/agentsym")
    assert db.dialect() == "postgres"


def test_translate_sql_converts_placeholders():
    sql = "INSERT INTO t (a, b) VALUES (?, ?) ON CONFLICT(a) DO UPDATE SET b = excluded.b"
    translated = db.translate_sql(sql)
    assert "?" not in translated
    assert translated.count("%s") == 2


def test_split_script_yields_individual_statements():
    script = """
        CREATE TABLE IF NOT EXISTS a (id TEXT);
        CREATE TABLE IF NOT EXISTS b (id TEXT);
    """
    statements = db.split_script(script)
    assert len(statements) == 2
    assert all(stmt.startswith("CREATE TABLE") for stmt in statements)


# --------------------------------------------------------------------------- #
# Tenant isolation (SQLite, physical separation)
# --------------------------------------------------------------------------- #


def test_default_tenant_uses_base_db_path(monkeypatch, temp_db_base):
    monkeypatch.setattr(storage, "DB_PATH", temp_db_base)
    auth.set_current_tenant(auth.DEFAULT_TENANT)
    assert storage._tenant_db_path() == temp_db_base


def test_non_default_tenant_uses_isolated_file(monkeypatch, temp_db_base):
    monkeypatch.setattr(storage, "DB_PATH", temp_db_base)
    auth.set_current_tenant("acme")
    path = storage._tenant_db_path()
    assert path != temp_db_base
    assert "tenant_acme" in path.name


def test_tenant_data_is_isolated(monkeypatch, temp_db_base):
    monkeypatch.setattr(storage, "DB_PATH", temp_db_base)

    auth.set_current_tenant("acme")
    storage.upsert_agent_build(AgentBuild(build_id="b-acme", created_at=storage.now_iso()))

    auth.set_current_tenant("globex")
    assert storage.get_agent_build("b-acme") is None
    storage.upsert_agent_build(AgentBuild(build_id="b-globex", created_at=storage.now_iso()))

    auth.set_current_tenant("acme")
    assert storage.get_agent_build("b-acme") is not None
    assert storage.get_agent_build("b-globex") is None

    auth.set_current_tenant(auth.DEFAULT_TENANT)


# --------------------------------------------------------------------------- #
# Auth dependency (default-off)
# --------------------------------------------------------------------------- #


def test_auth_disabled_allows_requests_without_key(monkeypatch):
    monkeypatch.delenv("AGENTSYM_AUTH", raising=False)
    client = TestClient(backend_app.app)
    assert client.get("/health").status_code == 200
    assert client.get("/domains").status_code == 200


def test_auth_enabled_requires_valid_key(monkeypatch):
    monkeypatch.setenv("AGENTSYM_AUTH", "on")
    monkeypatch.setenv("AGENTSYM_API_KEYS", "key_alpha:acme,key_beta:globex")
    client = TestClient(backend_app.app)

    # Health stays exempt for liveness polling.
    assert client.get("/health").status_code == 200

    # Protected route rejects missing/invalid keys.
    assert client.get("/domains").status_code == 401
    assert client.get("/domains", headers={"X-AgentSym-Key": "nope"}).status_code == 401

    # Valid key (bearer or header) is accepted.
    assert client.get("/domains", headers={"X-AgentSym-Key": "key_alpha"}).status_code == 200
    assert client.get("/domains", headers={"Authorization": "Bearer key_beta"}).status_code == 200
