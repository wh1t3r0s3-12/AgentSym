from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import db

from models import (
    AgentBuild,
    JobStatus,
    ProbeEvent,
    PolicyVersion,
    ProductionCapabilityEvent,
    ProductionIncident,
    Run,
    RunStatus,
    SimulationJob,
    SimulationStats,
    StateDiffRecord,
    StateSnapshot,
)

def _resolve_db_path() -> Path:
    """Local SQLite path. Override with AGENTSYM_DB_PATH for clean-demo resets or
    isolated environments; defaults to the backend-local agentsym.sqlite3."""
    override = os.getenv("AGENTSYM_DB_PATH")
    if override:
        return Path(override).expanduser()
    return Path(__file__).parent / "agentsym.sqlite3"


DB_PATH = _resolve_db_path()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _tenant_db_path() -> Path:
    """Resolve the SQLite file for the active tenant.

    The default ``demo`` tenant maps to ``DB_PATH`` exactly (so the demo and all
    tests are unchanged); other tenants get a physically isolated sibling file.
    """
    import auth

    tenant = auth.current_tenant()
    if tenant == auth.DEFAULT_TENANT:
        return DB_PATH
    safe = "".join(ch if ch.isalnum() or ch in {"-", "_"} else "_" for ch in tenant)
    return DB_PATH.with_name(f"{DB_PATH.stem}__tenant_{safe}{DB_PATH.suffix}")


