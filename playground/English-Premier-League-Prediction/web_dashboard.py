import os
import sys

_SUPPORTING_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'supporting files')
if _SUPPORTING_DIR not in sys.path:
    sys.path.insert(0, _SUPPORTING_DIR)

from run_pipeline import magic
from flask import Flask, request, Response
import sqlite3
import json
import threading
import webbrowser
from config import CURRENT_YEAR, DATABASE_PATH
import datetime

app = Flask(__name__)
database_path = DATABASE_PATH
_refresh_lock = threading.Lock()
_refresh_running = False


def _json_response(payload, status=200):
    response = Response(json.dumps(payload), status=status, mimetype='application/json')
    response.headers['Access-Control-Allow-Origin'] = '*'
    return response


@app.route('/')
def index():
    html = """
    <!DOCTYPE html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>EPL 2026–2027 Match Prediction Dashboard</title>
        <link rel="icon" type="image/svg+xml" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'%3E%3Ccircle cx='32' cy='32' r='30' fill='%2338bdf8'/%3E%3Ccircle cx='32' cy='32' r='26' fill='%23ffffff'/%3E%3Cpolygon points='32,16 43,24 39,37 25,37 21,24' fill='%230f172a'/%3E%3Cpolygon points='32,6 24,12 32,16 40,12' fill='%230f172a'/%3E%3Cpolygon points='56,24 48,20 43,24 47,33 56,33' fill='%230f172a'/%3E%3Cpolygon points='8,24 16,20 21,24 17,33 8,33' fill='%230f172a'/%3E%3Cpolygon points='20,53 25,44 20,37 12,42 15,50' fill='%230f172a'/%3E%3Cpolygon points='44,53 39,44 44,37 52,42 49,50' fill='%230f172a'/%3E%3C/svg%3E">
        <style>
            * { box-sizing: border-box; }
            body {
                font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
                background: #0f172a;
                color: #f8fafc;
                margin: 0;
                padding: 2rem 1rem;
            }
            .container { max-width: 1050px; margin: 0 auto; }
            header {
                display: flex;
                flex-wrap: wrap;
                justify-content: space-between;
                align-items: center;
                gap: 1rem;
                margin-bottom: 1.5rem;
            }
            h1 { margin: 0; font-size: 1.75rem; color: #38bdf8; }
            .subtitle { color: #94a3b8; font-size: 0.95rem; margin-top: 0.25rem; }
            .summary-grid {
                display: grid;
                grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
                gap: 1rem;
                margin-bottom: 1.5rem;
            }
            .stat-card {
                background: #1e293b;
                padding: 1.1rem 1.25rem;
                border-radius: 10px;
                border: 1px solid #334155;
            }
            .stat-label { font-size: 0.8rem; text-transform: uppercase; letter-spacing: 0.05em; color: #94a3b8; }
            .stat-value { font-size: 1.5rem; font-weight: 700; margin-top: 0.35rem; color: #f8fafc; }
            .tabs {
                display: flex;
                flex-wrap: wrap;
                gap: 0.5rem;
                margin-bottom: 1rem;
            }
            button.tab-btn {
                padding: 0.65rem 1.1rem;
                background: #1e293b;
                color: #cbd5e1;
                border: 1px solid #334155;
                border-radius: 8px;
                font-weight: 600;
                cursor: pointer;
                transition: all 0.15s ease;
            }
            button.tab-btn:hover { background: #334155; color: #fff; }
            button.tab-btn.active { background: #0284c7; border-color: #0284c7; color: #fff; }
            button.refresh-btn {
                padding: 0.65rem 1.1rem;
                background: #0f766e;
                color: #fff;
                border: none;
                border-radius: 8px;
                font-weight: 600;
                cursor: pointer;
                margin-left: auto;
            }
            button.refresh-btn:hover { background: #0d9488; }
            .toolbar {
                display: flex;
                justify-content: space-between;
                align-items: center;
                gap: 1rem;
                margin-bottom: 0.75rem;
                flex-wrap: wrap;
            }
            input.search-box {
                padding: 0.5rem 0.85rem;
                background: #1e293b;
                border: 1px solid #334155;
                border-radius: 8px;
                color: #f8fafc;
                min-width: 240px;
            }
            .json-link { color: #38bdf8; font-size: 0.85rem; text-decoration: none; }
            .json-link:hover { text-decoration: underline; }
            .table-wrap {
                background: #1e293b;
                border-radius: 10px;
                border: 1px solid #334155;
                overflow-x: auto;
            }
            table { width: 100%; border-collapse: collapse; font-size: 0.92rem; }
            th, td { padding: 0.75rem 1rem; text-align: left; border-bottom: 1px solid #334155; }
            th { background: #0f172a; color: #94a3b8; font-weight: 600; position: sticky; top: 0; }
            tr:hover td { background: rgba(56, 189, 248, 0.06); }
            .badge {
                display: inline-block;
                padding: 0.2rem 0.55rem;
                border-radius: 999px;
                font-size: 0.78rem;
                font-weight: 600;
            }
            .badge-h { background: rgba(34, 197, 94, 0.2); color: #4ade80; }
            .badge-d { background: rgba(234, 179, 8, 0.2); color: #facc15; }
            .badge-a { background: rgba(56, 189, 248, 0.2); color: #38bdf8; }
            .prob-high { color: #4ade80; font-weight: 700; }
            tr.fav-row td { background: rgba(250, 204, 21, 0.12); }
            tr.fav-row td:first-child { border-left: 3px solid #facc15; }
            .fav-team { color: #facc15; font-weight: 700; }
            tr.gw-header td {
                background: #0f172a;
                color: #38bdf8;
                font-weight: 700;
                font-size: 0.9rem;
                letter-spacing: 0.03em;
                padding: 0.65rem 1rem;
                border-top: 2px solid #334155;
            }
            select.club-select {
                padding: 0.5rem 0.85rem;
                background: #1e293b;
                border: 1px solid #334155;
                border-radius: 8px;
                color: #f8fafc;
                min-width: 210px;
            }
            .status-msg { color: #94a3b8; padding: 1.5rem; text-align: center; }
        </style>
    </head>
    <body>
        <div class="container">
            <header>
                <div>
                    <h1>EPL 2026–2027 Prediction Dashboard</h1>
                    <div class="subtitle">Elo-powered match outcome &amp; season standings predictions</div>
                </div>
            </header>

            <div class="summary-grid">
                <div class="stat-card">
                    <div class="stat-label">Predicted Champion</div>
                    <div class="stat-value" id="sum-winner">Loading...</div>
                </div>
                <div class="stat-card">
                    <div class="stat-label">Model CV Accuracy</div>
                    <div class="stat-value" id="sum-acc">Loading...</div>
                </div>
                <div class="stat-card">
                    <div class="stat-label">Last Updated</div>
                    <div class="stat-value" id="sum-time">Loading...</div>
                </div>
            </div>

            <div class="tabs">
                <button class="tab-btn active" onclick="loadTab('predictions', this)">Predictions</button>
                <button class="tab-btn" onclick="loadTab('rankings', this)">Standings</button>
                <button class="tab-btn" onclick="loadTab('previous_results', this)">Previous Results</button>
                <button class="refresh-btn" onclick="triggerRefresh()">Refresh Pipeline</button>
            </div>

            <div class="toolbar">
                <input type="text" id="search" class="search-box" placeholder="Filter by team or date..." oninput="renderCurrent()">
                <select id="gw-filter" class="club-select" onchange="renderCurrent()">
                    <option value="">All Gameweeks</option>
                </select>
                <select id="fav-club" class="club-select" onchange="setFavoriteClub(this.value)">
                    <option value="">Favourite Club</option>
                </select>
            </div>

            <div class="table-wrap" id="content">
                <div class="status-msg">Loading data...</div>
            </div>
        </div>

        <script>
            let activeTab = 'predictions';
            let cachedData = [];
            let gameweekMap = {};
            let favClub = localStorage.getItem('epl_fav_club') || '';

            function setFavoriteClub(club) {
                favClub = club;
                localStorage.setItem('epl_fav_club', club);
                renderCurrent();
            }

            async function loadGameweeks() {
                try {
                    const [prevRes, predRes] = await Promise.all([
                        fetch('/previous_results'),
                        fetch('/predictions')
                    ]);
                    const [prev, pred] = await Promise.all([prevRes.json(), predRes.json()]);
                    const allMatches = [...prev, ...pred].sort((a, b) => (a.Date || '').localeCompare(b.Date || ''));
                    gameweekMap = {};
                    allMatches.forEach((m, idx) => {
                        const key = `${m.Date}|${m.HomeTeam}|${m.AwayTeam}`;
                        gameweekMap[key] = Math.floor(idx / 10) + 1;
                    });
                    if (activeTab === 'predictions') {
                        cachedData = pred;
                        updateGameweekDropdown();
                        renderCurrent();
                        return true;
                    }
                    updateGameweekDropdown();
                } catch (err) {}
                return false;
            }

            function getGameweek(row) {
                const key = `${row.Date}|${row.HomeTeam}|${row.AwayTeam}`;
                return gameweekMap[key] || null;
            }

            function updateGameweekDropdown() {
                const gwSelect = document.getElementById('gw-filter');
                if (!gwSelect) return;
                if (activeTab === 'rankings') {
                    gwSelect.style.display = 'none';
                    return;
                }
                gwSelect.style.display = '';
                const currentVal = gwSelect.value;
                const gws = [...new Set(cachedData.map(getGameweek).filter(Boolean))].sort((a, b) => a - b);
                gwSelect.innerHTML = '<option value="">All Gameweeks</option>';
                gws.forEach(gw => {
                    const opt = document.createElement('option');
                    opt.value = String(gw);
                    opt.textContent = 'Gameweek ' + gw;
                    if (String(gw) === currentVal) opt.selected = true;
                    gwSelect.appendChild(opt);
                });
            }

            async function loadClubs() {
                try {
                    const res = await fetch('/rankings');
                    const data = await res.json();
                    if (!data.length) return;
                    const teams = Object.keys(data[data.length - 1])
                        .filter(t => t !== 'Date')
                        .sort((a, b) => a.localeCompare(b));
                    const select = document.getElementById('fav-club');
                    teams.forEach(team => {
                        const opt = document.createElement('option');
                        opt.value = team;
                        opt.textContent = '★ ' + team;
                        if (team === favClub) opt.selected = true;
                        select.appendChild(opt);
                    });
                } catch (err) {}
            }

            function escapeHtml(str) {
                if (str == null) return '';
                return String(str)
                    .replace(/&/g, '&amp;')
                    .replace(/</g, '&lt;')
                    .replace(/>/g, '&gt;')
                    .replace(/"/g, '&quot;')
                    .replace(/'/g, '&#39;');
            }

            function formatTeam(team) {
                const safe = escapeHtml(team);
                return favClub && team === favClub ? `<span class="fav-team">★ ${safe}</span>` : safe;
            }

            async function loadSummary() {
                try {
                    const res = await fetch('/summary');
                    const data = await res.json();
                    document.getElementById('sum-winner').textContent = data.winner || '—';
                    document.getElementById('sum-acc').textContent = data.accuracy ? (data.accuracy * 100).toFixed(2) + '%' : '—';
                    document.getElementById('sum-time').textContent = data.time ? formatDate(data.time) : '—';
                } catch (err) {
                    document.getElementById('sum-winner').textContent = 'Error';
                }
            }

            async function loadTab(tab, btn) {
                activeTab = tab;
                document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
                if (btn) btn.classList.add('active');
                document.getElementById('content').innerHTML = '<div class="status-msg">Loading...</div>';

                try {
                    const res = await fetch('/' + tab);
                    cachedData = await res.json();
                    updateGameweekDropdown();
                    renderCurrent();
                } catch (err) {
                    document.getElementById('content').innerHTML = '<div class="status-msg">Failed to load data.</div>';
                }
            }

            function formatDate(dateStr) {
                if (!dateStr || typeof dateStr !== 'string') return '—';
                const parts = dateStr.split('-');
                return parts.length === 3 ? `${parts[2]}-${parts[1]}-${parts[0]}` : dateStr;
            }

            function pct(val, isMax = false) {
                const text = val != null ? (val * 100).toFixed(1) + '%' : '—';
                return isMax ? `<span class="prob-high">${text}</span>` : text;
            }

            function ftrBadge(ftr) {
                if (ftr === 'H') return '<span class="badge badge-h">Home (H)</span>';
                if (ftr === 'D') return '<span class="badge badge-d">Draw (D)</span>';
                if (ftr === 'A') return '<span class="badge badge-a">Away (A)</span>';
                return escapeHtml(ftr) || '—';
            }

            function renderCurrent() {
                const q = document.getElementById('search').value.trim().toLowerCase();
                const container = document.getElementById('content');

                if (activeTab === 'rankings') {
                    if (!cachedData.length) {
                        container.innerHTML = '<div class="status-msg">No rankings found.</div>';
                        return;
                    }
                    const latest = cachedData[cachedData.length - 1];
                    const rows = Object.entries(latest)
                        .filter(([team, pts]) => team !== 'Date' && typeof pts === 'number' && !Number.isNaN(pts))
                        .filter(([team]) => !q || team.toLowerCase().includes(q))
                        .sort((a, b) => b[1] - a[1]);

                    container.innerHTML = `<table>
                        <thead><tr><th>#</th><th>Team</th><th>Predicted Final Points</th></tr></thead>
                        <tbody>${rows.map(([team, pts], i) => `
                            <tr class="${favClub && team === favClub ? 'fav-row' : ''}"><td>${i + 1}</td><td>${formatTeam(team)}</td><td><strong>${pts != null ? Math.round(pts) : '—'}</strong></td></tr>
                        `).join('')}</tbody>
                    </table>`;
                    return;
                }

                const selectedGw = document.getElementById('gw-filter').value;
                const filtered = cachedData.filter(row => {
                    const gw = getGameweek(row);
                    if (selectedGw && String(gw) !== selectedGw) return false;
                    return !q ||
                        (row.HomeTeam && row.HomeTeam.toLowerCase().includes(q)) ||
                        (row.AwayTeam && row.AwayTeam.toLowerCase().includes(q)) ||
                        (row.Date && (row.Date.toLowerCase().includes(q) || formatDate(row.Date).toLowerCase().includes(q)));
                });

                if (!filtered.length) {
                    container.innerHTML = '<div class="status-msg">No matching records.</div>';
                    return;
                }

                if (activeTab === 'predictions') {
                    let lastGw = null;
                    const bodyHtml = filtered.map(r => {
                        const gw = getGameweek(r);
                        const gwRow = gw && gw !== lastGw
                            ? `<tr class="gw-header"><td colspan="7">Gameweek ${gw}</td></tr>`
                            : '';
                        lastGw = gw;
                        const maxProb = Math.max(r.prob_H ?? -1, r.prob_D ?? -1, r.prob_A ?? -1);
                        const isFav = favClub && (r.HomeTeam === favClub || r.AwayTeam === favClub);
                        return `${gwRow}
                        <tr class="${isFav ? 'fav-row' : ''}">
                            <td>${formatDate(r.Date)}</td>
                            <td>${formatTeam(r.HomeTeam)}</td>
                            <td>${formatTeam(r.AwayTeam)}</td>
                            <td>${ftrBadge(r.FTR)}</td>
                            <td>${pct(r.prob_H, r.prob_H === maxProb)}</td>
                            <td>${pct(r.prob_D, r.prob_D === maxProb)}</td>
                            <td>${pct(r.prob_A, r.prob_A === maxProb)}</td>
                        </tr>`;
                    }).join('');
                    container.innerHTML = `<table>
                        <thead><tr><th>Date</th><th>Home</th><th>Away</th><th>Prediction</th><th>Home %</th><th>Draw %</th><th>Away %</th></tr></thead>
                        <tbody>${bodyHtml}</tbody>
                    </table>`;
                } else {
                    const recentFirst = [...filtered].reverse();
                    let lastGw = null;
                    const bodyHtml = recentFirst.map(r => {
                        const gw = getGameweek(r);
                        const gwRow = gw && gw !== lastGw
                            ? `<tr class="gw-header"><td colspan="5">Gameweek ${gw}</td></tr>`
                            : '';
                        lastGw = gw;
                        const isFav = favClub && (r.HomeTeam === favClub || r.AwayTeam === favClub);
                        return `${gwRow}
                        <tr class="${isFav ? 'fav-row' : ''}">
                            <td>${formatDate(r.Date)}</td>
                            <td>${formatTeam(r.HomeTeam)}</td>
                            <td><strong>${r.FTHG != null ? r.FTHG : '-'} : ${r.FTAG != null ? r.FTAG : '-'}</strong></td>
                            <td>${formatTeam(r.AwayTeam)}</td>
                            <td>${ftrBadge(r.FTR)}</td>
                        </tr>`;
                    }).join('');
                    container.innerHTML = `<table>
                        <thead><tr><th>Date</th><th>Home</th><th>Score</th><th>Away</th><th>Result</th></tr></thead>
                        <tbody>${bodyHtml}</tbody>
                    </table>`;
                }
            }

            async function triggerRefresh() {
                if (!confirm('Re-run the prediction pipeline in the background?')) return;
                const res = await fetch('/refresh');
                const msg = await res.json();
                alert(msg + ' Reload the page in ~30 seconds to see updated results.');
            }

            loadSummary();
            loadClubs();
            loadGameweeks().then(loaded => {
                if (!loaded) loadTab('predictions', document.querySelector('.tab-btn.active'));
            });
        </script>
    </body>
    </html>
    """
    return Response(html, mimetype='text/html')


