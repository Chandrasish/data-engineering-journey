"""Position-specific Two-Stage XGBoost expected-points (xPts) forecasting models."""

from __future__ import annotations

import logging
import math
import sqlite3
from contextlib import closing
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import (
    HistGradientBoostingClassifier,
    HistGradientBoostingRegressor,
)
from xgboost import XGBClassifier, XGBRegressor

from fpl_optimizer.config import GOLD_DIR, MODELS_DIR, SILVER_DIR
from fpl_optimizer.modeling.baseline import _availability_factor, infer_upcoming_gw
from fpl_optimizer.modeling.dixon_coles import fit_dixon_coles

logger = logging.getLogger(__name__)

POSITIONS = ("GKP", "DEF", "MID", "FWD")

# Position-specific tuned XGBoost hyperparameters (depth, min_child_weight, reg_lambda, lr, n_est)
POSITION_HYPERPARAMS: dict[str, dict[str, float | int]] = {
    "GKP": {"max_depth": 3, "min_child_weight": 15, "reg_lambda": 5.0, "learning_rate": 0.035, "n_estimators": 180},
    "DEF": {"max_depth": 4, "min_child_weight": 12, "reg_lambda": 4.0, "learning_rate": 0.035, "n_estimators": 220},
    "MID": {"max_depth": 5, "min_child_weight": 10, "reg_lambda": 3.0, "learning_rate": 0.035, "n_estimators": 240},
    "FWD": {"max_depth": 3, "min_child_weight": 12, "reg_lambda": 4.0, "learning_rate": 0.035, "n_estimators": 200},
    "GLOBAL": {"max_depth": 4, "min_child_weight": 10, "reg_lambda": 3.0, "learning_rate": 0.04, "n_estimators": 220},
}

FEATURE_COLUMNS: list[str] = [
    "was_home",
    "is_penalty_taker",
    "is_corner_taker",
    "is_fk_taker",
    "value_tenths",
    "selected",
    "roll3_minutes",
    "roll5_minutes",
    "roll3_points",
    "roll5_points",
    "season_ppg_to_date",
    "roll3_starts",
    "roll5_starts",
    "roll3_xg",
    "roll5_xg",
    "roll5_xa",
    "roll5_xgi",
    "roll5_goals",
    "roll5_assists",
    "roll5_cs",
    "roll5_gc",
    "roll5_saves",
    "roll5_bps",
    "roll5_bonus",
    "roll5_ict",
    "ewma3_points",
    "ewma3_minutes",
    "ewma3_xg",
    "ewma3_xa",
    "ewma3_xgi",
    "ewma3_ict",
    "ewma3_bps",
    "xg_overperf_5",
    "xa_overperf_5",
    "opp_roll5_gc",
    "opp_roll5_xgc",
    "opp_roll5_gf",
    "opp_venue_roll5_gc",
    "opp_venue_roll5_xgc",
    "opp_venue_roll5_gf",
    "imp_win_prob",
    "imp_draw_prob",
    "imp_loss_prob",
    "imp_over25_prob",
    "prev_us_npxg_p90",
    "prev_us_shots_p90",
    "prev_us_kp_p90",
    "prev_us_xgchain_p90",
    "is_cold_start",
    "prev_season_ppg",
    "days_since_last_gw",
    "teammate_pos_injured",
]


