"""CLI wrapper for offline ToolSpec importers."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import yaml

import tool_importers


def _load_payload(path: Path) -> Any:
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() in {".yaml", ".yml"}:
        return yaml.safe_load(text)
    return json.loads(text)


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Import OpenAI, MCP, or OpenAPI tool definitions into AgentSym YAML.",
    )
    parser.add_argument("--format", choices=["openai", "mcp", "openapi"], required=True)
    parser.add_argument("--input", required=True, help="Path to JSON/YAML payload.")
    parser.add_argument("--domain", required=True, help="Target AgentSym domain id.")
    parser.add_argument("--description", default="", help="Optional imported pack description.")
    parser.add_argument("--output", help="Optional path to write YAML. Defaults to stdout.")
    return parser.parse_args(argv)


def convert(args: argparse.Namespace) -> dict[str, Any]:
    payload = _load_payload(Path(args.input))
    description = args.description or f"Imported from {args.format}."
    if args.format == "openai":
        return tool_importers.import_openai_tools(payload, args.domain, description)
    if args.format == "mcp":
        return tool_importers.import_mcp_tools(payload, args.domain, description)
    if args.format == "openapi":
        return tool_importers.import_openapi(payload, args.domain, description)
    raise ValueError(f"unsupported importer format: {args.format}")


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    rendered = tool_importers.render_imported_toolspec_yaml(convert(args))
    if args.output:
        Path(args.output).write_text(rendered, encoding="utf-8")
    else:
        sys.stdout.write(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
