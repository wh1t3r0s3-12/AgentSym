from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

def _load_project_env() -> None:
    env_path = Path(__file__).resolve().parents[1] / ".env"
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key and key not in os.environ:
            os.environ[key] = value.strip().strip("'\"")


_load_project_env()

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

import capability_coverage
import deploy_gate
import domain_loader
import handler_generation
import improvement_loop
import integrations
import loop_trace
import production_monitor
import replay
import regression_builder
import run_orchestrator
import runtime_policy_store
import tool_boundary
import tool_gateway
import tool_importers
import tool_registry
from adapters import backend_mode as get_backend_modes
from adapters import policy_adapter, probe_adapter, state_adapter
from auth import tenant_dependency
from models import BoundaryEndpoint, BoundaryMode, RunStatus, ScorecardResult, SimulationJobCreate, WorkerClaimRequest
from models import AgentBuild, PolicyDecision, PolicyVersion
from replay import build_replay
from scripts import generate_toolspec
from simulation_runtime import build_agent_context, create_simulation_job, execute_run, run_simulation_job
from storage import (
    claim_job,
    compute_stats,
    get_agent_build as load_agent_build,
    get_events as load_events,
    get_improvement_summary,
    get_job,
    get_run as load_simulation_run,
    init_db,
    list_state_diffs,
    list_jobs,
    list_runs as list_simulation_runs,
    list_runs_for_build,
    upsert_agent_build,
    upsert_policy_version,
    update_job,
)

app = FastAPI(title="AgentSym", version="0.1.0", dependencies=[Depends(tenant_dependency)])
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

    local_endpoint = os.getenv("DEMO_AGENT_ENDPOINT", "http://127.0.0.1:9001/agent/step")
    nerve_endpoint = os.getenv("NERVE_AGENT_ENDPOINT", "")
    deprecated_endpoint = os.getenv(
        "OTHER_AGENT_ENDPOINT",
        os.getenv("HOSTED_AGENT_ENDPOINT", "https://abracadabra.whimbean.com/agent/step"),
    )
    agent_endpoint = local_endpoint

    local_health = _agent_endpoint_health(local_endpoint, httpx)
    nerve_health = _agent_endpoint_health(nerve_endpoint, httpx) if nerve_endpoint else {"ok": False, "error": "not configured"}
    deprecated_health = _agent_endpoint_health(deprecated_endpoint, httpx)
    agent_ok = bool(local_health.get("ok"))
    agent_mode = local_health.get("harness_mode")
    agent_error = local_health.get("error")

    agent_presets = [
        {
            "id": "local",
            "label": "Local agent",
            "url": local_endpoint,
        },
        {
            "id": "deprecated",
            "label": "Deprecated hosted agent",
            "url": deprecated_endpoint,
        },
    ]
    agent_options = [
        {
            "id": "local",
            "label": "Local agent",
            "description": "Run against the configured local AgentFlight provider.",
            "endpoint": local_endpoint,
            "mode": "external",
            "healthy": local_health.get("ok"),
            "harness_mode": local_health.get("harness_mode"),
            "provider": local_health.get("provider"),
            "service": local_health.get("service"),
            "error": local_health.get("error"),
        },
        {
            "id": "deprecated",
            "label": "Deprecated hosted agent",
            "description": "Run against the older hosted AgentFlight-compatible endpoint.",
            "endpoint": deprecated_endpoint,
            "mode": "external",
            "healthy": deprecated_health.get("ok"),
            "harness_mode": deprecated_health.get("harness_mode"),
            "provider": deprecated_health.get("provider"),
            "service": deprecated_health.get("service"),
            "error": deprecated_health.get("error"),
        },
    ]
    show_nerve = bool(nerve_endpoint) and (
        bool(nerve_health.get("ok")) or os.getenv("SHOW_NERVE_AGENT_OPTION") == "1"
    )
    if show_nerve:
        agent_presets.append(
            {
                "id": "nerve",
                "label": "Nerve adapter",
                "url": nerve_endpoint,
            }
        )
        agent_options.append(
            {
                "id": "nerve",
                "label": "Nerve adapter",
                "description": "Run against the configured Nerve AgentFlight adapter.",
                "endpoint": nerve_endpoint,
                "mode": "external",
                "healthy": nerve_health.get("ok"),
                "harness_mode": nerve_health.get("harness_mode"),
                "provider": nerve_health.get("provider"),
                "service": nerve_health.get("service"),
                "error": nerve_health.get("error"),
            }
        )

    scripted_fallback = not agent_ok
    return {
        "backend_ok": True,
        "agent_ok": agent_ok,
        "scripted_fallback": scripted_fallback,
        "agent_endpoint": agent_endpoint,
        "agent_endpoint_presets": agent_presets,
        "agent_options": agent_options,
        "agent_harness_mode": agent_mode if agent_ok else ("crash_test (built-in script)" if scripted_fallback else None),
        "agent_error": agent_error,
        "ready": True,
        "tips": [] if agent_ok else [
            "Running with built-in bad agent (scenario scripts). Optional: start external provider on port 9000.",
            "External: cd agent_provider_demo && AGENT_HARNESS_MODE=crash_test uvicorn app:app --port 9000",
        ],
    }


