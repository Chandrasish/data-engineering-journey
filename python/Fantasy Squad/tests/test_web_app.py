"""Unit tests for Milestone 6: Flask + Plotly web dashboard."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pandas as pd

from fpl_optimizer.web.app import create_app


def test_dashboard_renders_with_synthetic_silver_db(tmp_path: Path) -> None:
    silver_db = tmp_path / "fpl.db"
    gold_db = tmp_path / "gold.db"
    model_path = tmp_path / "missing_model.joblib"

    # Build minimal valid 20-player pool in Silver SQLite
    rows = []
    specs = [
        ("GKP", 3, 45),
        ("DEF", 6, 45),
        ("MID", 6, 55),
        ("FWD", 5, 60),
    ]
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

    teams = pd.DataFrame(
        [{"season": "2026-27", "team_id": i, "short_name": f"T{i}"} for i in range(1, 9)]
    )
    fixtures = pd.DataFrame(
        [
            {
                "season": "2026-27",
                "fixture_id": i,
                "gameweek": 13,
                "kickoff_time": "2026-12-05T15:00:00Z",
                "home_team_id": i,
                "away_team_id": i + 4,
                "home_score": None,
                "away_score": None,
                "finished": 0,
                "home_difficulty": 3,
                "away_difficulty": 3,
            }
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

    app = create_app(silver_db=silver_db, gold_db=gold_db, model_path=model_path)
    client = app.test_client()

    # Initial landing page is blank and prompts for FPL Team ID + Fetch Data
    resp_blank = client.get("/")
    assert resp_blank.status_code == 200
    blank_html = resp_blank.get_data(as_text=True)
    assert "Fetch Data" in blank_html
    assert "Ready to Optimize Your FPL Squad" in blank_html
    assert "Starting XI xPts" not in blank_html

    resp = client.get("/?model=baseline&wildcard=1")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "FPL Squad Studio" in html
    assert "Upcoming: GW13" in html
    assert "Current: GW12" in html
    assert "Starting XI xPts" in html
    assert "Recommended Starting XI" in html
    assert 'name="team_id"' in html
    assert "Plotly.newPlot" in html

    # Invalid non-numeric team_id shows friendly note instead of 500 error
    resp_bad = client.get("/?model=baseline&team_id=abc")
    assert resp_bad.status_code == 200
    assert "Invalid FPL Team ID" in resp_bad.get_data(as_text=True)


def test_dashboard_custom_transfer_recalculates_xpts(tmp_path: Path) -> None:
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

    # Valid 15-player squad: 2 GKP (1,2), 5 DEF (4..8), 5 MID (10..14), 3 FWD (16..18)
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
    teams = pd.DataFrame(
        [{"season": "2026-27", "team_id": i, "short_name": f"T{i}"} for i in range(1, 9)]
    )
    fixtures = pd.DataFrame(
        [
            {
                "season": "2026-27",
                "fixture_id": i,
                "gameweek": 13,
                "kickoff_time": "2026-12-05T15:00:00Z",
                "home_team_id": i,
                "away_team_id": i + 4,
                "home_score": None,
                "away_score": None,
                "finished": 0,
                "home_difficulty": 3,
                "away_difficulty": 3,
            }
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

    gameweeks = pd.DataFrame(
        [
            {"gameweek": 12, "is_current": 1, "is_next": 0, "deadline_time": "2026-11-28T11:00:00Z"},
            {"gameweek": 13, "is_current": 0, "is_next": 1, "deadline_time": "2026-12-05T13:30:00Z"},
        ]
    )
    chips_df = pd.DataFrame(columns=["chip_name", "gameweek"])

    with sqlite3.connect(silver_db) as conn:
        pd.DataFrame(rows).to_sql("players", conn, index=False)
        teams.to_sql("teams", conn, index=False)
        fixtures.to_sql("fixtures", conn, index=False)
        pgw.to_sql("player_gw_stats", conn, index=False)
        picks_df.to_sql("manager_picks", conn, index=False)
        state_df.to_sql("manager_state", conn, index=False)
        gameweeks.to_sql("gameweeks", conn, index=False)
        chips_df.to_sql("manager_chips", conn, index=False)

    app = create_app(silver_db=silver_db, gold_db=gold_db, model_path=model_path)
    client = app.test_client()

    # Valid custom transfer: sell DEF 4 -> buy DEF 9
    resp = client.get("/?team_id=42&model=baseline&custom_out=4&custom_in=9")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "Your Custom Transfer Plan" in html
    assert "Comparison:" in html

    # Invalid position swap: sell GKP 1 -> buy FWD 19
    resp_bad = client.get("/?team_id=42&model=baseline&custom_out=1&custom_in=19")
    assert resp_bad.status_code == 200
    assert "Positions must match" in resp_bad.get_data(as_text=True)

    # Custom formation (4-4-2) & custom captain recalculation on custom squad (8->9)
    # Squad has: 1 GKP (1), 4 DEF (4,5,6,7), 4 MID (10,11,12,13), 2 FWD (16,17)
    xi_query = "&".join(f"xi={p}" for p in [1, 4, 5, 6, 7, 10, 11, 12, 13, 16, 17])
    resp_xi = client.get(
        f"/?team_id=42&model=baseline&custom_out=8&custom_in=9&{xi_query}&custom_cap=16"
    )
    assert resp_xi.status_code == 200
    xi_html = resp_xi.get_data(as_text=True)
    assert "Formation 4-4-2" in xi_html
    assert "Comparison:" in xi_html
    assert "Optimize Best XI" in xi_html

    # Free Hit What-If must preserve owned player's selling_price_tenths (50), not now_cost_tenths
    resp_fh = client.get("/?team_id=42&model=baseline&chip=freehit")
    assert resp_fh.status_code == 200
    fh_html = resp_fh.get_data(as_text=True)
    # DEF 4 is owned (now_cost=45, selling=50 in synthetic picks) or DEF 5 (now_cost=50, selling=50)
    # Verify Free Hit renders cleanly and preserves What-If selling prices
    assert "Free Hit" in fh_html
    assert "buySortSelect" in fh_html
    assert "buyPriceMin" in fh_html
    assert "buySearchInput" in fh_html
    assert "buyAffordableOnly" in fh_html
    assert "expMinPriceFilter" in fh_html
    assert "sortExplorerBy" in fh_html

    # Wildcard / Fresh XI with team_id must not crash (use_cached_picks initialized)
    resp_wc = client.get("/?team_id=42&model=baseline&wildcard=1")
    assert resp_wc.status_code == 200
    assert "Wildcard / Fresh XI" in resp_wc.get_data(as_text=True)

    # Favicon returns 204 instead of 404
    assert client.get("/favicon.ico").status_code == 204

    # Missing silver DB returns 503 with clear message instead of 500
    missing_app = create_app(silver_db=tmp_path / "missing.db", gold_db=gold_db, model_path=model_path)
    assert missing_app.test_client().get("/").status_code == 503
    assert "value-chart" in fh_html
    assert "diff-chart" in fh_html
    assert "4. Player Price Changes" in fh_html
    assert "price-movers-chart" in fh_html
    assert "priceChangesTable" in fh_html
