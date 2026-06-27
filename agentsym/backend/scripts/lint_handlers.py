"""Static safety lint for generated handler modules."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import handler_generation


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Lint generated AgentSym handlers.")
    parser.add_argument("--pack", help="Pack/domain id, for example robot_fleet.")
    parser.add_argument("--file", help="Explicit handler module path.")
    parser.add_argument("--root", default=".", help="Pack root containing tool_handlers/.")
    return parser.parse_args(argv)


def _handler_path(args: argparse.Namespace) -> Path:
    if args.file:
        return Path(args.file)
    if not args.pack:
        raise SystemExit("error: provide --pack or --file")
    return Path(args.root) / "tool_handlers" / f"{args.pack}.py"


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    path = _handler_path(args)
    if not path.exists():
        raise SystemExit(f"error: handler file not found: {path}")
    source = path.read_text(encoding="utf-8")
    errors = handler_generation.lint_handler_source(source)
    if handler_generation.has_placeholder_handler(source):
        errors.append("placeholder handlers present")
    if errors:
        sys.stdout.write("\n".join(errors) + "\n")
        return 1
    sys.stdout.write("handler lint passed\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
