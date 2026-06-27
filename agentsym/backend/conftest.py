"""Pytest configuration.

Ensures the backend directory is importable so tests can use the flat module
layout (``import tool_gateway``) the FastAPI app uses at runtime.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
