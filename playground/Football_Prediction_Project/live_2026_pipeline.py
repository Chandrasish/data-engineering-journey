# -*- coding: utf-8 -*-
"""
Live 2026-27 Premier League prediction pipeline using free data sources:
  1. football-data.co.uk (2019-20 through 2026-27 CSVs) for historical & current match stats
  2. football-data.org v4 (FOOTBALL_DATA_API_KEY in .env) for 2026-27 upcoming fixtures & crests

Outputs predictions/pl_predictions.csv and additional_stats_dict so web_server/server.py
displays live 2026-27 Premier League match predictions and recent team form.
"""

import io
import os
import pickle
import time
from collections import defaultdict, deque
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import requests
from dotenv import load_dotenv
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import StratifiedKFold, cross_val_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

print('\n\n ---------------- START LIVE 2026-27 PIPELINE ---------------- \n')
start = time.time()

PROJECT_DIR = Path(__file__).resolve().parent
REPO_ROOT = PROJECT_DIR.parent.parent
load_dotenv(REPO_ROOT / '.env')

FD_API_KEY = os.getenv('FOOTBALL_DATA_API_KEY')
if not FD_API_KEY:
    raise RuntimeError('Missing FOOTBALL_DATA_API_KEY in .env')

SEASON_CODES = ['1920', '2021', '2122', '2223', '2324', '2425', '2526', '2627']
ROLLING_WINDOW = 10

# Map football-data.org team name -> football-data.co.uk team name
ORG_TO_UK_TEAM = {
    'Arsenal FC': 'Arsenal',
    'Aston Villa FC': 'Aston Villa',
    'AFC Bournemouth': 'Bournemouth',
    'Brentford FC': 'Brentford',
    'Brighton & Hove Albion FC': 'Brighton',
    'Burnley FC': 'Burnley',
    'Chelsea FC': 'Chelsea',
    'Coventry City FC': 'Coventry',
    'Crystal Palace FC': 'Crystal Palace',
    'Everton FC': 'Everton',
    'Fulham FC': 'Fulham',
    'Hull City AFC': 'Hull',
    'Ipswich Town FC': 'Ipswich',
    'Leeds United FC': 'Leeds',
    'Leicester City FC': 'Leicester',
    'Liverpool FC': 'Liverpool',
    'Luton Town FC': 'Luton',
    'Manchester City FC': 'Man City',
    'Manchester United FC': 'Man United',
    'Middlesbrough FC': 'Middlesbrough',
    'Newcastle United FC': 'Newcastle',
    'Norwich City FC': 'Norwich',
    'Nottingham Forest FC': "Nott'm Forest",
    'Sheffield United FC': 'Sheffield United',
    'Southampton FC': 'Southampton',
    'Sunderland AFC': 'Sunderland',
    'Tottenham Hotspur FC': 'Tottenham',
    'Watford FC': 'Watford',
    'West Bromwich Albion FC': 'West Brom',
    'West Ham United FC': 'West Ham',
    'Wolverhampton Wanderers FC': 'Wolves',
}

STAT_COLS = ['Goals', 'Shots', 'ShotsOnTarget', 'Corners', 'Fouls', 'YellowCards']
REQ_COLS = ['Date', 'HomeTeam', 'AwayTeam', 'FTHG', 'FTAG', 'HS', 'AS', 'HST', 'AST', 'HC', 'AC', 'HF', 'AF', 'HY', 'AY']


def load_historical_matches(session):
    """Download and combine EPL match CSVs from football-data.co.uk (2019-20 to 2026-27)."""
    frames = []
    for code in SEASON_CODES:
        url = f'https://www.football-data.co.uk/mmz4281/{code}/E0.csv'
        try:
            resp = session.get(url, headers={'User-Agent': 'Mozilla/5.0'}, timeout=20)
            resp.raise_for_status()
            df = pd.read_csv(io.StringIO(resp.text))
        except (requests.RequestException, pd.errors.ParserError) as exc:
            print(f'Skipping season {code}: {exc}')
            continue
        if not all(c in df.columns for c in REQ_COLS):
            print(f'Skipping season {code}: missing required columns')
            continue
        df = df[REQ_COLS].dropna().copy()
        df['Date'] = pd.to_datetime(df['Date'], dayfirst=True, format='mixed')
        frames.append(df)
        print(f'Loaded {len(df)} played matches from season {code}')

    if not frames:
        raise RuntimeError('No historical match CSVs could be loaded from football-data.co.uk')

    return pd.concat(frames, ignore_index=True).sort_values('Date').reset_index(drop=True)


