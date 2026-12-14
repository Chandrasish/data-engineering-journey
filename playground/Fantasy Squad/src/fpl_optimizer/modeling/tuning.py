"""Automated walk-forward hyperparameter tuning and probability calibration."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.isotonic import IsotonicRegression
from xgboost import XGBRegressor

from fpl_optimizer.config import MODELS_DIR
from fpl_optimizer.modeling.ml_model import (
    FEATURE_COLUMNS,
    POSITIONS,
    _compute_recency_weights,
)

logger = logging.getLogger(__name__)


def calibrate_probabilities(
    raw_probs: np.ndarray,
    y_true_binary: np.ndarray,
) -> IsotonicRegression:
    """Fit an isotonic probability calibrator mapping raw classifier scores -> true frequencies."""
    iso = IsotonicRegression(out_of_bounds="clip", y_min=0.0, y_max=1.0)
    iso.fit(raw_probs, y_true_binary)
    return iso


def tune_position_hyperparameters(
    gold_df: pd.DataFrame,
    val_season: str = "2025-26",
    models_root: Path = MODELS_DIR,
) -> dict[str, dict[str, float | int]]:
    """Run a fast chronological grid/random search per position on `val_season`."""
    train_df = gold_df[gold_df["season"] < val_season]
    val_df = gold_df[gold_df["season"] == val_season]
    if train_df.empty or val_df.empty:
        raise ValueError(f"Need both prior seasons and '{val_season}' in Gold DB to tune.")

    candidates = [
        {"max_depth": 3, "min_child_weight": 15, "reg_lambda": 5.0, "learning_rate": 0.035, "n_estimators": 180},
        {"max_depth": 4, "min_child_weight": 12, "reg_lambda": 4.0, "learning_rate": 0.035, "n_estimators": 220},
        {"max_depth": 5, "min_child_weight": 10, "reg_lambda": 3.0, "learning_rate": 0.035, "n_estimators": 240},
        {"max_depth": 4, "min_child_weight": 20, "reg_lambda": 6.0, "learning_rate": 0.03, "n_estimators": 220},
    ]

    best_by_pos: dict[str, dict[str, float | int]] = {}
    for pos in POSITIONS:
        tr_p = train_df[(train_df["position"] == pos) & (train_df["target_minutes"] > 0)]
        va_p = val_df[(val_df["position"] == pos) & (val_df["target_minutes"] > 0)]
        if len(tr_p) < 100 or len(va_p) < 20:
            continue

        x_tr = tr_p[FEATURE_COLUMNS].to_numpy(dtype=float)
        y_tr = tr_p["target_points"].to_numpy(dtype=float)
        w_tr = _compute_recency_weights(tr_p)
        x_va = va_p[FEATURE_COLUMNS].to_numpy(dtype=float)
        y_va = va_p["target_points"].to_numpy(dtype=float)

        best_rmse = float("inf")
        best_cfg = candidates[0]
        for cfg in candidates:
            reg = XGBRegressor(
                n_estimators=int(cfg["n_estimators"]),
                max_depth=int(cfg["max_depth"]),
                min_child_weight=int(cfg["min_child_weight"]),
                learning_rate=float(cfg["learning_rate"]),
                reg_lambda=float(cfg["reg_lambda"]),
                subsample=0.8,
                colsample_bytree=0.8,
                tree_method="hist",
                random_state=42,
                n_jobs=-1,
            )
            reg.fit(x_tr, y_tr, sample_weight=w_tr)
            preds = np.clip(reg.predict(x_va), 0.0, None)
            rmse = float(np.sqrt(np.mean((preds - y_va) ** 2)))
            if rmse < best_rmse:
                best_rmse = rmse
                best_cfg = cfg

        best_by_pos[pos] = dict(best_cfg)
        logger.info("Tuned %s best RMSE=%.4f -> %s", pos, best_rmse, best_cfg)

    models_root.mkdir(parents=True, exist_ok=True)
    out_path = models_root / "tuned_params.json"
    out_path.write_text(json.dumps(best_by_pos, indent=2), encoding="utf-8")
    return best_by_pos
