"""Unit tests for Milestone 1: FPL API client and Bronze snapshot ingestion."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from fpl_optimizer.ingestion.bronze import (
    find_latest_snapshot,
    infer_gameweek_state,
    ingest_fpl_snapshot,
)
from fpl_optimizer.ingestion.fpl_api import FPLClient, FPLClientError

SAMPLE_BOOTSTRAP = {
    "events": [
        {"id": 12, "is_current": False, "is_next": False},
        {"id": 13, "is_current": True, "is_next": False},
        {"id": 14, "is_current": False, "is_next": True},
    ],
    "teams": [
        {"id": 1, "short_name": "ARS"},
        {"id": 11, "short_name": "LIV"},
    ],
    "elements": [
        {
            "id": 100,
            "web_name": "Salah",
            "element_type": 3,
            "team": 11,
            "now_cost": 130,
            "total_points": 120,
            "form": "9.5",
        }
    ],
}

SAMPLE_FIXTURES = [
    {"id": 1, "event": 14, "team_h": 11, "team_a": 1, "finished": False}
]


def test_infer_gameweek_state() -> None:
    state = infer_gameweek_state(SAMPLE_BOOTSTRAP)
    assert state.current_gw == 13
    assert state.next_gw == 14


def test_fpl_client_retries_on_500_then_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("fpl_optimizer.ingestion.fpl_api.time.sleep", lambda _: None)
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(500, json={"detail": "server error"})
        return httpx.Response(200, json=SAMPLE_BOOTSTRAP)

    transport = httpx.MockTransport(handler)
    with FPLClient(max_retries=2, request_delay_sec=0.0, transport=transport) as client:
        data = client.get_bootstrap_static()

    assert attempts == 2
    assert data["elements"][0]["web_name"] == "Salah"


def test_fpl_client_raises_after_max_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("fpl_optimizer.ingestion.fpl_api.time.sleep", lambda _: None)
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"detail": "unavailable"})

    transport = httpx.MockTransport(handler)
    with FPLClient(max_retries=2, request_delay_sec=0.0, transport=transport) as client:
        with pytest.raises(FPLClientError):
            client.get_fixtures()


def test_ingest_fpl_snapshot_writes_bronze_files(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/bootstrap-static/"):
            return httpx.Response(200, json=SAMPLE_BOOTSTRAP)
        if path.endswith("/fixtures/"):
            return httpx.Response(200, json=SAMPLE_FIXTURES)
        if path.endswith("/entry/42/"):
            return httpx.Response(200, json={"id": 42, "name": "Test FC"})
        if path.endswith("/entry/42/transfers/"):
            return httpx.Response(200, json=[])
        if path.endswith("/entry/42/history/"):
            return httpx.Response(200, json={"chips": [{"name": "bboost", "event": 12}]})
        if path.endswith("/entry/42/event/13/picks/"):
            return httpx.Response(200, json={"picks": [{"element": 100}]})
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    with FPLClient(request_delay_sec=0.0, transport=transport) as client:
        snapshot_dir = ingest_fpl_snapshot(client, bronze_root=tmp_path, team_id=42)

    assert (snapshot_dir / "bootstrap_static.json").exists()
    assert (snapshot_dir / "fixtures.json").exists()
    assert (snapshot_dir / "entry_42.json").exists()
    assert (snapshot_dir / "entry_42_transfers.json").exists()
    assert (snapshot_dir / "entry_42_history.json").exists()
    assert (snapshot_dir / "entry_42_gw13_picks.json").exists()

    manifest = json.loads((snapshot_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["current_gw"] == 13
    assert manifest["next_gw"] == 14
    assert manifest["num_players"] == 1
    assert manifest["num_fixtures"] == 1
    assert manifest["team_id"] == 42

    assert find_latest_snapshot(tmp_path) == snapshot_dir
