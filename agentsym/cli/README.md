# AgentSym CLI

A portable `agentsym` command so any CI/CD pipeline can gate an agent release
against a hosted AgentSym API — no hand-written curl.

## Install (local)

```bash
pip install -e agentsym/cli   # or: pip install httpx && PYTHONPATH=agentsym/cli ...
```

## Usage

```bash
export AGENTSYM_API_URL=https://agentsym.example
export AGENTSYM_API_KEY=key_alpha          # only when AGENTSYM_AUTH=on

agentsym run-loop --build-id rc-123 --domain finance_ap
agentsym suite    --build-id rc-123 --domain finance_ap
agentsym gate     --build-id rc-123 --domain finance_ap   # exit code reflects decision
agentsym certify  --build-id rc-123 --domain finance_ap   # prints markdown report
```

## Exit codes (`gate` / `certify`)

| Code | Decision |
|------|----------|
| 0 | `certified` or `monitor_only` (safe to proceed) |
| 2 | `needs_human_review` |
| 3 | `insufficient_coverage` |
| 4 | `blocked` |
| 1 | transport / other error |

A pipeline can therefore do: `agentsym gate --build-id $RC --domain finance_ap`
and fail the job on a non-zero exit.
