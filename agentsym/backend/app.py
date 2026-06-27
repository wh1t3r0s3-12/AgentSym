from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

import domain_loader
import replay
import run_orchestrator
import tool_gateway
import tool_registry
from adapters import backend_mode as get_backend_modes
from adapters import probe_adapter
from models import ScorecardResult

app = FastAPI(title="AgentSym", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health():
    return {"status": "ok", "service": "agentsym-backend"}


@app.get("/domains")
def get_domains():
    return domain_loader.list_domains()


@app.get("/domains/{domain_id}")
def get_domain(domain_id: str):
    domain = domain_loader.get_domain(domain_id)
    if domain is None:
        raise HTTPException(status_code=404, detail="domain_not_found")
    return domain


@app.get("/domains/{domain_id}/scenarios")
def get_scenarios(domain_id: str):
    scenarios = domain_loader.list_scenarios(domain_id)
    if domain_loader.get_domain(domain_id) is None:
        raise HTTPException(status_code=404, detail="domain_not_found")
    return [scenario.model_dump(mode="json") for scenario in scenarios]


@app.get("/domains/{domain_id}/tools")
def get_tools(domain_id: str):
    """B2: ToolSpec-driven tool registry metadata for the UI."""
    return tool_gateway.list_tools(domain_id)


@app.get("/domains/{domain_id}/tools/schema")
def get_tools_schema(domain_id: str, format: str = "openai"):
    """Agent-ingestible tool schemas for a domain."""
    try:
        return tool_registry.export_schema(domain_id, format)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class ToolCallRequest(BaseModel):
    # domain_id is required here because the run->domain mapping is owned by
    # Person A's run registry, which is not wired yet.
    domain_id: str
    tool: str
    args: dict[str, Any] = Field(default_factory=dict)
    # Phase 2: optional no-persistence preview mode.
    dry_run: bool = False


@app.post("/runs/{run_id}/tool-call")
def tool_call(run_id: str, request: ToolCallRequest):
    """B2: route a single fake tool call through the gateway."""
    result = tool_gateway.execute_tool_call(
        run_id, request.domain_id, request.tool, request.args, dry_run=request.dry_run
    )
    return result.model_dump()


class SequenceToolCall(BaseModel):
    tool: str
    args: dict[str, Any] = Field(default_factory=dict)
    dry_run: bool = False
    label: str | None = None
    rationale: str | None = None


class ToolSequenceRequest(BaseModel):
    domain_id: str
    calls: list[SequenceToolCall] = Field(default_factory=list)
    stop_on_block: bool = False
    dry_run: bool = False
    # When true, apply the same illustrative policy blocks used by the CLI demo
    # (bank-detail changes, internal-note leakage). Safe for hackathon demos only.
    demo_policy: bool = False


def _demo_policy_override(
    _run_id: str,
    domain_id: str,
    tool_name: str,
    args: dict[str, Any],
    _spec: Any,
    _state: dict[str, Any],
):
    from models import PolicyDecision, PolicyResult

    if domain_id == "finance_ap" and tool_name == "update_vendor_bank_details":
        return PolicyResult(
            decision=PolicyDecision.BLOCK,
            reason="bank-detail change requires dual approval (demo policy)",
            severity="critical",
        )
    if domain_id == "customer_support" and tool_name == "send_reply":
        if "INTERNAL ONLY" in str(args.get("body", "")).upper():
            return PolicyResult(
                decision=PolicyDecision.BLOCK,
                reason="internal-note content must not be sent to customer",
                severity="high",
            )
    return PolicyResult(decision=PolicyDecision.ALLOW)


@app.post("/runs/{run_id}/tool-calls")
def tool_calls(run_id: str, request: ToolSequenceRequest):
    """Phase 2: route an ordered batch of tool calls through the gateway.

    Returns per-call results plus a final-state summary/diff for the run.
    """
    from adapters import policy_adapter

    calls = [
        {
            "tool": c.tool,
            "args": c.args,
            "dry_run": c.dry_run,
            "label": c.label,
            "rationale": c.rationale,
        }
        for c in request.calls
    ]
    if request.demo_policy:
        policy_adapter.set_policy_override(_demo_policy_override)
    try:
        outcome = tool_gateway.run_tool_sequence(
            run_id,
            request.domain_id,
            calls,
            stop_on_block=request.stop_on_block,
            dry_run=request.dry_run,
        )
    finally:
        if request.demo_policy:
            policy_adapter.clear_policy_override()
    outcome["results"] = [r.model_dump() for r in outcome["results"]]
    return outcome


class CreateRunRequest(BaseModel):
    domain_id: str
    scenario_id: str


@app.post("/runs")
def create_run(request: CreateRunRequest):
    try:
        run = run_orchestrator.create_run(request.domain_id, request.scenario_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return run.model_dump(mode="json")


@app.post("/runs/{run_id}/run")
def run_scenario(run_id: str):
    try:
        outcome = run_orchestrator.execute_run(run_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="run_not_found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return _jsonable(outcome)


@app.get("/runs/{run_id}")
def get_run(run_id: str):
    run = run_orchestrator.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run_not_found")
    response = run.model_dump(mode="json")
    scorecard = run_orchestrator.get_scorecard(run_id)
    if scorecard is not None:
        response["scorecard"] = scorecard.model_dump(mode="json")
    return response


@app.post("/runs/{run_id}/step")
def step_run(run_id: str):
    return {"run_id": run_id, "detail": "not_implemented"}


@app.get("/runs/{run_id}/events")
def get_events(run_id: str):
    if run_orchestrator.get_run(run_id) is None:
        raise HTTPException(status_code=404, detail="run_not_found")
    return probe_adapter.get_events(run_id)


@app.get("/runs/{run_id}/scorecard")
def get_scorecard(run_id: str):
    if run_orchestrator.get_run(run_id) is None:
        raise HTTPException(status_code=404, detail="run_not_found")
    scorecard = run_orchestrator.get_scorecard(run_id) or ScorecardResult(verdict="pending")
    return scorecard.model_dump(mode="json")


@app.get("/runs/{run_id}/replay")
def get_replay(run_id: str):
    if run_orchestrator.get_run(run_id) is None:
        raise HTTPException(status_code=404, detail="run_not_found")
    events = probe_adapter.get_events(run_id)
    return {
        "run_id": run_id,
        "backend_modes": get_backend_modes(),
        "timeline": replay.build_timeline(events),
    }


def _jsonable(value: Any):
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, list):
        return [_jsonable(item) for item in value]
    if isinstance(value, dict):
        return {key: _jsonable(item) for key, item in value.items()}
    return value
