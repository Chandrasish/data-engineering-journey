import os
import pandas as pd
from feature_engineering import add_current_details
from file_utils import remove_directory


def test_add_current_details_streaks_and_standings():
    temp_dir = os.path.join(os.getcwd(), 'temp_fe_test')
    remove_directory(temp_dir)
    os.makedirs(temp_dir, exist_ok=True)

    csv_in = os.path.join(temp_dir, '2026-2027.csv')
    csv_out = os.path.join(temp_dir, 'out_2026-2027.csv')

    pd.DataFrame([
        {'Date': '2026-08-21', 'HomeTeam': 'Arsenal', 'AwayTeam': 'Chelsea', 'FTHG': 2, 'FTAG': 0, 'FTR': 'H'},
        {'Date': '2026-08-28', 'HomeTeam': 'Arsenal', 'AwayTeam': 'Leeds', 'FTHG': 1, 'FTAG': 0, 'FTR': 'H'},
        {'Date': '2026-09-04', 'HomeTeam': 'Arsenal', 'AwayTeam': 'Everton', 'FTHG': 3, 'FTAG': 1, 'FTR': 'H'},
        {'Date': '2026-09-11', 'HomeTeam': 'Arsenal', 'AwayTeam': 'Fulham', 'FTHG': 1, 'FTAG': 1, 'FTR': 'D'},
    ]).to_csv(csv_in, index=False)

    add_current_details(csv_in, csv_out, temp_dir, 2026)
    out = pd.read_csv(csv_out)

    assert out.loc[0, 'HT_match_played'] == 0
    assert out.loc[3, 'HT_match_played'] == 3
    assert out.loc[3, 'HT_current_standing'] == 9
    assert out.loc[3, 'HT_3_win_streak'] == 1

    remove_directory(temp_dir)
