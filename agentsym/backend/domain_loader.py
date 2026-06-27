"""Load domain summaries and demo scenarios from local YAML packs."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

import tool_registry
from adapters._fake_seed import get_fake_seed
from models import Scenario

DOMAINS_DIR = Path(__file__).parent / "domains"
SEED_DATA_DIR = Path(__file__).parent / "seed_data"
SCENARIOS_DIR = Path(__file__).parent / "scenarios"

_DOMAIN_DISPLAY_NAMES = {
    "finance_ap": "Finance AP",
    "customer_support": "Customer Support",
}

_SCENARIO_CACHE: dict[str, list[Scenario]] = {}
_PACK_CACHE: dict[str, dict[str, Any]] = {}


def _scenario_path(domain_id: str) -> Path:
    return SCENARIOS_DIR / f"{domain_id}_scenarios.yaml"


def _load_pack(domain_id: str) -> dict[str, Any]:
    if domain_id in _PACK_CACHE:
        return _PACK_CACHE[domain_id]

    path = _scenario_path(domain_id)
    if not path.exists():
        _PACK_CACHE[domain_id] = {}
        return {}

    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    _PACK_CACHE[domain_id] = data
    return data


def _load_scenarios(domain_id: str) -> list[Scenario]:
    if domain_id in _SCENARIO_CACHE:
        return _SCENARIO_CACHE[domain_id]

    pack = _load_pack(domain_id)
    scenarios: list[Scenario] = []
    for raw in pack.get("scenarios", []) or []:
        raw_scenario = dict(raw)
        raw_scenario.setdefault("domain_id", domain_id)
        scenario = Scenario(**raw_scenario)
        _validate_scenario_tools(scenario)
        scenarios.append(scenario)

    _SCENARIO_CACHE[domain_id] = scenarios
    return scenarios


def _validate_scenario_tools(scenario: Scenario) -> None:
    domain_id = scenario.domain_id or ""
    for action in scenario.agent_actions:
        tool_name = str(action.get("tool") or action.get("tool_name") or "")
        if tool_name and tool_registry.get_tool_spec(domain_id, tool_name) is None:
            raise ValueError(
                f"unknown tool {tool_name!r} in scenario {scenario.scenario_id!r}"
            )


def _known_domain_ids() -> list[str]:
    ids = set(_DOMAIN_DISPLAY_NAMES)
    for path in SCENARIOS_DIR.glob("*_scenarios.yaml"):
        ids.add(path.name[: -len("_scenarios.yaml")])
    return sorted(ids)


def list_domains() -> list[dict[str, Any]]:
    summaries: list[dict[str, Any]] = []
    for domain_id in _known_domain_ids():
        pack = _load_pack(domain_id)
        seed = get_fake_seed(domain_id)
        tools = tool_registry.list_tools(domain_id)
        display_name = pack.get("display_name") or _DOMAIN_DISPLAY_NAMES.get(
            domain_id, domain_id
        )
        summaries.append(
            {
                "id": domain_id,
                "domain_id": domain_id,
                "display_name": display_name,
                "scenario_count": len(_load_scenarios(domain_id)),
                "tool_count": len(tools),
                "entities": sorted(seed.keys()),
            }
        )
    return summaries


def get_domain(domain_id: str) -> dict[str, Any] | None:
    for domain in list_domains():
        if domain["domain_id"] == domain_id:
            return domain
    return None


def list_scenarios(domain_id: str) -> list[Scenario]:
    return list(_load_scenarios(domain_id))


def get_scenario(domain_id: str, scenario_id: str) -> Scenario | None:
    for scenario in _load_scenarios(domain_id):
        if scenario.scenario_id == scenario_id:
            return scenario
    return None


def clear_cache() -> None:
    _PACK_CACHE.clear()
    _SCENARIO_CACHE.clear()
