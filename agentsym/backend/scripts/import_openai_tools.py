"""Import OpenAI function/tool schemas into an AgentSym ToolSpec YAML file."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import yaml

import tool_importers

_BACKEND_DIR = Path(__file__).resolve().parents[1]


def _load_payload(path: Path) -> Any:
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() in {".yaml", ".yml"}:
        return yaml.safe_load(text)
    return json.loads(text)


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Import OpenAI tools into ToolSpecs.")
    parser.add_argument("--input", required=True, help="OpenAI tools JSON/YAML file.")
    parser.add_argument("--pack", required=True, help="Target pack/domain id.")
    parser.add_argument("--description", default="Imported from OpenAI tool schemas.")
    parser.add_argument("--output", help="Output YAML path. Defaults to backend/toolspecs/<pack>.yaml.")
    parser.add_argument("--dry-run", action="store_true", help="Print YAML instead of writing.")
    parser.add_argument("--force", action="store_true", help="Overwrite an existing output file.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    data = tool_importers.import_openai_tools(_load_payload(Path(args.input)), args.pack, args.description)
    rendered = tool_importers.render_imported_toolspec_yaml(data)
    if args.dry_run:
        sys.stdout.write(rendered)
        return 0
    output = Path(args.output) if args.output else _BACKEND_DIR / "toolspecs" / f"{args.pack}.yaml"
    if output.exists() and not args.force:
        raise SystemExit(f"error: output exists: {output}; use --force to overwrite")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(rendered, encoding="utf-8")
    sys.stdout.write(f"Wrote {output}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
