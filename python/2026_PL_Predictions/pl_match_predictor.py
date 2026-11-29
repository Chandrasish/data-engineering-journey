from collections import defaultdict, deque
from io import BytesIO

import numpy as np
import pandas as pd
import requests
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler


class PLPredictor:
    """Predicts Premier League match outcomes using Elo, rolling form, and shot stats."""

    FEATURE_COLUMNS = [
        'home_elo',
        'away_elo',
        'elo_diff',
        'home_team_strength',
        'away_team_strength',
        'strength_diff',
        'home_recent_form',
        'away_recent_form',
        'form_diff',
        'home_venue_form',
        'away_venue_form',
        'home_goals_avg',
        'away_goals_avg',
        'home_goals_conceded_avg',
        'away_goals_conceded_avg',
        'goal_diff_avg',
        'home_sot_avg',
        'away_sot_avg',
        'home_sot_conceded_avg',
        'away_sot_conceded_avg',
        'sot_diff_avg',
    ]

    DEFAULT_STATS = (50.0, 5.0, 1.4, 1.4, 4.5, 4.5)  # strength, form, gf, ga, sot_f, sot_a
    BASE_ELO = 1500.0
    ELO_HOME_ADVANTAGE = 65.0
    ELO_K = 20.0

    def __init__(self, window=5):
        if window < 1:
            raise ValueError("window must be at least 1")
        self.window = window
        self.model = None
        self.model_name = None
        self.match_data = None
        self.latest_elo = None
        self.latest_all_history = None
        self.latest_home_history = None
        self.latest_away_history = None

    def get_football_data(self):
        """Download and clean Premier League match CSVs across recent seasons."""
        season_urls = {
            '2018-19': 'https://www.football-data.co.uk/mmz4281/1819/E0.csv',
            '2019-20': 'https://www.football-data.co.uk/mmz4281/1920/E0.csv',
            '2020-21': 'https://www.football-data.co.uk/mmz4281/2021/E0.csv',
            '2021-22': 'https://www.football-data.co.uk/mmz4281/2122/E0.csv',
            '2022-23': 'https://www.football-data.co.uk/mmz4281/2223/E0.csv',
            '2023-24': 'https://www.football-data.co.uk/mmz4281/2324/E0.csv',
            '2024-25': 'https://www.football-data.co.uk/mmz4281/2425/E0.csv',
            '2025-26': 'https://www.football-data.co.uk/mmz4281/2526/E0.csv',
            '2026-27': 'https://www.football-data.co.uk/mmz4281/2627/E0.csv',
        }

        all_matches = []

        with requests.Session() as session:
            session.headers.update({'User-Agent': 'PLPredictor/1.0'})
            for season, url in season_urls.items():
                try:
                    response = session.get(url, timeout=10)
                    response.raise_for_status()
                    season_data = pd.read_csv(BytesIO(response.content), encoding_errors='replace')
                    clean_data = self.clean_season_data(season_data, season)
                    if not clean_data.empty:
                        all_matches.append(clean_data)
                except (requests.RequestException, pd.errors.ParserError, UnicodeDecodeError) as e:
                    print(f"Couldn't get {season} data: {e}")

        if not all_matches:
            print("No data could be loaded")
            return False

        self.match_data = (
            pd.concat(all_matches, ignore_index=True)
            .sort_values(['season', 'date'], kind='mergesort')
            .reset_index(drop=True)
        )
        return True

    def clean_season_data(self, data, season):
        """Extract and normalize match columns using vectorized operations."""
        required = ['HomeTeam', 'AwayTeam', 'FTHG', 'FTAG']
        output_cols = [
            'season', 'date', 'home_team', 'away_team',
            'home_goals', 'away_goals', 'home_sot', 'away_sot', 'result',
        ]
        if not all(col in data.columns for col in required):
            return pd.DataFrame(columns=output_cols)

        df = data.dropna(subset=required).copy()
        df['home_goals'] = pd.to_numeric(df['FTHG'], errors='coerce')
        df['away_goals'] = pd.to_numeric(df['FTAG'], errors='coerce')
        df = df.dropna(subset=['home_goals', 'away_goals'])

        df['home_goals'] = df['home_goals'].astype(int)
        df['away_goals'] = df['away_goals'].astype(int)
        df['home_sot'] = (
            pd.to_numeric(df['HST'], errors='coerce').fillna(4.5)
            if 'HST' in df.columns
            else 4.5
        )
        df['away_sot'] = (
            pd.to_numeric(df['AST'], errors='coerce').fillna(4.5)
            if 'AST' in df.columns
            else 4.5
        )
        df['date'] = (
            pd.to_datetime(df['Date'], dayfirst=True, format='mixed', errors='coerce')
            if 'Date' in df.columns
            else pd.NaT
        )
        df['season'] = season
        df['home_team'] = df['HomeTeam'].astype(str).str.strip()
        df['away_team'] = df['AwayTeam'].astype(str).str.strip()
        df = df[(df['home_team'] != '') & (df['away_team'] != '')]
        df['result'] = np.where(
            df['home_goals'] > df['away_goals'],
            'H',
            np.where(df['away_goals'] > df['home_goals'], 'A', 'D'),
        )

        return df[output_cols].reset_index(drop=True)

    @classmethod
    def _stats_from_history(cls, history):
        """Return (strength, form, goals_for, goals_against, sot_for, sot_against)."""
        num_games = len(history)
        if num_games == 0:
            return cls.DEFAULT_STATS

        points = 0
        goals_scored = 0
        goals_conceded = 0
        sot_for = 0.0
        sot_against = 0.0
        for pts, gf, ga, sf, sa in history:
            points += pts
            goals_scored += gf
            goals_conceded += ga
            sot_for += sf
            sot_against += sa

        strength = min(90.0, max(10.0, (points / num_games) * 20.0 + 20.0))
        return (
            strength,
            float(points),
            goals_scored / num_games,
            goals_conceded / num_games,
            sot_for / num_games,
            sot_against / num_games,
        )

    @staticmethod
    def _build_feature_tuple(home_elo, away_elo, home_stats, away_stats, home_venue, away_venue):
        """Assemble one pre-match feature tuple matching FEATURE_COLUMNS."""
        h_str, h_form, h_gf, h_ga, h_sf, h_sa = home_stats
        a_str, a_form, a_gf, a_ga, a_sf, a_sa = away_stats
        hv_form = home_venue[1]
        av_form = away_venue[1]

        return (
            home_elo,
            away_elo,
            home_elo - away_elo,
            h_str,
            a_str,
            h_str - a_str,
            h_form,
            a_form,
            h_form - a_form,
            hv_form,
            av_form,
            h_gf,
            a_gf,
            h_ga,
            a_ga,
            (h_gf - h_ga) - (a_gf - a_ga),
            h_sf,
            a_sf,
            h_sa,
            a_sa,
            (h_sf - h_sa) - (a_sf - a_sa),
        )

    def calculate_simple_features(self, data):
        """Compute O(N) Elo and rolling pre-match features in chronological order."""
        enhanced_data = data.sort_values(['season', 'date'], kind='mergesort').reset_index(drop=True)
        elo = defaultdict(lambda: self.BASE_ELO)
        all_history = defaultdict(lambda: deque(maxlen=self.window))
        home_history = defaultdict(lambda: deque(maxlen=self.window))
        away_history = defaultdict(lambda: deque(maxlen=self.window))

        feature_rows = []

        for row in enhanced_data.itertuples(index=False):
            home_elo = elo[row.home_team]
            away_elo = elo[row.away_team]

            home_stats = self._stats_from_history(all_history[row.home_team])
            away_stats = self._stats_from_history(all_history[row.away_team])
            home_venue = self._stats_from_history(home_history[row.home_team])
            away_venue = self._stats_from_history(away_history[row.away_team])

            feature_rows.append(
                self._build_feature_tuple(home_elo, away_elo, home_stats, away_stats, home_venue, away_venue)
            )

            if row.result == 'H':
                home_pts, away_pts, actual_home = 3, 0, 1.0
            elif row.result == 'A':
                home_pts, away_pts, actual_home = 0, 3, 0.0
            else:
                home_pts, away_pts, actual_home = 1, 1, 0.5

            expected_home = 1.0 / (1.0 + 10.0 ** ((away_elo - (home_elo + self.ELO_HOME_ADVANTAGE)) / 400.0))
            delta = self.ELO_K * (actual_home - expected_home)
            elo[row.home_team] = home_elo + delta
            elo[row.away_team] = away_elo - delta

            home_record = (home_pts, row.home_goals, row.away_goals, row.home_sot, row.away_sot)
            away_record = (away_pts, row.away_goals, row.home_goals, row.away_sot, row.home_sot)

            all_history[row.home_team].append(home_record)
            all_history[row.away_team].append(away_record)
            home_history[row.home_team].append(home_record)
            away_history[row.away_team].append(away_record)

        self.latest_elo = elo
        self.latest_all_history = all_history
        self.latest_home_history = home_history
        self.latest_away_history = away_history

        features_df = pd.DataFrame.from_records(feature_rows, columns=self.FEATURE_COLUMNS)
        enhanced_data = pd.concat([enhanced_data, features_df], axis=1)
        print(f"Features calculated for {len(enhanced_data)} matches")
        return enhanced_data

    def prepare_training_data(self, data):
        """Select feature matrix X and target vector y."""
        print("Preparing data for training...")
        X = data[self.FEATURE_COLUMNS].copy()
        y = data['result']

        print(f"Training data shape: {X.shape}")
        return X, y

    def train_model(self):
        """Train candidate models on a chronological split and select the most accurate."""
        if self.match_data is None or self.match_data.empty:
            print("No data loaded! Run get_football_data() first.")
            return False

        data_with_features = self.calculate_simple_features(self.match_data)
        warmup = min(100, len(data_with_features) // 5)
        training_data = data_with_features.iloc[warmup:].reset_index(drop=True)
        if len(training_data) < 20:
            print("Not enough matches to train a model.")
            return False

        X, y = self.prepare_training_data(training_data)

        X_train, X_test, y_train, y_test = train_test_split(
            X, y, test_size=0.2, shuffle=False
        )

        candidates = {
            'LogisticRegression': make_pipeline(
                StandardScaler(),
                LogisticRegression(C=0.5, max_iter=1000, random_state=42),
            ),
            'RandomForest': RandomForestClassifier(
                n_estimators=200,
                max_depth=7,
                min_samples_leaf=8,
                random_state=42,
                n_jobs=-1,
            ),
            'HistGradientBoosting': HistGradientBoostingClassifier(
                max_iter=150,
                max_depth=4,
                learning_rate=0.05,
                min_samples_leaf=20,
                random_state=42,
            ),
        }

        best_acc = -1.0
        print(f"\nEvaluating models on {len(X_test)} chronological test matches:")
        for name, candidate in candidates.items():
            candidate.fit(X_train, y_train)
            acc = accuracy_score(y_test, candidate.predict(X_test))
            print(f"  {name}: {acc:.1%}")
            if acc > best_acc:
                best_acc = acc
                self.model = candidate
                self.model_name = name

        print(f"\nSelected best model: {self.model_name} ({best_acc:.1%} accuracy)")

        # Refit selected model on all available training data before live prediction
        self.model.fit(X, y)

        return True

    def predict_match(self, home_team, away_team):
        """Predict match outcome and probabilities for home_team vs away_team."""
        if self.model is None or self.latest_elo is None:
            raise RuntimeError("Model is not trained. Call train_model() before predict_match().")

        print(f"PREDICTING: {home_team} vs {away_team}")
        print("=" * 50)

        home_elo = self.latest_elo.get(home_team, self.BASE_ELO)
        away_elo = self.latest_elo.get(away_team, self.BASE_ELO)
        home_stats = self._stats_from_history(self.latest_all_history.get(home_team, ()))
        away_stats = self._stats_from_history(self.latest_all_history.get(away_team, ()))
        home_venue = self._stats_from_history(self.latest_home_history.get(home_team, ()))
        away_venue = self._stats_from_history(self.latest_away_history.get(away_team, ()))

        feature_row = self._build_feature_tuple(
            home_elo, away_elo, home_stats, away_stats, home_venue, away_venue
        )
        match_features = pd.DataFrame.from_records([feature_row], columns=self.FEATURE_COLUMNS)

        prediction = self.model.predict(match_features)[0]
        probabilities = self.model.predict_proba(match_features)[0]

        results = {'H': f'{home_team} Win', 'D': 'Draw', 'A': f'{away_team} Win'}
        classes = self.model.classes_

        print(f"Elo Ratings: {home_team} ({home_elo:.0f}) vs {away_team} ({away_elo:.0f})")
        print(f"PREDICTION: {results[prediction]}")
        print("Probabilities:")
        for outcome, prob in zip(classes, probabilities):
            print(f"  {results[outcome]}: {prob:.1%}")

        return prediction, probabilities


def select_teams(match_data):
    """Display clubs from the latest season with serial numbers and prompt for Home/Away."""
    if match_data is None or match_data.empty:
        return None, None

    latest_season = match_data['season'].iloc[-1]
    latest_df = match_data[match_data['season'] == latest_season]
    teams = sorted(
        pd.unique(latest_df[['home_team', 'away_team']].values.ravel())
    )
    if len(teams) < 2:
        print("Not enough teams found in the latest season to select a match.")
        return None, None

    print(f"\nPremier League Clubs ({latest_season}):")
    print("-" * 40)
    for idx, team in enumerate(teams, start=1):
        print(f"  {idx:2d}. {team}")

    def prompt_team(role, exclude=None):
        while True:
            try:
                raw = input(f"\nEnter the number for the {role} team (1-{len(teams)}): ").strip()
            except (EOFError, KeyboardInterrupt):
                print("\nSelection cancelled.")
                return None

            if not raw.isdigit():
                print(f"Invalid input. Please enter a number between 1 and {len(teams)}.")
                continue
            choice = int(raw)
            if not (1 <= choice <= len(teams)):
                print(f"Out of range. Please enter a number between 1 and {len(teams)}.")
                continue
            selected = teams[choice - 1]
            if selected == exclude:
                print(f"{selected} is already selected as the Home team. Pick a different Away team.")
                continue
            return selected

    home_team = prompt_team("Home")
    if home_team is None:
        return None, None
    away_team = prompt_team("Away", exclude=home_team)
    if away_team is None:
        return None, None
    return home_team, away_team


def main():
    predictor = PLPredictor()

    if not predictor.get_football_data():
        print("Couldn't get data. Stopping here.")
        return

    home_team, away_team = select_teams(predictor.match_data)
    if home_team is None or away_team is None:
        return

    if not predictor.train_model():
        print("Couldn't train model. Stopping here.")
        return

    print("\nMATCH PREDICTION FOR TODAY")
    print(f"Match: {home_team} (Home) vs {away_team} (Away)")
    print("-" * 60)

    predictor.predict_match(
        home_team=home_team,
        away_team=away_team,
    )

    return predictor


if __name__ == "__main__":
    model = main()
