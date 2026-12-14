"""Unit tests for Milestone 5: Two-Stage XGBoost forecasting model."""

from __future__ import annotations

import numpy as np
import pandas as pd

from fpl_optimizer.features.build_gold import compute_player_features
from fpl_optimizer.modeling.component_model import fit_component_xgb
from fpl_optimizer.modeling.ml_model import FEATURE_COLUMNS, fit_two_stage_xgb


def test_fit_two_stage_xgb_predicts_non_negative_and_importances() -> None:
    rows = []
    for gw in range(1, 10):
        for pid in range(1, 12):
            mins = 90 if pid <= 7 else 0
            pts = (2 + (pid % 5)) if mins > 0 else 0
            rows.append(
                {
                    "season": "2025-26",
                    "gameweek": gw,
                    "player_id": pid,
                    "opponent_team_id": (pid % 4) + 1,
                    "was_home": gw % 2,
                    "minutes": mins,
                    "total_points": pts,
                    "goals_scored": 1 if (mins > 0 and pid % 3 == 0) else 0,
                    "assists": 0,
                    "clean_sheets": 1 if mins >= 60 else 0,
                    "goals_conceded": 1,
                    "saves": 0,
                    "yellow_cards": 0,
                    "red_cards": 0,
                    "bonus": 1 if pts >= 5 else 0,
                    "bps": 20 if mins > 0 else 0,
                    "influence": 15.0,
                    "creativity": 12.0,
                    "threat": 18.0,
                    "ict_index": 4.5,
                    "expected_goals": 0.3,
                    "expected_assists": 0.1,
                    "expected_goal_involvements": 0.4,
                    "expected_goals_conceded": 1.0,
                    "value_tenths": 50 + pid * 5,
                    "selected": 10000 * pid,
                }
            )
    gold = compute_player_features(pd.DataFrame(rows))
    bundle = fit_two_stage_xgb(gold)

    preds = bundle.predict(gold)
    assert len(preds) == len(gold)
    assert np.all(np.isfinite(preds))
    assert np.all(preds >= 0.0)

    p80 = bundle.predict_p80(gold)
    assert len(p80) == len(gold)
    assert np.all(np.isfinite(p80))
    assert np.all(p80 >= 0.0)

    imps = bundle.feature_importances()
    assert len(imps) == len(FEATURE_COLUMNS)
    assert set(imps["feature"]) == set(FEATURE_COLUMNS)

    comp_bundle = fit_component_xgb(gold)
    comp_preds = comp_bundle.predict(gold)
    assert len(comp_preds) == len(gold)
    assert np.all(np.isfinite(comp_preds))
    assert np.all(comp_preds >= 0.0)
