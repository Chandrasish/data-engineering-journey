"""Unit tests for Milestone 4: Gold feature store (zero leakage) & walk-forward backtest."""

from __future__ import annotations

import numpy as np
import pandas as pd

from fpl_optimizer.features.build_gold import compute_player_features
from fpl_optimizer.modeling.backtest import baseline_heuristic_predict, walk_forward_backtest


def _make_pgw_sample() -> pd.DataFrame:
    rows = []
    for gw in range(1, 7):
        for pid, opp in [(10, 2), (20, 1)]:
            rows.append(
                {
                    "season": "2025-26",
                    "gameweek": gw,
                    "player_id": pid,
                    "opponent_team_id": opp,
                    "was_home": gw % 2,
                    "minutes": 90,
                    "total_points": 2 + gw,
                    "goals_scored": 1 if gw % 2 == 0 else 0,
                    "assists": 0,
                    "clean_sheets": 1 if gw % 3 == 0 else 0,
                    "goals_conceded": 1,
                    "saves": 0,
                    "yellow_cards": 0,
                    "red_cards": 0,
                    "bonus": 1,
                    "bps": 25,
                    "influence": 20.0,
                    "creativity": 15.0,
                    "threat": 30.0,
                    "ict_index": 6.5,
                    "expected_goals": 0.4,
                    "expected_assists": 0.2,
                    "expected_goal_involvements": 0.6,
                    "expected_goals_conceded": 1.0,
                    "value_tenths": 80,
                    "selected": 100000,
                }
            )
    return pd.DataFrame(rows)


def test_compute_player_features_has_no_future_leakage() -> None:
    pgw_orig = _make_pgw_sample()
    pgw_mut = pgw_orig.copy()

    # Mutate GW 4 outcomes dramatically
    mask = (pgw_mut["player_id"] == 10) & (pgw_mut["gameweek"] == 4)
    pgw_mut.loc[mask, "total_points"] = 999
    pgw_mut.loc[mask, "expected_goals"] = 99.0
    pgw_mut.loc[mask, "goals_scored"] = 10

    feat_orig = compute_player_features(pgw_orig)
    feat_mut = compute_player_features(pgw_mut)

    feature_cols = [c for c in feat_orig.columns if not c.startswith("target_")]

    # GWs 1..4 for ALL players must be 100% identical (no same-GW or future leakage)
    pre_orig = feat_orig[feat_orig["gameweek"] <= 4][feature_cols].reset_index(drop=True)
    pre_mut = feat_mut[feat_mut["gameweek"] <= 4][feature_cols].reset_index(drop=True)
    pd.testing.assert_frame_equal(pre_orig, pre_mut)

    # GW 5 for player 10 MUST reflect GW 4's mutated stats
    gw5_orig = feat_orig[(feat_orig["player_id"] == 10) & (feat_orig["gameweek"] == 5)]
    gw5_mut = feat_mut[(feat_mut["player_id"] == 10) & (feat_mut["gameweek"] == 5)]
    assert gw5_mut["roll3_points"].iloc[0] > gw5_orig["roll3_points"].iloc[0]


def test_walk_forward_backtest_chronological_splits() -> None:
    pgw = _make_pgw_sample()
    gold = compute_player_features(pgw)

    seen_max_train_gw: list[tuple[int, int]] = []

    def checking_predict(train_df: pd.DataFrame, test_df: pd.DataFrame) -> np.ndarray:
        test_gw = int(test_df["gameweek"].iloc[0])
        if not train_df.empty:
            max_train_gw = int(train_df["gameweek"].max())
            seen_max_train_gw.append((test_gw, max_train_gw))
            assert max_train_gw < test_gw
        return baseline_heuristic_predict(train_df, test_df)

    report = walk_forward_backtest(
        gold, season="2025-26", predict_fn=checking_predict, start_gw=3, end_gw=6
    )
    assert report.start_gw == 3
    assert report.end_gw == 6
    assert report.total_predictions == 8
    assert report.overall_rmse >= 0.0
    assert seen_max_train_gw == [(3, 2), (4, 3), (5, 4), (6, 5)]
