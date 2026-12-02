"""Bookmaker closing & pre-match odds ingestion from Football-Data.co.uk."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import httpx
import pandas as pd

from fpl_optimizer.config import BRONZE_DIR

logger = logging.getLogger(__name__)

FOOTBALL_DATA_BASE = "https://www.football-data.co.uk/mmz4281"
THE_ODDS_API_URL = "https://api.the-odds-api.com/v4/sports/soccer_epl/odds"

# Map The Odds API full team names -> canonical FPL short_name
ODDS_API_TEAM_MAP: dict[str, str] = {
    "Arsenal": "ARS",
    "Aston Villa": "AVL",
    "AFC Bournemouth": "BOU",
    "Bournemouth": "BOU",
    "Brentford": "BRE",
    "Brighton and Hove Albion": "BHA",
    "Burnley": "BUR",
    "Chelsea": "CHE",
    "Coventry City": "COV",
    "Crystal Palace": "CRY",
    "Everton": "EVE",
    "Fulham": "FUL",
    "Hull City": "HUL",
    "Ipswich Town": "IPS",
    "Leeds United": "LEE",
    "Leicester City": "LEI",
    "Liverpool": "LIV",
    "Luton Town": "LUT",
    "Manchester City": "MCI",
    "Manchester United": "MUN",
    "Newcastle United": "NEW",
    "Nottingham Forest": "NFO",
    "Sheffield United": "SHU",
    "Southampton": "SOU",
    "Sunderland": "SUN",
    "Tottenham Hotspur": "TOT",
    "West Ham United": "WHU",
    "Wolverhampton Wanderers": "WOL",
}

# Map Football-Data.co.uk team names -> canonical FPL short_name
FOOTBALL_DATA_TEAM_MAP: dict[str, str] = {
    "Arsenal": "ARS",
    "Aston Villa": "AVL",
    "Bournemouth": "BOU",
    "Brentford": "BRE",
    "Brighton": "BHA",
    "Burnley": "BUR",
    "Cardiff": "CAR",
    "Chelsea": "CHE",
    "Coventry": "COV",
    "Crystal Palace": "CRY",
    "Everton": "EVE",
    "Fulham": "FUL",
    "Huddersfield": "HUD",
    "Hull": "HUL",
    "Ipswich": "IPS",
    "Leeds": "LEE",
    "Leicester": "LEI",
    "Liverpool": "LIV",
    "Luton": "LUT",
    "Man City": "MCI",
    "Man United": "MUN",
    "Middlesbrough": "MID",
    "Newcastle": "NEW",
    "Norwich": "NOR",
    "Nott'm Forest": "NFO",
    "Sheffield United": "SHU",
    "Southampton": "SOU",
    "Stoke": "STK",
    "Sunderland": "SUN",
    "Swansea": "SWA",
    "Tottenham": "TOT",
    "Watford": "WAT",
    "West Brom": "WBA",
    "West Ham": "WHU",
    "Wolves": "WOL",
}


def season_to_fd_code(season: str) -> str:
    """Convert '2024-25' -> '2425' for Football-Data.co.uk URLs."""
    parts = season.split("-")
    if len(parts) != 2:
        raise ValueError(f"Expected season format 'YYYY-YY', got '{season}'.")
    return f"{parts[0][-2:]}{parts[1][-2:]}"


def devig_1x2_odds(h_odds: float, d_odds: float, a_odds: float) -> tuple[float, float, float]:
    """Convert decimal 1X2 odds into de-vigged implied probabilities summing to 1.0."""
    if h_odds <= 1.0 or d_odds <= 1.0 or a_odds <= 1.0:
        return 0.34, 0.32, 0.34
    raw_h, raw_d, raw_a = 1.0 / h_odds, 1.0 / d_odds, 1.0 / a_odds
    total = raw_h + raw_d + raw_a
    return raw_h / total, raw_d / total, raw_a / total


def ingest_football_data_odds(
    seasons: list[str],
    bronze_root: Path = BRONZE_DIR,
    timeout_sec: float = 20.0,
    transport: httpx.BaseTransport | None = None,
) -> Path:
    """Download Premier League E0.csv match odds for `seasons` into data/bronze/odds/."""
    odds_dir = bronze_root / "odds"
    odds_dir.mkdir(parents=True, exist_ok=True)

    with httpx.Client(timeout=timeout_sec, follow_redirects=True, transport=transport) as http:
        for season in seasons:
            code = season_to_fd_code(season)
            url = f"{FOOTBALL_DATA_BASE}/{code}/E0.csv"
            logger.info("Downloading Football-Data odds for %s (%s)...", season, url)
            resp = http.get(url)
            if resp.status_code == 200:
                (odds_dir / f"E0_{season}.csv").write_bytes(resp.content)
            else:
                logger.warning("Odds not available for %s (HTTP %d)", season, resp.status_code)

    return odds_dir


def parse_odds_csv(csv_path: Path, season: str) -> pd.DataFrame:
    """Parse a Football-Data.co.uk E0.csv into normalized match probabilities."""
    df = pd.read_csv(csv_path, encoding="latin-1")
    if df.empty or "HomeTeam" not in df.columns or "AwayTeam" not in df.columns:
        return pd.DataFrame()

    # Prefer Bet365 closing/opening odds, fall back to market average
    h_col = next((c for c in ["B365H", "AvgH", "PSH"] if c in df.columns), None)
    d_col = next((c for c in ["B365D", "AvgD", "PSD"] if c in df.columns), None)
    a_col = next((c for c in ["B365A", "AvgA", "PSA"] if c in df.columns), None)
    if not (h_col and d_col and a_col):
        return pd.DataFrame()

    o25_col = next((c for c in ["B365>2.5", "Avg>2.5", "P>2.5"] if c in df.columns), None)
    u25_col = next((c for c in ["B365<2.5", "Avg<2.5", "P<2.5"] if c in df.columns), None)

    rows = []
    for r in df.to_dict(orient="records"):
        h_raw = pd.to_numeric(r.get(h_col), errors="coerce")
        d_raw = pd.to_numeric(r.get(d_col), errors="coerce")
        a_raw = pd.to_numeric(r.get(a_col), errors="coerce")
        if pd.isna(h_raw) or pd.isna(d_raw) or pd.isna(a_raw):
            continue

        p_h, p_d, p_a = devig_1x2_odds(float(h_raw), float(d_raw), float(a_raw))

        imp_o25 = 0.52
        if o25_col and u25_col:
            o_raw = pd.to_numeric(r.get(o25_col), errors="coerce")
            u_raw = pd.to_numeric(r.get(u25_col), errors="coerce")
            if pd.notna(o_raw) and pd.notna(u_raw) and float(o_raw) > 1.0 and float(u_raw) > 1.0:
                ro, ru = 1.0 / float(o_raw), 1.0 / float(u_raw)
                imp_o25 = ro / (ro + ru)

        date_parsed = pd.to_datetime(r.get("Date"), dayfirst=True, errors="coerce")
        match_date = date_parsed.strftime("%Y-%m-%d") if pd.notna(date_parsed) else ""

        h_team = FOOTBALL_DATA_TEAM_MAP.get(str(r["HomeTeam"]).strip(), str(r["HomeTeam"]).strip())
        a_team = FOOTBALL_DATA_TEAM_MAP.get(str(r["AwayTeam"]).strip(), str(r["AwayTeam"]).strip())
        rows.append(
            {
                "season": season,
                "match_date": match_date,
                "home_short": h_team,
                "away_short": a_team,
                "imp_home_win": round(p_h, 4),
                "imp_draw": round(p_d, 4),
                "imp_away_win": round(p_a, 4),
                "imp_over25_prob": round(imp_o25, 4),
            }
        )
    return pd.DataFrame(rows)


def ingest_live_epl_odds(
    api_key: str,
    bronze_root: Path = BRONZE_DIR,
    timeout_sec: float = 15.0,
    transport: httpx.BaseTransport | None = None,
) -> Path:
    """Fetch upcoming Premier League 1X2 odds from The Odds API into data/bronze/odds/."""
    odds_dir = bronze_root / "odds"
    odds_dir.mkdir(parents=True, exist_ok=True)
    out_path = odds_dir / "live_epl_odds.json"

    params = {
        "apiKey": api_key,
        "regions": "uk",
        "markets": "h2h,totals",
        "oddsFormat": "decimal",
    }
    with httpx.Client(timeout=timeout_sec, transport=transport) as http:
        resp = http.get(THE_ODDS_API_URL, params=params)
        resp.raise_for_status()
        payload = resp.json()

    out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    logger.info("Saved %d live EPL match odds from The Odds API to %s", len(payload), out_path)
    return out_path


def parse_live_odds_payload(payload: list[dict[str, Any]]) -> pd.DataFrame:
    """Convert The Odds API JSON payload into averaged, de-vigged 1X2 probabilities."""
    rows = []
    for match in payload:
        h_name = str(match.get("home_team", "")).strip()
        a_name = str(match.get("away_team", "")).strip()
        h_short = ODDS_API_TEAM_MAP.get(h_name, h_name)
        a_short = ODDS_API_TEAM_MAP.get(a_name, a_name)

        h_odds_list: list[float] = []
        d_odds_list: list[float] = []
        a_odds_list: list[float] = []
        o25_list: list[float] = []
        u25_list: list[float] = []

        for bk in match.get("bookmakers", []):
            for mkt in bk.get("markets", []):
                if mkt.get("key") == "h2h":
                    prices = {o.get("name"): float(o.get("price", 0.0)) for o in mkt.get("outcomes", [])}
                    if h_name in prices and a_name in prices and "Draw" in prices:
                        h_odds_list.append(prices[h_name])
                        d_odds_list.append(prices["Draw"])
                        a_odds_list.append(prices[a_name])
                elif mkt.get("key") == "totals":
                    over_p = next(
                        (float(o.get("price", 0.0)) for o in mkt.get("outcomes", []) if o.get("name") == "Over" and float(o.get("point") or 0) == 2.5),
                        None,
                    )
                    under_p = next(
                        (float(o.get("price", 0.0)) for o in mkt.get("outcomes", []) if o.get("name") == "Under" and float(o.get("point") or 0) == 2.5),
                        None,
                    )
                    if over_p and under_p and over_p > 1.0 and under_p > 1.0:
                        o25_list.append(over_p)
                        u25_list.append(under_p)

        if not h_odds_list:
            continue

        avg_h = sum(h_odds_list) / len(h_odds_list)
        avg_d = sum(d_odds_list) / len(d_odds_list)
        avg_a = sum(a_odds_list) / len(a_odds_list)
        p_h, p_d, p_a = devig_1x2_odds(avg_h, avg_d, avg_a)

        imp_o25 = 0.52
        if o25_list and u25_list:
            ro = 1.0 / (sum(o25_list) / len(o25_list))
            ru = 1.0 / (sum(u25_list) / len(u25_list))
            imp_o25 = ro / (ro + ru)

        ko = str(match.get("commence_time") or "")
        rows.append(
            {
                "match_date": ko[:10] if len(ko) >= 10 else "",
                "home_short": h_short,
                "away_short": a_short,
                "imp_home_win": round(p_h, 4),
                "imp_draw": round(p_d, 4),
                "imp_away_win": round(p_a, 4),
                "imp_over25_prob": round(imp_o25, 4),
            }
        )
    return pd.DataFrame(rows)