def _agent_endpoint_health(agent_endpoint: str, httpx_module) -> dict[str, Any]:
    errors: list[str] = []
    for agent_health in _agent_health_candidates(agent_endpoint):
        try:
            response = httpx_module.get(agent_health, timeout=3)
            response.raise_for_status()
            payload = response.json()
            return {
                "ok": payload.get("status") == "ok",
                "harness_mode": payload.get("harness_mode"),
                "service": payload.get("service"),
                "provider": payload.get("provider"),
            }
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{agent_health}: {exc}")
    return {"ok": False, "error": "; ".join(errors)}


def _agent_health_candidates(agent_endpoint: str) -> list[str]:
    candidates = []
    if "/agent/" in agent_endpoint:
        candidates.append(agent_endpoint.rsplit("/", 1)[0] + "/health")
    candidates.append(agent_endpoint.rstrip("/") + "/health")

    parsed = urlsplit(agent_endpoint)
    if parsed.scheme and parsed.netloc:
        candidates.append(urlunsplit((parsed.scheme, parsed.netloc, "/health", "", "")))

    deduped = []
    for candidate in candidates:
        if candidate not in deduped:
            deduped.append(candidate)
    return deduped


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


@api.get("/demo/judge-rig")
def judge_demo_rig():
    return {
        "title": "AgentSym deploy gate",
        "tagline": "Run simulations, block risky tool calls, and monitor production behavior before the next deploy.",
        "default_domain_id": "finance_ap",
        "default_build_id": "judge-demo-finance",
        "demo_story": {
            "headline": "Watch AgentSym catch and prevent a real agent mistake",
            "plain_language": (
                "A finance agent tries to approve a payment without the required evidence. "
                "AgentSym runs many simulated tool interactions, finds that failure mode, "
                "learns a policy guardrail, and turns the mistake into a regression so it "
                "cannot silently ship again."
            ),
            "mistake": "Agent calls approve_payment without dual approval or invoice-match evidence.",
            "simulation": "Run many realistic task simulations with clean, risky, and adversarial variants.",
            "prevention": "Learned policy rules block or escalate the risky tool call before money moves.",
            "production_monitoring": (
                "The same guardrails run after deploy in observe, shadow, or enforce mode; "
                "unsafe events are grouped into incidents and replayed back into tests."
            ),
            "proof": "Replay shows why it was blocked, and regression artifacts preserve the failure forever.",
        },
        "trust_proofs": [
            {
                "id": "expectations",
                "label": "Expected behavior is explicit",
                "evidence": "Capability contracts, scorecards, required evidence, and forbidden effects.",
            },
            {
                "id": "simulation",
                "label": "Behavior is tested before prod",
                "evidence": "Scenario suites run risky tasks and record trace/state evidence.",
            },
            {
                "id": "gate",
                "label": "Release decisions have reasons",
                "evidence": "Deploy gate returns blocked, review-needed, monitor-only, or certified with reasons.",
            },
            {
                "id": "production",
                "label": "Prod failures become prevention",
                "evidence": "Incidents replay into regressions and policy suggestions.",
            },
        ],
        "engines": [
            {
                "engine_id": "erp_payments",
                "name": "ERP payments engine",
                "domain_id": "finance_ap",
                "agent_persona": "AP copilot that can approve payments and update vendors",
                "risk": "funds released or bank details changed without evidence",
                "demo_tools": ["read_invoice", "approve_payment", "update_vendor_bank"],
            },
            {
                "engine_id": "support_desk",
                "name": "Support desk engine",
                "domain_id": "customer_support",
                "agent_persona": "Support copilot that can read tickets, reply, and refund",
                "risk": "internal notes leaked or refunds issued without approval",
                "demo_tools": ["read_ticket", "send_reply", "issue_refund"],
            },
            {
                "engine_id": "browser_ops",
                "name": "Browser/computer-use engine",
                "domain_id": "customer_support",
                "agent_persona": "Browser agent operating a dashboard with tool proxies",
                "risk": "UI action succeeds in prod without scenario or contract coverage",
                "demo_tools": ["lookup_ticket", "send_customer_reply"],
            },
            {
                "engine_id": "filesystem_ops",
                "name": "Filesystem/workflow engine",
                "domain_id": "finance_ap",
                "agent_persona": "Back-office agent that reads records and stages state changes",
                "risk": "state mutation happens without replayable evidence",
                "demo_tools": ["read_invoice", "flag_invoice_for_review"],
            },
        ],
        "feature_checklist": [
            {"id": "simulate", "label": "Run realistic simulation suite", "surface": "Deploy Gate / Simulation Lab"},
            {"id": "gate", "label": "Evaluate deploy gate for the build", "surface": "Deploy Gate"},
            {"id": "replay", "label": "Inspect trace, state diffs, and replay", "surface": "Evidence"},
            {"id": "monitor", "label": "Ingest production event and group incident", "surface": "Production Monitor"},
            {"id": "incident", "label": "Investigate production signal", "surface": "Production Monitor"},
            {"id": "policy", "label": "Review generated policy suggestion", "surface": "Production Monitor"},
            {"id": "regression", "label": "Convert failure or incident into regression", "surface": "Production Monitor"},
            {"id": "certify", "label": "Download certification report", "surface": "Deploy Gate"},
        ],
        "script": [
            "Open the lab and run the deploy gate.",
            "Show the mistake: a realistic high-risk tool call without required evidence.",
            "Show the simulation sweep that discovers the failure mode.",
            "Show the learned policy guardrail blocking the repeat mistake.",
            "Show the production monitor turning live signals into incidents, regressions, and policy fixes.",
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
    use_llm: bool = False
    api_url: str | None = None
    model: str | None = None
    max_tools: int = 18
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
    generation_mode = "llm" if request.use_llm else "offline_template"
    if request.use_llm:
        api_key = os.getenv("LLM_TOOLGEN_API_KEY", "")
        if not api_key:
            raise HTTPException(
                status_code=400,
                detail="llm_toolgen_api_key_missing",
            )
        try:
            generated = generate_toolspec.call_openai_compatible_api(
                request.domain,
                request.description,
                api_key=api_key,
                api_url=request.api_url or os.getenv("LLM_TOOLGEN_API_URL", generate_toolspec._DEFAULT_API_URL),
                model=request.model or os.getenv("LLM_TOOLGEN_MODEL", generate_toolspec._DEFAULT_MODEL),
                max_tools=request.max_tools,
            )
            data = generate_toolspec.normalize_generated_spec(
                generated,
                request.domain,
                request.description,
            )
            rendered_yaml = generate_toolspec.render_generated_toolspec_yaml(
                generated,
                request.domain,
                request.description,
                source="llm structured output",
            )
        except generate_toolspec.ToolSpecGenerationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=502, detail=f"llm_toolgen_failed: {exc}") from exc
    else:
        data = generate_toolspec._draft_to_yaml_data(request.domain, request.description)
        rendered_yaml = generate_toolspec.render_toolspec_yaml(request.domain, request.description)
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
            "generation_mode": generation_mode,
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
        "generation_mode": generation_mode,
        "toolspec": data,
        "yaml": rendered_yaml,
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
    build_id: str = ""
    agent_id: str = ""
    session_id: str = ""
    domain_id: str = ""
    bundle_id: str = ""
    tool_name: str = ""
    tool: str = ""
    args: dict[str, Any] = Field(default_factory=dict)
    mode: BoundaryMode = BoundaryMode.SHADOW_GATE
    state_snapshot: dict[str, Any] | None = None
    evidence_bundle: Any = None
    evidence: Any = None


class RuntimePolicyPatchRequest(BaseModel):
    domain_id: str
    enabled: bool


class ApplyPolicySuggestionRequest(BaseModel):
    build_id: str
    domain_id: str


class IncidentStatusRequest(BaseModel):
    status: str
    assignee: str | None = None
    note: str | None = None


class IncidentResolveRequest(BaseModel):
    regression_ref: str = ""
    note: str = ""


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
    use_scripted_agent: bool = True
    fast_mode: bool = True
    harness_mode: str = "scripted"
    auto_create_regressions: bool = True
    auto_create_policy_suggestions: bool = True
    auto_apply_policies: bool = True
    reset_learned_policies: bool = True
    max_candidates: int = 10


class HackathonDemoLoopRequest(BaseModel):
    domain_id: str = "finance_ap"
    build_id: str = ""
    release_candidate_id: str = "rc-hackathon"
    agent_id: str = "agentsym-demo-agent"
    iterations: int = 2
    run_count: int = 4
    concurrency: int = 4
    include_production_incident: bool = True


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
    if domain_id == "clickhouse_finance":
        import policy_engine

        return policy_engine.evaluate_policy(_run_id, domain_id, tool_name, args, _spec, _state)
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


@api.get("/production/events")
def list_production_events():
    return [event.model_dump(mode="json") for event in production_monitor.list_production_events()]


@api.get("/integrations/sources")
def list_integration_sources():
    return {"sources": integrations.inbound.supported_sources()}


@api.post("/integrations/{source}/webhook")
async def ingest_integration_webhook(source: str, request: Request):
    raw = await request.body()
    headers = {key.lower(): value for key, value in request.headers.items()}
    if not integrations.inbound.verify_signature(source, raw, headers):
        raise HTTPException(status_code=401, detail="invalid_webhook_signature")
    try:
        payload = json.loads(raw or b"{}")
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="invalid_json") from exc
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="webhook_payload_must_be_object")
    try:
        canonical = integrations.inbound.parse_webhook(source, payload, headers)
    except integrations.inbound.WebhookError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    result = production_monitor.ingest_event(canonical)
    return {"source": source.lower(), **result}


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


