import math
import os
import pandas as pd


DEFAULT_ELO = 1500.0
HOME_ADVANTAGE = 65.0
BASE_K = 20.0
SEASON_REVERSION = 0.25


def expected_score(rating_a, rating_b):
    """Return expected match score for team A against team B."""
    return 1.0 / (1.0 + 10.0 ** ((rating_b - rating_a) / 400.0))


def update_elo(home_elo, away_elo, ftr, goal_diff):
    """Return updated (home_elo, away_elo) after a completed match."""
    exp_home = expected_score(home_elo + HOME_ADVANTAGE, away_elo)
    exp_away = 1.0 - exp_home

    if ftr == 'H':
        actual_home, actual_away = 1.0, 0.0
    elif ftr == 'A':
        actual_home, actual_away = 0.0, 1.0
    else:
        actual_home, actual_away = 0.5, 0.5

    margin_multiplier = 1.0 + math.log1p(abs(goal_diff)) * 0.5
    k = BASE_K * margin_multiplier

    new_home = home_elo + k * (actual_home - exp_home)
    new_away = away_elo + k * (actual_away - exp_away)
    return new_home, new_away


def add_elo_ratings_all(cleaned_folder_path, from_year, to_year):
    """Compute pre-match Elo ratings chronologically across all seasons and write HomeElo, AwayElo, Elo_diff."""
    ratings = {}

    for year in range(from_year, to_year + 1):
        csv_path = os.path.join(cleaned_folder_path, f'{year}-{year + 1}.csv')
        if not os.path.exists(csv_path):
            continue

        # Regress ratings slightly toward the mean at the start of each new season
        if ratings:
            ratings = {
                team: (1.0 - SEASON_REVERSION) * elo + SEASON_REVERSION * DEFAULT_ELO
                for team, elo in ratings.items()
            }

        df = pd.read_csv(csv_path)
        home_elos, away_elos = [], []

        for _, row in df.iterrows():
            ht = row['HomeTeam']
            at = row['AwayTeam']
            h_elo = ratings.get(ht, DEFAULT_ELO)
            a_elo = ratings.get(at, DEFAULT_ELO)

            home_elos.append(round(h_elo, 2))
            away_elos.append(round(a_elo, 2))

            ftr = row['FTR']
            if ftr in ('H', 'D', 'A') and pd.notna(row['FTHG']) and pd.notna(row['FTAG']):
                gd = float(row['FTHG']) - float(row['FTAG'])
                ratings[ht], ratings[at] = update_elo(h_elo, a_elo, ftr, gd)

        df['HomeElo'] = pd.Series(home_elos, index=df.index)
        df['AwayElo'] = pd.Series(away_elos, index=df.index)
        df['Elo_diff'] = (df['HomeElo'] - df['AwayElo']).round(2)
        df.to_csv(csv_path, index=False)

    return ratings
