# 2026–27 Premier League Match Predictor

A Python machine learning CLI tool that predicts English Premier League match outcomes (Home Win, Draw, Away Win) and win probabilities using chronological Elo ratings, rolling team form, and shot-on-target statistics.

---

## Features

- **Automated Data Ingestion**: Downloads and cleans Premier League match CSVs from `football-data.co.uk` across seasons `2018-19` through `2026-27`.
- **Leakage-Free Chronological Features (21 features)**:
  - Pre-match Elo ratings (`home_elo`, `away_elo`, `elo_diff`) with `BASE_ELO = 1500.0`, `ELO_HOME_ADVANTAGE = 65.0`, and `ELO_K = 20.0`.
  - Overall rolling form & derived team strength over a configurable match window (default `window = 5`).
  - Venue-specific rolling form (`home_venue_form`, `away_venue_form`).
  - Rolling averages and differentials for goals scored/conceded and shots on target (`HST`/`AST`).
- **Model Selection**: Evaluates `LogisticRegression`, `RandomForestClassifier`, and `HistGradientBoostingClassifier` on a chronological 80/20 train/test split (after a warmup period), selects the highest-accuracy model, and refits it on all available training data before predicting.
- **Interactive CLI**: Lists all clubs from the latest season and prompts you to select Home and Away teams by number.

---

## Prerequisites

- Python 3.10+
- Internet connection (to download CSVs from `football-data.co.uk`)
- Packages: `numpy`, `pandas`, `requests`, `scikit-learn` (all included in the repository root [`requirements.txt`](../../requirements.txt))

---

## Setup & How to Run

1. **Activate the virtual environment** (from the repository root):
   ```powershell
   .\.venv\Scripts\Activate.ps1
   ```
   *(If you haven't installed dependencies yet, run `pip install -r requirements.txt` from the repository root.)*

2. **Navigate to the project folder and run the predictor**:
   ```powershell
   cd python\2026_PL_Predictions
   python pl_match_predictor.py
   ```

3. **Select teams when prompted**:
   - Enter the serial number for the **Home** team.
   - Enter a different serial number for the **Away** team.
   - The script will train and evaluate the candidate models, then output the predicted outcome and class probabilities.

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
| `pl_match_predictor.py` | `PLPredictor` class, feature engineering, model evaluation/selection, and interactive CLI |
| `README.md` | Project documentation |
