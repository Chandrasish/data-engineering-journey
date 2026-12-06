"""Build the Gold-layer point-in-time feature store from the Silver warehouse."""

from __future__ import annotations

import logging
import sqlite3
from contextlib import closing
from pathlib import Path

import pandas as pd

from fpl_optimizer.config import GOLD_DIR, SILVER_DIR

logger = logging.getLogger(__name__)


def _prev_season(season: str) -> str:
    parts = season.split("-")
    if len(parts) == 2 and parts[0].isdigit():
        y0 = int(parts[0]) - 1
        return f"{y0}-{str(y0 + 1)[-2:]}"
    return ""


def compute_player_features(
    pgw: pd.DataFrame,
    match_odds: pd.DataFrame | None = None,
    understat_df: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Compute strictly causal (shifted) rolling player, opponent-venue, and odds features.

    Every feature for row (season, gameweek, player_id) uses ONLY matches with
    gameweek < current gameweek within that season, preventing data leakage.
    """
    if pgw.empty:
        return pd.DataFrame()

    df = pgw.sort_values(["season", "player_id", "gameweek"]).copy()
    for opt_col, default_val in [
        ("norm_name", ""),
        ("position", "UNK"),
        ("team_short", ""),
        ("opp_short", ""),
        ("kickoff_date", ""),
        ("is_penalty_taker", 0),
        ("is_corner_taker", 0),
        ("is_fk_taker", 0),
    ]:
        if opt_col not in df.columns:
            df[opt_col] = default_val

    df["played_60"] = (df["minutes"] >= 60).astype(int)
    df["played_any"] = (df["minutes"] > 0).astype(int)

    grp = df.groupby(["season", "player_id"], sort=False)

    # Shift all rolling columns at once (vectorized, ~10x faster than per-column loops)
    rolling_specs = {
        "minutes": "minutes",
        "total_points": "points",
        "played_60": "starts",
        "expected_goals": "xg",
        "expected_assists": "xa",
        "expected_goal_involvements": "xgi",
        "goals_scored": "goals",
        "assists": "assists",
        "clean_sheets": "cs",
        "goals_conceded": "gc",
        "saves": "saves",
        "bps": "bps",
        "bonus": "bonus",
        "ict_index": "ict",
    }
    src_cols = list(rolling_specs.keys())
    shifted_all = grp[src_cols].shift(1)
    shifted_grp = shifted_all.groupby([df["season"], df["player_id"]], sort=False)

    roll3 = shifted_grp.rolling(window=3, min_periods=1).mean().reset_index(level=[0, 1], drop=True).fillna(0.0)
    roll5 = shifted_grp.rolling(window=5, min_periods=1).mean().reset_index(level=[0, 1], drop=True).fillna(0.0)
    for src_col, alias in rolling_specs.items():
        df[f"roll3_{alias}"] = roll3[src_col].to_numpy(dtype=float)
        df[f"roll5_{alias}"] = roll5[src_col].to_numpy(dtype=float)

    # Exponentially weighted moving averages (halflife=3 GWs, strictly shifted)
    ewma_specs = {
        "total_points": "points",
        "minutes": "minutes",
        "expected_goals": "xg",
        "expected_assists": "xa",
        "expected_goal_involvements": "xgi",
        "ict_index": "ict",
        "bps": "bps",
    }
    ewma_cols = list(ewma_specs.keys())
    ewma_df = (
        shifted_all[ewma_cols]
        .groupby([df["season"], df["player_id"]], sort=False)
        .ewm(halflife=3, min_periods=1)
        .mean()
        .reset_index(level=[0, 1], drop=True)
        .fillna(0.0)
    )
    for src_col, alias in ewma_specs.items():
        df[f"ewma3_{alias}"] = ewma_df[src_col].to_numpy(dtype=float)

    # Season-to-date expanding average points (shifted)
    df["season_ppg_to_date"] = (
        grp["total_points"]
        .shift(1)
        .groupby([df["season"], df["player_id"]])
        .expanding(min_periods=1)
        .mean()
        .reset_index(level=[0, 1], drop=True)
        .fillna(0.0)
    )

    # Finishing & creation overperformance over last 5 GWs
    df["xg_overperf_5"] = df["roll5_goals"] - df["roll5_xg"]
    df["xa_overperf_5"] = df["roll5_assists"] - df["roll5_xa"]

    # Opponent overall rolling strength (shifted by 1 GW)
    opp_gw = (
        df.groupby(["season", "gameweek", "opponent_team_id", "was_home"], as_index=False)
        .agg(
            opp_goals_allowed=("goals_scored", "sum"),
            opp_xg_allowed=("expected_goals", "sum"),
            opp_goals_scored_proxy=("goals_conceded", "max"),
        )
        .sort_values(["season", "opponent_team_id", "gameweek"])
    )
    opp_grp = opp_gw.groupby(["season", "opponent_team_id"], sort=False)
    for col, alias in [
        ("opp_goals_allowed", "opp_roll5_gc"),
        ("opp_xg_allowed", "opp_roll5_xgc"),
        ("opp_goals_scored_proxy", "opp_roll5_gf"),
    ]:
        opp_gw[alias] = (
            opp_grp[col]
            .shift(1)
            .groupby([opp_gw["season"], opp_gw["opponent_team_id"]])
            .rolling(window=5, min_periods=1)
            .mean()
            .reset_index(level=[0, 1], drop=True)
            .fillna(1.2)
        )

    # Opponent home/away venue-split rolling strength (shifted by 1 venue match)
    # Note: `was_home == 1` means the player is at home, so the opponent is away.
    opp_venue_grp = opp_gw.groupby(["season", "opponent_team_id", "was_home"], sort=False)
    for col, alias in [
        ("opp_goals_allowed", "opp_venue_roll5_gc"),
        ("opp_xg_allowed", "opp_venue_roll5_xgc"),
        ("opp_goals_scored_proxy", "opp_venue_roll5_gf"),
    ]:
        opp_gw[alias] = (
            opp_venue_grp[col]
            .shift(1)
            .groupby([opp_gw["season"], opp_gw["opponent_team_id"], opp_gw["was_home"]])
            .rolling(window=5, min_periods=1)
            .mean()
            .reset_index(level=[0, 1, 2], drop=True)
            .fillna(opp_gw[alias.replace("_venue_", "_")])
        )

    df = df.merge(
        opp_gw[
            [
                "season",
                "gameweek",
                "opponent_team_id",
                "was_home",
                "opp_roll5_gc",
                "opp_roll5_xgc",
                "opp_roll5_gf",
                "opp_venue_roll5_gc",
                "opp_venue_roll5_xgc",
                "opp_venue_roll5_gf",
            ]
        ],
        on=["season", "gameweek", "opponent_team_id", "was_home"],
        how="left",
    )

    # Bookmaker implied match probabilities (Home & Away perspectives)
    df["imp_win_prob"] = 0.34
    df["imp_draw_prob"] = 0.32
    df["imp_loss_prob"] = 0.34
    df["imp_over25_prob"] = 0.52
    if match_odds is not None and not match_odds.empty:
        has_o25 = "imp_over25_prob" in match_odds.columns
        if not has_o25:
            match_odds = match_odds.copy()
            match_odds["imp_over25_prob"] = 0.52
        home_odds = match_odds.rename(
            columns={
                "match_date": "kickoff_date",
                "home_short": "team_short",
                "away_short": "opp_short",
                "imp_home_win": "_h_win",
                "imp_draw": "_h_draw",
                "imp_away_win": "_h_loss",
                "imp_over25_prob": "_h_o25",
            }
        )[["season", "kickoff_date", "team_short", "opp_short", "_h_win", "_h_draw", "_h_loss", "_h_o25"]]
        away_odds = match_odds.rename(
            columns={
                "match_date": "kickoff_date",
                "away_short": "team_short",
                "home_short": "opp_short",
                "imp_away_win": "_a_win",
                "imp_draw": "_a_draw",
                "imp_home_win": "_a_loss",
                "imp_over25_prob": "_a_o25",
            }
        )[["season", "kickoff_date", "team_short", "opp_short", "_a_win", "_a_draw", "_a_loss", "_a_o25"]]

        df = df.merge(
            home_odds,
            on=["season", "kickoff_date", "team_short", "opp_short"],
            how="left",
        )
        df = df.merge(
            away_odds,
            on=["season", "kickoff_date", "team_short", "opp_short"],
            how="left",
        )
        is_h = df["was_home"] == 1
        df["imp_win_prob"] = (
            df["_h_win"].where(is_h, df["_a_win"]).fillna(0.34).astype(float)
        )
        df["imp_draw_prob"] = (
            df["_h_draw"].where(is_h, df["_a_draw"]).fillna(0.32).astype(float)
        )
        df["imp_loss_prob"] = (
            df["_h_loss"].where(is_h, df["_a_loss"]).fillna(0.34).astype(float)
        )
        df["imp_over25_prob"] = (
            df["_h_o25"].where(is_h, df["_a_o25"]).fillna(0.52).astype(float)
        )

    # Prior-season Understat per-90 features (strictly causal: uses season - 1)
    df["prev_us_npxg_p90"] = 0.0
    df["prev_us_shots_p90"] = 0.0
    df["prev_us_kp_p90"] = 0.0
    df["prev_us_xgchain_p90"] = 0.0
    if understat_df is not None and not understat_df.empty:
        us = understat_df.drop_duplicates(subset=["season", "norm_name"]).rename(
            columns={
                "season": "_prev_season",
                "npxg_p90": "_us_npxg",
                "shots_p90": "_us_shots",
                "key_passes_p90": "_us_kp",
                "xgchain_p90": "_us_xgc",
            }
        )[["_prev_season", "norm_name", "_us_npxg", "_us_shots", "_us_kp", "_us_xgc"]]
        df["_prev_season"] = df["season"].astype(str).map(_prev_season)
        df = df.merge(us, on=["_prev_season", "norm_name"], how="left")
        df["prev_us_npxg_p90"] = df["_us_npxg"].fillna(0.0).astype(float)
        df["prev_us_shots_p90"] = df["_us_shots"].fillna(0.0).astype(float)
        df["prev_us_kp_p90"] = df["_us_kp"].fillna(0.0).astype(float)
        df["prev_us_xgchain_p90"] = df["_us_xgc"].fillna(0.0).astype(float)

    # Cold-start prior: prior-season PPG (strictly season - 1) & cold-start flag
    df["is_cold_start"] = (df["roll3_minutes"] == 0).astype(int)
    season_ppg_prev = (
        df[df["minutes"] > 0]
        .groupby(["season", "norm_name"], as_index=False)["total_points"]
        .mean()
        .rename(columns={"season": "_prev_season", "total_points": "_prev_ppg"})
    )
    df["_prev_season"] = df["season"].astype(str).map(_prev_season)
    if not season_ppg_prev.empty:
        df = df.merge(
            season_ppg_prev[season_ppg_prev["norm_name"] != ""],
            on=["_prev_season", "norm_name"],
            how="left",
        )
        df["prev_season_ppg"] = df["_prev_ppg"].fillna(0.0).astype(float)
    else:
        df["prev_season_ppg"] = 0.0

    # Fixture congestion proxy: days since player's previous GW appearance/match
    ko_dt = pd.to_datetime(df["kickoff_date"], errors="coerce")
    prev_ko_dt = ko_dt.groupby([df["season"], df["player_id"]]).shift(1)
    days_diff = (ko_dt - prev_ko_dt).dt.days.fillna(7.0).clip(lower=2.0, upper=21.0)
    df["days_since_last_gw"] = days_diff.astype(float)
    df["teammate_pos_injured"] = 0.0

    # Target columns
    df["target_points"] = df["total_points"].astype(float)
    df["target_minutes"] = df["minutes"].astype(float)
    df["target_played_60"] = df["played_60"].astype(int)
    df["target_goals"] = df["goals_scored"].astype(float)
    df["target_assists"] = df["assists"].astype(float)
    df["target_clean_sheet"] = df["clean_sheets"].astype(int)
    df["target_bonus"] = df["bonus"].astype(float)

    feature_and_target_cols = [
        "season",
        "gameweek",
        "player_id",
        "position",
        "opponent_team_id",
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
        "target_points",
        "target_minutes",
        "target_played_60",
        "target_goals",
        "target_assists",
        "target_clean_sheet",
        "target_bonus",
    ]
    return df[feature_and_target_cols].reset_index(drop=True)


def build_gold_features(
    silver_db: Path = SILVER_DIR / "fpl.db",
    gold_root: Path = GOLD_DIR,
    incremental: bool = False,
) -> Path:
    """Materialize `gold_player_features` into data/gold/gold.db.

    When `incremental=True` and `gold.db` already exists, static historical seasons
    are preserved and only the latest season is recomputed (using the prior season
    for `prev_season_ppg` and `prev_us_*` carryover).
    """
    if not silver_db.exists():
        raise FileNotFoundError(f"Silver DB not found at {silver_db}. Run `build-silver` first.")

    gold_root.mkdir(parents=True, exist_ok=True)
    gold_db = gold_root / "gold.db"

    with closing(sqlite3.connect(silver_db)) as conn:
        tables = {
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        seasons = [
            str(r[0])
            for r in conn.execute(
                "SELECT DISTINCT season FROM player_gw_stats ORDER BY season"
            ).fetchall()
        ]
        use_incremental = incremental and gold_db.exists() and len(seasons) >= 2
        if use_incremental:
            target_seasons = seasons[-2:]
            current_season = seasons[-1]
            placeholders = ",".join("?" for _ in target_seasons)
            pgw = pd.read_sql(
                f"SELECT * FROM player_gw_stats WHERE season IN ({placeholders})",
                conn,
                params=target_seasons,
            )
            match_odds = (
                pd.read_sql(
                    f"SELECT * FROM match_odds WHERE season IN ({placeholders})",
                    conn,
                    params=target_seasons,
                )
                if "match_odds" in tables
                else pd.DataFrame()
            )
        else:
            current_season = None
            pgw = pd.read_sql("SELECT * FROM player_gw_stats", conn)
            match_odds = (
                pd.read_sql("SELECT * FROM match_odds", conn)
                if "match_odds" in tables
                else pd.DataFrame()
            )
        understat_df = (
            pd.read_sql("SELECT * FROM understat_player_season", conn)
            if "understat_player_season" in tables
            else pd.DataFrame()
        )

    gold_df = compute_player_features(pgw, match_odds=match_odds, understat_df=understat_df)

    with closing(sqlite3.connect(gold_db)) as conn, conn:
        if use_incremental and current_season is not None:
            cur_df = gold_df[gold_df["season"] == current_season]
            conn.execute("DELETE FROM gold_player_features WHERE season = ?", (current_season,))
            cur_df.to_sql("gold_player_features", conn, if_exists="append", index=False)
            written_rows = len(cur_df)
        else:
            gold_df.to_sql("gold_player_features", conn, if_exists="replace", index=False)
            written_rows = len(gold_df)
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_gold_season_gw "
            "ON gold_player_features (season, gameweek)"
        )

    logger.info(
        "Built Gold feature store at %s (%d rows written, %d columns, incremental=%s)",
        gold_db,
        written_rows,
        len(gold_df.columns),
        use_incremental,
    )
    return gold_db


def export_current_season_gold(gold_db: Path, out_path: Path) -> Path:
    """Export only the latest season from `gold.db` into `out_path` for lightweight deploy."""
    with closing(sqlite3.connect(gold_db)) as src:
        row = src.execute("SELECT MAX(season) FROM gold_player_features").fetchone()
        latest_season = str(row[0]) if row and row[0] else ""
        df = pd.read_sql(
            "SELECT * FROM gold_player_features WHERE season = ?",
            src,
            params=(latest_season,),
        )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    if out_path.exists():
        out_path.unlink()
    with closing(sqlite3.connect(out_path)) as dst, dst:
        df.to_sql("gold_player_features", dst, if_exists="replace", index=False)
        dst.execute(
            "CREATE INDEX IF NOT EXISTS idx_gold_season_gw "
            "ON gold_player_features (season, gameweek)"
        )
    logger.info("Exported current-season (%s, %d rows) Gold DB to %s", latest_season, len(df), out_path)
    return out_path
