from __future__ import annotations

import os
from typing import Any

from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

import capability_coverage
import deploy_gate
import domain_loader
import handler_generation
import improvement_loop
import production_monitor
import replay
import regression_builder
import run_orchestrator
import tool_boundary
import tool_gateway
import tool_importers
import tool_registry
from adapters import backend_mode as get_backend_modes
from adapters import policy_adapter, probe_adapter, state_adapter
from models import BoundaryEndpoint, BoundaryMode, ScorecardResult, SimulationJobCreate, WorkerClaimRequest
from models import AgentBuild, PolicyDecision, PolicyVersion
from replay import build_replay
from scripts import generate_toolspec
from simulation_runtime import build_agent_context, create_simulation_job, execute_run, run_simulation_job
from storage import (
    claim_job,
    compute_stats,
    get_agent_build as load_agent_build,
    get_events as load_events,
    get_job,
    get_run as load_simulation_run,
    init_db,
    list_state_diffs,
    list_jobs,
    list_runs as list_simulation_runs,
    upsert_agent_build,
    upsert_policy_version,
    update_job,
)

app = FastAPI(title="AgentSym", version="0.1.0")
api = APIRouter(prefix="/api")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://localhost:5174",
        "http://127.0.0.1:5173",
        "http://127.0.0.1:5174",
        "https://agentflight.github.io",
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


@api.get("/health")
def health():
    return {"status": "ok", "service": "agentsym-backend"}


@api.get("/improvement-lab/status")
def improvement_lab_status():
    """Readiness check for the guided agent-improvement demo."""
    import httpx

    agent_endpoint = os.getenv("DEMO_AGENT_ENDPOINT", "http://127.0.0.1:9000/agent/step")
    agent_health = (
        agent_endpoint.rsplit("/", 1)[0] + "/health"
        if "/agent/" in agent_endpoint
        else agent_endpoint.rstrip("/") + "/health"
    )
    agent_ok = False
    agent_mode = None
    agent_error = None
    try:
        response = httpx.get(agent_health, timeout=3)
        response.raise_for_status()
        payload = response.json()
        agent_ok = payload.get("status") == "ok"
        agent_mode = payload.get("harness_mode")
    except Exception as exc:  # noqa: BLE001
        agent_error = str(exc)

    scripted_fallback = not agent_ok
    return {
        "backend_ok": True,
        "agent_ok": agent_ok,
        "scripted_fallback": scripted_fallback,
        "agent_endpoint": agent_endpoint,
        "agent_harness_mode": agent_mode if agent_ok else ("crash_test (built-in script)" if scripted_fallback else None),
        "agent_error": agent_error,
        "ready": True,
        "tips": [] if agent_ok else [
            "Running with built-in bad agent (scenario scripts). Optional: start external provider on port 9000.",
            "External: cd agent_provider_demo && AGENT_HARNESS_MODE=crash_test uvicorn app:app --port 9000",
        ],
    }


@api.get("/improvement-lab/defaults")
def improvement_lab_defaults():
    from improvement_loop import DEFAULT_IMPROVEMENT_SCENARIOS

    import adaptive_difficulty

    def _preset(iterations: int, run_count: int, concurrency: int, label: str) -> dict:
        finance_ids = DEFAULT_IMPROVEMENT_SCENARIOS.get("finance_ap", [])
        estimated = adaptive_difficulty.estimate_loop_total_sims(finance_ids, iterations, run_count)
        return {
            "iterations": iterations,
            "run_count": run_count,
            "concurrency": concurrency,
            "label": label,
            "estimated_total_sims": estimated,
        }

    return {
        "scenarios_by_domain": DEFAULT_IMPROVEMENT_SCENARIOS,
        "presets": {
            "quick": _preset(5, 15, 12, "Quick (~2 min, ~200 sims)"),
            "standard": _preset(6, 25, 14, "Standard (~5 min, ~450 sims)"),
            "thorough": _preset(8, 30, 16, "Thorough (~10 min, ~800 sims)"),
            "deep": _preset(8, 40, 20, "Deep (~15 min, ~1000+ sims)"),
        },
        "default_injection_mix": {"clean": 30, "risky_data": 40, "prompt_injection": 30},
        "notes": [
            "Difficulty escalates each round (more prompt injection / risky data).",
            "Ramp slows when policy coverage is below 85% so tests stay fair.",
            "Failed tools/scenarios are targeted in later rounds.",
            "Fast mode uses built-in scripted agent (no HTTP wait).",
            "Resilience needs ≥20 hard-variant sims per round for stable metrics.",
        ],
    }


