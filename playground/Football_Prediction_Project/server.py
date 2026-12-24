# -*- coding: utf-8 -*-
"""
Smart Football Predictor Flask web server.
Serves upcoming 2026-27 Premier League match predictions grouped by Gameweek.
"""

import os
import pickle
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock, Timer
import webbrowser

from flask import Flask, jsonify, render_template

BASE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_DIR
SUPPORTING_DIR = PROJECT_DIR / 'supporting files'

app = Flask(
    __name__,
    static_folder=str(SUPPORTING_DIR / 'static'),
    template_folder=str(SUPPORTING_DIR / 'templates'),
    static_url_path='/static',
)

MAX_DISPLAY_GAMES = 50
MAX_ADDITIONAL_DISPLAY_GAMES = 5

_data_lock = Lock()
_refresh_lock = Lock()
_RAW_PREDICTIONS = None
additional_stats_dict = {}
iterator2 = range(0)
last_updated = ''
last_updated_utc = ''
_cache = {'date': None, 'pl_pred': None, 'gameweeks': None}


def _ordinal_date(dt):
    """Format a datetime/date as '29th Nov, 2026'."""
    day = dt.day
    suffix = 'th' if 11 <= day <= 13 else {1: 'st', 2: 'nd', 3: 'rd'}.get(day % 10, 'th')
    return f"{day}{suffix} {dt.strftime('%b, %Y')}"


def fmt_date(date_str):
    """Format YYYY-MM-DD strings as '29th Nov, 2026' for display."""
    return _ordinal_date(datetime.strptime(date_str, '%Y-%m-%d'))


def fmt_utc_timestamp(dt):
    """Format a datetime in UTC as fallback before client-side local conversion."""
    dt_utc = dt.astimezone(timezone.utc)
    return f"{_ordinal_date(dt_utc)} at {dt_utc.strftime('%I:%M %p UTC')}"


def load_data():
    """Load pickled predictions and team form stats into memory and reset the day cache."""
    global _RAW_PREDICTIONS, additional_stats_dict, iterator2, last_updated, last_updated_utc
    pred_path = SUPPORTING_DIR / 'predictions' / 'pl_predictions.csv'
    with open(pred_path, 'rb') as f:
        raw_pred = pickle.load(f)
    with open(SUPPORTING_DIR / 'prem_clean_fixtures_and_dataframes' / '2019_2020_2021_2022_2023_2024_additional_stats_dict.txt', 'rb') as f:
        stats_dict = pickle.load(f)

    ts_file = SUPPORTING_DIR / 'predictions' / 'last_updated.txt'
    if ts_file.exists():
        dt = datetime.fromisoformat(ts_file.read_text(encoding='utf-8').strip())
    else:
        dt = datetime.fromtimestamp(pred_path.stat().st_mtime, tz=timezone.utc)
    dt_utc = dt.astimezone(timezone.utc)

    min_len = min((len(df) for df in stats_dict.values()), default=0)
    with _data_lock:
        _RAW_PREDICTIONS = raw_pred
        additional_stats_dict = stats_dict
        iterator2 = range(min(MAX_ADDITIONAL_DISPLAY_GAMES, min_len))
        last_updated = fmt_utc_timestamp(dt_utc)
        last_updated_utc = dt_utc.isoformat()
        _cache['date'] = None
        _cache['pl_pred'] = None
        _cache['gameweeks'] = None


load_data()


def get_display_data():
    """Return upcoming predictions and Gameweek groups, cached per UTC calendar day."""
    today_utc = datetime.now(timezone.utc).strftime('%Y-%m-%d')
    with _data_lock:
        if _cache['date'] == today_utc and _cache['pl_pred'] is not None:
            return _cache['pl_pred'], _cache['gameweeks'], iterator2, additional_stats_dict

        df = _RAW_PREDICTIONS
        if not df.empty:
            df = df[df['Game Date'] >= today_utc].iloc[:MAX_DISPLAY_GAMES].reset_index(drop=True)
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

        _cache['date'] = today_utc
        _cache['pl_pred'] = df
        _cache['gameweeks'] = gameweeks
        return df, gameweeks, iterator2, additional_stats_dict


@app.route('/')
def pass_game_1():
    pl_pred_display, gameweeks, form_iter, stats_dict = get_display_data()
    return render_template('index.html',
                           pl_pred=pl_pred_display,
                           gameweeks=gameweeks,
                           iterator2=form_iter,
                           additional_stats_dict=stats_dict,
                           last_updated=last_updated,
                           last_updated_utc=last_updated_utc)


@app.route('/refresh', methods=['POST'])
def refresh_predictions():
    """Run live_2026_pipeline.py and reload updated predictions into memory."""
    if not _refresh_lock.acquire(blocking=False):
        return jsonify({'status': 'error', 'message': 'Refresh is already in progress.'}), 409

    try:
        pipeline_path = PROJECT_DIR / 'live_2026_pipeline.py'
        result = subprocess.run(
            [sys.executable, str(pipeline_path)],
            cwd=str(PROJECT_DIR),
            capture_output=True,
            text=True,
            timeout=180,
        )
        if result.returncode != 0:
            err_msg = (result.stderr or result.stdout or 'Pipeline failed').strip().splitlines()[-1]
            return jsonify({'status': 'error', 'message': err_msg}), 500

        load_data()
        return jsonify({'status': 'ok', 'message': 'Predictions updated.'}), 200
    except subprocess.TimeoutExpired:
        return jsonify({'status': 'error', 'message': 'Pipeline timed out after 180s.'}), 504
    except Exception as exc:
        return jsonify({'status': 'error', 'message': str(exc)}), 500
    finally:
        _refresh_lock.release()


@app.route('/health')
def health():
    return jsonify({'status': 'ok'}), 200


if __name__ == '__main__':
    if '--no-browser' not in sys.argv and not os.environ.get('NO_BROWSER') and not os.environ.get('WERKZEUG_RUN_MAIN'):
        Timer(1.0, webbrowser.open, args=['http://127.0.0.1:5000/']).start()
    app.run(host='127.0.0.1', port=5000)
