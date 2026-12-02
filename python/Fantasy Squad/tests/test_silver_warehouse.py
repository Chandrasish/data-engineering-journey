"""Unit tests for Milestone 2: Silver SQLite warehouse and selling price logic."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pandas as pd

from fpl_optimizer.warehouse.build_silver import (
    build_silver_warehouse,
    compute_selling_price_tenths,
    infer_season_label,
)


def test_compute_selling_price_tenths() -> None:
    # Price rose by 5 tenths (£7.0m -> £7.5m): keep floor(5/2) = 2 tenths -> £7.2m
    assert compute_selling_price_tenths(70, 75) == 72
    # Price rose by 4 tenths (£7.0m -> £7.4m): keep 2 tenths -> £7.2m
    assert compute_selling_price_tenths(70, 74) == 72
    # Price dropped (£7.0m -> £6.8m): selling price is current price £6.8m
    assert compute_selling_price_tenths(70, 68) == 68
    # Unchanged
    assert compute_selling_price_tenths(100, 100) == 100


def test_infer_season_label() -> None:
    fixtures = [{"kickoff_time": "2026-08-15T14:00:00Z"}]
    assert infer_season_label({}, fixtures) == "2026-27"


def test_build_silver_warehouse_end_to_end(tmp_path: Path) -> None:
    bronze_root = tmp_path / "bronze"
    silver_root = tmp_path / "silver"
    snap = bronze_root / "fpl" / "gw_13" / "snapshot_20261201T150000Z"
    (snap / "player_histories").mkdir(parents=True)

    bootstrap = {
        "events": [{"id": 12, "is_current": True}, {"id": 13, "is_next": True}],
        "teams": [
            {"id": 1, "name": "Arsenal", "short_name": "ARS", "strength": 5},
            {"id": 11, "name": "Liverpool", "short_name": "LIV", "strength": 5},
        ],
        "elements": [
            {
                "id": 100,
                "web_name": "Salah",
                "first_name": "Mohamed",
                "second_name": "Salah",
                "element_type": 3,
                "team": 11,
                "now_cost": 134,
                "status": "a",
                "total_points": 110,
                "minutes": 1080,
                "selected_by_percent": "45.2",
            }
        ],
    }
    fixtures = [
        {
            "id": 1,
            "event": 13,
            "kickoff_time": "2026-11-28T15:00:00Z",
            "team_h": 11,
            "team_a": 1,
            "team_h_score": None,
            "team_a_score": None,
            "finished": False,
            "team_h_difficulty": 4,
            "team_a_difficulty": 4,
        }
    ]
    manifest = {
        "fetched_at_utc": "2026-12-01T15:00:00+00:00",
        "current_gw": 12,
        "next_gw": 13,
        "team_id": 42,
    }
    history_100 = {
        "history": [
            {
                "round": 12,
                "element": 100,
                "opponent_team": 1,
                "was_home": True,
                "minutes": 90,
                "total_points": 12,
                "goals_scored": 1,
                "assists": 1,
                "clean_sheets": 1,
                "goals_conceded": 0,
                "saves": 0,
                "yellow_cards": 0,
                "red_cards": 0,
                "bonus": 3,
                "bps": 42,
                "influence": "65.4",
                "creativity": "40.1",
                "threat": "55.0",
                "ict_index": "16.1",
                "expected_goals": "0.85",
                "expected_assists": "0.32",
                "expected_goal_involvements": "1.17",
                "expected_goals_conceded": "0.45",
                "value": 134,
                "selected": 4500000,
            }
        ]
    }
    picks = {
        "picks": [
            {
                "element": 100,
                "position": 1,
                "multiplier": 2,
                "is_captain": True,
                "is_vice_captain": False,
            }
        ]
    }
    transfers = [{"element_in": 100, "element_in_cost": 130, "time": "2026-09-01T10:00:00Z"}]

    (snap / "bootstrap_static.json").write_text(json.dumps(bootstrap), encoding="utf-8")
    (snap / "fixtures.json").write_text(json.dumps(fixtures), encoding="utf-8")
    (snap / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (snap / "player_histories" / "100.json").write_text(json.dumps(history_100), encoding="utf-8")
    (snap / "entry_42_gw12_picks.json").write_text(json.dumps(picks), encoding="utf-8")
    (snap / "entry_42_transfers.json").write_text(json.dumps(transfers), encoding="utf-8")

    # Add synthetic Vaastav historical season
    vaastav_dir = bronze_root / "vaastav" / "2024-25"
    vaastav_dir.mkdir(parents=True)
    pd.DataFrame(
        [
            {
                "round": 1,
                "element": 100,
                "opponent_team": 1,
                "was_home": True,
                "minutes": 90,
                "total_points": 8,
                "goals_scored": 1,
                "assists": 0,
                "clean_sheets": 0,
                "goals_conceded": 1,
                "saves": 0,
                "yellow_cards": 0,
                "red_cards": 0,
                "bonus": 1,
                "bps": 28,
                "value": 125,
            }
        ]
    ).to_csv(vaastav_dir / "merged_gw.csv", index=False)

    db_path = build_silver_warehouse(bronze_root=bronze_root, silver_root=silver_root)
    assert db_path.exists()

    with sqlite3.connect(db_path) as conn:
        players = pd.read_sql("SELECT * FROM players", conn)
        pgw = pd.read_sql("SELECT * FROM player_gw_stats ORDER BY season, gameweek", conn)
        mpicks = pd.read_sql("SELECT * FROM manager_picks", conn)

    assert len(players) == 1
    assert players.iloc[0]["position"] == "MID"
    assert len(pgw) == 2
    assert list(pgw["season"]) == ["2024-25", "2026-27"]
    # Bought at 130, now 134 -> sell price = 132
    assert mpicks.iloc[0]["selling_price_tenths"] == 132
