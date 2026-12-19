# -*- coding: utf-8 -*-
"""
API-Football v3 data ingestion script for Premier League fixtures and match stats.
Loads API_FOOTBALL_KEY from the repository root .env file (with fallback to api_key.txt)
and outputs files in the exact schema expected by 02_cleaning_stats_data.py.
"""

import json
import os
import time
from pathlib import Path

import pandas as pd
import requests
from dotenv import load_dotenv

print('\n\n ---------------- START ---------------- \n')
start = time.time()

# ------------------------------- INPUT VARIABLES ------------------------------

YEAR = 2024  # 2024-25 Premier League season (supported by API-Football Free plan)
LEAGUE_ID = 39  # English Premier League in API-Football v3
BASE_URL = 'https://v3.football.api-sports.io'

REQUEST_FIXTURES = True
REQUEST_MISSING_GAME_STATS = True

# Free tier allows 100 requests/day and 10 requests/minute.
# Keep a safety buffer below 100 so you can run incrementally without hitting daily limits.
MAX_STAT_REQUESTS_PER_RUN = 90
REQUEST_DELAY_SECONDS = 6.5

PROJECT_DIR = Path(__file__).resolve().parent
REPO_ROOT = PROJECT_DIR.parent.parent.parent
CLEAN_DIR = PROJECT_DIR / 'prem_clean_fixtures_and_dataframes'
STATS_DIR = PROJECT_DIR / 'prem_game_stats_json_files'

# ------------------------------ API KEY & CLIENT ------------------------------

load_dotenv(REPO_ROOT / '.env')
api_key = os.getenv('API_FOOTBALL_KEY')

if not api_key:
    for candidate in (PROJECT_DIR / 'api_key.txt', PROJECT_DIR.parent / 'api_key.txt'):
        if candidate.exists():
            api_key = candidate.read_text(encoding='utf-8').strip()
            break

if not api_key:
    raise RuntimeError(
        'Missing API_FOOTBALL_KEY in .env (and no api_key.txt fallback found).'
    )


def get_api_data(endpoint, params=None):
    """Call an API-Football v3 endpoint and return the parsed JSON 'response' list."""
    url = f'{BASE_URL}{endpoint}'
    headers = {'x-apisports-key': api_key}
    res = requests.get(url, headers=headers, params=params, timeout=30)
    if res.status_code != 200:
        raise RuntimeError(f'HTTP {res.status_code}: {res.text}')

    payload = res.json()
    errors = payload.get('errors')
    if errors:
        raise RuntimeError(f'API-Football returned errors: {errors}')

    return payload.get('response', [])


# ---------------------------- REQUESTING FIXTURES -----------------------------

def fetch_and_save_fixtures(year=YEAR, league_id=LEAGUE_ID):
    """Fetch all season fixtures from v3 and save raw JSON + clean CSV."""
    CLEAN_DIR.mkdir(parents=True, exist_ok=True)
    fixtures_raw = get_api_data('/fixtures', params={'league': league_id, 'season': year})

    raw_json_path = CLEAN_DIR / f'{year}_premier_league_fixtures.json'
    with open(raw_json_path, 'w', encoding='utf-8') as f:
        json.dump(fixtures_raw, f)

    rows = []
    for item in fixtures_raw:
        fixture = item['fixture']
        teams = item['teams']
        goals = item['goals']
        rows.append({
            'Fixture ID': fixture['id'],
            'Game Date': str(fixture['date'])[:10],
            'Home Team ID': teams['home']['id'],
            'Away Team ID': teams['away']['id'],
            'Home Team Goals': goals['home'],
            'Away Team Goals': goals['away'],
            'Venue': (fixture.get('venue') or {}).get('name'),
            'Home Team': teams['home']['name'],
            'Away Team': teams['away']['name'],
            'Home Team Logo': teams['home']['logo'],
            'Away Team Logo': teams['away']['logo'],
        })

    fixtures_clean = pd.DataFrame(rows)
    csv_path = CLEAN_DIR / f'{year}_premier_league_fixtures_df.csv'
    fixtures_clean.to_csv(csv_path, index=False)
    print(f'Saved {len(fixtures_clean)} fixtures to {csv_path.name}')
    return fixtures_clean


if REQUEST_FIXTURES:
    fixtures_clean = fetch_and_save_fixtures()
