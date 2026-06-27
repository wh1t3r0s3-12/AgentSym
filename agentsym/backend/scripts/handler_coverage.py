"""Coverage gate for generated smart handler artifacts."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

import handler_generation


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Report generated handler coverage.")
    parser.add_argument("--pack", required=True, help="Pack/domain id.")
    parser.add_argument("--root", default=".", help="Pack root containing toolspecs/ and tool_handlers/.")
    parser.add_argument("--format", choices=["yaml", "json"], default="yaml")
    parser.add_argument("--fail-on-gap", action="store_true", help="Return non-zero when coverage fails.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    report = handler_generation.build_generated_pack_handler_coverage(Path(args.root), args.pack)
    if args.format == "json":
        sys.stdout.write(json.dumps(report, indent=2) + "\n")
    else:
        sys.stdout.write(yaml.safe_dump(report, sort_keys=False, allow_unicode=False))
    if args.fail_on_gap and report["status"] != "pass":
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
