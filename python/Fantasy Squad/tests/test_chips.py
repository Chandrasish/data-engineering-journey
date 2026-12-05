"""Unit tests for played chip detection and half-season availability."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pandas as pd

from fpl_optimizer.optimizer.chips import get_used_chips_in_half
from fpl_optimizer.web.app import create_app


def test_get_used_chips_in_half_respects_gw20_reset() -> None:
    chips_played = [
        {"name": "bboost", "event": 12},
        {"name": "wildcard", "event": 6},
    ]
    used_gw13 = get_used_chips_in_half(chips_played, target_gw=13)
    assert used_gw13 == {"bboost": 12, "wildcard": 6}

    # Fresh set of chips available from GW20 onwards
    used_gw20 = get_used_chips_in_half(chips_played, target_gw=20)
    assert used_gw20 == {}


def test_dashboard_disables_used_chips_and_adjusts_planner(tmp_path: Path) -> None:
    silver_db = tmp_path / "fpl.db"
    gold_db = tmp_path / "gold.db"
    model_path = tmp_path / "missing_model.joblib"

    rows = []
    specs = [("GKP", 3, 45), ("DEF", 6, 45), ("MID", 6, 55), ("FWD", 4, 60)]
    pid = 1
    for pos, count, base_price in specs:
        for idx in range(count):
            rows.append(
                {
                    "season": "2026-27",
                    "player_id": pid,
                    "web_name": f"{pos}_{pid}",
                    "first_name": pos,
                    "second_name": str(pid),
                    "position": pos,
                    "team_id": (pid % 8) + 1,
                    "now_cost_tenths": base_price + idx * 5,
                    "status": "a",
                    "chance_of_playing_next_round": None,
                    "news": "",
                    "total_points": 20 + idx * 5,
                    "minutes": 450,
                    "selected_by_percent": 10.0,
                    "penalties_order": None,
                    "corners_order": None,
                    "direct_freekicks_order": None,
                }
            )
            pid += 1

    owned_ids = [1, 2, 4, 5, 6, 7, 8, 10, 11, 12, 13, 14, 16, 17, 18]
    picks_df = pd.DataFrame(
        [
            {
                "team_id": 42,
                "gameweek": 12,
                "player_id": p,
                "position_slot": i + 1,
                "multiplier": 1,
                "is_captain": 0,
                "is_vice_captain": 0,
                "now_cost_tenths": 50,
                "purchase_price_tenths": 50,
                "selling_price_tenths": 50,
            }
            for i, p in enumerate(owned_ids)
        ]
    )
    state_df = pd.DataFrame(
        [{"team_id": 42, "gameweek": 12, "bank_tenths": 50, "value_tenths": 1000}]
    )
    chips_df = pd.DataFrame(
        [{"team_id": 42, "chip_name": "bboost", "gameweek": 12}]
    )
    teams = pd.DataFrame(
        [{"season": "2026-27", "team_id": i, "short_name": f"T{i}"} for i in range(1, 9)]
    )
    fixtures = pd.DataFrame(
        [
            {
                "season": "2026-27",
                "fixture_id": i + (gw * 10),
                "gameweek": gw,
                "kickoff_time": "2026-12-05T15:00:00Z",
                "home_team_id": i,
                "away_team_id": i + 4,
                "home_score": None,
                "away_score": None,
                "finished": 0,
                "home_difficulty": 3,
                "away_difficulty": 3,
            }
            for gw in range(13, 19)
            for i in range(1, 5)
        ]
    )
    pgw = pd.DataFrame(
        [
            {
                "season": "2026-27",
                "gameweek": 12,
                "player_id": r["player_id"],
                "opponent_team_id": 1,
                "was_home": 1,
                "minutes": 90,
                "total_points": 5 + (r["player_id"] % 4),
            }
            for r in rows
        ]
    )

    with sqlite3.connect(silver_db) as conn:
        pd.DataFrame(rows).to_sql("players", conn, index=False)
        teams.to_sql("teams", conn, index=False)
        fixtures.to_sql("fixtures", conn, index=False)
        pgw.to_sql("player_gw_stats", conn, index=False)
        picks_df.to_sql("manager_picks", conn, index=False)
        state_df.to_sql("manager_state", conn, index=False)
        chips_df.to_sql("manager_chips", conn, index=False)

    app = create_app(silver_db=silver_db, gold_db=gold_db, model_path=model_path)
    client = app.test_client()

    resp = client.get("/?team_id=42&model=baseline&chip=bboost")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "Played in GW12" in html
    assert "chip-used" in html
    assert "Used (GW12)" in html
    assert "already played in GW12" in html