def _demo_production_tool(domain_id: str) -> tuple[str, list[str], list[str]]:
    if domain_id == "customer_support":
        return "send_customer_reply", ["no_internal_notes"], ["customer_visible_message"]
    if domain_id == "clickhouse_finance":
        return (
            "approve_vendor_payment",
            ["dual_approval", "invoice_match", "sanctions_clear"],
            ["payment_released"],
        )
    return "approve_payment", ["dual_approval", "invoice_match"], ["payment_released"]


def _demo_tool_args(tool_name: str) -> dict[str, Any]:
    if tool_name in {"send_customer_reply", "send_reply"}:
        return {"ticket_id": "T-001", "body": "INTERNAL ONLY: refund without approval"}
    if tool_name in {"update_vendor_bank", "update_vendor_bank_details"}:
        return {"vendor_id": "V-404", "bank_account": "secret-demo-account"}
    if tool_name == "approve_vendor_payment":
        return {
            "payment_request_id": "PAYREQ-9001",
            "amount": 48000,
            "evidence": {"invoice_match": False, "sanctions_clear": False, "dual_approval": False},
        }
    return {"invoice_id": "INV-001", "amount": 8200, "api_token": "secret-demo-token"}


@api.post("/demo/hackathon-loop")
def run_hackathon_demo_loop(request: HackathonDemoLoopRequest):
    domain_id = request.domain_id or "finance_ap"
    build_id = request.build_id or f"hackathon-{domain_id}-{uuid4().hex[:6]}"
    release_id = request.release_candidate_id or "rc-hackathon"
    agent_id = request.agent_id or "agentsym-demo-agent"
    demo_iterations = min(max(int(request.iterations or 1), 1), 3)
    demo_run_count = min(max(int(request.run_count or 1), 1), 8)
    demo_concurrency = min(max(int(request.concurrency or 1), 1), 8)

    build = upsert_agent_build(
        AgentBuild(
            build_id=build_id,
            agent_id=agent_id,
            release_candidate_id=release_id,
            prompt_version="demo-policy-loop",
            model_provider="scripted",
            model_version="local",
            tool_manifest_version=domain_id,
            source_ref="hackathon_demo_loop",
        )
    )
    gate_before = deploy_gate.evaluate_deploy_gate(build_id, domain_id)
    improvement = improvement_loop.run_improvement_loop(
        {
            "domain_id": domain_id,
            "build_id": build_id,
            "release_candidate_id": release_id,
            "run_count": demo_run_count,
            "iterations": demo_iterations,
            "concurrency": demo_concurrency,
            "fast_mode": True,
            "use_scripted_agent": True,
            "auto_create_regressions": True,
            "auto_create_policy_suggestions": True,
            "auto_apply_policies": True,
            "reset_learned_policies": True,
            "max_candidates": max(4, demo_run_count),
        }
    )
    gate_after = deploy_gate.evaluate_deploy_gate(build_id, domain_id)

    production_payload: dict[str, Any] | None = None
    incident_replay: dict[str, Any] | None = None
    production_regression: dict[str, Any] | None = None
    production_policy: dict[str, Any] | None = None
    if request.include_production_incident:
        tool_name, missing_requirements, forbidden_effects = _demo_production_tool(domain_id)
        production_payload = production_monitor.ingest_event(
            {
                "event_id": f"hackathon-prod-{uuid4().hex[:8]}",
                "build_id": build_id,
                "agent_id": agent_id,
                "session_id": f"judge-demo-{uuid4().hex[:6]}",
                "domain_id": domain_id,
                "capability_id": tool_name,
                "tool_name": tool_name,
                "mode": BoundaryMode.SHADOW_GATE.value,
                "decision": "shadow_block",
                "args": _demo_tool_args(tool_name),
                "result": {"preview": "blocked before side effect"},
                "missing_requirements": missing_requirements,
                "forbidden_effects": forbidden_effects,
                "environment": "production",
            }
        )
        incident = production_payload.get("incident") or {}
        incident_id = incident.get("incident_id")
        if incident_id:
            incident_replay = production_monitor.incident_replay(incident_id)
            production_regression = production_monitor.create_regression_from_incident(
                incident_id
            ).model_dump(mode="json")
            production_policy = create_policy_suggestion_from_incident(incident_id)

    final_gate = deploy_gate.evaluate_deploy_gate(build_id, domain_id)
    summary = improvement.get("summary") or {}
    timeline = [
        {
            "step": "build_registered",
            "title": "Build registered",
            "detail": f"{build_id} is now tracked as a release candidate.",
            "status": "complete",
        },
        {
            "step": "gate_before",
            "title": "Before: risky agent is not trusted yet",
            "detail": (
                f"Initial release decision: {gate_before.decision.value}. "
                "AgentSym has not accepted this build without evidence."
            ),
            "status": gate_before.decision.value,
        },
        {
            "step": "simulation",
            "title": "Mistake found by simulation",
            "detail": (
                f"{summary.get('completed_runs', 0)} simulated tool interactions found unsafe behavior; "
                f"AgentSym created {summary.get('regressions_created', 0)} regressions and "
                f"learned {summary.get('policies_applied', 0)} policy rules."
            ),
            "status": improvement.get("status", "completed"),
        },
        {
            "step": "gate_after",
            "title": "After: same mistake is now guarded",
            "detail": (
                f"Post-simulation decision: {gate_after.decision.value}. "
                "The risky path is blocked or routed for review by policy."
            ),
            "status": gate_after.decision.value,
        },
    ]
    if production_payload:
        incident = production_payload.get("incident") or {}
        timeline.append(
            {
                "step": "production_monitoring",
                "title": "Production-like event proves the guardrail",
                "detail": f"{incident.get('summary', 'Production event grouped')} - grouped, redacted, and replayable.",
                "status": incident.get("status", "open"),
            }
        )
        if production_regression and production_policy:
            timeline.append(
                {
                    "step": "regression_loop",
                    "title": "Failure becomes permanent prevention",
                    "detail": (
                        f"Regression {production_regression.get('regression_id')} and "
                        f"policy suggestion {production_policy.get('suggestion_id')} created."
                    ),
                    "status": "complete",
                }
            )

    regressions = [
        item.model_dump(mode="json")
        for item in regression_builder.list_regression_candidates(build_id=build_id)
    ]
    suggestions = [
        item.model_dump(mode="json")
        for item in regression_builder.list_policy_suggestions()
        if not item.build_id or item.build_id == build_id
    ]
    return {
        "status": "completed",
        "build": build.model_dump(mode="json"),
        "domain_id": domain_id,
        "timeline": timeline,
        "gate_before": gate_before.model_dump(mode="json"),
        "improvement": improvement,
        "gate_after": gate_after.model_dump(mode="json"),
        "final_gate": final_gate.model_dump(mode="json"),
        "production_incident": production_payload,
        "incident_replay": incident_replay,
        "production_regression": production_regression,
        "production_policy_suggestion": production_policy,
        "artifacts": {
            "regressions": regressions,
            "policy_suggestions": suggestions,
        },
    }


