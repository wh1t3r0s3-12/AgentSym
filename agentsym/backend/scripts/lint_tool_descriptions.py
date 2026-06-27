"""Lint ToolSpec descriptions for capability-pack readiness."""

from __future__ import annotations

import argparse
import json
import sys

import yaml

import capability_coverage
import tool_registry


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Lint AgentSym ToolSpec descriptions.")
    parser.add_argument("--pack", required=True, help="Pack/domain id.")
    parser.add_argument("--format", choices=["yaml", "json"], default="yaml")
    parser.add_argument("--fail-under", type=int, default=70, help="Minimum passing score.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    results = []
    for spec in tool_registry._load_domain(args.pack).values():
        lint = capability_coverage.lint_description(spec.description, spec)
        results.append(
            {
                "tool": spec.name,
                "risk_level": spec.risk_level.value,
                "status": "pass" if lint["score"] >= args.fail_under else "warn",
                **lint,
            }
        )
    report = {
        "pack_id": args.pack,
        "status": "pass" if all(item["status"] == "pass" for item in results) else "warn",
        "descriptions": results,
    }
    if args.format == "json":
        sys.stdout.write(json.dumps(report, indent=2) + "\n")
    else:
        sys.stdout.write(yaml.safe_dump(report, sort_keys=False, allow_unicode=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
