"""Understat EPL player underlying stats (npxG, shots, key passes, xGChain) ingestion."""

from __future__ import annotations

import codecs
import json
import logging
import re
import unicodedata
from pathlib import Path
from typing import Any

import httpx
import pandas as pd

from fpl_optimizer.config import BRONZE_DIR

logger = logging.getLogger(__name__)

UNDERSTAT_LEAGUE_URL = "https://understat.com/league/EPL/{year}"
UNDERSTAT_API_URL = "https://understat.com/getLeagueData/EPL/{year}"
_PLAYERS_DATA_RE = re.compile(
    r"var\s+playersData\s*=\s*JSON\.parse\(\s*(['\"])(.*?)\1\s*\)",
    re.DOTALL,
)


def normalize_player_name(name: str) -> str:
    """Fold accents, lowercase, and strip punctuation for cross-source name matching."""
    ascii_name = (
        unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    )
    cleaned = re.sub(r"[^a-z0-9\s]", " ", ascii_name.lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def extract_understat_players_json(html: str) -> list[dict[str, Any]]:
    """Extract and decode the embedded `playersData` JSON array from Understat HTML."""
    match = _PLAYERS_DATA_RE.search(html)
    if not match:
        raise ValueError("Could not find `playersData` JSON in Understat HTML.")
    decoded = codecs.decode(match.group(2), "unicode_escape")
    return json.loads(decoded)


def ingest_understat_season(
    season: str,
    bronze_root: Path = BRONZE_DIR,
    timeout_sec: float = 20.0,
    transport: httpx.BaseTransport | None = None,
) -> Path:
    """Fetch player-season stats from Understat for `season` (e.g. '2025-26')."""
    year = int(season.split("-")[0])
    page_url = UNDERSTAT_LEAGUE_URL.format(year=year)
    api_url = UNDERSTAT_API_URL.format(year=year)
    out_dir = bronze_root / "understat"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"epl_{season}.json"

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Accept": "application/json, text/html;q=0.9",
    }
    with httpx.Client(
        timeout=timeout_sec, headers=headers, follow_redirects=True, transport=transport
    ) as http:
        logger.info("Fetching Understat EPL %s...", season)
        resp = http.get(page_url)
        resp.raise_for_status()
        try:
            players = extract_understat_players_json(resp.text)
        except ValueError:
            # Newer Understat frontend loads league players via XHR JSON endpoint
            xhr_resp = http.get(
                api_url,
                headers={
                    "X-Requested-With": "XMLHttpRequest",
                    "Referer": page_url,
                },
            )
            xhr_resp.raise_for_status()
            try:
                payload = xhr_resp.json()
            except ValueError as exc:
                raise ValueError(
                    f"Understat returned non-JSON response from {api_url} "
                    "(site may be serving an HTML/anti-bot page)."
                ) from exc
            players = payload.get("players", [])
            if not players:
                raise ValueError(
                    f"No Understat players returned from {page_url} or {api_url}."
                )

    out_path.write_text(json.dumps(players, indent=2), encoding="utf-8")
    logger.info("Saved %d Understat player records to %s", len(players), out_path)
    return out_path


def parse_understat_season(json_path: Path, season: str) -> pd.DataFrame:
    """Parse Understat JSON into normalized per-90 player-season features."""
    records = json.loads(json_path.read_text(encoding="utf-8"))
    rows = []
    for r in records:
        mins = float(r.get("time") or 0.0)
        p90 = mins / 90.0 if mins > 0 else 0.0
        rows.append(
            {
                "season": season,
                "understat_id": int(r["id"]),
                "player_name": str(r.get("player_name", "")),
                "norm_name": normalize_player_name(str(r.get("player_name", ""))),
                "team_title": str(r.get("team_title", "")),
                "minutes": mins,
                "npxg_p90": float(r.get("npxG") or 0.0) / p90 if p90 > 0 else 0.0,
                "xa_p90": float(r.get("xA") or 0.0) / p90 if p90 > 0 else 0.0,
                "shots_p90": float(r.get("shots") or 0.0) / p90 if p90 > 0 else 0.0,
                "key_passes_p90": float(r.get("key_passes") or 0.0) / p90 if p90 > 0 else 0.0,
                "xgchain_p90": float(r.get("xGChain") or 0.0) / p90 if p90 > 0 else 0.0,
            }
        )
    return pd.DataFrame(rows)
