from io import BytesIO
import os
import pandas as pd
import requests
import numpy as np

try:
    from dotenv import load_dotenv, find_dotenv
    load_dotenv(find_dotenv())
except ImportError:
    pass


def convert_team_name(team):
    team_map = {
        'AFC Bournemouth': 'Bournemouth',
        'Arsenal FC': 'Arsenal',
        'Aston Villa FC': 'Aston Villa',
        'Brighton & Hove Albion FC': 'Brighton',
        'Brentford FC': 'Brentford',
        'Burnley FC': 'Burnley',
        'Cardiff City FC': 'Cardiff',
        'Chelsea FC': 'Chelsea',
        'Coventry City FC': 'Coventry',
        'Crystal Palace FC': 'Crystal Palace',
        'Everton FC': 'Everton',
        'Fulham FC': 'Fulham',
        'Huddersfield Town AFC': 'Huddersfield',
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
        'Norwich City FC': 'Norwich City',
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
    return team_map.get(team, team)


def get_fixtures(raw_data_path, year_from, year_to):
    def format_api_url(year):
        base_url = 'https://www.football-data.co.uk/mmz4281/{}{}/E0.csv'
        return base_url.format(str(year)[2:], str(year + 1)[2:])

    def format_file_path(year):
        return os.path.join(raw_data_path, f'{year}-{year + 1}.csv')

    with requests.Session() as session:
        session.headers.update({'User-Agent': 'EPL-Predictor/1.0'})
        for year in range(year_from, year_to + 1):
            url = format_api_url(year)
            file_path = format_file_path(year)
            try:
                needs_refresh = not os.path.exists(file_path) or year > year_to - 2
                if not needs_refresh and os.path.exists(file_path):
                    existing_df = pd.read_csv(file_path)
                    if 'Date' in existing_df.columns:
                        existing_df = existing_df[existing_df['Date'].notna()]
                    if 'FTR' in existing_df.columns and existing_df['FTR'].isna().any():
                        needs_refresh = True
                if needs_refresh:
                    resp = session.get(url, timeout=15)
                    resp.raise_for_status()
                    df = pd.read_csv(BytesIO(resp.content))
                    df.to_csv(file_path, index=False)
                    print(f'Saved fixtures for {year}-{year + 1}...')
            except Exception as exc:
                print(f'Failed to save fixtures for {year}-{year + 1}: {exc}')
                continue


def get_current_fixtures(raw_data_current_path):
    matches_url = "https://api.football-data.org/v4/competitions/PL/matches"
    auth_token = os.environ.get("FOOTBALL_DATA_API_KEY")
    if not auth_token:
        raise RuntimeError("FOOTBALL_DATA_API_KEY is not set. Add it to .env or your environment.")
    headers = {"X-Auth-Token": auth_token}

    print("Getting results and fixtures for this year...")
    response = requests.get(matches_url, headers=headers, timeout=15)
    response.raise_for_status()
    match_data = response.json().get('matches', [])

    winner_map = {'HOME_TEAM': 'H', 'AWAY_TEAM': 'A', 'DRAW': 'D'}

    matches_dict = {
        'Date': [match['utcDate'].split('T')[0] for match in match_data],
        'HomeTeam': [convert_team_name(match['homeTeam']['name']) for match in match_data],
        'AwayTeam': [convert_team_name(match['awayTeam']['name']) for match in match_data],
        'FTHG': [match['score']['fullTime']['home'] if match['status'] == "FINISHED" else np.nan for match in match_data],
        'FTAG': [match['score']['fullTime']['away'] if match['status'] == "FINISHED" else np.nan for match in match_data],
        'FTR': [winner_map.get(match['score']['winner'], '') if match['status'] == "FINISHED" and match['score'].get('winner') else '' for match in match_data]
    }

    df = pd.DataFrame(matches_dict)
    df.to_csv(raw_data_current_path, index=False)


if __name__ == "__main__":
    from config import RAW_DATA_FILE_PATH_CURRENT
    get_current_fixtures(RAW_DATA_FILE_PATH_CURRENT)