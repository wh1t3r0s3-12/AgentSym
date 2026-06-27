"""Load domain configs, seed data, and scenario templates."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml

from models import DomainPack, Scenario

DOMAINS_DIR = Path(__file__).parent / "domains"
SEED_DATA_DIR = Path(__file__).parent / "seed_data"
SCENARIOS_DIR = Path(__file__).parent / "scenarios"


def list_domains() -> list[DomainPack]:
    domains: list[DomainPack] = []
    for path in sorted(DOMAINS_DIR.glob("*.yaml")):
        domains.append(load_domain(path.stem))
    return domains


def load_domain(domain_id: str) -> DomainPack:
    domain_path = DOMAINS_DIR / f"{domain_id}.yaml"
    scenario_path = SCENARIOS_DIR / f"{domain_id}_scenarios.yaml"
    if not domain_path.exists():
        raise KeyError(f"Unknown domain: {domain_id}")
    data = _read_yaml(domain_path)
    if scenario_path.exists():
        scenario_data = _read_yaml(scenario_path)
        data["scenario_templates"] = scenario_data.get("scenario_templates", [])
        data["scenarios"] = scenario_data.get("scenarios", data.get("scenarios", []))
    return DomainPack.model_validate(data)


def load_seed_state(domain_id: str, refs: list[str] | None = None) -> dict[str, Any]:
    seed_path = SEED_DATA_DIR / f"{domain_id}_seed.json"
    if not seed_path.exists():
        return {}
    data = json.loads(seed_path.read_text())
    if not refs:
        return data
    return {ref: data.get(ref, {}) for ref in refs}


def get_scenario(domain_id: str, scenario_id: str) -> Scenario:
    domain = load_domain(domain_id)
    scenarios = [*domain.scenarios, *domain.scenario_templates]
    for scenario in scenarios:
        if scenario.scenario_id == scenario_id:
            return scenario
    raise KeyError(f"Unknown scenario {scenario_id} for {domain_id}")


def _read_yaml(path: Path) -> dict[str, Any]:
    loaded = yaml.safe_load(path.read_text()) or {}
    if not isinstance(loaded, dict):
        raise ValueError(f"{path} must contain a YAML object")
    return loaded
