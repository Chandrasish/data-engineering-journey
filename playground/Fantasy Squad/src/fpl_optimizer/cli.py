"""Command-line interface for the FPL Optimizer pipeline."""

from __future__ import annotations

import argparse
import json
import logging
import sqlite3
import sys
import threading
import webbrowser
from contextlib import closing
from pathlib import Path

import pandas as pd

from fpl_optimizer.config import (
    BRONZE_DIR,
    DEFAULT_BUDGET_TENTHS,
    GOLD_DIR,
    MODELS_DIR,
    POSITION_MAP,
    REPO_ROOT,
    SILVER_DIR,
    get_settings,
)
from fpl_optimizer.features.build_gold import build_gold_features, export_current_season_gold
from fpl_optimizer.ingestion.bronze import find_latest_snapshot, ingest_fpl_snapshot
from fpl_optimizer.ingestion.fpl_api import FPLClient
from fpl_optimizer.ingestion.historical import (
    ingest_current_player_histories,
    ingest_vaastav_season,
)
from fpl_optimizer.ingestion.odds import (
    ingest_football_data_odds,
    ingest_live_epl_odds,
)
from fpl_optimizer.ingestion.understat import ingest_understat_season
from fpl_optimizer.modeling.backtest import (
    baseline_heuristic_predict,
    simulate_season_fpl_points,
    walk_forward_backtest,
)
from fpl_optimizer.modeling.baseline import project_baseline_xpts
from fpl_optimizer.modeling.component_model import make_walk_forward_component_predictor
from fpl_optimizer.modeling.ml_model import (
    make_walk_forward_xgb_predictor,
    project_ml_xpts,
    train_and_save_model,
)
from fpl_optimizer.modeling.tuning import tune_position_hyperparameters
from fpl_optimizer.optimizer.milp_solver import solve_fpl_squad
from fpl_optimizer.warehouse.build_silver import build_silver_warehouse
from fpl_optimizer.web.app import create_app

logger = logging.getLogger(__name__)


def _configure_logging(verbose: bool) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%H:%M:%S",
    )


def _cmd_ingest(args: argparse.Namespace) -> int:
    settings = get_settings()
    team_id = args.team_id if args.team_id is not None else settings.fpl_team_id

    with FPLClient(
        timeout_sec=settings.request_timeout_sec,
        max_retries=settings.max_retries,
        request_delay_sec=settings.request_delay_sec,
    ) as client:
        snapshot_dir = ingest_fpl_snapshot(client, bronze_root=BRONZE_DIR, team_id=team_id)

    print(f"Snapshot saved: {snapshot_dir}")
    return 0


def _cmd_summary(_args: argparse.Namespace) -> int:
    snapshot_dir: Path | None = find_latest_snapshot(BRONZE_DIR)
    if snapshot_dir is None:
        print("No Bronze snapshots found yet. Run `ingest` first.", file=sys.stderr)
        return 1

    manifest = json.loads((snapshot_dir / "manifest.json").read_text(encoding="utf-8"))
    bootstrap = json.loads((snapshot_dir / "bootstrap_static.json").read_text(encoding="utf-8"))

    teams = {t["id"]: t["short_name"] for t in bootstrap.get("teams", [])}
    players = sorted(
        bootstrap.get("elements", []),
        key=lambda p: p.get("total_points", 0),
        reverse=True,
    )

    print(f"Latest snapshot : {snapshot_dir}")
    print(f"Fetched at (UTC): {manifest.get('fetched_at_utc')}")
    print(f"Current / Next  : GW {manifest.get('current_gw')} -> GW {manifest.get('next_gw')}")
    print(f"Counts          : {manifest.get('num_players')} players, {manifest.get('num_fixtures')} fixtures")
    print("\nTop 10 players by season total_points:")
    print(f"{'Player':<20} {'Team':<5} {'Pos':<4} {'Price':>6} {'Pts':>5} {'Form':>6}")
    print("-" * 52)
    for p in players[:10]:
        pos = POSITION_MAP.get(p["element_type"], "?")
        team = teams.get(p["team"], "?")
        price = p["now_cost"] / 10.0
        print(
            f"{p['web_name']:<20} {team:<5} {pos:<4} "
            f"£{price:>4.1f}m {p['total_points']:>5} {p['form']:>6}"
        )
    return 0


