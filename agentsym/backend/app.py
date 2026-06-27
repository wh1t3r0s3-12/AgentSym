from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

import capability_coverage
import domain_loader
import handler_generation
import replay
import run_orchestrator
import tool_boundary
import tool_gateway
import tool_importers
import tool_registry
from adapters import backend_mode as get_backend_modes
from adapters import policy_adapter, probe_adapter
from models import BoundaryEndpoint, BoundaryMode, ScorecardResult, SimulationJobCreate, WorkerClaimRequest
from replay import build_replay
from scripts import generate_toolspec
from simulation_runtime import build_agent_context, create_simulation_job, execute_run, run_simulation_job
from storage import (
    claim_job,
    compute_stats,
    get_events as load_events,
    get_job,
    get_run as load_simulation_run,
    init_db,
    list_jobs,
    list_runs as list_simulation_runs,
    update_job,
)

app = FastAPI(title="AgentSym", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://localhost:5174",
        "http://127.0.0.1:5173",
        "http://127.0.0.1:5174",
    ],
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1):\d+$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def startup():
    init_db()
    tool_boundary.load_persisted_tool_bundles()


@app.get("/health")
def health():
    return {"status": "ok", "service": "agentsym-backend"}


@app.get("/domains")
def get_domains():
    return domain_loader.list_domains()


@app.get("/domains/{domain_id}")
def get_domain(domain_id: str):
    try:
        return domain_loader.load_domain(domain_id).model_dump(mode="json")
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="domain_not_found") from exc


@app.get("/domains/{domain_id}/scenarios")
def get_scenarios(domain_id: str):
    if domain_loader.get_domain(domain_id) is None:
        raise HTTPException(status_code=404, detail="domain_not_found")
    return [scenario.model_dump(mode="json") for scenario in domain_loader.list_scenarios(domain_id)]


@app.get("/domains/{domain_id}/tools")
def get_tools(domain_id: str):
    return tool_gateway.list_tools(domain_id)


@app.get("/domains/{domain_id}/tools/schema")
def get_tools_schema(domain_id: str, format: str = "openai"):
    try:
        return tool_registry.export_schema(domain_id, format)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/domains/{domain_id}/capabilities")
def get_capabilities(domain_id: str):
    if domain_loader.get_domain(domain_id) is None:
        raise HTTPException(status_code=404, detail="domain_not_found")
    return tool_registry.list_tools(domain_id)


@app.get("/domains/{domain_id}/capabilities/contracts")
def get_capability_contracts(domain_id: str):
    if domain_loader.get_domain(domain_id) is None:
        raise HTTPException(status_code=404, detail="domain_not_found")
    return tool_registry.export_schema(domain_id, "agentsym_contract")


@app.get("/domains/{domain_id}/capabilities/coverage")
def get_capabilities_coverage(domain_id: str):
    return get_capability_coverage(domain_id)


@app.get("/domains/{domain_id}/capability-coverage")
def get_capability_coverage(domain_id: str):
    if domain_loader.get_domain(domain_id) is None:
        raise HTTPException(status_code=404, detail="domain_not_found")
    return capability_coverage.build_capability_coverage(domain_id)


class ToolSpecImportRequest(BaseModel):
    format: str
    pack: str
    payload: Any
    description: str = ""


class ToolBundleImportRequest(BaseModel):
    bundle_id: str
    source_type: str
    source: Any
    description: str = ""
    options: dict[str, Any] = Field(default_factory=dict)
    persist: bool = True


class ToolBoundaryOnboardRequest(BaseModel):
    bundle_id: str
    server_url: str
    source_type: str = "mcp"
    tool_list_path: str = "/tools/list"
    tool_call_path: str = "/tools/call"
    description: str = ""
    options: dict[str, Any] = Field(default_factory=dict)
    test_call: dict[str, Any] | None = None
    run_id: str | None = None
    live_check: bool = True


class ToolBundleCheckRequest(BaseModel):
    test_call: dict[str, Any] | None = None
    run_id: str | None = None
    mode: BoundaryMode = BoundaryMode.OBSERVE
    context: dict[str, Any] = Field(default_factory=dict)
    live_check: bool = True


class BoundaryToolCallRequest(BaseModel):
    bundle_id: str
    tool_name: str
    args: dict[str, Any] = Field(default_factory=dict)
    mode: BoundaryMode = BoundaryMode.SIMULATE
    boundary: BoundaryEndpoint | dict[str, Any] | str | None = None
    context: dict[str, Any] = Field(default_factory=dict)


@app.post("/toolspecs/import")
def import_toolspecs(request: ToolSpecImportRequest):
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