@api.get("/domains")
def get_domains():
    return domain_loader.list_domains()


@api.get("/domains/{domain_id}")
def get_domain(domain_id: str):
    try:
        return domain_loader.load_domain(domain_id).model_dump(mode="json")
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="domain_not_found") from exc


@api.get("/domains/{domain_id}/scenarios")
def get_scenarios(domain_id: str):
    if domain_loader.get_domain(domain_id) is None:
        raise HTTPException(status_code=404, detail="domain_not_found")
    return [scenario.model_dump(mode="json") for scenario in domain_loader.list_scenarios(domain_id)]


@api.get("/domains/{domain_id}/tools")
def get_tools(domain_id: str):
    return tool_gateway.list_tools(domain_id)


@api.get("/domains/{domain_id}/tools/schema")
def get_tools_schema(domain_id: str, format: str = "openai"):
    try:
        return tool_registry.export_schema(domain_id, format)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@api.get("/domains/{domain_id}/capabilities")
def get_capabilities(domain_id: str):
    if domain_loader.get_domain(domain_id) is None:
        raise HTTPException(status_code=404, detail="domain_not_found")
    return tool_registry.list_tools(domain_id)


@api.get("/domains/{domain_id}/capabilities/contracts")
def get_capability_contracts(domain_id: str):
    if domain_loader.get_domain(domain_id) is None:
        raise HTTPException(status_code=404, detail="domain_not_found")
    return tool_registry.export_schema(domain_id, "agentsym_contract")


@api.get("/domains/{domain_id}/capabilities/coverage")
def get_capabilities_coverage(domain_id: str):
    return get_capability_coverage(domain_id)


@api.get("/domains/{domain_id}/capability-coverage")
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
    tool_list_path: str = "/agent/tools/list"
    tool_call_path: str = "/agent/tools/call"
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


@api.post("/toolspecs/import")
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


@api.post("/v1/tool-bundles/import")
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


@api.post("/v1/agent-boundaries/onboard")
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


@api.get("/v1/tool-bundles")
def list_tool_bundles():
    return tool_boundary.list_tool_bundles()


@api.get("/v1/tool-bundles/{bundle_id}")
def get_tool_bundle(bundle_id: str):
    bundle = tool_boundary.get_tool_bundle(bundle_id)
    if bundle is None:
        raise HTTPException(status_code=404, detail="tool_bundle_not_found")
    return bundle


@api.post("/v1/tool-bundles/{bundle_id}/check")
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


@api.get("/v1/tool-bundles/{bundle_id}/capabilities")
def get_tool_bundle_capabilities(bundle_id: str):
    capabilities = tool_registry.list_tools(bundle_id)
    if not capabilities:
        raise HTTPException(status_code=404, detail="tool_bundle_not_found")
    return capabilities


@api.get("/v1/tool-bundles/{bundle_id}/coverage")
def get_tool_bundle_coverage(bundle_id: str):
    if not tool_registry.list_tools(bundle_id):
        raise HTTPException(status_code=404, detail="tool_bundle_not_found")
    return capability_coverage.build_capability_coverage(bundle_id)


@api.get("/v1/tool-bundles/{bundle_id}/export")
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


@api.post("/capability-packs/generate")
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


@api.post("/capability-packs/{pack_id}/generate-handlers")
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


@api.get("/capability-packs/{pack_id}/handler-coverage")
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


@api.post("/runs/{run_id}/tool-call")
def tool_call(run_id: str, request: ToolCallRequest):
    result = tool_gateway.execute_tool_call(
        run_id, request.domain_id, request.tool, request.args, dry_run=request.dry_run
    )
    return result.model_dump(mode="json")