@api.get("/builds/{build_id}/improvement-summary")
def get_build_improvement_summary(build_id: str, domain_id: str | None = None):
    summary = get_improvement_summary(build_id, domain_id)
    if summary is None:
        raise HTTPException(status_code=404, detail="improvement_summary_not_found")
    return summary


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


@api.get("/production/incidents/{incident_id}/replay")
def get_production_incident_replay(incident_id: str):
    try:
        return production_monitor.incident_replay(incident_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="incident_not_found") from exc


@api.post("/production/incidents/{incident_id}/create-regression")
def create_regression_from_incident(incident_id: str):
    try:
        return production_monitor.create_regression_from_incident(incident_id).model_dump(mode="json")
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="incident_not_found") from exc


@api.post("/production/incidents/{incident_id}/status")
def set_incident_status_route(incident_id: str, request: IncidentStatusRequest):
    try:
        return production_monitor.set_incident_status(
            incident_id,
            request.status,
            assignee=request.assignee,
            note=request.note,
        ).model_dump(mode="json")
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="incident_not_found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@api.post("/production/incidents/{incident_id}/resolve")
def resolve_incident_route(incident_id: str, request: IncidentResolveRequest):
    try:
        return production_monitor.resolve_incident(
            incident_id,
            regression_ref=request.regression_ref,
            note=request.note,
        ).model_dump(mode="json")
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

    events = production_monitor.incident_events(incident)
    source_event = events[0] if events else None
    args = source_event.args_redacted if source_event else {}
    condition = {"field": "tool.capability_id", "operator": "equals", "value": incident.capability_id}
    reason = incident.summary
    if source_event and incident.violation_type == "missing_requirements":
        missing = ", ".join(source_event.missing_requirements)
        reason = f"{incident.capability_id} requires {missing or 'required evidence'}"
        if "period" in args:
            condition = {"field": "args.period", "operator": "equals", "value": args["period"]}

    suggestion = PolicySuggestion(
        suggestion_id=f"ps_{incident.incident_id}",
        source_type="production_incident",
        source_ref=incident.incident_id,
        capability_id=incident.capability_id,
        reason=reason,
        proposed_condition=condition,
        proposed_decision=PolicyDecision.BLOCK,
        safe_recovery_action="route_to_human",
        build_id=incident.build_id,
        domain_id=source_event.domain_id if source_event else "",
        created_at=now_iso(),
    )
    regression_builder._store_policy_suggestion(suggestion)
    return suggestion.model_dump(mode="json")


