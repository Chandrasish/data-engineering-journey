# English Premier League Match Prediction (2026–2027)

Apply machine learning to predict English Premier League match outcomes and season standings, served via a Flask web dashboard and REST API.

---

## Prerequisites

- Python 3.10+
- Dependencies listed in [`playground/requirements.txt`](../requirements.txt)
- Optional: a `football-data.org` v4 API token set as `FOOTBALL_DATA_API_KEY` in your environment (or repository root `.env`)

---

## To Run

### 1. Activate Environment & Install Dependencies
From the repository root:
```powershell
.\.venv\Scripts\Activate.ps1
# If dependencies aren't installed yet:
pip install -r playground\requirements.txt
```

Then navigate to this project folder:
```powershell
cd playground\English-Premier-League-Prediction
```

### 2. Run the ML Pipeline
```powershell
# Fetch fixtures, compute Elo ratings & features, train model, and predict
python run_pipeline.py

# Reuse cached model (data/train_data/best_clf.joblib) without retraining
python run_pipeline.py --skip_train
```

Other available flags:
- `--skip_scrape` — legacy flag retained for CLI compatibility (Elo ratings are computed directly from match history via `elo_ratings.py`).

### 3. Run the Web Dashboard & API
```powershell
python web_dashboard.py
```
Starts the Flask server on `http://127.0.0.1:5000/` and opens it in your default browser.

Available endpoints:
- `/` — Interactive dashboard UI
- `/rankings` — Predicted final and round-by-round league standings
- `/summary` — Model accuracy and predicted champion summary
- `/predictions` — Upcoming match outcome predictions and probabilities
- `/previous_results` — Completed current-season match results
- `/refresh` — Triggers a background pipeline refresh

### 4. Run Tests
```powershell
pytest
```
Runs the 7 unit test suites in `tests/` covering data cleaning, Elo ratings, feature engineering, fixture fetching, file utilities, standings, and model training/prediction.

---

## Scripts

### Entrypoints (Project Root)
- **`run_pipeline.py`** *(formerly `model.py`)* — Main pipeline orchestrator (processes history/Elo from `1993` onward and trains on `2006+` matches).
- **`web_dashboard.py`** *(formerly `app.py`)* — Flask web dashboard and REST API serving predictions and standings from `data/database.db`.

### Supporting Modules (`supporting files/`)
1. **`supporting files/data_cleaning.py`** *(formerly `clean_data.py`)* — Cleans raw CSVs, computes head-to-head stats, and persists data to SQLite.
2. **`supporting files/feature_engineering.py`** *(formerly `current_status.py`)* — Builds rolling features (standings, goal difference, win/loss streaks, last 5 matches).
3. **`supporting files/fetch_matches.py`** *(formerly `match_history.py`)* — Downloads historical CSVs from `football-data.co.uk` (from `1993` onward) and current fixtures from `football-data.org` v4.
4. **`supporting files/standings.py`** *(formerly `rankings.py`)* — Calculates league points and generates round-by-round standings.
5. **`supporting files/elo_ratings.py`** — Computes chronological pre-match Elo ratings (`HomeElo`, `AwayElo`, `Elo_diff`) directly from historical match results (replaces `sofifa_scraper.py`).
6. **`supporting files/train_and_predict.py`** *(formerly `predict.py`)* — Evaluates classifiers with 10-fold CV and predicts remaining season fixtures round-by-round.
7. **`supporting files/file_utils.py`** *(formerly `helpers.py`)* — File, directory, and CSV utility helpers.
8. **`supporting files/config.py`** *(formerly `constants.py`)* — Dynamic season year (`CURRENT_YEAR`) and file path configuration.

---

## Data

- `data/raw/results/` — Historical and current-season match results (from `1993-1994` onward).
- `data/cleaned/standings/` — Historical league standings calculated by `standings.py`.
- `data/cleaned/results/` — Cleaned match results.
- `data/train_data/results/` — Feature-engineered match datasets.
- `data/train_data/final.csv` — Combined training/prediction dataset.
- `data/train_data/best_clf.joblib` — Cached best classifier.
- `data/train_data/model_confidence.csv` — Cross-validation scores for evaluated classifiers.
- `data/statistics/` — Predicted match outcomes (`prediction_result.csv`), final standings (`prediction_ranking.csv`), and round-by-round summaries (`round_rankings_summary.csv`).
- `data/database.db` — SQLite database storing results, predictions, standings, and summary.
