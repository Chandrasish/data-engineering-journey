from functools import partial
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import threading
import webbrowser

from dotenv import load_dotenv
import requests


ORG_TO_UK_TEAM = {
    "Arsenal FC": "Arsenal",
    "Aston Villa FC": "Aston Villa",
    "AFC Bournemouth": "Bournemouth",
    "Brentford FC": "Brentford",
    "Brighton & Hove Albion FC": "Brighton",
    "Burnley FC": "Burnley",
    "Chelsea FC": "Chelsea",
    "Coventry City FC": "Coventry",
    "Crystal Palace FC": "Crystal Palace",
    "Everton FC": "Everton",
    "Fulham FC": "Fulham",
    "Hull City AFC": "Hull",
    "Ipswich Town FC": "Ipswich",
    "Leeds United FC": "Leeds",
    "Leicester City FC": "Leicester",
    "Liverpool FC": "Liverpool",
    "Luton Town FC": "Luton",
    "Manchester City FC": "Man City",
    "Manchester United FC": "Man United",
    "Middlesbrough FC": "Middlesbrough",
    "Newcastle United FC": "Newcastle",
    "Norwich City FC": "Norwich",
    "Nottingham Forest FC": "Nott'm Forest",
    "Sheffield United FC": "Sheffield United",
    "Southampton FC": "Southampton",
    "Sunderland AFC": "Sunderland",
    "Tottenham Hotspur FC": "Tottenham",
    "Watford FC": "Watford",
    "West Bromwich Albion FC": "West Brom",
    "West Ham United FC": "West Ham",
    "Wolverhampton Wanderers FC": "Wolves",
}


def fetch_official_crests(season_year=2026):
    """Fetch official club crest URLs from football-data.org v4 using .env API key."""
    repo_root = Path(__file__).resolve().parents[3]
    load_dotenv(repo_root / ".env")
    api_key = os.getenv("FOOTBALL_DATA_API_KEY")
    if not api_key:
        print("FOOTBALL_DATA_API_KEY not set; using fallback SVG club crests.")
        return {}

    url = "https://api.football-data.org/v4/competitions/PL/teams"
    try:
        resp = requests.get(
            url,
            headers={"X-Auth-Token": api_key},
            params={"season": season_year},
            timeout=10,
        )
        resp.raise_for_status()
        teams = resp.json().get("teams", [])
    except Exception as exc:
        print(f"Could not fetch official crests from football-data.org: {exc}")
        return {}

    crests = {}
    for team in teams:
        org_name = team.get("name", "")
        crest = team.get("crest", "")
        if not org_name or not isinstance(crest, str) or not crest.startswith("https://"):
            continue
        uk_name = ORG_TO_UK_TEAM.get(org_name, org_name.removesuffix(" FC").removesuffix(" AFC"))
        crests[uk_name] = crest
    return crests


CLUB_METADATA = {
    "Arsenal": {"name": "Arsenal", "code": "ARS", "primary": "#EF0107", "secondary": "#FFFFFF"},
    "Aston Villa": {"name": "Aston Villa", "code": "AVL", "primary": "#670E36", "secondary": "#95BFE5"},
    "Bournemouth": {"name": "AFC Bournemouth", "code": "BOU", "primary": "#DA291C", "secondary": "#000000"},
    "Brentford": {"name": "Brentford", "code": "BRE", "primary": "#E30613", "secondary": "#FFFFFF"},
    "Brighton": {"name": "Brighton & Hove Albion", "code": "BHA", "primary": "#0057B8", "secondary": "#FFFFFF"},
    "Burnley": {"name": "Burnley", "code": "BUR", "primary": "#6C1D45", "secondary": "#99D6EA"},
    "Chelsea": {"name": "Chelsea", "code": "CHE", "primary": "#034694", "secondary": "#FFFFFF"},
    "Coventry": {"name": "Coventry City", "code": "COV", "primary": "#00AEEF", "secondary": "#FFFFFF"},
    "Crystal Palace": {"name": "Crystal Palace", "code": "CRY", "primary": "#1B458F", "secondary": "#C4122E"},
    "Everton": {"name": "Everton", "code": "EVE", "primary": "#003399", "secondary": "#FFFFFF"},
    "Fulham": {"name": "Fulham", "code": "FUL", "primary": "#111827", "secondary": "#FFFFFF"},
    "Hull": {"name": "Hull City", "code": "HUL", "primary": "#F59E0B", "secondary": "#111827"},
    "Ipswich": {"name": "Ipswich Town", "code": "IPS", "primary": "#0055A5", "secondary": "#FFFFFF"},
    "Leeds": {"name": "Leeds United", "code": "LEE", "primary": "#FFCD00", "secondary": "#1D428A"},
    "Leicester": {"name": "Leicester City", "code": "LEI", "primary": "#003090", "secondary": "#FDBE11"},
    "Liverpool": {"name": "Liverpool", "code": "LIV", "primary": "#C8102E", "secondary": "#F6EB61"},
    "Man City": {"name": "Manchester City", "code": "MCI", "primary": "#6CABDD", "secondary": "#1C2C5B"},
    "Man United": {"name": "Manchester United", "code": "MUN", "primary": "#DA291C", "secondary": "#FBE122"},
    "Newcastle": {"name": "Newcastle United", "code": "NEW", "primary": "#241F20", "secondary": "#FFFFFF"},
    "Nott'm Forest": {"name": "Nottingham Forest", "code": "NFO", "primary": "#DD0000", "secondary": "#FFFFFF"},
    "Southampton": {"name": "Southampton", "code": "SOU", "primary": "#D71920", "secondary": "#FFFFFF"},
    "Sunderland": {"name": "Sunderland", "code": "SUN", "primary": "#EB172B", "secondary": "#FFFFFF"},
    "Tottenham": {"name": "Tottenham Hotspur", "code": "TOT", "primary": "#132257", "secondary": "#FFFFFF"},
    "West Ham": {"name": "West Ham United", "code": "WHU", "primary": "#7A263A", "secondary": "#1BB1E7"},
    "Wolves": {"name": "Wolverhampton Wanderers", "code": "WOL", "primary": "#FDB913", "secondary": "#231F20"},
}