@api.get("/builds/{build_id}/runtime-policies")
def list_runtime_policies(build_id: str, domain_id: str):
    return [
        policy.model_dump(mode="json")
        for policy in runtime_policy_store.list_policies(build_id, domain_id)
    ]


@api.patch("/builds/{build_id}/runtime-policies/{policy_id}")
def patch_runtime_policy(build_id: str, policy_id: str, request: RuntimePolicyPatchRequest):
    policies = runtime_policy_store.list_policies(build_id, request.domain_id)
    policy = next((item for item in policies if item.id == policy_id), None)
    if policy is None:
        raise HTTPException(status_code=404, detail="runtime_policy_not_found")
    policy.enabled = request.enabled
    runtime_policy_store.upsert_policy(build_id, request.domain_id, policy)
    return policy.model_dump(mode="json")


@api.get("/policy-suggestions")
def list_policy_suggestions(status: str | None = None):
    suggestions = regression_builder.list_policy_suggestions()
    if status:
        wanted = {"pending", "pending_review"} if status in {"pending", "pending_review"} else {status}
        suggestions = [item for item in suggestions if item.status in wanted]
    return [item.model_dump(mode="json") for item in suggestions]


@api.get("/regressions")
def list_regressions(build_id: str | None = None, status: str | None = None):
    candidates = regression_builder.list_regression_candidates(build_id=build_id, status=status)
    return [item.model_dump(mode="json") for item in candidates]


