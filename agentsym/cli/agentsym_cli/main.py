"""AgentSym CLI implementation.

Commands:
    agentsym gate      --build-id --domain   # query the deploy gate, exit-code by decision
    agentsym run-loop  --build-id --domain   # run the improvement loop
    agentsym suite     --build-id --domain   # run the active regression suite
    agentsym certify   --build-id --domain   # print the certification report

Exit codes (gate/certify):
    0  certified | monitor_only       (safe to proceed)
    2  needs_human_review
    3  insufficient_coverage
    4  blocked
    1  transport/other error
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any

try:
    import httpx
except ImportError:  # pragma: no cover
    httpx = None  # type: ignore[assignment]

# Gate decision -> process exit code.
EXIT_CODES = {
    "certified": 0,
    "monitor_only": 0,
    "needs_human_review": 2,
    "insufficient_coverage": 3,
    "blocked": 4,
}


def _make_client(api_url: str, api_key: str | None, http_client: Any = None):
    if http_client is not None:
        return http_client
    if httpx is None:  # pragma: no cover
        raise RuntimeError("httpx is required unless an http_client is provided")
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    return httpx.Client(base_url=api_url.rstrip("/"), headers=headers, timeout=180)


def _decision_exit(decision: str) -> int:
    return EXIT_CODES.get(decision, 1)


def cmd_gate(args: argparse.Namespace, client: Any) -> int:
    response = client.get(f"/builds/{args.build_id}/deploy-gate", params={"domain_id": args.domain})
    response.raise_for_status()
    gate = response.json()
    decision = str(gate.get("decision", "unknown"))
    print(f"deploy gate [{args.build_id}/{args.domain}]: {decision}")
    for reason in gate.get("reasons", []) or []:
        print(f"  - {reason}")
    return _decision_exit(decision)


def cmd_run_loop(args: argparse.Namespace, client: Any) -> int:
    payload = {
        "domain_id": args.domain,
        "build_id": args.build_id,
        "run_count": args.run_count,
        "iterations": args.iterations,
        "fast_mode": True,
        "use_scripted_agent": True,
    }
    response = client.post("/improvement-loops/run", json=payload)
    response.raise_for_status()
    summary = (response.json().get("summary") or {})
    print(
        f"improvement loop done: pass_rate={summary.get('pass_rate')} "
        f"resilience_delta={summary.get('resilience_delta')} "
        f"policies_applied={summary.get('policies_applied')}"
    )
    return 0


def cmd_suite(args: argparse.Namespace, client: Any) -> int:
    response = client.post(
        f"/builds/{args.build_id}/run-regression-suite", params={"domain_id": args.domain}
    )
    response.raise_for_status()
    result = response.json()
    print(f"regression suite: {result.get('passed')}/{result.get('total')} passed")
    return 0 if result.get("failed", 0) == 0 else 4


def cmd_certify(args: argparse.Namespace, client: Any) -> int:
    response = client.get(
        f"/builds/{args.build_id}/certification-report", params={"domain_id": args.domain}
    )
    response.raise_for_status()
    report = response.json()
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(report.get("markdown") or json.dumps(report, indent=2))
    decision = str((report.get("deploy_gate") or {}).get("decision", "unknown"))
    return _decision_exit(decision)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="agentsym", description="AgentSym CI/CD gate CLI")
    parser.add_argument(
        "--api-url",
        default=os.getenv("AGENTSYM_API_URL", "http://127.0.0.1:8000"),
        help="AgentSym API base URL (env: AGENTSYM_API_URL).",
    )
    parser.add_argument(
        "--api-key",
        default=os.getenv("AGENTSYM_API_KEY"),
        help="Bearer API key when AGENTSYM_AUTH is enabled (env: AGENTSYM_API_KEY).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    for name in ("gate", "run-loop", "suite", "certify"):
        sp = sub.add_parser(name)
        sp.add_argument("--build-id", required=True)
        sp.add_argument("--domain", default="finance_ap")
        if name == "run-loop":
            sp.add_argument("--run-count", type=int, default=8)
            sp.add_argument("--iterations", type=int, default=3)
        if name == "certify":
            sp.add_argument("--json", action="store_true", help="Emit JSON instead of markdown.")
    return parser


_DISPATCH = {
    "gate": cmd_gate,
    "run-loop": cmd_run_loop,
    "suite": cmd_suite,
    "certify": cmd_certify,
}


def main(argv: list[str] | None = None, http_client: Any = None) -> int:
    args = build_parser().parse_args(argv)
    client = _make_client(args.api_url, args.api_key, http_client)
    handler = _DISPATCH[args.command]
    try:
        return handler(args, client)
    except Exception as exc:  # noqa: BLE001 - surface as CLI error
        print(f"agentsym: error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
