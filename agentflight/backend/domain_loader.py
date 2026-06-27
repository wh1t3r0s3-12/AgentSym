"""B1: Load domain configs, seed data, and scenarios from YAML/JSON."""

from pathlib import Path

DOMAINS_DIR = Path(__file__).parent / "domains"
SEED_DATA_DIR = Path(__file__).parent / "seed_data"
SCENARIOS_DIR = Path(__file__).parent / "scenarios"


def list_domains() -> list[str]:
    return []
