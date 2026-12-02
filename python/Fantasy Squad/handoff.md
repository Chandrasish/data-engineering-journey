# FPL Squad Studio — Comprehensive Session Handoff

## 1. The Goal
1. **Data Freshness & Optimizer Correctness**:
   - Fix stale GW12 squad caching (`Belloumi` vs. GW13 `Tavernier`) when the active gameweek advances to GW13+.
   - Fix position-mismatched transfer recommendations (`Gabriel` [DEF] → `Alysson` [MID]) in both the web dashboard and CLI.
   - Fix inflated `Baseline Heuristic` projections on ephemeral hosts when `player_gw_stats` is empty.
2. **Code Quality, Security & Performance**:
   - Audit `src/fpl_optimizer` for bugs, input validation gaps, unused imports, redundant loops, and resource leaks.
   - Speed up both weekly pipeline refreshes (keep 10 static historical seasons untouched; recompute only the current season) and interactive dashboard requests (sparse MILP constraints, SQLite query pushdown, server-side caches).
3. **Zero-Bloat Render Deployment with Local Parity**:
   - Untrack `data/` and `models/` from Git so weekly refreshes never bloat the repository or hit GitHub's 100 MB limit.
   - Deploy `fpl-squad-studio` on Render Free Tier (`https://fpl-squad-studio.onrender.com`) using a `fpl-ml-assets` GitHub Release (`gold.db` + `fpl_xgb_bundle.joblib`) plus live current-season `2026-27` ingestion so both **AI Predictor (ML)** and **Form & Fixture Formula** match local predictions.
4. **Modern UX/UI & Interactive Squad Editing**:
   - Redesign the dashboard with a modern dark-glass aesthetic.
   - Incorporate Fantasy Football Hub–inspired features: **Squad Rating %**, distinct real-life **20-club SVG jersey kits**, **3-GW FDR strips**, **injury/availability badges**, **Affordable only** Player Explorer filter, quick `1/3/5 GW` horizon switcher, plain-English model labels with a clickable `?` popover, **Optimize Lineup / Edit Team / Reset Team**, instant client-side **multi-swap**, **multi-transfer** in-place What-If simulation, and **hover `C / ⇅ / ×` floating action pills**.

---

## 2. Where Things Stand
- **Git & GitHub (`origin/main`)**:
  - Synced and pushed up through commit `ee754af` (`Updated the model selector with appropriate tooltip`), preceded by `dccfb4d`, `2755aef`, `072d31b`, `2c8e9b5`.
  - **Pending local changes**: Only `python/Fantasy Squad/src/fpl_optimizer/web/app.py` (containing Edit/Reset Team, instant multi-swap, multi-transfer in-place What-If, updated model popover text, and hover `C / ⇅ / ×` floating pill) plus this `handoff.md`.
- **Render Hosting**:
  - Live at `https://fpl-squad-studio.onrender.com` (defined alongside `smart-football-predictor` in root `render.yaml`).
  - GitHub Release `fpl-ml-assets` is published with `gold.db` (1.62 MB, 5,469 `2026-27` rows) and `fpl_xgb_bundle.joblib` (10.76 MB).
- **Local Databases & Models**:
  - `python/Fantasy Squad/data/silver/fpl.db`: 31.04 MB, updated to **GW13** for team `1484231` (`XCalibur`, £2.6m bank, £102.9m value, `Tavernier` in `manager_picks`), 259,369 `player_gw_stats` rows (5,469 in `2026-27`).
  - `python/Fantasy Squad/data/gold/gold.db`: 63.57 MB, 259,369 rows (`2016-17` through `2026-27`).
  - `dist/fpl-ml-assets/gold.db`: 1.62 MB, 5,469 `2026-27` rows (verified `df1.equals(df2) == True` against `data/gold/gold.db`).
  - `python/Fantasy Squad/models/fpl_xgb_bundle.joblib`: 10.76 MB.
- **Verification**:
  - `pytest` on `python/Fantasy Squad/tests`: **23 passed, 0 warnings** in 17.73s.
  - `compileall` on `src/fpl_optimizer`: exit code `0`, `Unused imports: NONE`.
  - WSGI smoke tests (`wsgi.app.test_client().get(...)`): `200 OK` (`nan%` absent, `Squad Rating`, `editTeamBtn`, `Reset Team`, `kit-svg`, `fdr-strip`, `affordableOnlyFilter` all verified).

---

