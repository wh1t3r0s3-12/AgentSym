from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(title="AgentFlight", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health():
    return {"status": "ok", "service": "agentflight-backend"}


@app.get("/domains")
def get_domains():
    return []


@app.get("/domains/{domain_id}")
def get_domain(domain_id: str):
    return {"domain_id": domain_id, "status": "not_loaded"}


@app.get("/domains/{domain_id}/scenarios")
def get_scenarios(domain_id: str):
    return []


@app.post("/runs")
def create_run():
    return {"detail": "not_implemented", "step": "B1+"}


@app.get("/runs/{run_id}")
def get_run(run_id: str):
    return {"run_id": run_id, "status": "not_implemented"}


@app.post("/runs/{run_id}/step")
def step_run(run_id: str):
    return {"run_id": run_id, "detail": "not_implemented"}


@app.get("/runs/{run_id}/events")
def get_events(run_id: str):
    return []


@app.get("/runs/{run_id}/scorecard")
def get_scorecard(run_id: str):
    return {"run_id": run_id, "status": "not_implemented"}


@app.get("/runs/{run_id}/replay")
def get_replay(run_id: str):
    return {"run_id": run_id, "events": []}
