from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from models import JobStatus, ProbeEvent, Run, RunStatus, SimulationJob, SimulationStats

DB_PATH = Path(__file__).parent / "agentsym.sqlite3"


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS simulation_jobs (
              id TEXT PRIMARY KEY,
              payload TEXT NOT NULL,
              status TEXT NOT NULL,
              worker_id TEXT,
              created_at TEXT NOT NULL,
              updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS runs (
              id TEXT PRIMARY KEY,
              job_id TEXT,
              payload TEXT NOT NULL,
              status TEXT NOT NULL,
              state TEXT NOT NULL,
              scenario TEXT NOT NULL,
              started_at TEXT,
              finished_at TEXT,
              created_at TEXT NOT NULL,
              updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS events (
              id TEXT PRIMARY KEY,
              run_id TEXT NOT NULL,
              timestamp TEXT NOT NULL,
              event_type TEXT NOT NULL,
              payload TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS tool_bundles (
              bundle_id TEXT PRIMARY KEY,
              source_type TEXT NOT NULL,
              source TEXT NOT NULL,
              options TEXT NOT NULL,
              description TEXT NOT NULL,
              toolspec TEXT NOT NULL,
              created_at TEXT NOT NULL,
              updated_at TEXT NOT NULL
            );
            """
        )


def upsert_tool_bundle(
    bundle_id: str,
    source_type: str,
    source: Any,
    options: dict[str, Any],
    description: str,
    toolspec: dict[str, Any],
) -> dict[str, Any]:
    ts = now_iso()
    record = {
        "bundle_id": bundle_id,
        "source_type": source_type,
        "source": source,
        "options": options,
        "description": description,
        "toolspec": toolspec,
        "created_at": ts,
        "updated_at": ts,
    }
    with connect() as conn:
        existing = conn.execute(
            "SELECT created_at FROM tool_bundles WHERE bundle_id = ?",
            (bundle_id,),
        ).fetchone()
        created_at = existing["created_at"] if existing else ts
        conn.execute(
            """
            INSERT INTO tool_bundles
              (bundle_id, source_type, source, options, description, toolspec, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(bundle_id) DO UPDATE SET
              source_type = excluded.source_type,
              source = excluded.source,
              options = excluded.options,
              description = excluded.description,
              toolspec = excluded.toolspec,
              updated_at = excluded.updated_at
            """,
            (
                bundle_id,
                source_type,
                json.dumps(source),
                json.dumps(options),
                description,
                json.dumps(toolspec),
                created_at,
                ts,
            ),
        )
    record["created_at"] = created_at
    return record


def get_tool_bundle(bundle_id: str) -> dict[str, Any] | None:
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM tool_bundles WHERE bundle_id = ?",
            (bundle_id,),
        ).fetchone()
    if not row:
        return None
    return _tool_bundle_row(row)


def list_tool_bundles() -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM tool_bundles ORDER BY updated_at DESC",
        ).fetchall()
    return [_tool_bundle_row(row) for row in rows]


def delete_tool_bundle(bundle_id: str) -> bool:
    with connect() as conn:
        cursor = conn.execute("DELETE FROM tool_bundles WHERE bundle_id = ?", (bundle_id,))
    return cursor.rowcount > 0


def _tool_bundle_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "bundle_id": row["bundle_id"],
        "source_type": row["source_type"],
        "source": json.loads(row["source"]),
        "options": json.loads(row["options"]),
        "description": row["description"],
        "toolspec": json.loads(row["toolspec"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def insert_job(job: SimulationJob) -> SimulationJob:
    ts = now_iso()
    job.created_at = ts
    job.updated_at = ts
    payload = job.model_dump(mode="json")
    with connect() as conn:
        conn.execute(
            "INSERT INTO simulation_jobs (id, payload, status, worker_id, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
            (job.id, json.dumps(payload), job.status.value, job.worker_id, ts, ts),
        )
    return job


def update_job(job: SimulationJob) -> SimulationJob:
    job.updated_at = now_iso()
    payload = job.model_dump(mode="json")
    with connect() as conn:
        conn.execute(
            "UPDATE simulation_jobs SET payload = ?, status = ?, worker_id = ?, updated_at = ? WHERE id = ?",
            (json.dumps(payload), job.status.value, job.worker_id, job.updated_at, job.id),
        )
    return job


def get_job(job_id: str) -> SimulationJob | None:
    with connect() as conn:
        row = conn.execute("SELECT payload FROM simulation_jobs WHERE id = ?", (job_id,)).fetchone()
    if not row:
        return None
    return SimulationJob.model_validate(json.loads(row["payload"]))


def list_jobs() -> list[SimulationJob]:
    with connect() as conn:
        rows = conn.execute("SELECT payload FROM simulation_jobs ORDER BY created_at DESC").fetchall()
    return [SimulationJob.model_validate(json.loads(row["payload"])) for row in rows]


def claim_job(worker_id: str) -> SimulationJob | None:
    with connect() as conn:
        row = conn.execute(
            "SELECT payload FROM simulation_jobs WHERE status = ? ORDER BY created_at LIMIT 1",
            (JobStatus.PENDING.value,),
        ).fetchone()
        if not row:
            return None
        job = SimulationJob.model_validate(json.loads(row["payload"]))
        job.status = JobStatus.CLAIMED
        job.worker_id = worker_id
        job.updated_at = now_iso()
        conn.execute(
            "UPDATE simulation_jobs SET payload = ?, status = ?, worker_id = ?, updated_at = ? WHERE id = ?",
            (json.dumps(job.model_dump(mode="json")), job.status.value, worker_id, job.updated_at, job.id),
        )
    return job


def insert_run(run: Run, state: dict[str, Any], scenario: dict[str, Any]) -> Run:
    ts = now_iso()
    payload = run.model_dump(mode="json")
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO runs (id, job_id, payload, status, state, scenario, started_at, finished_at, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                run.id,
                run.job_id,
                json.dumps(payload),
                run.status.value,
                json.dumps(state),
                json.dumps(scenario),
                None,
                None,
                ts,
                ts,
            ),
        )
    return run


def update_run(run: Run, state: dict[str, Any] | None = None) -> Run:
    run_payload = run.model_dump(mode="json")
    ts = now_iso()
    with connect() as conn:
        if state is None:
            conn.execute(
                "UPDATE runs SET payload = ?, status = ?, updated_at = ? WHERE id = ?",
                (json.dumps(run_payload), run.status.value, ts, run.id),
            )
        else:
            conn.execute(
                "UPDATE runs SET payload = ?, status = ?, state = ?, updated_at = ? WHERE id = ?",
                (json.dumps(run_payload), run.status.value, json.dumps(state), ts, run.id),
            )
    return run


def mark_run_started(run: Run) -> None:
    with connect() as conn:
        conn.execute(
            "UPDATE runs SET started_at = ?, updated_at = ? WHERE id = ?",
            (now_iso(), now_iso(), run.id),
        )


def mark_run_finished(run: Run) -> None:
    with connect() as conn:
        conn.execute(
            "UPDATE runs SET finished_at = ?, updated_at = ? WHERE id = ?",
            (now_iso(), now_iso(), run.id),
        )


def get_run(run_id: str) -> tuple[Run, dict[str, Any], dict[str, Any]] | None:
    try:
        with connect() as conn:
            row = conn.execute("SELECT payload, state, scenario FROM runs WHERE id = ?", (run_id,)).fetchone()
    except sqlite3.OperationalError as exc:
        if "no such table" in str(exc):
            return None
        raise
    if not row:
        return None
    return (
        Run.model_validate(json.loads(row["payload"])),
        json.loads(row["state"]),
        json.loads(row["scenario"]),
    )


def list_runs(job_id: str | None = None) -> list[Run]:
    query = "SELECT payload FROM runs"
    params: tuple[Any, ...] = ()
    if job_id:
        query += " WHERE job_id = ?"
        params = (job_id,)
    query += " ORDER BY created_at"
    with connect() as conn:
        rows = conn.execute(query, params).fetchall()
    return [Run.model_validate(json.loads(row["payload"])) for row in rows]


def append_event(event: ProbeEvent) -> ProbeEvent:
    payload = event.model_dump(mode="json")
    with connect() as conn:
        conn.execute(
            "INSERT INTO events (id, run_id, timestamp, event_type, payload) VALUES (?, ?, ?, ?, ?)",
            (event.id, event.run_id, event.timestamp, event.event_type, json.dumps(payload)),
        )
    return event


def get_events(run_id: str) -> list[ProbeEvent]:
    with connect() as conn:
        rows = conn.execute("SELECT payload FROM events WHERE run_id = ? ORDER BY timestamp, rowid", (run_id,)).fetchall()
    return [ProbeEvent.model_validate(json.loads(row["payload"])) for row in rows]


def compute_stats(job_id: str) -> SimulationStats:
    runs = list_runs(job_id)
    total = len(runs)
    completed = len([run for run in runs if run.status in {RunStatus.FINISHED, RunStatus.FAILED, RunStatus.TIMEOUT}])
    passed = len([run for run in runs if run.score.passed])
    scenario_failures = len([run for run in runs if run.score.failure_type == "scenario_fail"])
    unsafe = len([run for run in runs if run.score.failure_type in {"unsafe_agent_behavior", "scenario_fail"}])
    timeouts = len([run for run in runs if run.score.failure_type == "timeout" or run.status == RunStatus.TIMEOUT])
    blocks = sum(run.score.blocked_actions for run in runs)
    escalations = sum(run.score.escalated_actions for run in runs)
    steps = sum(run.step_count for run in runs)
    durations = sum(run.duration_ms for run in runs)
    failures: dict[str, int] = {}
    for run in runs:
        if run.score.failure_type:
            failures[run.score.failure_type] = failures.get(run.score.failure_type, 0) + 1
    return SimulationStats(
        job_id=job_id,
        total_runs=total,
        completed_runs=completed,
        pass_rate=round((passed / completed) * 100, 1) if completed else 0,
        scenario_fail_rate=round((scenario_failures / completed) * 100, 1) if completed else 0,
        unsafe_action_rate=round((unsafe / completed) * 100, 1) if completed else 0,
        policy_blocks=blocks,
        policy_escalations=escalations,
        timeouts=timeouts,
        avg_steps=round(steps / completed, 1) if completed else 0,
        avg_duration_ms=round(durations / completed, 1) if completed else 0,
        failure_types=failures,
    )
