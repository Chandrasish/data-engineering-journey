"""Build the Silver-layer SQLite warehouse from Bronze FPL & Vaastav data."""

from __future__ import annotations

import json
import logging
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

import pandas as pd

from fpl_optimizer.config import BRONZE_DIR, POSITION_MAP, SILVER_DIR
from fpl_optimizer.ingestion.bronze import find_latest_snapshot
from fpl_optimizer.ingestion.odds import parse_live_odds_payload, parse_odds_csv
from fpl_optimizer.ingestion.understat import normalize_player_name, parse_understat_season

logger = logging.getLogger(__name__)

PLAYER_GW_COLUMNS = [
    "season",
    "gameweek",
    "player_id",
    "norm_name",
    "position",
    "team_short",
    "opp_short",
    "kickoff_date",
    "opponent_team_id",
    "was_home",
    "is_penalty_taker",
    "is_corner_taker",
    "is_fk_taker",
    "minutes",
    "total_points",
    "goals_scored",
    "assists",
    "clean_sheets",
    "goals_conceded",
    "saves",
    "yellow_cards",
    "red_cards",
    "bonus",
    "bps",
    "influence",
    "creativity",
    "threat",
    "ict_index",
    "expected_goals",
    "expected_assists",
    "expected_goal_involvements",
    "expected_goals_conceded",
    "value_tenths",
    "selected",
]


