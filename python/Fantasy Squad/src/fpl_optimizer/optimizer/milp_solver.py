"""Exact MILP solver for FPL squad selection, transfers, starting XI, and captaincy."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import csc_matrix

from fpl_optimizer.config import (
    DEFAULT_BUDGET_TENTHS,
    MAX_PLAYERS_PER_CLUB,
    SQUAD_POSITION_COUNTS,
    XI_MIN_POSITION_COUNTS,
)


@dataclass(frozen=True)
class OptimizationResult:
    """Structured output from the FPL MILP solver."""

    squad: pd.DataFrame
    starting_xi: pd.DataFrame
    bench: pd.DataFrame
    captain_id: int
    vice_captain_id: int
    transfers_in: pd.DataFrame
    transfers_out: pd.DataFrame
    hits_taken: int
    net_xpts: float
    starting_xi_xpts: float
    horizon_squad_xpts: float
    remaining_bank_tenths: int


def solve_fpl_squad(
    players_df: pd.DataFrame,
    current_squad_ids: set[int] | None = None,
    selling_prices_tenths: dict[int, int] | None = None,
    bank_tenths: int = 0,
    free_transfers: int = 1,
    total_budget_tenths: int = DEFAULT_BUDGET_TENTHS,
    bench_weight: float = 0.1,
    hit_cost: float = 4.0,
    max_transfers: int | None = None,
    active_chip: str | None = None,
    risk_mode: str = "balanced",
) -> OptimizationResult:
    """Solve for the optimal 15-man squad, starting XI, captain, and transfers.

    Parameters
    ----------
    players_df:
        Must contain: player_id, web_name, team_id, position, now_cost_tenths, xpts.
    current_squad_ids:
        If provided, optimizes transfers from this 15-man squad. If None, builds
        a fresh 15-man squad within `total_budget_tenths`.
    selling_prices_tenths:
        Map of player_id -> selling price (in £0.1m tenths) for current squad players.
    bank_tenths:
        Available bank in £0.1m tenths (used when `current_squad_ids` is provided).
    free_transfers:
        Number of free transfers available (1..5).
    total_budget_tenths:
        Total squad budget in £0.1m tenths when building a fresh squad.
    bench_weight:
        Tie-breaker/auto-sub value weight (0..1) applied to bench players' xPts.
    hit_cost:
        Points penalty per transfer above `free_transfers` (standard FPL = 4.0).
    max_transfers:
        Optional hard cap on number of transfers in a single GW.
    """
    df = players_df.reset_index(drop=True).copy()
    required_cols = {"player_id", "position", "team_id", "now_cost_tenths", "xpts"}
    missing_cols = required_cols - set(df.columns)
    if missing_cols:
        raise ValueError(f"Missing required player columns: {sorted(missing_cols)}.")
    n = len(df)
    if n < 15:
        raise ValueError(f"Need at least 15 players to solve, got {n}.")

    # Variable layout:
    # [0 .. n-1]       : x_i (in squad)
    # [n .. 2n-1]      : s_i (in starting XI)
    # [2n .. 3n-1]     : c_i (captain)
    # [3n .. 4n-1]     : in_i (transferred in)
    # [4n .. 5n-1]     : out_i (transferred out)
    # [5n]             : hits (integer >= 0)
    num_vars = 5 * n + 1
    idx_x = np.arange(0, n)
    idx_s = np.arange(n, 2 * n)
    idx_c = np.arange(2 * n, 3 * n)
    idx_in = np.arange(3 * n, 4 * n)
    idx_out = np.arange(4 * n, 5 * n)
    idx_hits = 5 * n

    xpts = df["xpts"].to_numpy(dtype=float)
    upside = (
        df["upside"].to_numpy(dtype=float)
        if "upside" in df.columns
        else np.zeros(n, dtype=float)
    )
    own = (
        df["ownership_pct"].to_numpy(dtype=float)
        if "ownership_pct" in df.columns
        else np.zeros(n, dtype=float)
    )
    if risk_mode == "safe":
        opt_xpts = np.maximum(0.0, xpts - 0.12 * upside + 0.015 * own)
    elif risk_mode == "differential":
        opt_xpts = np.maximum(0.0, xpts + 0.22 * upside - 0.015 * own)
    else:
        opt_xpts = xpts

    eff_bench_w = 1.0 if active_chip == "bboost" else bench_weight
    cap_bonus_mult = 2.0 if active_chip == "3xc" else 1.0
    eff_hit_cost = 0.0 if active_chip in ("wildcard", "freehit") else hit_cost

    horizon_xpts = (
        df["horizon_xpts"].to_numpy(dtype=float)
        if "horizon_xpts" in df.columns
        else opt_xpts
    )
    future_xpts = np.maximum(0.0, horizon_xpts - xpts)
    buy_prices = df["now_cost_tenths"].to_numpy(dtype=float)

    # Objective: maximize immediate GW XI + Captain + bench/chip + future horizon - hits
    obj = np.zeros(num_vars, dtype=float)
    obj[idx_x] = -(eff_bench_w * opt_xpts + future_xpts)
    obj[idx_s] = -(1.0 - eff_bench_w) * opt_xpts
    obj[idx_c] = -(cap_bonus_mult * opt_xpts)
    obj[idx_hits] = eff_hit_cost

    # Variable bounds & integrality
    lb = np.zeros(num_vars, dtype=float)
    ub = np.ones(num_vars, dtype=float)
    ub[idx_hits] = float(n)
    integrality = np.ones(num_vars, dtype=int)

    row_indices: list[np.ndarray] = []
    col_indices: list[np.ndarray] = []
    data_vals: list[np.ndarray] = []
    lbs: list[float] = []
    ubs: list[float] = []
    row_cursor = 0

    def add_sparse_constraint(cols: np.ndarray, vals: np.ndarray, low: float, high: float) -> None:
        nonlocal row_cursor
        row_indices.append(np.full(len(cols), row_cursor, dtype=int))
        col_indices.append(cols)
        data_vals.append(vals)
        lbs.append(low)
        ubs.append(high)
        row_cursor += 1

    def add_paired_constraints(
        col_a: np.ndarray, val_a: float, col_b: np.ndarray, val_b: float, low: float, high: float
    ) -> None:
        nonlocal row_cursor
        m = len(col_a)
        if m == 0:
            return
        r_ids = np.arange(row_cursor, row_cursor + m, dtype=int)
        row_indices.extend((r_ids, r_ids))
        col_indices.extend((col_a, col_b))
        data_vals.extend((np.full(m, val_a, dtype=float), np.full(m, val_b, dtype=float)))
        lbs.extend([low] * m)
        ubs.extend([high] * m)
        row_cursor += m

    ones_n = np.ones(n, dtype=float)

    # 1. Squad size == 15
    add_sparse_constraint(idx_x, ones_n, 15.0, 15.0)

    # 2. Starting XI size == 11
    add_sparse_constraint(idx_s, ones_n, 11.0, 11.0)

    # 3. Exactly 1 captain
    add_sparse_constraint(idx_c, ones_n, 1.0, 1.0)

    # 4. Squad position counts (2 GKP, 5 DEF, 5 MID, 3 FWD)
    #    and XI position counts (GKP == 1, DEF >= 3, MID >= 2, FWD >= 1)
    pos_arr = df["position"].to_numpy()
    for pos, req_count in SQUAD_POSITION_COUNTS.items():
        pos_idx = np.flatnonzero(pos_arr == pos)
        pos_ones = np.ones(len(pos_idx), dtype=float)
        add_sparse_constraint(idx_x[pos_idx], pos_ones, float(req_count), float(req_count))

        min_xi = float(XI_MIN_POSITION_COUNTS[pos])
        max_xi = 1.0 if pos == "GKP" else float(req_count)
        add_sparse_constraint(idx_s[pos_idx], pos_ones, min_xi, max_xi)

    # 5. Max 3 players per Premier League club
    for _, group in df.groupby("team_id"):
        g_idx = group.index.to_numpy()
        add_sparse_constraint(idx_x[g_idx], np.ones(len(g_idx), dtype=float), 0.0, float(MAX_PLAYERS_PER_CLUB))

    # 6. Linking constraints: s_i <= x_i and c_i <= s_i
    add_paired_constraints(idx_s, 1.0, idx_x, -1.0, -np.inf, 0.0)
    add_paired_constraints(idx_c, 1.0, idx_s, -1.0, -np.inf, 0.0)

    # 7. Transfer & Budget constraints
    if current_squad_ids is None:
        # Fresh squad: no transfers/hits, total cost <= total_budget_tenths
        ub[idx_in] = 0.0
        ub[idx_out] = 0.0
        ub[idx_hits] = 0.0
        add_sparse_constraint(idx_x, buy_prices, 0.0, float(total_budget_tenths))
    else:
        sell_map = selling_prices_tenths or {}
        sell_prices = np.array(
            [
                float(sell_map.get(int(pid), int(cost)))
                for pid, cost in zip(df["player_id"], df["now_cost_tenths"], strict=False)
            ]
        )
        in_current = df["player_id"].isin(current_squad_ids).to_numpy()
        owned_idx = np.flatnonzero(in_current)
        unowned_idx = np.flatnonzero(~in_current)

        # Cannot transfer IN a player already owned; x_i + out_i == 1
        ub[idx_in[owned_idx]] = 0.0
        add_paired_constraints(idx_x[owned_idx], 1.0, idx_out[owned_idx], 1.0, 1.0, 1.0)

        # Cannot transfer OUT a player not owned; x_i - in_i == 0
        ub[idx_out[unowned_idx]] = 0.0
        add_paired_constraints(idx_x[unowned_idx], 1.0, idx_in[unowned_idx], -1.0, 0.0, 0.0)

        # Budget: sum(buy * in) - sum(sell * out) <= bank_tenths
        add_sparse_constraint(
            np.concatenate([idx_in, idx_out]),
            np.concatenate([buy_prices, -sell_prices]),
            -np.inf,
            float(bank_tenths),
        )

        # Hits: sum(in) - hits <= free_transfers
        add_sparse_constraint(
            np.append(idx_in, idx_hits),
            np.append(ones_n, -1.0),
            -np.inf,
            float(free_transfers),
        )

        if max_transfers is not None:
            add_sparse_constraint(idx_in, ones_n, 0.0, float(max_transfers))

    A = csc_matrix(
        (
            np.concatenate(data_vals),
            (np.concatenate(row_indices), np.concatenate(col_indices)),
        ),
        shape=(row_cursor, num_vars),
    )
    constraints = LinearConstraint(A, lb=np.array(lbs), ub=np.array(ubs))
    result = milp(
        c=obj,
        integrality=integrality,
        bounds=Bounds(lb, ub),
        constraints=constraints,
    )
    if not result.success:
        raise RuntimeError(f"MILP optimization failed: {result.message}")

    sol = np.round(result.x).astype(int)
    in_squad = sol[idx_x] == 1
    in_xi = sol[idx_s] == 1
    is_cap = sol[idx_c] == 1
    is_in = sol[idx_in] == 1
    is_out = sol[idx_out] == 1
    hits_taken = int(sol[idx_hits])

    squad_df = df[in_squad].copy()
    squad_df["in_xi"] = in_xi[in_squad]
    squad_df["is_captain"] = is_cap[in_squad]

    xi_df = squad_df[squad_df["in_xi"]].sort_values(
        ["is_captain", "xpts"], ascending=[False, False]
    )
    captain_id = int(xi_df[xi_df["is_captain"]]["player_id"].iloc[0])
    non_cap_xi = xi_df[xi_df["player_id"] != captain_id]
    vice_captain_id = int(non_cap_xi.sort_values("xpts", ascending=False)["player_id"].iloc[0])

    # Bench order: bench GKP first, then outfielders sorted by xPts descending
    bench_raw = squad_df[~squad_df["in_xi"]].copy()
    bench_gkp = bench_raw[bench_raw["position"] == "GKP"]
    bench_out = bench_raw[bench_raw["position"] != "GKP"].sort_values(
        "xpts", ascending=False
    )
    bench_df = pd.concat([bench_gkp, bench_out], ignore_index=True)

    transfers_in_df = df[is_in].sort_values("xpts", ascending=False).reset_index(drop=True)
    transfers_out_df = df[is_out].sort_values("xpts", ascending=True).reset_index(drop=True)

    starting_xi_xpts = float(
        xi_df["xpts"].sum() + cap_bonus_mult * xi_df.loc[xi_df["is_captain"], "xpts"].sum()
    )
    if active_chip == "bboost":
        starting_xi_xpts += float(bench_df["xpts"].sum())
    hits_taken = 0 if active_chip in ("wildcard", "freehit") else hits_taken
    net_xpts = starting_xi_xpts - eff_hit_cost * hits_taken
    horizon_squad_xpts = (
        float(squad_df["horizon_xpts"].sum())
        if "horizon_xpts" in squad_df.columns
        else float(squad_df["xpts"].sum())
    )

    if current_squad_ids is None:
        remaining_bank = int(total_budget_tenths - squad_df["now_cost_tenths"].sum())
    else:
        spent = int(transfers_in_df["now_cost_tenths"].sum())
        received = int(
            sum(
                (selling_prices_tenths or {}).get(int(pid), int(cost))
                for pid, cost in zip(
                    transfers_out_df["player_id"],
                    transfers_out_df["now_cost_tenths"],
                    strict=False,
                )
            )
        )
        remaining_bank = int(bank_tenths + received - spent)

    return OptimizationResult(
        squad=squad_df.reset_index(drop=True),
        starting_xi=xi_df.reset_index(drop=True),
        bench=bench_df,
        captain_id=captain_id,
        vice_captain_id=vice_captain_id,
        transfers_in=transfers_in_df,
        transfers_out=transfers_out_df,
        hits_taken=hits_taken,
        net_xpts=round(net_xpts, 2),
        starting_xi_xpts=round(starting_xi_xpts, 2),
        horizon_squad_xpts=round(horizon_squad_xpts, 2),
        remaining_bank_tenths=remaining_bank,
    )
