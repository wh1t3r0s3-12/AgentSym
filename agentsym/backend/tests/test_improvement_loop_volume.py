"""End-to-end improvement loop with higher sim volume."""

from __future__ import annotations

import improvement_loop


def test_improvement_loop_high_sim_volume():
    result = improvement_loop.run_improvement_loop(
        {
            "domain_id": "finance_ap",
            "build_id": "build-high-sim",
            "run_count": 8,
            "iterations": 3,
            "concurrency": 8,
            "max_candidates": 12,
            "reset_learned_policies": True,
            "fast_mode": True,
            "use_scripted_agent": True,
        }
    )

    assert result["status"] == "completed"
    assert len(result["progress"]) == 3
    assert result["summary"]["total_runs"] >= 3 * 2 * 8
    assert result["summary"]["policies_applied"] >= 1
    assert result["summary"]["policy_coverage_pct"] >= 50

    for point in result["progress"]:
        assert "sim_stats" in point
        assert point["sim_stats"]["total_runs"] >= 16
        assert "trace" in point
        assert point["trace"]["headline"]

    last = result["progress"][-1]
    assert last["sim_stats"]["hard_run_count"] >= 10
    assert last["policy_coverage_pct"] >= 50
