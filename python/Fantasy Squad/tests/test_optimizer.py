"""Unit tests for Milestone 3: MILP squad and transfer optimizer."""

from __future__ import annotations

import pandas as pd

from fpl_optimizer.optimizer.milp_solver import solve_fpl_squad


def _make_player_pool() -> pd.DataFrame:
    """Create a synthetic 24-player pool across 8 teams with valid positions."""
    rows = []
    specs = [
        ("GKP", 3, [45, 45, 50, 55]),
        ("DEF", 8, [40, 45, 45, 50, 55, 60, 65, 70]),
        ("MID", 8, [50, 55, 60, 65, 75, 85, 100, 125]),
        ("FWD", 5, [50, 60, 75, 90, 140]),
    ]
    pid = 1
    for pos, count, prices in specs:
        for idx in range(count):
            price = prices[idx]
            rows.append(
                {
                    "player_id": pid,
                    "web_name": f"{pos}_{pid}",
                    "team_id": (pid % 8) + 1,
                    "short_name": f"T{(pid % 8) + 1}",
                    "position": pos,
                    "now_cost_tenths": price,
                    "xpts": round(price / 15.0 + (idx * 0.4), 2),
                }
            )
            pid += 1
    return pd.DataFrame(rows)


def test_fresh_squad_satisfies_all_fpl_constraints() -> None:
    pool = _make_player_pool()
    res = solve_fpl_squad(pool, total_budget_tenths=1000)

    assert len(res.squad) == 15
    assert len(res.starting_xi) == 11
    assert len(res.bench) == 4
    assert res.hits_taken == 0
    assert res.squad["now_cost_tenths"].sum() <= 1000
    assert res.remaining_bank_tenths >= 0

    pos_counts = res.squad["position"].value_counts().to_dict()
    assert pos_counts == {"GKP": 2, "DEF": 5, "MID": 5, "FWD": 3}

    xi_counts = res.starting_xi["position"].value_counts().to_dict()
    assert xi_counts["GKP"] == 1
    assert xi_counts["DEF"] >= 3
    assert xi_counts["MID"] >= 2
    assert xi_counts["FWD"] >= 1

    assert (res.squad["team_id"].value_counts() <= 3).all()
    assert res.captain_id in set(res.starting_xi["player_id"])
    assert res.vice_captain_id in set(res.starting_xi["player_id"])
    assert res.captain_id != res.vice_captain_id


def test_transfer_optimizer_avoids_unprofitable_hits() -> None:
    pool = _make_player_pool()
    initial = solve_fpl_squad(pool, total_budget_tenths=1000)
    current_ids = set(initial.squad["player_id"].tolist())

    # Slightly boost an unowned player by +1.5 xPts -> should NOT take a -4 hit
    # when free_transfers=0
    unowned = pool[~pool["player_id"].isin(current_ids)].iloc[0]
    pool_mod = pool.copy()
    pool_mod.loc[pool_mod["player_id"] == unowned["player_id"], "xpts"] += 1.5

    res_no_ft = solve_fpl_squad(
        pool_mod,
        current_squad_ids=current_ids,
        bank_tenths=initial.remaining_bank_tenths,
        free_transfers=0,
    )
    assert res_no_ft.hits_taken == 0
    assert res_no_ft.transfers_in.empty

    # Boost an unowned player of same/cheaper price by +10.0 xPts -> SHOULD take -4 hit
    cheap_unowned = pool[
        (~pool["player_id"].isin(current_ids)) & (pool["now_cost_tenths"] <= 55)
    ].iloc[0]
    pool_big = pool.copy()
    pool_big.loc[pool_big["player_id"] == cheap_unowned["player_id"], "xpts"] += 10.0

    res_hit = solve_fpl_squad(
        pool_big,
        current_squad_ids=current_ids,
        bank_tenths=initial.remaining_bank_tenths + 20,
        free_transfers=0,
    )
    assert res_hit.hits_taken >= 1
    assert int(cheap_unowned["player_id"]) in set(res_hit.transfers_in["player_id"])


def test_horizon_xpts_prefers_strong_3gw_target() -> None:
    pool = _make_player_pool()
    initial = solve_fpl_squad(pool, total_budget_tenths=1000)
    current_ids = set(initial.squad["player_id"].tolist())

    # Give two cheap unowned players the SAME GW1 xpts, but one has much higher 3GW horizon_xpts
    unowned = pool[(~pool["player_id"].isin(current_ids)) & (pool["now_cost_tenths"] <= 55)]
    p_a = int(unowned.iloc[0]["player_id"])
    p_b = int(unowned.iloc[1]["player_id"])

    pool_h = pool.copy()
    pool_h["horizon_xpts"] = pool_h["xpts"] * 2.5
    pool_h.loc[pool_h["player_id"] == p_a, "xpts"] = 5.0
    pool_h.loc[pool_h["player_id"] == p_a, "horizon_xpts"] = 7.0
    pool_h.loc[pool_h["player_id"] == p_b, "xpts"] = 5.0
    pool_h.loc[pool_h["player_id"] == p_b, "horizon_xpts"] = 16.0

    res = solve_fpl_squad(
        pool_h,
        current_squad_ids=current_ids,
        bank_tenths=initial.remaining_bank_tenths + 30,
        free_transfers=1,
    )
    assert p_b in set(res.transfers_in["player_id"])


def test_chips_bench_boost_and_triple_captain() -> None:
    pool = _make_player_pool()
    normal = solve_fpl_squad(pool, total_budget_tenths=1000)
    bb = solve_fpl_squad(pool, total_budget_tenths=1000, active_chip="bboost")
    tc = solve_fpl_squad(pool, total_budget_tenths=1000, active_chip="3xc")

    # Bench boost includes all 4 bench players' xPts
    assert bb.starting_xi_xpts > normal.starting_xi_xpts
    # Triple captain adds 1 extra captain xPts over normal 2x
    cap_xpts = float(tc.starting_xi.loc[tc.starting_xi["is_captain"], "xpts"].iloc[0])
    assert tc.starting_xi_xpts >= normal.starting_xi_xpts + cap_xpts - 0.5
