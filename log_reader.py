"""
log_reader.py — Fetch recent log lines from Mezmo (LogDNA).
Falls back to empty list if not configured.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Optional

import requests

logger = logging.getLogger(__name__)

_BASE    = "https://api.mezmo.com/v1"
_TIMEOUT = 15


class LogReader:
    def __init__(self, api_key: str, app_filter: str = ""):
        self._key    = api_key
        self._app    = app_filter

    def is_configured(self) -> bool:
        return bool(self._key)

    def get_recent_errors(self, minutes: int = 15, limit: int = 50) -> list[str]:
        """Return log lines containing ERROR/CRITICAL from the last N minutes."""
        if not self._key:
            return []

        now   = datetime.utcnow()
        since = now - timedelta(minutes=minutes)

        params: dict = {
            "from":   int(since.timestamp() * 1000),
            "to":     int(now.timestamp() * 1000),
            "size":   limit,
            "levels": "error,critical",
        }
        if self._app:
            params["apps"] = self._app

        try:
            resp = requests.get(
                f"{_BASE}/export",
                headers={"servicekey": self._key},
                params=params,
                timeout=_TIMEOUT,
            )
            resp.raise_for_status()
            lines = []
            for line in resp.text.strip().splitlines():
                if line.strip():
                    lines.append(line.strip())
            return lines[:limit]
        except requests.RequestException as exc:
            logger.warning("LogReader fetch failed: %s", exc)
            return []

    def get_recent_lines(self, minutes: int = 15, limit: int = 100) -> list[str]:
        """Return all log lines from the last N minutes."""
        if not self._key:
            return []

        now   = datetime.utcnow()
        since = now - timedelta(minutes=minutes)

        params: dict = {
            "from": int(since.timestamp() * 1000),
            "to":   int(now.timestamp() * 1000),
            "size": limit,
        }
        if self._app:
            params["apps"] = self._app

        try:
            resp = requests.get(
                f"{_BASE}/export",
                headers={"servicekey": self._key},
                params=params,
                timeout=_TIMEOUT,
            )
            resp.raise_for_status()
            return [l.strip() for l in resp.text.strip().splitlines() if l.strip()][:limit]
        except requests.RequestException as exc:
            logger.warning("LogReader get_recent_lines failed: %s", exc)
            return []