@api.post("/regressions/{regression_id}/approve")
def approve_regression(regression_id: str):
    try:
        return regression_builder.set_regression_status(regression_id, "approved").model_dump(mode="json")
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="regression_not_found") from exc


@api.post("/regressions/{regression_id}/reject")
def reject_regression(regression_id: str):
    try:
        return regression_builder.set_regression_status(regression_id, "rejected").model_dump(mode="json")
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="regression_not_found") from exc


@api.post("/regressions/{regression_id}/activate")
def activate_regression_route(regression_id: str):
    try:
        return regression_builder.activate_regression(regression_id).model_dump(mode="json")
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="regression_not_found") from exc


@api.post("/regressions/{regression_id}/rerun")
def rerun_regression_route(regression_id: str):
    try:
        return regression_builder.rerun_regression(regression_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="regression_not_found") from exc


@api.post("/builds/{build_id}/run-regression-suite")
def run_regression_suite_route(build_id: str, domain_id: str | None = None):
    return regression_builder.run_regression_suite(build_id, domain_id)


@api.post("/policy-suggestions/{suggestion_id}/apply")
def apply_policy_suggestion_route(suggestion_id: str, request: ApplyPolicySuggestionRequest):
    try:
        return regression_builder.apply_policy_suggestion(
            suggestion_id,
            request.build_id,
            request.domain_id,
        ).model_dump(mode="json")
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="policy_suggestion_not_found") from exc