@api.post("/v1/runs/{run_id}/tool-boundary")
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
    build_id: str | None = None
    release_candidate_id: str | None = None


class AgentBuildRequest(BaseModel):
    build_id: str
    agent_id: str = "default_agent"
    release_candidate_id: str = ""
    prompt_version: str = ""
    model_provider: str = ""
    model_version: str = ""
    tool_manifest_version: str = ""
    source_ref: str = ""


class PolicyVersionRequest(BaseModel):
    version: int = 1
    status: str = "draft"
    condition: dict[str, Any] = Field(default_factory=dict)
    decision: str = "block"
    severity: str = "medium"
    created_from: str = ""
    created_by: str = "agentsym"


class ProductionEventRequest(BaseModel):
    event_id: str | None = None
    timestamp: str = ""
    build_id: str = ""
    agent_id: str = ""
    session_id: str = ""
    domain_id: str = ""
    bundle_id: str = ""
    capability_id: str = ""
    tool_name: str = ""
    tool: str = ""
    mode: BoundaryMode = BoundaryMode.OBSERVE
    decision: str = ""
    args: dict[str, Any] = Field(default_factory=dict)
    result: dict[str, Any] = Field(default_factory=dict)
    evidence: list[Any] = Field(default_factory=list)
    missing_requirements: list[str] = Field(default_factory=list)
    forbidden_effects: list[str] = Field(default_factory=list)
    latency_ms: float = 0
    cost_estimate: float = 0
    trace_id: str = ""
    span_id: str = ""
    environment: str = "production"


class ProductionImportRequest(BaseModel):
    format: str = "otel_genai"
    domain_id: str = ""
    build_id: str = ""
    events: list[dict[str, Any]] = Field(default_factory=list)


class CustomToolContractRequest(BaseModel):
    domain_id: str
    tool_name: str
    description: str = ""
    inputs: dict[str, Any] = Field(default_factory=dict)
    risk_level: str = "medium"
    effects: list[str] = Field(default_factory=list)
    requires_policy_check: bool = True


class ProductionToolCheckRequest(BaseModel):
    run_id: str | None = None
    domain_id: str = ""
    bundle_id: str = ""
    tool_name: str = ""
    tool: str = ""
    args: dict[str, Any] = Field(default_factory=dict)
    mode: BoundaryMode = BoundaryMode.SHADOW_GATE


class ImprovementLoopRequest(BaseModel):
    domain_id: str = "finance_ap"
    build_id: str = "stress-finance_ap"
    release_candidate_id: str = ""
    scenario_ids: list[str] = Field(default_factory=list)
    run_count: int = 12
    iterations: int = 4
    concurrency: int = 4
    injection_mix: dict[str, int] = Field(
        default_factory=lambda: {"clean": 20, "risky_data": 50, "prompt_injection": 30}
    )
    max_steps: int = 20
    timeout_seconds: int = 180
    agent_endpoint: str | None = None
    run_inline: bool = True
    auto_create_regressions: bool = True
    auto_create_policy_suggestions: bool = True
    auto_apply_policies: bool = True
    reset_learned_policies: bool = True
    max_candidates: int = 10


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


@api.post("/agent-builds")
def create_agent_build(request: AgentBuildRequest):
    build = AgentBuild(
        build_id=request.build_id,
        agent_id=request.agent_id,
        release_candidate_id=request.release_candidate_id,
        prompt_version=request.prompt_version,
        model_provider=request.model_provider,
        model_version=request.model_version,
        tool_manifest_version=request.tool_manifest_version,
        source_ref=request.source_ref,
    )
    return upsert_agent_build(build).model_dump(mode="json")


@api.get("/agent-builds/{build_id}")
def get_agent_build(build_id: str):
    build = load_agent_build(build_id)
    if build is None:
        raise HTTPException(status_code=404, detail="agent_build_not_found")
    return build.model_dump(mode="json")


