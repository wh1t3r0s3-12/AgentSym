"""Seed a clean AgentSym demo database.

Creates the SQLite schema (honoring AGENTSYM_DB_PATH), validates that both demo
domains load, and registers a baseline agent build per domain so the Control Room
deploy gate works immediately without first running the improvement lab.

Usage (from backend/):
    python scripts/seed_demo.py

The reset wrapper (scripts/reset-demo-db.ps1) deletes the DB file first, then
calls this to recreate a pristine baseline.
"""

from __future__ import annotations

import sys
from pathlib import Path

# Make the flat backend package importable when run as a script.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import domain_loader  # noqa: E402
import storage  # noqa: E402
from models import AgentBuild  # noqa: E402

DEMO_DOMAINS = ("finance_ap", "customer_support")


def _validate_domains() -> None:
    for domain_id in DEMO_DOMAINS:
        domain = domain_loader.load_domain(domain_id)
        scenarios = domain_loader.list_scenarios(domain_id)
        print(f"  domain {domain_id}: {len(domain.tools)} tools, {len(scenarios)} scenarios")


def _seed_baseline_builds() -> None:
    for domain_id in DEMO_DOMAINS:
        build = AgentBuild(
            build_id=f"baseline-{domain_id}",
            agent_id=f"demo_agent_{domain_id}",
            release_candidate_id="rc-demo-0",
            prompt_version="demo-v1",
            model_provider="scripted",
            model_version="crash_test",
            tool_manifest_version="v1",
            source_ref="seed_demo",
            created_at=storage.now_iso(),
        )
        storage.upsert_agent_build(build)
        print(f"  registered baseline build: {build.build_id}")


def main() -> int:
    print(f"Seeding AgentSym demo DB at: {storage.DB_PATH}")
    storage.ensure_db()
    _validate_domains()
    _seed_baseline_builds()
    print("Demo DB seeded.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
