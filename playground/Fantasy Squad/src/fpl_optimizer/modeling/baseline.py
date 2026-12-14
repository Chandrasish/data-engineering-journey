"""Baseline heuristic expected-points (xPts) projector for upcoming gameweeks."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from fpl_optimizer.config import SILVER_DIR


def infer_upcoming_gw(conn: sqlite3.Connection, season: str | None = None) -> int:
    """Return the next upcoming GW whose deadline has not passed yet."""
    tables = {
        r[0]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    if "gameweeks" in tables:
        gw_df = pd.read_sql(
            "SELECT gameweek, deadline_time, is_next FROM gameweeks ORDER BY gameweek",
            conn,
        )
        now_utc = datetime.now(UTC)
        future_gws = []
        for _, r in gw_df.iterrows():
            dl_raw = r.get("deadline_time")
            if dl_raw:
                try:
                    dl = datetime.fromisoformat(str(dl_raw).replace("Z", "+00:00"))
                    if dl > now_utc:
                        future_gws.append(int(r["gameweek"]))
                except ValueError:
                    pass
        if future_gws:
            return min(future_gws)

        next_rows = gw_df[gw_df["is_next"] == 1]
        if not next_rows.empty:
            return int(next_rows["gameweek"].iloc[0])

    query = (
        "SELECT gameweek, MIN(kickoff_time) FROM fixtures "
        "WHERE finished = 0 AND gameweek IS NOT NULL"
    )
    params: tuple[object, ...] = ()
    if season:
        query += " AND season = ?"
        params = (season,)
    query += " GROUP BY gameweek ORDER BY gameweek"
    rows = conn.execute(query, params).fetchall()
    if rows:
        now_utc = datetime.now(UTC)
        for gw_val, ko_raw in rows:
            if ko_raw:
                try:
                    ko = datetime.fromisoformat(str(ko_raw).replace("Z", "+00:00"))
                    if (ko - timedelta(minutes=90)) > now_utc:
                        return int(gw_val)
                except ValueError:
                    pass
        return int(rows[0][0])
    raise ValueError("No upcoming unfinished fixtures found.")


def _availability_factor(status: str, chance_of_playing: float | None) -> float:
    if status == "a":
        return 1.0 if pd.isna(chance_of_playing) else float(chance_of_playing) / 100.0
    if status == "d":
        return 0.5 if pd.isna(chance_of_playing) else float(chance_of_playing) / 100.0
    if not pd.isna(chance_of_playing) and float(chance_of_playing) > 0:
        return float(chance_of_playing) / 100.0
    return 0.0


def project_baseline_xpts(
    db_path: Path = SILVER_DIR / "fpl.db",
    target_gw: int | None = None,
    lookback_gws: int = 5,
    horizon: int = 1,
    decay: float = 0.90,
) -> tuple[int, pd.DataFrame]:
    """Compute baseline expected points for `target_gw` and a multi-GW `horizon`.

    Uses a shrinkage blend of recent `lookback_gws` average points and season PPG,
    scaled by availability status and upcoming fixture difficulty / home advantage.
    """
    with closing(sqlite3.connect(db_path)) as conn:
        players = pd.read_sql("SELECT * FROM players", conn)
        teams = pd.read_sql("SELECT team_id, short_name FROM teams", conn)
        fixtures = pd.read_sql("SELECT * FROM fixtures", conn)
        pgw = pd.read_sql("SELECT * FROM player_gw_stats", conn)
        current_season = str(players["season"].iloc[0]) if not players.empty else None
        if target_gw is None:
            target_gw = infer_upcoming_gw(conn, season=current_season)

    if players.empty:
        raise ValueError("Silver `players` table is empty.")

    season_fixtures = fixtures[fixtures["season"] == current_season].copy()

    # Filter GW stats to current season and strictly before target_gw (no leakage)
    season_pgw = pgw[
        (pgw["season"] == current_season) & (pgw["gameweek"] < target_gw)
    ].sort_values(["player_id", "gameweek"])

    # Compute season PPG (on played games) and recent N-GW average points
    played = season_pgw[season_pgw["minutes"] > 0]
    season_ppg = played.groupby("player_id")["total_points"].mean().rename("season_ppg")

    recent = season_pgw.groupby("player_id").tail(lookback_gws)
    recent_ppg = recent.groupby("player_id")["total_points"].mean().rename("recent_ppg")

    df = players.merge(teams, on="team_id", how="left")
    df = df.merge(season_ppg, on="player_id", how="left")
    df = df.merge(recent_ppg, on="player_id", how="left")

    df["season_ppg"] = df["season_ppg"].fillna(0.0)
    # Fallback to players.total_points / completed_gws if player_gw_stats lacks current season
    if season_pgw.empty:
        completed_gws = max(1, target_gw - 1)
        df["season_ppg"] = np.where(
            df["minutes"] > 0, df["total_points"] / float(completed_gws), 0.0
        )
    df["recent_ppg"] = df["recent_ppg"].fillna(df["season_ppg"])
    df["base_ppg"] = 0.65 * df["recent_ppg"] + 0.35 * df["season_ppg"]

    df["availability"] = [
        _availability_factor(str(st), ch)
        for st, ch in zip(df["status"], df["chance_of_playing_next_round"], strict=False)
    ]

    # Map each team's fixture multipliers over [target_gw .. target_gw + horizon - 1]
    def _gw_mults(gw: int) -> dict[int, float]:
        gw_fixtures = season_fixtures[season_fixtures["gameweek"] == gw]
        mults: dict[int, float] = {}
        for h_tid, a_tid, h_d, a_d in zip(
            gw_fixtures["home_team_id"],
            gw_fixtures["away_team_id"],
            gw_fixtures["home_difficulty"],
            gw_fixtures["away_difficulty"],
            strict=False,
        ):
            h_id = int(h_tid)
            a_id = int(a_tid)
            mults[h_id] = mults.get(h_id, 0.0) + (1.0 + (3 - int(h_d)) * 0.08) * 1.05
            mults[a_id] = mults.get(a_id, 0.0) + (1.0 + (3 - int(a_d)) * 0.08) * 0.95
        return mults

    gw0_fixtures = season_fixtures[season_fixtures["gameweek"] == target_gw]
    gw0_counts: dict[int, int] = {}
    for h_tid, a_tid in zip(
        gw0_fixtures["home_team_id"], gw0_fixtures["away_team_id"], strict=False
    ):
        h_i = int(h_tid)
        a_i = int(a_tid)
        gw0_counts[h_i] = gw0_counts.get(h_i, 0) + 1
        gw0_counts[a_i] = gw0_counts.get(a_i, 0) + 1

    df["num_fixtures"] = df["team_id"].map(lambda tid: gw0_counts.get(int(tid), 0))

    gw0_mults = _gw_mults(target_gw)
    df["xpts"] = (
        df["base_ppg"]
        * df["availability"]
        * df["team_id"].map(lambda tid: gw0_mults.get(int(tid), 0.0))
    ).round(3)

    horizon_total = df["xpts"].copy()
    for step in range(1, max(1, horizon)):
        step_mults = _gw_mults(target_gw + step)
        step_xpts = (
            df["base_ppg"]
            * df["availability"]
            * df["team_id"].map(lambda tid: step_mults.get(int(tid), 0.0))
        )
        horizon_total = horizon_total + (decay**step) * step_xpts

    df["horizon_xpts"] = horizon_total.round(3)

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
        "base_ppg",
        "xpts",
        "horizon_xpts",
    ]
    return target_gw, df[cols].sort_values("horizon_xpts", ascending=False).reset_index(drop=True)