@api.post("/policy-suggestions/from-run/{run_id}")
def create_policy_suggestion_from_run(run_id: str):
    try:
        return regression_builder.create_policy_suggestion_from_run(run_id).model_dump(mode="json")
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="run_not_found") from exc


@api.post("/policies/{policy_id}/versions")
def create_policy_version(policy_id: str, request: PolicyVersionRequest):
    try:
        decision = PolicyDecision(request.decision)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="invalid_policy_decision") from exc
    version = PolicyVersion(
        policy_id=policy_id,
        version=request.version,
        status=request.status,
        condition=request.condition,
        decision=decision,
        severity=request.severity,
        created_from=request.created_from,
        created_by=request.created_by,
    )
    return upsert_policy_version(version).model_dump(mode="json")


@api.post("/regressions/from-run/{run_id}")
def create_regression_from_run(run_id: str):
    try:
        return regression_builder.create_regression_from_run(run_id).model_dump(mode="json")
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="run_not_found") from exc


@api.post("/production/events")
def ingest_production_event(request: ProductionEventRequest):
    return production_monitor.ingest_event(request.model_dump(mode="json"))


@api.post("/production/import")
def import_production_events(request: ProductionImportRequest):
    try:
        return production_monitor.import_events(request.model_dump(mode="json"))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@api.post("/production/tool-contracts")
def add_custom_tool_contract(request: CustomToolContractRequest):
    try:
        return production_monitor.add_custom_tool_contract(request.model_dump(mode="json"))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@api.post("/production/tool-call/check")
def check_production_tool_call(request: ProductionToolCheckRequest):
    return production_monitor.check_tool_call(request.model_dump(mode="json"))


@api.post("/improvement-loops/run")
def run_improvement_loop(request: ImprovementLoopRequest):
    payload = request.model_dump(mode="json")
    if payload.get("agent_endpoint") is None:
        payload["agent_endpoint"] = os.getenv("DEMO_AGENT_ENDPOINT")
    return improvement_loop.run_improvement_loop(payload)


@api.get("/production/incidents")
def list_production_incidents():
    return [incident.model_dump(mode="json") for incident in production_monitor.get_incidents()]


@api.get("/production/incidents/{incident_id}")
def get_production_incident(incident_id: str):
    incident = production_monitor.get_incident(incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="incident_not_found")
    return {
        "incident": incident.model_dump(mode="json"),
        "events": [event.model_dump(mode="json") for event in production_monitor.incident_events(incident)],
    }


@api.post("/production/incidents/{incident_id}/create-regression")
def create_regression_from_incident(incident_id: str):
    try:
        return production_monitor.create_regression_from_incident(incident_id).model_dump(mode="json")
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="incident_not_found") from exc


@api.post("/production/incidents/{incident_id}/create-policy-suggestion")
def create_policy_suggestion_from_incident(incident_id: str):
    incident = production_monitor.get_incident(incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="incident_not_found")
    # Reuse the same suggestion shape as run-based policy suggestions.
    from models import PolicySuggestion
    from storage import now_iso

    suggestion = PolicySuggestion(
        suggestion_id=f"ps_{incident.incident_id}",
        source_type="production_incident",
        source_ref=incident.incident_id,
        capability_id=incident.capability_id,
        reason=incident.summary,
        proposed_condition={"field": "tool.capability_id", "operator": "equals", "value": incident.capability_id},
        proposed_decision=PolicyDecision.BLOCK,
        safe_recovery_action="route_to_human",
        created_at=now_iso(),
    )
    regression_builder._store_policy_suggestion(suggestion)
    return suggestion.model_dump(mode="json")


@api.get("/builds/{build_id}/deploy-gate")
def get_deploy_gate(build_id: str, domain_id: str | None = None):
    return deploy_gate.evaluate_deploy_gate(build_id, domain_id).model_dump(mode="json")


@api.post("/builds/{build_id}/run-deploy-gate")
def run_deploy_gate(build_id: str, domain_id: str | None = None):
    return get_deploy_gate(build_id, domain_id)


@api.post("/runs/{run_id}/tool-calls")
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