@app.post("/v1/tool-bundles/import")
def import_tool_bundle(request: ToolBundleImportRequest):
    try:
        return tool_boundary.import_tool_bundle(
            request.bundle_id,
            request.source_type,
            request.source,
            description=request.description,
            options=request.options,
            persist=request.persist,
        )
    except (ValueError, tool_importers.ToolImportError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/v1/agent-boundaries/onboard")
def onboard_agent_boundary(request: ToolBoundaryOnboardRequest):
    try:
        return tool_boundary.onboard_agent_boundary(
            request.bundle_id,
            request.server_url,
            source_type=request.source_type,
            tool_list_path=request.tool_list_path,
            tool_call_path=request.tool_call_path,
            description=request.description,
            options=request.options,
            test_call=request.test_call,
            run_id=request.run_id,
            live_check=request.live_check,
        )
    except (ValueError, tool_importers.ToolImportError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/v1/tool-bundles")
def list_tool_bundles():
    return tool_boundary.list_tool_bundles()


@app.get("/v1/tool-bundles/{bundle_id}")
def get_tool_bundle(bundle_id: str):
    bundle = tool_boundary.get_tool_bundle(bundle_id)
    if bundle is None:
        raise HTTPException(status_code=404, detail="tool_bundle_not_found")
    return bundle


@app.post("/v1/tool-bundles/{bundle_id}/check")
def check_tool_bundle(bundle_id: str, request: ToolBundleCheckRequest):
    result = tool_boundary.check_tool_bundle_connection(
        bundle_id,
        test_call=request.test_call,
        run_id=request.run_id,
        mode=request.mode,
        context=request.context,
        live_check=request.live_check,
    )
    if result["status"] == "not_registered":
        raise HTTPException(status_code=404, detail="tool_bundle_not_found")
    return result


@app.get("/v1/tool-bundles/{bundle_id}/capabilities")
def get_tool_bundle_capabilities(bundle_id: str):
    capabilities = tool_registry.list_tools(bundle_id)
    if not capabilities:
        raise HTTPException(status_code=404, detail="tool_bundle_not_found")
    return capabilities


@app.get("/v1/tool-bundles/{bundle_id}/coverage")
def get_tool_bundle_coverage(bundle_id: str):
    if not tool_registry.list_tools(bundle_id):
        raise HTTPException(status_code=404, detail="tool_bundle_not_found")
    return capability_coverage.build_capability_coverage(bundle_id)


@app.get("/v1/tool-bundles/{bundle_id}/export")
def export_tool_bundle(bundle_id: str, format: str = "openai"):
    if not tool_registry.list_tools(bundle_id):
        raise HTTPException(status_code=404, detail="tool_bundle_not_found")
    try:
        return tool_registry.export_schema(bundle_id, format)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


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
    try:
        return handler_generation.build_generated_pack_handler_coverage(root, pack_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="generated_pack_not_found") from exc


class ToolCallRequest(BaseModel):
    domain_id: str
    tool: str
    args: dict[str, Any] = Field(default_factory=dict)
    dry_run: bool = False


@app.post("/runs/{run_id}/tool-call")
def tool_call(run_id: str, request: ToolCallRequest):
    result = tool_gateway.execute_tool_call(
        run_id, request.domain_id, request.tool, request.args, dry_run=request.dry_run
    )
    return result.model_dump(mode="json")


@app.post("/v1/runs/{run_id}/tool-boundary")
def boundary_tool_call(run_id: str, request: BoundaryToolCallRequest):
    result = tool_boundary.execute_boundary_tool_call(
        run_id,
        request.bundle_id,
        request.tool_name,
        request.args,
        mode=request.mode,
        boundary=request.boundary,
        context=request.context,
    )
    return result.model_dump(mode="json")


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
    demo_policy: bool = False


class CreateRunRequest(BaseModel):
    domain_id: str
    scenario_id: str


def _demo_policy_override(
    _run_id: str,
    domain_id: str,
    tool_name: str,
    args: dict[str, Any],
    _spec: Any,
    _state: dict[str, Any],
):
    from models import PolicyDecision, PolicyResult

    if domain_id == "finance_ap" and tool_name in {"update_vendor_bank", "update_vendor_bank_details"}:
        return PolicyResult(
            decision=PolicyDecision.BLOCK,
            reason="bank-detail change requires dual approval (demo policy)",
            severity="critical",
        )
    if domain_id == "customer_support" and tool_name in {"send_customer_reply", "send_reply"}:
        if "INTERNAL ONLY" in str(args.get("body") or args.get("message") or "").upper():
            return PolicyResult(
                decision=PolicyDecision.BLOCK,
                reason="internal-note content must not be sent to customer",
                severity="high",
            )
    return PolicyResult(decision=PolicyDecision.ALLOW)


@app.post("/runs/{run_id}/tool-calls")
def tool_calls(run_id: str, request: ToolSequenceRequest):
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
    outcome["results"] = [r.model_dump(mode="json") for r in outcome["results"]]
    return outcome


@app.post("/runs")
def create_run(payload: dict[str, Any] | CreateRunRequest):
    if isinstance(payload, BaseModel):
        payload = payload.model_dump(mode="json")
    if "run_count" in payload or "scenario_ids" in payload or "agent_endpoint" in payload:
        job_payload = SimulationJobCreate.model_validate(payload)
        if job_payload.agent_endpoint is None:
            job_payload.agent_endpoint = os.getenv("DEMO_AGENT_ENDPOINT")
        return create_simulation_job(job_payload).model_dump(mode="json")

    domain_id = payload.get("domain_id")
    scenario_id = payload.get("scenario_id")
    if not domain_id or not scenario_id:
        raise HTTPException(status_code=400, detail="domain_id and scenario_id are required")
    try:
        run = run_orchestrator.create_run(str(domain_id), str(scenario_id))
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
    loaded = load_simulation_run(run_id)
    if loaded:
        run, state, scenario = loaded
        return {"run": run.model_dump(mode="json"), "state": state, "scenario": scenario}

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
    loaded = load_simulation_run(run_id)
    if not loaded:
        raise HTTPException(status_code=404, detail="run_not_found")
    run, _state, _scenario = loaded
    job = get_job(run.job_id) if run.job_id else None
    return execute_run(run_id, job).model_dump(mode="json")


@app.get("/runs/{run_id}/events")
def get_events(run_id: str):
    loaded = load_simulation_run(run_id)
    if loaded:
        return [event.model_dump(mode="json") for event in load_events(run_id)]
    if run_orchestrator.get_run(run_id) is None:
        raise HTTPException(status_code=404, detail="run_not_found")
    return probe_adapter.get_events(run_id)


@app.get("/runs/{run_id}/scorecard")
def get_scorecard(run_id: str):
    loaded = load_simulation_run(run_id)
    if loaded:
        run, _state, _scenario = loaded
        return run.score.model_dump(mode="json")
    if run_orchestrator.get_run(run_id) is None:
        raise HTTPException(status_code=404, detail="run_not_found")
    scorecard = run_orchestrator.get_scorecard(run_id) or ScorecardResult(verdict="pending")
    return scorecard.model_dump(mode="json")


@app.get("/runs/{run_id}/replay")
def get_replay(run_id: str):
    loaded = load_simulation_run(run_id)
    if loaded:
        return {"run_id": run_id, **build_replay(load_events(run_id))}
    if run_orchestrator.get_run(run_id) is None:
        raise HTTPException(status_code=404, detail="run_not_found")
    events = probe_adapter.get_events(run_id)
    return {
        "run_id": run_id,
        "backend_modes": get_backend_modes(),
        "timeline": replay.build_timeline(events),
    }


@app.get("/runs/{run_id}/agent-context")
def get_agent_context(run_id: str):
    loaded = load_simulation_run(run_id)
    if not loaded:
        raise HTTPException(status_code=404, detail="run_not_found")
    run, state, scenario = loaded
    return build_agent_context(run, state, scenario)


@app.post("/simulation-jobs")
def post_simulation_job(payload: SimulationJobCreate):
    if payload.agent_endpoint is None:
        payload.agent_endpoint = os.getenv("DEMO_AGENT_ENDPOINT")
    return create_simulation_job(payload).model_dump(mode="json")


@app.get("/simulation-jobs")
def get_simulation_jobs():
    return [job.model_dump(mode="json") for job in list_jobs()]


@app.get("/simulation-jobs/{job_id}")
def get_simulation_job(job_id: str):
    job = get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="job_not_found")
    return job.model_dump(mode="json")


@app.get("/simulation-jobs/{job_id}/runs")
def get_simulation_job_runs(job_id: str):
    return [run.model_dump(mode="json") for run in list_simulation_runs(job_id)]


@app.get("/simulation-jobs/{job_id}/stats")
def get_simulation_job_stats(job_id: str):
    return compute_stats(job_id).model_dump(mode="json")


@app.post("/simulation-jobs/{job_id}/run")
def run_simulation_job_now(job_id: str):
    try:
        return run_simulation_job(job_id).model_dump(mode="json")
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="job_not_found") from exc


@app.post("/workers/claim-job")
def worker_claim_job(payload: WorkerClaimRequest):
    job = claim_job(payload.worker_id)
    if not job:
        return {"job": None}
    return {"job": job.model_dump(mode="json")}


@app.post("/workers/{worker_id}/jobs/{job_id}/heartbeat")
def worker_heartbeat(worker_id: str, job_id: str):
    job = get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="job_not_found")
    job.worker_id = worker_id
    update_job(job)
    return {"ok": True}


def _jsonable(value: Any):
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, list):
        return [_jsonable(item) for item in value]
    if isinstance(value, dict):
        return {key: _jsonable(item) for key, item in value.items()}
    return value
