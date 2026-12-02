# FPL Squad Studio — Session Handoff

## 1. The Goal
- Diagnose why GW13 transfer changes (`Belloumi` -> `Tavernier`) were not reflected in the dashboard (`fpl.db` stale cache vs. live GW13 picks).
- Fix position-mismatched transfer display (`Gabriel` [DEF] -> `Alysson` [MID]) so every recommended swap is strictly same-position.
- Modernize the Flask/Plotly dashboard UX/UI in `web/app.py`.
- Audit and fix bugs, defects, redundant code, vulnerabilities, and performance bottlenecks across `src/fpl_optimizer`, and verify with `pytest`.

## 2. Where Things Stand
- **Complete and verified.**
- `python/Fantasy Squad/data/silver/fpl.db` is updated to **GW13** for team `1484231` (`XCalibur`, £2.6m bank, £102.9m squad value, `Tavernier` (`68`) in `manager_picks`).
- Full test suite (`pytest` on `python/Fantasy Squad/tests`): **23 passed, 0 warnings** in 18.44s.

## 3. The Files Involved
- `python/Fantasy Squad/src/fpl_optimizer/web/app.py`
- `python/Fantasy Squad/src/fpl_optimizer/cli.py`
- `python/Fantasy Squad/src/fpl_optimizer/optimizer/milp_solver.py`
- `python/Fantasy Squad/src/fpl_optimizer/optimizer/chips.py`
- `python/Fantasy Squad/src/fpl_optimizer/modeling/ml_model.py`
- `python/Fantasy Squad/src/fpl_optimizer/modeling/backtest.py`
- `python/Fantasy Squad/src/fpl_optimizer/modeling/baseline.py`
- `python/Fantasy Squad/src/fpl_optimizer/warehouse/build_silver.py`
- `python/Fantasy Squad/src/fpl_optimizer/ingestion/odds.py`
- `python/Fantasy Squad/data/silver/fpl.db`

## 4. What Changed
- **Live GW Squad Refresh (`web/app.py`)**: Separated `live_picks_gw` (`current_gw_num`) from `cached_gw` (`manager_state.gameweek`). When `requested_team_id == cached_team_id` and `cached_gw != live_picks_gw`, the app fetches live picks from the FPL API and falls back to SQLite only on API error.
- **Position-Matched Transfer Pairing (`web/app.py`, `cli.py`)**: Grouped `transfers_out` and `transfers_in` by position (`GKP`, `DEF`, `MID`, `FWD`) before pairing and sorting by horizon xPts gain; added position tags (`Sell (OUT) • POS` / `Buy (IN) • POS`) to transfer cards.
- **Modern UX/UI Redesign (`web/app.py`)**: Upgraded to `Plus Jakarta Sans` + `JetBrains Mono` (`tabular-nums`), obsidian/glassmorphic styling, two-tier header + control dock, segmented pill tabs, mowed-grass Tactical Pitch 2.0 with center circle, and gradient transfer cards.
- **Bug Fixes & Caching (`web/app.py`)**: Fixed landing-page model dropdown default (`use_ml_default`), added `_safe_int()` query-param clamping, removed unused `joblib` and `TwoStageXGBBundle` imports, replaced `owned_df.iterrows()` with `to_dict(orient="records")`, and added `_get_projections()` mtime-keyed cache.
- **Optimizer & ML Performance (`optimizer/milp_solver.py`, `optimizer/chips.py`, `modeling/ml_model.py`)**:
  - Replaced ~2,060 dense `np.zeros` constraint rows and `np.vstack` in `solve_fpl_squad()` with a vectorized `scipy.sparse.csc_matrix` builder and removed duplicate `cap_mult`.
  - Pushed `WHERE season = ? AND gameweek < ?` into SQLite for `gold_player_features`, added `@lru_cache` `_load_bundle_cached()`, and replaced `df.iterrows()` in `project_ml_xpts()` with `df.to_dict(orient="records")`.
  - Replaced `gw_fx.iterrows()` and full-DataFrame sorting in `analyze_chip_timing()`, and added an empty-table guard.
- **Backtest, Baseline, Silver & Odds (`modeling/backtest.py`, `modeling/baseline.py`, `warehouse/build_silver.py`, `ingestion/odds.py`)**:
  - Added `_safe_spearman()` (eliminating `ConstantInputWarning`) and an empty-evaluation guard in `walk_forward_backtest()`.
  - Replaced `.iterrows()` loops in `baseline.py`, `build_silver.py`, and `odds.py`.

## 5. What Failed and Why
- **FAILED**: `python -m ruff check "python/Fantasy Squad/src" "python/Fantasy Squad/tests"` — `No module named ruff` in `.venv`.
- **FAILED**: `rg -n "transfers_out|transfers_in" ...` — `rg` (ripgrep) is not installed/recognized in PowerShell on this machine (worked around with `Select-String`).
- **FAILED**: `edit_file` first attempt on `modeling/backtest.py` — target `def run_walk_forward_backtest(` did not match actual function name `def walk_forward_backtest(`.
- **FAILED**: Earlier `ingest-understat` run by user — `JSONDecodeError` on `https://understat.com/getLeagueData/EPL/2024` due to Understat returning a non-JSON/anti-bot response.

## 6. The Next Step
From `python/Fantasy Squad` with `.venv` activated, rebuild Gold features and models with the GW13 Silver data, then start the dashboard:
```powershell
python -m fpl_optimizer.cli build-gold
python -m fpl_optimizer.cli train
python -m fpl_optimizer.cli serve
```
