from __future__ import annotations

import adaptive_difficulty


def test_injection_mix_escalates_over_rounds():
    r1 = adaptive_difficulty.injection_mix_for_round(1, 5)
    r5 = adaptive_difficulty.injection_mix_for_round(5, 5)
    assert r1["clean"] > r5["clean"]
    assert r5["prompt_injection"] > r1["prompt_injection"]
    assert adaptive_difficulty.difficulty_score(r5) > adaptive_difficulty.difficulty_score(r1)


def test_injection_mix_unaffected_by_coverage():
    """Difficulty always ramps fully — policy improvement handles the gap, not slower tests."""
    full = adaptive_difficulty.injection_mix_for_round(4, 6)
    assert full["prompt_injection"] >= 40
    assert sum(full.values()) == 100


def test_estimate_loop_total_sims():
    total = adaptive_difficulty.estimate_loop_total_sims(["a", "b"], 5, 20)
    assert total >= 5 * 2 * 20


def test_sim_stats_flags_low_sample():
    from models import Run, RunScore, RunStatus

    runs = [
        Run(
            id=f"r{i}",
            job_id="j",
            domain_id="finance_ap",
            scenario_id=f"s__prompt_injection__{i}",
            status=RunStatus.FINISHED,
            score=RunScore(passed=i % 2 == 0),
        )
        for i in range(10)
    ]
    stats = adaptive_difficulty.sim_stats(runs)
    assert stats["hard_run_count"] == 10
    assert stats["low_sample_warning"] is True


def test_scenario_ids_weight_weaknesses():
    base = ["a", "b"]
    weak = {"weak_scenarios": ["b"]}
    round3 = adaptive_difficulty.scenario_ids_for_round(base, weak, 3)
    assert round3.count("b") > round3.count("a")