def compute_selling_price_tenths(purchase_price: int, current_price: int) -> int:
    """Compute official FPL selling price (in £0.1m tenths).

    If a player rises in price, the manager keeps 50% of the profit rounded down
    to the nearest £0.1m. If the player drops, selling price equals current price.
    """
    if current_price <= purchase_price:
        return current_price
    profit = current_price - purchase_price
    return purchase_price + (profit // 2)


def infer_season_label(bootstrap: dict[str, Any], fixtures: list[dict[str, Any]]) -> str:
    """Infer season label like '2026-27' from fixture kickoff dates or event deadlines."""
    dates: list[str] = [
        f["kickoff_time"] for f in fixtures if f.get("kickoff_time")
    ]
    if not dates:
        dates = [
            e["deadline_time"] for e in bootstrap.get("events", []) if e.get("deadline_time")
        ]
    if not dates:
        return "current"

    first_date = min(dates)
    year = int(first_date[:4])
    month = int(first_date[5:7])
    start_year = year if month >= 7 else year - 1
    return f"{start_year}-{str(start_year + 1)[-2:]}"


def _safe_int(val: Any, default: int = 0) -> int:
    if val is None or val == "":
        return default
    return int(val)


def _safe_float(val: Any, default: float = 0.0) -> float:
    if val is None or val == "":
        return default
    return float(val)


def _normalize_teams(bootstrap: dict[str, Any], season: str) -> pd.DataFrame:
    rows = []
    for t in bootstrap.get("teams", []):
        rows.append(
            {
                "season": season,
                "team_id": int(t["id"]),
                "name": t["name"],
                "short_name": t["short_name"],
                "strength": _safe_int(t.get("strength")),
                "strength_overall_home": _safe_int(t.get("strength_overall_home")),
                "strength_overall_away": _safe_int(t.get("strength_overall_away")),
                "strength_attack_home": _safe_int(t.get("strength_attack_home")),
                "strength_attack_away": _safe_int(t.get("strength_attack_away")),
                "strength_defence_home": _safe_int(t.get("strength_defence_home")),
                "strength_defence_away": _safe_int(t.get("strength_defence_away")),
            }
        )
    return pd.DataFrame(rows)


def _normalize_players(bootstrap: dict[str, Any], season: str) -> pd.DataFrame:
    rows = []
    for p in bootstrap.get("elements", []):
        rows.append(
            {
                "season": season,
                "player_id": int(p["id"]),
                "web_name": p["web_name"],
                "first_name": p.get("first_name") or "",
                "second_name": p.get("second_name") or "",
                "position": POSITION_MAP.get(int(p["element_type"]), "UNK"),
                "team_id": int(p["team"]),
                "now_cost_tenths": _safe_int(p.get("now_cost")),
                "status": p.get("status") or "a",
                "chance_of_playing_next_round": p.get("chance_of_playing_next_round"),
                "news": p.get("news") or "",
                "total_points": _safe_int(p.get("total_points")),
                "minutes": _safe_int(p.get("minutes")),
                "selected_by_percent": _safe_float(p.get("selected_by_percent")),
                "penalties_order": p.get("penalties_order"),
                "corners_order": p.get("corners_and_indirect_freekicks_order"),
                "direct_freekicks_order": p.get("direct_freekicks_order"),
            }
        )
    return pd.DataFrame(rows)


def _normalize_fixtures(fixtures: list[dict[str, Any]], season: str) -> pd.DataFrame:
    rows = []
    for f in fixtures:
        rows.append(
            {
                "season": season,
                "fixture_id": int(f["id"]),
                "gameweek": int(f["event"]) if f.get("event") is not None else None,
                "kickoff_time": f.get("kickoff_time"),
                "home_team_id": int(f["team_h"]),
                "away_team_id": int(f["team_a"]),
                "home_score": f.get("team_h_score"),
                "away_score": f.get("team_a_score"),
                "finished": int(bool(f.get("finished", False))),
                "home_difficulty": _safe_int(f.get("team_h_difficulty"), default=3),
                "away_difficulty": _safe_int(f.get("team_a_difficulty"), default=3),
            }
        )
    return pd.DataFrame(rows)


def _normalize_current_player_histories(
    snapshot_dir: Path,
    season: str,
    players_df: pd.DataFrame,
    teams_df: pd.DataFrame,
    bronze_root: Path | None = None,
) -> pd.DataFrame:
    history_dir = snapshot_dir / "player_histories"
    if not history_dir.exists() or not any(history_dir.glob("*.json")):
        # Fall back to the most recent snapshot that has player_histories
        if bronze_root is not None:
            candidates = sorted(
                p
                for p in (bronze_root / "fpl").glob("gw_*/snapshot_*/player_histories")
                if any(p.glob("*.json"))
            )
            if candidates:
                history_dir = candidates[-1]
        if not history_dir.exists() or not any(history_dir.glob("*.json")):
            return pd.DataFrame(columns=PLAYER_GW_COLUMNS)

    team_short_map = dict(
        zip(teams_df["team_id"].astype(int), teams_df["short_name"], strict=False)
    )
    p_meta = players_df.set_index("player_id")

    rows: list[dict[str, Any]] = []
    for file_path in sorted(history_dir.glob("*.json")):
        payload = json.loads(file_path.read_text(encoding="utf-8"))
        for h in payload.get("history", []):
            pid = int(h["element"])
            opp_id = int(h["opponent_team"])
            if pid in p_meta.index:
                pm = p_meta.loc[pid]
                pos = str(pm["position"])
                full_name = f"{pm['first_name']} {pm['second_name']}".strip() or str(pm["web_name"])
                n_name = normalize_player_name(full_name)
                t_short = team_short_map.get(int(pm["team_id"]), "")
                pen_flag = int(pm["penalties_order"] == 1) if pd.notna(pm["penalties_order"]) else 0
                cor_flag = int(pm["corners_order"] == 1) if pd.notna(pm["corners_order"]) else 0
                fk_flag = (
                    int(pm["direct_freekicks_order"] == 1)
                    if pd.notna(pm["direct_freekicks_order"])
                    else 0
                )
            else:
                pos, n_name, t_short, pen_flag, cor_flag, fk_flag = "UNK", "", "", 0, 0, 0

            ko = str(h.get("kickoff_time") or "")
            rows.append(
                {
                    "season": season,
                    "gameweek": int(h["round"]),
                    "player_id": pid,
                    "norm_name": n_name,
                    "position": pos,
                    "team_short": t_short,
                    "opp_short": team_short_map.get(opp_id, ""),
                    "kickoff_date": ko[:10] if len(ko) >= 10 else "",
                    "opponent_team_id": opp_id,
                    "was_home": int(bool(h["was_home"])),
                    "is_penalty_taker": pen_flag,
                    "is_corner_taker": cor_flag,
                    "is_fk_taker": fk_flag,
                    "minutes": int(h["minutes"]),
                    "total_points": int(h["total_points"]),
                    "goals_scored": int(h["goals_scored"]),
                    "assists": int(h["assists"]),
                    "clean_sheets": int(h["clean_sheets"]),
                    "goals_conceded": int(h["goals_conceded"]),
                    "saves": int(h["saves"]),
                    "yellow_cards": int(h["yellow_cards"]),
                    "red_cards": int(h["red_cards"]),
                    "bonus": int(h["bonus"]),
                    "bps": int(h["bps"]),
                    "influence": float(h.get("influence", 0.0) or 0.0),
                    "creativity": float(h.get("creativity", 0.0) or 0.0),
                    "threat": float(h.get("threat", 0.0) or 0.0),
                    "ict_index": float(h.get("ict_index", 0.0) or 0.0),
                    "expected_goals": float(h.get("expected_goals", 0.0) or 0.0),
                    "expected_assists": float(h.get("expected_assists", 0.0) or 0.0),
                    "expected_goal_involvements": float(
                        h.get("expected_goal_involvements", 0.0) or 0.0
                    ),
                    "expected_goals_conceded": float(
                        h.get("expected_goals_conceded", 0.0) or 0.0
                    ),
                    "value_tenths": int(h["value"]),
                    "selected": int(h.get("selected", 0)),
                }
            )
    return pd.DataFrame(rows, columns=PLAYER_GW_COLUMNS)


def _numeric_col(
    df: pd.DataFrame, col: str, default: float = 0.0, as_int: bool = False
) -> pd.Series:
    """Safely extract and coerce a numeric column, returning a Series of defaults if missing."""
    if col not in df.columns:
        series = pd.Series(default, index=df.index)
    else:
        series = pd.to_numeric(df[col], errors="coerce").fillna(default)
    return series.astype(int) if as_int else series.astype(float)


def _read_csv_with_fallback(path: Path) -> pd.DataFrame:
    """Read a CSV trying UTF-8 first, then falling back to latin-1 for older archives."""
    try:
        return pd.read_csv(path, low_memory=False, encoding="utf-8")
    except UnicodeDecodeError:
        return pd.read_csv(path, low_memory=False, encoding="latin-1")


def _normalize_vaastav_seasons(bronze_root: Path) -> pd.DataFrame:
    vaastav_dir = bronze_root / "vaastav"
    if not vaastav_dir.exists():
        return pd.DataFrame(columns=PLAYER_GW_COLUMNS)

    frames: list[pd.DataFrame] = []
    for season_dir in sorted(vaastav_dir.iterdir()):
        merged_path = season_dir / "merged_gw.csv"
        if not season_dir.is_dir() or not merged_path.exists():
            continue

        raw = _read_csv_with_fallback(merged_path)
        season = season_dir.name
        player_ids = _numeric_col(raw, "element", 0, as_int=True)
        opp_ids = _numeric_col(raw, "opponent_team", 0, as_int=True)

        # Resolve position & set-piece duties from players_raw.csv when available
        pos_map: dict[int, str] = {}
        name_map: dict[int, str] = {}
        team_id_map: dict[int, int] = {}
        pen_map: dict[int, int] = {}
        cor_map: dict[int, int] = {}
        fk_map: dict[int, int] = {}
        players_raw_path = season_dir / "players_raw.csv"
        if players_raw_path.exists():
            praw = _read_csv_with_fallback(players_raw_path)
            has_team_col = "team" in praw.columns
            for pr in praw.to_dict(orient="records"):
                pid_r = int(pr["id"])
                pos_map[pid_r] = POSITION_MAP.get(_safe_int(pr.get("element_type")), "UNK")
                full_n = f"{pr.get('first_name', '')} {pr.get('second_name', '')}".strip()
                name_map[pid_r] = normalize_player_name(full_n or str(pr.get("web_name", "")))
                if has_team_col and pd.notna(pr.get("team")):
                    team_id_map[pid_r] = int(pr["team"])
                pen_map[pid_r] = int(pr.get("penalties_order") == 1)
                cor_map[pid_r] = int(pr.get("corners_and_indirect_freekicks_order") == 1)
                fk_map[pid_r] = int(pr.get("direct_freekicks_order") == 1)

        if "position" in raw.columns:
            pos_series = (
                raw["position"]
                .astype(str)
                .replace({"GK": "GKP"})
                .where(raw["position"].notna(), "UNK")
            )
        else:
            pos_series = player_ids.map(lambda pid: pos_map.get(int(pid), "UNK"))

        team_short_map: dict[int, str] = {}
        teams_path = season_dir / "teams.csv"
        if teams_path.exists():
            traw = _read_csv_with_fallback(teams_path)
            team_short_map = dict(
                zip(traw["id"].astype(int), traw["short_name"].astype(str), strict=False)
            )

        opp_short_series = opp_ids.map(lambda oid: team_short_map.get(int(oid), ""))
        if team_short_map and team_id_map:
            team_short_series = player_ids.map(
                lambda pid: team_short_map.get(team_id_map.get(int(pid), -1), "")
            )
        else:
            team_short_series = pd.Series("", index=raw.index)

        ko_series = (
            raw["kickoff_time"].astype(str).str.slice(0, 10)
            if "kickoff_time" in raw.columns
            else pd.Series("", index=raw.index)
        )

        df = pd.DataFrame(
            {
                "season": season,
                "gameweek": _numeric_col(raw, "round", 0, as_int=True),
                "player_id": player_ids,
                "norm_name": player_ids.map(lambda pid: name_map.get(int(pid), "")),
                "position": pos_series,
                "team_short": team_short_series,
                "opp_short": opp_short_series,
                "kickoff_date": ko_series,
                "opponent_team_id": opp_ids,
                "was_home": raw["was_home"].astype(bool).astype(int),
                "is_penalty_taker": player_ids.map(lambda pid: pen_map.get(int(pid), 0)),
                "is_corner_taker": player_ids.map(lambda pid: cor_map.get(int(pid), 0)),
                "is_fk_taker": player_ids.map(lambda pid: fk_map.get(int(pid), 0)),
                "minutes": _numeric_col(raw, "minutes", 0, as_int=True),
                "total_points": _numeric_col(raw, "total_points", 0, as_int=True),
                "goals_scored": _numeric_col(raw, "goals_scored", 0, as_int=True),
                "assists": _numeric_col(raw, "assists", 0, as_int=True),
                "clean_sheets": _numeric_col(raw, "clean_sheets", 0, as_int=True),
                "goals_conceded": _numeric_col(raw, "goals_conceded", 0, as_int=True),
                "saves": _numeric_col(raw, "saves", 0, as_int=True),
                "yellow_cards": _numeric_col(raw, "yellow_cards", 0, as_int=True),
                "red_cards": _numeric_col(raw, "red_cards", 0, as_int=True),
                "bonus": _numeric_col(raw, "bonus", 0, as_int=True),
                "bps": _numeric_col(raw, "bps", 0, as_int=True),
                "influence": _numeric_col(raw, "influence", 0.0),
                "creativity": _numeric_col(raw, "creativity", 0.0),
                "threat": _numeric_col(raw, "threat", 0.0),
                "ict_index": _numeric_col(raw, "ict_index", 0.0),
                "expected_goals": _numeric_col(raw, "expected_goals", 0.0),
                "expected_assists": _numeric_col(raw, "expected_assists", 0.0),
                "expected_goal_involvements": _numeric_col(
                    raw, "expected_goal_involvements", 0.0
                ),
                "expected_goals_conceded": _numeric_col(
                    raw, "expected_goals_conceded", 0.0
                ),
                "value_tenths": _numeric_col(raw, "value", 0, as_int=True),
                "selected": _numeric_col(raw, "selected", 0, as_int=True),
            }
        )
        frames.append(df)

    if not frames:
        return pd.DataFrame(columns=PLAYER_GW_COLUMNS)
    return pd.concat(frames, ignore_index=True)


def _normalize_manager_picks(
    snapshot_dir: Path,
    manifest: dict[str, Any],
    players_df: pd.DataFrame,
    gw1_price_map: dict[int, int] | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    team_id = manifest.get("team_id")
    current_gw = manifest.get("current_gw")
    if team_id is None or current_gw is None:
        return pd.DataFrame(), pd.DataFrame()

    picks_path = snapshot_dir / f"entry_{team_id}_gw{int(current_gw):02d}_picks.json"
    transfers_path = snapshot_dir / f"entry_{team_id}_transfers.json"
    if not picks_path.exists():
        return pd.DataFrame(), pd.DataFrame()

    picks_payload = json.loads(picks_path.read_text(encoding="utf-8"))
    transfers = (
        json.loads(transfers_path.read_text(encoding="utf-8"))
        if transfers_path.exists()
        else []
    )

    # Latest transfer-in price per player (sorted oldest -> newest or by time)
    purchase_price_map: dict[int, int] = {}
    for tr in sorted(transfers, key=lambda x: x.get("time", "")):
        purchase_price_map[int(tr["element_in"])] = int(tr["element_in_cost"])

    current_price_map = dict(
        zip(players_df["player_id"], players_df["now_cost_tenths"], strict=False)
    )

    rows = []
    for pick in picks_payload.get("picks", []):
        pid = int(pick["element"])
        now_cost = int(current_price_map.get(pid, 0))
        purchase_cost = purchase_price_map.get(
            pid, (gw1_price_map or {}).get(pid, now_cost)
        )
        sell_cost = compute_selling_price_tenths(purchase_cost, now_cost)
        rows.append(
            {
                "team_id": int(team_id),
                "gameweek": int(current_gw),
                "player_id": pid,
                "position_slot": int(pick["position"]),
                "multiplier": int(pick["multiplier"]),
                "is_captain": int(bool(pick["is_captain"])),
                "is_vice_captain": int(bool(pick["is_vice_captain"])),
                "now_cost_tenths": now_cost,
                "purchase_price_tenths": purchase_cost,
                "selling_price_tenths": sell_cost,
            }
        )

    eh = picks_payload.get("entry_history") or {}
    entry_path = snapshot_dir / f"entry_{team_id}.json"
    team_name = f"Team {team_id}"
    if entry_path.exists():
        entry_payload = json.loads(entry_path.read_text(encoding="utf-8"))
        if entry_payload.get("name"):
            team_name = str(entry_payload["name"])

    state_df = pd.DataFrame(
        [
            {
                "team_id": int(team_id),
                "team_name": team_name,
                "gameweek": int(current_gw),
                "bank_tenths": _safe_int(eh.get("bank")),
                "value_tenths": _safe_int(eh.get("value")),
                "event_transfers": _safe_int(eh.get("event_transfers")),
                "active_chip": picks_payload.get("active_chip"),
            }
        ]
    )
    return pd.DataFrame(rows), state_df


def _normalize_match_odds(bronze_root: Path) -> pd.DataFrame:
    odds_dir = bronze_root / "odds"
    if not odds_dir.exists():
        return pd.DataFrame()
    frames = []
    for csv_path in sorted(odds_dir.glob("E0_*.csv")):
        season = csv_path.stem.replace("E0_", "", 1)
        parsed = parse_odds_csv(csv_path, season)
        if not parsed.empty:
            frames.append(parsed)
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def _normalize_understat(bronze_root: Path) -> pd.DataFrame:
    us_dir = bronze_root / "understat"
    if not us_dir.exists():
        return pd.DataFrame()
    frames = []
    for json_path in sorted(us_dir.glob("epl_*.json")):
        season = json_path.stem.replace("epl_", "", 1)
        parsed = parse_understat_season(json_path, season)
        if not parsed.empty:
            frames.append(parsed)
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def build_silver_warehouse(
    bronze_root: Path = BRONZE_DIR,
    silver_root: Path = SILVER_DIR,
) -> Path:
    """Materialize cleaned Silver tables into data/silver/fpl.db."""
    snapshot_dir = find_latest_snapshot(bronze_root)
    if snapshot_dir is None:
        raise FileNotFoundError("No Bronze FPL snapshot found. Run `ingest` first.")

    manifest = json.loads((snapshot_dir / "manifest.json").read_text(encoding="utf-8"))
    bootstrap = json.loads((snapshot_dir / "bootstrap_static.json").read_text(encoding="utf-8"))
    fixtures = json.loads((snapshot_dir / "fixtures.json").read_text(encoding="utf-8"))

    season = infer_season_label(bootstrap, fixtures)
    teams_df = _normalize_teams(bootstrap, season)
    players_df = _normalize_players(bootstrap, season)
    fixtures_df = _normalize_fixtures(fixtures, season)
    gameweeks_df = pd.DataFrame(
        [
            {
                "season": season,
                "gameweek": int(e["id"]),
                "deadline_time": e.get("deadline_time"),
                "is_current": int(bool(e.get("is_current", False))),
                "is_next": int(bool(e.get("is_next", False))),
                "finished": int(bool(e.get("finished", False))),
            }
            for e in bootstrap.get("events", [])
        ]
    )

    current_gw_df = _normalize_current_player_histories(
        snapshot_dir, season, players_df, teams_df, bronze_root=bronze_root
    )
    vaastav_gw_df = _normalize_vaastav_seasons(bronze_root)
    gw_frames = [df for df in (vaastav_gw_df, current_gw_df) if not df.empty]
    player_gw_df = (
        pd.concat(gw_frames, ignore_index=True)
        if gw_frames
        else pd.DataFrame(columns=PLAYER_GW_COLUMNS)
    )

    gw1_price_map: dict[int, int] = {}
    if not current_gw_df.empty and "value_tenths" in current_gw_df.columns:
        gw1_rows = current_gw_df[current_gw_df["gameweek"] == 1]
        gw1_price_map = dict(
            zip(
                gw1_rows["player_id"].astype(int),
                gw1_rows["value_tenths"].astype(int),
                strict=False,
            )
        )

    picks_df, state_df = _normalize_manager_picks(
        snapshot_dir, manifest, players_df, gw1_price_map=gw1_price_map
    )
    team_id = manifest.get("team_id")
    chips_df = pd.DataFrame()
    if team_id is not None:
        hist_path = snapshot_dir / f"entry_{team_id}_history.json"
        if hist_path.exists():
            hist_payload = json.loads(hist_path.read_text(encoding="utf-8"))
            chip_rows = [
                {
                    "team_id": int(team_id),
                    "chip_name": str(c["name"]),
                    "gameweek": int(c["event"]),
                }
                for c in hist_payload.get("chips", [])
            ]
            if chip_rows:
                chips_df = pd.DataFrame(chip_rows)
    odds_df = _normalize_match_odds(bronze_root)
    understat_df = _normalize_understat(bronze_root)
    live_odds_path = bronze_root / "odds" / "live_epl_odds.json"
    live_odds_df = (
        parse_live_odds_payload(json.loads(live_odds_path.read_text(encoding="utf-8")))
        if live_odds_path.exists()
        else pd.DataFrame()
    )

    silver_root.mkdir(parents=True, exist_ok=True)
    db_path = silver_root / "fpl.db"

    with closing(sqlite3.connect(db_path)) as conn, conn:
        teams_df.to_sql("teams", conn, if_exists="replace", index=False)
        players_df.to_sql("players", conn, if_exists="replace", index=False)
        fixtures_df.to_sql("fixtures", conn, if_exists="replace", index=False)
        if not gameweeks_df.empty:
            gameweeks_df.to_sql("gameweeks", conn, if_exists="replace", index=False)
        player_gw_df.to_sql("player_gw_stats", conn, if_exists="replace", index=False)
        if not picks_df.empty:
            picks_df.to_sql("manager_picks", conn, if_exists="replace", index=False)
        if not state_df.empty:
            state_df.to_sql("manager_state", conn, if_exists="replace", index=False)
        if not chips_df.empty:
            chips_df.to_sql("manager_chips", conn, if_exists="replace", index=False)
        if not odds_df.empty:
            odds_df.to_sql("match_odds", conn, if_exists="replace", index=False)
        if not live_odds_df.empty:
            live_odds_df.to_sql("live_match_odds", conn, if_exists="replace", index=False)
        if not understat_df.empty:
            understat_df.to_sql("understat_player_season", conn, if_exists="replace", index=False)

        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_pgw_season_gw_player "
            "ON player_gw_stats (season, gameweek, player_id)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_fixtures_season_gw "
            "ON fixtures (season, gameweek)"
        )

    logger.info("Built Silver warehouse at %s", db_path)
    return db_path
