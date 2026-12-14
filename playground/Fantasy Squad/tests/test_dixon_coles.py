"""Unit tests for the Dixon-Coles match scoreline & clean-sheet model."""

from __future__ import annotations

import pandas as pd

from fpl_optimizer.modeling.dixon_coles import fit_dixon_coles


def test_dixon_coles_ranks_strong_attack_and_defense() -> None:
    # Team 1 consistently wins 3-0; Team 2 consistently loses 0-3
    rows = []
    for _ in range(6):
        rows.append({"home_team_id": 1, "away_team_id": 2, "home_score": 3, "away_score": 0})
        rows.append({"home_team_id": 2, "away_team_id": 1, "home_score": 0, "away_score": 3})

    dc = fit_dixon_coles(pd.DataFrame(rows))
    pred = dc.predict_match(home_team_id=1, away_team_id=2)
    assert pred["lambda_home"] > pred["lambda_away"]
    assert pred["home_cs_prob"] > pred["away_cs_prob"]