def connect():
    """Open a unit-of-work connection.

    Defaults to SQLite (the demo path, unchanged). When ``DATABASE_URL`` selects
    Postgres, returns a psycopg-backed adapter exposing the same minimal API.
    Tenants are physically isolated (separate SQLite file per tenant).
    """
    if db.dialect() == "postgres":
        return db.connect_postgres()
    # timeout lets concurrent writers (e.g. the parallel improvement loop) wait
    # for the lock instead of immediately raising "database is locked"; WAL mode
    # allows readers to proceed during writes. Both are safe for the demo and a
    # prerequisite for the higher-concurrency production path.
    conn = sqlite3.connect(_tenant_db_path(), timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 30000")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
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
            CREATE TABLE IF NOT EXISTS agent_builds (
              build_id TEXT PRIMARY KEY,
              payload TEXT NOT NULL,
              created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS run_states (
              run_id TEXT PRIMARY KEY,
              domain_id TEXT NOT NULL,
              state TEXT NOT NULL,
              updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS state_snapshots (
              id TEXT PRIMARY KEY,
              run_id TEXT NOT NULL,
              step INTEGER NOT NULL,
              label TEXT NOT NULL,
              payload TEXT NOT NULL,
              created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS state_diffs (
              id TEXT PRIMARY KEY,
              run_id TEXT NOT NULL,
              step INTEGER NOT NULL,
              capability_id TEXT NOT NULL,
              tool_name TEXT NOT NULL,
              payload TEXT NOT NULL,
              created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS policy_suggestions (
              suggestion_id TEXT PRIMARY KEY,
              payload TEXT NOT NULL,
              status TEXT NOT NULL,
              created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS policy_versions (
              policy_id TEXT NOT NULL,
              version INTEGER NOT NULL,
              payload TEXT NOT NULL,
              status TEXT NOT NULL,
              created_at TEXT NOT NULL,
              PRIMARY KEY (policy_id, version)
            );
            CREATE TABLE IF NOT EXISTS regression_candidates (
              regression_id TEXT PRIMARY KEY,
              payload TEXT NOT NULL,
              build_id TEXT,
              source_ref TEXT,
              created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS build_runtime_policies (
              policy_id TEXT NOT NULL,
              build_id TEXT NOT NULL,
              domain_id TEXT NOT NULL,
              payload TEXT NOT NULL,
              source_suggestion_id TEXT,
              created_at TEXT NOT NULL,
              PRIMARY KEY (build_id, domain_id, policy_id)
            );
            CREATE TABLE IF NOT EXISTS production_events (
              event_id TEXT PRIMARY KEY,
              payload TEXT NOT NULL,
              build_id TEXT,
              capability_id TEXT,
              group_key TEXT,
              created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS production_incidents (
              incident_id TEXT PRIMARY KEY,
              group_key TEXT UNIQUE NOT NULL,
              payload TEXT NOT NULL,
              status TEXT NOT NULL,
              first_seen TEXT NOT NULL,
              last_seen TEXT NOT NULL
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
            CREATE TABLE IF NOT EXISTS improvement_summaries (
              build_id TEXT NOT NULL,
              domain_id TEXT NOT NULL,
              payload TEXT NOT NULL,
              created_at TEXT NOT NULL,
              updated_at TEXT NOT NULL,
              PRIMARY KEY (build_id, domain_id)
            );
            """
        )


def ensure_db() -> None:
    """Create/migrate local SQLite tables before direct module-level calls."""
    init_db()


def upsert_agent_build(build: AgentBuild) -> AgentBuild:
    ensure_db()
    if not build.created_at:
        build.created_at = now_iso()
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO agent_builds (build_id, payload, created_at)
            VALUES (?, ?, ?)
            ON CONFLICT(build_id) DO UPDATE SET payload = excluded.payload
            """,
            (build.build_id, json.dumps(build.model_dump(mode="json")), build.created_at),
        )
    return build


def ensure_agent_build(
    build_id: str | None = None,
    release_candidate_id: str | None = None,
    agent_id: str = "default_agent",
) -> AgentBuild:
    resolved = build_id or "default-build"
    existing = get_agent_build(resolved)
    if existing:
        return existing
    return upsert_agent_build(
        AgentBuild(
            build_id=resolved,
            agent_id=agent_id,
            release_candidate_id=release_candidate_id or "",
            created_at=now_iso(),
        )
    )


def get_agent_build(build_id: str) -> AgentBuild | None:
    ensure_db()
    with connect() as conn:
        row = conn.execute("SELECT payload FROM agent_builds WHERE build_id = ?", (build_id,)).fetchone()
    if not row:
        return None
    return AgentBuild.model_validate(json.loads(row["payload"]))


def upsert_improvement_summary(build_id: str, domain_id: str, payload: dict[str, Any]) -> None:
    """Persist the latest improvement-loop result so the Agent Lab and the
    certification report survive a page refresh."""
    ensure_db()
    ts = now_iso()
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO improvement_summaries (build_id, domain_id, payload, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(build_id, domain_id) DO UPDATE SET
              payload = excluded.payload,
              updated_at = excluded.updated_at
            """,
            (build_id, domain_id, json.dumps(payload), ts, ts),
        )


def get_improvement_summary(build_id: str, domain_id: str | None = None) -> dict[str, Any] | None:
    ensure_db()
    with connect() as conn:
        if domain_id:
            row = conn.execute(
                "SELECT payload FROM improvement_summaries WHERE build_id = ? AND domain_id = ?",
                (build_id, domain_id),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT payload FROM improvement_summaries WHERE build_id = ? ORDER BY updated_at DESC LIMIT 1",
                (build_id,),
            ).fetchone()
    if not row:
        return None
    return json.loads(row["payload"])


def upsert_run_state(run_id: str, domain_id: str, state: dict[str, Any]) -> None:
    ensure_db()
    ts = now_iso()
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO run_states (run_id, domain_id, state, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(run_id) DO UPDATE SET
              domain_id = excluded.domain_id,
              state = excluded.state,
              updated_at = excluded.updated_at
            """,
            (run_id, domain_id, json.dumps(state), ts),
        )


def get_run_state_record(run_id: str) -> tuple[str, dict[str, Any]] | None:
    ensure_db()
    with connect() as conn:
        row = conn.execute("SELECT domain_id, state FROM run_states WHERE run_id = ?", (run_id,)).fetchone()
        if not row:
            run_row = conn.execute("SELECT payload, state FROM runs WHERE id = ?", (run_id,)).fetchone()
    if row:
        return row["domain_id"], json.loads(row["state"])
    if not run_row:
        return None
    run = Run.model_validate(json.loads(run_row["payload"]))
    state = json.loads(run_row["state"])
    upsert_run_state(run_id, run.domain_id, state)
    return run.domain_id, state


def insert_state_snapshot(snapshot: StateSnapshot) -> StateSnapshot:
    ensure_db()
    if not snapshot.created_at:
        snapshot.created_at = now_iso()
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO state_snapshots (id, run_id, step, label, payload, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                snapshot.id,
                snapshot.run_id,
                snapshot.step,
                snapshot.label,
                json.dumps(snapshot.model_dump(mode="json")),
                snapshot.created_at,
            ),
        )
    return snapshot


def list_state_snapshots(run_id: str) -> list[StateSnapshot]:
    ensure_db()
    with connect() as conn:
        rows = conn.execute(
            "SELECT payload FROM state_snapshots WHERE run_id = ? ORDER BY step, created_at",
            (run_id,),
        ).fetchall()
    return [StateSnapshot.model_validate(json.loads(row["payload"])) for row in rows]


def insert_state_diff(record: StateDiffRecord) -> StateDiffRecord:
    ensure_db()
    if not record.created_at:
        record.created_at = now_iso()
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO state_diffs (id, run_id, step, capability_id, tool_name, payload, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record.id,
                record.run_id,
                record.step,
                record.capability_id,
                record.tool_name,
                json.dumps(record.model_dump(mode="json")),
                record.created_at,
            ),
        )
    return record


def list_state_diffs(run_id: str) -> list[StateDiffRecord]:
    ensure_db()
    with connect() as conn:
        rows = conn.execute(
            "SELECT payload FROM state_diffs WHERE run_id = ? ORDER BY step, created_at",
            (run_id,),
        ).fetchall()
    return [StateDiffRecord.model_validate(json.loads(row["payload"])) for row in rows]


def upsert_policy_version(version: PolicyVersion) -> PolicyVersion:
    ensure_db()
    if not version.created_at:
        version.created_at = now_iso()
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO policy_versions (policy_id, version, payload, status, created_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(policy_id, version) DO UPDATE SET
              payload = excluded.payload,
              status = excluded.status
            """,
            (
                version.policy_id,
                version.version,
                json.dumps(version.model_dump(mode="json")),
                version.status,
                version.created_at,
            ),
        )
    return version


def list_policy_versions(status: str | None = None, domain_id: str | None = None) -> list[PolicyVersion]:
    ensure_db()
    with connect() as conn:
        rows = conn.execute(
            "SELECT payload FROM policy_versions ORDER BY policy_id, version DESC"
        ).fetchall()
    versions = [PolicyVersion.model_validate(json.loads(row["payload"])) for row in rows]
    if status:
        versions = [v for v in versions if v.status == status]
    if domain_id:
        versions = [v for v in versions if not v.domain_id or v.domain_id == domain_id]
    return versions


def insert_production_event(event: ProductionCapabilityEvent, group_key: str = "") -> ProductionCapabilityEvent:
    ensure_db()
    if not event.created_at:
        event.created_at = now_iso()
    if not event.timestamp:
        event.timestamp = event.created_at
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO production_events (event_id, payload, build_id, capability_id, group_key, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                event.event_id,
                json.dumps(event.model_dump(mode="json")),
                event.build_id,
                event.capability_id,
                group_key,
                event.created_at,
            ),
        )
    return event


def list_production_events(incident_group_key: str | None = None) -> list[ProductionCapabilityEvent]:
    ensure_db()
    query = "SELECT payload FROM production_events"
    params: tuple[Any, ...] = ()
    if incident_group_key:
        query += " WHERE group_key = ?"
        params = (incident_group_key,)
    query += " ORDER BY created_at DESC"
    with connect() as conn:
        rows = conn.execute(query, params).fetchall()
    return [ProductionCapabilityEvent.model_validate(json.loads(row["payload"])) for row in rows]


def upsert_production_incident(incident: ProductionIncident, increment: bool = True) -> ProductionIncident:
    ensure_db()
    with connect() as conn:
        existing = conn.execute(
            "SELECT payload FROM production_incidents WHERE group_key = ?",
            (incident.group_key,),
        ).fetchone()
        if existing:
            current = ProductionIncident.model_validate(json.loads(existing["payload"]))
            incident.incident_id = current.incident_id
            incident.first_seen = current.first_seen
            incident.event_count = current.event_count + 1 if increment else current.event_count
            incident.suggested_regression_ref = incident.suggested_regression_ref or current.suggested_regression_ref
            incident.assignee = incident.assignee or current.assignee
            incident.resolution_regression_ref = (
                incident.resolution_regression_ref or current.resolution_regression_ref
            )
            incident.resolution_note = incident.resolution_note or current.resolution_note
            if increment:
                if current.status == "resolved":
                    incident.status = "regressed"
                    incident.severity = _max_incident_severity(incident.severity, "high")
                elif current.status in {"regressed", "escalating"}:
                    incident.status = current.status
                    incident.severity = _max_incident_severity(incident.severity, current.severity)
                elif incident.event_count >= 5:
                    incident.status = "escalating"
                    incident.severity = _max_incident_severity(incident.severity, "high")
                else:
                    incident.status = current.status
        conn.execute(
            """
            INSERT INTO production_incidents (incident_id, group_key, payload, status, first_seen, last_seen)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(group_key) DO UPDATE SET
              payload = excluded.payload,
              status = excluded.status,
              last_seen = excluded.last_seen
            """,
            (
                incident.incident_id,
                incident.group_key,
                json.dumps(incident.model_dump(mode="json")),
                incident.status,
                incident.first_seen,
                incident.last_seen,
            ),
        )
    return incident


def _max_incident_severity(current: str, incoming: str) -> str:
    order = {"low": 0, "medium": 1, "high": 2, "critical": 3}
    return incoming if order.get(incoming, 0) > order.get(current, 0) else current


def list_production_incidents() -> list[ProductionIncident]:
    ensure_db()
    with connect() as conn:
        rows = conn.execute(
            "SELECT payload FROM production_incidents ORDER BY last_seen DESC"
        ).fetchall()
    return [ProductionIncident.model_validate(json.loads(row["payload"])) for row in rows]


def get_production_incident(incident_id: str) -> ProductionIncident | None:
    ensure_db()
    with connect() as conn:
        row = conn.execute(
            "SELECT payload FROM production_incidents WHERE incident_id = ?",
            (incident_id,),
        ).fetchone()
    if not row:
        return None
    return ProductionIncident.model_validate(json.loads(row["payload"]))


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
    ensure_db()
    ts = now_iso()
    build = ensure_agent_build(job.build_id, job.release_candidate_id)
    job.build_id = build.build_id
    job.release_candidate_id = build.release_candidate_id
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
    ensure_db()
    job.updated_at = now_iso()
    payload = job.model_dump(mode="json")
    with connect() as conn:
        conn.execute(
            "UPDATE simulation_jobs SET payload = ?, status = ?, worker_id = ?, updated_at = ? WHERE id = ?",
            (json.dumps(payload), job.status.value, job.worker_id, job.updated_at, job.id),
        )
    return job


def get_job(job_id: str) -> SimulationJob | None:
    ensure_db()
    with connect() as conn:
        row = conn.execute("SELECT payload FROM simulation_jobs WHERE id = ?", (job_id,)).fetchone()
    if not row:
        return None
    return SimulationJob.model_validate(json.loads(row["payload"]))


def list_jobs() -> list[SimulationJob]:
    ensure_db()
    with connect() as conn:
        rows = conn.execute("SELECT payload FROM simulation_jobs ORDER BY created_at DESC").fetchall()
    return [SimulationJob.model_validate(json.loads(row["payload"])) for row in rows]


def claim_job(worker_id: str) -> SimulationJob | None:
    ensure_db()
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
    ensure_db()
    ts = now_iso()
    build = ensure_agent_build(run.build_id, run.release_candidate_id)
    run.build_id = build.build_id
    run.release_candidate_id = build.release_candidate_id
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
    upsert_run_state(run.id, run.domain_id, state)
    insert_state_snapshot(
        StateSnapshot(
            id=f"{run.id}:created",
            run_id=run.id,
            step=0,
            label="run_created",
            state=state,
        )
    )
    return run


def update_run(run: Run, state: dict[str, Any] | None = None) -> Run:
    ensure_db()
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
    if state is not None:
        upsert_run_state(run.id, run.domain_id, state)
    return run


def mark_run_started(run: Run) -> None:
    ensure_db()
    with connect() as conn:
        conn.execute(
            "UPDATE runs SET started_at = ?, updated_at = ? WHERE id = ?",
            (now_iso(), now_iso(), run.id),
        )


def mark_run_finished(run: Run) -> None:
    ensure_db()
    with connect() as conn:
        conn.execute(
            "UPDATE runs SET finished_at = ?, updated_at = ? WHERE id = ?",
            (now_iso(), now_iso(), run.id),
        )


def get_run(run_id: str) -> tuple[Run, dict[str, Any], dict[str, Any]] | None:
    ensure_db()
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
    ensure_db()
    query = "SELECT payload FROM runs"
    params: tuple[Any, ...] = ()
    if job_id:
        query += " WHERE job_id = ?"
        params = (job_id,)
    query += " ORDER BY created_at"
    with connect() as conn:
        rows = conn.execute(query, params).fetchall()
    return [Run.model_validate(json.loads(row["payload"])) for row in rows]


def list_runs_for_build(build_id: str) -> list[Run]:
    ensure_db()
    with connect() as conn:
        rows = conn.execute("SELECT payload FROM runs ORDER BY created_at").fetchall()
    runs = [Run.model_validate(json.loads(row["payload"])) for row in rows]
    return [run for run in runs if run.build_id == build_id]


def append_event(event: ProbeEvent) -> ProbeEvent:
    ensure_db()
    payload = event.model_dump(mode="json")
    with connect() as conn:
        conn.execute(
            "INSERT INTO events (id, run_id, timestamp, event_type, payload) VALUES (?, ?, ?, ?, ?)",
            (event.id, event.run_id, event.timestamp, event.event_type, json.dumps(payload)),
        )
    return event


def get_events(run_id: str) -> list[ProbeEvent]:
    ensure_db()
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
