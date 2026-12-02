"""Unit tests for Understat HTML extraction and per-90 parsing."""

from __future__ import annotations

import json
from pathlib import Path

from fpl_optimizer.ingestion.understat import (
    extract_understat_players_json,
    normalize_player_name,
    parse_understat_season,
)


def test_normalize_player_name_folds_accents() -> None:
    assert normalize_player_name("Gabriel Magalhães") == "gabriel magalhaes"
    assert normalize_player_name("Heung-Min Son") == "heung min son"


def test_extract_and_parse_understat_players(tmp_path: Path) -> None:
    sample = [{"id": "1250", "player_name": "Mohamed Salah", "team_title": "Liverpool", "time": "900", "npxG": "6.5", "xA": "3.0", "shots": "35", "key_passes": "20", "xGChain": "9.0"}]
    encoded = json.dumps(sample).replace('"', '\\"')
    html = f"<script>var playersData = JSON.parse('{encoded}');</script>"

    extracted = extract_understat_players_json(html)
    assert len(extracted) == 1
    assert extracted[0]["player_name"] == "Mohamed Salah"

    json_path = tmp_path / "epl_2025-26.json"
    json_path.write_text(json.dumps(extracted), encoding="utf-8")
    df = parse_understat_season(json_path, "2025-26")
    assert abs(df.iloc[0]["npxg_p90"] - 0.65) < 1e-6
    assert abs(df.iloc[0]["shots_p90"] - 3.5) < 1e-6
