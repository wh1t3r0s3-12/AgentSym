"""Print capability-pack coverage for a domain."""

from __future__ import annotations

import argparse
import json
import sys

import yaml

import capability_coverage


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Report AgentSym capability coverage.")
    parser.add_argument("--pack", required=True, help="Pack/domain id.")
    parser.add_argument("--format", choices=["yaml", "json"], default="yaml")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    report = capability_coverage.build_capability_coverage(args.pack)
    if args.format == "json":
        sys.stdout.write(json.dumps(report, indent=2) + "\n")
    else:
        sys.stdout.write(yaml.safe_dump(report, sort_keys=False, allow_unicode=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
