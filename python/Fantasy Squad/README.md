# FPL Squad Optimizer & ML Engine

End-to-end Fantasy Premier League (FPL) data engineering, machine learning forecasting, and Mixed-Integer Linear Programming (MILP) squad optimization pipeline.

## Architecture (Medallion + ML + MILP)
1. **Bronze (`data/bronze/`)**: Immutable timestamped JSON snapshots from the official FPL API and multi-season historical CSVs from Vaastav's FPL archive.
2. **Silver (`data/silver/fpl.db`)**: Normalized SQLite warehouse (`teams`, `players`, `fixtures`, `player_gw_stats`, `manager_picks`, `manager_state`) with official FPL selling-price math.
3. **Gold (`data/gold/gold.db`)**: Strictly causal (`.shift(1)`) rolling player form, xG/xA overperformance, and opponent strength features (`168,873+` rows across 7 seasons).
4. **ML Engine (`models/fpl_xgb_bundle.joblib`)**: Two-Stage XGBoost hurdle model ($P(\text{plays} > 0) \times \mathbb{E}[\text{points} \mid \text{plays} > 0]$), validated with walk-forward temporal backtesting.
5. **MILP Optimizer (`scipy.optimize.milp`)**: Solves exact 15-man squad, Starting XI, Captain/VC, Bench order, and transfer/hit decisions under all FPL rules.
6. **Web Dashboard (`Flask + Plotly`)**: Interactive UI for weekly recommendations and value-vs-xPts exploration.

## Quickstart (from repo root with `.venv` active)

```powershell
$env:PYTHONPATH = "python\Fantasy Squad\src"

# 1. Weekly one-command pipeline (ingest -> history -> silver -> gold -> train -> optimize)
python -m fpl_optimizer.cli run-weekly --team-id YOUR_TEAM_ID --free-transfers 1

# 2. Launch the interactive web dashboard
python -m fpl_optimizer.cli serve --port 5050
```

## Individual CLI Commands

```powershell
python -m fpl_optimizer.cli ingest --team-id YOUR_TEAM_ID
python -m fpl_optimizer.cli ingest-history --seasons 2024-25 2025-26
python -m fpl_optimizer.cli build-silver
python -m fpl_optimizer.cli build-gold
python -m fpl_optimizer.cli train
python -m fpl_optimizer.cli backtest --season 2025-26 --model ml
python -m fpl_optimizer.cli optimize --model ml --free-transfers 1
python -m fpl_optimizer.cli serve --port 5050
```

## Running Tests

```powershell
python -m pytest "python\Fantasy Squad\tests" -v
```
