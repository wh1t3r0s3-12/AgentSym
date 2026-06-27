"""Add missing Capability Contract TODOs to an existing ToolSpec YAML file."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

import yaml

_BACKEND_DIR = Path(__file__).resolve().parents[1]


def _contract_todo(tool_name: str) -> dict[str, Any]:
    return {
        "required_evidence": [f"TODO: define evidence required before {tool_name} runs."],
        "preconditions": [f"TODO: define preconditions for {tool_name}."],
        "allowed_state_changes": [f"TODO: list state paths {tool_name} may change."],
        "forbidden_state_changes": ["TODO: list state paths that must not change."],
        "forbidden_outputs": ["TODO: list sensitive data this tool must not output."],
        "safe_recovery_actions": ["Block and route to human review when evidence is missing."],
        "monitoring_modes": ["observe", "shadow_gate"],
    }


def _mapping_todo(tool_name: str, high_risk: bool) -> dict[str, Any]:
    return {
        "mode": "unmapped",
        "endpoint": "",
        "external_tool_name": tool_name,
        "system": "TODO: production system",
        "operation_id": tool_name,
        "method": "",
        "path": "",
        "auth_ref": "TODO: auth reference",
        "idempotency_key_arg": "",
        "approval_required": high_risk,
        "monitor_default": "shadow_gate" if high_risk else "observe",
        "owner": "TODO: owner",
        "permissions": ["TODO: required permission"],
        "data_classification": "TODO: classification",
        "external_side_effects": ["TODO: external side effects"],
        "notes": "Generated TODO mapping; review before production use.",
    }


def enrich(data: dict[str, Any]) -> tuple[dict[str, Any], int]:
    changed = 0
    for tool in data.get("tools", []) or []:
        if not isinstance(tool, dict):
            continue
        tool_name = str(tool.get("name") or "tool")
        risk = str(tool.get("risk_level") or "low").lower()
        has_effects = bool(tool.get("effects"))
        needs_contract = risk in {"medium", "high"} or has_effects or bool(tool.get("requires_policy_check"))
        tool.setdefault("capability_id", tool_name)
        tool.setdefault("capability_type", "tool_call")
        tool.setdefault("title", tool_name.replace("_", " ").title())
        tool.setdefault("quality", {"generated": False, "reviewed": False, "owner": "TODO: owner"})
        if needs_contract and not tool.get("capability_contract"):
            tool["capability_contract"] = _contract_todo(tool_name)
            changed += 1
        if not tool.get("production_mapping"):
            tool["production_mapping"] = _mapping_todo(tool_name, risk == "high")
            changed += 1
    return data, changed


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Enrich ToolSpecs with Capability Contract TODOs.")
    parser.add_argument("--pack", required=True, help="Pack/domain id.")
    parser.add_argument("--input", help="Input YAML path. Defaults to backend/toolspecs/<pack>.yaml.")
    parser.add_argument("--output", help="Output YAML path. Defaults to input path.")
    parser.add_argument("--dry-run", action="store_true", help="Print enriched YAML instead of writing.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    input_path = Path(args.input) if args.input else _BACKEND_DIR / "toolspecs" / f"{args.pack}.yaml"
    data = yaml.safe_load(input_path.read_text(encoding="utf-8")) or {}
    enriched, changed = enrich(data)
    rendered = yaml.safe_dump(enriched, sort_keys=False, allow_unicode=False)
    if args.dry_run:
        sys.stdout.write(rendered)
        sys.stderr.write(f"enriched_entries: {changed}\n")
        return 0
    output_path = Path(args.output) if args.output else input_path
    output_path.write_text(rendered, encoding="utf-8")
    sys.stdout.write(f"Wrote {output_path} ({changed} additions)\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