else:
    fixtures_clean = pd.read_csv(CLEAN_DIR / f'{YEAR}_premier_league_fixtures_df.csv')


# ------------------------- STITCHING CLEAN FIXTURE LIST -----------------------

# Combine historical fixtures with the target season fixtures.
if YEAR == 2024:
    hist_path = CLEAN_DIR / '2019_2020_2021_2022_2023_premier_league_fixtures_df.csv'
    combined_name = '2019_2020_2021_2022_2023_2024_premier_league_fixtures_df.csv'
else:
    hist_path = CLEAN_DIR / '2019_2020_2021_2022_2023_2024_premier_league_fixtures_df.csv'
    combined_name = f'2019_2020_2021_2022_2023_2024_{YEAR}_premier_league_fixtures_df.csv'

if hist_path.exists():
    fixtures_hist = pd.read_csv(hist_path)
    fixtures_combined = pd.concat([fixtures_hist, fixtures_clean], ignore_index=True)
    combined_path = CLEAN_DIR / combined_name
    fixtures_combined.to_csv(combined_path, index=False)
    print(f'Combined fixtures ({len(fixtures_combined)} rows) saved to {combined_path.name}')


# -------------------------- REQUESTING MISSING STATS --------------------------

def convert_v3_stats_to_v2_format(stats_response, home_team_id, away_team_id):
    """Convert API-Football v3 /fixtures/statistics response into {stat: {home, away}} dict."""
    home_stats = {}
    away_stats = {}

    for entry in stats_response:
        team_id = (entry.get('team') or {}).get('id')
        stat_map = {s['type']: s['value'] for s in entry.get('statistics', [])}
        if team_id == home_team_id:
            home_stats = stat_map
        elif team_id == away_team_id:
            away_stats = stat_map

    # Fallback by order if team IDs didn't match
    if not home_stats and not away_stats and len(stats_response) >= 2:
        home_stats = {s['type']: s['value'] for s in stats_response[0].get('statistics', [])}
        away_stats = {s['type']: s['value'] for s in stats_response[1].get('statistics', [])}

    all_stat_names = list(dict.fromkeys(list(home_stats.keys()) + list(away_stats.keys())))
    formatted = {}
    for name in all_stat_names:
        h_val = home_stats.get(name)
        a_val = away_stats.get(name)
        formatted[name] = {
            'home': str(h_val) if h_val is not None else None,
            'away': str(a_val) if a_val is not None else None,
        }
    return formatted


def fetch_missing_stats(df_fixtures):
    """Download per-fixture stats JSON for played fixtures not yet cached locally."""
    STATS_DIR.mkdir(parents=True, exist_ok=True)
    existing_ids = {
        int(p.stem) for p in STATS_DIR.glob('*.json') if p.stem.isdigit()
    }

    played = df_fixtures.dropna(subset=['Home Team Goals', 'Away Team Goals'])
    missing = played[~played['Fixture ID'].astype(int).isin(existing_ids)]

    print(f'Found {len(missing)} played fixtures without local stats JSON.')
    if len(missing) == 0:
        return

    to_fetch = missing.head(MAX_STAT_REQUESTS_PER_RUN)
    if len(missing) > MAX_STAT_REQUESTS_PER_RUN:
        print(
            f'Limiting this run to {MAX_STAT_REQUESTS_PER_RUN} requests '
            f'({len(missing) - MAX_STAT_REQUESTS_PER_RUN} remaining for next run).'
        )

    for idx, (_, row) in enumerate(to_fetch.iterrows(), start=1):
        fix_id = int(row['Fixture ID'])
        home_id = int(row['Home Team ID'])
        away_id = int(row['Away Team ID'])

        stats_resp = get_api_data('/fixtures/statistics', params={'fixture': fix_id})
        formatted = convert_v3_stats_to_v2_format(stats_resp, home_id, away_id)

        out_path = STATS_DIR / f'{fix_id}.json'
        with open(out_path, 'w', encoding='utf-8') as f:
            json.dump(formatted, f)

        print(f'[{idx}/{len(to_fetch)}] Saved stats for fixture {fix_id}')
        if idx < len(to_fetch):
            time.sleep(REQUEST_DELAY_SECONDS)


if REQUEST_MISSING_GAME_STATS:
    fetch_missing_stats(fixtures_clean)

print('\nScript runtime:', round((time.time() - start) / 60, 2), 'minutes')
print(' ----------------- END ----------------- \n')