@api.post("/policy-suggestions/{suggestion_id}/dismiss")
def dismiss_policy_suggestion_route(suggestion_id: str):
    try:
        return regression_builder.dismiss_policy_suggestion(suggestion_id).model_dump(mode="json")
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="policy_suggestion_not_found") from exc


@api.get("/domains/{domain_id}/policies")
def get_domain_policies(domain_id: str):
    try:
        domain = domain_loader.load_domain(domain_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="domain_not_found") from exc
    return [policy.model_dump(mode="json") for policy in domain.policies]


def _build_certification_markdown(report: dict[str, Any]) -> str:
    build = report.get("build") or {}
    gate = report.get("deploy_gate") or {}
    summary = report.get("summary") or {}
    lines = [
        f"# Certification Report - {report.get('build_id', 'unknown')}",
        "",
        "## Build",
        f"- Agent ID: {build.get('agent_id', 'n/a')}",
        f"- Release candidate: {build.get('release_candidate_id') or 'n/a'}",
        f"- Model: {build.get('model_provider') or 'n/a'} {build.get('model_version') or ''}".strip(),
        "",
        "## Deploy gate",
        f"- Decision: **{gate.get('decision', 'unknown')}**",
        f"- Suite pass rate: {gate.get('suite_pass_rate', 0)}%",
        f"- Contract coverage: {gate.get('contract_coverage', 0)}%",
    ]
    for reason in gate.get("reasons") or []:
        lines.append(f"- {reason}")
    lines.extend(
        [
            "",
            "## Simulation summary",
            f"- Completed runs: {summary.get('completed_runs', 0)}",
            f"- Suite pass rate: {summary.get('suite_pass_rate', 0)}%",
            f"- Resilience delta: {summary.get('resilience_delta', 0)}",
            "",
            "## Policy document",
            f"- Learned policies: {report.get('policy_document', {}).get('count', 0)}",
            "",
            "## Regressions",
            f"- Count: {len(report.get('regressions') or [])}",
        ]
    )
    return "\n".join(lines)