def get_club_info(team_key):
    """Return display name, short code, and colors for a club key."""
    if team_key in CLUB_METADATA:
        return {"key": team_key, **CLUB_METADATA[team_key]}
    code = "".join(ch for ch in team_key.upper() if ch.isalpha())[:3] or "EPL"
    return {
        "key": team_key,
        "name": team_key,
        "code": code,
        "primary": "#37003C",
        "secondary": "#00FF87",
    }


def build_dashboard_html(clubs, model_name, model_accuracy, season, matches_count=0):
    """Build the self-contained modern HTML/CSS/JS dashboard."""
    clubs_json = json.dumps(clubs).replace("<", "\\u003c")
    meta_json = json.dumps({
        "model_name": model_name or "Model",
        "model_accuracy": round((model_accuracy or 0.0) * 100, 1),
        "season": season,
        "matches_count": matches_count,
    }).replace("<", "\\u003c")

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Premier League Match Predictor</title>
  <link rel="icon" type="image/svg+xml" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'%3E%3Cdefs%3E%3ClinearGradient id='g' x1='0' y1='0' x2='1' y2='1'%3E%3Cstop offset='0%25' stop-color='%2337003c'/%3E%3Cstop offset='100%25' stop-color='%23070b14'/%3E%3C/linearGradient%3E%3C/defs%3E%3Cpath d='M10 8h44v26c0 14-22 24-22 24S10 48 10 34z' fill='url(%23g)' stroke='%2300ff87' stroke-width='4'/%3E%3Ccircle cx='32' cy='29' r='11' fill='none' stroke='%2300ff87' stroke-width='3'/%3E%3Cpolygon points='32,22 38,27 36,34 28,34 26,27' fill='%2300ff87'/%3E%3C/svg%3E" />
  <style>
    :root {{
      --bg: #070b14;
      --surface: rgba(17, 24, 39, 0.82);
      --surface-strong: #111827;
      --border: rgba(255, 255, 255, 0.09);
      --text: #f8fafc;
      --muted: #94a3b8;
      --accent: #00ff87;
      --accent-2: #38bdf8;
      --danger: #fb7185;
      --pl-purple: #37003c;
    }}

    * {{
      box-sizing: border-box;
      margin: 0;
      padding: 0;
    }}

    body {{
      font-family: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background:
        radial-gradient(circle at 15% 15%, rgba(55, 0, 60, 0.55), transparent 45%),
        radial-gradient(circle at 85% 20%, rgba(0, 255, 135, 0.14), transparent 40%),
        radial-gradient(circle at 50% 90%, rgba(56, 189, 248, 0.12), transparent 45%),
        var(--bg);
      color: var(--text);
      min-height: 100vh;
      padding: 32px 18px 48px;
      display: flex;
      justify-content: center;
      align-items: flex-start;
    }}

    .container {{
      width: 100%;
      max-width: 940px;
    }}

    .header {{
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
      margin-bottom: 26px;
    }}

    .title-group h1 {{
      font-size: 1.75rem;
      font-weight: 800;
      letter-spacing: -0.02em;
      background: linear-gradient(90deg, #ffffff, #cbd5e1);
      -webkit-background-clip: text;
      -webkit-text-fill-color: transparent;
    }}

    .title-group p {{
      color: var(--muted);
      font-size: 0.92rem;
      margin-top: 4px;
    }}

    .header-right {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 10px;
    }}

    .model-pill {{
      display: inline-flex;
      align-items: center;
      gap: 8px;
      padding: 8px 14px;
      border-radius: 999px;
      background: rgba(0, 255, 135, 0.08);
      border: 1px solid rgba(0, 255, 135, 0.25);
      color: var(--accent);
      font-size: 0.82rem;
      font-weight: 600;
    }}

    .retrain-btn {{
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 8px 14px;
      border-radius: 999px;
      background: rgba(56, 189, 248, 0.1);
      border: 1px solid rgba(56, 189, 248, 0.3);
      color: var(--accent-2);
      font-size: 0.82rem;
      font-weight: 600;
      cursor: pointer;
      transition: background 0.15s ease, border-color 0.15s ease, opacity 0.15s ease;
    }}

    .retrain-btn:hover:not(:disabled) {{
      background: rgba(56, 189, 248, 0.18);
      border-color: rgba(56, 189, 248, 0.5);
    }}

    .retrain-btn:disabled {{
      opacity: 0.55;
      cursor: not-allowed;
    }}

    .status-msg {{
      color: var(--accent);
      font-size: 0.84rem;
      font-weight: 600;
      min-height: 18px;
    }}

    .dot {{
      width: 8px;
      height: 8px;
      border-radius: 50%;
      background: var(--accent);
      box-shadow: 0 0 10px var(--accent);
    }}

    .matchup-grid {{
      display: grid;
      grid-template-columns: 1fr auto 1fr;
      gap: 18px;
      align-items: stretch;
    }}

    .team-card {{
      background: var(--surface);
      backdrop-filter: blur(16px);
      border: 1px solid var(--border);
      border-radius: 20px;
      padding: 22px;
      display: flex;
      flex-direction: column;
      gap: 18px;
      transition: border-color 0.2s ease, transform 0.2s ease;
    }}

    .team-card:hover {{
      border-color: rgba(255, 255, 255, 0.18);
    }}

    .card-top {{
      display: flex;
      justify-content: space-between;
      align-items: center;
    }}

    .role-badge {{
      font-size: 0.72rem;
      font-weight: 700;
      letter-spacing: 0.08em;
      text-transform: uppercase;
      padding: 4px 10px;
      border-radius: 999px;
    }}

    .role-home {{
      background: rgba(0, 255, 135, 0.12);
      color: var(--accent);
      border: 1px solid rgba(0, 255, 135, 0.25);
    }}

    .role-away {{
      background: rgba(56, 189, 248, 0.12);
      color: var(--accent-2);
      border: 1px solid rgba(56, 189, 248, 0.25);
    }}

    .elo-tag {{
      font-size: 0.78rem;
      color: var(--muted);
      font-weight: 600;
    }}

    select {{
      width: 100%;
      padding: 12px 14px;
      border-radius: 12px;
      border: 1px solid var(--border);
      background: #0b1220;
      color: var(--text);
      font-size: 0.95rem;
      font-weight: 600;
      outline: none;
      cursor: pointer;
      transition: border-color 0.2s ease;
    }}

    select:focus {{
      border-color: var(--accent);
    }}

    .club-preview {{
      display: flex;
      align-items: center;
      gap: 16px;
      padding: 14px;
      border-radius: 14px;
      background: rgba(255, 255, 255, 0.03);
      border: 1px solid rgba(255, 255, 255, 0.05);
      min-height: 92px;
    }}

    .club-logo {{
      width: 60px;
      height: 60px;
      flex-shrink: 0;
      display: flex;
      align-items: center;
      justify-content: center;
    }}

    .club-meta h2 {{
      font-size: 1.15rem;
      font-weight: 700;
      line-height: 1.25;
    }}

    .club-meta span {{
      display: inline-block;
      margin-top: 4px;
      font-size: 0.8rem;
      color: var(--muted);
    }}

    .vs-column {{
      display: flex;
      align-items: center;
      justify-content: center;
    }}

    .vs-badge {{
      width: 48px;
      height: 48px;
      border-radius: 50%;
      background: var(--surface-strong);
      border: 1px solid var(--border);
      display: flex;
      align-items: center;
      justify-content: center;
      font-weight: 800;
      font-size: 0.85rem;
      color: var(--muted);
      letter-spacing: 0.06em;
    }}

    .actions {{
      margin-top: 22px;
      display: flex;
      flex-direction: column;
      align-items: center;
      gap: 10px;
    }}

    .predict-btn {{
      background: linear-gradient(135deg, #00ff87, #00d4ff);
      color: #06121a;
      border: none;
      border-radius: 14px;
      padding: 14px 42px;
      font-size: 1rem;
      font-weight: 800;
      letter-spacing: 0.02em;
      cursor: pointer;
      box-shadow: 0 10px 30px rgba(0, 255, 135, 0.22);
      transition: transform 0.15s ease, box-shadow 0.15s ease, opacity 0.15s ease;
    }}

    .predict-btn:hover:not(:disabled) {{
      transform: translateY(-2px);
      box-shadow: 0 14px 36px rgba(0, 255, 135, 0.32);
    }}

    .predict-btn:disabled {{
      opacity: 0.45;
      cursor: not-allowed;
    }}

    .error-msg {{
      color: var(--danger);
      font-size: 0.88rem;
      font-weight: 600;
      min-height: 20px;
    }}

    .result-card {{
      margin-top: 24px;
      background: var(--surface);
      backdrop-filter: blur(16px);
      border: 1px solid var(--border);
      border-radius: 22px;
      padding: 26px;
      display: none;
      animation: fadeUp 0.28s ease forwards;
    }}

    .result-card.visible {{
      display: block;
    }}

    @keyframes fadeUp {{
      from {{
        opacity: 0;
        transform: translateY(10px);
      }}
      to {{
        opacity: 1;
        transform: translateY(0);
      }}
    }}

    .winner-banner {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 16px;
      padding-bottom: 20px;
      border-bottom: 1px solid var(--border);
    }}

    .winner-left {{
      display: flex;
      align-items: center;
      gap: 16px;
    }}

    .winner-label {{
      font-size: 0.76rem;
      font-weight: 700;
      letter-spacing: 0.08em;
      text-transform: uppercase;
      color: var(--accent);
    }}

    .winner-name {{
      font-size: 1.55rem;
      font-weight: 800;
      margin-top: 2px;
    }}

    .winner-prob {{
      text-align: right;
    }}

    .winner-prob .pct {{
      font-size: 2.2rem;
      font-weight: 900;
      color: var(--accent);
      line-height: 1;
    }}

    .winner-prob .sub {{
      font-size: 0.78rem;
      color: var(--muted);
      margin-top: 4px;
    }}

    .prob-list {{
      margin-top: 20px;
      display: flex;
      flex-direction: column;
      gap: 14px;
    }}

    .prob-row-header {{
      display: flex;
      justify-content: space-between;
      font-size: 0.9rem;
      font-weight: 600;
      margin-bottom: 6px;
    }}

    .bar-track {{
      width: 100%;
      height: 10px;
      border-radius: 999px;
      background: rgba(255, 255, 255, 0.07);
      overflow: hidden;
    }}

    .bar-fill {{
      height: 100%;
      border-radius: 999px;
      width: 0%;
      transition: width 0.5s cubic-bezier(0.22, 1, 0.36, 1);
    }}

    .bar-home {{ background: linear-gradient(90deg, #00ff87, #10b981); }}
    .bar-draw {{ background: linear-gradient(90deg, #94a3b8, #cbd5e1); }}
    .bar-away {{ background: linear-gradient(90deg, #38bdf8, #6366f1); }}

    .stats-strip {{
      margin-top: 22px;
      padding-top: 16px;
      border-top: 1px solid var(--border);
      display: grid;
      grid-template-columns: repeat(2, 1fr);
      gap: 12px;
      font-size: 0.85rem;
      color: var(--muted);
    }}

    .stat-box {{
      background: rgba(255, 255, 255, 0.03);
      border-radius: 12px;
      padding: 10px 14px;
      display: flex;
      justify-content: space-between;
      align-items: center;
    }}

    .stat-box strong {{
      color: var(--text);
    }}

    @media (max-width: 740px) {{
      .matchup-grid {{
        grid-template-columns: 1fr;
      }}
      .vs-column {{
        padding: 4px 0;
      }}
      .stats-strip {{
        grid-template-columns: 1fr;
      }}
    }}
  </style>
</head>
<body>
  <div class="container">
    <header class="header">
      <div class="title-group">
        <h1>Premier League Match Predictor</h1>
        <p id="seasonSubtitle">Season {season} &middot; Select Home &amp; Away clubs to forecast match outcome</p>
      </div>
      <div class="header-right">
        <div class="model-pill">
          <span class="dot"></span>
          <span id="modelMeta">{model_name or 'Model'} &middot; {round((model_accuracy or 0.0) * 100, 1)}% accuracy &middot; {matches_count:,} matches</span>
        </div>
        <button class="retrain-btn" id="retrainBtn" type="button" title="Fetch latest matches from football-data.co.uk and retrain the model">
          &#x21bb; Refresh &amp; Retrain
        </button>
      </div>
    </header>

    <section class="matchup-grid">
      <div class="team-card">
        <div class="card-top">
          <span class="role-badge role-home">Home</span>
          <span class="elo-tag" id="homeEloTag">Elo: &mdash;</span>
        </div>
        <select id="homeSelect" aria-label="Home team"></select>
        <div class="club-preview">
          <div class="club-logo" id="homeLogo"></div>
          <div class="club-meta">
            <h2 id="homeName">Select a club</h2>
            <span id="homeCode">Home Side</span>
          </div>
        </div>
      </div>

      <div class="vs-column">
        <div class="vs-badge">VS</div>
      </div>

      <div class="team-card">
        <div class="card-top">
          <span class="role-badge role-away">Away</span>
          <span class="elo-tag" id="awayEloTag">Elo: &mdash;</span>
        </div>
        <select id="awaySelect" aria-label="Away team"></select>
        <div class="club-preview">
          <div class="club-logo" id="awayLogo"></div>
          <div class="club-meta">
            <h2 id="awayName">Select a club</h2>
            <span id="awayCode">Away Side</span>
          </div>
        </div>
      </div>
    </section>

    <div class="actions">
      <button class="predict-btn" id="predictBtn" type="button">Predict</button>
      <div class="error-msg" id="errorMsg"></div>
      <div class="status-msg" id="statusMsg"></div>
    </div>

    <section class="result-card" id="resultCard">
      <div class="winner-banner">
        <div class="winner-left">
          <div class="club-logo" id="winnerLogo"></div>
          <div>
            <div class="winner-label">Predicted Outcome</div>
            <div class="winner-name" id="winnerName">&mdash;</div>
          </div>
        </div>
        <div class="winner-prob">
          <div class="pct" id="winnerPct">0.0%</div>
          <div class="sub">Win / Outcome Probability</div>
        </div>
      </div>

      <div class="prob-list">
        <div>
          <div class="prob-row-header">
            <span id="homeWinLabel">Home Win</span>
            <span id="homeWinPct">0.0%</span>
          </div>
          <div class="bar-track"><div class="bar-fill bar-home" id="homeBar"></div></div>
        </div>

        <div>
          <div class="prob-row-header">
            <span>Draw</span>
            <span id="drawPct">0.0%</span>
          </div>
          <div class="bar-track"><div class="bar-fill bar-draw" id="drawBar"></div></div>
        </div>

        <div>
          <div class="prob-row-header">
            <span id="awayWinLabel">Away Win</span>
            <span id="awayWinPct">0.0%</span>
          </div>
          <div class="bar-track"><div class="bar-fill bar-away" id="awayBar"></div></div>
        </div>
      </div>

      <div class="stats-strip">
        <div class="stat-box">
          <span id="homeFormLabel">Home Last 5 Form</span>
          <strong id="homeFormVal">&mdash;</strong>
        </div>
        <div class="stat-box">
          <span id="awayFormLabel">Away Last 5 Form</span>
          <strong id="awayFormVal">&mdash;</strong>
        </div>
      </div>
    </section>
  </div>

  <script>
    let clubsList = {clubs_json};
    let metaInfo = {meta_json};

    let clubMap = Object.fromEntries(clubsList.map(c => [c.key, c]));
    const homeSelect = document.getElementById("homeSelect");
    const awaySelect = document.getElementById("awaySelect");
    const predictBtn = document.getElementById("predictBtn");
    const retrainBtn = document.getElementById("retrainBtn");
    const errorMsg = document.getElementById("errorMsg");
    const statusMsg = document.getElementById("statusMsg");
    const resultCard = document.getElementById("resultCard");

    let crestSeq = 0;

    function createCrestSvg(club) {{
      const p = club.primary;
      const s = club.secondary;
      const gid = `g-${{club.code}}-${{++crestSeq}}`;
      return `
        <svg viewBox="0 0 64 64" width="58" height="58" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="${{club.name}} logo">
          <defs>
            <linearGradient id="${{gid}}" x1="0" y1="0" x2="1" y2="1">
              <stop offset="0%" stop-color="${{p}}" />
              <stop offset="100%" stop-color="${{p}}" stop-opacity="0.82" />
            </linearGradient>
          </defs>
          <path d="M10 10 L54 10 L54 34 C54 47 32 58 32 58 C32 58 10 47 10 34 Z"
                fill="url(#${{gid}})" stroke="${{s}}" stroke-width="3" />
          <path d="M15 15 L49 15 L49 33 C49 43 32 52 32 52 C32 52 15 43 15 33 Z"
                fill="none" stroke="${{s}}" stroke-opacity="0.35" stroke-width="1.5" />
          <text x="32" y="37" text-anchor="middle" fill="${{s}}"
                font-family="Inter, Segoe UI, sans-serif" font-size="14" font-weight="800"
                letter-spacing="0.5">${{club.code}}</text>
        </svg>
      `;
    }}

    function createDrawBadgeSvg() {{
      return `
        <svg viewBox="0 0 64 64" width="58" height="58" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Draw">
          <circle cx="32" cy="32" r="26" fill="#1e293b" stroke="#94a3b8" stroke-width="3" />
          <text x="32" y="38" text-anchor="middle" fill="#f8fafc"
                font-family="Inter, Segoe UI, sans-serif" font-size="15" font-weight="800">DRAW</text>
        </svg>
      `;
    }}

    function populateDropdowns(preserveSelection = false) {{
      const prevHome = preserveSelection ? homeSelect.value : null;
      const prevAway = preserveSelection ? awaySelect.value : null;
      homeSelect.innerHTML = "";
      awaySelect.innerHTML = "";

      clubsList.forEach(club => {{
        const opt1 = document.createElement("option");
        opt1.value = club.key;
        opt1.textContent = club.name;
        homeSelect.appendChild(opt1);

        const opt2 = document.createElement("option");
        opt2.value = club.key;
        opt2.textContent = club.name;
        awaySelect.appendChild(opt2);
      }});

      if (preserveSelection && prevHome && clubMap[prevHome]) {{
        homeSelect.value = prevHome;
      }} else if (clubsList.length >= 1) {{
        homeSelect.value = clubsList[0].key;
      }}

      if (preserveSelection && prevAway && clubMap[prevAway]) {{
        awaySelect.value = prevAway;
      }} else if (clubsList.length >= 2) {{
        awaySelect.value = clubsList[1].key;
      }}
    }}

    async function runRetrain() {{
      retrainBtn.disabled = true;
      retrainBtn.textContent = "Refreshing & Retraining...";
      predictBtn.disabled = true;
      errorMsg.textContent = "";
      statusMsg.textContent = "Downloading latest matches and retraining model...";

      try {{
        const res = await fetch("/api/retrain", {{ method: "POST" }});
        const data = await res.json();
        if (!res.ok) {{
          throw new Error(data.error || "Retrain failed");
        }}

        clubsList = data.clubs;
        clubMap = Object.fromEntries(clubsList.map(c => [c.key, c]));
        metaInfo = data;

        document.getElementById("modelMeta").textContent =
          `${{data.model_name}} · ${{data.model_accuracy.toFixed(1)}}% accuracy · ${{data.matches_count.toLocaleString()}} matches`;
        document.getElementById("seasonSubtitle").textContent =
          `Season ${{data.season}} · Select Home & Away clubs to forecast match outcome`;

        populateDropdowns(true);
        renderSelectedTeams();

        const nowLabel = new Date().toLocaleTimeString([], {{ hour: "2-digit", minute: "2-digit" }});
        statusMsg.textContent = `Model retrained with ${{data.matches_count.toLocaleString()}} matches at ${{nowLabel}}.`;

        if (resultCard.classList.contains("visible") && homeSelect.value !== awaySelect.value) {{
          await runPrediction();
        }}
      }} catch (err) {{
        statusMsg.textContent = "";
        errorMsg.textContent = err.message;
      }} finally {{
        retrainBtn.disabled = false;
        retrainBtn.innerHTML = "&#x21bb; Refresh &amp; Retrain";
        predictBtn.disabled = homeSelect.value === awaySelect.value;
      }}
    }}

    function renderClubLogo(club) {{
      if (club.crest) {{
        return `<img src="${{club.crest}}" alt="${{club.name}} logo" referrerpolicy="no-referrer" style="width:58px;height:58px;object-fit:contain;" data-key="${{club.key}}" onerror="this.parentElement.innerHTML = createCrestSvg(clubMap[this.dataset.key])" />`;
      }}
      return createCrestSvg(club);
    }}

    function renderSelectedTeams() {{
      const homeClub = clubMap[homeSelect.value];
      const awayClub = clubMap[awaySelect.value];

      if (homeClub) {{
        document.getElementById("homeLogo").innerHTML = renderClubLogo(homeClub);
        document.getElementById("homeName").textContent = homeClub.name;
        document.getElementById("homeCode").textContent = `${{homeClub.code}} · Home Club`;
        document.getElementById("homeEloTag").textContent = `Elo: ${{homeClub.elo}}`;
      }}

      if (awayClub) {{
        document.getElementById("awayLogo").innerHTML = renderClubLogo(awayClub);
        document.getElementById("awayName").textContent = awayClub.name;
        document.getElementById("awayCode").textContent = `${{awayClub.code}} · Away Club`;
        document.getElementById("awayEloTag").textContent = `Elo: ${{awayClub.elo}}`;
      }}

      const sameTeam = homeSelect.value === awaySelect.value;
      predictBtn.disabled = sameTeam;
      errorMsg.textContent = sameTeam ? "Please select two different clubs for Home and Away." : "";
    }}

    async function runPrediction() {{
      const home = homeSelect.value;
      const away = awaySelect.value;
      if (home === away) return;

      predictBtn.disabled = true;
      predictBtn.textContent = "Predicting...";
      errorMsg.textContent = "";

      try {{
        const res = await fetch("/api/predict", {{
          method: "POST",
          headers: {{ "Content-Type": "application/json" }},
          body: JSON.stringify({{ home_team: home, away_team: away }}),
        }});
        const data = await res.json();
        if (!res.ok) {{
          throw new Error(data.error || "Prediction failed");
        }}

        const homeClub = clubMap[home];
        const awayClub = clubMap[away];

        let winnerLogo = createDrawBadgeSvg();
        if (data.winner === "H") winnerLogo = renderClubLogo(homeClub);
        if (data.winner === "A") winnerLogo = renderClubLogo(awayClub);

        document.getElementById("winnerLogo").innerHTML = winnerLogo;
        document.getElementById("winnerName").textContent = data.winner_label;
        document.getElementById("winnerPct").textContent = `${{data.winner_probability.toFixed(1)}}%`;

        document.getElementById("homeWinLabel").textContent = `${{homeClub.name}} Win`;
        document.getElementById("awayWinLabel").textContent = `${{awayClub.name}} Win`;

        document.getElementById("homeWinPct").textContent = `${{data.probabilities.home_win.toFixed(1)}}%`;
        document.getElementById("drawPct").textContent = `${{data.probabilities.draw.toFixed(1)}}%`;
        document.getElementById("awayWinPct").textContent = `${{data.probabilities.away_win.toFixed(1)}}%`;

        document.getElementById("homeFormLabel").textContent = `${{homeClub.name}} Last 5 Form`;
        document.getElementById("awayFormLabel").textContent = `${{awayClub.name}} Last 5 Form`;
        document.getElementById("homeFormVal").textContent = `${{data.home_form}} / 15 pts`;
        document.getElementById("awayFormVal").textContent = `${{data.away_form}} / 15 pts`;

        resultCard.classList.add("visible");
        requestAnimationFrame(() => {{
          document.getElementById("homeBar").style.width = `${{data.probabilities.home_win}}%`;
          document.getElementById("drawBar").style.width = `${{data.probabilities.draw}}%`;
          document.getElementById("awayBar").style.width = `${{data.probabilities.away_win}}%`;
        }});
      }} catch (err) {{
        errorMsg.textContent = err.message;
      }} finally {{
        predictBtn.disabled = homeSelect.value === awaySelect.value;
        predictBtn.textContent = "Predict";
      }}
    }}

    homeSelect.addEventListener("change", renderSelectedTeams);
    awaySelect.addEventListener("change", renderSelectedTeams);
    predictBtn.addEventListener("click", runPrediction);
    retrainBtn.addEventListener("click", runRetrain);

    populateDropdowns();
    renderSelectedTeams();
  </script>
</body>
</html>
"""


def _build_clubs_and_html(predictor):
    """Build club metadata list and rendered HTML page for a trained predictor."""
    latest_season = predictor.match_data["season"].iloc[-1]
    latest_df = predictor.match_data[predictor.match_data["season"] == latest_season]
    team_keys = sorted(
        set(latest_df["home_team"]).union(set(latest_df["away_team"]))
    )

    season_year = int(str(latest_season).split("-")[0])
    crests = fetch_official_crests(season_year=season_year)

    clubs = []
    for key in team_keys:
        info = get_club_info(key)
        info["elo"] = round(predictor.latest_elo.get(key, predictor.BASE_ELO))
        info["crest"] = crests.get(key, "")
        clubs.append(info)

    clubs.sort(key=lambda c: c["name"])
    matches_count = int(len(predictor.match_data))

    html_page = build_dashboard_html(
        clubs=clubs,
        model_name=predictor.model_name,
        model_accuracy=predictor.model_accuracy,
        season=latest_season,
        matches_count=matches_count,
    )
    return clubs, latest_season, matches_count, html_page


def prepare_dashboard_html(predictor):
    """Build the rendered HTML page for a trained PLPredictor instance."""
    _, _, _, html_page = _build_clubs_and_html(predictor)
    return html_page


class DashboardState:
    """Thread-safe holder for the active predictor, clubs metadata, and HTML page."""

    def __init__(self, predictor):
        self._lock = threading.RLock()
        self._retrain_lock = threading.Lock()
        clubs, season, matches_count, html_page = _build_clubs_and_html(predictor)
        self.predictor = predictor
        self.clubs = clubs
        self.season = season
        self.matches_count = matches_count
        self.html_bytes = html_page.encode("utf-8")

    def get_html_bytes(self):
        with self._lock:
            return self.html_bytes

    def predict(self, raw_body):
        with self._lock:
            predictor = self.predictor
        return handle_predict_request(predictor, raw_body)

    def refresh_and_retrain(self):
        """Fetch latest match data, retrain a fresh predictor, and swap state atomically."""
        import sys

        project_dir = str(Path(__file__).resolve().parents[1])
        if project_dir not in sys.path:
            sys.path.insert(0, project_dir)

        from pl_match_predictor import PLPredictor

        with self._retrain_lock:
            fresh = PLPredictor()
            if not fresh.get_football_data():
                return HTTPStatus.BAD_GATEWAY, {"error": "Failed to fetch latest match data."}
            if not fresh.train_model():
                return HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "Failed to retrain model."}

            clubs, season, matches_count, html_page = _build_clubs_and_html(fresh)
            html_bytes = html_page.encode("utf-8")

            with self._lock:
                self.predictor = fresh
                self.clubs = clubs
                self.season = season
                self.matches_count = matches_count
                self.html_bytes = html_bytes

            return HTTPStatus.OK, {
                "model_name": fresh.model_name,
                "model_accuracy": round((fresh.model_accuracy or 0.0) * 100, 1),
                "season": season,
                "matches_count": matches_count,
                "clubs": clubs,
            }


MAX_REQUEST_BYTES = 65536


def handle_predict_request(predictor, raw_body):
    """Parse a JSON prediction request and return (HTTPStatus, response_dict)."""
    try:
        payload = json.loads(raw_body.decode("utf-8"))
        if not isinstance(payload, dict):
            return HTTPStatus.BAD_REQUEST, {"error": "Invalid JSON payload."}

        home_team = payload.get("home_team", "")
        away_team = payload.get("away_team", "")

        if (
            not isinstance(home_team, str)
            or not isinstance(away_team, str)
            or not home_team
            or not away_team
            or home_team == away_team
        ):
            return HTTPStatus.BAD_REQUEST, {"error": "Please select two different teams."}

        if home_team not in predictor.latest_elo or away_team not in predictor.latest_elo:
            return HTTPStatus.BAD_REQUEST, {"error": "Unknown club selected."}

        result = predictor.predict_match_details(home_team, away_team)
        home_display = get_club_info(home_team)["name"]
        away_display = get_club_info(away_team)["name"]
        if result["winner"] == "H":
            result["winner_label"] = f"{home_display} Win"
        elif result["winner"] == "A":
            result["winner_label"] = f"{away_display} Win"
        else:
            result["winner_label"] = "Draw"

        return HTTPStatus.OK, result
    except (UnicodeDecodeError, json.JSONDecodeError):
        return HTTPStatus.BAD_REQUEST, {"error": "Invalid JSON request body."}
    except Exception:
        return HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "Internal prediction error."}


class DashboardHandler(BaseHTTPRequestHandler):
    """HTTP handler serving the dashboard UI, /api/predict, and /api/retrain."""

    def __init__(self, *args, state=None, **kwargs):
        self.state = state
        super().__init__(*args, **kwargs)

    def log_message(self, format, *args):
        """Suppress noisy per-request HTTP logs in the terminal."""
        return

    def _send_bytes(self, status, content_type, body):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, status, payload):
        self._send_bytes(status, "application/json; charset=utf-8", json.dumps(payload).encode("utf-8"))

    def do_GET(self):
        if self.path not in ("/", "/index.html"):
            self.send_error(HTTPStatus.NOT_FOUND, "Not Found")
            return

        self._send_bytes(HTTPStatus.OK, "text/html; charset=utf-8", self.state.get_html_bytes())

    def do_POST(self):
        if self.path == "/api/retrain":
            status, payload = self.state.refresh_and_retrain()
            self._send_json(status, payload)
            return

        if self.path != "/api/predict":
            self.send_error(HTTPStatus.NOT_FOUND, "Not Found")
            return

        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid Content-Length."})
            return

        if length < 0 or length > MAX_REQUEST_BYTES:
            self._send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "Request body too large."})
            return

        raw = self.rfile.read(length)
        status, payload = self.state.predict(raw)
        self._send_json(status, payload)


def launch_dashboard(predictor, open_browser=True):
    """Start the local dashboard server and open it in the default browser tab."""
    state = DashboardState(predictor)
    handler = partial(DashboardHandler, state=state)
    port = int(os.getenv("PORT") or "0")
    host = "0.0.0.0" if port else "127.0.0.1"
    server = ThreadingHTTPServer((host, port), handler)
    bound_port = server.server_address[1]
    url = f"http://127.0.0.1:{bound_port}/"

    print(f"\nDashboard running at: {url}")
    print("Press Ctrl+C in this terminal to stop the server.")

    if open_browser and not os.getenv("RENDER"):
        threading.Timer(0.4, lambda: webbrowser.open(url, new=2)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down dashboard...")
    finally:
        server.server_close()
