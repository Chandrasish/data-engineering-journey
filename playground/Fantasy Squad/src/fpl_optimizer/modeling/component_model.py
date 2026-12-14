"""Component-level FPL expected-points model (60m, Poisson goals/assists, CS, bonus)."""

from __future__ import annotations

import logging
from dataclasses import dataclass

import numpy as np
import pandas as pd
from xgboost import XGBClassifier, XGBRegressor

from fpl_optimizer.modeling.ml_model import FEATURE_COLUMNS, _compute_recency_weights

logger = logging.getLogger(__name__)

GOAL_POINTS = {"GKP": 6.0, "DEF": 6.0, "MID": 5.0, "FWD": 4.0}
CS_POINTS = {"GKP": 4.0, "DEF": 4.0, "MID": 1.0, "FWD": 0.0}


@dataclass
class ComponentXGBBundle:
    """Decomposed FPL component models assembled via official FPL scoring rules."""

    play_clf: XGBClassifier
    mins60_clf: XGBClassifier
    goals_reg: XGBRegressor
    assists_reg: XGBRegressor
    cs_clf: XGBClassifier
    bonus_reg: XGBRegressor
    saves_reg: XGBRegressor
    feature_columns: list[str]

    def predict(self, df: pd.DataFrame) -> np.ndarray:
        """Predict expected points by assembling component probabilities & expectations."""
        x = df[self.feature_columns].to_numpy(dtype=float)

        p_play = self.play_clf.predict_proba(x)[:, 1]
        p_60_cond = self.mins60_clf.predict_proba(x)[:, 1]
        p_60 = p_play * p_60_cond

        e_goals = np.clip(self.goals_reg.predict(x), 0.0, None) * p_play
        e_assists = np.clip(self.assists_reg.predict(x), 0.0, None) * p_play
        p_cs = self.cs_clf.predict_proba(x)[:, 1] * p_60
        e_bonus = np.clip(self.bonus_reg.predict(x), 0.0, None) * p_play
        e_saves = np.clip(self.saves_reg.predict(x), 0.0, None) * p_play

        positions = (
            df["position"].astype(str).tolist()
            if "position" in df.columns
            else ["MID"] * len(df)
        )
        goal_w = np.array([GOAL_POINTS.get(p, 5.0) for p in positions], dtype=float)
        cs_w = np.array([CS_POINTS.get(p, 0.0) for p in positions], dtype=float)
        is_gk = np.array([1.0 if p == "GKP" else 0.0 for p in positions], dtype=float)
        is_def_gk = np.array(
            [1.0 if p in ("GKP", "DEF") else 0.0 for p in positions], dtype=float
        )

        # Appearance points: 1 for >0 mins + 1 for >=60 mins
        pts = p_play + p_60
        pts += goal_w * e_goals + 3.0 * e_assists
        pts += cs_w * p_cs
        pts += is_gk * (e_saves / 3.0)
        pts += e_bonus

        # Approximate goals-conceded & card deduction for DEF/GKP based on opponent attack
        opp_gf = (
            df["opp_venue_roll5_gf"].to_numpy(dtype=float)
            if "opp_venue_roll5_gf" in df.columns
            else np.full(len(df), 1.2)
        )
        pts -= is_def_gk * p_play * 0.5 * np.maximum(0.0, opp_gf / 2.0)
        pts -= p_play * 0.12  # ~0.12 avg yellow/red card deduction per appearance
        return np.clip(pts, 0.0, None)