def _cmd_ingest_history(args: argparse.Namespace) -> int:
    settings = get_settings()
    if not args.skip_current:
        with FPLClient(
            timeout_sec=settings.request_timeout_sec,
            max_retries=settings.max_retries,
            request_delay_sec=settings.request_delay_sec,
        ) as client:
            history_dir = ingest_current_player_histories(
                client,
                bronze_root=BRONZE_DIR,
                min_minutes=args.min_minutes,
                limit=args.limit,
            )
        print(f"Current-season player histories saved to: {history_dir}")

    for season in args.seasons or []:
        season_dir = ingest_vaastav_season(season, bronze_root=BRONZE_DIR)
        print(f"Vaastav season {season} saved to: {season_dir}")
    return 0


def _cmd_ingest_odds(args: argparse.Namespace) -> int:
    seasons = args.seasons or [
        "2016-17", "2017-18", "2018-19", "2019-20",
        "2020-21", "2021-22", "2022-23", "2023-24",
        "2024-25", "2025-26", "2026-27",
    ]
    odds_dir = ingest_football_data_odds(seasons, bronze_root=BRONZE_DIR)
    print(f"Historical bookmaker odds saved to: {odds_dir}")

    settings = get_settings()
    if settings.odds_api_key:
        live_path = ingest_live_epl_odds(settings.odds_api_key, bronze_root=BRONZE_DIR)
        print(f"Live upcoming EPL odds saved to: {live_path}")
    else:
        print("ODDS_API_KEY not set; skipping live Odds API fetch (using team-strength fallback).")
    return 0


def _cmd_ingest_understat(args: argparse.Namespace) -> int:
    seasons = args.seasons or ["2024-25", "2025-26", "2026-27"]
    for season in seasons:
        try:
            out_path = ingest_understat_season(season, bronze_root=BRONZE_DIR)
            print(f"Understat {season} saved to: {out_path}")
        except Exception as exc:
            print(
                f"Skipping Understat {season}: {exc}\n"
                "(Note: Official FPL xG/xA is already included for 2022-23 onwards.)"
            )
            break
    return 0


def _cmd_build_silver(_args: argparse.Namespace) -> int:
    db_path = build_silver_warehouse(bronze_root=BRONZE_DIR, silver_root=SILVER_DIR)
    print(f"Silver SQLite warehouse built: {db_path}\n")

    with closing(sqlite3.connect(db_path)) as conn:
        tables = [
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
            ).fetchall()
        ]
        print(f"{'Table':<20} {'Rows':>10}")
        print("-" * 32)
        for tbl in tables:
            count = conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
            print(f"{tbl:<20} {count:>10,}")
    return 0


