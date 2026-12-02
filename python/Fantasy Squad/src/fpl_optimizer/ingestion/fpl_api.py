"""Official Fantasy Premier League (FPL) REST API client."""

from __future__ import annotations

import logging
import time
from typing import Any

import httpx

from fpl_optimizer.config import FPL_BASE_URL

logger = logging.getLogger(__name__)

DEFAULT_HEADERS = {
    "User-Agent": "fpl-optimizer/0.1 (data-engineering-learning-project)",
    "Accept": "application/json",
}


class FPLClientError(RuntimeError):
    """Raised when the FPL API returns an unrecoverable error."""


class FPLClient:
    """HTTP client for the public Fantasy Premier League API with retries and rate limiting."""

    def __init__(
        self,
        base_url: str = FPL_BASE_URL,
        timeout_sec: float = 15.0,
        max_retries: int = 3,
        request_delay_sec: float = 0.25,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.max_retries = max_retries
        self.request_delay_sec = request_delay_sec
        self._client = httpx.Client(
            base_url=self.base_url,
            headers=DEFAULT_HEADERS,
            timeout=timeout_sec,
            follow_redirects=True,
            transport=transport,
        )

    def __enter__(self) -> FPLClient:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def close(self) -> None:
        """Close the underlying HTTP connection pool."""
        self._client.close()

    def _get_json(self, path: str) -> Any:
        """Fetch JSON from an endpoint with exponential backoff on transient failures."""
        last_exc: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            try:
                response = self._client.get(path)
                if response.status_code == 429 or response.status_code >= 500:
                    raise httpx.HTTPStatusError(
                        f"Transient status {response.status_code} for {path}",
                        request=response.request,
                        response=response,
                    )
                response.raise_for_status()
                return response.json()
            except (httpx.TimeoutException, httpx.TransportError, httpx.HTTPStatusError) as exc:
                last_exc = exc
                if attempt == self.max_retries:
                    break
                backoff = min(2.0 ** (attempt - 1), 8.0)
                logger.warning(
                    "Request to %s failed (attempt %d/%d): %s. Retrying in %.1fs...",
                    path,
                    attempt,
                    self.max_retries,
                    exc,
                    backoff,
                )
                time.sleep(backoff)

        raise FPLClientError(f"Failed to fetch {path} after {self.max_retries} attempts") from last_exc

    def get_bootstrap_static(self) -> dict[str, Any]:
        """Fetch all players, teams, positions, and gameweek metadata."""
        return self._get_json("/bootstrap-static/")

    def get_fixtures(self) -> list[dict[str, Any]]:
        """Fetch all Premier League fixtures for the current season."""
        return self._get_json("/fixtures/")

    def get_player_summary(self, player_id: int) -> dict[str, Any]:
        """Fetch GW-by-GW history and upcoming fixtures for a single player."""
        time.sleep(self.request_delay_sec)
        return self._get_json(f"/element-summary/{player_id}/")

    def get_entry(self, team_id: int) -> dict[str, Any]:
        """Fetch a manager's profile, overall points, bank, and team value."""
        return self._get_json(f"/entry/{team_id}/")

    def get_entry_picks(self, team_id: int, gameweek: int) -> dict[str, Any]:
        """Fetch a manager's 15-man squad, captain, and bench order for a given gameweek."""
        return self._get_json(f"/entry/{team_id}/event/{gameweek}/picks/")

    def get_entry_transfers(self, team_id: int) -> list[dict[str, Any]]:
        """Fetch a manager's transfer history for the current season."""
        return self._get_json(f"/entry/{team_id}/transfers/")

    def get_entry_history(self, team_id: int) -> dict[str, Any]:
        """Fetch a manager's GW-by-GW history and played chips for the current season."""
        return self._get_json(f"/entry/{team_id}/history/")
