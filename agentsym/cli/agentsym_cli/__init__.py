"""AgentSym CLI — a portable `agentsym gate` for CI/CD.

Wraps the AgentSym API so a pipeline can register a build, run the improvement
loop, execute the regression suite, and gate a release with proper exit codes —
without hand-written curl.
"""

from agentsym_cli.main import build_parser, main

__all__ = ["build_parser", "main"]