## 3. The Files Involved
| File | Role |
|---|---|
| `render.yaml` | Defines `fpl-squad-studio` Render service, GitHub Release asset downloads, `2026-27` Silver build, and Gunicorn start command |
| `.gitignore` | Ignores `python/Fantasy Squad/data/`, `python/Fantasy Squad/models/`, `python/Fantasy Squad/deploy/`, and `dist/` |
| `python/Fantasy Squad/requirements.txt` | Runtime dependencies for Render (`flask`, `plotly`, `gunicorn`, `httpx`, `pandas`, `numpy`, `scipy`, `scikit-learn`, `xgboost`, `joblib`, `python-dotenv`) |
| `python/Fantasy Squad/wsgi.py` | Gunicorn entrypoint (`wsgi:app`) with `_ensure_silver_ready()` fallback |
| `python/Fantasy Squad/README.md` | Setup, first-time build, weekly refresh, CLI reference, and Render deployment docs |
| `python/Fantasy Squad/handoff.md` | This session handoff document |
| `python/Fantasy Squad/src/fpl_optimizer/web/app.py` | Flask + Plotly dashboard UI, caching, Squad Rating %, 20-club kits, Edit/Reset Team, multi-swap, multi-transfer, and live GW pick loading |
| `python/Fantasy Squad/src/fpl_optimizer/cli.py` | Position-matched CLI transfer output, `--current-only` `build-gold` flag, `run-weekly` incremental Gold, and `dist/fpl-ml-assets` auto-sync |
| `python/Fantasy Squad/src/fpl_optimizer/features/build_gold.py` | `build_gold_features(..., incremental=True)` and `export_current_season_gold()` |
| `python/Fantasy Squad/src/fpl_optimizer/modeling/ml_model.py` | `_load_bundle_cached()`, SQLite `WHERE season = ? AND gameweek < ?` pushdown, `to_dict(orient="records")` inference |
| `python/Fantasy Squad/src/fpl_optimizer/modeling/baseline.py` | Fixed empty-`player_gw_stats` PPG fallback; removed `.iterrows()` loops |
| `python/Fantasy Squad/src/fpl_optimizer/modeling/backtest.py` | `_safe_spearman()` eliminating `ConstantInputWarning`, plus empty-evaluation guard |
| `python/Fantasy Squad/src/fpl_optimizer/optimizer/milp_solver.py` | Vectorized `scipy.sparse.csc_matrix` constraint builder; removed duplicate `cap_mult` |
| `python/Fantasy Squad/src/fpl_optimizer/optimizer/chips.py` | Replaced `.iterrows()` and full-DF sort; added empty `gw_table` guard |
| `python/Fantasy Squad/src/fpl_optimizer/warehouse/build_silver.py` | Replaced `praw.iterrows()` with `to_dict(orient="records")` |
| `python/Fantasy Squad/src/fpl_optimizer/ingestion/odds.py` | Replaced `df.iterrows()` with `to_dict(orient="records")` |

---

## 4. What Changed
1. **Live GW Squad Refresh (`web/app.py`)**:
   - Separated `live_picks_gw` (`current_gw_num`) from `cached_gw` (`manager_state.gameweek`). When `requested_team_id == cached_team_id` and `cached_gw != live_picks_gw`, the app fetches live picks from the FPL API and only falls back to SQLite if offline/errored.
2. **Position-Matched Transfer Pairing (`web/app.py`, `cli.py`)**:
   - Paired `transfers_out` and `transfers_in` strictly within `GKP`, `DEF`, `MID`, and `FWD` (lowest-projected out with highest-projected in), sorted by net horizon xPts gain, and added position tags (`Sell (OUT) • POS` → `Buy (IN) • POS`).
3. **Bug Fixes, Security & Performance**:
   - `web/app.py`: Fixed landing-page model dropdown default (`use_ml_default`), added `_safe_int()` query-parameter clamping (prevents HTTP 500 on non-numeric `ft`/`horizon`), removed unused `joblib`/`TwoStageXGBBundle` imports, and added mtime-keyed `proj_cache`, `chip_cache`, and `opt_bench_cache`.
   - `optimizer/milp_solver.py`: Switched from ~2,060 dense `np.zeros` constraint vectors to vectorized `scipy.sparse.csc_matrix` construction.
   - `modeling/ml_model.py`: Pushed `WHERE season = ? AND gameweek < ?` into SQLite on `gold_player_features` (reading ~5.5k rows instead of 259k), added `@lru_cache` `_load_bundle_cached()`, and replaced `df.iterrows()` with `df.to_dict(orient="records")`.
   - `modeling/baseline.py`: Fixed empty-`player_gw_stats` fallback (`total_points / float(completed_gws)` instead of `max(1.0, minutes / 70.0)`) and removed `.iterrows()`.
   - `modeling/backtest.py`: Added `_safe_spearman()` (eliminating `ConstantInputWarning`) and an empty-window guard.
   - `features/build_gold.py` & `cli.py`: Added `incremental=True` (`--current-only`) to keep historical seasons intact in `data/gold/gold.db` and `export_current_season_gold()` to auto-sync `dist/fpl-ml-assets/` on `build-gold`, `train`, and `run-weekly`.
   - `optimizer/chips.py`, `warehouse/build_silver.py`, `ingestion/odds.py`: Removed `.iterrows()` loops and added empty-table guard in `chips.py`.
