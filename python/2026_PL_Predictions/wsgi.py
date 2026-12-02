"""WSGI entrypoint for deploying 2026_PL_Predictions on Render with gunicorn."""

from http import HTTPStatus
import json

from dashboard import MAX_REQUEST_BYTES, handle_predict_request, prepare_dashboard_html
from pl_match_predictor import PLPredictor

_predictor = PLPredictor()
if not _predictor.get_football_data():
    raise RuntimeError("Failed to download Premier League match data on startup.")
if not _predictor.train_model():
    raise RuntimeError("Failed to train Premier League prediction model on startup.")

_html_bytes = prepare_dashboard_html(_predictor).encode("utf-8")


def app(environ, start_response):
    """Minimal WSGI application serving the dashboard and /api/predict."""
    method = environ.get("REQUEST_METHOD", "GET").upper()
    path = environ.get("PATH_INFO", "/")

    if method == "GET" and path in ("/", "/index.html"):
        headers = [
            ("Content-Type", "text/html; charset=utf-8"),
            ("Content-Length", str(len(_html_bytes))),
            ("X-Content-Type-Options", "nosniff"),
        ]
        start_response("200 OK", headers)
        return [_html_bytes]

    if method == "POST" and path == "/api/predict":
        try:
            length = int(environ.get("CONTENT_LENGTH") or 0)
        except ValueError:
            length = -1

        if length < 0 or length > MAX_REQUEST_BYTES:
            err = json.dumps({"error": "Invalid or oversized request body."}).encode("utf-8")
            start_response(
                f"{HTTPStatus.BAD_REQUEST.value} {HTTPStatus.BAD_REQUEST.phrase}",
                [
                    ("Content-Type", "application/json; charset=utf-8"),
                    ("Content-Length", str(len(err))),
                    ("X-Content-Type-Options", "nosniff"),
                ],
            )
            return [err]

        raw_body = environ["wsgi.input"].read(length)
        status, payload = handle_predict_request(_predictor, raw_body)
        body = json.dumps(payload).encode("utf-8")
        headers = [
            ("Content-Type", "application/json; charset=utf-8"),
            ("Content-Length", str(len(body))),
            ("X-Content-Type-Options", "nosniff"),
        ]
        start_response(f"{status.value} {status.phrase}", headers)
        return [body]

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
