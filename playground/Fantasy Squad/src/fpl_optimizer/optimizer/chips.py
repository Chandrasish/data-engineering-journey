"""Multi-GW chip timing planner (Bench Boost, Triple Captain, Free Hit, Wildcard)."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from fpl_optimizer.config import DEFAULT_BUDGET_TENTHS, GOLD_DIR, MODELS_DIR, SILVER_DIR
from fpl_optimizer.modeling.baseline import infer_upcoming_gw, project_baseline_xpts
from fpl_optimizer.modeling.ml_model import project_ml_xpts
from fpl_optimizer.optimizer.milp_solver import solve_fpl_squad

ALL_CHIPS = ("bboost", "3xc", "freehit", "wildcard")
FIRST_HALF_END_GW = 19


def get_used_chips_in_half(
    chips_played: list[dict[str, object]],
    target_gw: int,
) -> dict[str, int]:
    """Return {chip_name: gw_played} for chips already used in the active half-season.

    In FPL, one set of chips is available in GWs 1..19 and a fresh set in GWs 20..38.
    """
    used: dict[str, int] = {}
    in_second_half = target_gw > FIRST_HALF_END_GW
    for ch in chips_played:
        name = str(ch.get("name") or ch.get("chip_name") or "").strip()
        gw = int(ch.get("event") or ch.get("gameweek") or 0)
        if not name or gw <= 0:
            continue
        if in_second_half and gw > FIRST_HALF_END_GW:
            used[name] = gw
        elif not in_second_half and gw <= FIRST_HALF_END_GW:
            used[name] = gw
    return used


@dataclass(frozen=True)
class ChipPlanReport:
    """Recommended timing for FPL chips across upcoming gameweeks."""

    best_bench_boost_gw: int | None
    best_triple_captain_gw: int | None
    best_free_hit_gw: int | None
    best_wildcard_gw: int | None
    gw_table: pd.DataFrame
    used_chips: dict[str, int] = field(default_factory=dict)


def _pick_best_gw(
    gw_table: pd.DataFrame,
    metric_col: str,
    chip_name: str,
    used_chips: dict[str, int],
    pick_min: bool = False,
) -> int | None:
    """Pick best upcoming GW for `chip_name`, respecting half-season availability."""
    df = gw_table
    if chip_name in used_chips:
        # Only eligible again once second half (GW >= 20) begins
        df = gw_table[gw_table["gameweek"] > FIRST_HALF_END_GW]
        if df.empty:
            return None
    idx = df[metric_col].idxmin() if pick_min else df[metric_col].idxmax()
    return int(df.loc[idx, "gameweek"])


def analyze_chip_timing(
    silver_db: Path = SILVER_DIR / "fpl.db",
    gold_db: Path = GOLD_DIR / "gold.db",
    model_path: Path = MODELS_DIR / "fpl_xgb_bundle.joblib",
    current_squad_ids: set[int] | None = None,
    total_budget_tenths: int = DEFAULT_BUDGET_TENTHS,
    start_gw: int | None = None,
    lookahead_gws: int = 6,
    use_ml: bool = True,
    used_chips: dict[str, int] | None = None,
) -> ChipPlanReport:
    """Evaluate Bench Boost, Triple Captain, Free Hit, and Wildcard over next `lookahead_gws`."""
    used = dict(used_chips or {})

    with closing(sqlite3.connect(silver_db)) as conn:
        fixtures = pd.read_sql("SELECT * FROM fixtures", conn)
        players = pd.read_sql("SELECT season FROM players LIMIT 1", conn)
        season = str(players["season"].iloc[0])
        if start_gw is None:
            start_gw = infer_upcoming_gw(conn, season=season)

    s_fx = fixtures[fixtures["season"] == season]

    rows = []
    for gw in range(start_gw, start_gw + lookahead_gws):
        if use_ml and model_path.exists() and gold_db.exists():
            _, proj_df = project_ml_xpts(
                silver_db=silver_db,
                gold_db=gold_db,
                model_path=model_path,
                target_gw=gw,
                horizon=1,
            )
        else:
            _, proj_df = project_baseline_xpts(db_path=silver_db, target_gw=gw, horizon=1)

        gw_fx = s_fx[s_fx["gameweek"] == gw]
        team_counts: dict[int, int] = {}
        for h_tid, a_tid in zip(gw_fx["home_team_id"], gw_fx["away_team_id"], strict=False):
            h_i = int(h_tid)
            a_i = int(a_tid)
            team_counts[h_i] = team_counts.get(h_i, 0) + 1
            team_counts[a_i] = team_counts.get(a_i, 0) + 1

        double_teams = sum(1 for c in team_counts.values() if c >= 2)
        blank_teams = max(0, 20 - len(team_counts))

        top_cap = proj_df.loc[proj_df["xpts"].idxmax()]
        tc_player = str(top_cap["web_name"])
        tc_xpts = float(top_cap["xpts"])

        fh_res = solve_fpl_squad(proj_df, total_budget_tenths=total_budget_tenths)

        if current_squad_ids:
            hold_res = solve_fpl_squad(
                proj_df,
                current_squad_ids=current_squad_ids,
                free_transfers=0,
                max_transfers=0,
            )
            bb_xpts = float(hold_res.bench["xpts"].sum())
            fh_gain = float(fh_res.starting_xi_xpts - hold_res.starting_xi_xpts)
            squad_fx = int(
                proj_df[proj_df["player_id"].isin(current_squad_ids)]["num_fixtures"].sum()
            )
        else:
            bb_xpts = float(fh_res.bench["xpts"].sum())
            fh_gain = 0.0
            squad_fx = int(fh_res.squad["num_fixtures"].sum())

        rows.append(
            {
                "gameweek": gw,
                "double_teams": double_teams,
                "blank_teams": blank_teams,
                "squad_fixtures": squad_fx,
                "bench_boost_xpts": round(bb_xpts, 2),
                "tc_player": tc_player,
                "tc_xpts": round(tc_xpts, 2),
                "free_hit_gain": round(fh_gain, 2),
            }
        )

    gw_table = pd.DataFrame(rows)
    if gw_table.empty:
        return ChipPlanReport(
            best_bench_boost_gw=None,
            best_triple_captain_gw=None,
            best_free_hit_gw=None,
            best_wildcard_gw=None,
            gw_table=gw_table,
            used_chips=used,
        )
    best_bb = _pick_best_gw(gw_table, "bench_boost_xpts", "bboost", used)
    best_tc = _pick_best_gw(gw_table, "tc_xpts", "3xc", used)
    best_fh = _pick_best_gw(gw_table, "free_hit_gain", "freehit", used)

    if "wildcard" in used:
        after_reset = gw_table[gw_table["gameweek"] > FIRST_HALF_END_GW]
        best_wc = int(after_reset.iloc[0]["gameweek"]) if not after_reset.empty else None
    elif gw_table["free_hit_gain"].iloc[0] >= 8.0:
        best_wc = int(gw_table.iloc[0]["gameweek"])
    else:
        best_wc = int(gw_table.loc[gw_table["squad_fixtures"].idxmin(), "gameweek"])

    return ChipPlanReport(
        best_bench_boost_gw=best_bb,
        best_triple_captain_gw=best_tc,
        best_free_hit_gw=best_fh,
        best_wildcard_gw=best_wc,
        gw_table=gw_table,
        used_chips=used,
    )
