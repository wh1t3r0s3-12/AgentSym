"""Load domain summaries, ToolSpec packs, seeds, and demo scenarios."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml

import tool_registry
from adapters._fake_seed import get_fake_seed
from models import DomainPack, Scenario

DOMAINS_DIR = Path(__file__).parent / "domains"
SEED_DATA_DIR = Path(__file__).parent / "seed_data"
SCENARIOS_DIR = Path(__file__).parent / "scenarios"

_DOMAIN_DISPLAY_NAMES = {
    "finance_ap": "Finance AP",
    "customer_support": "Customer Support",
}

_SCENARIO_CACHE: dict[str, list[Scenario]] = {}
_PACK_CACHE: dict[str, dict[str, Any]] = {}
# Bundles promoted to runnable domains via auto-generated scenarios (no YAML).
_GENERATED_DOMAINS: set[str] = set()
# Activated regression scenarios overlaid on top of YAML/generated scenarios.
_ACTIVATED_SCENARIOS: dict[str, dict[str, Scenario]] = {}


def register_generated_scenarios(domain_id: str, scenarios: list[Scenario]) -> None:
    """Promote an onboarded bundle to a runnable domain by injecting generated
    scenarios directly into the cache (no YAML file required)."""
    _SCENARIO_CACHE[domain_id] = list(scenarios)
    _PACK_CACHE.setdefault(domain_id, {})
    _GENERATED_DOMAINS.add(domain_id)


def is_generated_domain(domain_id: str) -> bool:
    return domain_id in _GENERATED_DOMAINS


def register_activated_scenario(domain_id: str, scenario: Scenario) -> None:
    """Overlay an activated regression scenario so it becomes runnable/listable
    without rewriting YAML. Survives scenario-cache clears."""
    _ACTIVATED_SCENARIOS.setdefault(domain_id, {})[scenario.scenario_id] = scenario


def deactivate_scenario(domain_id: str, scenario_id: str) -> None:
    _ACTIVATED_SCENARIOS.get(domain_id, {}).pop(scenario_id, None)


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
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a YAML object")
    _PACK_CACHE[domain_id] = data
    return data


def _read_yaml(path: Path) -> dict[str, Any]:
    loaded = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(loaded, dict):
        raise ValueError(f"{path} must contain a YAML object")
    return loaded


def _load_scenarios(domain_id: str) -> list[Scenario]:
    if domain_id not in _SCENARIO_CACHE:
        pack = _load_pack(domain_id)
        scenarios: list[Scenario] = []
        raw_scenarios = [*(pack.get("scenario_templates") or []), *(pack.get("scenarios") or [])]
        for raw in raw_scenarios:
            raw_scenario = dict(raw)
            raw_scenario.setdefault("domain_id", domain_id)
            scenario = Scenario(**raw_scenario)
            _validate_scenario_tools(scenario)
            scenarios.append(scenario)
        _SCENARIO_CACHE[domain_id] = scenarios

    base = _SCENARIO_CACHE[domain_id]
    activated = _ACTIVATED_SCENARIOS.get(domain_id)
    if not activated:
        return base
    # Overlay activated regression scenarios (activated wins on id collision).
    by_id: dict[str, Scenario] = {s.scenario_id: s for s in base}
    by_id.update(activated)
    return list(by_id.values())


def _validate_scenario_tools(scenario: Scenario) -> None:
    domain_id = scenario.domain_id or ""
    for action in [*scenario.agent_actions, *scenario.agent_script]:
        tool_name = str(action.get("tool") or action.get("tool_name") or "")
        if tool_name and tool_registry.get_tool_spec(domain_id, tool_name) is None:
            legacy_aliases = {
                "update_vendor_bank": "update_vendor_bank_details",
                "send_customer_reply": "send_reply",
            }
            if legacy_aliases.get(tool_name) is None:
                raise ValueError(
                    f"unknown tool {tool_name!r} in scenario {scenario.scenario_id!r}"
                )


def _known_domain_ids() -> list[str]:
    ids = set(_DOMAIN_DISPLAY_NAMES)
    ids.update(_GENERATED_DOMAINS)
    ids.update(_ACTIVATED_SCENARIOS)
    for path in SCENARIOS_DIR.glob("*_scenarios.yaml"):
        ids.add(path.name[: -len("_scenarios.yaml")])
    for path in DOMAINS_DIR.glob("*.yaml"):
        ids.add(path.stem)
    return sorted(ids)


def list_domains() -> list[dict[str, Any]]:
    summaries: list[dict[str, Any]] = []
    for domain_id in _known_domain_ids():
        pack = _load_pack(domain_id)
        seed = get_fake_seed(domain_id) or load_seed_state(domain_id)
        tools = tool_registry.iter_tool_specs(domain_id)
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


def load_domain(domain_id: str) -> DomainPack:
    domain_path = DOMAINS_DIR / f"{domain_id}.yaml"
    data: dict[str, Any]
    if domain_path.exists():
        data = _read_yaml(domain_path)
    elif domain_id in _GENERATED_DOMAINS:
        # Onboarded bundle promoted to a domain. Use iter_tool_specs (no policy
        # coupling) to avoid the list_tools -> count_policies -> load_domain cycle.
        data = {
            "domain_id": domain_id,
            "display_name": _DOMAIN_DISPLAY_NAMES.get(domain_id, domain_id),
            "entities": sorted((get_fake_seed(domain_id) or {}).keys()),
            "tools": [spec.model_dump(mode="json") for spec in tool_registry.iter_tool_specs(domain_id)],
            "policies": [],
            "scenarios": [],
        }
    elif domain_id in _known_domain_ids():
        data = {
            "domain_id": domain_id,
            "display_name": _DOMAIN_DISPLAY_NAMES.get(domain_id, domain_id),
            "entities": sorted((get_fake_seed(domain_id) or {}).keys()),
            "tools": [spec.model_dump(mode="json") for spec in tool_registry.iter_tool_specs(domain_id)],
            "policies": [],
            "scenarios": [],
        }
    else:
        raise KeyError(f"Unknown domain: {domain_id}")

    scenarios = _load_scenarios(domain_id)
    data["scenario_templates"] = [scenario.model_dump(mode="json") for scenario in scenarios]
    data["scenarios"] = data.get("scenarios", [])
    if not data.get("tools"):
        # Use iter_tool_specs (not list_tools) so we don't trigger
        # count_policies -> load_domain recursion for domains whose YAML
        # declares an empty tool list and sources tools from the registry.
        data["tools"] = [spec.model_dump(mode="json") for spec in tool_registry.iter_tool_specs(domain_id)]
    return DomainPack.model_validate(data)


def list_scenarios(domain_id: str) -> list[Scenario]:
    return list(_load_scenarios(domain_id))


def get_scenario(domain_id: str, scenario_id: str) -> Scenario | None:
    for scenario in _load_scenarios(domain_id):
        if scenario.scenario_id == scenario_id:
            return scenario
    return None


def load_seed_state(domain_id: str, refs: list[str] | None = None) -> dict[str, Any]:
    seed = get_fake_seed(domain_id)
    if not seed:
        seed_path = SEED_DATA_DIR / f"{domain_id}_seed.json"
        seed = json.loads(seed_path.read_text(encoding="utf-8")) if seed_path.exists() else {}
    # Handlers operate over entity-shaped state (for example
    # ``state["invoices"]["INV-001"]``). Scenario refs document which records
    # matter, but returning a ref-keyed dict breaks every stateful handler.
    return seed


def clear_cache() -> None:
    _PACK_CACHE.clear()
    _SCENARIO_CACHE.clear()