@dataclass
class _PositionSubModel:
    """Stage-1 appearance ensemble + Stage-2 conditional points & p80 upside ensemble."""

    play_clf: XGBClassifier
    pts_reg: XGBRegressor
    feature_columns: list[str]
    hgb_clf: HistGradientBoostingClassifier | None = None
    hgb_reg: HistGradientBoostingRegressor | None = None
    q80_reg: XGBRegressor | None = None
    xgb_weight: float = 0.60

    def predict(self, x: np.ndarray) -> np.ndarray:
        p_xgb = self.play_clf.predict_proba(x)[:, 1]
        if self.hgb_clf is not None:
            p_hgb = self.hgb_clf.predict_proba(x)[:, 1]
            p_play = self.xgb_weight * p_xgb + (1.0 - self.xgb_weight) * p_hgb
        else:
            p_play = p_xgb

        y_xgb = np.clip(self.pts_reg.predict(x), 0.0, None)
        if self.hgb_reg is not None:
            y_hgb = np.clip(self.hgb_reg.predict(x), 0.0, None)
            pts_if_play = self.xgb_weight * y_xgb + (1.0 - self.xgb_weight) * y_hgb
        else:
            pts_if_play = y_xgb
        return p_play * pts_if_play

    def predict_p80(self, x: np.ndarray) -> np.ndarray:
        """Predict 80th-percentile upside points (scaled by appearance probability)."""
        p_play = self.play_clf.predict_proba(x)[:, 1]
        if self.q80_reg is not None:
            q80 = np.clip(self.q80_reg.predict(x), 0.0, None)
            return p_play * q80
        return self.predict(x) * 1.35


@dataclass
class TwoStageXGBBundle:
    """Position-specific Two-Stage XGBoost + HGB + optional Component blend."""

    global_model: _PositionSubModel
    position_models: dict[str, _PositionSubModel] = field(default_factory=dict)
    feature_columns: list[str] = field(default_factory=lambda: list(FEATURE_COLUMNS))
    component_model: object | None = None
    component_weight: float = 0.50

    def predict(self, df: pd.DataFrame) -> np.ndarray:
        """Predict expected points routing each row to its position-specific model."""
        x_all = df[self.feature_columns].to_numpy(dtype=float)
        preds = np.zeros(len(df), dtype=float)

        if "position" not in df.columns or not self.position_models:
            preds = self.global_model.predict(x_all)
        else:
            pos_series = df["position"].astype(str)
            handled = np.zeros(len(df), dtype=bool)
            for pos, sub_model in self.position_models.items():
                mask = (pos_series == pos).to_numpy()
                if mask.any():
                    preds[mask] = sub_model.predict(x_all[mask])
                    handled |= mask

            if (~handled).any():
                preds[~handled] = self.global_model.predict(x_all[~handled])

        if self.component_model is not None:
            comp_preds = self.component_model.predict(df)  # type: ignore[attr-defined]
            preds = (1.0 - self.component_weight) * preds + self.component_weight * comp_preds
        return preds

    def predict_p80(self, df: pd.DataFrame) -> np.ndarray:
        """Predict 80th-percentile upside points per row."""
        x_all = df[self.feature_columns].to_numpy(dtype=float)
        if "position" not in df.columns or not self.position_models:
            return self.global_model.predict_p80(x_all)
        preds = np.zeros(len(df), dtype=float)
        pos_series = df["position"].astype(str)
        handled = np.zeros(len(df), dtype=bool)
        for pos, sub_model in self.position_models.items():
            mask = (pos_series == pos).to_numpy()
            if mask.any():
                preds[mask] = sub_model.predict_p80(x_all[mask])
                handled |= mask
        if (~handled).any():
            preds[~handled] = self.global_model.predict_p80(x_all[~handled])
        return preds

    def feature_importances(self) -> pd.DataFrame:
        """Return feature importances from the global model (or averaged across positions)."""
        return pd.DataFrame(
            {
                "feature": self.feature_columns,
                "play_clf_importance": self.global_model.play_clf.feature_importances_,
                "pts_reg_importance": self.global_model.pts_reg.feature_importances_,
            }
        ).sort_values("pts_reg_importance", ascending=False, ignore_index=True)


def _compute_recency_weights(df: pd.DataFrame, decay_per_season: float = 0.85) -> np.ndarray:
    """Assign higher training weights to recent seasons (decay_per_season ** age)."""
    if "season" not in df.columns or df.empty:
        return np.ones(len(df), dtype=float)
    years = (
        df["season"]
        .astype(str)
        .str.slice(0, 4)
        .apply(lambda s: int(s) if s.isdigit() else 2025)
        .to_numpy(dtype=int)
    )
    max_year = int(years.max())
    return np.power(decay_per_season, np.maximum(0, max_year - years))


