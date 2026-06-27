"""Generate smart handler artifacts from an existing ToolSpec YAML."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

import handler_generation


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Compile HandlerSpec IR and fake handlers.")
    parser.add_argument("--pack", required=True, help="Pack/domain id.")
    parser.add_argument("--from-toolspec", required=True, help="Path to toolspec YAML.")
    parser.add_argument("--output", default=".", help="Root directory to write generated artifacts.")
    parser.add_argument("--description", default="", help="Optional domain description for seed data.")
    parser.add_argument("--force", action="store_true", help="Overwrite existing generated files.")
    return parser.parse_args(argv)


def _write(path: Path, content: str, force: bool) -> None:
    if path.exists() and not force:
        raise handler_generation.HandlerGenerationError(f"file already exists: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    toolspec_path = Path(args.from_toolspec)
    if not toolspec_path.exists():
        raise SystemExit(f"error: toolspec not found: {toolspec_path}")
    data = yaml.safe_load(toolspec_path.read_text(encoding="utf-8")) or {}
    tools = list(data.get("tools") or [])
    artifacts = handler_generation.build_smart_handler_artifacts(
        args.pack,
        tools,
        args.description or str(data.get("description") or ""),
    )
    root = Path(args.output)
    _write(root / "capability_packs" / args.pack / "handler_spec.yaml", artifacts.handler_spec_yaml, args.force)
    _write(root / "tool_handlers" / f"{args.pack}.py", artifacts.handler_source, args.force)
    _write(root / "seed_data" / f"{args.pack}_seed.json", artifacts.seed_json, args.force)
    _write(root / "tests" / f"test_{args.pack}_tool_handlers.py", artifacts.handler_tests, args.force)
    _write(root / "tests" / f"test_{args.pack}_handler_contracts.py", artifacts.contract_tests, args.force)
    _write(
        root / "capability_packs" / args.pack / "generation_report.json",
        json.dumps({"pack_id": args.pack, "handler_coverage": artifacts.coverage_report}, indent=2),
        args.force,
    )
    sys.stdout.write("Generated smart handler artifacts\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
