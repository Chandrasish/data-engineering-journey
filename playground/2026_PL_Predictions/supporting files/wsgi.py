"""WSGI entrypoint for deploying 2026_PL_Predictions on Render with gunicorn."""

from http import HTTPStatus
import json
from pathlib import Path
import sys

_SUPPORTING_DIR = Path(__file__).resolve().parent
_PROJECT_DIR = _SUPPORTING_DIR.parent
for _path in (str(_SUPPORTING_DIR), str(_PROJECT_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from dashboard import DashboardState, MAX_REQUEST_BYTES
from pl_match_predictor import PLPredictor

_predictor = PLPredictor()
if not _predictor.get_football_data():
    raise RuntimeError("Failed to download Premier League match data on startup.")
if not _predictor.train_model():
    raise RuntimeError("Failed to train Premier League prediction model on startup.")

_state = DashboardState(_predictor)


def _json_response(start_response, status, payload):
    body = json.dumps(payload).encode("utf-8")
    headers = [
        ("Content-Type", "application/json; charset=utf-8"),
        ("Content-Length", str(len(body))),
        ("X-Content-Type-Options", "nosniff"),
    ]
    start_response(f"{status.value} {status.phrase}", headers)
    return [body]


def app(environ, start_response):
    """Minimal WSGI application serving the dashboard, /api/predict, and /api/retrain."""
    method = environ.get("REQUEST_METHOD", "GET").upper()
    path = environ.get("PATH_INFO", "/")

    if method == "GET" and path in ("/", "/index.html"):
        html_bytes = _state.get_html_bytes()
        headers = [
            ("Content-Type", "text/html; charset=utf-8"),
            ("Content-Length", str(len(html_bytes))),
            ("X-Content-Type-Options", "nosniff"),
        ]
        start_response("200 OK", headers)
        return [html_bytes]

    if method == "POST" and path == "/api/retrain":
        status, payload = _state.refresh_and_retrain()
        return _json_response(start_response, status, payload)

    if method == "POST" and path == "/api/predict":
        try:
            length = int(environ.get("CONTENT_LENGTH") or 0)
        except ValueError:
            length = -1

        if length < 0 or length > MAX_REQUEST_BYTES:
            return _json_response(
                start_response,
                HTTPStatus.BAD_REQUEST,
                {"error": "Invalid or oversized request body."},
            )

        raw_body = environ["wsgi.input"].read(length)
        status, payload = _state.predict(raw_body)
        return _json_response(start_response, status, payload)

    not_found = b"Not Found"
    start_response(
        f"{HTTPStatus.NOT_FOUND.value} {HTTPStatus.NOT_FOUND.phrase}",
        [
            ("Content-Type", "text/plain; charset=utf-8"),
            ("Content-Length", str(len(not_found))),
            ("X-Content-Type-Options", "nosniff"),
        ],
    )
    return [not_found]