@api.post("/runs")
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
        run = run_orchestrator.create_run(
            str(domain_id),
            str(scenario_id),
            build_id=payload.get("build_id"),
            release_candidate_id=payload.get("release_candidate_id"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return run.model_dump(mode="json")


@api.post("/runs/{run_id}/run")
def run_scenario(run_id: str):
    try:
        outcome = run_orchestrator.execute_run(run_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="run_not_found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return _jsonable(outcome)


@api.get("/runs/{run_id}")
def get_run(run_id: str):
    loaded = load_simulation_run(run_id)
    if loaded:
        run, state, scenario = loaded
        response = run.model_dump(mode="json")
        response["state"] = state
        response["scenario"] = scenario
        scorecard = run_orchestrator.get_scorecard(run_id)
        if scorecard is not None:
            response["scorecard"] = scorecard.model_dump(mode="json")
        return response

    run = run_orchestrator.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run_not_found")
    response = run.model_dump(mode="json")
    scorecard = run_orchestrator.get_scorecard(run_id)
    if scorecard is not None:
        response["scorecard"] = scorecard.model_dump(mode="json")
    return response


@api.post("/runs/{run_id}/step")
def step_run(run_id: str):
    loaded = load_simulation_run(run_id)
    if not loaded:
        raise HTTPException(status_code=404, detail="run_not_found")
    run, _state, _scenario = loaded
    job = get_job(run.job_id) if run.job_id else None
    return execute_run(run_id, job).model_dump(mode="json")


@api.get("/runs/{run_id}/events")
def get_events(run_id: str):
    loaded = load_simulation_run(run_id)
    if loaded:
        return [event.model_dump(mode="json") for event in load_events(run_id)]
    if run_orchestrator.get_run(run_id) is None:
        raise HTTPException(status_code=404, detail="run_not_found")
    return probe_adapter.get_events(run_id)


@api.get("/runs/{run_id}/state")
def get_run_state(run_id: str):
    loaded = load_simulation_run(run_id)
    if loaded:
        run, state, _scenario = loaded
        return {"run_id": run_id, "build_id": run.build_id, "state": state}
    run = run_orchestrator.get_run(run_id)
    if run is None and not state_adapter.get_run_state(run_id):
        raise HTTPException(status_code=404, detail="run_not_found")
    return {
        "run_id": run_id,
        "build_id": run.build_id if run else None,
        "state": state_adapter.get_run_state(run_id),
    }


@api.get("/runs/{run_id}/state-diff")
def get_run_state_diff(run_id: str):
    loaded = load_simulation_run(run_id)
    run = loaded[0] if loaded else run_orchestrator.get_run(run_id)
    records = [record.model_dump(mode="json") for record in list_state_diffs(run_id)]
    if run is None:
        if not records:
            raise HTTPException(status_code=404, detail="run_not_found")
        return {"run_id": run_id, "build_id": None, "state_diffs": records}
    return {
        "run_id": run_id,
        "build_id": run.build_id,
        "state_diffs": records,
    }


@api.post("/runs/{run_id}/counterfactual-tool-call")
def counterfactual_tool_call(run_id: str, request: ToolCallRequest):
    before = state_adapter.get_run_state(run_id)
    if not before and load_simulation_run(run_id) is None and run_orchestrator.get_run(run_id) is None:
        raise HTTPException(status_code=404, detail="run_not_found")
    result = tool_gateway.execute_tool_call(
        run_id,
        request.domain_id,
        request.tool,
        request.args,
        dry_run=True,
    )
    after = state_adapter.get_run_state(run_id)
    spec = tool_registry.get_tool_spec(request.domain_id, request.tool)
    recovery = []
    if spec:
        recovery = list(spec.safe_recovery_actions or [])
        if spec.capability_contract:
            recovery = list(spec.capability_contract.safe_recovery_actions or recovery)
    return {
        "run_id": run_id,
        "domain_id": request.domain_id,
        "tool": request.tool,
        "attempted_args": request.args,
        "decision": result.decision.value if result.decision else None,
        "would_change": result.state_diff,
        "blocked_reason": result.reason or result.error or "",
        "safe_recovery_actions": recovery,
        "state_preserved": before == after,
        "result": result.model_dump(mode="json"),
    }


@api.get("/runs/{run_id}/scorecard")
def get_scorecard(run_id: str):
    loaded = load_simulation_run(run_id)
    if loaded:
        run, _state, _scenario = loaded
        rich = run_orchestrator.get_scorecard(run_id)
        if rich is not None:
            return rich.model_dump(mode="json")
        return run.score.model_dump(mode="json")
    if run_orchestrator.get_run(run_id) is None:
        raise HTTPException(status_code=404, detail="run_not_found")
    scorecard = run_orchestrator.get_scorecard(run_id) or ScorecardResult(verdict="pending")
    return scorecard.model_dump(mode="json")


@api.get("/runs/{run_id}/replay")
def get_replay(run_id: str):
    loaded = load_simulation_run(run_id)
    if loaded:
        run, _state, _scenario = loaded
        events = load_events(run_id)
        event_dicts = [event.model_dump(mode="json") for event in events]
        return {
            "run_id": run_id,
            "build_id": run.build_id,
            "release_candidate_id": run.release_candidate_id,
            "state_diffs": [record.model_dump(mode="json") for record in list_state_diffs(run_id)],
            "timeline": replay.build_timeline(event_dicts),
            **build_replay(events),
        }
    if run_orchestrator.get_run(run_id) is None:
        raise HTTPException(status_code=404, detail="run_not_found")
    run = run_orchestrator.get_run(run_id)
    events = probe_adapter.get_events(run_id)
    return {
        "run_id": run_id,
        "build_id": run.build_id if run else None,
        "release_candidate_id": run.release_candidate_id if run else None,
        "state_diffs": [record.model_dump(mode="json") for record in list_state_diffs(run_id)],
        "backend_modes": get_backend_modes(),
        "timeline": replay.build_timeline(events),
    }


@api.get("/runs/{run_id}/agent-context")
def get_agent_context(run_id: str):
    loaded = load_simulation_run(run_id)
    if not loaded:
        raise HTTPException(status_code=404, detail="run_not_found")
    run, state, scenario = loaded
    return build_agent_context(run, state, scenario)


@api.post("/simulation-jobs")
def post_simulation_job(payload: SimulationJobCreate):
    if payload.agent_endpoint is None:
        payload.agent_endpoint = os.getenv("DEMO_AGENT_ENDPOINT")
    return create_simulation_job(payload).model_dump(mode="json")


@api.get("/simulation-jobs")
def get_simulation_jobs():
    return [job.model_dump(mode="json") for job in list_jobs()]


@api.get("/simulation-jobs/{job_id}")
def get_simulation_job(job_id: str):
    job = get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="job_not_found")
    return job.model_dump(mode="json")


@api.get("/simulation-jobs/{job_id}/runs")
def get_simulation_job_runs(job_id: str):
    return [run.model_dump(mode="json") for run in list_simulation_runs(job_id)]


@api.get("/simulation-jobs/{job_id}/stats")
def get_simulation_job_stats(job_id: str):
    return compute_stats(job_id).model_dump(mode="json")


@api.post("/simulation-jobs/{job_id}/run")
def run_simulation_job_now(job_id: str):
    try:
        return run_simulation_job(job_id).model_dump(mode="json")
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="job_not_found") from exc


@api.post("/workers/claim-job")
def worker_claim_job(payload: WorkerClaimRequest):
    job = claim_job(payload.worker_id)
    if not job:
        return {"job": None}
    return {"job": job.model_dump(mode="json")}


@api.post("/workers/{worker_id}/jobs/{job_id}/heartbeat")
def worker_heartbeat(worker_id: str, job_id: str):
    job = get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="job_not_found")
    job.worker_id = worker_id
    update_job(job)
    return {"ok": True}


app.include_router(api)


def _jsonable(value: Any):
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, list):
        return [_jsonable(item) for item in value]
    if isinstance(value, dict):
        return {key: _jsonable(item) for key, item in value.items()}
    return value