def _fit_submodel(
    train_df: pd.DataFrame,
    feature_cols: list[str],
    pos_key: str = "GLOBAL",
) -> _PositionSubModel:
    params = POSITION_HYPERPARAMS.get(pos_key, POSITION_HYPERPARAMS["GLOBAL"])
    x_all = train_df[feature_cols].to_numpy(dtype=float)
    y_played = (train_df["target_minutes"].to_numpy(dtype=float) > 0).astype(int)
    weights_all = _compute_recency_weights(train_df)

    # Guard against single-class edge cases in tiny synthetic test fixtures
    if len(np.unique(y_played)) < 2:
        y_played = y_played.copy()
        y_played[0] = 1 - y_played[0]

    play_clf = XGBClassifier(
        n_estimators=180,
        max_depth=int(params["max_depth"]),
        min_child_weight=int(params["min_child_weight"]),
        learning_rate=0.05,
        subsample=0.8,
        colsample_bytree=0.8,
        tree_method="hist",
        random_state=42,
        n_jobs=-1,
        eval_metric="logloss",
    )
    play_clf.fit(x_all, y_played, sample_weight=weights_all)

    played_mask = (train_df["target_minutes"].to_numpy(dtype=float) > 0)
    if not played_mask.any():
        played_mask = np.ones(len(train_df), dtype=bool)

    x_played = x_all[played_mask]
    y_pts = train_df.loc[played_mask, "target_points"].to_numpy(dtype=float)
    weights_played = weights_all[played_mask]

    pts_reg = XGBRegressor(
        n_estimators=int(params["n_estimators"]),
        max_depth=int(params["max_depth"]),
        min_child_weight=int(params["min_child_weight"]),
        learning_rate=float(params["learning_rate"]),
        subsample=0.8,
        colsample_bytree=0.8,
        reg_lambda=float(params["reg_lambda"]),
        tree_method="hist",
        random_state=42,
        n_jobs=-1,
    )
    pts_reg.fit(x_played, y_pts, sample_weight=weights_played)

    hgb_clf = HistGradientBoostingClassifier(
        max_iter=150,
        max_depth=5,
        learning_rate=0.05,
        l2_regularization=1.0,
        random_state=42,
    )
    hgb_clf.fit(x_all, y_played, sample_weight=weights_all)

    hgb_reg = HistGradientBoostingRegressor(
        max_iter=180,
        max_depth=5,
        learning_rate=0.04,
        l2_regularization=2.0,
        random_state=42,
    )
    hgb_reg.fit(x_played, y_pts, sample_weight=weights_played)

    q80_reg = XGBRegressor(
        n_estimators=160,
        max_depth=int(params["max_depth"]),
        min_child_weight=int(params["min_child_weight"]),
        learning_rate=0.05,
        objective="reg:quantileerror",
        quantile_alpha=0.80,
        subsample=0.8,
        colsample_bytree=0.8,
        tree_method="hist",
        random_state=42,
        n_jobs=-1,
    )
    q80_reg.fit(x_played, y_pts, sample_weight=weights_played)

    return _PositionSubModel(
        play_clf=play_clf,
        pts_reg=pts_reg,
        feature_columns=feature_cols,
        hgb_clf=hgb_clf,
        hgb_reg=hgb_reg,
        q80_reg=q80_reg,
    )


def fit_two_stage_xgb(
    train_df: pd.DataFrame, include_components: bool = True
) -> TwoStageXGBBundle:
    """Fit global + position-specific Two-Stage models + optional Component blend."""
    from fpl_optimizer.modeling.component_model import fit_component_xgb

    global_model = _fit_submodel(train_df, list(FEATURE_COLUMNS), pos_key="GLOBAL")
    position_models: dict[str, _PositionSubModel] = {}

    if "position" in train_df.columns:
        for pos in POSITIONS:
            pos_df = train_df[train_df["position"] == pos]
            if len(pos_df) >= 200:
                position_models[pos] = _fit_submodel(pos_df, list(FEATURE_COLUMNS), pos_key=pos)

    comp_model = fit_component_xgb(train_df) if include_components else None
    return TwoStageXGBBundle(
        global_model=global_model,
        position_models=position_models,
        feature_columns=list(FEATURE_COLUMNS),
        component_model=comp_model,
    )