def _cmd_optimize(args: argparse.Namespace) -> int:
    db_path = SILVER_DIR / "fpl.db"
    if not db_path.exists():
        print("Silver warehouse not found. Run `build-silver` first.", file=sys.stderr)
        return 1

    horizon = getattr(args, "horizon", 3)
    if args.model == "ml":
        target_gw, proj_df = project_ml_xpts(
            silver_db=db_path,
            gold_db=GOLD_DIR / "gold.db",
            model_path=MODELS_DIR / "fpl_xgb_bundle.joblib",
            target_gw=args.gw,
            horizon=horizon,
        )
    else:
        target_gw, proj_df = project_baseline_xpts(
            db_path=db_path, target_gw=args.gw, horizon=horizon
        )

    current_squad_ids: set[int] | None = None
    selling_prices: dict[int, int] | None = None
    bank_tenths = 0
    total_budget_tenths = DEFAULT_BUDGET_TENTHS

    with closing(sqlite3.connect(db_path)) as conn:
        tables = {
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        if not args.wildcard and "manager_picks" in tables:
            picks_df = pd.read_sql("SELECT * FROM manager_picks", conn)
            if not picks_df.empty:
                current_squad_ids = set(picks_df["player_id"].astype(int).tolist())
                selling_prices = dict(
                    zip(
                        picks_df["player_id"].astype(int),
                        picks_df["selling_price_tenths"].astype(int),
                        strict=False,
                    )
                )
        if "manager_state" in tables:
            state_df = pd.read_sql("SELECT * FROM manager_state", conn)
            if not state_df.empty:
                bank_tenths = int(state_df["bank_tenths"].iloc[0])
                total_budget_tenths = int(state_df["value_tenths"].iloc[0])

    res = solve_fpl_squad(
        proj_df,
        current_squad_ids=current_squad_ids,
        selling_prices_tenths=selling_prices,
        bank_tenths=bank_tenths,
        free_transfers=args.free_transfers,
        total_budget_tenths=total_budget_tenths,
        max_transfers=args.max_transfers,
    )

    mode = "WILDCARD / FRESH" if current_squad_ids is None else "TRANSFER OPTIMIZER"
    print(f"=== FPL GW{target_gw} RECOMMENDATION ({mode}, Horizon={horizon} GWs) ===")
    print(
        f"Starting XI xPts: {res.starting_xi_xpts:.2f} | "
        f"Hits: {res.hits_taken} (-{res.hits_taken * 4} pts) | "
        f"Net xPts: {res.net_xpts:.2f} | "
        f"Bank Left: £{res.remaining_bank_tenths / 10:.1f}m\n"
    )

    if current_squad_ids is not None:
        if res.transfers_in.empty:
            print("Recommended Transfers: ROLL TRANSFER (0 transfers)\n")
        else:
            print("Recommended Transfers:")
            for pos_name in ("GKP", "DEF", "MID", "FWD"):
                pos_out = res.transfers_out[res.transfers_out["position"] == pos_name].sort_values(
                    "horizon_xpts", ascending=True
                )
                pos_in = res.transfers_in[res.transfers_in["position"] == pos_name].sort_values(
                    "horizon_xpts", ascending=False
                )
                for (_, t_out), (_, t_in) in zip(
                    pos_out.iterrows(), pos_in.iterrows(), strict=False
                ):
                    print(
                        f"  OUT: {t_out['web_name']} ({t_out['short_name']}, {t_out['position']}, "
                        f"£{t_out['now_cost_tenths']/10:.1f}m, GW{target_gw}: {t_out['xpts']:.2f}, {horizon}GW: {t_out['horizon_xpts']:.2f})"
                        f"  -->  IN: {t_in['web_name']} ({t_in['short_name']}, {t_in['position']}, "
                        f"£{t_in['now_cost_tenths']/10:.1f}m, GW{target_gw}: {t_in['xpts']:.2f}, {horizon}GW: {t_in['horizon_xpts']:.2f})"
                    )
            print()

    print("Starting XI:")
    print(f"{'Pos':<4} {'Player':<18} {'Team':<5} {'Price':>6} {'xPts':>6} {'Role'}")
    print("-" * 52)
    for _, row in res.starting_xi.iterrows():
        pid = int(row["player_id"])
        role = "(C)" if pid == res.captain_id else ("(VC)" if pid == res.vice_captain_id else "")
        print(
            f"{row['position']:<4} {row['web_name']:<18} {row['short_name']:<5} "
            f"£{row['now_cost_tenths']/10:>4.1f}m {row['xpts']:>6.2f} {role}"
        )

    print("\nBench (in auto-sub order):")
    for idx, (_, row) in enumerate(res.bench.iterrows(), start=1):
        print(
            f"  {idx}. {row['position']:<4} {row['web_name']:<18} {row['short_name']:<5} "
            f"£{row['now_cost_tenths']/10:>4.1f}m {row['xpts']:>6.2f}"
        )
    return 0


def _cmd_build_gold(args: argparse.Namespace) -> int:
    gold_db = build_gold_features(
        silver_db=SILVER_DIR / "fpl.db",
        gold_root=GOLD_DIR,
        incremental=bool(getattr(args, "current_only", False)),
    )
    with closing(sqlite3.connect(gold_db)) as conn:
        count = conn.execute("SELECT COUNT(*) FROM gold_player_features").fetchone()[0]
        seasons = [
            r[0]
            for r in conn.execute(
                "SELECT DISTINCT season FROM gold_player_features ORDER BY season"
            ).fetchall()
        ]
    print(f"Gold feature store built: {gold_db}")
    print(f"Rows: {count:,} | Seasons: {', '.join(seasons)}")
    release_dir = REPO_ROOT / "dist" / "fpl-ml-assets"
    if release_dir.exists():
        export_current_season_gold(gold_db, release_dir / "gold.db")
        print(f"Synced current-season release asset: {release_dir / 'gold.db'}")
    return 0


def _cmd_train(_args: argparse.Namespace) -> int:
    model_path, importances = train_and_save_model(
        gold_db=GOLD_DIR / "gold.db", models_root=MODELS_DIR
    )
    release_dir = REPO_ROOT / "dist" / "fpl-ml-assets"
    if release_dir.exists():
        import shutil
        shutil.copy2(model_path, release_dir / model_path.name)
    print(f"Trained Two-Stage XGBoost bundle saved to: {model_path}\n")
    print("Top 10 Features (Stage-2 Points Regressor Importance):")
    print(f"{'Feature':<24} {'Play Clf':>10} {'Pts Reg':>10}")
    print("-" * 46)
    for _, row in importances.head(10).iterrows():
        print(
            f"{row['feature']:<24} {row['play_clf_importance']:>10.4f} "
            f"{row['pts_reg_importance']:>10.4f}"
        )
    return 0


def _cmd_backtest(args: argparse.Namespace) -> int:
    gold_db = GOLD_DIR / "gold.db"
    if not gold_db.exists():
        print("Gold feature store not found. Run `build-gold` first.", file=sys.stderr)
        return 1

    with closing(sqlite3.connect(gold_db)) as conn:
        gold_df = pd.read_sql("SELECT * FROM gold_player_features", conn)

    if args.model == "ml":
        predict_fn = make_walk_forward_xgb_predictor(retrain_every_gws=5)
        label = "Two-Stage XGBoost + HGB"
    elif args.model == "components":
        predict_fn = make_walk_forward_component_predictor(retrain_every_gws=5)
        label = "Component XGBoost"
    else:
        predict_fn = baseline_heuristic_predict
        label = "Baseline Heuristic"

    report = walk_forward_backtest(
        gold_df,
        season=args.season,
        predict_fn=predict_fn,
        start_gw=args.start_gw,
        end_gw=args.end_gw,
    )
    print(
        f"=== WALK-FORWARD BACKTEST: {report.season} "
        f"(GW {report.start_gw}..{report.end_gw}) [{label}] ==="
    )
    print(f"Total predictions : {report.total_predictions:,}")
    print(f"Overall RMSE      : {report.overall_rmse:.4f}")
    print(f"Overall MAE       : {report.overall_mae:.4f}")
    print(f"Overall Spearman  : {report.overall_spearman:.4f}")
    return 0


def _cmd_simulate(args: argparse.Namespace) -> int:
    gold_db = GOLD_DIR / "gold.db"
    if not gold_db.exists():
        print("Gold feature store not found. Run `build-gold` first.", file=sys.stderr)
        return 1

    with closing(sqlite3.connect(gold_db)) as conn:
        gold_df = pd.read_sql("SELECT * FROM gold_player_features", conn)

    if args.model == "ml":
        predict_fn = make_walk_forward_xgb_predictor(retrain_every_gws=5)
        label = "Two-Stage XGBoost + HGB"
    elif args.model == "components":
        predict_fn = make_walk_forward_component_predictor(retrain_every_gws=5)
        label = "Component XGBoost"
    else:
        predict_fn = baseline_heuristic_predict
        label = "Baseline Heuristic"

    sim = simulate_season_fpl_points(
        gold_df,
        season=args.season,
        predict_fn=predict_fn,
        start_gw=args.start_gw,
        end_gw=args.end_gw,
    )
    print(f"=== FULL-SEASON MILP SIMULATION: {sim.season} (GW {sim.start_gw}..{sim.end_gw}) [{label}] ===")
    print(f"Total FPL Points  : {sim.total_points:,}")
    print(f"Avg Points / GW   : {sim.avg_gw_points:.2f}")
    print(f"Total Hits Taken  : {sim.total_hits} (-{sim.total_hits * 4} pts)")
    return 0


def _cmd_tune(args: argparse.Namespace) -> int:
    gold_db = GOLD_DIR / "gold.db"
    if not gold_db.exists():
        print("Gold feature store not found. Run `build-gold` first.", file=sys.stderr)
        return 1
    with closing(sqlite3.connect(gold_db)) as conn:
        gold_df = pd.read_sql("SELECT * FROM gold_player_features", conn)
    best = tune_position_hyperparameters(gold_df, val_season=args.season, models_root=MODELS_DIR)
    print(f"Saved tuned hyperparameters to {MODELS_DIR / 'tuned_params.json'}:")
    for pos, cfg in best.items():
        print(f"  {pos}: {cfg}")
    return 0


def _cmd_run_weekly(args: argparse.Namespace) -> int:
    """Run the full weekly pipeline: ingest -> history -> silver -> gold -> train -> optimize."""
    settings = get_settings()
    team_id = args.team_id if args.team_id is not None else settings.fpl_team_id

    with FPLClient(
        timeout_sec=settings.request_timeout_sec,
        max_retries=settings.max_retries,
        request_delay_sec=settings.request_delay_sec,
    ) as client:
        ingest_fpl_snapshot(client, bronze_root=BRONZE_DIR, team_id=team_id)
        ingest_current_player_histories(client, bronze_root=BRONZE_DIR, min_minutes=1)

    if settings.odds_api_key:
        ingest_live_epl_odds(settings.odds_api_key, bronze_root=BRONZE_DIR)

    build_silver_warehouse(bronze_root=BRONZE_DIR, silver_root=SILVER_DIR)
    gold_db = build_gold_features(silver_db=SILVER_DIR / "fpl.db", gold_root=GOLD_DIR, incremental=True)
    release_dir = REPO_ROOT / "dist" / "fpl-ml-assets"
    if release_dir.exists():
        export_current_season_gold(gold_db, release_dir / "gold.db")

    if not args.skip_train:
        model_path, _ = train_and_save_model(gold_db=GOLD_DIR / "gold.db", models_root=MODELS_DIR)
        if release_dir.exists():
            import shutil
            shutil.copy2(model_path, release_dir / model_path.name)

    opt_args = argparse.Namespace(
        gw=args.gw,
        free_transfers=args.free_transfers,
        max_transfers=args.max_transfers,
        wildcard=args.wildcard,
        horizon=args.horizon,
        model="ml",
    )
    return _cmd_optimize(opt_args)


def _cmd_serve(args: argparse.Namespace) -> int:
    app = create_app(
        silver_db=SILVER_DIR / "fpl.db",
        gold_db=GOLD_DIR / "gold.db",
        model_path=MODELS_DIR / "fpl_xgb_bundle.joblib",
    )
    url = f"http://127.0.0.1:{args.port}"
    print(f"Starting FPL Squad Studio at {url}")
    if not args.no_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    app.run(host="127.0.0.1", port=args.port, debug=False)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fpl-optimizer",
        description="Fantasy Premier League data pipeline and squad optimizer.",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="Enable debug logging.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    ingest_parser = subparsers.add_parser("ingest", help="Fetch raw FPL API data to Bronze layer.")
    ingest_parser.add_argument(
        "--team-id",
        type=int,
        default=None,
        help="Optional FPL manager entry ID (defaults to FPL_TEAM_ID env var).",
    )
    ingest_parser.set_defaults(func=_cmd_ingest)

    summary_parser = subparsers.add_parser(
        "summary", help="Inspect the latest Bronze snapshot."
    )
    summary_parser.set_defaults(func=_cmd_summary)

    history_parser = subparsers.add_parser(
        "ingest-history",
        help="Fetch current-season player GW histories and/or Vaastav historical seasons.",
    )
    history_parser.add_argument(
        "--min-minutes",
        type=int,
        default=1,
        help="Only fetch current-season element-summary for players with >= N minutes.",
    )
    history_parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Optional cap on number of players to fetch (useful for quick testing).",
    )
    history_parser.add_argument(
        "--skip-current",
        action="store_true",
        help="Skip fetching current-season element-summary files.",
    )
    history_parser.add_argument(
        "--seasons",
        nargs="*",
        default=[],
        help="Historical seasons to download from Vaastav (e.g. 2023-24 2024-25).",
    )
    history_parser.set_defaults(func=_cmd_ingest_history)

    odds_parser = subparsers.add_parser(
        "ingest-odds",
        help="Fetch Football-Data.co.uk Premier League match odds.",
    )
    odds_parser.add_argument(
        "--seasons",
        nargs="*",
        default=[],
        help="Optional list of seasons (defaults to 2016-17..2026-27).",
    )
    odds_parser.set_defaults(func=_cmd_ingest_odds)

    us_parser = subparsers.add_parser(
        "ingest-understat",
        help="Fetch Understat EPL player npxG, shots, and key passes.",
    )
    us_parser.add_argument(
        "--seasons",
        nargs="*",
        default=[],
        help="Seasons to fetch (defaults to 2024-25 2025-26 2026-27).",
    )
    us_parser.set_defaults(func=_cmd_ingest_understat)

    silver_parser = subparsers.add_parser(
        "build-silver",
        help="Normalize Bronze data into the Silver SQLite warehouse (data/silver/fpl.db).",
    )
    silver_parser.set_defaults(func=_cmd_build_silver)

    opt_parser = subparsers.add_parser(
        "optimize",
        help="Run baseline xPts projection + MILP optimizer for upcoming GW.",
    )
    opt_parser.add_argument("--gw", type=int, default=None, help="Target gameweek.")
    opt_parser.add_argument(
        "--free-transfers",
        type=int,
        default=1,
        help="Available free transfers (1-5).",
    )
    opt_parser.add_argument(
        "--max-transfers",
        type=int,
        default=None,
        help="Optional cap on total transfers.",
    )
    opt_parser.add_argument(
        "--wildcard",
        action="store_true",
        help="Ignore current squad and optimize a fresh 15-man squad.",
    )
    opt_parser.add_argument(
        "--model",
        choices=["baseline", "ml"],
        default="ml",
        help="Projection model to use (default: ml).",
    )
    opt_parser.add_argument(
        "--horizon",
        type=int,
        default=3,
        help="Number of upcoming gameweeks to consider for transfers (default: 3).",
    )
    opt_parser.set_defaults(func=_cmd_optimize)

    gold_parser = subparsers.add_parser(
        "build-gold",
        help="Build leak-free Gold feature store (data/gold/gold.db).",
    )
    gold_parser.add_argument(
        "--current-only",
        action="store_true",
        help="Keep static historical seasons in gold.db and recompute only the current season.",
    )
    gold_parser.set_defaults(func=_cmd_build_gold)

    train_parser = subparsers.add_parser(
        "train",
        help="Train Two-Stage XGBoost model on Gold features and save artifact.",
    )
    train_parser.set_defaults(func=_cmd_train)

    bt_parser = subparsers.add_parser(
        "backtest",
        help="Run walk-forward temporal backtest on a season.",
    )
    bt_parser.add_argument("--season", required=True, help="Season label (e.g. 2025-26).")
    bt_parser.add_argument("--start-gw", type=int, default=6, help="First GW to evaluate.")
    bt_parser.add_argument("--end-gw", type=int, default=38, help="Last GW to evaluate.")
    bt_parser.add_argument(
        "--model",
        choices=["baseline", "ml", "components"],
        default="ml",
        help="Model to evaluate (baseline, ml, or components).",
    )
    bt_parser.set_defaults(func=_cmd_backtest)

    sim_parser = subparsers.add_parser(
        "simulate",
        help="Simulate a full season of weekly MILP transfers & captaincy.",
    )
    sim_parser.add_argument("--season", required=True, help="Season label (e.g. 2025-26).")
    sim_parser.add_argument("--start-gw", type=int, default=6, help="First GW to simulate.")
    sim_parser.add_argument("--end-gw", type=int, default=38, help="Last GW to simulate.")
    sim_parser.add_argument(
        "--model",
        choices=["baseline", "ml", "components"],
        default="components",
        help="Model to simulate (baseline, ml, or components).",
    )
    sim_parser.set_defaults(func=_cmd_simulate)

    tune_parser = subparsers.add_parser(
        "tune",
        help="Tune position-specific XGBoost hyperparameters on a validation season.",
    )
    tune_parser.add_argument("--season", default="2025-26", help="Validation season (default: 2025-26).")
    tune_parser.set_defaults(func=_cmd_tune)

    weekly_parser = subparsers.add_parser(
        "run-weekly",
        help="Run the full weekly pipeline: ingest -> history -> silver -> gold -> train -> optimize.",
    )
    weekly_parser.add_argument("--team-id", type=int, default=None, help="FPL manager ID.")
    weekly_parser.add_argument("--gw", type=int, default=None, help="Target gameweek.")
    weekly_parser.add_argument("--free-transfers", type=int, default=1, help="Free transfers (1-5).")
    weekly_parser.add_argument("--max-transfers", type=int, default=None, help="Max transfers cap.")
    weekly_parser.add_argument("--wildcard", action="store_true", help="Optimize fresh 15-man squad.")
    weekly_parser.add_argument("--horizon", type=int, default=3, help="Upcoming GW horizon (default: 3).")
    weekly_parser.add_argument("--skip-train", action="store_true", help="Reuse existing trained model.")
    weekly_parser.set_defaults(func=_cmd_run_weekly)

    serve_parser = subparsers.add_parser(
        "serve",
        help="Launch the interactive Flask + Plotly web dashboard.",
    )
    serve_parser.add_argument("--port", type=int, default=5050, help="Port to listen on (default: 5050).")
    serve_parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Do not automatically open the default web browser.",
    )
    serve_parser.set_defaults(func=_cmd_serve)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    _configure_logging(args.verbose)
    try:
        return args.func(args)
    except KeyboardInterrupt:
        logger.warning("Interrupted by user.")
        return 130
    except Exception as exc:
        if args.verbose:
            logger.exception("Command failed: %s", exc)
        else:
            logger.error("Command failed: %s (re-run with -v for full traceback)", exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