def _run_refresh():
    global _refresh_running
    try:
        magic()
    finally:
        with _refresh_lock:
            _refresh_running = False


def _query_rows(query, params=()):
    try:
        with sqlite3.connect(database_path) as conn:
            cur = conn.cursor()
            cur.execute(query, params)
            rows = cur.fetchall()
            columns = [x[0] for x in cur.description]
        return columns, rows
    except sqlite3.OperationalError:
        return [], []


@app.route('/refresh')
def start_new_prediction():
    global _refresh_running
    with _refresh_lock:
        if _refresh_running:
            return Response(json.dumps("Refresh already in progress."), status=409, mimetype='application/json')
        _refresh_running = True

    t = threading.Thread(target=_run_refresh, daemon=True)
    t.start()
    return Response(json.dumps("Process started."), status=200, mimetype='application/json')


@app.route('/rankings')
def rankings():
    columns, rankings_raw = _query_rows('SELECT * FROM prediction_rankings')
    rankings_list = [
        dict(zip(columns[1:], ranking[1:]))
        for ranking in rankings_raw
    ]
    return _json_response(rankings_list)


@app.route('/summary')
def summary():
    columns, rows = _query_rows('SELECT * FROM summary')
    summary_dict = dict(zip(columns, rows[0])) if rows else {}
    return _json_response(summary_dict)