def make_walk_forward_xgb_predictor(retrain_every_gws: int = 5):
    """Create a causal walk-forward predict_fn that retrains every `retrain_every_gws` GWs."""
    state: dict[str, object] = {"last_gw": None, "bundle": None}

    def _predict(train_df: pd.DataFrame, test_df: pd.DataFrame) -> np.ndarray:
        test_gw = int(test_df["gameweek"].iloc[0])
        last_gw = state["last_gw"]
        if (
            state["bundle"] is None
            or last_gw is None
            or (test_gw - int(last_gw)) >= retrain_every_gws
        ):
            logger.info(
                "Retraining Position-Specific XGBBundle before GW %d (%d rows)...",
                test_gw,
                len(train_df),
            )
            state["bundle"] = fit_two_stage_xgb(train_df)
            state["last_gw"] = test_gw

        bundle: TwoStageXGBBundle = state["bundle"]  # type: ignore[assignment]
        return bundle.predict(test_df)

    return _predict


def train_and_save_model(
    gold_db: Path = GOLD_DIR / "gold.db",
    models_root: Path = MODELS_DIR,
) -> tuple[Path, pd.DataFrame]:
    """Train position-specific TwoStageXGBBundle on Gold features and save to disk."""
    if not gold_db.exists():
        raise FileNotFoundError(f"Gold DB not found at {gold_db}. Run `build-gold` first.")

    with closing(sqlite3.connect(gold_db)) as conn:
        gold_df = pd.read_sql("SELECT * FROM gold_player_features", conn)

    bundle = fit_two_stage_xgb(gold_df)
    models_root.mkdir(parents=True, exist_ok=True)
    model_path = models_root / "fpl_xgb_bundle.joblib"
    joblib.dump(bundle, model_path)
    logger.info(
        "Saved TwoStageXGBBundle (%d position models) to %s",
        len(bundle.position_models),
        model_path,
    )
    return model_path, bundle.feature_importances()


def _strength_to_1x2_probs(home_strength: float, away_strength: float) -> tuple[float, float, float]:
    """Estimate (home_win, draw, away_win) probabilities from FPL team strength ratings."""
    diff = (home_strength - away_strength) / 150.0 + 0.25  # +0.25 home advantage
    p_draw = 0.27 * math.exp(-0.35 * (diff**2))
    rem = 1.0 - p_draw
    p_home = rem / (1.0 + math.exp(-diff * 1.4))
    p_away = rem - p_home
    return p_home, p_draw, p_away


@lru_cache(maxsize=4)
def _load_bundle_cached(model_path_str: str, mtime: float) -> TwoStageXGBBundle:
    """Load and cache a trained TwoStageXGBBundle keyed by file path and mtime."""
    _ = mtime
    return joblib.load(model_path_str)