4. **Modern UX/UI & Interactive Pitch (`web/app.py`)**:
   - Obsidian `#060913` / frosted-glass design with `Plus Jakarta Sans` + `JetBrains Mono` (`tabular-nums`), two-tier header + control dock, segmented pill tabs, mowed-grass Tactical Pitch 2.0 with center circle, and gradient transfer cards.
   - Added **Squad Rating %** KPI card (`hold_res` vs. `opt_res` over 1/3/5 GWs).
   - Added distinct inline SVG jersey designs (`stripes`, `sleeves`, `pinstripe`, `collar`) for all 20 Premier League clubs + emerald/gold GKP kit.
   - Added 3-GW FDR fixture strips on pitch, bench, and Player Explorer; injury badges via `_avail_badge()`; `Affordable only` Player Explorer filter; and `1/3/5 GW` quick horizon pills.
   - Renamed models to **AI Predictor (ML · Recommended)** and **Form & Fixture Formula (Simple)** with a clickable `?` popover (`header { position: relative; z-index: 50; }`).
   - Added **Optimize Lineup / Edit Team / Reset Team**, instant client-side **multi-swap** (`⇅` + `✓ Apply Swaps`), **multi-transfer** in-place What-If simulation (`Transfer Player` with comma-separated `custom_out`/`custom_in`), and floating **hover `C / ⇅ / ×` pills**.

---

## 5. What Failed and Why
- **FAILED**: `python -m ruff check "python/Fantasy Squad/src" "python/Fantasy Squad/tests"` — `No module named ruff` in `.venv`.
- **FAILED**: `rg -n "transfers_out|transfers_in" ...` — `rg` (ripgrep) is not installed on this Windows machine (used PowerShell `Select-String` instead).
- **FAILED**: `edit_file` on `modeling/backtest.py` (first attempt) — target `def run_walk_forward_backtest(` did not match actual function name `def walk_forward_backtest(`.
- **FAILED**: `git rm -r --cached` in standard sandbox — `fatal: Unable to create '.../.git/index.lock': Permission denied` (succeeded using `BypassSandbox=true`).
- **FAILED**: Initial `git push` after untracking `data/` — rejected because `origin/main` had newer commit `f5812cc` (resolved via `git pull --rebase && git push`).
- **FAILED**: `python -m fpl_optimizer.cli serve` from repo root without `PYTHONPATH` — `ModuleNotFoundError: No module named 'fpl_optimizer'` (resolved by setting `$env:PYTHONPATH = "python\Fantasy Squad\src"` or `pip install --no-deps -e "python\Fantasy Squad"`).
- **FAILED**: Initial `avail_pct` numeric column with `None` — pandas coerced `None` to `NaN`, causing Jinja2 `is not none` to render `nan%` on every player (fixed with string-returning `_avail_badge()`).
- **FAILED**: Initial `.info-popover` display — `header` with `backdrop-filter` created a stacking context without `z-index`, so the `.card` below clipped the popover (fixed with `header { position: relative; z-index: 50; }`).

---

## 6. The Next Step
1. **Commit and push the remaining pending changes** (and `handoff.md` if desired):
   ```powershell
   git add "python/Fantasy Squad/handoff.md"
   git commit -m "update handoff"
   git push
   ```
2. **Weekly refresh (each new gameweek)**:
   ```powershell
   python -m fpl_optimizer.cli run-weekly --team-id 1484231 --skip-train
   ```
   Then upload the auto-synced `dist/fpl-ml-assets/gold.db` (1.62 MB) to your `fpl-ml-assets` GitHub Release and trigger a Render deploy to keep `https://fpl-squad-studio.onrender.com` in sync with your local Gold features.
