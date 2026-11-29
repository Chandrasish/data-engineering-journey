import os
import pandas as pd
from elo_ratings import DEFAULT_ELO, add_elo_ratings_all, expected_score, update_elo
from file_utils import remove_directory


def test_expected_score_symmetry():
    assert abs(expected_score(1500, 1500) - 0.5) < 1e-9
    assert expected_score(1600, 1400) > 0.5


def test_update_elo_home_win():
    new_h, new_a = update_elo(1500.0, 1500.0, 'H', 2)
    assert new_h > 1500.0
    assert new_a < 1500.0


def test_add_elo_ratings_all():
    temp_dir = os.path.join(os.getcwd(), 'temp_elo_test')
    remove_directory(temp_dir)
    os.makedirs(temp_dir, exist_ok=True)

    df = pd.DataFrame([
        {'Date': '2026-08-22', 'HomeTeam': 'Arsenal', 'AwayTeam': 'Chelsea', 'FTHG': 2.0, 'FTAG': 0.0, 'FTR': 'H'},
        {'Date': '2026-08-29', 'HomeTeam': 'Chelsea', 'AwayTeam': 'Arsenal', 'FTHG': None, 'FTAG': None, 'FTR': None},
    ])
    csv_path = os.path.join(temp_dir, '2026-2027.csv')
    df.to_csv(csv_path, index=False)

    add_elo_ratings_all(temp_dir, 2026, 2026)
    out = pd.read_csv(csv_path)

    assert out.loc[0, 'HomeElo'] == DEFAULT_ELO
    assert out.loc[0, 'AwayElo'] == DEFAULT_ELO
    assert out.loc[0, 'Elo_diff'] == 0.0
    # After Arsenal beat Chelsea at home, Arsenal's Elo > 1500 and Chelsea's < 1500
    assert out.loc[1, 'AwayElo'] > DEFAULT_ELO
    assert out.loc[1, 'HomeElo'] < DEFAULT_ELO

    remove_directory(temp_dir)