def fit_component_xgb(train_df: pd.DataFrame) -> ComponentXGBBundle:
    """Fit component-level XGBoost models with season recency weighting."""
    x_all = train_df[FEATURE_COLUMNS].to_numpy(dtype=float)
    w_all = _compute_recency_weights(train_df)

    y_play = (train_df["target_minutes"].to_numpy(dtype=float) > 0).astype(int)
    if len(np.unique(y_play)) < 2:
        y_play = y_play.copy()
        y_play[0] = 1 - y_play[0]

    play_clf = XGBClassifier(
        n_estimators=160,
        max_depth=4,
        learning_rate=0.05,
        subsample=0.8,
        colsample_bytree=0.8,
        tree_method="hist",
        random_state=42,
        n_jobs=-1,
        eval_metric="logloss",
    )
    play_clf.fit(x_all, y_play, sample_weight=w_all)

    played_mask = train_df["target_minutes"].to_numpy(dtype=float) > 0
    if not played_mask.any():
        played_mask = np.ones(len(train_df), dtype=bool)
    x_p = x_all[played_mask]
    w_p = w_all[played_mask]

    y_60 = train_df.loc[played_mask, "target_played_60"].to_numpy(dtype=int)
    if len(np.unique(y_60)) < 2:
        y_60 = y_60.copy()
        y_60[0] = 1 - y_60[0]
    mins60_clf = XGBClassifier(
        n_estimators=150,
        max_depth=4,
        learning_rate=0.05,
        subsample=0.8,
        colsample_bytree=0.8,
        tree_method="hist",
        random_state=42,
        n_jobs=-1,
        eval_metric="logloss",
    )
    mins60_clf.fit(x_p, y_60, sample_weight=w_p)

    y_goals = np.clip(train_df.loc[played_mask, "target_goals"].to_numpy(dtype=float), 0.0, None)
    goals_reg = XGBRegressor(
        n_estimators=160,
        max_depth=4,
        learning_rate=0.04,
        objective="count:poisson",
        subsample=0.8,
        colsample_bytree=0.8,
        tree_method="hist",
        random_state=42,
        n_jobs=-1,
    )
    goals_reg.fit(x_p, y_goals, sample_weight=w_p)

    y_assists = np.clip(train_df.loc[played_mask, "target_assists"].to_numpy(dtype=float), 0.0, None)
    assists_reg = XGBRegressor(
        n_estimators=160,
        max_depth=4,
        learning_rate=0.04,
        objective="count:poisson",
        subsample=0.8,
        colsample_bytree=0.8,
        tree_method="hist",
        random_state=42,
        n_jobs=-1,
    )
    assists_reg.fit(x_p, y_assists, sample_weight=w_p)

    m60_mask = train_df["target_played_60"].to_numpy(dtype=int) == 1
    if not m60_mask.any():
        m60_mask = played_mask
    y_cs = train_df.loc[m60_mask, "target_clean_sheet"].to_numpy(dtype=int)
    if len(np.unique(y_cs)) < 2:
        y_cs = y_cs.copy()
        y_cs[0] = 1 - y_cs[0]
    cs_clf = XGBClassifier(
        n_estimators=150,
        max_depth=4,
        learning_rate=0.04,
        subsample=0.8,
        colsample_bytree=0.8,
        tree_method="hist",
        random_state=42,
        n_jobs=-1,
        eval_metric="logloss",
    )
    cs_clf.fit(x_all[m60_mask], y_cs, sample_weight=w_all[m60_mask])

    y_bonus = np.clip(train_df.loc[played_mask, "target_bonus"].to_numpy(dtype=float), 0.0, None)
    bonus_reg = XGBRegressor(
        n_estimators=150,
        max_depth=4,
        learning_rate=0.04,
        subsample=0.8,
        colsample_bytree=0.8,
        tree_method="hist",
        random_state=42,
        n_jobs=-1,
    )
    bonus_reg.fit(x_p, y_bonus, sample_weight=w_p)

    # Approximate saves target via rolling saves if target_saves isn't in Gold
    y_saves = (
        train_df.loc[played_mask, "roll5_saves"].to_numpy(dtype=float)
        if "roll5_saves" in train_df.columns
        else np.zeros(len(x_p), dtype=float)
    )
    saves_reg = XGBRegressor(
        n_estimators=100,
        max_depth=3,
        learning_rate=0.05,
        tree_method="hist",
        random_state=42,
        n_jobs=-1,
    )
    saves_reg.fit(x_p, y_saves, sample_weight=w_p)

    return ComponentXGBBundle(
        play_clf=play_clf,
        mins60_clf=mins60_clf,
        goals_reg=goals_reg,
        assists_reg=assists_reg,
        cs_clf=cs_clf,
        bonus_reg=bonus_reg,
        saves_reg=saves_reg,
        feature_columns=list(FEATURE_COLUMNS),
    )


def make_walk_forward_component_predictor(retrain_every_gws: int = 5):
    """Create a causal walk-forward predict_fn for ComponentXGBBundle."""
    state: dict[str, object] = {"last_gw": None, "bundle": None}

    def _predict(train_df: pd.DataFrame, test_df: pd.DataFrame) -> np.ndarray:
        test_gw = int(test_df["gameweek"].iloc[0])
        last_gw = state["last_gw"]
        if (
            state["bundle"] is None
            or last_gw is None
            or (test_gw - int(last_gw)) >= retrain_every_gws
        ):
            logger.info("Retraining ComponentXGBBundle before GW %d...", test_gw)
            state["bundle"] = fit_component_xgb(train_df)
            state["last_gw"] = test_gw
        bundle: ComponentXGBBundle = state["bundle"]  # type: ignore[assignment]
        return bundle.predict(test_df)

    return _predict
