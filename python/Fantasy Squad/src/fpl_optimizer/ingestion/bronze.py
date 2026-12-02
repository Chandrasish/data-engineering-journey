"""Bronze-layer raw snapshot storage for FPL API payloads."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fpl_optimizer.config import BRONZE_DIR
from fpl_optimizer.ingestion.fpl_api import FPLClient

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class GameweekState:
    """Current and upcoming gameweek IDs inferred from bootstrap-static."""

    current_gw: int | None
    next_gw: int | None


def infer_gameweek_state(bootstrap: dict[str, Any]) -> GameweekState:
    """Extract current and next gameweek IDs from FPL bootstrap-static events."""
    current_gw: int | None = None
    next_gw: int | None = None

    for event in bootstrap.get("events", []):
        if event.get("is_current"):
            current_gw = int(event["id"])
        if event.get("is_next"):
            next_gw = int(event["id"])

    return GameweekState(current_gw=current_gw, next_gw=next_gw)


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


def ingest_fpl_snapshot(
    client: FPLClient,
    bronze_root: Path = BRONZE_DIR,
    team_id: int | None = None,
) -> Path:
    """Fetch public FPL data (and optional manager squad) and write an immutable Bronze snapshot."""
    fetched_at = datetime.now(UTC)
    timestamp_slug = fetched_at.strftime("%Y%m%dT%H%M%SZ")

    logger.info("Fetching FPL bootstrap-static...")
    bootstrap = client.get_bootstrap_static()
    gw_state = infer_gameweek_state(bootstrap)

    logger.info("Fetching FPL fixtures...")
    fixtures = client.get_fixtures()

    gw_label = f"gw_{gw_state.next_gw:02d}" if gw_state.next_gw else "gw_unknown"
    snapshot_dir = bronze_root / "fpl" / gw_label / f"snapshot_{timestamp_slug}"

    _write_json(snapshot_dir / "bootstrap_static.json", bootstrap)
    _write_json(snapshot_dir / "fixtures.json", fixtures)

    manifest: dict[str, Any] = {
        "fetched_at_utc": fetched_at.isoformat(),
        "current_gw": gw_state.current_gw,
        "next_gw": gw_state.next_gw,
        "num_players": len(bootstrap.get("elements", [])),
        "num_teams": len(bootstrap.get("teams", [])),
        "num_fixtures": len(fixtures),
        "team_id": team_id,
    }

    if team_id is not None:
        logger.info("Fetching manager entry %d...", team_id)
        entry = client.get_entry(team_id)
        transfers = client.get_entry_transfers(team_id)
        history = client.get_entry_history(team_id)
        _write_json(snapshot_dir / f"entry_{team_id}.json", entry)
        _write_json(snapshot_dir / f"entry_{team_id}_transfers.json", transfers)
        _write_json(snapshot_dir / f"entry_{team_id}_history.json", history)

        if gw_state.current_gw is not None:
            logger.info("Fetching manager picks for GW %d...", gw_state.current_gw)
            picks = client.get_entry_picks(team_id, gw_state.current_gw)
            _write_json(
                snapshot_dir / f"entry_{team_id}_gw{gw_state.current_gw:02d}_picks.json",
                picks,
            )

    _write_json(snapshot_dir / "manifest.json", manifest)
    logger.info("Saved Bronze snapshot to %s", snapshot_dir)
    return snapshot_dir


def find_latest_snapshot(bronze_root: Path = BRONZE_DIR) -> Path | None:
    """Return the most recently created FPL Bronze snapshot directory, if any."""
    fpl_dir = bronze_root / "fpl"
    if not fpl_dir.exists():
        return None
    manifests = sorted(fpl_dir.glob("gw_*/snapshot_*/manifest.json"))
    if not manifests:
        return None
    return manifests[-1].parent
