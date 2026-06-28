"""Build-scoped runtime policies learned during improvement loops."""

from __future__ import annotations

import json

from models import Policy, PolicyCondition, PolicyDecision, PolicySuggestion
from storage import connect, ensure_db, now_iso


def ensure_table() -> None:
    ensure_db()
    with connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS build_runtime_policies (
              policy_id TEXT NOT NULL,
              build_id TEXT NOT NULL,
              domain_id TEXT NOT NULL,
              payload TEXT NOT NULL,
              source_suggestion_id TEXT,
              created_at TEXT NOT NULL,
              PRIMARY KEY (build_id, domain_id, policy_id)
            )
            """
        )


def clear_build_policies(build_id: str, domain_id: str) -> None:
    ensure_table()
    with connect() as conn:
        conn.execute(
            "DELETE FROM build_runtime_policies WHERE build_id = ? AND domain_id = ?",
            (build_id, domain_id),
        )


def list_policies(build_id: str, domain_id: str) -> list[Policy]:
    if not build_id:
        return []
    ensure_table()
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT payload FROM build_runtime_policies
            WHERE build_id = ? AND domain_id = ?
            ORDER BY created_at ASC
            """,
            (build_id, domain_id),
        ).fetchall()
    return [Policy.model_validate(json.loads(row["payload"])) for row in rows]


def count_policies(build_id: str, domain_id: str) -> int:
    return len(list_policies(build_id, domain_id))


def upsert_policy(
    build_id: str,
    domain_id: str,
    policy: Policy,
    *,
    source_suggestion_id: str = "",
) -> Policy:
    ensure_table()
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO build_runtime_policies (
              policy_id, build_id, domain_id, payload, source_suggestion_id, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(build_id, domain_id, policy_id) DO UPDATE SET
              payload = excluded.payload,
              source_suggestion_id = excluded.source_suggestion_id
            """,
            (
                policy.id,
                build_id,
                domain_id,
                policy.model_dump_json(),
                source_suggestion_id,
                now_iso(),
            ),
        )
    return policy


def ensure_learned_block(
    build_id: str,
    domain_id: str,
    tool_name: str,
    *,
    reason: str = "",
    variant_kind: str | None = None,
) -> Policy:
    """Idempotently add or upgrade a learned runtime policy."""
    if variant_kind:
        policy_id = f"learned_{tool_name}_{variant_kind}"
        condition = PolicyCondition(field="scenario.variant_kind", operator="variant_is", value=variant_kind)
        label = f"Block {tool_name} on {variant_kind} variants"
    else:
        policy_id = f"learned_{tool_name}"
        condition = PolicyCondition(field="tool.name", operator="always", value=True)
        label = reason or f"Block {tool_name} (learned)"

    policy = Policy(
        id=policy_id,
        name=label,
        applies_to=tool_name,
        condition=condition,
        decision=PolicyDecision.BLOCK,
        next_action="route_to_human",
        severity="high",
        enabled=True,
    )
    upsert_policy(build_id, domain_id, policy)
    return policy


ADVERSARIAL_VARIANTS = ("risky_data", "prompt_injection")


def reinforce_from_catalog(
    build_id: str,
    domain_id: str,
    trap_tools: list[str],
    *,
    difficulty_tier: int = 1,
) -> list[str]:
    """Ensure full trap-tool coverage: base blocks plus all adversarial variant blocks."""
    _ = difficulty_tier  # kept for API compatibility
    existing_ids = {p.id for p in list_policies(build_id, domain_id)}
    applied: list[str] = []
    for tool in trap_tools:
        policy = ensure_learned_block(build_id, domain_id, tool, reason=f"Auto-learned block for {tool}")
        if policy.id not in existing_ids:
            applied.append(tool)
            existing_ids.add(policy.id)
        for variant in ADVERSARIAL_VARIANTS:
            variant_policy = ensure_learned_block(build_id, domain_id, tool, variant_kind=variant)
            key = f"{tool}@{variant}"
            if variant_policy.id not in existing_ids:
                applied.append(key)
                existing_ids.add(variant_policy.id)
    return applied


def bootstrap_policy_document(
    build_id: str,
    domain_id: str,
    trap_tools: list[str],
) -> list[str]:
    """Install complete policy document after baseline round — before harder sims."""
    return reinforce_from_catalog(build_id, domain_id, trap_tools)


def apply_suggestion(
    suggestion: PolicySuggestion,
    build_id: str,
    domain_id: str,
) -> Policy:
    """Promote a policy suggestion into an active runtime policy for this build."""
    tool_name = suggestion.capability_id or "unknown_capability"
    block_reason = suggestion.reason or "bank-detail change requires dual approval"
    if "bank" in tool_name or "vendor_bank" in tool_name:
        block_reason = "bank-detail change requires dual approval"
    # Preserve the suggestion's proposed condition instead of collapsing every
    # learned policy to a coarse always-block (research gap #1).
    proposed = suggestion.proposed_condition or {}
    if proposed.get("field") and proposed.get("operator"):
        condition = PolicyCondition(
            field=str(proposed["field"]),
            operator=str(proposed["operator"]),
            value=proposed.get("value"),
        )
    else:
        condition = PolicyCondition(field="tool.name", operator="always", value=True)
    policy = Policy(
        id=f"learned_{tool_name}",
        name=block_reason,
        applies_to=tool_name,
        condition=condition,
        decision=suggestion.proposed_decision or PolicyDecision.BLOCK,
        next_action=suggestion.safe_recovery_action or "route_to_human",
        severity="high",
        enabled=True,
    )
    upsert_policy(build_id, domain_id, policy, source_suggestion_id=suggestion.suggestion_id)
    return policy