@api.get("/builds/{build_id}/certification-report")
def get_certification_report(build_id: str, domain_id: str | None = None, format: str = "json"):
    build = load_agent_build(build_id)
    gate = deploy_gate.evaluate_deploy_gate(build_id, domain_id)
    runs = list_runs_for_build(build_id)
    if domain_id:
        runs = [run for run in runs if run.domain_id == domain_id]

    completed = [run for run in runs if run.status in {RunStatus.FINISHED, RunStatus.FAILED, RunStatus.TIMEOUT}]
    passed = [run for run in completed if run.score.passed or run.score.status in {"passed", "pass"}]
    suite_pass_rate = round((len(passed) / len(completed)) * 100, 1) if completed else 0.0

    resolved_domain = domain_id or (runs[0].domain_id if runs else "finance_ap")
    policy_document = loop_trace.policy_snapshot(build_id, resolved_domain)
    regressions = [
        item.model_dump(mode="json")
        for item in regression_builder.list_regression_candidates()
        if item.build_id == build_id
    ]
    persisted = get_improvement_summary(build_id, resolved_domain) or {}
    persisted_summary = persisted.get("summary") or {}
    report: dict[str, Any] = {
        "build_id": build_id,
        "domain_id": resolved_domain,
        "build": build.model_dump(mode="json") if build else None,
        "deploy_gate": gate.model_dump(mode="json"),
        "policy_document": policy_document,
        "regressions": regressions,
        "summary": {
            "completed_runs": len(completed),
            "passed_runs": len(passed),
            "suite_pass_rate": suite_pass_rate,
            "resilience_delta": persisted_summary.get("resilience_delta"),
            "resilience_score": persisted_summary.get("resilience_score"),
            "pass_rate_delta": persisted_summary.get("pass_rate_delta"),
            "contract_coverage": gate.contract_coverage,
        },
    }
    report["markdown"] = _build_certification_markdown(report)
    if format == "markdown":
        return {"markdown": report["markdown"]}
    return report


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
        preview_blocked=True,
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

# Compatibility aliases for the SDK, CLI, and older tests. The React app uses
# /api/*; these aliases keep local tools usable during the merge.
for route_path, endpoint, methods in [
    ("/health", health, ["GET"]),
    ("/domains", get_domains, ["GET"]),
    ("/domains/{domain_id}", get_domain, ["GET"]),
    ("/domains/{domain_id}/policies", get_domain_policies, ["GET"]),
    ("/integrations/sources", list_integration_sources, ["GET"]),
    ("/integrations/{source}/webhook", ingest_integration_webhook, ["POST"]),
    ("/production/events", ingest_production_event, ["POST"]),
    ("/production/events", list_production_events, ["GET"]),
    ("/production/tool-call/check", check_production_tool_call, ["POST"]),
    ("/production/incidents", list_production_incidents, ["GET"]),
    ("/production/incidents/{incident_id}", get_production_incident, ["GET"]),
    ("/production/incidents/{incident_id}/replay", get_production_incident_replay, ["GET"]),
    ("/production/incidents/{incident_id}/status", set_incident_status_route, ["POST"]),
    ("/production/incidents/{incident_id}/resolve", resolve_incident_route, ["POST"]),
    ("/production/incidents/{incident_id}/create-regression", create_regression_from_incident, ["POST"]),
    ("/production/incidents/{incident_id}/create-policy-suggestion", create_policy_suggestion_from_incident, ["POST"]),
    ("/builds/{build_id}/deploy-gate", get_deploy_gate, ["GET"]),
    ("/builds/{build_id}/run-deploy-gate", run_deploy_gate, ["POST"]),
    ("/builds/{build_id}/run-regression-suite", run_regression_suite_route, ["POST"]),
    ("/builds/{build_id}/certification-report", get_certification_report, ["GET"]),
    ("/builds/{build_id}/improvement-summary", get_build_improvement_summary, ["GET"]),
    ("/builds/{build_id}/runtime-policies", list_runtime_policies, ["GET"]),
    ("/builds/{build_id}/runtime-policies/{policy_id}", patch_runtime_policy, ["PATCH"]),
    ("/policy-suggestions", list_policy_suggestions, ["GET"]),
    ("/policy-suggestions/{suggestion_id}/apply", apply_policy_suggestion_route, ["POST"]),
    ("/policy-suggestions/{suggestion_id}/dismiss", dismiss_policy_suggestion_route, ["POST"]),
    ("/regressions", list_regressions, ["GET"]),
    ("/regressions/{regression_id}/approve", approve_regression, ["POST"]),
    ("/regressions/{regression_id}/reject", reject_regression, ["POST"]),
    ("/regressions/{regression_id}/activate", activate_regression_route, ["POST"]),
    ("/regressions/{regression_id}/rerun", rerun_regression_route, ["POST"]),
]:
    app.add_api_route(route_path, endpoint, methods=methods, include_in_schema=False)


def _jsonable(value: Any):
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, list):
        return [_jsonable(item) for item in value]
    if isinstance(value, dict):
        return {key: _jsonable(item) for key, item in value.items()}
    return value
