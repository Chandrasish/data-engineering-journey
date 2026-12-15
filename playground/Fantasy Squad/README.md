# FPL Squad Studio — AI Assistant & Team Optimizer

**FPL Squad Studio** is a web app that helps you manage your Fantasy Premier League (FPL) team. It downloads live FPL data, predicts how many points each player is likely to score, and finds the best **transfers, Starting XI, Captain, Bench order, and Chips** for your budget — all inside an interactive dashboard in your browser.

---

## Before You Start

- **Python 3.13+** installed on your computer.
- **Your FPL Team ID** (a number like `1484231`):
  1. Go to the official FPL website and log in.
  2. Click **Points** or **Pick Team**.
  3. Look at the website address bar: `https://fantasy.premierleague.com/entry/YOUR_ID/event/...` — that number is your Team ID.

---

## Step 1: One-Time Setup

Open a terminal in the repository root (`data-engineering-journey`) and run these commands once:

```powershell
# 1. Turn on the project's Python environment
.\.venv\Scripts\Activate.ps1

# 2. Go into the Fantasy Squad folder
cd "playground\Fantasy Squad"

# 3. Install this app into the Python environment (only needed once)
pip install -e .
```

> **Note:** After running `pip install -e .` once, you won't need to repeat it unless you create a brand-new `.venv`.

---

## Step 2: Launch the App

### If you already have `data/` and `models/` ready
You can open the dashboard right away:

```powershell
python -m fpl_optimizer.cli serve
```

Your browser will open **`http://127.0.0.1:5050`** automatically. *(Add `--port 8080` to use a different port, or `--no-browser` if you don't want a tab to open automatically.)*

### Weekly Update (Recommended)
Run this from `playground\Fantasy Squad` whenever you want fresh prices, injuries, fixtures, and recommendations (replace `YOUR_TEAM_ID` with your number):

```powershell
# 1. Download latest FPL data, update stats, retrain the AI model, and print top moves
python -m fpl_optimizer.cli run-weekly --team-id YOUR_TEAM_ID --free-transfers 1

# 2. Open the web dashboard in your browser
python -m fpl_optimizer.cli serve
```

### First-Time Data Build (Only if `data/` and `models/` are empty)
If you are starting completely from scratch with no saved data or model yet, run these in order:

```powershell
# 1. Download current FPL players, fixtures, and your squad
python -m fpl_optimizer.cli ingest --team-id YOUR_TEAM_ID

# 2. Download historical seasons & betting odds (helps the AI learn)
python -m fpl_optimizer.cli ingest-history --seasons 2024-25 2025-26
python -m fpl_optimizer.cli ingest-odds --seasons 2024-25 2025-26

# 3. Clean the data and calculate player form stats
python -m fpl_optimizer.cli build-silver
python -m fpl_optimizer.cli build-gold

# 4. Train the AI points predictor
python -m fpl_optimizer.cli train

# 5. Open the web dashboard
python -m fpl_optimizer.cli serve
```

---

## Using the Dashboard

1. Open **`http://127.0.0.1:5050`** in your browser.
2. Type your **FPL Team ID** and click **Fetch Data** (or click **Build Optimal Wildcard / Fresh XI** to see the best possible team from scratch).
3. Use the controls at the top to test different scenarios — the dashboard updates automatically:
   - **Model**: Compare the AI predictor (**Hybrid ML**) vs. a simpler **Baseline Heuristic**.
   - **Horizon**: Plan for just the next **1 GW**, **3 GWs**, or **5 GWs**.
   - **Free Transfers**: Set how many free transfers you have (`1`–`5`).
   - **Risk Profile**: Choose **Balanced**, **Safe** (popular picks), or **Differential** (low-ownership picks).
   - **Chip**: Preview using Bench Boost, Triple Captain, Free Hit, or Wildcard.

### What's Inside Each Tab
- **KPIs & Squad Rating %**: Your expected points, how close your team is to the AI's ideal squad (**Squad Rating %**), best Captain/Vice-Captain, and remaining bank/hits.
- **Pitch & Transfers**: Visual pitch with all 20 club kits, next 3 fixture difficulty badges, injury flags, `SELL -> BUY` transfer suggestions, custom lineup/captain overrides, and a What-If transfer simulator.
- **Player Explorer & Value**: Charts comparing player price vs. expected points, an **Affordable only** filter, and a searchable player table.
- **Chip Timing Planner**: Looks 6 gameweeks ahead to suggest the best week to play your remaining chips.

---

## Refreshing After a Gameweek Finishes

When a new gameweek ends, you can refresh only the current season (much faster than re-downloading everything):

```powershell
python -m fpl_optimizer.cli run-weekly --team-id YOUR_TEAM_ID --skip-train
python -m fpl_optimizer.cli serve
```

*(Tip: You only need to re-train the AI model without `--skip-train` every 4–5 gameweeks.)*  
*(The web app also automatically checks the live FPL API and updates your squad if your saved data is from an older gameweek.)*

---

## How It Works (Behind the Scenes)

The app processes data in stages (often called a **Medallion** pipeline):
1. **Bronze (`data/bronze/`)**: Raw data downloaded straight from the FPL API, historical FPL archives (Vaastav), and bookmaker odds.
2. **Silver (`data/silver/fpl.db`)**: Cleaned and organized into a local SQLite database (teams, players, fixtures, gameweek stats, and your squad/selling prices).
3. **Gold (`data/gold/gold.db`)**: Player form features (rolling averages, xG/xA, opponent strength, and odds) built without peeking at future matches.
4. **AI Points Predictor (`models/fpl_xgb_bundle.joblib`)**: Position-specific ensemble (XGBoost + HistGradientBoosting + Dixon-Coles clean-sheet math) trained to estimate expected points (`xPts`).
5. **Squad Optimizer (`scipy.optimize.milp`)**: A mathematical solver that picks the highest-scoring legal 15-man squad (respecting budget, max 3 players per club, and formation rules).

---

## Deploying on Render

The repository root `render.yaml` and `wsgi.py` deploy **FPL Squad Studio** on Render without storing large `data/` or `models/` files in Git:
- During `buildCommand`, Render downloads `gold.db` and `fpl_xgb_bundle.joblib` from the `fpl-ml-assets` GitHub Release, then fetches live `2026-27` fixtures/histories/odds and builds `fpl.db`.
- Locally running `build-gold`, `train`, or `run-weekly` automatically syncs `dist/fpl-ml-assets/` when that folder exists, ready to upload to the GitHub Release.

---

## Advanced Commands & Tests

```powershell
# Print transfer & Starting XI recommendations directly in the terminal
python -m fpl_optimizer.cli optimize --model ml --free-transfers 1

# Run walk-forward temporal backtest on a past season
python -m fpl_optimizer.cli backtest --season 2025-26 --model ml
python -m fpl_optimizer.cli simulate-season --season 2025-26

# Tune AI model settings
python -m fpl_optimizer.cli tune --season 2025-26

# Run automated tests
python -m pytest tests -v
```
