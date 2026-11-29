import os
import pandas as pd
from data_cleaning import clean, combine_matches
from file_utils import remove_directory


def test_clean_extracts_columns_and_dates():
    temp_dir = os.path.join(os.getcwd(), 'temp_clean_test')
    remove_directory(temp_dir)
    os.makedirs(temp_dir, exist_ok=True)

    raw_path = os.path.join(temp_dir, 'raw.csv')
    cleaned_path = os.path.join(temp_dir, 'cleaned.csv')

    pd.DataFrame([
        {'Date': '22/08/2026', 'HomeTeam': 'Arsenal', 'AwayTeam': 'Chelsea', 'FTHG': 2.0, 'FTAG': 1.0, 'FTR': 'H', 'Extra': 'ignore'},
        {'Date': None, 'HomeTeam': 'Skip', 'AwayTeam': 'Skip', 'FTHG': None, 'FTAG': None, 'FTR': None, 'Extra': 'ignore'},
    ]).to_csv(raw_path, index=False)

    clean(raw_path, cleaned_path, ['Date', 'HomeTeam', 'AwayTeam', 'FTHG', 'FTAG', 'FTR'])
    out = pd.read_csv(cleaned_path)

    assert list(out.columns) == ['Date', 'HomeTeam', 'AwayTeam', 'FTHG', 'FTAG', 'FTR']
    assert len(out) == 1
    assert out.loc[0, 'Date'] == '2026-08-22'
    assert out.loc[0, 'FTHG'] == 2

    remove_directory(temp_dir)


def test_combine_matches():
    temp_dir = os.path.join(os.getcwd(), 'temp_combine_test')
    remove_directory(temp_dir)
    os.makedirs(temp_dir, exist_ok=True)

    pd.DataFrame([{'Date': '2024-08-17', 'HomeTeam': 'Arsenal', 'AwayTeam': 'Wolves', 'FTR': 'H'}]).to_csv(
        os.path.join(temp_dir, '2024-2025.csv'), index=False
    )
    pd.DataFrame([{'Date': '2025-08-16', 'HomeTeam': 'Liverpool', 'AwayTeam': 'Chelsea', 'FTR': 'D'}]).to_csv(
        os.path.join(temp_dir, '2025-2026.csv'), index=False
    )

    combined = combine_matches(temp_dir, os.path.join(temp_dir, 'final.csv'), 2024, 2025, make_file=False)
    assert len(combined) == 2

    remove_directory(temp_dir)
