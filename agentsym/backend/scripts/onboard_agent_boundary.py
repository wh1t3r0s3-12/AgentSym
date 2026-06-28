"""One-command onboarding for a customer-owned agent/tool boundary."""

from __future__ import annotations

import argparse
import json
import sys

import tool_boundary


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Discover, register, persist, and smoke-check an external agent tool boundary.",
    )
    parser.add_argument("--bundle", required=True, help="AgentSym bundle id, for example support_provider.")
    parser.add_argument("--server-url", required=True, help="Base URL for the customer's tool boundary.")
    parser.add_argument("--source-type", default="mcp", choices=["mcp", "openai", "openai_tools", "openapi"])
    parser.add_argument("--tools-path", default="/agent/tools/list", help="Path or URL for tool discovery.")
    parser.add_argument("--call-path", default="/agent/tools/call", help="Path or URL for tool execution.")
    parser.add_argument("--description", default="", help="Optional human-readable bundle description.")
    parser.add_argument(
        "--schema-only",
        action="store_true",
        help="Register and validate schemas without making a live tool call.",
    )
    parser.add_argument(
        "--test-tool",
        help="Optional tool name to call during onboarding when no read-only tool is available.",
    )
    parser.add_argument(
        "--test-args",
        default="{}",
        help='JSON object for --test-tool, for example {"ticket_id":"T-001"}.',
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    test_call = None
    if args.test_tool:
        try:
            parsed_args = json.loads(args.test_args)
        except json.JSONDecodeError as exc:
            raise SystemExit(f"--test-args must be valid JSON: {exc}") from exc
        if not isinstance(parsed_args, dict):
            raise SystemExit("--test-args must be a JSON object")
        test_call = {"tool_name": args.test_tool, "args": parsed_args}

    result = tool_boundary.onboard_agent_boundary(
        args.bundle,
        args.server_url,
        source_type=args.source_type,
        tool_list_path=args.tools_path,
        tool_call_path=args.call_path,
        description=args.description,
        test_call=test_call,
        live_check=not args.schema_only,
    )
    sys.stdout.write(json.dumps(result, indent=2) + "\n")
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
