"""Historical FPL data ingestion (Vaastav GitHub archive & current-season player summaries)."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import httpx

from fpl_optimizer.config import BRONZE_DIR
from fpl_optimizer.ingestion.bronze import find_latest_snapshot
from fpl_optimizer.ingestion.fpl_api import FPLClient

logger = logging.getLogger(__name__)

VAASTAV_RAW_BASE = (
    "https://raw.githubusercontent.com/vaastav/Fantasy-Premier-League/master/data"
)


def ingest_vaastav_season(
    season: str,
    bronze_root: Path = BRONZE_DIR,
    timeout_sec: float = 30.0,
    transport: httpx.BaseTransport | None = None,
) -> Path:
    """Download core CSVs for a historical season from Vaastav's FPL GitHub repository."""
    season_dir = bronze_root / "vaastav" / season
    season_dir.mkdir(parents=True, exist_ok=True)

    required_files = {
        "merged_gw.csv": f"{VAASTAV_RAW_BASE}/{season}/gws/merged_gw.csv",
    }
    optional_files = {
        "players_raw.csv": f"{VAASTAV_RAW_BASE}/{season}/players_raw.csv",
        "teams.csv": f"{VAASTAV_RAW_BASE}/{season}/teams.csv",
        "fixtures.csv": f"{VAASTAV_RAW_BASE}/{season}/fixtures.csv",
    }

    with httpx.Client(timeout=timeout_sec, follow_redirects=True, transport=transport) as http:
        for filename, url in required_files.items():
            logger.info("Downloading %s (%s)...", filename, season)
            resp = http.get(url)
            resp.raise_for_status()
            (season_dir / filename).write_bytes(resp.content)

        for filename, url in optional_files.items():
            resp = http.get(url)
            if resp.status_code == 200:
                (season_dir / filename).write_bytes(resp.content)
            else:
                logger.debug("Optional file %s not found for %s (HTTP %d)", filename, season, resp.status_code)

    logger.info("Saved Vaastav historical data for %s to %s", season, season_dir)
    return season_dir


def ingest_current_player_histories(
    client: FPLClient,
    bronze_root: Path = BRONZE_DIR,
    min_minutes: int = 1,
    limit: int | None = None,
) -> Path:
    """Fetch per-GW history for active players in the latest Bronze snapshot."""
    snapshot_dir = find_latest_snapshot(bronze_root)
    if snapshot_dir is None:
        raise FileNotFoundError("No Bronze FPL snapshot found. Run `ingest` first.")

    bootstrap = json.loads((snapshot_dir / "bootstrap_static.json").read_text(encoding="utf-8"))
    elements: list[dict[str, Any]] = bootstrap.get("elements", [])

    targets = [p for p in elements if int(p.get("minutes", 0)) >= min_minutes]
    if limit is not None:
        targets = targets[:limit]

    history_dir = snapshot_dir / "player_histories"
    history_dir.mkdir(parents=True, exist_ok=True)

    logger.info(
        "Fetching element-summary for %d players (min_minutes=%d)...",
        len(targets),
        min_minutes,
    )
    for idx, player in enumerate(targets, start=1):
        pid = int(player["id"])
        out_path = history_dir / f"{pid}.json"
        if out_path.exists():
            continue
        summary = client.get_player_summary(pid)
        out_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
        if idx % 50 == 0 or idx == len(targets):
            logger.info("Fetched %d / %d player histories", idx, len(targets))

    return history_dir
