"""Project configuration, paths, and official Fantasy Premier League rules."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

# Resolve paths relative to the Fantasy Squad project root
PROJECT_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = PROJECT_ROOT.parents[1]

# Load .env from repo root or project root if present (project root overrides)
load_dotenv(REPO_ROOT / ".env", override=False)
load_dotenv(PROJECT_ROOT / ".env", override=True)

DATA_DIR = PROJECT_ROOT / "data"
BRONZE_DIR = DATA_DIR / "bronze"
SILVER_DIR = DATA_DIR / "silver"
GOLD_DIR = DATA_DIR / "gold"
LOOKUPS_DIR = DATA_DIR / "lookups"
MODELS_DIR = PROJECT_ROOT / "models"

FPL_BASE_URL = "https://fantasy.premierleague.com/api"

# Official FPL position IDs -> short labels
POSITION_MAP: dict[int, str] = {
    1: "GKP",
    2: "DEF",
    3: "MID",
    4: "FWD",
}

# 15-man squad composition constraints
SQUAD_POSITION_COUNTS: dict[str, int] = {
    "GKP": 2,
    "DEF": 5,
    "MID": 5,
    "FWD": 3,
}

# Starting XI minimum position counts
XI_MIN_POSITION_COUNTS: dict[str, int] = {
    "GKP": 1,
    "DEF": 3,
    "MID": 2,
    "FWD": 1,
}

MAX_PLAYERS_PER_CLUB = 3
DEFAULT_BUDGET_TENTHS = 1000  # £100.0m stored as tenths (1000 = £100.0m)


@dataclass(frozen=True)
class Settings:
    """Runtime settings loaded from environment variables."""

    fpl_team_id: int | None
    odds_api_key: str | None = None
    request_timeout_sec: float = 15.0
    request_delay_sec: float = 0.25
    max_retries: int = 3


def get_settings() -> Settings:
    """Load runtime settings from environment variables."""
    raw_team_id = os.getenv("FPL_TEAM_ID", "").strip()
    team_id = int(raw_team_id) if raw_team_id.isdigit() else None
    raw_odds_key = os.getenv("ODDS_API_KEY", "").strip() or None
    return Settings(fpl_team_id=team_id, odds_api_key=raw_odds_key)
