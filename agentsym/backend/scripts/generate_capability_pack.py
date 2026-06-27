"""CLI wrapper that writes a complete generated capability-pack skeleton."""

from __future__ import annotations

import argparse
import sys

from scripts import generate_toolspec


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate an AgentSym capability pack.")
    parser.add_argument("--domain", required=True, help="Domain id or name, for example claims_ops.")
    parser.add_argument("--description", default="", help="Natural-language domain description.")
    parser.add_argument("--output", help="Directory to write the pack into.")
    parser.add_argument("--force", action="store_true", help="Overwrite generated files if present.")
    parser.add_argument(
        "--smart-handlers",
        action="store_true",
        help="Generate HandlerSpec IR and deterministic compiled fake handlers.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    written = generate_toolspec.generate_capability_pack(
        args.domain,
        args.description,
        output_dir=args.output,
        force=args.force,
        smart_handlers=args.smart_handlers,
    )
    sys.stdout.write("Generated capability pack files:\n")
    sys.stdout.write("\n".join(str(path) for path in written) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
