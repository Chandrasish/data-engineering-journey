"""WSGI entrypoint for Render / Gunicorn deployment."""

from __future__ import annotations

import logging
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from fpl_optimizer.config import BRONZE_DIR, SILVER_DIR  # noqa: E402
from fpl_optimizer.ingestion.bronze import ingest_fpl_snapshot  # noqa: E402
from fpl_optimizer.ingestion.fpl_api import FPLClient  # noqa: E402
from fpl_optimizer.warehouse.build_silver import build_silver_warehouse  # noqa: E402
from fpl_optimizer.web.app import create_app  # noqa: E402

logger = logging.getLogger(__name__)


def _ensure_silver_ready() -> None:
    """Bootstrap live FPL Silver SQLite DB on ephemeral hosts (e.g. Render)."""
    silver_db = SILVER_DIR / "fpl.db"
    if silver_db.exists():
        return
    logger.info("Silver DB not found at %s; bootstrapping live FPL snapshot...", silver_db)
    with FPLClient() as client:
        ingest_fpl_snapshot(client, bronze_root=BRONZE_DIR)
    build_silver_warehouse(bronze_root=BRONZE_DIR, silver_root=SILVER_DIR)


_ensure_silver_ready()
app = create_app()
