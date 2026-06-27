from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

import domain_loader
import capability_coverage
import handler_generation
import replay
import run_orchestrator
import tool_importers
import tool_gateway
import tool_registry
from adapters import backend_mode as get_backend_modes
from adapters import probe_adapter
from models import ScorecardResult
from scripts import generate_toolspec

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


@app.get("/domains/{domain_id}/capabilities")
def get_capabilities(domain_id: str):
    """CapabilitySpec-compatible registry metadata for UI and external agents."""
    if domain_loader.get_domain(domain_id) is None:
        raise HTTPException(status_code=404, detail="domain_not_found")
    return tool_registry.list_tools(domain_id)


@app.get("/domains/{domain_id}/capabilities/contracts")
def get_capability_contracts(domain_id: str):
    """Full internal contract export for deploy gates and production monitor."""
    if domain_loader.get_domain(domain_id) is None:
        raise HTTPException(status_code=404, detail="domain_not_found")
    return tool_registry.export_schema(domain_id, "agentsym_contract")


@app.get("/domains/{domain_id}/capabilities/coverage")
def get_capabilities_coverage(domain_id: str):
    """Capability-pack coverage report in the PB coverage shape."""
    return get_capability_coverage(domain_id)


@app.get("/domains/{domain_id}/capability-coverage")
def get_capability_coverage(domain_id: str):
    """Capability-pack coverage report for contracts, handlers, and scenarios."""
    if domain_loader.get_domain(domain_id) is None:
        raise HTTPException(status_code=404, detail="domain_not_found")
    return capability_coverage.build_capability_coverage(domain_id)


class ToolSpecImportRequest(BaseModel):
    format: str
    pack: str
    payload: Any
    description: str = ""


@app.post("/toolspecs/import")
def import_toolspecs(request: ToolSpecImportRequest):
    """Import OpenAPI, MCP, or OpenAI tool schemas without live API calls."""
    fmt = request.format.strip().lower()
    description = request.description or f"Imported from {fmt}."
    try:
        if fmt == "openapi":
            data = tool_importers.import_openapi(request.payload, request.pack, description)
        elif fmt == "mcp":
            data = tool_importers.import_mcp_tools(request.payload, request.pack, description)
        elif fmt in {"openai", "openai_tools"}:
            data = tool_importers.import_openai_tools(request.payload, request.pack, description)
        else:
            raise ValueError(f"unsupported_import_format: {request.format}")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "pack_id": data.get("domain_id", request.pack),
        "toolspec": data,
        "yaml": tool_importers.render_imported_toolspec_yaml(data),
    }


class CapabilityPackGenerateRequest(BaseModel):
    domain: str
    description: str = ""
    write_files: bool = False
    output_dir: str | None = None
    force: bool = False
    smart_handlers: bool = False


class HandlerGenerateRequest(BaseModel):
    write_files: bool = False
    output_dir: str | None = None
    force: bool = False


@app.post("/capability-packs/generate")
def generate_capability_pack(request: CapabilityPackGenerateRequest):
    """Generate a natural-language capability-pack skeleton.

    By default this is a side-effect-free preview. Set write_files=true to write
    the generated pack artifacts to disk.
    """
    data = generate_toolspec._draft_to_yaml_data(request.domain, request.description)
    if request.write_files:
        try:
            written = generate_toolspec.generate_capability_pack(
                request.domain,
                request.description,
                output_dir=request.output_dir,
                data=data,
                force=request.force,
                smart_handlers=request.smart_handlers,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "pack_id": data["domain_id"],
            "toolspec": data,
            "written_files": [str(path) for path in written],
        }
    handler_spec = None
    if request.smart_handlers:
        try:
            handler_spec = handler_generation.build_smart_handler_artifacts(
                data["domain_id"],
                list(data.get("tools") or []),
                request.description,
            ).handler_spec_yaml
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "pack_id": data["domain_id"],
        "toolspec": data,
        "yaml": generate_toolspec.render_toolspec_yaml(request.domain, request.description),
        "smart_handlers": request.smart_handlers,
        "handler_spec": handler_spec,
    }


@app.post("/capability-packs/{pack_id}/generate-handlers")
def generate_capability_handlers(pack_id: str, request: HandlerGenerateRequest):
    """Generate HandlerSpec IR and compiled deterministic handlers for a pack."""
    tools = tool_registry.list_tools(pack_id)
    if not tools:
        raise HTTPException(status_code=404, detail="pack_not_found")
    try:
        artifacts = handler_generation.build_smart_handler_artifacts(pack_id, tools)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if request.write_files:
        from pathlib import Path

        root = Path(request.output_dir) if request.output_dir else Path(".")
        files = {
            root / "capability_packs" / pack_id / "handler_spec.yaml": artifacts.handler_spec_yaml,
            root / "tool_handlers" / f"{pack_id}.py": artifacts.handler_source,
            root / "seed_data" / f"{pack_id}_seed.json": artifacts.seed_json,
            root / "tests" / f"test_{pack_id}_tool_handlers.py": artifacts.handler_tests,
            root / "tests" / f"test_{pack_id}_handler_contracts.py": artifacts.contract_tests,
        }
        written: list[str] = []
        for path, content in files.items():
            if path.exists() and not request.force:
                raise HTTPException(status_code=400, detail=f"file_exists: {path}")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
            written.append(str(path))
        return {"pack_id": pack_id, "written_files": written, "coverage": artifacts.coverage_report}
    return {
        "pack_id": pack_id,
        "handler_spec": artifacts.handler_spec_yaml,
        "handler_source": artifacts.handler_source,
        "coverage": artifacts.coverage_report,
    }


@app.get("/capability-packs/{pack_id}/handler-coverage")
def get_handler_coverage(pack_id: str, root: str = "."):
    """Report generated smart-handler lint, placeholder, plan, and test coverage."""
    try:
        return handler_generation.build_generated_pack_handler_coverage(root, pack_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="generated_pack_not_found") from exc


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