def project_ml_xpts(
    silver_db: Path = SILVER_DIR / "fpl.db",
    gold_db: Path = GOLD_DIR / "gold.db",
    model_path: Path = MODELS_DIR / "fpl_xgb_bundle.joblib",
    target_gw: int | None = None,
    horizon: int = 1,
    decay: float = 0.90,
) -> tuple[int, pd.DataFrame]:
    """Generate ML-based expected points for `target_gw` and a multi-GW `horizon`."""
    if not model_path.exists():
        raise FileNotFoundError(f"Trained model not found at {model_path}. Run `train` first.")

    bundle: TwoStageXGBBundle = _load_bundle_cached(str(model_path), model_path.stat().st_mtime)

    with closing(sqlite3.connect(silver_db)) as conn:
        players = pd.read_sql("SELECT * FROM players", conn)
        teams = pd.read_sql("SELECT * FROM teams", conn)
        fixtures = pd.read_sql("SELECT * FROM fixtures", conn)
        silver_tables = {
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        live_odds_df = (
            pd.read_sql("SELECT * FROM live_match_odds", conn)
            if "live_match_odds" in silver_tables
            else pd.DataFrame()
        )
        current_season = str(players["season"].iloc[0])
        if target_gw is None:
            target_gw = infer_upcoming_gw(conn, season=current_season)

    with closing(sqlite3.connect(gold_db)) as conn:
        season_gold = pd.read_sql(
            "SELECT * FROM gold_player_features "
            "WHERE season = ? AND gameweek < ? "
            "ORDER BY player_id, gameweek",
            conn,
            params=(current_season, int(target_gw)),
        )

    season_fixtures = fixtures[fixtures["season"] == current_season].copy()

    latest_player_feats = (
        season_gold.groupby("player_id", as_index=False).last()
        if not season_gold.empty
        else pd.DataFrame(columns=["player_id", *FEATURE_COLUMNS])
    )

    opp_feats = (
        season_gold.sort_values(["opponent_team_id", "gameweek"])
        .groupby("opponent_team_id", as_index=False)[
            ["opp_roll5_gc", "opp_roll5_xgc", "opp_roll5_gf"]
        ]
        .last()
        if not season_gold.empty
        else pd.DataFrame(
            columns=["opponent_team_id", "opp_roll5_gc", "opp_roll5_xgc", "opp_roll5_gf"]
        )
    )
    opp_map = opp_feats.set_index("opponent_team_id").to_dict(orient="index")

    opp_venue_feats = (
        season_gold.sort_values(["opponent_team_id", "was_home", "gameweek"])
        .groupby(["opponent_team_id", "was_home"], as_index=False)[
            ["opp_venue_roll5_gc", "opp_venue_roll5_xgc", "opp_venue_roll5_gf"]
        ]
        .last()
        if not season_gold.empty and "opp_venue_roll5_gc" in season_gold.columns
        else pd.DataFrame()
    )
    opp_venue_map = (
        opp_venue_feats.set_index(["opponent_team_id", "was_home"]).to_dict(orient="index")
        if not opp_venue_feats.empty
        else {}
    )

    team_strength_map = teams.set_index("team_id").to_dict(orient="index")
    dc_model = fit_dixon_coles(season_fixtures[season_fixtures["finished"] == 1])
    df = players.merge(teams[["team_id", "short_name"]], on="team_id", how="left")

    dynamic_cols = {
        "was_home",
        "is_penalty_taker",
        "is_corner_taker",
        "is_fk_taker",
        "value_tenths",
        "selected",
        "is_cold_start",
        "days_since_last_gw",
        "teammate_pos_injured",
        "opp_roll5_gc",
        "opp_roll5_xgc",
        "opp_roll5_gf",
        "opp_venue_roll5_gc",
        "opp_venue_roll5_xgc",
        "opp_venue_roll5_gf",
        "imp_win_prob",
        "imp_draw_prob",
        "imp_loss_prob",
        "imp_over25_prob",
    }
    player_feat_cols = [c for c in FEATURE_COLUMNS if c not in dynamic_cols]
    available_cols = [c for c in player_feat_cols if c in latest_player_feats.columns]
    df = df.merge(
        latest_player_feats[["player_id", *available_cols]],
        on="player_id",
        how="left",
    )
    for col in player_feat_cols:
        if col not in df.columns:
            df[col] = 0.0
        else:
            df[col] = df[col].fillna(0.0)

    df["is_penalty_taker"] = (df["penalties_order"] == 1).astype(float)
    df["is_corner_taker"] = (df["corners_order"] == 1).astype(float)
    df["is_fk_taker"] = (df["direct_freekicks_order"] == 1).astype(float)
    df["value_tenths"] = df["now_cost_tenths"].astype(float)
    df["selected"] = (df["selected_by_percent"].astype(float) * 100_000.0).fillna(0.0)
    df["is_cold_start"] = (df["roll3_minutes"] == 0).astype(float)
    df["days_since_last_gw"] = 7.0

    # Teammate injury cascade: count injured/doubtful players in same (team_id, position)
    inj_mask = df["status"].isin(["i", "s", "d"])
    inj_counts = (
        df[inj_mask]
        .groupby(["team_id", "position"])["player_id"]
        .count()
        .to_dict()
    )
    df["teammate_pos_injured"] = [
        float(
            max(
                0,
                inj_counts.get((int(tid), str(pos)), 0)
                - (1 if str(st) in ("i", "s", "d") else 0),
            )
        )
        for tid, pos, st in zip(df["team_id"], df["position"], df["status"], strict=False)
    ]
    df["availability"] = [
        _availability_factor(str(st), ch)
        for st, ch in zip(df["status"], df["chance_of_playing_next_round"], strict=False)
    ]

    horizon = max(1, horizon)
    gw_range = range(target_gw, target_gw + horizon)
    horizon_fixtures = season_fixtures[season_fixtures["gameweek"].isin(gw_range)]

    batch_meta: list[tuple[int, int]] = []
    batch_rows: list[dict[str, object]] = []
    gw0_counts = np.zeros(len(df), dtype=int)

    live_odds_map: dict[tuple[str, str], tuple[float, float, float, float]] = {}
    if not live_odds_df.empty:
        for _, lr in live_odds_df.iterrows():
            live_odds_map[(str(lr["home_short"]), str(lr["away_short"]))] = (
                float(lr["imp_home_win"]),
                float(lr["imp_draw"]),
                float(lr["imp_away_win"]),
                float(lr.get("imp_over25_prob", 0.52)),
            )

    # Map (gw, team_id) -> list of (opp_id, was_home, win_p, draw_p, loss_p, o25_p)
    team_matchups_by_gw: dict[tuple[int, int], list[tuple[int, int, float, float, float, float]]] = {}
    for _, fx in horizon_fixtures.iterrows():
        gw_num = int(fx["gameweek"])
        h_id = int(fx["home_team_id"])
        a_id = int(fx["away_team_id"])
        h_short = str(team_strength_map.get(h_id, {}).get("short_name", ""))
        a_short = str(team_strength_map.get(a_id, {}).get("short_name", ""))
        if (h_short, a_short) in live_odds_map:
            p_h, p_d, p_a, p_o25 = live_odds_map[(h_short, a_short)]
        else:
            h_str = float(team_strength_map.get(h_id, {}).get("strength_overall_home", 1100))
            a_str = float(team_strength_map.get(a_id, {}).get("strength_overall_away", 1100))
            p_h, p_d, p_a = _strength_to_1x2_probs(h_str, a_str)
            dc_m = dc_model.predict_match(h_id, a_id)
            lam_tot = dc_m["lambda_home"] + dc_m["lambda_away"]
            p_o25 = 1.0 - math.exp(-lam_tot) * (1.0 + lam_tot + 0.5 * (lam_tot**2))
        team_matchups_by_gw.setdefault((gw_num, h_id), []).append((a_id, 1, p_h, p_d, p_a, p_o25))
        team_matchups_by_gw.setdefault((gw_num, a_id), []).append((h_id, 0, p_a, p_d, p_h, p_o25))

    for idx, base_dict in enumerate(df.to_dict(orient="records")):
        tid = int(base_dict["team_id"])
        gw0_matchups = team_matchups_by_gw.get((target_gw, tid), [])
        gw0_counts[idx] = len(gw0_matchups)
        if float(base_dict["availability"]) == 0.0:
            continue

        for step, gw_num in enumerate(gw_range):
            for opp_id, was_home, win_p, draw_p, loss_p, o25_p in team_matchups_by_gw.get((gw_num, tid), []):
                opp = opp_map.get(opp_id, {})
                opp_v = opp_venue_map.get((opp_id, was_home), {})
                feat_row = dict(base_dict)
                feat_row["_opp_id"] = int(opp_id)
                feat_row["was_home"] = float(was_home)
                feat_row["opp_roll5_gc"] = float(opp.get("opp_roll5_gc", 1.2))
                feat_row["opp_roll5_xgc"] = float(opp.get("opp_roll5_xgc", 1.2))
                feat_row["opp_roll5_gf"] = float(opp.get("opp_roll5_gf", 1.2))
                feat_row["opp_venue_roll5_gc"] = float(
                    opp_v.get("opp_venue_roll5_gc", feat_row["opp_roll5_gc"])
                )
                feat_row["opp_venue_roll5_xgc"] = float(
                    opp_v.get("opp_venue_roll5_xgc", feat_row["opp_roll5_xgc"])
                )
                feat_row["opp_venue_roll5_gf"] = float(
                    opp_v.get("opp_venue_roll5_gf", feat_row["opp_roll5_gf"])
                )
                feat_row["imp_win_prob"] = win_p
                feat_row["imp_draw_prob"] = draw_p
                feat_row["imp_loss_prob"] = loss_p
                feat_row["imp_over25_prob"] = o25_p
                batch_rows.append(feat_row)
                batch_meta.append((int(idx), step))

    gw0_xpts = np.zeros(len(df), dtype=float)
    gw0_p80 = np.zeros(len(df), dtype=float)
    horizon_xpts = np.zeros(len(df), dtype=float)

    if batch_rows:
        batch_df = pd.DataFrame(batch_rows)
        preds = bundle.predict(batch_df)
        p80_preds = bundle.predict_p80(batch_df)
        avail = df["availability"].to_numpy(dtype=float)

        # Apply subtle Dixon-Coles team-consistent clean-sheet calibration for GKP/DEF
        dc_cs_adjust = np.zeros(len(batch_rows), dtype=float)
        for i_row, b_row in enumerate(batch_rows):
            pos_str = str(b_row.get("position", ""))
            if pos_str in ("GKP", "DEF"):
                tid_b = int(b_row["team_id"])
                opp_b = int(b_row["_opp_id"])
                is_h_b = int(b_row["was_home"]) == 1
                dc_pred = dc_model.predict_match(
                    tid_b if is_h_b else opp_b,
                    opp_b if is_h_b else tid_b,
                )
                cs_p = dc_pred["home_cs_prob"] if is_h_b else dc_pred["away_cs_prob"]
                # Adjust by +4*(cs_p - 0.28) * 0.25 (gentle 25% team-level CS anchor)
                dc_cs_adjust[i_row] = 0.25 * 4.0 * (cs_p - 0.28)

        for (p_idx, step), pred_val, p80_val, cs_adj in zip(
            batch_meta, preds, p80_preds, dc_cs_adjust, strict=False
        ):
            adj = max(0.0, float(pred_val) + float(cs_adj)) * avail[p_idx]
            adj_p80 = max(adj, float(p80_val) + float(cs_adj)) * avail[p_idx]
            if step == 0:
                gw0_xpts[p_idx] += adj
                gw0_p80[p_idx] += adj_p80
            horizon_xpts[p_idx] += (decay**step) * adj

    df["num_fixtures"] = gw0_counts
    df["xpts"] = np.round(gw0_xpts, 3)
    df["xpts_p80"] = np.round(gw0_p80, 3)
    df["upside"] = np.round(np.maximum(0.0, gw0_p80 - gw0_xpts), 3)
    df["horizon_xpts"] = np.round(horizon_xpts, 3)
    df["ownership_pct"] = df["selected_by_percent"].astype(float).fillna(0.0)

    cols = [
        "player_id",
        "web_name",
        "team_id",
        "short_name",
        "position",
        "now_cost_tenths",
        "status",
        "availability",
        "num_fixtures",
        "ownership_pct",
        "xpts",
        "xpts_p80",
        "upside",
        "horizon_xpts",
    ]
    return target_gw, df[cols].sort_values("horizon_xpts", ascending=False).reset_index(drop=True)
