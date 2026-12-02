# FPL Squad Studio — Optimizer & ML Engine

End-to-end Fantasy Premier League (FPL) data engineering, hybrid machine learning forecasting, and Mixed-Integer Linear Programming (MILP) squad optimization with an interactive **Flask + Plotly** web dashboard.

---

## Architecture (Medallion + ML + MILP)
1. **Bronze (`data/bronze/`)**: Raw JSON snapshots from the official FPL API, historical season CSVs (Vaastav's FPL archive), and historical/live bookmaker odds.
2. **Silver (`data/silver/fpl.db`)**: Normalized SQLite warehouse (`teams`, `players`, `gameweeks`, `fixtures`, `player_gw_stats`, `match_odds`, `live_match_odds`, `manager_picks`, `manager_state`, `manager_chips`) with official FPL selling-price logic.
3. **Gold (`data/gold/gold.db`)**: Strictly causal (`.shift(1)`) rolling player form, xG/xA overperformance, opponent strength, and implied odds features.
4. **ML Engine (`models/fpl_xgb_bundle.joblib`)**: Position-specific Hybrid ML Ensemble (Two-Stage XGBoost + HistGradientBoosting + Dixon-Coles Poisson clean-sheet calibration) with walk-forward temporal backtesting.
5. **MILP Optimizer (`scipy.optimize.milp`)**: Sparse MILP solver for exact 15-man squad selection, Starting XI, Captain/VC, Bench auto-sub order, transfer/hit optimization, chips (`bboost`, `3xc`, `freehit`, `wildcard`), and risk profiles (`balanced`, `safe`, `differential`).
6. **Web Dashboard (`Flask + Plotly`)**: Dark-glass interactive studio at `http://127.0.0.1:5050` (with in-memory projection, chip-plan, and benchmark caching) featuring:
   - **KPIs & Squad Rating %**: Projected Starting XI xPts, Net xPts, **Squad Rating %** vs. optimal AI squad, Captain/Vice, and Hits/Bank Left.
   - **Pitch & Transfers**: Tactical pitch with distinct 20-club SVG jersey kits, 3-GW FDR fixture strips, injury/availability badges, quick `1 / 3 / 5 GW` horizon switcher, position-matched `SELL -> BUY` recommendations, custom lineup/captain override, and What-If transfer simulator.
   - **Player Explorer & Value**: Interactive Price-vs-xPts scatter, top projected players chart, **Next 3 GWs** FDR strip, **Affordable only** filter, and searchable projections table.
   - **Chip Timing Planner**: 6-GW lookahead for Bench Boost, Triple Captain, Free Hit, and Wildcard, automatically respecting chips already played in the active half-season.

---

## Prerequisites & Setup

- **Python 3.13+**

From the `python/Fantasy Squad` directory:

```powershell
# 1. Create and activate a virtual environment (if not already active)
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Install the package and dependencies
pip install -e .
```

*(Alternatively, if running from the repository root with an existing `.venv`, set `$env:PYTHONPATH = "python\Fantasy Squad\src"`.)*

---

## How to Launch the App

### Option A: One-Command Weekly Pipeline + Launch (Recommended)
Run this from `python/Fantasy Squad` (replace `YOUR_TEAM_ID` with your numeric FPL entry ID):

```powershell
# 1. Ingest data, build Silver & Gold layers, train the ML model, and print recommendations
python -m fpl_optimizer.cli run-weekly --team-id YOUR_TEAM_ID --free-transfers 1

# 2. Launch the web dashboard (automatically opens http://127.0.0.1:5050 in your browser)
python -m fpl_optimizer.cli serve
```

### Option B: Step-by-Step First-Time Setup
If you are setting up the databases and models from scratch:

```powershell
# 1. Fetch live FPL bootstrap, fixtures, and your manager squad/chips
python -m fpl_optimizer.cli ingest --team-id YOUR_TEAM_ID

# 2. (Optional, recommended for ML training) Fetch multi-season historical data & odds
python -m fpl_optimizer.cli ingest-history --seasons 2024-25 2025-26
python -m fpl_optimizer.cli ingest-odds --seasons 2024-25 2025-26

# 3. Build Silver SQLite warehouse and Gold feature store
python -m fpl_optimizer.cli build-silver
python -m fpl_optimizer.cli build-gold

# 4. Train the ML ensemble bundle
python -m fpl_optimizer.cli train

# 5. Launch the web dashboard
python -m fpl_optimizer.cli serve
```

> **Already have `data/` and `models/` built?**
> You can launch the dashboard immediately with:
> ```powershell
> python -m fpl_optimizer.cli serve
> ```
> Use `--port 8080` to change the port, or `--no-browser` to start the server without auto-opening a tab.

---

## Using the Dashboard
1. Open **`http://127.0.0.1:5050`** in your browser.
2. Enter your **FPL Team ID** and click **Fetch Data** (or click **Build Optimal Wildcard / Fresh XI** to explore without a Team ID).
   - *Where to find your Team ID*: On the official FPL website under **Points** or **Pick Team**, check the URL: `https://fantasy.premierleague.com/entry/YOUR_ID/event/...`
3. Adjust **Model** (`Hybrid ML` vs `Baseline Heuristic`), **Horizon** (`1`, `3`, or `5` GWs), **Free Transfers** (`1`–`5`), **Risk Profile**, **Chip**, or **Strategy**, and the dashboard recalculates automatically.

### Weekly Refresh (New Gameweek)
When a new gameweek finishes, keep your 10 historical seasons intact and refresh only the current season:
```powershell
python -m fpl_optimizer.cli ingest --team-id YOUR_TEAM_ID
python -m fpl_optimizer.cli ingest-history --min-minutes 1
python -m fpl_optimizer.cli build-silver
python -m fpl_optimizer.cli build-gold --current-only
python -m fpl_optimizer.cli serve
```
*(Or run `python -m fpl_optimizer.cli run-weekly --team-id YOUR_TEAM_ID --skip-train` in one command. Re-run `train` only every ~4–5 GWs or when adding new features.)*

*(The web app also checks the current GW and fetches your latest live squad from the FPL API automatically if your local Silver cache is from an earlier gameweek.)*

---

## Deploying on Render
The repository root `render.yaml` and `wsgi.py` deploy **FPL Squad Studio** on Render without committing large `data/` or `models/` binaries to Git:
- During `buildCommand`, Render downloads `gold.db` (current season) and `fpl_xgb_bundle.joblib` from the `fpl-ml-assets` GitHub Release, then ingests live `2026-27` fixtures/player histories/odds and builds `fpl.db`.
- Locally running `build-gold`, `train`, or `run-weekly` automatically syncs `dist/fpl-ml-assets/` when that folder exists, ready to upload to the `fpl-ml-assets` GitHub Release.

---

## Additional CLI Commands

```powershell
# Print transfer & Starting XI recommendations in the terminal
python -m fpl_optimizer.cli optimize --model ml --free-transfers 1

# Run walk-forward temporal backtest on a season
python -m fpl_optimizer.cli backtest --season 2025-26 --model ml

# Simulate a full season with the MILP portfolio optimizer
python -m fpl_optimizer.cli simulate-season --season 2025-26

# Hyperparameter tuning
python -m fpl_optimizer.cli tune --season 2025-26
```

## Running Tests

```powershell
python -m pytest tests -v
```
