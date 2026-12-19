# 2026–27 Premier League Match Predictor

A Python machine learning web app and predictor that forecasts English Premier League match outcomes (Home Win, Draw, Away Win) and win probabilities using chronological Elo ratings, rolling team form, and shot-on-target statistics.

---

## Features

- **Automated Data Ingestion**: Downloads and cleans Premier League match CSVs from `football-data.co.uk` across seasons `2018-19` through `2026-27`.
- **Leakage-Free Chronological Features (21 features)**:
  - Pre-match Elo ratings (`home_elo`, `away_elo`, `elo_diff`) with `BASE_ELO = 1500.0`, `ELO_HOME_ADVANTAGE = 65.0`, and `ELO_K = 20.0`.
  - Overall rolling form & derived team strength over a configurable match window (default `window = 5`).
  - Venue-specific rolling form (`home_venue_form`, `away_venue_form`).
  - Rolling averages and differentials for goals scored/conceded and shots on target (`HST`/`AST`).
- **Model Selection**: Evaluates `LogisticRegression`, `RandomForestClassifier`, and `HistGradientBoostingClassifier` on a chronological 80/20 train/test split (after a warmup period), selects the highest-accuracy model, and refits it on all available training data before predicting.
- **Interactive Web Dashboard & WSGI App**:
  - Local HTTP dashboard (`supporting files/dashboard.py`) with `/`, `/api/predict`, and `/api/retrain` endpoints.
  - Optional official club crests via `football-data.org` v4 API when `FOOTBALL_DATA_API_KEY` is set in the repository root `.env` (falls back to built-in SVG crests if unset).
  - Production WSGI entrypoint (`supporting files/wsgi.py`) for `gunicorn` (configured in [`render.yaml`](../../render.yaml)).

---

## Prerequisites

- Python 3.10+ (Render config targets `3.13.2`)
- Internet connection (to download CSVs from `football-data.co.uk`)
- Packages: `gunicorn`, `pandas`, `numpy`, `scikit-learn`, `requests`, `python-dotenv` (listed in [`requirements.txt`](requirements.txt) and included in [`playground/requirements.txt`](../requirements.txt))

---

## Setup & How to Run

1. **Activate the virtual environment** (from the repository root):
   ```powershell
   .\.venv\Scripts\Activate.ps1
   ```
   *(If you haven't installed dependencies yet, run `pip install -r playground\2026_PL_Predictions\requirements.txt` or `pip install -r playground\requirements.txt` from the repository root.)*

2. **Optional — Enable official club crests**:
   Add `FOOTBALL_DATA_API_KEY=<your_key>` to `.env` in the repository root. Without it, the dashboard uses fallback SVG crests.

3. **Run the local dashboard**:
   ```powershell
   cd playground\2026_PL_Predictions
   python pl_match_predictor.py
   ```
   The script downloads the latest match data, trains and selects the best model, starts a local server (`http://127.0.0.1:<port>/`, or `PORT` if set), and opens the dashboard in your browser.

4. **Run via Gunicorn (WSGI / Render)**:
   ```powershell
   gunicorn --chdir "playground/2026_PL_Predictions/supporting files" wsgi:app --bind 0.0.0.0:8000 --workers 1 --threads 4 --timeout 120
   ```

---

## Programmatic Usage

You can also import `PLPredictor` directly in Python:

```python
from pl_match_predictor import PLPredictor

predictor = PLPredictor(window=5)
if predictor.get_football_data() and predictor.train_model():
    prediction, probabilities = predictor.predict_match("Arsenal", "Liverpool")
```

---

## Project Structure

| File | Description |
|---|---|
| `pl_match_predictor.py` | `PLPredictor` class, feature engineering, model evaluation/selection, and local dashboard launcher |
| `supporting files/dashboard.py` | HTTP dashboard UI, `/api/predict` and `/api/retrain` handlers, and optional `football-data.org` crest fetcher |
| `supporting files/wsgi.py` | WSGI entrypoint (`app`) for `gunicorn` / Render deployment |
| `requirements.txt` | Project-specific Python dependencies |
| `README.md` | Project documentation |
