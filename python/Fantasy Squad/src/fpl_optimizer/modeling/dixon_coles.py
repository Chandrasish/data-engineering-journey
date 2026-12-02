"""Dixon-Coles / Poisson team-level match scoreline & clean-sheet probability model."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy.optimize import minimize


@dataclass(frozen=True)
class DixonColesModel:
    """Team attacking/defensive strength ratings estimated via regularized Poisson MLE."""

    attack: dict[int, float]
    defense: dict[int, float]
    home_adv: float
    base_rate: float

    def predict_match(self, home_team_id: int, away_team_id: int) -> dict[str, float]:
        """Return expected goals (lambda_h, lambda_a) and clean-sheet probabilities."""
        att_h = self.attack.get(home_team_id, 0.0)
        def_h = self.defense.get(home_team_id, 0.0)
        att_a = self.attack.get(away_team_id, 0.0)
        def_a = self.defense.get(away_team_id, 0.0)

        lam_h = math.exp(self.base_rate + self.home_adv + att_h - def_a)
        lam_a = math.exp(self.base_rate + att_a - def_h)
        lam_h = max(0.2, min(4.5, lam_h))
        lam_a = max(0.2, min(4.5, lam_a))

        return {
            "lambda_home": lam_h,
            "lambda_away": lam_a,
            "home_cs_prob": math.exp(-lam_a),
            "away_cs_prob": math.exp(-lam_h),
        }


def fit_dixon_coles(finished_fixtures: pd.DataFrame, l2_reg: float = 0.5) -> DixonColesModel:
    """Fit Poisson team attack/defense ratings on finished fixtures."""
    df = finished_fixtures.dropna(subset=["home_score", "away_score"]).copy()
    if df.empty:
        return DixonColesModel(attack={}, defense={}, home_adv=0.25, base_rate=0.25)

    teams = sorted(
        set(df["home_team_id"].astype(int).tolist())
        | set(df["away_team_id"].astype(int).tolist())
    )
    t_idx = {tid: i for i, tid in enumerate(teams)}
    n = len(teams)

    h_i = df["home_team_id"].astype(int).map(t_idx).to_numpy()
    a_i = df["away_team_id"].astype(int).map(t_idx).to_numpy()
    y_h = df["home_score"].to_numpy(dtype=float)
    y_a = df["away_score"].to_numpy(dtype=float)

    def nll(theta: np.ndarray) -> float:
        att = theta[:n]
        dfn = theta[n : 2 * n]
        home_adv = theta[2 * n]
        base = theta[2 * n + 1]

        log_lam_h = np.clip(base + home_adv + att[h_i] - dfn[a_i], -3.0, 2.5)
        log_lam_a = np.clip(base + att[a_i] - dfn[h_i], -3.0, 2.5)
        lam_h = np.exp(log_lam_h)
        lam_a = np.exp(log_lam_a)

        loss = np.sum(lam_h - y_h * log_lam_h + lam_a - y_a * log_lam_a)
        reg = l2_reg * (np.sum(att**2) + np.sum(dfn**2))
        return float(loss + reg)

    x0 = np.zeros(2 * n + 2, dtype=float)
    x0[2 * n] = 0.25
    x0[2 * n + 1] = 0.25

    res = minimize(nll, x0, method="L-BFGS-B")
    theta = res.x
    att = theta[:n] - np.mean(theta[:n])
    dfn = theta[n : 2 * n] - np.mean(theta[n : 2 * n])

    return DixonColesModel(
        attack={tid: float(att[i]) for i, tid in enumerate(teams)},
        defense={tid: float(dfn[i]) for i, tid in enumerate(teams)},
        home_adv=float(theta[2 * n]),
        base_rate=float(theta[2 * n + 1]),
    )
