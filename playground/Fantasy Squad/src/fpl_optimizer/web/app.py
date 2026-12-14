"""Interactive Flask + Plotly dashboard for weekly FPL squad recommendations."""

from __future__ import annotations

import json
import sqlite3
import time
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd
import plotly.graph_objects as go
from flask import Flask, render_template_string, request
from werkzeug.exceptions import HTTPException

from fpl_optimizer.config import (
    DEFAULT_BUDGET_TENTHS,
    GOLD_DIR,
    MAX_PLAYERS_PER_CLUB,
    MODELS_DIR,
    SILVER_DIR,
)
from fpl_optimizer.ingestion.fpl_api import FPLClient, FPLClientError
from fpl_optimizer.modeling.baseline import infer_upcoming_gw, project_baseline_xpts
from fpl_optimizer.modeling.ml_model import project_ml_xpts
from fpl_optimizer.optimizer.chips import analyze_chip_timing, get_used_chips_in_half
from fpl_optimizer.optimizer.milp_solver import OptimizationResult, solve_fpl_squad
from fpl_optimizer.warehouse.build_silver import compute_selling_price_tenths

DASHBOARD_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>FPL Squad Studio — GW{{ target_gw }}</title>
  <link rel="icon" type="image/svg+xml" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'%3E%3Cdefs%3E%3ClinearGradient id='g' x1='0' y1='0' x2='1' y2='1'%3E%3Cstop offset='0%25' stop-color='%2300ff87'/%3E%3Cstop offset='100%25' stop-color='%2338bdf8'/%3E%3C/linearGradient%3E%3C/defs%3E%3Crect width='64' height='64' rx='16' fill='%23060913'/%3E%3Crect x='4' y='4' width='56' height='56' rx='13' fill='url(%23g)' opacity='0.18' stroke='url(%23g)' stroke-width='3'/%3E%3Ccircle cx='32' cy='24' r='9' fill='none' stroke='%2300ff87' stroke-width='3'/%3E%3Cpath d='M18 48c3-9 25-9 28 0' fill='none' stroke='%2338bdf8' stroke-width='3' stroke-linecap='round'/%3E%3Ctext x='32' y='56' font-family='system-ui,sans-serif' font-size='11' font-weight='900' text-anchor='middle' fill='%23f8fafc'%3EFPL%3C/text%3E%3C/svg%3E" />
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&family=JetBrains+Mono:wght@500;700&display=swap" rel="stylesheet" />
  <script src="https://cdn.plot.ly/plotly-2.35.2.min.js"></script>
  <style>
    :root {
      --bg: #060913;
      --surface: rgba(15, 23, 42, 0.72);
      --card: rgba(17, 25, 45, 0.78);
      --card-solid: #11192d;
      --card-hover: rgba(26, 38, 66, 0.92);
      --border: rgba(148, 163, 184, 0.14);
      --border-strong: rgba(148, 163, 184, 0.25);
      --text: #f8fafc;
      --muted: #94a3b8;
      --accent: #00ff87;
      --accent-dark: #032414;
      --accent-soft: rgba(0, 255, 135, 0.12);
      --cyan: #38bdf8;
      --purple: #a855f7;
      --danger: #fb7185;
      --gkp: #f59e0b;
      --def: #38bdf8;
      --mid: #34d399;
      --fwd: #fb7185;
      --radius-lg: 20px;
      --radius-md: 14px;
      --shadow-card: 0 12px 36px -12px rgba(0, 0, 0, 0.55), inset 0 1px 0 rgba(255, 255, 255, 0.06);
    }
    * { box-sizing: border-box; }
    html { scroll-behavior: smooth; }
    body {
      margin: 0;
      font-family: 'Plus Jakarta Sans', system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
      background-color: var(--bg);
      background-image:
        radial-gradient(ellipse 75% 50% at 85% -10%, rgba(16, 185, 129, 0.16), transparent),
        radial-gradient(ellipse 65% 45% at 10% -5%, rgba(56, 189, 248, 0.14), transparent),
        radial-gradient(circle at 50% 100%, rgba(168, 85, 247, 0.08), transparent 60%);
      color: var(--text);
      min-height: 100vh;
      padding: 24px 20px 56px;
      -webkit-font-smoothing: antialiased;
      font-variant-numeric: tabular-nums;
    }
    ::-webkit-scrollbar { width: 8px; height: 8px; }
    ::-webkit-scrollbar-track { background: rgba(15, 23, 42, 0.4); }
    ::-webkit-scrollbar-thumb { background: rgba(148, 163, 184, 0.25); border-radius: 999px; }
    ::-webkit-scrollbar-thumb:hover { background: rgba(148, 163, 184, 0.4); }

    .container { max-width: 1360px; margin: 0 auto; }

    /* Header & Control Dock */
    header {
      position: relative; z-index: 50;
      display: flex; flex-direction: column; gap: 18px;
      margin-bottom: 24px; padding: 20px 24px;
      background: linear-gradient(145deg, rgba(17, 25, 45, 0.88), rgba(10, 15, 29, 0.92));
      backdrop-filter: blur(18px); -webkit-backdrop-filter: blur(18px);
      border: 1px solid var(--border); border-radius: var(--radius-lg);
      box-shadow: var(--shadow-card);
    }
    .header-top {
      display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 14px;
    }
    .brand { display: flex; align-items: center; gap: 15px; }
    .brand-icon {
      width: 46px; height: 46px; border-radius: 14px;
      background: linear-gradient(135deg, #00ff87 0%, #38bdf8 100%);
      color: #032414; font-weight: 800; font-size: 1.05rem; letter-spacing: -0.03em;
      display: grid; place-items: center;
      box-shadow: 0 8px 20px -6px rgba(0, 255, 135, 0.45);
    }
    h1 {
      margin: 0; font-size: 1.45rem; font-weight: 800; letter-spacing: -0.025em;
      display: flex; flex-wrap: wrap; align-items: center; gap: 8px;
    }
    .subtitle { color: var(--muted); font-size: 0.85rem; margin-top: 4px; font-weight: 500; }
    .subtitle strong { color: #e2e8f0; font-weight: 600; }
    .pill-gw {
      background: var(--accent-soft); color: var(--accent);
      border: 1px solid rgba(0, 255, 135, 0.25);
      padding: 3px 10px; border-radius: 999px; font-weight: 700; font-size: 0.74rem;
      letter-spacing: 0.01em;
    }

    form.controls {
      display: flex; flex-wrap: wrap; gap: 10px; align-items: flex-end;
      padding-top: 14px; border-top: 1px solid var(--border);
    }
    .ctrl-group { display: flex; flex-direction: column; gap: 5px; }
    .ctrl-group label {
      font-size: 0.68rem; font-weight: 700; text-transform: uppercase;
      color: var(--muted); letter-spacing: 0.06em; padding-left: 2px;
      display: inline-flex; align-items: center; gap: 5px;
    }
    .info-tip {
      display: inline-grid; place-items: center; width: 15px; height: 15px;
      border-radius: 999px; font-size: 0.64rem; font-weight: 800; border: none; padding: 0;
      background: rgba(148, 163, 184, 0.2); color: var(--text);
      cursor: pointer; text-transform: none; font-family: inherit;
    }
    .info-tip:hover, .info-tip.active { background: var(--accent-soft); color: var(--accent); }
    .ctrl-group { position: relative; }
    .info-popover {
      display: none; position: absolute; top: 24px; left: 0; z-index: 999;
      width: 310px; padding: 12px 14px; border-radius: 12px;
      background: #0f172a; border: 1px solid var(--border-strong);
      box-shadow: 0 16px 36px rgba(0, 0, 0, 0.65);
      font-size: 0.78rem; line-height: 1.45; color: var(--text);
      text-transform: none; letter-spacing: normal; font-weight: 400;
    }
    .info-popover.open { display: block; }
    .info-popover strong { color: var(--accent); }
    select, input[type="text"], input[type="number"] {
      background: rgba(6, 9, 19, 0.75); color: var(--text);
      border: 1px solid var(--border-strong); border-radius: 11px;
      padding: 9px 12px; font-size: 0.85rem; font-weight: 500;
      font-family: inherit; outline: none;
      transition: border-color 0.15s ease, box-shadow 0.15s ease, background 0.15s ease;
    }
    select:hover, input:hover { border-color: rgba(148, 163, 184, 0.45); }
    select:focus, input:focus {
      border-color: var(--accent);
      box-shadow: 0 0 0 3px rgba(0, 255, 135, 0.14);
      background: rgba(6, 9, 19, 0.95);
    }
    button.btn-primary {
      background: linear-gradient(135deg, #00ff87 0%, #10b981 100%);
      color: #032414; font-weight: 800; font-family: inherit;
      border: none; border-radius: 11px; padding: 10px 20px; font-size: 0.88rem;
      cursor: pointer; letter-spacing: -0.01em;
      box-shadow: 0 6px 18px -6px rgba(0, 255, 135, 0.55);
      transition: transform 0.15s ease, box-shadow 0.15s ease, filter 0.15s ease;
    }
    button.btn-primary:hover {
      transform: translateY(-1px);
      box-shadow: 0 10px 24px -6px rgba(0, 255, 135, 0.7);
      filter: brightness(1.05);
    }
    button.btn-primary:active { transform: translateY(0); }

    /* KPIs */
    .kpis {
      display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
      gap: 16px; margin-bottom: 24px;
    }
    .kpi-card {
      background: var(--card); backdrop-filter: blur(14px);
      border: 1px solid var(--border); border-radius: var(--radius-md);
      padding: 18px 20px; position: relative; overflow: hidden;
      box-shadow: var(--shadow-card);
      transition: transform 0.18s ease, border-color 0.18s ease;
    }
    .kpi-card:hover { transform: translateY(-2px); border-color: var(--border-strong); }
    .kpi-card::after {
      content: ""; position: absolute; top: 0; left: 0; right: 0; height: 2px;
      background: linear-gradient(90deg, var(--accent), var(--cyan), transparent);
      opacity: 0.75;
    }
    .kpi-label {
      color: var(--muted); font-size: 0.72rem; font-weight: 700;
      text-transform: uppercase; letter-spacing: 0.07em;
    }
    .kpi-val {
      font-size: 1.75rem; font-weight: 800; margin-top: 8px;
      letter-spacing: -0.03em; line-height: 1.15;
    }
    .kpi-sub { color: var(--muted); font-size: 0.78rem; margin-top: 6px; font-weight: 500; }

    /* Segmented Pill Tabs */
    .tabs {
      display: inline-flex; flex-wrap: wrap; gap: 6px; margin-bottom: 20px;
      padding: 5px; border-radius: 14px;
      background: rgba(15, 23, 42, 0.8); border: 1px solid var(--border);
      backdrop-filter: blur(12px);
    }
    .tab-btn {
      background: transparent; color: var(--muted); border: 1px solid transparent;
      border-radius: 10px; padding: 9px 18px; font-size: 0.86rem; font-weight: 600;
      font-family: inherit; cursor: pointer; transition: all 0.18s ease;
    }
    .tab-btn:hover { color: var(--text); background: rgba(255, 255, 255, 0.04); }
    .tab-btn.active {
      background: linear-gradient(135deg, rgba(0, 255, 135, 0.18), rgba(56, 189, 248, 0.12));
      color: var(--accent); border-color: rgba(0, 255, 135, 0.35);
      box-shadow: 0 4px 14px -4px rgba(0, 255, 135, 0.25);
    }
    .tab-panel { display: none; animation: fadeIn 0.22s ease; }
    .tab-panel.active { display: block; }
    @keyframes fadeIn { from { opacity: 0; transform: translateY(4px); } to { opacity: 1; transform: translateY(0); } }

    /* Cards & Grids */
    .card {
      background: var(--card); backdrop-filter: blur(16px);
      border: 1px solid var(--border); border-radius: var(--radius-lg);
      padding: 22px; margin-bottom: 20px; box-shadow: var(--shadow-card);
    }
    .grid-main { display: grid; grid-template-columns: 1.22fr 0.98fr; gap: 22px; align-items: start; }
    @media (max-width: 1060px) { .grid-main { grid-template-columns: 1fr; } }
    h2 {
      margin: 0 0 16px 0; font-size: 1.06rem; font-weight: 700; letter-spacing: -0.015em;
      display: flex; flex-wrap: wrap; gap: 8px; align-items: center; justify-content: space-between;
    }

    /* Tactical Pitch 2.0 */
    .pitch {
      background:
        repeating-linear-gradient(
          180deg,
          rgba(16, 185, 129, 0.09) 0px,
          rgba(16, 185, 129, 0.09) 42px,
          rgba(6, 78, 59, 0.16) 42px,
          rgba(6, 78, 59, 0.16) 84px
        ),
        linear-gradient(180deg, #0b3b24 0%, #105535 50%, #0b3b24 100%);
      border: 1.5px solid rgba(255, 255, 255, 0.18); border-radius: 16px;
      padding: 24px 14px; display: flex; flex-direction: column; gap: 18px;
      position: relative; overflow: hidden;
      box-shadow: inset 0 0 50px rgba(0, 0, 0, 0.35);
    }
    .pitch::before {
      content: ""; position: absolute; top: 50%; left: 0; right: 0; height: 1px;
      background: rgba(255, 255, 255, 0.18);
    }
    .pitch::after {
      content: ""; position: absolute; top: 50%; left: 50%;
      width: 110px; height: 110px; transform: translate(-50%, -50%);
      border: 1px solid rgba(255, 255, 255, 0.15); border-radius: 50%;
      pointer-events: none;
    }
    .pitch-row {
      display: flex; justify-content: center; flex-wrap: wrap; gap: 12px; position: relative; z-index: 1;
    }
    .player-tile {
      position: relative;
      width: 136px; background: rgba(9, 14, 28, 0.9);
      backdrop-filter: blur(8px);
      border: 1px solid rgba(255, 255, 255, 0.14);
      border-radius: 13px; padding: 8px 8px; text-align: center;
      box-shadow: 0 8px 20px rgba(0, 0, 0, 0.4);
      transition: transform 0.18s ease, border-color 0.18s ease, box-shadow 0.18s ease;
    }
    .player-tile:hover {
      transform: translateY(-4px); border-color: rgba(0, 255, 135, 0.65);
      box-shadow: 0 12px 24px rgba(0, 0, 0, 0.55);
    }
    .player-tile.captain {
      border-color: var(--accent);
      box-shadow: 0 0 0 2px rgba(0, 255, 135, 0.28), 0 10px 24px rgba(0, 255, 135, 0.18);
    }
    .tile-top { display: flex; justify-content: space-between; align-items: center; font-size: 0.68rem; margin-bottom: 3px; }
    .kit-wrap { position: relative; display: inline-flex; align-items: center; justify-content: center; margin: 1px 0 2px; }
    .kit-svg { width: 28px; height: 22px; filter: drop-shadow(0 3px 6px rgba(0,0,0,0.45)); }
    .inj-badge {
      position: absolute; top: -2px; right: -12px;
      font-size: 0.58rem; font-weight: 900; padding: 1px 4px; border-radius: 999px;
      border: 1px solid rgba(6, 9, 19, 0.9); line-height: 1.1;
    }
    .inj-0 { background: #ef4444; color: #fff; }
    .inj-warn { background: #f59e0b; color: #032414; }
    .inj-inline {
      display: inline-block; margin-left: 5px; font-size: 0.65rem; font-weight: 800;
      padding: 1px 5px; border-radius: 999px; vertical-align: middle;
    }
    .pitch-toolbar {
      display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
      gap: 10px; margin-bottom: 12px;
    }
    .hz-group {
      display: inline-flex; gap: 4px; padding: 3px; border-radius: 10px;
      background: rgba(6, 9, 19, 0.6); border: 1px solid var(--border);
    }
    .hz-pill {
      text-decoration: none; color: var(--muted); font-size: 0.76rem; font-weight: 700;
      padding: 5px 10px; border-radius: 7px; transition: all 0.15s ease;
    }
    .hz-pill:hover { color: var(--text); background: rgba(255,255,255,0.05); }
    .hz-pill.active { background: var(--accent-soft); color: var(--accent); border: 1px solid rgba(0,255,135,0.3); }
    .fdr-strip {
      display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 3px; margin-top: 5px;
    }
    .fdr-mini {
      padding: 2px 2px; border-radius: 4px; font-size: 0.56rem; font-weight: 800;
      letter-spacing: -0.02em; line-height: 1.15; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
    }
    .chk-pill {
      display: inline-flex; align-items: center; gap: 7px; cursor: pointer;
      background: rgba(6, 9, 19, 0.65); border: 1px solid var(--border-strong);
      border-radius: 11px; padding: 8px 12px; font-size: 0.83rem; font-weight: 600; color: var(--text);
    }
    .chk-pill input { accent-color: var(--accent); cursor: pointer; }
    .tile-name { font-weight: 700; font-size: 0.86rem; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; letter-spacing: -0.01em; }
    .tile-meta { color: var(--muted); font-size: 0.72rem; margin-top: 2px; font-weight: 500; }
    .tile-xpts {
      margin-top: 7px; background: rgba(0, 255, 135, 0.14); color: var(--accent);
      border: 1px solid rgba(0, 255, 135, 0.22);
      font-weight: 800; font-size: 0.8rem; border-radius: 7px; padding: 3px 0;
      font-family: 'JetBrains Mono', monospace;
    }
    .cap-badge {
      background: var(--accent); color: #032414; font-weight: 900;
      padding: 1px 6px; border-radius: 5px; font-size: 0.68rem;
    }
    .vc-badge {
      background: var(--purple); color: #fff; font-weight: 800;
      padding: 1px 6px; border-radius: 5px; font-size: 0.68rem;
    }

    .bench-strip {
      margin-top: 16px; background: rgba(6, 9, 19, 0.55); border: 1px dashed var(--border-strong);
      border-radius: 14px; padding: 14px; display: flex; flex-wrap: wrap; gap: 10px; justify-content: space-around;
    }
    .bench-label {
      width: 100%; font-size: 0.72rem; font-weight: 700; color: var(--muted);
      text-transform: uppercase; letter-spacing: 0.06em;
    }

    /* Transfer Card */
    .transfer-box {
      display: flex; align-items: center; justify-content: space-between; gap: 14px;
      padding: 14px 16px; border-radius: 14px;
      background: linear-gradient(90deg, rgba(251, 113, 133, 0.06) 0%, rgba(15, 23, 42, 0.65) 45%, rgba(0, 255, 135, 0.06) 100%);
      border: 1px solid var(--border); margin-bottom: 10px;
      transition: transform 0.15s ease, border-color 0.15s ease;
    }
    .transfer-box:hover { transform: translateY(-1px); border-color: var(--border-strong); }
    .tr-side { flex: 1; min-width: 0; }
    .tr-tag { font-size: 0.68rem; font-weight: 800; text-transform: uppercase; letter-spacing: 0.06em; }
    .tr-out { color: var(--danger); }
    .tr-in { color: var(--accent); }
    .tr-name { font-size: 1rem; font-weight: 800; margin-top: 3px; letter-spacing: -0.015em; }
    .tr-sub { color: var(--muted); font-size: 0.78rem; margin-top: 3px; font-weight: 500; }
    .tr-arrow {
      width: 30px; height: 30px; border-radius: 999px; flex-shrink: 0;
      display: grid; place-items: center;
      background: rgba(255, 255, 255, 0.05); border: 1px solid var(--border);
      font-size: 1rem; color: var(--muted);
    }

    /* Position Badges */
    .pos { padding: 2px 7px; border-radius: 6px; font-size: 0.68rem; font-weight: 800; letter-spacing: 0.03em; }
    .pos-GKP { background: rgba(245,158,11,0.16); color: var(--gkp); border: 1px solid rgba(245,158,11,0.28); }
    .pos-DEF { background: rgba(56,189,248,0.16); color: var(--def); border: 1px solid rgba(56,189,248,0.28); }
    .pos-MID { background: rgba(52,211,153,0.16); color: var(--mid); border: 1px solid rgba(52,211,153,0.28); }
    .pos-FWD { background: rgba(251,113,133,0.16); color: var(--fwd); border: 1px solid rgba(251,113,133,0.28); }

    /* FPL Fixture Difficulty Rating (FDR) Pills */
    .fdr-pill {
      display: inline-block; margin-top: 5px; padding: 2px 8px; border-radius: 6px;
      font-size: 0.7rem; font-weight: 800; letter-spacing: 0.02em;
    }
    .fdr-1 { background: #00ff87; color: #032414; }
    .fdr-2 { background: #22c55e; color: #032414; }
    .fdr-3 { background: #475569; color: #f8fafc; }
    .fdr-4 { background: #ef4444; color: #ffffff; }
    .fdr-5 { background: #991b1b; color: #ffffff; }
    .fdr-0 { background: #334155; color: #94a3b8; }
    .fdr-legend {
      display: flex; flex-wrap: wrap; gap: 8px; align-items: center;
      margin-top: 12px; font-size: 0.74rem; color: var(--muted);
    }

    /* Tables & Filters */
    .filter-bar { display: flex; flex-wrap: wrap; gap: 12px; margin-bottom: 16px; align-items: flex-end; }
    .dual-range-wrap { display: flex; flex-direction: column; gap: 6px; min-width: 240px; }
    .dual-range-row { display: flex; align-items: center; gap: 10px; }
    .price-pill-badge {
      background: linear-gradient(135deg, #0284c7, #0ea5e9);
      color: #ffffff; font-weight: 700; font-size: 0.78rem;
      padding: 4px 10px; border-radius: 999px; white-space: nowrap;
      box-shadow: 0 2px 8px rgba(14, 165, 233, 0.35);
      min-width: 54px; text-align: center;
    }
    .dual-slider {
      position: relative; flex: 1; height: 24px; display: flex; align-items: center;
    }
    .dual-track {
      position: absolute; left: 0; right: 0; height: 5px; border-radius: 999px;
      background: rgba(148, 163, 184, 0.25); pointer-events: none;
    }
    .dual-fill {
      position: absolute; height: 5px; border-radius: 999px;
      background: linear-gradient(90deg, #0ea5e9, #38bdf8); pointer-events: none;
    }
    .dual-slider input[type="range"] {
      position: absolute; left: 0; width: 100%; margin: 0; padding: 0;
      background: transparent; pointer-events: none; -webkit-appearance: none; appearance: none;
      height: 24px; border: none; box-shadow: none;
    }
    .dual-slider input[type="range"]::-webkit-slider-thumb {
      -webkit-appearance: none; appearance: none; pointer-events: auto;
      width: 18px; height: 18px; border-radius: 50%;
      background: #ffffff; border: 2.5px solid #0ea5e9;
      box-shadow: 0 2px 6px rgba(0,0,0,0.45); cursor: pointer;
    }
    .dual-slider input[type="range"]::-moz-range-thumb {
      pointer-events: auto; width: 18px; height: 18px; border-radius: 50%;
      background: #ffffff; border: 2.5px solid #0ea5e9;
      box-shadow: 0 2px 6px rgba(0,0,0,0.45); cursor: pointer;
    }
    .search-wrap { position: relative; display: flex; align-items: center; }
    .search-wrap .search-ico {
      position: absolute; left: 11px; color: var(--muted); font-size: 0.85rem; pointer-events: none;
    }
    .search-wrap input[type="text"] { padding-left: 32px; width: 100%; }
    .pos-seg-bar {
      display: inline-flex; gap: 4px; padding: 4px; border-radius: 11px;
      background: rgba(6, 9, 19, 0.75); border: 1px solid var(--border-strong);
    }
    .pos-seg-btn {
      background: transparent; color: var(--muted); border: none; border-radius: 8px;
      padding: 7px 14px; font-size: 0.82rem; font-weight: 700; cursor: pointer;
      transition: all 0.15s ease; font-family: inherit;
    }
    .pos-seg-btn:hover { color: var(--text); background: rgba(255,255,255,0.05); }
    .pos-seg-btn.active {
      background: linear-gradient(135deg, #0284c7, #0ea5e9); color: #ffffff;
      box-shadow: 0 2px 10px rgba(14, 165, 233, 0.4);
    }
    .prog-pill {
      position: relative; width: 112px; height: 24px; border-radius: 7px;
      background: rgba(148, 163, 184, 0.12); border: 1px solid var(--border);
      overflow: hidden; display: flex; align-items: center; justify-content: center;
      font-size: 0.76rem; font-weight: 800;
    }
    .prog-fill-pos {
      position: absolute; left: 0; top: 0; bottom: 0;
      background: linear-gradient(90deg, rgba(14,165,233,0.35), rgba(56,189,248,0.55));
    }
    .prog-fill-neg {
      position: absolute; left: 0; top: 0; bottom: 0;
      background: linear-gradient(90deg, rgba(244,63,94,0.35), rgba(251,113,133,0.55));
    }
    .prog-pill span { position: relative; z-index: 1; }
    .sortable-th { cursor: pointer; user-select: none; transition: color 0.15s ease; }
    .sortable-th:hover { color: var(--text); }
    .sortable-th.sort-active { color: var(--accent); }
    .sort-arrow { font-size: 0.68rem; margin-left: 4px; opacity: 0.85; }
    table { width: 100%; border-collapse: collapse; font-size: 0.86rem; }
    th, td { padding: 11px 12px; text-align: left; border-bottom: 1px solid var(--border); }
    th {
      color: var(--muted); font-weight: 700; font-size: 0.72rem;
      text-transform: uppercase; letter-spacing: 0.06em;
      background: rgba(6, 9, 19, 0.35);
    }
    tbody tr { transition: background 0.12s ease; }
    tbody tr:hover { background: rgba(255, 255, 255, 0.04); }

    /* Collapsible Editors & Loading Overlay */
    details.ux-drawer {
      margin-top: 16px; border: 1px solid var(--border); border-radius: 14px;
      background: rgba(6, 9, 19, 0.45); padding: 13px 16px;
    }
    details.ux-drawer summary {
      cursor: pointer; font-weight: 700; font-size: 0.9rem; color: var(--text);
      list-style: none; display: flex; justify-content: space-between; align-items: center;
    }
    details.ux-drawer summary::-webkit-details-marker { display: none; }
    details.ux-drawer[open] summary { margin-bottom: 12px; padding-bottom: 10px; border-bottom: 1px solid var(--border); }
    .btn-ghost {
      background: rgba(0, 255, 135, 0.06); color: var(--accent);
      border: 1px solid rgba(0, 255, 135, 0.3);
      border-radius: 10px; padding: 8px 14px; font-size: 0.84rem; font-weight: 600;
      cursor: pointer; text-decoration: none; display: inline-block;
      transition: background 0.15s ease, border-color 0.15s ease;
    }
    .btn-ghost:hover { background: var(--accent-soft); border-color: rgba(0, 255, 135, 0.55); }
    .pitch-actions {
      display: flex; flex-wrap: wrap; justify-content: center; gap: 10px; margin-top: 14px;
    }
    .btn-edit {
      background: rgba(56, 189, 248, 0.1); color: var(--def);
      border: 1px solid rgba(56, 189, 248, 0.35);
      border-radius: 10px; padding: 8px 14px; font-size: 0.84rem; font-weight: 700;
      cursor: pointer; font-family: inherit; transition: all 0.15s ease;
    }
    .btn-edit:hover, .btn-edit.active {
      background: rgba(56, 189, 248, 0.22); border-color: var(--def);
      box-shadow: 0 0 0 2px rgba(56, 189, 248, 0.2);
    }
    .btn-danger-ghost {
      background: rgba(251, 113, 133, 0.08); color: var(--danger);
      border: 1px solid rgba(251, 113, 133, 0.32);
      border-radius: 10px; padding: 8px 14px; font-size: 0.84rem; font-weight: 700;
      cursor: pointer; text-decoration: none; display: inline-block; transition: all 0.15s ease;
    }
    .btn-danger-ghost:hover { background: rgba(251, 113, 133, 0.18); border-color: var(--danger); }
    .tile-edit-bar {
      display: none; justify-content: center; gap: 5px;
      position: absolute; top: -11px; left: 50%; transform: translateX(-50%); z-index: 10;
      background: rgba(9, 14, 28, 0.96); padding: 2px 6px; border-radius: 999px;
      border: 1px solid rgba(148, 163, 184, 0.28); box-shadow: 0 4px 12px rgba(0, 0, 0, 0.55);
    }
    #pitchCard.edit-mode .tile-edit-bar,
    .player-tile:hover .tile-edit-bar,
    .player-tile.swap-selected .tile-edit-bar { display: flex; }
    .tile-act-btn {
      width: 20px; height: 20px; border-radius: 999px; border: 1px solid rgba(255,255,255,0.22);
      background: rgba(15, 23, 42, 0.95); color: var(--text); font-size: 0.65rem; font-weight: 900;
      cursor: pointer; display: grid; place-items: center; padding: 0; transition: all 0.12s ease;
    }
    .tile-act-btn:hover { border-color: var(--accent); color: var(--accent); transform: scale(1.1); }
    .tile-act-btn.act-del:hover { border-color: var(--danger); color: var(--danger); }
    .player-tile.swap-selected {
      border-color: var(--def) !important;
      box-shadow: 0 0 0 2px rgba(56, 189, 248, 0.45), 0 10px 24px rgba(56, 189, 248, 0.25) !important;
    }
    .edit-hint {
      display: none; text-align: center; font-size: 0.78rem; color: var(--def);
      margin-top: 8px; font-weight: 600;
    }
    #pitchCard.edit-mode .edit-hint { display: block; }
    .chip-grid {
      display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px;
    }
    @media (max-width: 680px) { .chip-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
    .chip-tile {
      display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 5px;
      padding: 12px 8px; border-radius: 13px; text-align: center; text-decoration: none;
      background: rgba(6, 9, 19, 0.55); border: 1px solid var(--border-strong); color: var(--text);
      transition: transform 0.15s ease, border-color 0.15s ease, background 0.15s ease;
    }
    .chip-tile:hover:not(.chip-used) {
      transform: translateY(-2px); border-color: var(--accent); background: rgba(0, 255, 135, 0.08);
    }
    .chip-tile.chip-active {
      border-color: var(--accent); background: rgba(0, 255, 135, 0.14);
      box-shadow: 0 0 0 2px rgba(0, 255, 135, 0.25);
    }
    .chip-tile.chip-used {
      opacity: 0.45; cursor: not-allowed; background: rgba(15, 23, 42, 0.4); border-style: dashed;
    }
    .chip-icon { font-size: 1.15rem; line-height: 1; }
    .chip-title { font-size: 0.8rem; font-weight: 700; }
    .chip-sub { font-size: 0.68rem; color: var(--muted); font-weight: 600; }
    .chip-tile.chip-active .chip-sub { color: var(--accent); }
    #loadingOverlay {
      display: none; position: fixed; inset: 0; background: rgba(6, 9, 19, 0.78);
      backdrop-filter: blur(8px); z-index: 9999; place-items: center;
    }
    #loadingOverlay.active { display: grid; }
    .spinner-box {
      background: var(--card-solid); border: 1px solid var(--border-strong); border-radius: 18px;
      padding: 26px 36px; text-align: center; box-shadow: 0 24px 48px rgba(0,0,0,0.6);
    }
    .spinner {
      width: 38px; height: 38px; border: 3px solid var(--border); border-top-color: var(--accent);
      border-radius: 50%; animation: spin 0.75s linear infinite; margin: 0 auto 14px;
    }
    @keyframes spin { to { transform: rotate(360deg); } }
  </style>
</head>
<body>
  <div id="loadingOverlay">
    <div class="spinner-box">
      <div class="spinner"></div>
      <div style="font-weight:800; font-size:1.05rem;">Optimizing Squad...</div>
      <div class="subtitle">Running ML projections &amp; MILP solver</div>
    </div>
  </div>
  <div class="container">
    <header>
      <div class="header-top">
        <div class="brand">
          <div class="brand-icon">FPL</div>
          <div>
            <h1>
              <span>FPL Squad Studio</span>
              <span class="pill-gw">Upcoming: GW{{ target_gw }}</span>
              {% if current_gw_num %}<span class="pill-gw" style="background:rgba(56,189,248,0.14); color:var(--def); border-color:rgba(56,189,248,0.28);">Current: GW{{ current_gw_num }}</span>{% endif %}
              {% if deadline_countdown %}<span class="pill-gw" style="background:rgba(168,85,247,0.16); color:#d8b4fe; border-color:rgba(168,85,247,0.3);">Deadline in {{ deadline_countdown }}</span>{% endif %}
            </h1>
            <div class="subtitle">Forecasting: <strong>{{ model_label }}</strong> &bull; Team: <strong>{{ mode_label }}</strong> &bull; Horizon: <strong>{{ horizon }} GW{% if horizon > 1 %}s{% endif %}</strong></div>
          </div>
        </div>
      </div>
      <form class="controls" method="get" action="/" onsubmit="showLoading()">
        <div class="ctrl-group">
          <label>FPL Team ID</label>
          <input type="text" name="team_id" value="{{ team_id_str }}" placeholder="Enter FPL ID" style="width: 140px;" />
        </div>
        <div class="ctrl-group">
          <label>
            <span>Model</span>
            <button type="button" class="info-tip" id="modelInfoBtn" onclick="toggleModelInfo(event)" aria-expanded="false" title="Click for model details">?</button>
          </label>
          <div class="info-popover" id="modelInfoPopover">
            <div style="margin-bottom:6px;"><strong>AI Predictor (ML):</strong> Trained on 10 seasons of xG, xA, minutes, odds &amp; fixture data (recommended).</div>
            <div><strong style="color:var(--def);">Form &amp; Fixture Formula:</strong> Simple rule-based average of recent 5-GW form, season PPG &amp; fixture difficulty.</div>
          </div>
          <select name="model" {% if has_data %}onchange="showLoading(); this.form.submit()"{% endif %}>
            <option value="ml" {% if model == 'ml' %}selected{% endif %}>AI Predictor (ML &middot; Recommended)</option>
            <option value="baseline" {% if model == 'baseline' %}selected{% endif %}>Form &amp; Fixture Formula (Simple)</option>
          </select>
        </div>
        <div class="ctrl-group">
          <label>Horizon</label>
          <select name="horizon" {% if has_data %}onchange="showLoading(); this.form.submit()"{% endif %}>
            {% for h in [1, 3, 5] %}
              <option value="{{ h }}" {% if horizon == h %}selected{% endif %}>{{ h }} GW{% if h > 1 %}s{% endif %}</option>
            {% endfor %}
          </select>
        </div>
        <div class="ctrl-group">
          <label>Free Transfers</label>
          <select name="ft" {% if has_data %}onchange="showLoading(); this.form.submit()"{% endif %}>
            {% for n in [1, 2, 3, 4, 5] %}
              <option value="{{ n }}" {% if ft == n %}selected{% endif %}>{{ n }} FT</option>
            {% endfor %}
          </select>
        </div>
        <div class="ctrl-group">
          <label>Risk Profile</label>
          <select name="risk" {% if has_data %}onchange="showLoading(); this.form.submit()"{% endif %}>
            <option value="balanced" {% if risk_mode == 'balanced' %}selected{% endif %}>Balanced</option>
            <option value="safe" {% if risk_mode == 'safe' %}selected{% endif %}>Safe (Rank Protect)</option>
            <option value="differential" {% if risk_mode == 'differential' %}selected{% endif %}>Differential (Upside)</option>
          </select>
        </div>
        <input type="hidden" name="chip" value="{{ active_chip or '' }}" />
        <div class="ctrl-group">
          <label>Strategy</label>
          <select name="wildcard" {% if has_data %}onchange="showLoading(); this.form.submit()"{% endif %}>
            <option value="0" {% if not wildcard %}selected{% endif %}>My Squad (Transfers)</option>
            <option value="1" {% if wildcard %}selected{% endif %}>Wildcard / Fresh XI</option>
          </select>
        </div>
        <button class="btn-primary" type="submit">Fetch Data</button>
      </form>
    </header>

    {% if error_msg %}
      <div class="card" style="border-color: var(--danger); background: rgba(251, 113, 133, 0.12); color: #fecdd3;">
        <strong>Note:</strong> {{ error_msg }}
      </div>
    {% endif %}

    {% if not has_data %}
      <div class="card" style="text-align: center; padding: 56px 24px; margin-top: 24px;">
        <h2 style="justify-content: center; font-size: 1.35rem; margin-bottom: 10px;">Ready to Optimize Your FPL Squad</h2>
        <p style="color: var(--muted); max-width: 540px; margin: 0 auto 22px; line-height: 1.6;">
          Enter any <strong>FPL Team ID</strong> in the box above and click <strong>Fetch Data</strong> to load your squad,
          or build an optimal fresh squad right away:
        </p>
        <div style="margin-bottom: 18px;">
          <a class="btn-ghost" href="/?wildcard=1&model={{ model }}&horizon={{ horizon }}" onclick="showLoading()">Build Optimal Wildcard / Fresh XI &rarr;</a>
        </div>
        <div style="color: var(--muted); font-size: 0.82rem;">
          Tip: You can find your Team ID in the URL on the official FPL website under <em>Points</em> or <em>Pick Team</em> (<code>.../entry/<strong>YOUR_ID</strong>/event/...</code>).
        </div>
      </div>
    {% else %}
    <section class="kpis">
      <div class="kpi-card">
        <div class="kpi-label">Starting XI xPts</div>
        <div class="kpi-val">{{ "%.2f"|format(res.starting_xi_xpts) }}</div>
        <div class="kpi-sub">Includes 2x Captain bonus</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Net xPts</div>
        <div class="kpi-val" style="color: var(--accent);">{{ "%.2f"|format(res.net_xpts) }}</div>
        <div class="kpi-sub">After transfer hit penalties</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Squad Rating</div>
        <div class="kpi-val" style="color: {% if squad_rating_pct >= 90 %}var(--accent){% elif squad_rating_pct >= 75 %}var(--def){% else %}var(--gkp){% endif %};">{{ squad_rating_pct }}%</div>
        <div class="kpi-sub">vs. Optimal AI Squad ({{ horizon }}GW)</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Captain &rarr; Vice</div>
        <div class="kpi-val" style="font-size: 1.2rem;">{{ captain_name }} &rarr; {{ vice_name }}</div>
        <div class="kpi-sub">Top projected starters</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Hits / Bank Left</div>
        <div class="kpi-val">{{ res.hits_taken }} &bull; &pound;{{ "%.1f"|format(res.remaining_bank_tenths / 10) }}m</div>
        <div class="kpi-sub">-{{ res.hits_taken * 4 }} pts hit cost</div>
      </div>
    </section>

    <div class="tabs">
      <button class="tab-btn active" onclick="switchTab('tab-squad', this)">1. Pitch &amp; Transfers</button>
      <button class="tab-btn" onclick="switchTab('tab-explorer', this)">2. Player Explorer &amp; Value</button>
      <button class="tab-btn" onclick="switchTab('tab-chips', this)">3. Chip Timing Planner</button>
      <button class="tab-btn" onclick="switchTab('tab-prices', this)">4. Player Price Changes</button>
    </div>

    <!-- TAB 1: PITCH & TRANSFERS -->
    <div id="tab-squad" class="tab-panel active">
      <div class="grid-main">
        <div class="card" id="pitchCard">
          <h2>
            <span>Recommended Starting XI <span class="subtitle">Formation {{ formation }}</span></span>
            <div style="display:flex; flex-wrap:wrap; gap:8px; align-items:center;">
              <div class="hz-group" title="Quick Horizon Switcher">
                {% for h in [1, 3, 5] %}
                  <a class="hz-pill {% if horizon == h %}active{% endif %}" onclick="showLoading()"
                    href="/?team_id={{ team_id_str }}&model={{ model }}&horizon={{ h }}&ft={{ ft }}&risk={{ risk_mode }}{% if active_chip %}&chip={{ active_chip }}{% endif %}{% if wildcard %}&wildcard=1{% endif %}{% if custom_out %}&custom_out={{ custom_out }}{% endif %}{% if custom_in %}&custom_in={{ custom_in }}{% endif %}">
                    {{ h }} GW{% if h > 1 %}s{% endif %}
                  </a>
                {% endfor %}
              </div>
              {% if manual_xi_active %}
                <a class="btn-ghost" style="padding: 5px 10px; font-size: 0.78rem;" onclick="showLoading()"
                  href="/?team_id={{ team_id_str }}&model={{ model }}&horizon={{ horizon }}&ft={{ ft }}&risk={{ risk_mode }}{% if active_chip %}&chip={{ active_chip }}{% endif %}{% if wildcard %}&wildcard=1{% endif %}{% if custom_out %}&custom_out={{ custom_out }}{% endif %}{% if custom_in %}&custom_in={{ custom_in }}{% endif %}">
                  &#9889; Optimize Best XI
                </a>
              {% endif %}
            </div>
          </h2>
          <div class="pitch">
            {% for pos_group in ['GKP', 'DEF', 'MID', 'FWD'] %}
              <div class="pitch-row">
                {% for p in pitch_by_pos[pos_group] %}
                  <div class="player-tile {% if p.role == 'C' %}captain{% endif %}" data-pid="{{ p.player_id }}" data-name="{{ p.web_name }}" data-pos="{{ p.position }}" data-team="{{ p.short_name }}" data-sell="{{ p.sell_price|default(p.now_cost_tenths) }}" data-starter="1">
                    <div class="tile-edit-bar">
                      <button type="button" class="tile-act-btn" title="Make Captain" onclick="setCaptainDirect(this)">C</button>
                      <button type="button" class="tile-act-btn" title="Substitute with bench player" onclick="startSwap(this)">&#8645;</button>
                      <button type="button" class="tile-act-btn act-del" title="Transfer out in What-If" onclick="quickTransferOut(this)">&times;</button>
                    </div>
                    <div class="tile-top">
                      <span class="pos pos-{{ p.position }}">{{ p.position }}</span>
                      {% if p.role == 'C' %}<span class="cap-badge">C</span>
                      {% elif p.role == 'VC' %}<span class="vc-badge">VC</span>
                      {% else %}<span style="color:var(--muted);">{{ p.short_name }}</span>{% endif %}
                    </div>
                    <div class="kit-wrap">
                      <svg class="kit-svg" viewBox="0 0 36 32" aria-hidden="true">
                        <path d="M11 3 L14 6 L22 6 L25 3 L33 7 L30 14 L26 12 L26 29 L10 29 L10 12 L6 14 L3 7 Z" fill="{{ p.kit_primary }}" stroke="{{ p.kit_border }}" stroke-width="1.5" stroke-linejoin="round"/>
                        {% if p.kit_style == 'stripes' %}
                          <rect x="12.2" y="6.5" width="2.6" height="21.8" fill="{{ p.kit_secondary }}"/>
                          <rect x="16.7" y="6.5" width="2.6" height="21.8" fill="{{ p.kit_secondary }}"/>
                          <rect x="21.2" y="6.5" width="2.6" height="21.8" fill="{{ p.kit_secondary }}"/>
                        {% elif p.kit_style == 'sleeves' %}
                          <path d="M11 3 L10 12 L6 14 L3 7 Z" fill="{{ p.kit_secondary }}"/>
                          <path d="M25 3 L26 12 L30 14 L33 7 Z" fill="{{ p.kit_secondary }}"/>
                        {% elif p.kit_style == 'pinstripe' %}
                          <rect x="14.2" y="6.8" width="1" height="21.2" fill="{{ p.kit_secondary }}" opacity="0.75"/>
                          <rect x="20.8" y="6.8" width="1" height="21.2" fill="{{ p.kit_secondary }}" opacity="0.75"/>
                        {% elif p.kit_style == 'collar' %}
                          <path d="M13 4 L18 9.5 L23 4" fill="none" stroke="{{ p.kit_secondary }}" stroke-width="2" stroke-linecap="round"/>
                        {% endif %}
                      </svg>
                      {% if p.avail_badge %}
                        <span class="inj-badge {% if p.avail_badge == '0%' %}inj-0{% else %}inj-warn{% endif %}" title="{{ p.news|default('Fitness doubt') }}">{{ p.avail_badge }}</span>
                      {% endif %}
                    </div>
                    <div class="tile-name" title="{{ p.web_name }}">{{ p.web_name }}</div>
                    <div class="tile-meta">&pound;{{ "%.1f"|format(p.now_cost_tenths / 10) }}m</div>
                    <div class="fdr-strip">
                      {% for fx_lbl, fx_fdr in p.next3_fx %}
                        <span class="fdr-mini fdr-{{ fx_fdr }}" title="GW+{{ loop.index0 }} FDR {{ fx_fdr }}">{{ fx_lbl }}</span>
                      {% endfor %}
                    </div>
                    <div class="tile-xpts">{{ "%.2f"|format(p.xpts) }} xPts</div>
                  </div>
                {% endfor %}
              </div>
            {% endfor %}
          </div>

          <div class="fdr-legend">
            <span>FDR:</span>
            <span class="fdr-pill fdr-1" style="margin-top:0;">1 Very Easy</span>
            <span class="fdr-pill fdr-2" style="margin-top:0;">2 Easy</span>
            <span class="fdr-pill fdr-3" style="margin-top:0;">3 Medium</span>
            <span class="fdr-pill fdr-4" style="margin-top:0;">4 Hard</span>
            <span class="fdr-pill fdr-5" style="margin-top:0;">5 Very Hard</span>
          </div>

          <div class="bench-strip">
            <div class="bench-label">Bench (Auto-Sub Order)</div>
            {% for b in bench_rows %}
              <div class="player-tile" style="width: 136px;" data-pid="{{ b.player_id }}" data-name="{{ b.web_name }}" data-pos="{{ b.position }}" data-team="{{ b.short_name }}" data-sell="{{ b.sell_price|default(b.now_cost_tenths) }}" data-starter="0">
                <div class="tile-edit-bar">
                  <button type="button" class="tile-act-btn" title="Substitute into Starting XI" onclick="startSwap(this)">&#8645;</button>
                  <button type="button" class="tile-act-btn act-del" title="Transfer out in What-If" onclick="quickTransferOut(this)">&times;</button>
                </div>
                <div class="tile-top">
                  <span class="pos pos-{{ b.position }}">{{ b.position }}</span>
                  <span style="color:var(--muted);">#{{ loop.index }}</span>
                </div>
                <div class="kit-wrap">
                  <svg class="kit-svg" viewBox="0 0 36 32" aria-hidden="true">
                    <path d="M11 3 L14 6 L22 6 L25 3 L33 7 L30 14 L26 12 L26 29 L10 29 L10 12 L6 14 L3 7 Z" fill="{{ b.kit_primary }}" stroke="{{ b.kit_border }}" stroke-width="1.5" stroke-linejoin="round"/>
                    {% if b.kit_style == 'stripes' %}
                      <rect x="12.2" y="6.5" width="2.6" height="21.8" fill="{{ b.kit_secondary }}"/>
                      <rect x="16.7" y="6.5" width="2.6" height="21.8" fill="{{ b.kit_secondary }}"/>
                      <rect x="21.2" y="6.5" width="2.6" height="21.8" fill="{{ b.kit_secondary }}"/>
                    {% elif b.kit_style == 'sleeves' %}
                      <path d="M11 3 L10 12 L6 14 L3 7 Z" fill="{{ b.kit_secondary }}"/>
                      <path d="M25 3 L26 12 L30 14 L33 7 Z" fill="{{ b.kit_secondary }}"/>
                    {% elif b.kit_style == 'pinstripe' %}
                      <rect x="14.2" y="6.8" width="1" height="21.2" fill="{{ b.kit_secondary }}" opacity="0.75"/>
                      <rect x="20.8" y="6.8" width="1" height="21.2" fill="{{ b.kit_secondary }}" opacity="0.75"/>
                    {% elif b.kit_style == 'collar' %}
                      <path d="M13 4 L18 9.5 L23 4" fill="none" stroke="{{ b.kit_secondary }}" stroke-width="2" stroke-linecap="round"/>
                    {% endif %}
                  </svg>
                  {% if b.avail_badge %}
                    <span class="inj-badge {% if b.avail_badge == '0%' %}inj-0{% else %}inj-warn{% endif %}" title="{{ b.news|default('Fitness doubt') }}">{{ b.avail_badge }}</span>
                  {% endif %}
                </div>
                <div class="tile-name">{{ b.web_name }}</div>
                <div class="tile-meta">{{ b.short_name }} &bull; &pound;{{ "%.1f"|format(b.now_cost_tenths / 10) }}m</div>
                <div class="fdr-strip">
                  {% for fx_lbl, fx_fdr in b.next3_fx %}
                    <span class="fdr-mini fdr-{{ fx_fdr }}" title="FDR {{ fx_fdr }}">{{ fx_lbl }}</span>
                  {% endfor %}
                </div>
                <div class="tile-xpts" style="background: rgba(148,163,184,0.14); color: var(--text); border-color: rgba(148,163,184,0.2);">{{ "%.2f"|format(b.xpts) }} xPts</div>
              </div>
            {% endfor %}
          </div>

          <div class="pitch-actions">
            <a class="btn-ghost" onclick="showLoading()"
              href="/?team_id={{ team_id_str }}&model={{ model }}&horizon={{ horizon }}&ft={{ ft }}&risk={{ risk_mode }}&opt_lineup=1{% if active_chip %}&chip={{ active_chip }}{% endif %}{% if wildcard %}&wildcard=1{% endif %}{% if custom_out %}&custom_out={{ custom_out }}{% endif %}{% if custom_in %}&custom_in={{ custom_in }}{% endif %}">
              &#9889; Optimize Lineup
            </a>
            <button type="button" class="btn-edit" id="editTeamBtn" onclick="toggleEditMode()">&#9998; Edit Team</button>
            <button type="button" class="btn-primary" id="applySwapsBtn" style="display:none;" onclick="applyPendingSwaps()">&#10003; Apply Swaps (<span id="swapCount">0</span>)</button>
            <a class="btn-danger-ghost" onclick="showLoading()"
              href="/?team_id={{ team_id_str }}&model={{ model }}&horizon={{ horizon }}&ft={{ ft }}&risk={{ risk_mode }}{% if active_chip %}&chip={{ active_chip }}{% endif %}{% if wildcard %}&wildcard=1{% endif %}">
              &#128465; Reset Team
            </a>
          </div>
          <div class="edit-hint" id="editHint">Edit Mode: Click <strong>&#8645;</strong> on pairs of players to swap them (multiple swaps allowed), <strong>C</strong> for Captain, or <strong>&times;</strong> to Transfer Out.</div>

          <details class="ux-drawer" {% if custom_active %}open{% endif %}>
            <summary>
              <span>&#9998; Substitute, Change Formation or Captain</span>
              <span id="lineupStatus" class="subtitle" style="font-weight:700;">11/11 selected ({{ formation }})</span>
            </summary>
            <form method="get" action="/" id="lineupForm" onsubmit="showLoading()">
              <input type="hidden" name="team_id" value="{{ team_id_str }}" />
              <input type="hidden" name="model" value="{{ model }}" />
              <input type="hidden" name="horizon" value="{{ horizon }}" />
              <input type="hidden" name="ft" value="{{ ft }}" />
              <input type="hidden" name="risk" value="{{ risk_mode }}" />
              {% if active_chip %}<input type="hidden" name="chip" value="{{ active_chip }}" />{% endif %}
              {% if wildcard %}<input type="hidden" name="wildcard" value="1" />{% endif %}
              {% if custom_out %}<input type="hidden" name="custom_out" value="{{ custom_out }}" />{% endif %}
              {% if custom_in %}<input type="hidden" name="custom_in" value="{{ custom_in }}" />{% endif %}
              <table style="font-size: 0.82rem;">
                <thead>
                  <tr><th>Start</th><th>Cap</th><th>Pos</th><th>Player</th><th>Opp</th><th>GW{{ target_gw }} xPts</th></tr>
                </thead>
                <tbody>
                  {% for sp in squad_lineup_rows %}
                  <tr>
                    <td>
                      <input type="checkbox" class="xi-chk" name="xi" value="{{ sp.player_id }}"
                        data-pos="{{ sp.position }}" {% if sp.is_starter %}checked{% endif %}
                        onchange="updateLineupStatus()" />
                    </td>
                    <td>
                      <input type="radio" name="custom_cap" value="{{ sp.player_id }}"
                        {% if sp.player_id == res.captain_id %}checked{% endif %} />
                    </td>
                    <td><span class="pos pos-{{ sp.position }}">{{ sp.position }}</span></td>
                    <td><strong>{{ sp.web_name }}</strong> <span style="color:var(--muted);">({{ sp.short_name }})</span></td>
                    <td><span class="fdr-pill fdr-{{ sp.fdr }}" style="margin-top:0;">{{ sp.opp_label }}</span></td>
                    <td><strong>{{ "%.2f"|format(sp.xpts) }}</strong></td>
                  </tr>
                  {% endfor %}
                </tbody>
              </table>
              <div style="display:flex; flex-wrap:wrap; gap:8px; justify-content:space-between; align-items:center; margin-top:12px;">
                <span class="subtitle">Valid FPL rules: 1 GKP, &ge;3 DEF, &ge;2 MID, &ge;1 FWD (11 total)</span>
                <div style="display:flex; gap:8px; align-items:center;">
                  <a class="btn-ghost" onclick="showLoading()"
                    href="/?team_id={{ team_id_str }}&model={{ model }}&horizon={{ horizon }}&ft={{ ft }}{% if wildcard %}&wildcard=1{% endif %}{% if custom_out %}&custom_out={{ custom_out }}{% endif %}{% if custom_in %}&custom_in={{ custom_in }}{% endif %}">
                    &#9889; Optimize Best XI &amp; Bench
                  </a>
                  <button class="btn-primary" type="submit" id="applyLineupBtn">Recalculate Lineup xPts</button>
                </div>
              </div>
            </form>
          </details>

          <div style="margin-top: 16px; padding-top: 14px; border-top: 1px solid var(--border);">
            <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:10px;">
              <span style="font-weight:700; font-size:0.95rem;">Your Chip Strategy</span>
              {% if active_chip %}
                <a class="btn-ghost" style="padding:3px 9px; font-size:0.74rem;" onclick="showLoading()"
                  href="/?team_id={{ team_id_str }}&model={{ model }}&horizon={{ horizon }}&ft={{ ft }}&risk={{ risk_mode }}{% if custom_out %}&custom_out={{ custom_out }}{% endif %}{% if custom_in %}&custom_in={{ custom_in }}{% endif %}">
                  Clear Active Chip
                </a>
              {% else %}
                <span class="subtitle">Click an available chip to simulate</span>
              {% endif %}
            </div>
            <div class="chip-grid">
              {% for c_key, c_label, c_icon in [('bboost', 'Bench Boost', '&#128200;'), ('3xc', 'Triple Captain', '&#169;'), ('freehit', 'Free Hit', '&#9889;'), ('wildcard', 'Wildcard', '&#9733;')] %}
                {% if c_key in used_chips %}
                  <div class="chip-tile chip-used" title="Already played in GW{{ used_chips[c_key] }} (resets GW20)">
                    <div class="chip-icon">{{ c_icon|safe }}</div>
                    <div class="chip-title">{{ c_label }}</div>
                    <div class="chip-sub">Played in GW{{ used_chips[c_key] }}</div>
                  </div>
                {% else %}
                  {% set is_act = (active_chip == c_key) %}
                  <a class="chip-tile {% if is_act %}chip-active{% endif %}" onclick="showLoading()"
                    href="/?team_id={{ team_id_str }}&model={{ model }}&horizon={{ horizon }}&ft={{ ft }}&risk={{ risk_mode }}{% if not is_act %}&chip={{ c_key }}{% endif %}{% if custom_out %}&custom_out={{ custom_out }}{% endif %}{% if custom_in %}&custom_in={{ custom_in }}{% endif %}">
                    <div class="chip-icon">{{ c_icon|safe }}</div>
                    <div class="chip-title">{{ c_label }}</div>
                    <div class="chip-sub">{% if is_act %}Active (click to clear){% else %}Available{% endif %}</div>
                  </a>
                {% endif %}
              {% endfor %}
            </div>
          </div>
        </div>

        <div>
          <div class="card">
            <h2>
              <span>{% if custom_active %}Your Custom Transfer Plan{% else %}AI Recommended Transfer Plan{% endif %}</span>
              {% if custom_active %}
                <a href="/?team_id={{ team_id_str }}&model={{ model }}&horizon={{ horizon }}&ft={{ ft }}" class="btn-ghost" style="padding: 4px 10px; font-size: 0.78rem;" onclick="showLoading()">Reset to AI &circlearrowleft;</a>
              {% endif %}
            </h2>
            {% if custom_active and ai_net_xpts is not none %}
              {% set diff = res.net_xpts - ai_net_xpts %}
              <div style="margin-bottom: 12px; padding: 10px 12px; border-radius: 10px; background: var(--surface); border: 1px solid var(--border); font-size: 0.85rem;">
                <strong>Comparison:</strong> Your custom plan = <strong>{{ "%.2f"|format(res.net_xpts) }}</strong> net xPts
                vs. AI optimal = <strong>{{ "%.2f"|format(ai_net_xpts) }}</strong>
                (<span style="color: {% if diff >= 0 %}var(--accent){% else %}var(--danger){% endif %}; font-weight: 700;">{{ "%+.2f"|format(diff) }} xPts</span>)
              </div>
            {% endif %}
            {% if wildcard %}
              <div class="transfer-box">
                <div class="tr-side">
                  <div class="tr-tag tr-in">Wildcard / Fresh Squad Mode</div>
                  <div class="tr-sub">Showing optimal 15-man squad within your total budget.</div>
                </div>
              </div>
            {% elif transfers %}
              {% for tr in transfers %}
                <div class="transfer-box">
                  <div class="tr-side">
                    <div class="tr-tag tr-out">Sell (OUT){% if tr.position %} &bull; {{ tr.position }}{% endif %}</div>
                    <div class="tr-name">{{ tr.out_name }}</div>
                    <div class="tr-sub">{{ tr.out_team }} &bull; &pound;{{ "%.1f"|format(tr.out_price) }}m &bull; GW{{ target_gw }}: {{ "%.2f"|format(tr.out_xpts) }} &bull; {{ horizon }}GW: {{ "%.2f"|format(tr.out_hxpts) }}</div>
                  </div>
                  <div class="tr-arrow">&rarr;</div>
                  <div class="tr-side" style="text-align:right;">
                    <div class="tr-tag tr-in">Buy (IN){% if tr.position %} &bull; {{ tr.position }}{% endif %}</div>
                    <div class="tr-name">{{ tr.in_name }}</div>
                    <div class="tr-sub">{{ tr.in_team }} &bull; &pound;{{ "%.1f"|format(tr.in_price) }}m &bull; GW{{ target_gw }}: {{ "%.2f"|format(tr.in_xpts) }} &bull; {{ horizon }}GW: {{ "%.2f"|format(tr.in_hxpts) }}</div>
                  </div>
                </div>
              {% endfor %}
            {% else %}
              <div class="transfer-box">
                <div class="tr-side">
                  <div class="tr-tag tr-in">Roll Free Transfer</div>
                  <div class="tr-name">Hold your current squad</div>
                  <div class="tr-sub">No single transfer improves your net xPts enough after budget &amp; hit rules.</div>
                </div>
              </div>
            {% endif %}

            {% if buy_options %}
            <details class="ux-drawer" id="whatIfDrawer" {% if custom_active %}open{% endif %}>
              <summary>
                <span>&#128260; What-If: Test Your Own Transfer</span>
                <span class="subtitle">Bank: &pound;{{ "%.1f"|format(base_bank_tenths / 10) }}m</span>
              </summary>
              <form method="get" action="/" id="whatIfForm" style="display:flex; flex-direction:column; gap:10px;" onsubmit="return submitWhatIfTransfer(this)">
                <input type="hidden" name="team_id" value="{{ team_id_str }}" />
                <input type="hidden" name="model" value="{{ model }}" />
                <input type="hidden" name="horizon" value="{{ horizon }}" />
                <input type="hidden" name="ft" value="{{ ft }}" />
                <input type="hidden" name="risk" value="{{ risk_mode }}" />
                {% if active_chip %}<input type="hidden" name="chip" value="{{ active_chip }}" />{% endif %}
                {% if wildcard %}<input type="hidden" name="wildcard" value="1" />{% endif %}
                <input type="hidden" name="custom_out" id="customOutInput" value="" data-pos="" data-sell="0" />
                <input type="hidden" id="existingCustomOut" value="{{ custom_out or '' }}" />
                <input type="hidden" id="existingCustomIn" value="{{ custom_in or '' }}" />
                <div class="ctrl-group">
                  <label>Selling Player</label>
                  <div id="selectedSellDisplay" style="padding: 9px 12px; border-radius: 11px; background: rgba(6,9,19,0.75); border: 1px solid var(--border-strong); font-size: 0.85rem; color: var(--muted); display:flex; align-items:center; justify-content:space-between; gap:8px;">
                    <span>Click <strong style="color:var(--danger);">&times;</strong> on any player card on the pitch or bench to select who to sell</span>
                  </div>
                </div>
                <div class="ctrl-group">
                  <label>Sort by</label>
                  <select id="buySortSelect" onchange="filterBuyOptions()">
                    <option value="horizon_xpts">{{ horizon }}GW xPts (High &rarr; Low)</option>
                    <option value="xpts">GW{{ target_gw }} xPts (High &rarr; Low)</option>
                    <option value="price_desc">Price (High &rarr; Low)</option>
                    <option value="price_asc">Price (Low &rarr; High)</option>
                    <option value="name_asc">Name (A &rarr; Z)</option>
                  </select>
                </div>
                <div class="dual-range-wrap">
                  <label style="font-size:0.72rem; font-weight:700; text-transform:uppercase; letter-spacing:0.06em; color:var(--muted);">Price</label>
                  <div class="dual-range-row">
                    <span class="price-pill-badge" id="buyPriceMinBadge">&pound;{{ "%.1f"|format(min_price_tenths / 10) }}m</span>
                    <div class="dual-slider">
                      <div class="dual-track"></div>
                      <div class="dual-fill" id="buyPriceFill"></div>
                      <input type="range" id="buyPriceMin" min="{{ min_price_tenths }}" max="{{ max_price_tenths }}" value="{{ min_price_tenths }}" step="1" />
                      <input type="range" id="buyPriceMax" min="{{ min_price_tenths }}" max="{{ max_price_tenths }}" value="{{ max_price_tenths }}" step="1" />
                    </div>
                    <span class="price-pill-badge" id="buyPriceMaxBadge">&pound;{{ "%.1f"|format(max_price_tenths / 10) }}m</span>
                  </div>
                </div>
                <div class="ctrl-group">
                  <label>Search</label>
                  <div class="search-wrap">
                    <span class="search-ico">&#128269;</span>
                    <input type="text" id="buySearchInput" placeholder="Search by player or team name" oninput="filterBuyOptions()" />
                  </div>
                </div>
                <label class="chk-pill" style="align-self:flex-start;">
                  <input type="checkbox" id="buyAffordableOnly" onchange="filterBuyOptions()" />
                  Affordable only
                </label>
                <div class="ctrl-group">
                  <label>Buy Replacement <span id="buyFilterHint" style="text-transform:none; color:var(--accent);"></span></label>
                  <select name="custom_in" id="customInSelect">
                    <option value="">-- Select player to buy --</option>
                    {% for p in buy_options %}
                      <option value="{{ p.player_id }}" data-name="{{ p.web_name }}" data-pos="{{ p.position }}" data-price="{{ p.now_cost_tenths }}" data-team="{{ p.short_name }}" data-xpts="{{ '%.2f'|format(p.xpts) }}" data-hxpts="{{ '%.2f'|format(p.horizon_xpts) }}">
                        {{ p.web_name }} ({{ p.position }}, {{ p.short_name }}, &pound;{{ "%.1f"|format(p.now_cost_tenths / 10) }}m, GW: {{ "%.2f"|format(p.xpts) }}, {{ horizon }}GW: {{ "%.2f"|format(p.horizon_xpts) }}{% if p.next3_fx %} | {{ p.next3_fx|map(attribute=0)|join(', ') }}{% endif %})
                      </option>
                    {% endfor %}
                  </select>
                </div>
                <div style="display:flex; gap:8px; flex-wrap:wrap;">
                  <button class="btn-edit" type="button" onclick="stageWhatIfTransfer()" style="flex:1;">+ Stage Transfer</button>
                  <button class="btn-primary" type="submit" id="transferPlayerBtn" style="flex:1;">Finalize Transfers</button>
                </div>
                <div id="stagedTransfersList" style="display:flex; flex-direction:column; gap:6px;"></div>
                <div id="stagedValidationMsg" style="display:none; font-size:0.8rem; color:var(--danger); font-weight:600;"></div>
              </form>
            </details>
            {% endif %}
          </div>
        </div>
      </div>
    </div>

    <!-- TAB 2: PLAYER EXPLORER -->
    <div id="tab-explorer" class="tab-panel">
      <div class="grid-main">
        <div class="card">
          <h2>Price vs. Expected Points (All Projected Players)</h2>
          <div id="scatter-chart" style="height: 400px;"></div>
        </div>
        <div class="card">
          <h2>Top 12 Projected Players (GW{{ target_gw }})</h2>
          <div id="bar-chart" style="height: 400px;"></div>
        </div>
      </div>

      <div class="grid-main">
        <div class="card">
          <h2>Top 12 Value Picks (xPts / &pound;m)</h2>
          <div id="value-chart" style="height: 400px;"></div>
        </div>
        <div class="card">
          <h2>Differentials vs. Template (Own % vs. {{ horizon }}GW xPts)</h2>
          <div id="diff-chart" style="height: 400px;"></div>
        </div>
      </div>

      <div class="card">
        <h2>Player Projections Explorer</h2>
        <div class="filter-bar">
          <div class="ctrl-group" style="flex:1; min-width:220px;">
            <label>Search</label>
            <div class="search-wrap">
              <span class="search-ico">&#128269;</span>
              <input type="text" id="searchInput" placeholder="Search by player or team name" oninput="filterTable()" />
            </div>
          </div>
          <div class="ctrl-group">
            <label>Price</label>
            <select id="expMinPriceFilter" onchange="filterTable()">
              <option value="">All Prices</option>
              {% for pt in range(40, 165, 5) %}
                <option value="{{ pt }}">&le; &pound;{{ "%.1f"|format(pt / 10) if pt % 10 != 0 else (pt // 10) }}m</option>
              {% endfor %}
            </select>
          </div>
        </div>
        <table id="playersTable">
          <thead>
            <tr>
              <th>#</th>
              <th class="sortable-th" onclick="sortExplorerBy('name', this)">Player <span class="sort-arrow"></span></th>
              <th class="sortable-th" onclick="sortExplorerBy('team', this)">Team <span class="sort-arrow"></span></th>
              <th class="sortable-th" onclick="sortExplorerBy('pos', this)">Pos <span class="sort-arrow"></span></th>
              <th>Next 3 GWs</th>
              <th class="sortable-th" onclick="sortExplorerBy('price', this)">Price <span class="sort-arrow"></span></th>
              <th class="sortable-th sort-active" onclick="sortExplorerBy('xpts', this)">GW{{ target_gw }} xPts <span class="sort-arrow">&#9660;</span></th>
              <th class="sortable-th" onclick="sortExplorerBy('p80', this)">P80 Ceiling <span class="sort-arrow"></span></th>
              <th class="sortable-th" onclick="sortExplorerBy('hxpts', this)">{{ horizon }}GW xPts <span class="sort-arrow"></span></th>
              <th class="sortable-th" onclick="sortExplorerBy('own', this)">Own % <span class="sort-arrow"></span></th>
              <th class="sortable-th" onclick="sortExplorerBy('val', this)">xPts / &pound;m <span class="sort-arrow"></span></th>
            </tr>
          </thead>
          <tbody>
            {% for row in explorer_rows %}
            <tr data-name="{{ row.web_name|lower }} {{ row.short_name|lower }}" data-team="{{ row.short_name|lower }}" data-pos="{{ row.position }}" data-price="{{ '%.1f'|format(row.now_cost_tenths / 10) }}" data-price-tenths="{{ row.now_cost_tenths }}" data-xpts="{{ '%.2f'|format(row.xpts) }}" data-hxpts="{{ '%.2f'|format(row.horizon_xpts) }}" data-p80="{{ '%.2f'|format(row.xpts_p80|default(row.xpts)) }}" data-own="{{ '%.1f'|format(row.ownership_pct|default(0.0)) }}" data-val="{{ '%.2f'|format(row.val_per_m) }}">
              <td>{{ loop.index }}</td>
              <td>
                <strong>{{ row.web_name }}</strong>
                {% if row.avail_badge %}
                  <span class="inj-inline {% if row.avail_badge == '0%' %}inj-0{% else %}inj-warn{% endif %}" title="{{ row.news|default('Fitness doubt') }}">{{ row.avail_badge }}</span>
                {% endif %}
              </td>
              <td>{{ row.short_name }}</td>
              <td><span class="pos pos-{{ row.position }}">{{ row.position }}</span></td>
              <td>
                <div class="fdr-strip" style="justify-content:flex-start; margin-top:0;">
                  {% for fx_lbl, fx_fdr in row.next3_fx %}
                    <span class="fdr-mini fdr-{{ fx_fdr }}">{{ fx_lbl }}</span>
                  {% endfor %}
                </div>
              </td>
              <td>&pound;{{ "%.1f"|format(row.now_cost_tenths / 10) }}m</td>
              <td><strong>{{ "%.2f"|format(row.xpts) }}</strong></td>
              <td style="color:var(--accent);">{{ "%.2f"|format(row.xpts_p80|default(row.xpts)) }}</td>
              <td>{{ "%.2f"|format(row.horizon_xpts) }}</td>
              <td>{{ "%.1f"|format(row.ownership_pct|default(0.0)) }}%</td>
              <td>{{ "%.2f"|format(row.val_per_m) }}</td>
            </tr>
            {% endfor %}
          </tbody>
        </table>
      </div>
    </div>

    <!-- TAB 3: CHIP TIMING PLANNER -->
    <div id="tab-chips" class="tab-panel">
      <div class="kpis">
        <div class="kpi-card">
          <div class="kpi-label">Best Bench Boost</div>
          {% if 'bboost' in used_chips %}
            <div class="kpi-val" style="color:var(--muted); font-size:1.25rem;">Used (GW{{ used_chips['bboost'] }})</div>
            <div class="kpi-sub">{% if chip_plan.best_bench_boost_gw %}Resets GW20 (next best: GW{{ chip_plan.best_bench_boost_gw }}){% else %}Already played this half (resets GW20){% endif %}</div>
          {% elif chip_plan.best_bench_boost_gw %}
            <div class="kpi-val" style="color:var(--accent);">GW{{ chip_plan.best_bench_boost_gw }}</div>
            <div class="kpi-sub">Highest projected 4-man bench score</div>
          {% else %}
            <div class="kpi-val" style="color:var(--muted); font-size:1.25rem;">Unavailable</div>
            <div class="kpi-sub">Already played this half (resets GW20)</div>
          {% endif %}
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Best Triple Captain</div>
          {% if '3xc' in used_chips %}
            <div class="kpi-val" style="color:var(--muted); font-size:1.25rem;">Used (GW{{ used_chips['3xc'] }})</div>
            <div class="kpi-sub">{% if chip_plan.best_triple_captain_gw %}Resets GW20 (next best: GW{{ chip_plan.best_triple_captain_gw }}){% else %}Already played this half (resets GW20){% endif %}</div>
          {% elif chip_plan.best_triple_captain_gw %}
            <div class="kpi-val" style="color:var(--accent);">GW{{ chip_plan.best_triple_captain_gw }}</div>
            <div class="kpi-sub">Highest single-player xPts ceiling</div>
          {% else %}
            <div class="kpi-val" style="color:var(--muted); font-size:1.25rem;">Unavailable</div>
            <div class="kpi-sub">Already played this half (resets GW20)</div>
          {% endif %}
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Best Free Hit</div>
          {% if 'freehit' in used_chips %}
            <div class="kpi-val" style="color:var(--muted); font-size:1.25rem;">Used (GW{{ used_chips['freehit'] }})</div>
            <div class="kpi-sub">{% if chip_plan.best_free_hit_gw %}Resets GW20 (next best: GW{{ chip_plan.best_free_hit_gw }}){% else %}Already played this half (resets GW20){% endif %}</div>
          {% elif chip_plan.best_free_hit_gw %}
            <div class="kpi-val" style="color:var(--accent);">GW{{ chip_plan.best_free_hit_gw }}</div>
            <div class="kpi-sub">Largest gap vs. fresh unconstrained XI</div>
          {% else %}
            <div class="kpi-val" style="color:var(--muted); font-size:1.25rem;">Unavailable</div>
            <div class="kpi-sub">Already played this half (resets GW20)</div>
          {% endif %}
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Best Wildcard</div>
          {% if 'wildcard' in used_chips %}
            <div class="kpi-val" style="color:var(--muted); font-size:1.25rem;">Used (GW{{ used_chips['wildcard'] }})</div>
            <div class="kpi-sub">{% if chip_plan.best_wildcard_gw %}Resets GW20 (next best: GW{{ chip_plan.best_wildcard_gw }}){% else %}Already played this half (resets GW20){% endif %}</div>
          {% elif chip_plan.best_wildcard_gw %}
            <div class="kpi-val" style="color:var(--accent);">GW{{ chip_plan.best_wildcard_gw }}</div>
            <div class="kpi-sub">Optimal squad reset window</div>
          {% else %}
            <div class="kpi-val" style="color:var(--muted); font-size:1.25rem;">Unavailable</div>
            <div class="kpi-sub">Already played this half (resets GW20)</div>
          {% endif %}
        </div>
      </div>

      <div class="card">
        <h2>6-Gameweek Chip &amp; Blank/Double GW Outlook</h2>
        <table>
          <thead>
            <tr>
              <th>GW</th>
              <th>Double Teams</th>
              <th>Blank Teams</th>
              <th>Your Squad Fixtures</th>
              <th>Bench Boost xPts</th>
              <th>Top Captain</th>
              <th>Captain xPts</th>
              <th>Free Hit Gain</th>
            </tr>
          </thead>
          <tbody>
            {% for r in chip_rows %}
            <tr>
              <td><strong>GW{{ r.gameweek }}</strong></td>
              <td>{{ r.double_teams }}</td>
              <td>{{ r.blank_teams }}</td>
              <td>{{ r.squad_fixtures }}</td>
              <td><strong>{{ "%.2f"|format(r.bench_boost_xpts) }}</strong></td>
              <td>{{ r.tc_player }}</td>
              <td><strong>{{ "%.2f"|format(r.tc_xpts) }}</strong></td>
              <td>{{ "%+.2f"|format(r.free_hit_gain) }}</td>
            </tr>
            {% endfor %}
          </tbody>
        </table>
      </div>
    </div>

    <!-- TAB 4: PLAYER PRICE CHANGES (PREDICTOR) -->
    <div id="tab-prices" class="tab-panel">
      <div class="kpis">
        <div class="kpi-card">
          <div class="kpi-label">Likely Risers Tonight (&ge;95%)</div>
          <div class="kpi-val" style="color:var(--accent);">{{ price_summary.rising_tonight_count }}</div>
          <div class="kpi-sub">{{ price_summary.top_riser_sub }}</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Likely Fallers Tonight (&le;-95%)</div>
          <div class="kpi-val" style="color:var(--danger);">{{ price_summary.falling_tonight_count }}</div>
          <div class="kpi-sub">{{ price_summary.top_faller_sub }}</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Already Changed (GW{{ target_gw }})</div>
          <div class="kpi-val" style="color:var(--cyan);">{{ price_summary.gw_risers }} &uarr; / {{ price_summary.gw_fallers }} &darr;</div>
          <div class="kpi-sub">Players with &plusmn;&pound;0.1m+ this GW</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">My Squad Price Watch</div>
          <div class="kpi-val">{{ price_summary.owned_watch_count }}</div>
          <div class="kpi-sub">Owned players at &ge;70% rise or fall pressure</div>
        </div>
      </div>

      <div class="grid-main">
        <div class="card">
          <h2>Top GW Net Transfers (In &minus; Out)</h2>
          <div id="price-movers-chart" style="height: 420px;"></div>
        </div>
        <div class="card">
          <h2>Price Change Pressure (Own % vs. Target %)</h2>
          <div id="price-trend-chart" style="height: 420px;"></div>
        </div>
      </div>

      <div class="card">
        <h2>Fantasy Premier League price change predictions</h2>
        <div class="filter-bar">
          <div class="ctrl-group" style="flex:1; min-width:220px;">
            <label>Search</label>
            <div class="search-wrap">
              <span class="search-ico">&#128269;</span>
              <input type="text" id="priceSearchInput" placeholder="Search for a player" oninput="filterPriceTable()" />
            </div>
          </div>
          <div class="ctrl-group">
            <label>Position</label>
            <div class="pos-seg-bar" id="pricePosPills">
              <button type="button" class="pos-seg-btn active" onclick="setPricePosFilter('', this)">All</button>
              <button type="button" class="pos-seg-btn" onclick="setPricePosFilter('GKP', this)">GK</button>
              <button type="button" class="pos-seg-btn" onclick="setPricePosFilter('DEF', this)">DEF</button>
              <button type="button" class="pos-seg-btn" onclick="setPricePosFilter('MID', this)">MID</button>
              <button type="button" class="pos-seg-btn" onclick="setPricePosFilter('FWD', this)">FWD</button>
            </div>
            <input type="hidden" id="pricePosFilter" value="" />
          </div>
        </div>
        <table id="priceChangesTable">
          <thead>
            <tr>
              <th class="sortable-th" onclick="sortPriceBy('name', this)">Player <span class="sort-arrow"></span></th>
              <th class="sortable-th" onclick="sortPriceBy('target', this)">Progress <span class="sort-arrow"></span></th>
              <th class="sortable-th" onclick="sortPriceBy('price', this)">Price <span class="sort-arrow"></span></th>
              <th class="sortable-th" onclick="sortPriceBy('prediction', this)">Price prediction <span class="sort-arrow"></span></th>
              <th class="sortable-th" onclick="sortPriceBy('hourly', this)">Hourly change <span class="sort-arrow"></span></th>
              <th class="sortable-th sort-active" onclick="sortPriceBy('time', this)">Change time <span class="sort-arrow">&#9650;</span></th>
            </tr>
          </thead>
          <tbody>
            {% for row in price_rows %}
            <tr
              data-name="{{ row.web_name|lower }} {{ row.short_name|lower }}"
              data-pos="{{ row.position }}"
              data-owned="{{ '1' if row.is_owned else '0' }}"
              data-target="{{ '%.1f'|format(row.target_pct) }}"
              data-abs-target="{{ '%.1f'|format(row.abs_target_pct) }}"
              data-hourly="{{ '%.2f'|format(row.hourly_pct) }}"
              data-price="{{ row.now_cost_tenths }}"
              data-time-rank="{{ row.time_rank }}"
            >
              <td>
                <div style="display:flex; align-items:center; gap:8px;">
                  <div>
                    <div>
                      <strong>{{ row.web_name }}</strong>
                      {% if row.is_owned %}
                        <span class="inj-inline" style="background:rgba(0,255,135,0.16); color:var(--accent); border-color:rgba(0,255,135,0.4);">OWNED</span>
                      {% endif %}
                    </div>
                    <div style="font-size:0.74rem; color:var(--muted); margin-top:2px;">{{ row.short_name }} &bull; {{ 'GK' if row.position == 'GKP' else row.position }}</div>
                  </div>
                </div>
              </td>
              <td>
                <div class="prog-pill" style="color:{{ '#bae6fd' if row.target_pct >= 0 else '#fecdd3' }};">
                  <div class="{{ 'prog-fill-pos' if row.target_pct >= 0 else 'prog-fill-neg' }}" style="width:{{ row.bar_width_pct }}%;"></div>
                  <span>{{ '%.0f'|format(row.target_pct) }}%</span>
                </div>
              </td>
              <td><strong>&pound;{{ "%.1f"|format(row.now_cost_tenths / 10) }}m</strong></td>
              <td>
                {% if row.target_pct >= 15 %}
                  <span style="color:var(--accent); font-weight:700;">&#8599; Increase</span>
                {% elif row.target_pct <= -15 %}
                  <span style="color:var(--danger); font-weight:700;">&#8600; Decrease</span>
                {% else %}
                  <span style="color:var(--muted);">&mdash; Stable</span>
                {% endif %}
              </td>
              <td>
                {% if row.hourly_pct > 0 %}
                  <span style="font-weight:600;">{{ "%.2f"|format(row.hourly_pct) }}%</span> <span style="color:var(--accent); font-weight:800;">&laquo;</span>
                {% elif row.hourly_pct < 0 %}
                  <span style="font-weight:600;">{{ "%.2f"|format(row.hourly_pct) }}%</span> <span style="color:var(--danger); font-weight:800;">&raquo;</span>
                {% else %}
                  <span style="color:var(--muted);">0.00%</span>
                {% endif %}
              </td>
              <td>
                {% if row.change_time == 'Tonight' %}
                  <span style="color:#f59e0b; font-weight:700;">&#9888; Tonight</span>
                {% elif row.change_time == 'Tomorrow' %}
                  <span style="color:var(--cyan); font-weight:600;">Tomorrow</span>
                {% else %}
                  <span style="color:var(--muted);">{{ row.change_time }}</span>
                {% endif %}
              </td>
            </tr>
            {% endfor %}
          </tbody>
        </table>
      </div>
    </div>
  </div>

  <script>
    const stagedTransfers = [];

    function escHtml(s) {
      return String(s ?? '').replace(/[&<>"']/g, ch => (
        {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[ch]
      ));
    }

    function switchTab(panelId, btn) {
      document.querySelectorAll('.tab-panel').forEach(p => p.classList.remove('active'));
      document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
      const panel = document.getElementById(panelId);
      if (panel) panel.classList.add('active');
      if (btn) btn.classList.add('active');
      if (typeof Plotly !== 'undefined' && panel) {
        panel.querySelectorAll('.js-plotly-plot').forEach(el => {
          try { Plotly.Plots.resize(el); } catch (e) {}
        });
      }
      window.dispatchEvent(new Event('resize'));
    }

    function initDualSlider(minId, maxId, fillId, minBadgeId, maxBadgeId, onChange) {
      const minEl = document.getElementById(minId);
      const maxEl = document.getElementById(maxId);
      const fillEl = document.getElementById(fillId);
      const minB = document.getElementById(minBadgeId);
      const maxB = document.getElementById(maxBadgeId);
      if (!minEl || !maxEl) return;
      const absMin = parseInt(minEl.min, 10);
      const absMax = parseInt(minEl.max, 10);
      const sync = (changedEl) => {
        let lo = parseInt(minEl.value, 10);
        let hi = parseInt(maxEl.value, 10);
        if (lo > hi) {
          if (changedEl === minEl) { lo = hi; minEl.value = lo; }
          else { hi = lo; maxEl.value = hi; }
        }
        if (minB) minB.textContent = `£${(lo / 10).toFixed(1)}m`;
        if (maxB) maxB.textContent = `£${(hi / 10).toFixed(1)}m`;
        if (fillEl && absMax > absMin) {
          const leftPct = ((lo - absMin) / (absMax - absMin)) * 100;
          const rightPct = ((hi - absMin) / (absMax - absMin)) * 100;
          fillEl.style.left = leftPct + '%';
          fillEl.style.width = Math.max(0, rightPct - leftPct) + '%';
        }
        if (onChange) onChange();
      };
      minEl.addEventListener('input', () => sync(minEl));
      maxEl.addEventListener('input', () => sync(maxEl));
      sync(null);
    }

    let explorerSortCol = 'xpts';
    let explorerSortAsc = false;

    function sortExplorerBy(col, thEl) {
      if (explorerSortCol === col) {
        explorerSortAsc = !explorerSortAsc;
      } else {
        explorerSortCol = col;
        explorerSortAsc = (col === 'name' || col === 'team' || col === 'pos');
      }
      document.querySelectorAll('#playersTable thead th.sortable-th').forEach(th => {
        th.classList.remove('sort-active');
        const sp = th.querySelector('.sort-arrow');
        if (sp) sp.textContent = '';
      });
      if (thEl) {
        thEl.classList.add('sort-active');
        const sp = thEl.querySelector('.sort-arrow');
        if (sp) sp.textContent = explorerSortAsc ? '▲' : '▼';
      }
      filterTable();
    }

    function filterTable() {
      const q = (document.getElementById('searchInput')?.value || '').toLowerCase().trim();
      const minVal = document.getElementById('expMinPriceFilter')?.value || '';
      const minTenths = minVal ? parseInt(minVal, 10) : 0;
      const tbody = document.querySelector('#playersTable tbody');
      if (!tbody) return;
      const rows = Array.from(tbody.querySelectorAll('tr'));
      const dirMult = explorerSortAsc ? 1 : -1;
      rows.sort((a, b) => {
        if (explorerSortCol === 'name') return dirMult * (a.dataset.name || '').localeCompare(b.dataset.name || '');
        if (explorerSortCol === 'team') return dirMult * (a.dataset.team || '').localeCompare(b.dataset.team || '');
        if (explorerSortCol === 'pos') return dirMult * (a.dataset.pos || '').localeCompare(b.dataset.pos || '');
        if (explorerSortCol === 'price') return dirMult * (parseInt(a.dataset.priceTenths || '0', 10) - parseInt(b.dataset.priceTenths || '0', 10));
        if (explorerSortCol === 'hxpts') return dirMult * (parseFloat(a.dataset.hxpts || '0') - parseFloat(b.dataset.hxpts || '0'));
        if (explorerSortCol === 'p80') return dirMult * (parseFloat(a.dataset.p80 || '0') - parseFloat(b.dataset.p80 || '0'));
        if (explorerSortCol === 'own') return dirMult * (parseFloat(a.dataset.own || '0') - parseFloat(b.dataset.own || '0'));
        if (explorerSortCol === 'val') return dirMult * (parseFloat(a.dataset.val || '0') - parseFloat(b.dataset.val || '0'));
        return dirMult * (parseFloat(a.dataset.xpts || '0') - parseFloat(b.dataset.xpts || '0'));
      });
      let rank = 1;
      rows.forEach(tr => {
        tbody.appendChild(tr);
        const name = tr.dataset.name || '';
        const rTenths = parseInt(tr.dataset.priceTenths || '0', 10);
        const matchQ = !q || name.includes(q);
        const matchPrice = !minVal || rTenths <= minTenths;
        const show = matchQ && matchPrice;
        tr.style.display = show ? '' : 'none';
        if (show && tr.firstElementChild) tr.firstElementChild.textContent = String(rank++);
      });
    }

    function showLoading() {
      const ov = document.getElementById('loadingOverlay');
      if (ov) ov.classList.add('active');
    }

    function filterBuyOptions() {
      const outInput = document.getElementById('customOutInput');
      const inSel = document.getElementById('customInSelect');
      const hint = document.getElementById('buyFilterHint');
      if (!outInput || !inSel) return;
      const reqPos = outInput.dataset.pos || '';
      const sellTenths = outInput.dataset.sell ? parseInt(outInput.dataset.sell, 10) : 0;
      const baseBank = {{ base_bank_tenths|default(0) }};
      let stagedDelta = 0;
      if (typeof stagedTransfers !== 'undefined') {
        stagedTransfers.forEach(tr => { stagedDelta += (tr.outSell - tr.inPrice); });
      }
      const maxBudget = baseBank + stagedDelta + sellTenths;
      const sortBy = document.getElementById('buySortSelect')?.value || 'horizon_xpts';
      const minTenths = parseInt(document.getElementById('buyPriceMin')?.value || '0', 10);
      const maxTenths = parseInt(document.getElementById('buyPriceMax')?.value || '9999', 10);
      const query = (document.getElementById('buySearchInput')?.value || '').toLowerCase().trim();
      const affOnly = !!document.getElementById('buyAffordableOnly')?.checked;

      const selectedVal = inSel.value;
      const opts = Array.from(inSel.options).slice(1);
      opts.sort((a, b) => {
        if (sortBy === 'xpts') return parseFloat(b.dataset.xpts || '0') - parseFloat(a.dataset.xpts || '0');
        if (sortBy === 'price_desc') return parseInt(b.dataset.price || '0', 10) - parseInt(a.dataset.price || '0', 10);
        if (sortBy === 'price_asc') return parseInt(a.dataset.price || '0', 10) - parseInt(b.dataset.price || '0', 10);
        if (sortBy === 'name_asc') return (a.dataset.name || '').localeCompare(b.dataset.name || '');
        return parseFloat(b.dataset.hxpts || '0') - parseFloat(a.dataset.hxpts || '0');
      });

      let visibleCount = 0;
      opts.forEach(o => {
        inSel.appendChild(o);
        const price = parseInt(o.dataset.price || '0', 10);
        const hay = `${o.dataset.name || ''} ${o.dataset.team || ''}`.toLowerCase();
        const posOk = !reqPos || o.dataset.pos === reqPos;
        const priceOk = price >= minTenths && price <= maxTenths;
        const searchOk = !query || hay.includes(query);
        const affOk = !affOnly || price <= maxBudget;
        const ok = posOk && priceOk && searchOk && affOk;
        o.hidden = !ok;
        o.disabled = !ok;
        if (ok) visibleCount++;
      });
      if (selectedVal) {
        inSel.value = selectedVal;
        if (inSel.selectedIndex > 0 && inSel.options[inSel.selectedIndex].disabled) {
          inSel.selectedIndex = 0;
        }
      }
      if (hint) {
        const parts = [];
        if (reqPos) parts.push(`${reqPos} only`);
        parts.push(`${visibleCount} shown`);
        if (reqPos || affOnly) parts.push(`max £${(maxBudget / 10).toFixed(1)}m`);
        hint.textContent = `(${parts.join(' • ')})`;
      }
    }
    initDualSlider('buyPriceMin', 'buyPriceMax', 'buyPriceFill', 'buyPriceMinBadge', 'buyPriceMaxBadge', filterBuyOptions);
    filterBuyOptions();

    function updateLineupStatus() {
      const chks = Array.from(document.querySelectorAll('.xi-chk:checked'));
      const counts = {GKP: 0, DEF: 0, MID: 0, FWD: 0};
      chks.forEach(c => { counts[c.dataset.pos] = (counts[c.dataset.pos] || 0) + 1; });
      const total = chks.length;
      const valid = total === 11 && counts.GKP === 1 && counts.DEF >= 3 && counts.MID >= 2 && counts.FWD >= 1;
      const el = document.getElementById('lineupStatus');
      const btn = document.getElementById('applyLineupBtn');
      if (el) {
        el.textContent = `${total}/11 selected (${counts.DEF}-${counts.MID}-${counts.FWD}${counts.GKP !== 1 ? ', GKP=' + counts.GKP : ''})`;
        el.style.color = valid ? 'var(--accent)' : 'var(--danger)';
      }
      if (btn) { btn.disabled = !valid; btn.style.opacity = valid ? '1' : '0.45'; }
    }

    let swapSourcePid = null;
    let swapCount = 0;
    function toggleEditMode() {
      const card = document.getElementById('pitchCard');
      const btn = document.getElementById('editTeamBtn');
      if (!card || !btn) return;
      const active = card.classList.toggle('edit-mode');
      btn.classList.toggle('active', active);
      btn.innerHTML = active ? '&#10003; Done Editing' : '&#9998; Edit Team';
      if (!active) {
        swapSourcePid = null;
        document.querySelectorAll('.player-tile.swap-selected').forEach(t => t.classList.remove('swap-selected'));
      }
    }

    function setCaptainDirect(btn) {
      const tile = btn.closest('.player-tile');
      const pid = tile ? tile.dataset.pid : '';
      const form = document.getElementById('lineupForm');
      if (!form || !pid) return;
      const rad = form.querySelector(`input[name="custom_cap"][value="${pid}"]`);
      if (rad) {
        rad.checked = true;
        applyPendingSwaps();
      }
    }

    function applyPendingSwaps() {
      const form = document.getElementById('lineupForm');
      if (!form) return;
      if (stagedTransfers.length > 0) {
        if (!validateStagedTransfers()) {
          const drawer = document.getElementById('whatIfDrawer');
          if (drawer) { drawer.open = true; drawer.scrollIntoView({ behavior: 'smooth', block: 'center' }); }
          return;
        }
        const prevOut = document.getElementById('existingCustomOut')?.value || '';
        const prevIn = document.getElementById('existingCustomIn')?.value || '';
        const newOut = stagedTransfers.map(t => t.outId).join(',');
        const newIn = stagedTransfers.map(t => t.inId).join(',');
        let outEl = form.querySelector('input[name="custom_out"]');
        if (!outEl) { outEl = document.createElement('input'); outEl.type = 'hidden'; outEl.name = 'custom_out'; form.appendChild(outEl); }
        outEl.value = prevOut ? (prevOut + ',' + newOut) : newOut;
        let inEl = form.querySelector('input[name="custom_in"]');
        if (!inEl) { inEl = document.createElement('input'); inEl.type = 'hidden'; inEl.name = 'custom_in'; form.appendChild(inEl); }
        inEl.value = prevIn ? (prevIn + ',' + newIn) : newIn;
      }
      showLoading();
      form.submit();
    }

    function startSwap(btn) {
      const tile = btn.closest('.player-tile');
      if (!tile) return;
      const pid = tile.dataset.pid;
      const hint = document.getElementById('editHint');
      if (swapSourcePid === null) {
        swapSourcePid = pid;
        tile.classList.add('swap-selected');
        if (hint) {
          hint.style.color = 'var(--def)';
          hint.textContent = 'Now click ⇅ on a second player (starter ↔ bench) to swap them.';
        }
        return;
      }
      if (swapSourcePid === pid) {
        swapSourcePid = null;
        tile.classList.remove('swap-selected');
        if (hint) {
          hint.style.color = 'var(--def)';
          hint.innerHTML = 'Edit Mode: Click <strong>&#8645;</strong> on pairs of players to swap them (multiple swaps allowed), <strong>C</strong> for Captain, or <strong>&times;</strong> to Transfer Out.';
        }
        return;
      }
      const form = document.getElementById('lineupForm');
      const tileA = document.querySelector(`.player-tile[data-pid="${swapSourcePid}"]`);
      const tileB = tile;
      const chkA = form ? form.querySelector(`.xi-chk[value="${swapSourcePid}"]`) : null;
      const chkB = form ? form.querySelector(`.xi-chk[value="${pid}"]`) : null;
      if (!tileA || !tileB || !chkA || !chkB || chkA.checked === chkB.checked) {
        document.querySelectorAll('.player-tile.swap-selected').forEach(t => t.classList.remove('swap-selected'));
        swapSourcePid = null;
        if (hint) {
          hint.textContent = 'Select one Starting XI player and one Bench player to substitute.';
          hint.style.color = 'var(--danger)';
        }
        return;
      }

      chkA.checked = !chkA.checked;
      chkB.checked = !chkB.checked;
      const chks = Array.from(form.querySelectorAll('.xi-chk:checked'));
      const counts = {GKP: 0, DEF: 0, MID: 0, FWD: 0};
      chks.forEach(c => { counts[c.dataset.pos] = (counts[c.dataset.pos] || 0) + 1; });
      const valid = chks.length === 11 && counts.GKP === 1 && counts.DEF >= 3 && counts.MID >= 2 && counts.FWD >= 1;
      if (!valid) {
        chkA.checked = !chkA.checked;
        chkB.checked = !chkB.checked;
        document.querySelectorAll('.player-tile.swap-selected').forEach(t => t.classList.remove('swap-selected'));
        swapSourcePid = null;
        if (hint) {
          hint.textContent = 'Invalid FPL formation (must keep 1 GKP, ≥3 DEF, ≥2 MID, ≥1 FWD).';
          hint.style.color = 'var(--danger)';
        }
        return;
      }

      // Visually swap tileA and tileB in the DOM without reloading the page!
      const parentA = tileA.parentNode;
      const nextA = tileA.nextSibling;
      const parentB = tileB.parentNode;
      const nextB = tileB.nextSibling;
      if (parentA && parentB) {
        parentB.insertBefore(tileA, nextB);
        parentA.insertBefore(tileB, nextA);
        const sA = tileA.dataset.starter;
        tileA.dataset.starter = tileB.dataset.starter;
        tileB.dataset.starter = sA;
        [tileA, tileB].forEach(t => {
          const isStarter = t.dataset.starter === '1';
          const tm = t.dataset.team || '';
          const pr = (parseInt(t.dataset.sell || '0', 10) / 10).toFixed(1);
          const metaEl = t.querySelector('.tile-meta');
          if (metaEl) metaEl.textContent = isStarter ? `£${pr}m` : `${tm} • £${pr}m`;
          const topRight = t.querySelector('.tile-top span:last-child');
          if (topRight && !topRight.classList.contains('cap-badge') && !topRight.classList.contains('vc-badge')) {
            topRight.textContent = isStarter ? tm : 'SUB';
          }
          t.style.width = isStarter ? '' : '136px';
        });
      }
      document.querySelectorAll('.player-tile.swap-selected').forEach(t => t.classList.remove('swap-selected'));
      swapSourcePid = null;
      swapCount += 1;
      updateLineupStatus();

      const applyBtn = document.getElementById('applySwapsBtn');
      const countEl = document.getElementById('swapCount');
      if (applyBtn && countEl) {
        countEl.textContent = String(swapCount);
        applyBtn.style.display = 'inline-block';
      }
      if (hint) {
        hint.style.color = 'var(--accent)';
        hint.textContent = `${swapCount} swap(s) staged on pitch — keep swapping, click ✓ Apply Swaps to recalculate, or ⚡ Optimize Lineup.`;
      }
    }

    const TEAM_KITS = {{ team_kits_json | safe }};
    const TEAM_FDR = {{ team_fdr_json | safe }};

    function buildKitSvgHtml(teamShort, pos) {
      const spec = (pos === 'GKP')
        ? { p: '#10b981', s: '#064e3b', b: '#fef08a', st: 'collar' }
        : (TEAM_KITS[teamShort] || { p: '#334155', s: '#94a3b8', b: '#94a3b8', st: 'solid' });
      let pat = '';
      if (spec.st === 'stripes') {
        pat = `<rect x="12.2" y="6.5" width="2.6" height="21.8" fill="${spec.s}"/><rect x="16.7" y="6.5" width="2.6" height="21.8" fill="${spec.s}"/><rect x="21.2" y="6.5" width="2.6" height="21.8" fill="${spec.s}"/>`;
      } else if (spec.st === 'sleeves') {
        pat = `<path d="M11 3 L10 12 L6 14 L3 7 Z" fill="${spec.s}"/><path d="M25 3 L26 12 L30 14 L33 7 Z" fill="${spec.s}"/>`;
      } else if (spec.st === 'pinstripe') {
        pat = `<rect x="14.2" y="6.8" width="1" height="21.2" fill="${spec.s}" opacity="0.75"/><rect x="20.8" y="6.8" width="1" height="21.2" fill="${spec.s}" opacity="0.75"/>`;
      } else if (spec.st === 'collar') {
        pat = `<path d="M13 4 L18 9.5 L23 4" fill="none" stroke="${spec.s}" stroke-width="2" stroke-linecap="round"/>`;
      }
      return `<svg class="kit-svg" viewBox="0 0 36 32" aria-hidden="true"><path d="M11 3 L14 6 L22 6 L25 3 L33 7 L30 14 L26 12 L26 29 L10 29 L10 12 L6 14 L3 7 Z" fill="${spec.p}" stroke="${spec.b}" stroke-width="1.5" stroke-linejoin="round"/>${pat}</svg>`;
    }

    function renderStagedTransfers() {
      const listEl = document.getElementById('stagedTransfersList');
      const msgEl = document.getElementById('stagedValidationMsg');
      if (!listEl) return;
      if (msgEl) msgEl.style.display = 'none';
      if (stagedTransfers.length === 0) {
        listEl.innerHTML = '';
        return;
      }
      const baseBank = {{ base_bank_tenths|default(0) }};
      let netBank = baseBank;
      const clubCounts = {};
      document.querySelectorAll('.player-tile[data-team]').forEach(t => {
        const tm = t.dataset.team || '';
        if (tm) clubCounts[tm] = (clubCounts[tm] || 0) + 1;
      });
      stagedTransfers.forEach(tr => {
        netBank += (tr.outSell - tr.inPrice);
      });
      const overClubs = Object.entries(clubCounts).filter(([, c]) => c > 3).map(([t, c]) => `${t} (${c}/3)`);
      let html = stagedTransfers.map((tr, idx) => `
        <div style="display:flex; justify-content:space-between; align-items:center; gap:8px; padding:7px 10px; border-radius:9px; background:rgba(15,23,42,0.85); border:1px solid var(--border); font-size:0.78rem;">
          <span><strong style="color:var(--danger);">${escHtml(tr.outName)}</strong> (${escHtml(tr.outTeam)}) &rarr; <strong style="color:var(--accent);">${escHtml(tr.inName)}</strong> (${escHtml(tr.inTeam)})</span>
          <button type="button" onclick="removeStagedTransfer(${idx})" style="background:none; border:none; color:var(--muted); cursor:pointer; font-weight:800;">&times;</button>
        </div>
      `).join('');
      const bankColor = netBank >= 0 ? 'var(--accent)' : 'var(--danger)';
      const clubNote = overClubs.length ? ` &bull; <span style="color:var(--danger);">Club limit: ${overClubs.join(', ')}</span>` : '';
      html += `<div style="font-size:0.76rem; color:var(--muted); padding:2px 4px;">Staged (${stagedTransfers.length}) &bull; Projected Bank: <strong style="color:${bankColor};">&pound;${(netBank / 10).toFixed(1)}m</strong>${clubNote}</div>`;
      listEl.innerHTML = html;
    }

    function removeStagedTransfer(idx) {
      const tr = stagedTransfers[idx];
      if (tr && tr.origHtml) {
        const tile = document.querySelector(`.player-tile[data-pid="${tr.inId}"]`);
        if (tile) {
          tile.innerHTML = tr.origHtml;
          tile.dataset.pid = tr.outId;
          tile.dataset.name = tr.outName;
          tile.dataset.team = tr.outTeam;
          tile.dataset.sell = String(tr.outSell);
          tile.style.borderStyle = '';
          tile.style.borderColor = '';
        }
        const form = document.getElementById('lineupForm');
        const chk = form ? form.querySelector(`.xi-chk[value="${tr.inId}"]`) : null;
        if (chk) chk.value = tr.outId;
        const rad = form ? form.querySelector(`input[name="custom_cap"][value="${tr.inId}"]`) : null;
        if (rad) rad.value = tr.outId;
      }
      stagedTransfers.splice(idx, 1);
      renderStagedTransfers();
    }

    function stageWhatIfTransfer() {
      const outInput = document.getElementById('customOutInput');
      const inSel = document.getElementById('customInSelect');
      const disp = document.getElementById('selectedSellDisplay');
      const msgEl = document.getElementById('stagedValidationMsg');
      if (!outInput || !outInput.value) {
        if (disp) { disp.style.borderColor = 'var(--danger)'; disp.style.color = 'var(--danger)'; }
        return false;
      }
      if (!inSel || !inSel.value) {
        if (msgEl) { msgEl.textContent = 'Select a replacement player to buy.'; msgEl.style.display = 'block'; }
        return false;
      }
      const opt = inSel.options[inSel.selectedIndex];
      const outId = outInput.value;
      const inId = inSel.value;
      if (stagedTransfers.some(t => t.outId === outId || t.inId === inId)) {
        if (msgEl) { msgEl.textContent = 'Player is already in your staged transfers.'; msgEl.style.display = 'block'; }
        return false;
      }
      const inName = opt.dataset.name || opt.textContent.split(' (')[0];
      const inPos = opt.dataset.pos || '';
      const inTeam = opt.dataset.team || '';
      const inPrice = parseInt(opt.dataset.price || '0', 10);
      const inXpts = opt.dataset.xpts || '0.00';

      // Visually swap the player card on the pitch/bench immediately
      const tile = document.querySelector(`.player-tile[data-pid="${outId}"]`);
      const origHtml = tile ? tile.innerHTML : '';
      if (tile) {
        tile.dataset.pid = inId;
        tile.dataset.name = inName;
        tile.dataset.team = inTeam;
        tile.dataset.sell = String(inPrice);
        tile.style.borderStyle = 'dashed';
        tile.style.borderColor = 'var(--accent)';
        const topTeam = tile.querySelector('.tile-top span:last-child');
        if (topTeam && !topTeam.classList.contains('cap-badge') && !topTeam.classList.contains('vc-badge') && !topTeam.textContent.startsWith('#')) {
          topTeam.textContent = inTeam;
        }
        const nameEl = tile.querySelector('.tile-name');
        if (nameEl) { nameEl.textContent = inName; nameEl.title = inName; }
        const metaEl = tile.querySelector('.tile-meta');
        if (metaEl) {
          metaEl.textContent = tile.dataset.starter === '0'
            ? `${inTeam} • £${(inPrice / 10).toFixed(1)}m`
            : `£${(inPrice / 10).toFixed(1)}m`;
        }
        const xptsEl = tile.querySelector('.tile-xpts');
        if (xptsEl) xptsEl.textContent = `${inXpts} xPts`;
        const kitWrap = tile.querySelector('.kit-wrap');
        if (kitWrap) kitWrap.innerHTML = buildKitSvgHtml(inTeam, inPos);
        const fdrStrip = tile.querySelector('.fdr-strip');
        if (fdrStrip) {
          const fxList = TEAM_FDR[inTeam] || [['BGW', 0], ['BGW', 0], ['BGW', 0]];
          fdrStrip.innerHTML = fxList
            .map(([lbl, fdr]) => `<span class="fdr-mini fdr-${fdr}" title="FDR ${fdr}">${lbl}</span>`)
            .join('');
        }
      }
      const lineupForm = document.getElementById('lineupForm');
      const chk = lineupForm ? lineupForm.querySelector(`.xi-chk[value="${outId}"]`) : null;
      if (chk) chk.value = inId;
      const rad = lineupForm ? lineupForm.querySelector(`input[name="custom_cap"][value="${outId}"]`) : null;
      if (rad) rad.value = inId;

      stagedTransfers.push({
        outId,
        outName: outInput.dataset.name || 'Out',
        outPos: outInput.dataset.pos || '',
        outTeam: outInput.dataset.team || '',
        outSell: parseInt(outInput.dataset.sell || '0', 10),
        inId,
        inName,
        inPos,
        inTeam,
        inPrice,
        origHtml,
      });
      outInput.value = '';
      outInput.dataset.pos = '';
      outInput.dataset.team = '';
      outInput.dataset.sell = '0';
      inSel.selectedIndex = 0;
      if (disp) {
        disp.style.borderColor = 'var(--border-strong)';
        disp.style.color = 'var(--muted)';
        disp.innerHTML = 'Click <strong style="color:var(--danger);">&times;</strong> on another player card to stage another transfer, or click <strong>Finalize Transfers</strong>';
      }
      filterBuyOptions();
      renderStagedTransfers();
      return true;
    }

    function validateStagedTransfers() {
      const msgEl = document.getElementById('stagedValidationMsg');
      const clubCounts = {};
      document.querySelectorAll('.player-tile[data-team]').forEach(t => {
        const tm = t.dataset.team || '';
        if (tm) clubCounts[tm] = (clubCounts[tm] || 0) + 1;
      });
      const overClubs = Object.entries(clubCounts).filter(([, c]) => c > 3).map(([t, c]) => `${t} (${c}/3)`);
      if (overClubs.length > 0) {
        if (msgEl) { msgEl.textContent = `Club limit exceeded (max 3 per club): ${overClubs.join(', ')}. Stage another swap out from that club first.`; msgEl.style.display = 'block'; }
        return false;
      }
      return true;
    }

    function submitWhatIfTransfer(form) {
      const outInput = document.getElementById('customOutInput');
      const inSel = document.getElementById('customInSelect');
      const msgEl = document.getElementById('stagedValidationMsg');
      if (outInput && outInput.value && inSel && inSel.value) {
        stageWhatIfTransfer();
      }
      if (stagedTransfers.length === 0) {
        if (msgEl) { msgEl.textContent = 'Stage at least one transfer (click × on a player card and pick a replacement).'; msgEl.style.display = 'block'; }
        return false;
      }
      if (!validateStagedTransfers()) return false;

      const prevOut = document.getElementById('existingCustomOut')?.value || '';
      const prevIn = document.getElementById('existingCustomIn')?.value || '';
      const newOutIds = stagedTransfers.map(t => t.outId).join(',');
      const newInIds = stagedTransfers.map(t => t.inId).join(',');
      outInput.value = prevOut ? (prevOut + ',' + newOutIds) : newOutIds;
      const inHidden = document.createElement('input');
      inHidden.type = 'hidden';
      inHidden.name = 'custom_in';
      inHidden.value = prevIn ? (prevIn + ',' + newInIds) : newInIds;
      if (inSel) inSel.disabled = true;
      form.appendChild(inHidden);
      showLoading();
      return true;
    }

    function clearSelectedSell() {
      const outInput = document.getElementById('customOutInput');
      const disp = document.getElementById('selectedSellDisplay');
      const inSel = document.getElementById('customInSelect');
      if (outInput) {
        outInput.value = '';
        outInput.dataset.name = '';
        outInput.dataset.pos = '';
        outInput.dataset.team = '';
        outInput.dataset.sell = '0';
      }
      if (inSel) inSel.selectedIndex = 0;
      if (disp) {
        disp.style.borderColor = 'var(--border-strong)';
        disp.style.color = 'var(--muted)';
        disp.innerHTML = '<span>Click <strong style="color:var(--danger);">&times;</strong> on any player card on the pitch or bench to select who to sell</span>';
      }
      filterBuyOptions();
    }

    function quickTransferOut(btn) {
      const tile = btn.closest('.player-tile');
      const drawer = document.getElementById('whatIfDrawer');
      const outInput = document.getElementById('customOutInput');
      const disp = document.getElementById('selectedSellDisplay');
      if (!drawer || !outInput || !tile) return;
      const pid = tile.dataset.pid;
      const pName = tile.dataset.name || 'Player';
      const pPos = tile.dataset.pos || '';
      const pTeam = tile.dataset.team || '';
      const pSell = parseInt(tile.dataset.sell || '0', 10);
      drawer.open = true;
      outInput.value = String(pid);
      outInput.dataset.name = pName;
      outInput.dataset.pos = pPos;
      outInput.dataset.team = pTeam;
      outInput.dataset.sell = String(pSell);
      if (disp) {
        disp.style.borderColor = 'var(--accent)';
        disp.style.color = 'var(--text)';
        disp.innerHTML = `<span><strong style="color:var(--danger);">Selling:</strong> <strong>${escHtml(pName)}</strong> (${escHtml(pPos)}, ${escHtml(pTeam)} &bull; &pound;${(pSell / 10).toFixed(1)}m)</span><button type="button" id="clearSellBtn" onclick="clearSelectedSell()" style="background:rgba(244,63,94,0.14); color:#fda4af; border:1px solid rgba(244,63,94,0.4); border-radius:8px; padding:3px 9px; font-size:0.75rem; font-weight:700; cursor:pointer; flex-shrink:0;">&times; Clear</button>`;
      }
      filterBuyOptions();
      drawer.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }

    const scatterData = {{ scatter_json | safe }};
    Plotly.newPlot("scatter-chart", scatterData.data, scatterData.layout, {responsive: true});

    const barData = {{ bar_json | safe }};
    Plotly.newPlot("bar-chart", barData.data, barData.layout, {responsive: true});

    const valueData = {{ value_json | safe }};
    Plotly.newPlot("value-chart", valueData.data, valueData.layout, {responsive: true});

    const diffData = {{ diff_json | safe }};
    Plotly.newPlot("diff-chart", diffData.data, diffData.layout, {responsive: true});

    const priceMoversData = {{ price_movers_json | safe }};
    Plotly.newPlot("price-movers-chart", priceMoversData.data, priceMoversData.layout, {responsive: true});

    const priceTrendData = {{ price_trend_json | safe }};
    Plotly.newPlot("price-trend-chart", priceTrendData.data, priceTrendData.layout, {responsive: true});

    let priceSortCol = 'time';
    let priceSortAsc = true;

    function sortPriceBy(col, thEl) {
      if (priceSortCol === col) {
        priceSortAsc = !priceSortAsc;
      } else {
        priceSortCol = col;
        priceSortAsc = (col === 'name' || col === 'time');
      }
      document.querySelectorAll('#priceChangesTable thead th.sortable-th').forEach(th => {
        th.classList.remove('sort-active');
        const sp = th.querySelector('.sort-arrow');
        if (sp) sp.textContent = '';
      });
      if (thEl) {
        thEl.classList.add('sort-active');
        const sp = thEl.querySelector('.sort-arrow');
        if (sp) sp.textContent = priceSortAsc ? '▲' : '▼';
      }
      filterPriceTable();
    }

    function setPricePosFilter(pos, btn) {
      const inp = document.getElementById('pricePosFilter');
      if (inp) inp.value = pos;
      document.querySelectorAll('#pricePosPills .pos-seg-btn').forEach(b => b.classList.remove('active'));
      if (btn) btn.classList.add('active');
      filterPriceTable();
    }

    function filterPriceTable() {
      const pos = document.getElementById('pricePosFilter')?.value || '';
      const q = (document.getElementById('priceSearchInput')?.value || '').toLowerCase().trim();
      const tbody = document.querySelector('#priceChangesTable tbody');
      if (!tbody) return;
      const rows = Array.from(tbody.querySelectorAll('tr'));
      const dirMult = priceSortAsc ? 1 : -1;
      rows.sort((a, b) => {
        if (priceSortCol === 'name') {
          return dirMult * (a.dataset.name || '').localeCompare(b.dataset.name || '');
        }
        if (priceSortCol === 'target' || priceSortCol === 'prediction') {
          return dirMult * (parseFloat(a.dataset.target || '0') - parseFloat(b.dataset.target || '0'));
        }
        if (priceSortCol === 'price') {
          return dirMult * (parseInt(a.dataset.price || '0', 10) - parseInt(b.dataset.price || '0', 10));
        }
        if (priceSortCol === 'hourly') {
          return dirMult * (parseFloat(a.dataset.hourly || '0') - parseFloat(b.dataset.hourly || '0'));
        }
        const trA = parseInt(a.dataset.timeRank || '9', 10);
        const trB = parseInt(b.dataset.timeRank || '9', 10);
        if (trA !== trB) return dirMult * (trA - trB);
        return parseFloat(b.dataset.absTarget || '0') - parseFloat(a.dataset.absTarget || '0');
      });
      rows.forEach(tr => {
        tbody.appendChild(tr);
        const rPos = tr.dataset.pos || '';
        const name = tr.dataset.name || '';
        const matchPos = !pos || rPos === pos;
        const matchQ = !q || name.includes(q);
        tr.style.display = (matchPos && matchQ) ? '' : 'none';
      });
    }
  </script>
  {% endif %}
  <script>
    function toggleModelInfo(e) {
      if (e) e.stopPropagation();
      const pop = document.getElementById('modelInfoPopover');
      const btn = document.getElementById('modelInfoBtn');
      if (!pop || !btn) return;
      const isOpen = pop.classList.toggle('open');
      btn.classList.toggle('active', isOpen);
      btn.setAttribute('aria-expanded', isOpen ? 'true' : 'false');
    }
    document.addEventListener('click', function(e) {
      const pop = document.getElementById('modelInfoPopover');
      const btn = document.getElementById('modelInfoBtn');
      if (pop && pop.classList.contains('open') && !pop.contains(e.target) && e.target !== btn) {
        pop.classList.remove('open');
        if (btn) { btn.classList.remove('active'); btn.setAttribute('aria-expanded', 'false'); }
      }
    });
  </script>
</body>
</html>
"""


def _get_gw_header_info(
    silver_db: Path, target_gw: int
) -> tuple[int | None, str | None]:
    """Return (current_gw_num, countdown_str) for the upcoming `target_gw` deadline."""
    current_gw_num: int | None = None
    deadline_iso: str | None = None

    with closing(sqlite3.connect(silver_db)) as conn:
        tables = {
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        if "gameweeks" in tables:
            cur = conn.execute(
                "SELECT gameweek FROM gameweeks WHERE is_current = 1 LIMIT 1"
            ).fetchone()
            if cur:
                current_gw_num = int(cur[0])
            nxt = conn.execute(
                "SELECT deadline_time FROM gameweeks WHERE gameweek = ? LIMIT 1",
                (target_gw,),
            ).fetchone()
            if nxt and nxt[0]:
                deadline_iso = str(nxt[0])

        if target_gw > 1:
            current_gw_num = max(current_gw_num or 0, target_gw - 1)

        if deadline_iso is None:
            fx = conn.execute(
                "SELECT MIN(kickoff_time) FROM fixtures WHERE gameweek = ? AND kickoff_time IS NOT NULL",
                (target_gw,),
            ).fetchone()
            if fx and fx[0]:
                ko = datetime.fromisoformat(str(fx[0]).replace("Z", "+00:00"))
                deadline_iso = (ko - timedelta(minutes=90)).isoformat()

    countdown_str: str | None = None
    if deadline_iso:
        try:
            dl = datetime.fromisoformat(deadline_iso.replace("Z", "+00:00"))
            delta = dl - datetime.now(UTC)
            total_sec = int(delta.total_seconds())
            if total_sec <= 0:
                countdown_str = "Passed"
            else:
                days, rem = divmod(total_sec, 86400)
                hours = rem // 3600
                mins = (rem % 3600) // 60
                countdown_str = f"{days}d {hours}h" if days > 0 else f"{hours}h {mins}m"
        except ValueError:
            countdown_str = None

    return current_gw_num, countdown_str


def _fetch_live_manager_context(
    team_id: int,
    current_gw: int,
    proj_df: pd.DataFrame,
    gw1_price_map: dict[int, int] | None = None,
) -> tuple[set[int], dict[int, int], int, int, str, list[dict[str, object]]]:
    """Fetch a manager's live squad, selling prices, bank, team name, and played chips."""
    with FPLClient() as client:
        entry = client.get_entry(team_id)
        picks_payload = client.get_entry_picks(team_id, current_gw)
        transfers = client.get_entry_transfers(team_id)
        history = client.get_entry_history(team_id)
        chips_played = list(history.get("chips", []))
        freehit_last_gw = (
            picks_payload.get("active_chip") == "freehit"
            or any(
                str(c.get("name")) == "freehit" and int(c.get("event") or 0) == current_gw
                for c in chips_played
            )
        ) and current_gw > 1
        if freehit_last_gw:
            picks_payload = client.get_entry_picks(team_id, current_gw - 1)

    sorted_transfers = sorted(transfers, key=lambda x: x.get("time", ""))
    purchase_price_map: dict[int, int] = {}
    for tr in sorted_transfers:
        tr_ev = int(tr.get("event") or 0)
        if tr_ev > current_gw:
            continue
        if freehit_last_gw and tr_ev == current_gw:
            continue
        purchase_price_map[int(tr["element_in"])] = int(tr["element_in_cost"])

    current_price_map = dict(
        zip(
            proj_df["player_id"].astype(int),
            proj_df["now_cost_tenths"].astype(int),
            strict=False,
        )
    )

    squad_ids: set[int] = set()
    selling_prices: dict[int, int] = {}
    for pick in picks_payload.get("picks", []):
        pid = int(pick["element"])
        squad_ids.add(pid)
        now_cost = current_price_map.get(pid, 0)
        purchase_cost = purchase_price_map.get(
            pid, (gw1_price_map or {}).get(pid, now_cost)
        )
        selling_prices[pid] = compute_selling_price_tenths(purchase_cost, now_cost)

    eh = picks_payload.get("entry_history") or {}
    bank_tenths = int(eh.get("bank") or 0)
    total_budget_tenths = int(eh.get("value") or DEFAULT_BUDGET_TENTHS)

    pending_transfers = [tr for tr in sorted_transfers if int(tr.get("event") or 0) > current_gw]
    for tr in pending_transfers:
        out_id = int(tr["element_out"])
        in_id = int(tr["element_in"])
        out_sell = selling_prices.pop(
            out_id,
            int(tr.get("element_out_cost") or current_price_map.get(out_id, 0)),
        )
        in_cost = int(tr.get("element_in_cost") or current_price_map.get(in_id, 0))
        bank_tenths += out_sell - in_cost
        squad_ids.discard(out_id)
        squad_ids.add(in_id)
        now_cost_in = current_price_map.get(in_id, in_cost)
        selling_prices[in_id] = compute_selling_price_tenths(in_cost, now_cost_in)
    if pending_transfers:
        total_budget_tenths = sum(current_price_map.get(pid, 0) for pid in squad_ids) + bank_tenths

    team_name = str(entry.get("name") or f"Team {team_id}")
    return squad_ids, selling_prices, bank_tenths, total_budget_tenths, team_name, chips_played


# (primary_hex, secondary_hex, border_hex, style: solid|stripes|sleeves|pinstripe|collar)
TEAM_KITS: dict[str, tuple[str, str, str, str]] = {
    "ARS": ("#ef0107", "#ffffff", "#ffffff", "sleeves"),     # Red body, white sleeves
    "AVL": ("#670e36", "#95bfe5", "#95bfe5", "sleeves"),     # Claret body, sky-blue sleeves
    "BHA": ("#0057b8", "#ffffff", "#ffffff", "stripes"),     # Blue & white stripes
    "BOU": ("#da291c", "#111827", "#111827", "stripes"),     # Red & black stripes
    "BRE": ("#e30613", "#ffffff", "#111827", "stripes"),     # Red & white stripes, black trim
    "BUR": ("#6c1d45", "#99d6ea", "#99d6ea", "sleeves"),     # Claret & sky-blue sleeves
    "CHE": ("#034694", "#ffffff", "#dba111", "collar"),      # Royal blue, gold/white trim
    "COV": ("#38bdf8", "#0f172a", "#ffffff", "stripes"),     # Sky blue & navy stripes
    "CRY": ("#1b458f", "#c4122e", "#ffffff", "stripes"),     # Blue & red stripes
    "EVE": ("#003399", "#ffffff", "#ffffff", "collar"),      # Everton blue, white collar
    "FUL": ("#ffffff", "#111827", "#cc0000", "sleeves"),     # White body, black sleeves
    "HUL": ("#f59e0b", "#111827", "#111827", "stripes"),     # Amber & black stripes
    "IPS": ("#1d4ed8", "#ffffff", "#ffffff", "pinstripe"),   # Royal blue, white pinstripes
    "LEE": ("#f8fafc", "#facc15", "#1d4ed8", "collar"),      # White, yellow/blue collar
    "LIV": ("#c8102e", "#f6eb61", "#ffffff", "collar"),      # Liverpool red, gold/white trim
    "MCI": ("#6cabdd", "#ffffff", "#1c2c5b", "collar"),      # Sky blue, white/navy trim
    "MUN": ("#da291c", "#111827", "#ffffff", "collar"),      # Man Utd red, black collar
    "NEW": ("#111827", "#ffffff", "#ffffff", "stripes"),     # Black & white stripes
    "NFO": ("#dd0000", "#ffffff", "#ffffff", "pinstripe"),   # Garibaldi red, white pinstripe
    "SOU": ("#d71920", "#ffffff", "#111827", "stripes"),     # Red & white stripes
    "SUN": ("#dc2626", "#ffffff", "#111827", "stripes"),     # Red & white stripes, black trim
    "TOT": ("#f8fafc", "#132257", "#132257", "sleeves"),     # Lilywhite, navy sleeves
    "WHU": ("#7a263a", "#1bb1e7", "#1bb1e7", "sleeves"),     # Claret, sky-blue sleeves
    "WOL": ("#fdb913", "#111827", "#111827", "collar"),      # Old gold, black collar
}


def _kit_design(short_name: object, position: object) -> tuple[str, str, str, str]:
    """Return (primary_hex, secondary_hex, border_hex, style) for a club's jersey."""
    if str(position) == "GKP":
        return ("#10b981", "#064e3b", "#fef08a", "collar")
    return TEAM_KITS.get(
        str(short_name or "").upper(),
        ("#334155", "#94a3b8", "#94a3b8", "solid"),
    )


def _avail_badge(status: object, chance: object) -> str:
    """Return injury/doubt badge string (e.g. '0%', '75%') or '' if fully fit."""
    st = str(status or "a").lower()
    if st in ("i", "s", "u", "n"):
        return "0%"
    if chance is not None and pd.notna(chance):
        try:
            c_int = int(float(chance))
            if 0 <= c_int < 100:
                return f"{c_int}%"
        except (TypeError, ValueError):
            pass
    if st == "d":
        return "75%"
    return ""


def _score_lineup_xpts(
    xi_df: pd.DataFrame, bench_df: pd.DataFrame, active_chip: str | None
) -> float:
    """Compute GW1 projected xPts for a lineup, honoring Triple Captain and Bench Boost."""
    cap_mult = 2.0 if active_chip == "3xc" else 1.0
    total = float(xi_df["xpts"].sum() + cap_mult * xi_df.loc[xi_df["is_captain"], "xpts"].sum())
    if active_chip == "bboost":
        total += float(bench_df["xpts"].sum())
    return total


def _safe_int(raw: str | None, default: int, lo: int, hi: int) -> int:
    """Parse an integer query parameter safely, clamping to [lo, hi]."""
    if not raw:
        return default
    try:
        return max(lo, min(hi, int(raw.strip())))
    except ValueError:
        return default


def create_app(
    silver_db: Path = SILVER_DIR / "fpl.db",
    gold_db: Path = GOLD_DIR / "gold.db",
    model_path: Path = MODELS_DIR / "fpl_xgb_bundle.joblib",
) -> Flask:
    """Create the Flask web application."""
    app = Flask(__name__)
    proj_cache: dict[tuple[str, int, float, float, float], tuple[int, pd.DataFrame]] = {}
    chip_cache: dict[tuple, object] = {}
    opt_bench_cache: dict[tuple, OptimizationResult] = {}
    bootstrap_cache: dict[str, tuple[float, int, dict[int, dict[str, int]]]] = {}

    @app.get("/favicon.ico")
    def favicon() -> tuple[str, int]:
        return "", 204

    @app.errorhandler(Exception)
    def handle_unexpected_error(exc: Exception):
        if isinstance(exc, HTTPException):
            return exc
        app.logger.exception("Unhandled error while serving request: %s", exc)
        err_html = """<!doctype html>
<html lang="en">
<head><meta charset="utf-8" /><title>FPL Squad Studio — Error</title>
<style>
  body { margin:0; min-height:100vh; display:flex; align-items:center; justify-content:center;
         background:#060913; color:#f8fafc; font-family:system-ui,-apple-system,sans-serif; padding:24px; }
  .box { max-width:520px; width:100%; background:#11192d; border:1px solid rgba(244,63,94,0.4);
         border-radius:16px; padding:28px; box-shadow:0 20px 50px rgba(0,0,0,0.5); }
  h1 { margin:0 0 10px 0; font-size:1.25rem; color:#fda4af; }
  p { margin:0 0 18px 0; color:#94a3b8; font-size:0.92rem; line-height:1.5; }
  a { display:inline-block; background:#00ff87; color:#032414; font-weight:800;
      text-decoration:none; padding:10px 18px; border-radius:10px; font-size:0.88rem; }
</style></head>
<body><div class="box">
  <h1>Something went wrong</h1>
  <p>{{ msg }}</p>
  <a href="/">Return to Dashboard</a>
</div></body></html>"""
        return render_template_string(err_html, msg=str(exc) or "Unexpected server error."), 500

    def _get_projections(selected_model: str, horizon: int) -> tuple[str, str, int, pd.DataFrame]:
        use_ml = selected_model == "ml" and model_path.exists() and gold_db.exists()
        resolved_model = "ml" if use_ml else "baseline"
        resolved_label = (
            "AI Predictor (XGB + HGB + Poisson)" if use_ml else "Form & Fixture Formula"
        )
        with closing(sqlite3.connect(silver_db)) as conn:
            live_target_gw = infer_upcoming_gw(conn)
        s_mtime = silver_db.stat().st_mtime if silver_db.exists() else 0.0
        g_mtime = gold_db.stat().st_mtime if (use_ml and gold_db.exists()) else 0.0
        m_mtime = model_path.stat().st_mtime if (use_ml and model_path.exists()) else 0.0
        cache_key = (resolved_model, horizon, live_target_gw, s_mtime, g_mtime, m_mtime)
        if cache_key not in proj_cache:
            if use_ml:
                try:
                    gw, df_proj = project_ml_xpts(
                        silver_db=silver_db,
                        gold_db=gold_db,
                        model_path=model_path,
                        target_gw=live_target_gw,
                        horizon=horizon,
                    )
                except Exception as exc:
                    app.logger.warning("ML projection failed (%s); falling back to baseline.", exc)
                    resolved_model = "baseline"
                    resolved_label = "Form & Fixture Formula"
                    gw, df_proj = project_baseline_xpts(
                        db_path=silver_db, target_gw=live_target_gw, horizon=horizon
                    )
            else:
                gw, df_proj = project_baseline_xpts(
                    db_path=silver_db, target_gw=live_target_gw, horizon=horizon
                )
            proj_cache.clear()
            proj_cache[cache_key] = (gw, df_proj)
        gw, cached_df = proj_cache[cache_key]
        return resolved_model, resolved_label, gw, cached_df.copy()

    @app.get("/")
    def index():
        model = request.args.get("model", "ml" if model_path.exists() else "baseline")
        ft = _safe_int(request.args.get("ft"), 1, 1, 5)
        horizon = _safe_int(request.args.get("horizon"), 3, 1, 6)
        wildcard = request.args.get("wildcard", "0") == "1"
        raw_team_id = request.args.get("team_id", "").strip()
        risk_mode = request.args.get("risk", "balanced")
        if risk_mode not in ("balanced", "safe", "differential"):
            risk_mode = "balanced"
        active_chip = request.args.get("chip", "").strip() or None
        if active_chip not in ("bboost", "3xc", "freehit", "wildcard"):
            active_chip = None
        if active_chip == "wildcard":
            wildcard = True
        use_ml_default = model == "ml" and model_path.exists() and gold_db.exists()
        model_label = (
            "AI Predictor (XGB + HGB + Poisson)"
            if use_ml_default
            else "Form & Fixture Formula"
        )

        if not silver_db.exists():
            return (
                "Database not initialized. Run ingestion and build-silver first.",
                503,
            )

        # If neither a Team ID nor Wildcard mode was submitted, show the blank prompt
        if not raw_team_id and not wildcard:
            with closing(sqlite3.connect(silver_db)) as conn:
                target_gw = infer_upcoming_gw(conn)
            current_gw_num, deadline_countdown = _get_gw_header_info(silver_db, target_gw)
            return render_template_string(
                DASHBOARD_HTML,
                has_data=False,
                target_gw=target_gw,
                current_gw_num=current_gw_num,
                deadline_countdown=deadline_countdown,
                model="ml" if use_ml_default else "baseline",
                model_label=model_label,
                ft=ft,
                horizon=horizon,
                wildcard=False,
                risk_mode=risk_mode,
                active_chip=active_chip,
                used_chips={},
                mode_label="Waiting for FPL Team ID",
                team_id_str="",
                error_msg=None,
            )

        model, model_label, target_gw, proj_df = _get_projections(model, horizon)

        current_squad_ids: set[int] | None = None
        selling_prices: dict[int, int] | None = None
        bank_tenths = 0
        total_budget_tenths = DEFAULT_BUDGET_TENTHS
        cached_team_id: int | None = None
        current_gw_num, deadline_countdown = _get_gw_header_info(silver_db, target_gw)
        live_picks_gw = current_gw_num if current_gw_num is not None else max(1, target_gw - 1)
        cached_gw: int | None = None
        error_msg: str | None = None
        team_label: str | None = None
        chips_played: list[dict[str, object]] = []

        with closing(sqlite3.connect(silver_db)) as conn:
            tables = {
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            teams_df = pd.read_sql("SELECT team_id, short_name FROM teams", conn)
            price_players_df = pd.read_sql(
                "SELECT p.player_id, p.web_name, p.position, p.now_cost_tenths, "
                "COALESCE(p.selected_by_percent, 0.0) AS ownership_pct, "
                "COALESCE(t.short_name, '') AS short_name "
                "FROM players p LEFT JOIN teams t ON p.team_id = t.team_id",
                conn,
            )
            team_short_map = dict(
                zip(teams_df["team_id"].astype(int), teams_df["short_name"], strict=False)
            )
            gw_fx = pd.read_sql(
                "SELECT gameweek, home_team_id, away_team_id, home_difficulty, away_difficulty "
                "FROM fixtures WHERE gameweek IN (?, ?, ?)",
                conn,
                params=(target_gw, target_gw + 1, target_gw + 2),
            )
            if "manager_state" in tables:
                state_df = pd.read_sql("SELECT * FROM manager_state", conn)
                if not state_df.empty:
                    cached_team_id = int(state_df["team_id"].iloc[0])
                    cached_gw = int(state_df["gameweek"].iloc[0])
                    bank_tenths = int(state_df["bank_tenths"].iloc[0])
                    total_budget_tenths = int(state_df["value_tenths"].iloc[0])
                    if "team_name" in state_df.columns and pd.notna(state_df["team_name"].iloc[0]):
                        team_label = str(state_df["team_name"].iloc[0])

            requested_team_id: int | None = None
            if raw_team_id:
                if raw_team_id.isdigit():
                    requested_team_id = int(raw_team_id)
                else:
                    error_msg = f"Invalid FPL Team ID '{raw_team_id}'. Please enter a numeric ID."

            gw1_price_map: dict[int, int] = {}
            if "player_gw_stats" in tables:
                try:
                    gw1_df = pd.read_sql(
                        "SELECT player_id, value_tenths FROM player_gw_stats "
                        "WHERE season = (SELECT MAX(season) FROM player_gw_stats) AND gameweek = 1",
                        conn,
                    )
                    if not gw1_df.empty:
                        gw1_price_map = dict(
                            zip(
                                gw1_df["player_id"].astype(int),
                                gw1_df["value_tenths"].astype(int),
                                strict=False,
                            )
                        )
                except Exception:
                    gw1_price_map = {}

            use_cached_picks = False
            if not wildcard and requested_team_id is not None:
                fh_in_cached_gw = False
                if "manager_chips" in tables:
                    try:
                        fh_row = conn.execute(
                            "SELECT 1 FROM manager_chips WHERE chip_name = 'freehit' AND gameweek = ? LIMIT 1",
                            (live_picks_gw,),
                        ).fetchone()
                        fh_in_cached_gw = fh_row is not None
                    except Exception:
                        fh_in_cached_gw = False
                use_cached_picks = (
                    requested_team_id == cached_team_id
                    and cached_gw == live_picks_gw
                    and "manager_picks" in tables
                    and not fh_in_cached_gw
                )
                if not use_cached_picks:
                    try:
                        (
                            current_squad_ids,
                            selling_prices,
                            bank_tenths,
                            total_budget_tenths,
                            team_name,
                            chips_played,
                        ) = _fetch_live_manager_context(
                            requested_team_id,
                            live_picks_gw,
                            proj_df,
                            gw1_price_map=gw1_price_map,
                        )
                        team_label = team_name
                    except (FPLClientError, Exception) as exc:
                        if requested_team_id == cached_team_id and "manager_picks" in tables:
                            use_cached_picks = True
                        else:
                            error_msg = (
                                f"Could not load FPL Team ID {requested_team_id} from FPL API "
                                f"({exc}). Showing Wildcard / Fresh XI instead."
                            )
                            current_squad_ids = None

                if use_cached_picks:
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
                        if not team_label:
                            team_label = f"Team {requested_team_id}"
                        if "manager_chips" in tables:
                            chips_df = pd.read_sql("SELECT * FROM manager_chips", conn)
                            chips_played = chips_df.to_dict(orient="records")
                        else:
                            try:
                                with FPLClient() as client:
                                    chips_played = list(
                                        client.get_entry_history(requested_team_id).get("chips", [])
                                    )
                            except Exception:
                                chips_played = []

        # Map team_id -> next opponent label (e.g. "ARS (H)") and FDR (1..5)
        # and next 3 GWs fixture strip [(opp_label, fdr), ...]
        team_opp_info: dict[int, tuple[str, int]] = {}
        team_fx_by_gw: dict[tuple[int, int], list[tuple[str, int]]] = {}
        for _, fx in gw_fx.iterrows():
            fx_gw = int(fx["gameweek"])
            h_id = int(fx["home_team_id"])
            a_id = int(fx["away_team_id"])
            h_short = team_short_map.get(a_id, "?")
            a_short = team_short_map.get(h_id, "?")
            h_fdr = int(fx["home_difficulty"] or 3)
            a_fdr = int(fx["away_difficulty"] or 3)
            team_fx_by_gw.setdefault((h_id, fx_gw), []).append((f"{h_short}(H)", h_fdr))
            team_fx_by_gw.setdefault((a_id, fx_gw), []).append((f"{a_short}(A)", a_fdr))
            if fx_gw == target_gw:
                if h_id in team_opp_info:
                    prev_lbl, prev_fdr = team_opp_info[h_id]
                    team_opp_info[h_id] = (f"{prev_lbl}, {h_short} (H)", round((prev_fdr + h_fdr) / 2))
                else:
                    team_opp_info[h_id] = (f"{h_short} (H)", h_fdr)
                if a_id in team_opp_info:
                    prev_lbl, prev_fdr = team_opp_info[a_id]
                    team_opp_info[a_id] = (f"{prev_lbl}, {a_short} (A)", round((prev_fdr + a_fdr) / 2))
                else:
                    team_opp_info[a_id] = (f"{a_short} (A)", a_fdr)

        team_next3_fx: dict[int, list[tuple[str, int]]] = {}
        for tid in team_short_map:
            strip: list[tuple[str, int]] = []
            for g in (target_gw, target_gw + 1, target_gw + 2):
                items = team_fx_by_gw.get((tid, g))
                if items:
                    strip.extend(items[:2])
                else:
                    strip.append(("BGW", 0))
            team_next3_fx[tid] = strip[:3]

        proj_df["opp_label"] = proj_df["team_id"].map(
            lambda tid: team_opp_info.get(int(tid), ("BLANK", 0))[0]
        )
        proj_df["fdr"] = proj_df["team_id"].map(
            lambda tid: team_opp_info.get(int(tid), ("BLANK", 0))[1]
        )
        proj_df["next3_fx"] = proj_df["team_id"].map(
            lambda tid: team_next3_fx.get(int(tid), [("BGW", 0), ("BGW", 0), ("BGW", 0)])
        )
        kit_specs = [
            _kit_design(sn, pos)
            for sn, pos in zip(proj_df["short_name"], proj_df["position"], strict=False)
        ]
        proj_df["kit_primary"] = [ks[0] for ks in kit_specs]
        proj_df["kit_secondary"] = [ks[1] for ks in kit_specs]
        proj_df["kit_border"] = [ks[2] for ks in kit_specs]
        proj_df["kit_style"] = [ks[3] for ks in kit_specs]
        proj_df["avail_badge"] = [
            _avail_badge(st, ch)
            for st, ch in zip(
                proj_df.get("status", pd.Series("a", index=proj_df.index)),
                proj_df.get("chance_of_playing_next_round", pd.Series(None, index=proj_df.index)),
                strict=False,
            )
        ]

        team_id_str = raw_team_id
        used_chips = get_used_chips_in_half(chips_played, target_gw)
        if active_chip and active_chip in used_chips:
            error_msg = (
                f"Chip '{active_chip}' was already played in GW{used_chips[active_chip]} "
                f"and is unavailable until GW20."
            )
            if active_chip == "wildcard":
                wildcard = request.args.get("wildcard", "0") == "1"
            active_chip = None

        try:
            ai_res = solve_fpl_squad(
                proj_df,
                current_squad_ids=current_squad_ids,
                selling_prices_tenths=selling_prices,
                bank_tenths=bank_tenths,
                free_transfers=ft,
                total_budget_tenths=total_budget_tenths,
                active_chip=active_chip,
                risk_mode=risk_mode,
            )
        except (ValueError, RuntimeError) as exc:
            if current_squad_ids is not None:
                error_msg = (
                    f"Could not optimize around your current squad ({exc}). "
                    "Showing Wildcard / Fresh XI instead."
                )
                current_squad_ids = None
                ai_res = solve_fpl_squad(
                    proj_df,
                    current_squad_ids=None,
                    free_transfers=ft,
                    total_budget_tenths=total_budget_tenths,
                    active_chip=active_chip,
                    risk_mode=risk_mode,
                )
            else:
                raise

        # Base squad for What-If transfers: displayed Free Hit / Wildcard XI when active, else owned squad
        use_ai_base = active_chip in ("freehit", "wildcard") or current_squad_ids is None
        if use_ai_base:
            whatif_squad_ids = set(ai_res.squad["player_id"].astype(int).tolist())
            whatif_sell_prices = {
                int(pid): (
                    int(selling_prices[int(pid)])
                    if (
                        current_squad_ids
                        and int(pid) in current_squad_ids
                        and selling_prices
                        and int(pid) in selling_prices
                    )
                    else int(cost)
                )
                for pid, cost in zip(
                    ai_res.squad["player_id"].astype(int),
                    ai_res.squad["now_cost_tenths"].astype(int),
                    strict=False,
                )
            }
            whatif_bank = ai_res.remaining_bank_tenths
        else:
            whatif_squad_ids = set(current_squad_ids)
            whatif_sell_prices = dict(selling_prices or {})
            whatif_bank = bank_tenths

        current_squad_options: list[dict] = []
        owned_df = proj_df[proj_df["player_id"].isin(whatif_squad_ids)].sort_values(
            ["position", "xpts"], ascending=[True, False]
        )
        for d in owned_df.to_dict(orient="records"):
            d["sell_price"] = whatif_sell_prices.get(int(d["player_id"]), int(d["now_cost_tenths"]))
            current_squad_options.append(d)

        unowned_df = proj_df[~proj_df["player_id"].isin(whatif_squad_ids)].sort_values(
            "horizon_xpts", ascending=False
        )
        buy_options = unowned_df.to_dict(orient="records")

        raw_custom_out = request.args.get("custom_out", "").strip()
        raw_custom_in = request.args.get("custom_in", "").strip()
        custom_out_ids = [int(v) for v in raw_custom_out.split(",") if v.strip().isdigit()]
        custom_in_ids = [int(v) for v in raw_custom_in.split(",") if v.strip().isdigit()]
        custom_out = ",".join(str(x) for x in custom_out_ids) if custom_out_ids else None
        custom_in = ",".join(str(x) for x in custom_in_ids) if custom_in_ids else None

        if use_ai_base:
            res = ai_res
        else:
            res = solve_fpl_squad(
                proj_df,
                current_squad_ids=current_squad_ids,
                selling_prices_tenths=selling_prices,
                bank_tenths=bank_tenths,
                free_transfers=0,
                max_transfers=0,
                active_chip=active_chip,
                risk_mode=risk_mode,
            )
        custom_active = False
        ai_net_xpts: float | None = None
        custom_transfers_list: list[dict] = []
        active_bank_tenths = whatif_bank

        if (
            custom_out_ids
            and len(custom_out_ids) == len(custom_in_ids)
        ):
            new_squad_ids = set(whatif_squad_ids)
            new_sell_prices = dict(whatif_sell_prices)
            new_bank = whatif_bank
            pair_rows_out = []
            pair_rows_in = []
            swap_err: str | None = None

            for out_id, in_id in zip(custom_out_ids, custom_in_ids, strict=False):
                p_out_rows = proj_df[proj_df["player_id"] == out_id]
                p_in_rows = proj_df[proj_df["player_id"] == in_id]
                if p_out_rows.empty or p_in_rows.empty:
                    swap_err = "Selected player for custom transfer was not found."
                    break
                if out_id not in new_squad_ids:
                    swap_err = "Player to sell must be in your current 15-man squad."
                    break
                if in_id in new_squad_ids:
                    swap_err = "Player to buy is already in your squad."
                    break
                p_out = p_out_rows.iloc[0]
                p_in = p_in_rows.iloc[0]
                if str(p_out["position"]) != str(p_in["position"]):
                    swap_err = (
                        f"Invalid swap: cannot replace {p_out['web_name']} ({p_out['position']}) "
                        f"with {p_in['web_name']} ({p_in['position']}). Positions must match."
                    )
                    break
                sell_val = new_sell_prices.pop(out_id, int(p_out["now_cost_tenths"]))
                buy_val = int(p_in["now_cost_tenths"])
                new_bank = new_bank + sell_val - buy_val
                new_sell_prices[in_id] = buy_val
                new_squad_ids = (new_squad_ids - {out_id}) | {in_id}
                pair_rows_out.append(p_out)
                pair_rows_in.append(p_in)

            club_counts = proj_df[proj_df["player_id"].isin(new_squad_ids)]["team_id"].value_counts()
            if swap_err:
                error_msg = swap_err
                custom_out = None
                custom_in = None
            elif (club_counts > MAX_PLAYERS_PER_CLUB).any():
                error_msg = f"Club limit exceeded: max {MAX_PLAYERS_PER_CLUB} players allowed per club."
                custom_out = None
                custom_in = None
            else:
                if new_bank < 0:
                    error_msg = f"Warning: Budget exceeded by £{abs(new_bank) / 10:.1f}m (remaining bank: -£{abs(new_bank) / 10:.1f}m)."
                hits_for_custom = (
                    0
                    if (wildcard or active_chip in ("freehit", "wildcard"))
                    else max(0, len(custom_out_ids) - ft)
                )
                out_df_custom = pd.DataFrame(pair_rows_out)
                in_df_custom = pd.DataFrame(pair_rows_in)

                if request.args.get("opt_lineup") == "1":
                    locked_res = solve_fpl_squad(
                        proj_df,
                        current_squad_ids=new_squad_ids,
                        selling_prices_tenths=new_sell_prices,
                        bank_tenths=max(0, new_bank),
                        free_transfers=0,
                        max_transfers=0,
                        risk_mode=risk_mode,
                    )
                else:
                    base_res = (
                        ai_res
                        if use_ai_base
                        else solve_fpl_squad(
                            proj_df,
                            current_squad_ids=current_squad_ids,
                            selling_prices_tenths=selling_prices,
                            bank_tenths=bank_tenths,
                            free_transfers=0,
                            max_transfers=0,
                            risk_mode=risk_mode,
                        )
                    )
                    swapped_xi_ids = set(base_res.starting_xi["player_id"].astype(int).tolist())
                    swapped_cap = base_res.captain_id
                    swapped_vc = base_res.vice_captain_id
                    for out_id, in_id in zip(custom_out_ids, custom_in_ids, strict=False):
                        if out_id in swapped_xi_ids:
                            swapped_xi_ids = (swapped_xi_ids - {out_id}) | {in_id}
                        if swapped_cap == out_id:
                            swapped_cap = in_id
                        if swapped_vc == out_id:
                            swapped_vc = in_id

                    swapped_squad = proj_df[proj_df["player_id"].isin(new_squad_ids)].copy()
                    swapped_squad["in_xi"] = swapped_squad["player_id"].astype(int).isin(swapped_xi_ids)
                    swapped_squad["is_captain"] = swapped_squad["player_id"].astype(int) == swapped_cap
                    swapped_xi = swapped_squad[swapped_squad["in_xi"]].sort_values(
                        ["is_captain", "xpts"], ascending=[False, False]
                    )
                    swapped_bench_raw = swapped_squad[~swapped_squad["in_xi"]]
                    swapped_bench = pd.concat(
                        [
                            swapped_bench_raw[swapped_bench_raw["position"] == "GKP"],
                            swapped_bench_raw[swapped_bench_raw["position"] != "GKP"].sort_values(
                                "xpts", ascending=False
                            ),
                        ],
                        ignore_index=True,
                    )
                    swapped_xi_xpts = _score_lineup_xpts(swapped_xi, swapped_bench, active_chip)
                    swapped_hxpts = (
                        float(swapped_squad["horizon_xpts"].sum())
                        if "horizon_xpts" in swapped_squad.columns
                        else float(swapped_squad["xpts"].sum())
                    )
                    locked_res = OptimizationResult(
                        squad=swapped_squad.reset_index(drop=True),
                        starting_xi=swapped_xi.reset_index(drop=True),
                        bench=swapped_bench,
                        captain_id=swapped_cap,
                        vice_captain_id=swapped_vc,
                        transfers_in=in_df_custom,
                        transfers_out=out_df_custom,
                        hits_taken=hits_for_custom,
                        net_xpts=round(swapped_xi_xpts - 4.0 * hits_for_custom, 2),
                        starting_xi_xpts=round(swapped_xi_xpts, 2),
                        horizon_squad_xpts=round(swapped_hxpts, 2),
                        remaining_bank_tenths=new_bank,
                    )

                custom_net = round(locked_res.starting_xi_xpts - 4.0 * hits_for_custom, 2)
                res = OptimizationResult(
                    squad=locked_res.squad,
                    starting_xi=locked_res.starting_xi,
                    bench=locked_res.bench,
                    captain_id=locked_res.captain_id,
                    vice_captain_id=locked_res.vice_captain_id,
                    transfers_in=in_df_custom,
                    transfers_out=out_df_custom,
                    hits_taken=hits_for_custom,
                    net_xpts=custom_net,
                    starting_xi_xpts=locked_res.starting_xi_xpts,
                    horizon_squad_xpts=locked_res.horizon_squad_xpts,
                    remaining_bank_tenths=new_bank,
                )
                custom_active = True
                ai_net_xpts = ai_res.net_xpts
                active_bank_tenths = new_bank
                custom_transfers_list = [
                    {
                        "position": str(p_out["position"]),
                        "out_name": p_out["web_name"],
                        "out_team": p_out["short_name"],
                        "out_price": p_out["now_cost_tenths"] / 10.0,
                        "out_xpts": p_out["xpts"],
                        "out_hxpts": p_out["horizon_xpts"],
                        "in_name": p_in["web_name"],
                        "in_team": p_in["short_name"],
                        "in_price": p_in["now_cost_tenths"] / 10.0,
                        "in_xpts": p_in["xpts"],
                        "in_hxpts": p_in["horizon_xpts"],
                    }
                    for p_out, p_in in zip(pair_rows_out, pair_rows_in, strict=False)
                ]
                # Refresh What-If dropdown options for subsequent transfers
                current_squad_options = []
                for d in (
                    proj_df[proj_df["player_id"].isin(new_squad_ids)]
                    .sort_values(["position", "xpts"], ascending=[True, False])
                    .to_dict(orient="records")
                ):
                    d["sell_price"] = new_sell_prices.get(int(d["player_id"]), int(d["now_cost_tenths"]))
                    current_squad_options.append(d)
                buy_options = (
                    proj_df[~proj_df["player_id"].isin(new_squad_ids)]
                    .sort_values("horizon_xpts", ascending=False)
                    .to_dict(orient="records")
                )

        # Optional custom lineup / formation / captain override
        raw_xi_ids = [int(v) for v in request.args.getlist("xi") if v.isdigit()]
        raw_cap = request.args.get("custom_cap", "").strip()
        custom_cap_id = int(raw_cap) if raw_cap.isdigit() else None
        manual_xi_active = False

        if raw_xi_ids and not error_msg:
            squad_ids_set = set(res.squad["player_id"].astype(int).tolist())
            selected_xi_set = set(raw_xi_ids)
            if len(raw_xi_ids) != 11 or len(selected_xi_set) != 11:
                error_msg = f"Invalid lineup: selected {len(selected_xi_set)} players (must be exactly 11)."
            elif not selected_xi_set.issubset(squad_ids_set):
                error_msg = "Invalid lineup: one or more selected players are not in your 15-man squad."
            else:
                xi_cand = res.squad[res.squad["player_id"].isin(selected_xi_set)].copy()
                pos_c = xi_cand["position"].value_counts().to_dict()
                if (
                    pos_c.get("GKP", 0) != 1
                    or pos_c.get("DEF", 0) < 3
                    or pos_c.get("MID", 0) < 2
                    or pos_c.get("FWD", 0) < 1
                ):
                    error_msg = (
                        f"Invalid FPL formation ({pos_c.get('DEF', 0)}-{pos_c.get('MID', 0)}-{pos_c.get('FWD', 0)}, "
                        f"GKP={pos_c.get('GKP', 0)}). Must have 1 GKP, >=3 DEF, >=2 MID, >=1 FWD."
                    )
                else:
                    if custom_cap_id is not None and custom_cap_id in selected_xi_set:
                        cap_id = custom_cap_id
                    else:
                        cap_id = int(xi_cand.sort_values("xpts", ascending=False)["player_id"].iloc[0])

                    non_cap = xi_cand[xi_cand["player_id"] != cap_id].sort_values(
                        "xpts", ascending=False
                    )
                    vc_id = int(non_cap["player_id"].iloc[0])

                    xi_cand["in_xi"] = True
                    xi_cand["is_captain"] = xi_cand["player_id"].astype(int) == cap_id
                    xi_cand = xi_cand.sort_values(
                        ["is_captain", "xpts"], ascending=[False, False]
                    ).reset_index(drop=True)

                    bench_cand = res.squad[~res.squad["player_id"].isin(selected_xi_set)].copy()
                    bench_cand["in_xi"] = False
                    bench_cand["is_captain"] = False
                    bench_gkp = bench_cand[bench_cand["position"] == "GKP"]
                    bench_out = bench_cand[bench_cand["position"] != "GKP"].sort_values(
                        "xpts", ascending=False
                    )
                    bench_final = pd.concat([bench_gkp, bench_out], ignore_index=True)

                    new_xi_xpts = _score_lineup_xpts(xi_cand, bench_final, active_chip)
                    new_net_xpts = round(new_xi_xpts - 4.0 * res.hits_taken, 2)
                    if not custom_active:
                        ai_net_xpts = ai_res.net_xpts
                        custom_active = True
                    manual_xi_active = True

                    res = OptimizationResult(
                        squad=res.squad,
                        starting_xi=xi_cand,
                        bench=bench_final,
                        captain_id=cap_id,
                        vice_captain_id=vc_id,
                        transfers_in=res.transfers_in,
                        transfers_out=res.transfers_out,
                        hits_taken=res.hits_taken,
                        net_xpts=new_net_xpts,
                        starting_xi_xpts=round(new_xi_xpts, 2),
                        horizon_squad_xpts=res.horizon_squad_xpts,
                        remaining_bank_tenths=res.remaining_bank_tenths,
                    )

        xi_id_set = set(res.starting_xi["player_id"].astype(int).tolist())
        pos_order = {"GKP": 0, "DEF": 1, "MID": 2, "FWD": 3}
        squad_sorted = res.squad.copy()
        squad_sorted["pos_rank"] = squad_sorted["position"].map(lambda p: pos_order.get(str(p), 9))
        squad_sorted["is_starter"] = squad_sorted["player_id"].astype(int).isin(xi_id_set)
        squad_sorted = squad_sorted.sort_values(
            ["is_starter", "pos_rank", "xpts"], ascending=[False, True, False]
        )
        squad_lineup_rows = squad_sorted.to_dict(orient="records")

        pitch_by_pos: dict[str, list[dict]] = {"GKP": [], "DEF": [], "MID": [], "FWD": []}
        captain_name = ""
        vice_name = ""
        for _, r in res.starting_xi.iterrows():
            pid = int(r["player_id"])
            role = "C" if pid == res.captain_id else ("VC" if pid == res.vice_captain_id else "")
            if role == "C":
                captain_name = str(r["web_name"])
            elif role == "VC":
                vice_name = str(r["web_name"])
            d = r.to_dict()
            d["role"] = role
            pitch_by_pos[str(r["position"])].append(d)

        formation = (
            f"{len(pitch_by_pos['DEF'])}-{len(pitch_by_pos['MID'])}-{len(pitch_by_pos['FWD'])}"
        )

        transfers = custom_transfers_list if custom_active else []
        if not custom_active and not ai_res.transfers_out.empty and not ai_res.transfers_in.empty:
            for pos_name in ("GKP", "DEF", "MID", "FWD"):
                pos_out = ai_res.transfers_out[ai_res.transfers_out["position"] == pos_name].sort_values(
                    "horizon_xpts", ascending=True
                )
                pos_in = ai_res.transfers_in[ai_res.transfers_in["position"] == pos_name].sort_values(
                    "horizon_xpts", ascending=False
                )
                for (_, t_out), (_, t_in) in zip(
                    pos_out.iterrows(), pos_in.iterrows(), strict=False
                ):
                    transfers.append(
                        {
                            "position": pos_name,
                            "out_name": t_out["web_name"],
                            "out_team": t_out["short_name"],
                            "out_price": t_out["now_cost_tenths"] / 10.0,
                            "out_xpts": t_out["xpts"],
                            "out_hxpts": t_out["horizon_xpts"],
                            "in_name": t_in["web_name"],
                            "in_team": t_in["short_name"],
                            "in_price": t_in["now_cost_tenths"] / 10.0,
                            "in_xpts": t_in["xpts"],
                            "in_hxpts": t_in["horizon_xpts"],
                        }
                    )
            transfers.sort(key=lambda tr: tr["in_hxpts"] - tr["out_hxpts"], reverse=True)

        plot_df = proj_df[proj_df["xpts"] > 0.5].copy()
        plot_df["price_m"] = plot_df["now_cost_tenths"] / 10.0
        pos_colors = {
            "MID": "#6366f1",
            "FWD": "#fb7185",
            "DEF": "#34d399",
            "GKP": "#a855f7",
        }
        fig_scatter = go.Figure()
        for pos_name in ["MID", "FWD", "DEF", "GKP"]:
            sub = plot_df[plot_df["position"] == pos_name]
            if sub.empty:
                continue
            hover_labels = [
                f"<b>{r.web_name}</b> ({r.short_name} • {r.position})"
                for r in sub.itertuples(index=False)
            ]
            fig_scatter.add_trace(
                go.Scatter(
                    x=sub["price_m"].tolist(),
                    y=sub["xpts"].tolist(),
                    mode="markers",
                    name=pos_name,
                    text=hover_labels,
                    marker=dict(
                        size=9,
                        opacity=0.85,
                        color=pos_colors[pos_name],
                        line=dict(width=1, color="#0b1120"),
                    ),
                    hovertemplate=(
                        "%{text}<br>"
                        "Price: £%{x:.1f}m<br>"
                        "Projected xPts: <b>%{y:.2f}</b>"
                        "<extra></extra>"
                    ),
                )
            )
        fig_scatter.update_layout(
            template="plotly_dark",
            xaxis_title="Price (£m)",
            yaxis_title="Projected xPts",
            legend_title="Position",
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(11,17,32,0.5)",
            margin=dict(l=40, r=20, t=20, b=40),
        )
        scatter_json = json.dumps(fig_scatter.to_plotly_json(), default=str)

        top12 = proj_df.head(12).iloc[::-1].copy()
        bar_hover = [
            (
                f"<b>{r.web_name}</b> ({r.short_name} &bull; {r.position})<br>"
                f"Price: &pound;{r.now_cost_tenths / 10:.1f}m<br>"
                f"GW{target_gw} xPts: <b>{r.xpts:.2f}</b><br>"
                f"P80 Ceiling: {getattr(r, 'xpts_p80', r.xpts):.2f}<br>"
                f"{horizon}GW xPts: {r.horizon_xpts:.2f}"
            )
            for r in top12.itertuples(index=False)
        ]
        fig_bar = go.Figure(
            go.Bar(
                x=top12["xpts"].astype(float).tolist(),
                y=top12["web_name"].astype(str).tolist(),
                orientation="h",
                marker=dict(
                    color=[pos_colors.get(str(p), "#38bdf8") for p in top12["position"]],
                    line=dict(width=1, color="#0b1120"),
                ),
                text=[f"{v:.2f}" for v in top12["xpts"].astype(float)],
                textposition="outside",
                hovertext=bar_hover,
                hovertemplate="%{hovertext}<extra></extra>",
            )
        )
        fig_bar.update_layout(
            template="plotly_dark",
            xaxis_title="Projected xPts",
            yaxis=dict(title="", type="category"),
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(11,17,32,0.5)",
            margin=dict(l=110, r=30, t=10, b=40),
            showlegend=False,
        )
        bar_json = json.dumps(fig_bar.to_plotly_json(), default=str)

        val_pool = proj_df[proj_df["now_cost_tenths"] > 0].copy()
        val_pool["val_per_m"] = val_pool["xpts"] / (val_pool["now_cost_tenths"] / 10.0)
        top12_val = val_pool.sort_values("val_per_m", ascending=False).head(12).iloc[::-1]
        val_hover = [
            (
                f"<b>{r.web_name}</b> ({r.short_name} &bull; {r.position})<br>"
                f"Price: &pound;{r.now_cost_tenths / 10:.1f}m<br>"
                f"Value: <b>{r.val_per_m:.2f} xPts/&pound;m</b><br>"
                f"GW{target_gw} xPts: {r.xpts:.2f}<br>"
                f"{horizon}GW xPts: {r.horizon_xpts:.2f}"
            )
            for r in top12_val.itertuples(index=False)
        ]
        fig_value = go.Figure(
            go.Bar(
                x=top12_val["val_per_m"].astype(float).tolist(),
                y=top12_val["web_name"].astype(str).tolist(),
                orientation="h",
                marker=dict(
                    color=[pos_colors.get(str(p), "#38bdf8") for p in top12_val["position"]],
                    line=dict(width=1, color="#0b1120"),
                ),
                text=[f"{v:.2f}" for v in top12_val["val_per_m"].astype(float)],
                textposition="outside",
                hovertext=val_hover,
                hovertemplate="%{hovertext}<extra></extra>",
            )
        )
        fig_value.update_layout(
            template="plotly_dark",
            xaxis_title="GW xPts per £m",
            yaxis=dict(title="", type="category"),
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(11,17,32,0.5)",
            margin=dict(l=110, r=30, t=10, b=40),
            showlegend=False,
        )
        value_json = json.dumps(fig_value.to_plotly_json(), default=str)

        fig_diff = go.Figure()
        diff_pool = proj_df[proj_df["xpts"] > 0]
        for pos_name in ("GKP", "DEF", "MID", "FWD"):
            sub = diff_pool[diff_pool["position"] == pos_name]
            if sub.empty:
                continue
            own_vals = (
                sub["ownership_pct"].astype(float).tolist()
                if "ownership_pct" in sub.columns
                else [0.0] * len(sub)
            )
            diff_hover = [
                (
                    f"<b>{r.web_name}</b> ({r.short_name} &bull; {r.position})<br>"
                    f"Ownership: <b>{getattr(r, 'ownership_pct', 0.0):.1f}%</b><br>"
                    f"Price: &pound;{r.now_cost_tenths / 10:.1f}m<br>"
                    f"GW{target_gw} xPts: {r.xpts:.2f}<br>"
                    f"{horizon}GW xPts: <b>{r.horizon_xpts:.2f}</b>"
                )
                for r in sub.itertuples(index=False)
            ]
            fig_diff.add_trace(
                go.Scatter(
                    x=own_vals,
                    y=sub["horizon_xpts"].astype(float).tolist(),
                    mode="markers",
                    name=pos_name,
                    hovertext=diff_hover,
                    marker=dict(
                        size=9,
                        opacity=0.85,
                        color=pos_colors[pos_name],
                        line=dict(width=1, color="#0b1120"),
                    ),
                    hovertemplate="%{hovertext}<extra></extra>",
                )
            )
        fig_diff.add_vline(
            x=15.0,
            line_width=1.5,
            line_dash="dash",
            line_color="rgba(148,163,184,0.55)",
            annotation_text="15% Differential Cutoff",
            annotation_position="top right",
        )
        fig_diff.update_layout(
            template="plotly_dark",
            xaxis_title="Ownership (%)",
            yaxis_title=f"{horizon}GW Projected xPts",
            legend_title="Position",
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(11,17,32,0.5)",
            margin=dict(l=40, r=20, t=20, b=40),
        )
        diff_json = json.dumps(fig_diff.to_plotly_json(), default=str)

        owned_set = set(current_squad_ids or set())
        bs_cache_key = "live" if (requested_team_id is not None and not use_cached_picks) else "bronze"
        cached_bs = bootstrap_cache.get(bs_cache_key)
        now_ts = time.monotonic()
        if cached_bs and (now_ts - cached_bs[0]) < 300.0:
            bs_total_players, bs_elements = cached_bs[1], cached_bs[2]
        else:
            bs_total_players = 10_000_000
            bs_elements = {}
            bs_payload: dict[str, Any] | None = None
            if requested_team_id is not None and not use_cached_picks:
                try:
                    with FPLClient(timeout=3.0, max_retries=1) as client:
                        bs_payload = client.get_bootstrap_static()
                except Exception:
                    bs_payload = None
            if bs_payload is None:
                try:
                    bronze_fpl = silver_db.parent.parent / "bronze" / "fpl"
                    if bronze_fpl.exists():
                        bs_files = sorted(bronze_fpl.glob("**/bootstrap_static.json"))
                        if bs_files:
                            bs_payload = json.loads(bs_files[-1].read_text(encoding="utf-8"))
                except Exception:
                    bs_payload = None
            if bs_payload:
                bs_total_players = int(bs_payload.get("total_players") or 10_000_000)
                for el in bs_payload.get("elements", []):
                    bs_elements[int(el["id"])] = {
                        "now_cost": int(el.get("now_cost") or 0),
                        "transfers_in_event": int(el.get("transfers_in_event") or 0),
                        "transfers_out_event": int(el.get("transfers_out_event") or 0),
                        "cost_change_event": int(el.get("cost_change_event") or 0),
                        "cost_change_start": int(el.get("cost_change_start") or 0),
                    }
            bootstrap_cache[bs_cache_key] = (now_ts, bs_total_players, bs_elements)

        rise_threshold = max(50_000, int(0.015 * bs_total_players))
        price_rows: list[dict[str, object]] = []
        for r in price_players_df.itertuples(index=False):
            pid = int(r.player_id)
            el_info = bs_elements.get(pid, {})
            now_t = int(el_info.get("now_cost") or r.now_cost_tenths)
            tr_in = int(el_info.get("transfers_in_event", 0))
            tr_out = int(el_info.get("transfers_out_event", 0))
            net_tr = tr_in - tr_out
            gw_delta = int(el_info.get("cost_change_event", 0))
            own_pct = float(getattr(r, "ownership_pct", 0.0) or 0.0)
            owners_est = max(1, int((own_pct / 100.0) * bs_total_players))
            fall_threshold = max(40_000, int(0.10 * owners_est))

            if net_tr >= 0:
                eff_net = max(0, net_tr - max(0, gw_delta) * rise_threshold)
                target_pct = round(100.0 * eff_net / rise_threshold, 1)
            else:
                eff_out = max(0, abs(net_tr) - max(0, -gw_delta) * fall_threshold)
                target_pct = round(-100.0 * eff_out / fall_threshold, 1)

            abs_tgt = abs(target_pct)
            hourly_pct = round(target_pct / 24.0, 2)
            bar_width_pct = int(round(max(0.0, min(100.0, abs_tgt))))

            if abs_tgt >= 95.0 or (abs_tgt >= 50.0 and abs(hourly_pct) >= 3.0):
                change_time, time_rank = "Tonight", 1
            elif abs_tgt >= 65.0:
                change_time, time_rank = "Tomorrow", 2
            elif abs_tgt >= 30.0:
                change_time, time_rank = "2+ days", 3
            else:
                change_time, time_rank = "Unlikely", 4

            if target_pct >= 95.0:
                s_lbl, s_col, s_bg, s_bd = "Rising Tonight", "#00ff87", "rgba(0,255,135,0.16)", "rgba(0,255,135,0.4)"
            elif target_pct >= 70.0:
                s_lbl, s_col, s_bg, s_bd = "Watch Rise", "#38bdf8", "rgba(56,189,248,0.16)", "rgba(56,189,248,0.4)"
            elif target_pct <= -95.0:
                s_lbl, s_col, s_bg, s_bd = "Falling Tonight", "#f43f5e", "rgba(244,63,94,0.16)", "rgba(244,63,94,0.4)"
            elif target_pct <= -70.0:
                s_lbl, s_col, s_bg, s_bd = "Watch Fall", "#f59e0b", "rgba(245,158,11,0.16)", "rgba(245,158,11,0.4)"
            else:
                s_lbl, s_col, s_bg, s_bd = "Stable", "#94a3b8", "rgba(148,163,184,0.10)", "rgba(148,163,184,0.25)"

            price_rows.append(
                {
                    "player_id": pid,
                    "web_name": str(r.web_name),
                    "short_name": str(r.short_name),
                    "position": str(r.position),
                    "is_owned": pid in owned_set,
                    "now_cost_tenths": now_t,
                    "cost_change_event": gw_delta,
                    "transfers_in_event": tr_in,
                    "transfers_out_event": tr_out,
                    "net_transfers": net_tr,
                    "ownership_pct": own_pct,
                    "target_pct": target_pct,
                    "abs_target_pct": abs_tgt,
                    "bar_width_pct": bar_width_pct,
                    "hourly_pct": hourly_pct,
                    "change_time": change_time,
                    "time_rank": time_rank,
                    "status_label": s_lbl,
                    "status_color": s_col,
                    "status_bg": s_bg,
                    "status_border": s_bd,
                }
            )
        price_rows.sort(
            key=lambda d: (
                int(d["time_rank"]),
                -float(d["target_pct"]) if float(d["target_pct"]) >= 0 else 1000.0 - float(d["abs_target_pct"]),
                -abs(int(d["net_transfers"])),
            ),
        )

        rising_tonight = [d for d in price_rows if float(d["target_pct"]) >= 95.0]
        falling_tonight = [d for d in price_rows if float(d["target_pct"]) <= -95.0]
        top_riser = max(price_rows, key=lambda d: float(d["target_pct"])) if price_rows else None
        if top_riser and int(top_riser["net_transfers"]) <= 0:
            top_riser = None
        top_faller = min(price_rows, key=lambda d: float(d["target_pct"])) if price_rows else None
        if top_faller and int(top_faller["net_transfers"]) >= 0:
            top_faller = None
        price_summary = {
            "rising_tonight_count": len(rising_tonight),
            "falling_tonight_count": len(falling_tonight),
            "top_riser_sub": (
                f"Top: {top_riser['web_name']} ({float(top_riser['target_pct']):+.1f}%, {int(top_riser['net_transfers']):+,} net)"
                if top_riser
                else "No net transfer risers"
            ),
            "top_faller_sub": (
                f"Top: {top_faller['web_name']} ({float(top_faller['target_pct']):+.1f}%, {int(top_faller['net_transfers']):+,} net)"
                if top_faller
                else "No net transfer fallers"
            ),
            "gw_risers": sum(1 for d in price_rows if int(d["cost_change_event"]) > 0),
            "gw_fallers": sum(1 for d in price_rows if int(d["cost_change_event"]) < 0),
            "owned_watch_count": sum(
                1 for d in price_rows if bool(d["is_owned"]) and abs(float(d["target_pct"])) >= 70.0
            ),
        }

        top_net_in = sorted(
            [d for d in price_rows if int(d["net_transfers"]) > 0],
            key=lambda d: int(d["net_transfers"]),
            reverse=True,
        )[:10]
        top_net_out = sorted(
            [d for d in price_rows if int(d["net_transfers"]) < 0],
            key=lambda d: int(d["net_transfers"]),
        )[:10]
        movers_list = list(reversed(top_net_out)) + list(reversed(top_net_in))
        movers_hover = [
            (
                f"<b>{d['web_name']}</b> ({d['short_name']} &bull; {d['position']})<br>"
                f"In: {int(d['transfers_in_event']):,} | Out: {int(d['transfers_out_event']):,}<br>"
                f"Net: <b>{int(d['net_transfers']):+,}</b><br>"
                f"Target: <b>{float(d['target_pct']):+.1f}%</b> ({d['status_label']})"
            )
            for d in movers_list
        ]
        fig_movers = go.Figure(
            go.Bar(
                x=[int(d["net_transfers"]) for d in movers_list],
                y=[f"{d['web_name']} ({d['short_name']})" for d in movers_list],
                orientation="h",
                marker=dict(
                    color=[
                        "#00ff87" if int(d["net_transfers"]) > 0 else "#f43f5e"
                        for d in movers_list
                    ],
                    line=dict(width=1, color="#0b1120"),
                ),
                text=[f"{int(d['net_transfers']):+,}" for d in movers_list],
                textposition="outside",
                hovertext=movers_hover,
                hovertemplate="%{hovertext}<extra></extra>",
            )
        )
        fig_movers.add_vline(x=0, line_width=1, line_color="rgba(148,163,184,0.5)")
        fig_movers.update_layout(
            template="plotly_dark",
            xaxis_title="Net Transfers (GW)",
            yaxis=dict(title="", type="category"),
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(11,17,32,0.5)",
            margin=dict(l=130, r=50, t=10, b=40),
            showlegend=False,
        )
        price_movers_json = json.dumps(fig_movers.to_plotly_json(), default=str)

        fig_trend = go.Figure()
        for pos_name in ("GKP", "DEF", "MID", "FWD"):
            sub_p = [d for d in price_rows if d["position"] == pos_name and int(d["net_transfers"]) != 0]
            if not sub_p:
                continue
            fig_trend.add_trace(
                go.Scatter(
                    x=[float(d["ownership_pct"]) for d in sub_p],
                    y=[max(-160.0, min(160.0, float(d["target_pct"]))) for d in sub_p],
                    mode="markers",
                    name=pos_name,
                    marker=dict(
                        size=9,
                        opacity=0.85,
                        color=pos_colors[pos_name],
                        line=dict(width=1, color="#0b1120"),
                    ),
                    hovertext=[
                        (
                            f"<b>{d['web_name']}</b> ({d['short_name']} &bull; {d['position']})<br>"
                            f"Price: &pound;{int(d['now_cost_tenths']) / 10:.1f}m<br>"
                            f"Ownership: {float(d['ownership_pct']):.1f}%<br>"
                            f"Net Transfers: {int(d['net_transfers']):+,}<br>"
                            f"Target: <b>{float(d['target_pct']):+.1f}%</b> ({d['status_label']})"
                        )
                        for d in sub_p
                    ],
                    hovertemplate="%{hovertext}<extra></extra>",
                )
            )
        fig_trend.add_hline(y=100, line_width=1.5, line_dash="dash", line_color="rgba(0,255,135,0.65)", annotation_text="+100% Rise Threshold", annotation_position="top right")
        fig_trend.add_hline(y=-100, line_width=1.5, line_dash="dash", line_color="rgba(244,63,94,0.65)", annotation_text="-100% Fall Threshold", annotation_position="bottom right")
        fig_trend.update_layout(
            template="plotly_dark",
            xaxis_title="Ownership (%)",
            yaxis_title="Price Change Target (%)",
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(11,17,32,0.5)",
            margin=dict(l=50, r=20, t=20, b=40),
            legend_title="Position",
        )
        price_trend_json = json.dumps(fig_trend.to_plotly_json(), default=str)

        explorer_df = proj_df.head(100).copy()
        explorer_df["val_per_m"] = explorer_df["xpts"] / (explorer_df["now_cost_tenths"] / 10.0)

        s_mtime = silver_db.stat().st_mtime if silver_db.exists() else 0.0
        g_mtime = gold_db.stat().st_mtime if (model == "ml" and gold_db.exists()) else 0.0
        m_mtime = model_path.stat().st_mtime if (model == "ml" and model_path.exists()) else 0.0
        chip_key = (
            model,
            target_gw,
            frozenset(current_squad_ids) if current_squad_ids else None,
            total_budget_tenths,
            tuple(sorted(used_chips.items())),
            s_mtime,
            g_mtime,
            m_mtime,
        )
        if chip_key not in chip_cache:
            if len(chip_cache) > 16:
                chip_cache.clear()
            chip_cache[chip_key] = analyze_chip_timing(
                silver_db=silver_db,
                gold_db=gold_db,
                model_path=model_path,
                current_squad_ids=current_squad_ids,
                total_budget_tenths=total_budget_tenths,
                start_gw=target_gw,
                lookahead_gws=6,
                use_ml=(model == "ml"),
                used_chips=used_chips,
            )
        chip_plan = chip_cache[chip_key]

        bench_key = (model, target_gw, horizon, total_budget_tenths, risk_mode, s_mtime, g_mtime, m_mtime)
        if bench_key not in opt_bench_cache:
            if len(opt_bench_cache) > 16:
                opt_bench_cache.clear()
            opt_bench_cache[bench_key] = solve_fpl_squad(
                proj_df,
                total_budget_tenths=total_budget_tenths,
                risk_mode=risk_mode,
            )
        opt_res = opt_bench_cache[bench_key]

        if custom_active or manual_xi_active:
            rated_res = res
        elif active_chip in ("freehit", "wildcard") or current_squad_ids is None:
            rated_res = ai_res
        else:
            rated_res = solve_fpl_squad(
                proj_df,
                current_squad_ids=current_squad_ids,
                free_transfers=0,
                max_transfers=0,
                risk_mode=risk_mode,
            )

        if horizon == 1:
            cur_val, opt_val = rated_res.starting_xi_xpts, opt_res.starting_xi_xpts
        else:
            cur_val, opt_val = rated_res.horizon_squad_xpts, opt_res.horizon_squad_xpts
        squad_rating_pct = (
            int(round(max(0.0, min(100.0, (cur_val / opt_val) * 100.0))))
            if opt_val > 0
            else 100
        )

        max_affordable_tenths = (
            bank_tenths
            + max((d["sell_price"] for d in current_squad_options), default=0)
            if current_squad_options
            else int(proj_df["now_cost_tenths"].max()) if not proj_df.empty else 150
        )
        min_price_tenths = int(proj_df["now_cost_tenths"].min()) if not proj_df.empty else 38
        max_price_tenths = int(proj_df["now_cost_tenths"].max()) if not proj_df.empty else 157

        team_kits_payload = {
            k: {"p": v[0], "s": v[1], "b": v[2], "st": v[3]}
            for k, v in TEAM_KITS.items()
        }
        team_fdr_payload = {
            team_short_map[tid]: fx_list
            for tid, fx_list in team_next3_fx.items()
            if tid in team_short_map
        }

        return render_template_string(
            DASHBOARD_HTML,
            has_data=True,
            team_kits_json=json.dumps(team_kits_payload),
            team_fdr_json=json.dumps(team_fdr_payload),
            squad_rating_pct=squad_rating_pct,
            max_affordable_tenths=max_affordable_tenths,
            min_price_tenths=min_price_tenths,
            max_price_tenths=max_price_tenths,
            target_gw=target_gw,
            current_gw_num=current_gw_num,
            deadline_countdown=deadline_countdown,
            model=model,
            model_label=model_label,
            ft=ft,
            horizon=horizon,
            wildcard=wildcard,
            risk_mode=risk_mode,
            active_chip=active_chip,
            used_chips=used_chips,
            chip_plan=chip_plan,
            chip_rows=chip_plan.gw_table.to_dict(orient="records"),
            mode_label=(
                "Wildcard / Fresh XI"
                if current_squad_ids is None
                else (team_label or "My Squad (Transfers)")
            ),
            team_id_str=team_id_str,
            error_msg=error_msg,
            base_bank_tenths=active_bank_tenths,
            custom_active=custom_active,
            manual_xi_active=manual_xi_active,
            ai_net_xpts=ai_net_xpts,
            custom_out=custom_out,
            custom_in=custom_in,
            current_squad_options=current_squad_options,
            buy_options=buy_options,
            squad_lineup_rows=squad_lineup_rows,
            res=res,
            captain_name=captain_name,
            vice_name=vice_name,
            formation=formation,
            pitch_by_pos=pitch_by_pos,
            transfers=transfers,
            bench_rows=res.bench.to_dict(orient="records"),
            explorer_rows=explorer_df.to_dict(orient="records"),
            scatter_json=scatter_json,
            bar_json=bar_json,
            value_json=value_json,
            diff_json=diff_json,
            price_summary=price_summary,
            price_rows=price_rows,
            price_movers_json=price_movers_json,
            price_trend_json=price_trend_json,
        )

    return app
