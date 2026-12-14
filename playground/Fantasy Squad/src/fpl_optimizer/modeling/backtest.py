"""Walk-forward temporal backtesting harness for FPL point predictors."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

from fpl_optimizer.optimizer.milp_solver import solve_fpl_squad

PredictFn = Callable[[pd.DataFrame, pd.DataFrame], np.ndarray]


@dataclass(frozen=True)
class BacktestReport:
    """Summary metrics from a walk-forward temporal backtest."""

    season: str
    start_gw: int
    end_gw: int
    total_predictions: int
    overall_rmse: float
    overall_mae: float
    overall_spearman: float
    per_gw: pd.DataFrame


def baseline_heuristic_predict(_train_df: pd.DataFrame, test_df: pd.DataFrame) -> np.ndarray:
    """Simple causal baseline: 65% recent 5-GW PPG + 35% season PPG, home/away nudge."""
    base = 0.65 * test_df["roll5_points"].to_numpy(dtype=float) + 0.35 * test_df[
        "season_ppg_to_date"
    ].to_numpy(dtype=float)
    home_mult = np.where(test_df["was_home"].to_numpy() == 1, 1.05, 0.95)
    return base * home_mult


def _safe_spearman(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    """Compute Spearman rank correlation safely without ConstantInputWarning."""
    if len(y_true) < 2 or np.ptp(y_true) == 0.0 or np.ptp(y_pred) == 0.0:
        return 0.0
    corr = spearmanr(y_true, y_pred).statistic
    return float(corr) if not np.isnan(corr) else 0.0


def walk_forward_backtest(
    gold_df: pd.DataFrame,
    season: str,
    predict_fn: PredictFn,
    start_gw: int = 6,
    end_gw: int = 38,
) -> BacktestReport:
    """Evaluate `predict_fn` strictly chronologically over `season` GWs [start_gw..end_gw]."""
    season_df = gold_df[gold_df["season"] == season]
    if season_df.empty:
        raise ValueError(f"No rows found in Gold table for season '{season}'.")

    available_gws = sorted(
        int(gw)
        for gw in season_df["gameweek"].unique()
        if start_gw <= int(gw) <= end_gw
    )
    if not available_gws:
        raise ValueError(f"No gameweeks in [{start_gw}, {end_gw}] for season '{season}'.")

    all_y_true: list[np.ndarray] = []
    all_y_pred: list[np.ndarray] = []
    gw_rows: list[dict[str, float | int]] = []

    for gw in available_gws:
        # Strictly causal split: prior seasons + earlier GWs in target season
        train_mask = (gold_df["season"] < season) | (
            (gold_df["season"] == season) & (gold_df["gameweek"] < gw)
        )
        test_mask = (gold_df["season"] == season) & (gold_df["gameweek"] == gw)

        train_df = gold_df[train_mask]
        test_df = gold_df[test_mask]
        if test_df.empty:
            continue

        y_true = test_df["target_points"].to_numpy(dtype=float)
        y_pred = np.asarray(predict_fn(train_df, test_df), dtype=float)

        err = y_pred - y_true
        rmse = float(np.sqrt(np.mean(err**2)))
        mae = float(np.mean(np.abs(err)))
        spearman = _safe_spearman(y_true, y_pred)

        all_y_true.append(y_true)
        all_y_pred.append(y_pred)
        gw_rows.append(
            {
                "gameweek": gw,
                "n_players": len(test_df),
                "rmse": round(rmse, 4),
                "mae": round(mae, 4),
                "spearman": round(spearman, 4),
            }
        )

    if not all_y_true:
        raise ValueError(f"No evaluation rows produced for season={season} GWs {start_gw}..{end_gw}")

    y_true_all = np.concatenate(all_y_true)
    y_pred_all = np.concatenate(all_y_pred)
    err_all = y_pred_all - y_true_all
    overall_rmse = float(np.sqrt(np.mean(err_all**2)))
    overall_mae = float(np.mean(np.abs(err_all)))
    overall_spearman = _safe_spearman(y_true_all, y_pred_all)

    return BacktestReport(
        season=season,
        start_gw=available_gws[0],
        end_gw=available_gws[-1],
        total_predictions=len(y_true_all),
        overall_rmse=round(overall_rmse, 4),
        overall_mae=round(overall_mae, 4),
        overall_spearman=round(overall_spearman, 4),
        per_gw=pd.DataFrame(gw_rows),
    )


@dataclass(frozen=True)
class SeasonSimReport:
    """Summary from a full-season MILP portfolio simulation."""

    season: str
    start_gw: int
    end_gw: int
    total_points: int
    total_hits: int
    avg_gw_points: float
    per_gw: pd.DataFrame


def simulate_season_fpl_points(
    gold_df: pd.DataFrame,
    season: str,
    predict_fn: PredictFn,
    start_gw: int = 6,
    end_gw: int = 38,
) -> SeasonSimReport:
    """Simulate a full season of weekly MILP squad & transfer decisions."""
    season_df = gold_df[gold_df["season"] == season]
    if season_df.empty:
        raise ValueError(f"No rows found in Gold table for season '{season}'.")

    available_gws = sorted(
        int(gw)
        for gw in season_df["gameweek"].unique()
        if start_gw <= int(gw) <= end_gw
    )
    if not available_gws:
        raise ValueError(f"No gameweeks in [{start_gw}, {end_gw}] for season '{season}'.")

    current_squad_ids: set[int] | None = None
    bank_tenths = 0
    free_transfers = 1
    total_points = 0
    total_hits = 0
    gw_logs: list[dict[str, int | float]] = []
    last_player_meta: dict[int, dict[str, object]] = {}

    for gw in available_gws:
        train_mask = (gold_df["season"] < season) | (
            (gold_df["season"] == season) & (gold_df["gameweek"] < gw)
        )
        test_mask = (gold_df["season"] == season) & (gold_df["gameweek"] == gw)
        train_df = gold_df[train_mask]
        test_df = gold_df[test_mask].copy()
        if len(test_df) < 15:
            continue

        # Aggregate double-gameweek rows per player_id for MILP (1 row per player)
        test_df["pred_xpts"] = np.asarray(predict_fn(train_df, test_df), dtype=float)
        pool = (
            test_df.groupby("player_id", as_index=False)
            .agg(
                position=("position", "first"),
                team_id=("opponent_team_id", "first"),
                now_cost_tenths=("value_tenths", "first"),
                xpts=("pred_xpts", "sum"),
                actual_pts=("target_points", "sum"),
            )
        )
        pool["web_name"] = pool["player_id"].astype(str)
        pool = pool[pool["position"].isin(["GKP", "DEF", "MID", "FWD"])].reset_index(drop=True)
        if len(pool) < 15:
            continue

        # Ensure team_id is spread safely if opponent_team_id proxy collides
        pool["team_id"] = pool["player_id"] % 20 + 1

        for _, pr in pool.iterrows():
            last_player_meta[int(pr["player_id"])] = pr.to_dict()

        # Carry forward any owned player missing in this GW (e.g. Blank GW) with 0 xPts
        if current_squad_ids is not None:
            present_ids = set(pool["player_id"].astype(int).tolist())
            missing_rows = []
            for pid in current_squad_ids - present_ids:
                if pid in last_player_meta:
                    stub = dict(last_player_meta[pid])
                    stub["xpts"] = 0.0
                    stub["actual_pts"] = 0.0
                    missing_rows.append(stub)
            if missing_rows:
                pool = pd.concat([pool, pd.DataFrame(missing_rows)], ignore_index=True)

        res = solve_fpl_squad(
            pool,
            current_squad_ids=current_squad_ids,
            bank_tenths=bank_tenths,
            free_transfers=free_transfers,
            total_budget_tenths=1000,
        )

        # Score actual points of Starting XI + Captain - hit penalties
        xi_ids = set(res.starting_xi["player_id"].astype(int).tolist())
        actual_map = dict(zip(pool["player_id"].astype(int), pool["actual_pts"], strict=False))
        gw_raw_pts = sum(int(actual_map.get(pid, 0)) for pid in xi_ids)
        gw_raw_pts += int(actual_map.get(res.captain_id, 0))
        gw_net_pts = gw_raw_pts - 4 * res.hits_taken

        total_points += gw_net_pts
        total_hits += res.hits_taken

        transfers_made = len(res.transfers_in) if current_squad_ids is not None else 0
        if current_squad_ids is not None:
            free_transfers = min(5, max(1, free_transfers - transfers_made + 1))

        current_squad_ids = set(res.squad["player_id"].astype(int).tolist())
        bank_tenths = res.remaining_bank_tenths

        gw_logs.append(
            {
                "gameweek": gw,
                "gw_net_pts": gw_net_pts,
                "hits_taken": res.hits_taken,
                "transfers_made": transfers_made,
                "cumulative_pts": total_points,
            }
        )

    avg_pts = total_points / len(gw_logs) if gw_logs else 0.0
    return SeasonSimReport(
        season=season,
        start_gw=available_gws[0],
        end_gw=available_gws[-1],
        total_points=total_points,
        total_hits=total_hits,
        avg_gw_points=round(avg_pts, 2),
        per_gw=pd.DataFrame(gw_logs),
    )
