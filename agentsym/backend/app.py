from fastapi import FastAPI
from fastapi import HTTPException
from fastapi.middleware.cors import CORSMiddleware
import os

from domain_loader import get_scenario, list_domains, load_domain
from models import SimulationJobCreate, WorkerClaimRequest
from replay import build_replay
from simulation_runtime import build_agent_context, create_simulation_job, execute_run, run_simulation_job
from storage import claim_job, compute_stats, get_events as load_events, get_job, get_run as load_run, init_db, list_jobs, list_runs, update_job

app = FastAPI(title="AgentSym", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://localhost:5174",
        "http://127.0.0.1:5173",
        "http://127.0.0.1:5174",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def startup():
    init_db()


@app.get("/health")
def health():
    return {"status": "ok", "service": "agentsym-backend"}


@app.get("/domains")
def get_domains():
    return [domain.model_dump(mode="json") for domain in list_domains()]


@app.get("/domains/{domain_id}")
def get_domain(domain_id: str):
    try:
        return load_domain(domain_id).model_dump(mode="json")
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/domains/{domain_id}/scenarios")
def get_scenarios(domain_id: str):
    try:
        domain = load_domain(domain_id)
        return [scenario.model_dump(mode="json") for scenario in [*domain.scenarios, *domain.scenario_templates]]
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/runs")
def create_run(payload: SimulationJobCreate):
    job = create_simulation_job(payload)
    return job.model_dump(mode="json")


@app.get("/runs/{run_id}")
def get_run(run_id: str):
    loaded = load_run(run_id)
    if not loaded:
        raise HTTPException(status_code=404, detail="run not found")
    run, state, scenario = loaded
    return {"run": run.model_dump(mode="json"), "state": state, "scenario": scenario}


@app.post("/runs/{run_id}/step")
def step_run(run_id: str):
    loaded = load_run(run_id)
    if not loaded:
        raise HTTPException(status_code=404, detail="run not found")
    run, _state, _scenario = loaded
    job = get_job(run.job_id) if run.job_id else None
    return execute_run(run_id, job).model_dump(mode="json")


@app.get("/runs/{run_id}/events")
def get_events(run_id: str):
    return [event.model_dump(mode="json") for event in load_events(run_id)]


@app.get("/runs/{run_id}/scorecard")
def get_scorecard(run_id: str):
    loaded = load_run(run_id)
    if not loaded:
        raise HTTPException(status_code=404, detail="run not found")
    run, _state, _scenario = loaded
    return run.score.model_dump(mode="json")


@app.get("/runs/{run_id}/replay")
def get_replay(run_id: str):
    return {"run_id": run_id, **build_replay(load_events(run_id))}


@app.get("/runs/{run_id}/agent-context")
def get_agent_context(run_id: str):
    loaded = load_run(run_id)
    if not loaded:
        raise HTTPException(status_code=404, detail="run not found")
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
        raise HTTPException(status_code=404, detail="job not found")
    return job.model_dump(mode="json")


@app.get("/simulation-jobs/{job_id}/runs")
def get_simulation_job_runs(job_id: str):
    return [run.model_dump(mode="json") for run in list_runs(job_id)]


@app.get("/simulation-jobs/{job_id}/stats")
def get_simulation_job_stats(job_id: str):
    return compute_stats(job_id).model_dump(mode="json")


@app.post("/simulation-jobs/{job_id}/run")
def run_simulation_job_now(job_id: str):
    try:
        return run_simulation_job(job_id).model_dump(mode="json")
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="job not found") from exc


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
        raise HTTPException(status_code=404, detail="job not found")
    job.worker_id = worker_id
    update_job(job)
    return {"ok": True}
