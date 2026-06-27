from __future__ import annotations

import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import httpx

from models import JobStatus, SimulationJob
from simulation_runtime import execute_run, prepare_job_runs
from storage import get_job, init_db, list_runs, update_job

WORKER_ID = os.getenv("WORKER_ID", "local-worker")
API_BASE_URL = os.getenv("API_BASE_URL")
POLL_SECONDS = float(os.getenv("POLL_SECONDS", "2"))
CONCURRENCY = int(os.getenv("WORKER_CONCURRENCY", "4"))


def main() -> None:
    init_db()
    while True:
        job = _claim_remote() if API_BASE_URL else _claim_local()
        if not job:
            time.sleep(POLL_SECONDS)
            continue
        _run_job(job)


def _claim_remote() -> SimulationJob | None:
    try:
        response = httpx.post(
            f"{API_BASE_URL}/workers/claim-job",
            json={"worker_id": WORKER_ID, "capacity": CONCURRENCY},
            timeout=10,
        )
        response.raise_for_status()
        payload = response.json().get("job")
        return SimulationJob.model_validate(payload) if payload else None
    except httpx.HTTPError:
        return None


def _claim_local() -> SimulationJob | None:
    from storage import claim_job

    return claim_job(WORKER_ID)


def _run_job(job: SimulationJob) -> None:
    job.status = JobStatus.RUNNING
    update_job(job)
    runs = prepare_job_runs(job)
    pending = [run for run in runs if run.status.value not in {"finished", "failed", "timeout"}]
    with ThreadPoolExecutor(max_workers=CONCURRENCY) as pool:
        futures = [pool.submit(execute_run, run.id, job) for run in pending]
        for future in as_completed(futures):
            future.result()
            refreshed = get_job(job.id) or job
            refreshed.completed_runs = len(
                [run for run in list_runs(job.id) if run.status.value in {"finished", "failed", "timeout"}]
            )
            update_job(refreshed)
    done = get_job(job.id) or job
    done.status = JobStatus.FINISHED
    done.completed_runs = len(list_runs(job.id))
    update_job(done)


if __name__ == "__main__":
    main()
