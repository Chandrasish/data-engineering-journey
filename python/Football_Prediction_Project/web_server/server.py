# -*- coding: utf-8 -*-
"""
Smart Football Predictor Flask web server.
Serves upcoming 2026-27 Premier League match predictions grouped by Gameweek.
"""

import os
import pickle
import sys
from datetime import datetime
from pathlib import Path
from threading import Timer
from zoneinfo import ZoneInfo
import webbrowser

from flask import Flask, jsonify, render_template
import pandas as pd

app = Flask(__name__, static_url_path='/static')

BASE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_DIR.parent
IST = ZoneInfo('Asia/Kolkata')

_PRED_PATH = PROJECT_DIR / 'predictions' / 'pl_predictions.csv'
_STATS_PATH = PROJECT_DIR / 'prem_clean_fixtures_and_dataframes' / '2019_2020_2021_2022_2023_2024_additional_stats_dict.txt'

if _PRED_PATH.exists():
    with open(_PRED_PATH, 'rb') as f:
        _RAW_PREDICTIONS = pickle.load(f)
else:
    _RAW_PREDICTIONS = pd.DataFrame()

if _STATS_PATH.exists():
    with open(_STATS_PATH, 'rb') as f:
        additional_stats_dict = pickle.load(f)
else:
    additional_stats_dict = {}

MAX_DISPLAY_GAMES = 50
MAX_ADDITIONAL_DISPLAY_GAMES = 5
_min_len = min((len(df) for df in additional_stats_dict.values()), default=0)
iterator2 = range(min(MAX_ADDITIONAL_DISPLAY_GAMES, _min_len))

_cache = {'date': None, 'pl_pred': None, 'gameweeks': None}


def fmt_date(date_str):
    """Format YYYY-MM-DD strings as '29th Nov, 2026' for display."""
    dt = datetime.strptime(date_str, '%Y-%m-%d')
    day = dt.day
    suffix = 'th' if 11 <= day <= 13 else {1: 'st', 2: 'nd', 3: 'rd'}.get(day % 10, 'th')
    return f"{day}{suffix} {dt.strftime('%b, %Y')}"


def get_display_data():
    """Return upcoming predictions and Gameweek groups, cached per IST calendar day."""
    today_ist = datetime.now(IST).strftime('%Y-%m-%d')
    if _cache['date'] == today_ist and _cache['pl_pred'] is not None:
        return _cache['pl_pred'], _cache['gameweeks']

    df = _RAW_PREDICTIONS
    if not df.empty:
        df = df[df['Game Date'] >= today_ist].iloc[:MAX_DISPLAY_GAMES].reset_index(drop=True)
    else:
        df = df.copy()

    gameweeks = []
    if not df.empty:
        if 'Matchday' in df.columns and df['Matchday'].notna().any():
            for md, group in df.groupby('Matchday', sort=False):
                min_d = group['Game Date'].min()
                max_d = group['Game Date'].max()
                gameweeks.append({
                    'label': f'Gameweek {int(md)}',
                    'indices': group.index.tolist(),
                    'date_range': f'{fmt_date(min_d)} to {fmt_date(max_d)}' if min_d != max_d else fmt_date(min_d),
                })
        else:
            gameweeks.append({
                'label': 'Upcoming Fixtures',
                'indices': df.index.tolist(),
                'date_range': '',
            })
        df['Game Date'] = df['Game Date'].apply(fmt_date)

    _cache['date'] = today_ist
    _cache['pl_pred'] = df
    _cache['gameweeks'] = gameweeks
    return df, gameweeks


@app.route('/')
def pass_game_1():
    pl_pred_display, gameweeks = get_display_data()
    return render_template('index.html',
                           pl_pred=pl_pred_display,
                           gameweeks=gameweeks,
                           iterator2=iterator2,
                           additional_stats_dict=additional_stats_dict)


@app.route('/health')
def health():
    return jsonify({'status': 'ok'}), 200


if __name__ == '__main__':
    if '--no-browser' not in sys.argv and not os.environ.get('NO_BROWSER') and not os.environ.get('WERKZEUG_RUN_MAIN'):
        Timer(1.0, webbrowser.open, args=['http://127.0.0.1:5000/']).start()
    app.run(host='127.0.0.1', port=5000)
