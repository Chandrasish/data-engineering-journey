import datetime
import os

def get_current_season():
    now = datetime.datetime.now()
    # By July, fixture of the season should be available.
    new_season_start = datetime.datetime(now.year, 7, 1)
    return now.year if now > new_season_start else now.year - 1

# Constants
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CURRENT_YEAR = get_current_season()
CURRENT_FILE = '{}-{}.csv'.format(CURRENT_YEAR, CURRENT_YEAR + 1)

DATA_PATH = os.path.join(BASE_DIR, 'data')

RAW_DATA_FILE_PATH = os.path.join(DATA_PATH, 'raw', 'results')
OVA_FILE_PATH = os.path.join(DATA_PATH, 'raw', 'OVAs')

STANDINGS_PATH = os.path.join(DATA_PATH, 'cleaned', 'standings')
RAW_CLEANED_DATA_FILE_PATH = os.path.join(DATA_PATH, 'cleaned', 'results')

CLEANED_DATA_FILE_PATH = os.path.join(DATA_PATH, 'train_data', 'results')
FINAL_FILE = os.path.join(DATA_PATH, 'train_data', 'final.csv')
CLF_FILE = os.path.join(DATA_PATH, 'train_data', 'best_clf.joblib')
CONFIDENCE_FILE = os.path.join(DATA_PATH, 'train_data', 'model_confidence.csv')

STATISTICS_PATH = os.path.join(DATA_PATH, 'statistics')
DATABASE_PATH = os.path.join(DATA_PATH, 'database.db')

RAW_DATA_FILE_PATH_CURRENT =         os.path.join(RAW_DATA_FILE_PATH, CURRENT_FILE)
RAW_CLEANED_DATA_FILE_PATH_CURRENT = os.path.join(RAW_CLEANED_DATA_FILE_PATH, CURRENT_FILE)
CLEANED_DATA_FILE_PATH_CURRENT =     os.path.join(CLEANED_DATA_FILE_PATH, CURRENT_FILE)

PRED_RANKING_ROUND_PATH =         os.path.join(STATISTICS_PATH, 'round_rankings')
PREDICTION_FILE =                 os.path.join(STATISTICS_PATH, 'prediction_result.csv')
PRED_RANKING_FILE =               os.path.join(STATISTICS_PATH, 'prediction_ranking.csv')
PRED_RANKING_ROUND_SUMMARY_FILE = os.path.join(STATISTICS_PATH, 'round_rankings_summary.csv')

SCRAPER_TIMEOUT = 5
SCRAPER_SLEEP = 1