def build_training_dataset(matches_df, window=ROLLING_WINDOW):
    """Build leakage-free rolling-average features and recent form history per team."""
    team_stats = defaultdict(lambda: deque(maxlen=window))
    team_results = defaultdict(lambda: deque(maxlen=5))
    feature_rows = []
    targets = []

    for row in matches_df.itertuples(index=False):
        home, away = row.HomeTeam, row.AwayTeam
        h_stats, a_stats = team_stats[home], team_stats[away]

        if len(h_stats) == window and len(a_stats) == window:
            feature_rows.append(np.concatenate([np.mean(h_stats, axis=0), np.mean(a_stats, axis=0)]))
            if row.FTHG > row.FTAG:
                targets.append(2)  # Home Win
            elif row.FTHG == row.FTAG:
                targets.append(1)  # Draw
            else:
                targets.append(0)  # Away Win

        hg, ag = float(row.FTHG), float(row.FTAG)
        date_str = row.Date.strftime('%Y-%m-%d')
        h_res = 'W' if hg > ag else ('D' if hg == ag else 'L')
        a_res = 'W' if ag > hg else ('D' if ag == hg else 'L')

        team_stats[home].append([hg, float(row.HS), float(row.HST), float(row.HC), float(row.HF), float(row.HY)])
        team_stats[away].append([ag, float(row.AS), float(row.AST), float(row.AC), float(row.AF), float(row.AY)])

        base_record = {
            'Date': date_str,
            'Home_Team': home,
            'Away_Team': away,
            'Home_Team_Score': int(hg),
            'Away_Team_Score': int(ag),
        }
        team_results[home].append({**base_record, 'Result': h_res})
        team_results[away].append({**base_record, 'Result': a_res})

    feature_names = [f'Home_Av_{c}' for c in STAT_COLS] + [f'Away_Av_{c}' for c in STAT_COLS]
    X = pd.DataFrame(feature_rows, columns=feature_names)
    return X, np.array(targets), team_stats, team_results


def train_model(X, y):
    """Train and cross-validate a Random Forest classifier."""
    pipe = Pipeline([
        ('scaler', StandardScaler()),
        ('clf', RandomForestClassifier(
            n_estimators=300,
            max_depth=6,
            min_samples_leaf=8,
            random_state=42,
            n_jobs=-1,
        )),
    ])
    cv = StratifiedKFold(n_splits=5, shuffle=True, random_state=42)
    scores = cross_val_score(pipe, X, y, cv=cv, scoring='accuracy')
    print(f'5-fold CV accuracy on {len(X)} matches: {scores.mean() * 100:.1f}%')
    pipe.fit(X, y)
    return pipe


def fetch_upcoming_fixtures_2026(session):
    """Fetch 2026-27 EPL fixtures and team metadata from football-data.org v4."""
    url = 'https://api.football-data.org/v4/competitions/PL/matches'
    resp = session.get(
        url,
        headers={'X-Auth-Token': FD_API_KEY},
        params={'season': 2026},
        timeout=20,
    )
    resp.raise_for_status()
    return resp.json().get('matches', [])


def round_probabilities(proba):
    """Round 3-class probabilities to 1 decimal place while summing to 100.0."""
    rounded = np.round(proba * 100.0, 1)
    diff = round(100.0 - float(rounded.sum()), 1)
    if diff != 0.0:
        idx = int(np.argmax(rounded))
        rounded[idx] = round(rounded[idx] + diff, 1)
    return rounded


