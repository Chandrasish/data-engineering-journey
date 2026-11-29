# English Premier League Match Prediction (2026–2027)

Apply machine learning to predict English Premier League soccer match outcomes and season standings, served via a Flask REST API.

---

## To Run

### 1. Install Dependencies
```bash
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
pip install -r ../../requirements.txt
```

### 2. Run the ML Pipeline
```bash
# Fetch fixtures, compute Elo ratings & features, train model, and predict
python run_pipeline.py

# Reuse cached model (best_clf.joblib) without retraining
python run_pipeline.py --skip_train
```

> **Note:** Set `FOOTBALL_DATA_API_KEY` in your environment if you have your own `football-data.org` v4 API token.

### 3. Run the Web Dashboard & API
```bash
python web_dashboard.py
```
Endpoints: `/`, `/rankings`, `/summary`, `/predictions`, `/previous_results`, `/refresh`.

### 4. Run Tests
```bash
pytest
```

---

## Scripts
1. **`data_cleaning.py`** *(formerly `clean_data.py`)* — Cleans raw CSVs, computes head-to-head stats, and persists data to SQLite.
2. **`feature_engineering.py`** *(formerly `current_status.py`)* — Builds rolling features (standings, goal difference, win/loss streaks, last 5 matches).
3. **`fetch_matches.py`** *(formerly `match_history.py`)* — Downloads historical CSVs from `football-data.co.uk` and current fixtures from `football-data.org` v4.
4. **`standings.py`** *(formerly `rankings.py`)* — Calculates league points and generates round-by-round standings.
5. **`elo_ratings.py`** — Computes chronological pre-match Elo ratings (`HomeElo`, `AwayElo`, `Elo_diff`) directly from historical match results (replaces `sofifa_scraper.py`).
6. **`train_and_predict.py`** *(formerly `predict.py`)* — Evaluates classifiers with 10-fold CV and predicts remaining season fixtures round-by-round.
7. **`run_pipeline.py`** *(formerly `model.py`)* — Main pipeline orchestrator.
8. **`file_utils.py`** *(formerly `helpers.py`)* — File, directory, and CSV utility helpers.
9. **`config.py`** *(formerly `constants.py`)* — Dynamic season year (`CURRENT_YEAR`) and file path configuration.
10. **`web_dashboard.py`** *(formerly `app.py`)* — Flask web dashboard and REST API serving predictions and standings from `data/database.db`.

---

## Data
- `data/raw/OVAs/` — Scraped team overall rating CSVs.
- `data/raw/results/` — Historical and current-season match results.
- `data/cleaned/standings/` — Historical league standings calculated by `standings.py`.
- `data/cleaned/results/` — Cleaned match results.
- `data/train_data/results/` — Feature-engineered match datasets.
- `data/train_data/final.csv` — Combined training/prediction dataset.
- `data/train_data/best_clf.joblib` — Cached best classifier.
- `data/train_data/model_confidence.csv` — Cross-validation scores for evaluated classifiers.
- `data/statistics/` — Predicted match outcomes (`prediction_result.csv`), final standings (`prediction_ranking.csv`), and round-by-round summaries.
- `data/database.db` — SQLite database storing results, predictions, standings, and summary.
