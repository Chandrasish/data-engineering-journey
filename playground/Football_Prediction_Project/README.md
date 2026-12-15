# Smart Football Predictor (2026–27 Premier League Edition)

A machine learning pipeline and Flask web application that predicts upcoming **2026–27 English Premier League** match outcomes (Home Win, Draw, Away Win probabilities) grouped by Gameweek, alongside each club's recent 5-match form.

> Originated from [mhaythornthwaite/Football_Prediction_Project](https://github.com/mhaythornthwaite/Football_Prediction_Project) and updated with `live_2026_pipeline.py` and `web_server/server.py` using free data sources for the 2026–27 season.

---

## Live 2026–27 Pipeline: Prerequisites & Setup

1. **Python & Dependencies**:
   Use Python 3.10+ and install dependencies from [`requirements.txt`](requirements.txt) (or [`playground/requirements.txt`](../requirements.txt)) from the repository root:
   ```powershell
   .\.venv\Scripts\Activate.ps1
   pip install -r playground\Football_Prediction_Project\requirements.txt
   ```

2. **API Key Configuration**:
   Create or update the `.env` file at the **repository root** with your [football-data.org](https://www.football-data.org/) v4 API key:
   ```env
   FOOTBALL_DATA_API_KEY=your_api_key_here
   ```

---

## How to Run (2026–27 Live Pipeline & Web App)

### Step 1: Generate Predictions & Team Form Stats
```powershell
cd playground\Football_Prediction_Project
python live_2026_pipeline.py
```
What this does:
1. Downloads Premier League match CSVs (`2019-20` through `2026-27`) from `football-data.co.uk`.
2. Builds leakage-free **10-match rolling averages** for 6 stats per side (`Goals`, `Shots`, `ShotsOnTarget`, `Corners`, `Fouls`, `YellowCards` — 12 features total) and tracks each team's last 5 results.
3. Evaluates a `StandardScaler` + `RandomForestClassifier` (`n_estimators=300`, `max_depth=6`, `min_samples_leaf=8`) via 5-fold stratified cross-validation, then fits on all historical matches.
4. Fetches `SCHEDULED` / `TIMED` 2026–27 fixtures and club crests from `football-data.org` v4, converts kickoff times to IST (`Asia/Kolkata`), and writes:
   - `predictions/pl_predictions.csv` (pickled `DataFrame`)
   - `prem_clean_fixtures_and_dataframes/2019_2020_2021_2022_2023_2024_additional_stats_dict.txt` (pickled recent-form dictionary)

### Step 2: Launch the Flask Web App
```powershell
python web_server/server.py
```
- Serves the dashboard at `http://127.0.0.1:5000/` and opens it in your default browser (pass `--no-browser` or set `NO_BROWSER=1` to skip auto-opening).
- Displays up to 50 upcoming fixtures grouped by Gameweek (`Gameweek <N>`) with Home Win / Draw / Away Win probabilities and each team's last 5 results.
- Health check endpoint: `GET /health` → `{"status": "ok"}`.

---

## Project Structure

| Path | Purpose |
|---|---|
| `live_2026_pipeline.py` | End-to-end 2026–27 data fetch, rolling feature engineering, Random Forest training, and fixture prediction |
| `web_server/server.py` | Flask app serving `web_server/templates/index.html` with Gameweek-grouped predictions |
| `predictions/` | Generated prediction output (`pl_predictions.csv`) |
| `prem_clean_fixtures_and_dataframes/` | Cached match dataframes and `additional_stats_dict` form lookup |
| `01_api_data_request.py`, `02_cleaning_stats_data.py`, `03_feature_engineering.py` | Legacy API-Football ingestion, cleaning, and feature scripts |
| `04_feature_engineering_data_visualisation.ipynb` | Exploratory feature correlation and draw distribution visualizations |
| `ml_functions/` | Shared preprocessing, feature engineering, and model evaluation helpers |
| `ml_model_build_*/` | Historical experiments (Random Forest, SVM, KNN, MLP Deep Learning, Ensemble, Dimensionality Reduction) |
| `figures/` | Evaluation plots (feature scatter plots, confusion matrices, probability calibration histograms) |
| `LICENSE` | MIT License |

---

## Original Research & Model Background

The original study explored whether 10-game rolling difference features (goals, shots, shots inside the box, possession, pass accuracy, corners, fouls) could achieve >50% test accuracy with well-calibrated probabilities:
- **Evaluated Models**: Random Forest (`50.8%`), K-Nearest Neighbours (`51.5%`), and SVM (`46.4%`) on 2019–20 fixtures.
- **Model Choice**: Random Forest was preferred over KNN because its predicted probabilities aligned more reliably with actual win frequencies, while draws remained the hardest class to predict due to class imbalance and high variance.

---

## License

This project is licensed under the MIT License. See the [LICENSE](LICENSE) file for details.