def main():
    with requests.Session() as session:
        matches_df = load_historical_matches(session)
        X, y, team_stats, team_results = build_training_dataset(matches_df)
        model = train_model(X, y)
        org_matches = fetch_upcoming_fixtures_2026(session)

    upcoming_rows = []
    additional_stats_dict = {}

    for m in org_matches:
        home_info, away_info = m['homeTeam'], m['awayTeam']
        h_id, a_id = home_info['id'], away_info['id']

        for t_id, t_name in ((h_id, home_info['name']), (a_id, away_info['name'])):
            if t_id not in additional_stats_dict:
                uk_name = ORG_TO_UK_TEAM.get(t_name, t_name)
                hist = list(team_results.get(uk_name, ()))[::-1]
                additional_stats_dict[t_id] = pd.DataFrame(hist) if hist else pd.DataFrame([{
                    'Date': 'N/A', 'Home_Team': 'N/A', 'Away_Team': 'N/A',
                    'Home_Team_Score': 0, 'Away_Team_Score': 0, 'Result': 'N/A',
                }] * 5)

        if m['status'] not in ('SCHEDULED', 'TIMED'):
            continue

        h_uk = ORG_TO_UK_TEAM.get(home_info['name'], home_info['name'])
        a_uk = ORG_TO_UK_TEAM.get(away_info['name'], away_info['name'])
        h_stats, a_stats = team_stats.get(h_uk), team_stats.get(a_uk)
        if not h_stats or not a_stats:
            continue

        feat_row = pd.DataFrame(
            [np.concatenate([np.mean(h_stats, axis=0), np.mean(a_stats, axis=0)])],
            columns=X.columns,
        )
        # Classes are [0: Away Win, 1: Draw, 2: Home Win]
        away_win, draw, home_win = round_probabilities(model.predict_proba(feat_row)[0])

        utc_str = m['utcDate']
        utc_dt = datetime.fromisoformat(utc_str.replace('Z', '+00:00')).astimezone(timezone.utc)
        kickoff_utc = 'Time TBD' if utc_str.endswith('T00:00:00Z') else utc_dt.strftime('%I:%M %p UTC')

        upcoming_rows.append({
            'Matchday': m.get('matchday'),
            'Home Team': home_info['shortName'] or home_info['name'],
            'Away Team': away_info['shortName'] or away_info['name'],
            'Home Win': home_win,
            'Draw': draw,
            'Away Win': away_win,
            'Game Date': utc_dt.strftime('%Y-%m-%d'),
            'UTC Date': utc_str,
            'Kickoff UTC': kickoff_utc,
            'Venue': m.get('venue') or 'Premier League',
            'Home Team Logo': home_info.get('crest', ''),
            'Away Team Logo': away_info.get('crest', ''),
            'Home Team ID': h_id,
            'Away Team ID': a_id,
            'Fixture ID': m['id'],
        })

    pred_df = pd.DataFrame(upcoming_rows).sort_values(['Matchday', 'Game Date']).reset_index(drop=True)
    print(f'Generated predictions for {len(pred_df)} upcoming 2026-27 fixtures.')

    supporting_dir = PROJECT_DIR / 'supporting files'
    with open(supporting_dir / 'predictions' / 'pl_predictions.csv', 'wb') as f:
        pickle.dump(pred_df, f)

    stats_path = supporting_dir / 'prem_clean_fixtures_and_dataframes' / '2019_2020_2021_2022_2023_2024_additional_stats_dict.txt'
    with open(stats_path, 'wb') as f:
        pickle.dump(additional_stats_dict, f)

    fetched_at = datetime.now(timezone.utc).isoformat()
    (supporting_dir / 'predictions' / 'last_updated.txt').write_text(fetched_at, encoding='utf-8')

    print('Saved predictions and team form stats for web_server/server.py.')
    print(f'Script runtime: {(time.time() - start) / 60:.2f} minutes')
    print(' ----------------- END ----------------- \n')


if __name__ == '__main__':
    main()
