"""Unit tests for historical Football-Data & live The Odds API integration."""

from __future__ import annotations

import json
from pathlib import Path

import httpx

from fpl_optimizer.ingestion.odds import (
    devig_1x2_odds,
    ingest_live_epl_odds,
    parse_live_odds_payload,
)


def test_devig_1x2_odds_sums_to_one() -> None:
    p_h, p_d, p_a = devig_1x2_odds(2.0, 3.5, 4.0)
    assert abs((p_h + p_d + p_a) - 1.0) < 1e-9
    assert p_h > p_d > p_a


def test_ingest_and_parse_live_epl_odds(tmp_path: Path) -> None:
    sample_payload = [
        {
            "commence_time": "2026-12-05T15:00:00Z",
            "home_team": "Arsenal",
            "away_team": "Manchester City",
            "bookmakers": [
                {
                    "key": "bet365",
                    "markets": [
                        {
                            "key": "h2h",
                            "outcomes": [
                                {"name": "Arsenal", "price": 2.40},
                                {"name": "Draw", "price": 3.40},
                                {"name": "Manchester City", "price": 2.90},
                            ],
                        }
                    ],
                }
            ],
        }
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        assert "apiKey=test_key" in str(request.url)
        return httpx.Response(200, json=sample_payload)

    out_path = ingest_live_epl_odds(
        api_key="test_key",
        bronze_root=tmp_path,
        transport=httpx.MockTransport(handler),
    )
    assert out_path.exists()

    df = parse_live_odds_payload(json.loads(out_path.read_text(encoding="utf-8")))
    assert len(df) == 1
    assert df.iloc[0]["home_short"] == "ARS"
    assert df.iloc[0]["away_short"] == "MCI"
    assert abs(df.iloc[0]["imp_home_win"] + df.iloc[0]["imp_draw"] + df.iloc[0]["imp_away_win"] - 1.0) < 0.002
