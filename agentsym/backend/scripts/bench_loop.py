import improvement_loop

r = improvement_loop.run_improvement_loop(
    {
        "domain_id": "finance_ap",
        "build_id": "bench-standard",
        "run_count": 25,
        "iterations": 6,
        "concurrency": 14,
        "fast_mode": True,
        "use_scripted_agent": True,
        "reset_learned_policies": True,
    }
)
s = r["summary"]
print("total_runs", s["total_runs"])
print("resilience", s["resilience_score"], "delta", s["resilience_delta"])
print("coverage", s["policy_coverage_pct"], "gap", s.get("coverage_gap"))
print("policies", s["policies_applied"])
for p in r["progress"]:
    ss = p.get("sim_stats", {})
    print(
        f"R{p['iteration']}: diff={p['difficulty_score']:.0f}% "
        f"res={p['resilience_score']:.0f}% hard_n={ss.get('hard_run_count')} "
        f"cover={p.get('policy_coverage_pct')}% policies={p['learned_policies_total']}"
    )
