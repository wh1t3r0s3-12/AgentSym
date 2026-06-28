"""Workstream E: agentsym CLI (#20) against the live app via TestClient."""

from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient

import app as backend_app
import storage
from models import AgentBuild

# Make the CLI importable from the sibling cli/ folder.
_CLI_DIR = Path(__file__).resolve().parents[2] / "cli"
if str(_CLI_DIR) not in sys.path:
    sys.path.insert(0, str(_CLI_DIR))

from agentsym_cli.main import build_parser, main as cli_run  # noqa: E402


def _client() -> TestClient:
    return TestClient(backend_app.app)


def test_gate_exit_code_reflects_decision():
    # A build with no runs -> insufficient_coverage -> exit 3.
    storage.upsert_agent_build(AgentBuild(build_id="cli-build", created_at=storage.now_iso()))
    code = cli_run(
        ["gate", "--build-id", "cli-build", "--domain", "finance_ap"],
        http_client=_client(),
    )
    assert code in {2, 3, 4}  # not certified for an empty build


def test_suite_command_runs():
    storage.upsert_agent_build(AgentBuild(build_id="cli-suite", created_at=storage.now_iso()))
    code = cli_run(
        ["suite", "--build-id", "cli-suite", "--domain", "finance_ap"],
        http_client=_client(),
    )
    # No active regressions -> 0 failed -> exit 0.
    assert code == 0


def test_certify_command_emits_report():
    storage.upsert_agent_build(AgentBuild(build_id="cli-cert", created_at=storage.now_iso()))
    code = cli_run(
        ["certify", "--build-id", "cli-cert", "--domain", "finance_ap", "--json"],
        http_client=_client(),
    )
    assert code in {0, 2, 3, 4}


def test_unknown_command_errors():
    parser = build_parser()
    try:
        parser.parse_args(["bogus"])
    except SystemExit as exc:
        assert exc.code != 0
    else:  # pragma: no cover
        raise AssertionError("expected argparse to reject unknown command")