def _build_team_filter(req_params_raw):
    if not req_params_raw:
        return "", []
    try:
        req_params = json.loads(req_params_raw)
    except (ValueError, TypeError):
        return "", []
    if not isinstance(req_params, dict):
        return "", []
    teams = req_params.get('teams') or []
    if not isinstance(teams, list) or not teams:
        return "", []
    query_type = 'AND' if 'against' in req_params else 'OR'
    placeholders = ",".join("?" for _ in teams)
    clause = f" (HomeTeam IN ({placeholders}) {query_type} AwayTeam IN ({placeholders}))"
    return clause, list(teams) + list(teams)


@app.route('/predictions')
def predictions():
    clause, params = _build_team_filter(request.data)
    query = 'SELECT * FROM prediction_results' + (f' WHERE{clause}' if clause else '')
    columns, predictions_raw = _query_rows(query, params)

    predictions_list = [
        dict(zip(columns[1:], prediction[1:]))
        for prediction in predictions_raw
    ]
    return _json_response(predictions_list)


@app.route('/previous_results')
def previous_results():
    today = datetime.date.today().strftime('%Y-%m-%d')
    season_start = datetime.datetime(CURRENT_YEAR, 7, 1).date().strftime('%Y-%m-%d')
    clause, params = _build_team_filter(request.data)
    query = 'SELECT * FROM previous_results WHERE Date > ? AND Date <= ?' + (f' AND{clause}' if clause else '')
    columns, previous_results_raw = _query_rows(query, [season_start, today] + params)

    results_list = [
        dict(zip(columns[1:], result[1:]))
        for result in previous_results_raw
    ]
    return _json_response(results_list)


if __name__ == '__main__':
    threading.Timer(1.0, lambda: webbrowser.open('http://127.0.0.1:5000/')).start()
    app.run()
