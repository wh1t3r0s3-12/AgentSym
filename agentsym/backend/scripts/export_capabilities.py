"""Export capability schemas/contracts for external or demo agents."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

import tool_registry


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Export AgentSym capabilities.")
    parser.add_argument("--pack", required=True, help="Pack/domain id.")
    parser.add_argument(
        "--format",
        required=True,
        choices=[
            "openai",
            "openai_legacy",
            "json_schema",
            "json_schema_with_contracts",
            "mcp",
            "agentsym_contract",
            "coverage",
        ],
    )
    parser.add_argument("--output", help="Optional output path.")
    parser.add_argument("--as-yaml", action="store_true", help="Write YAML instead of JSON.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    exported = tool_registry.export_schema(args.pack, args.format)
    rendered = (
        yaml.safe_dump(exported, sort_keys=False, allow_unicode=False)
        if args.as_yaml
        else json.dumps(exported, indent=2)
    )
    if args.output:
        Path(args.output).write_text(rendered + "\n", encoding="utf-8")
    else:
        sys.stdout.write(rendered + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
