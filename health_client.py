"""
health_client.py — HTTP client for the target service's health API
Polls GET /health and POST /action on the monitored service.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

import requests

logger = logging.getLogger(__name__)

_TIMEOUT = 10   # seconds


@dataclass
class HealthSnapshot:
    """Normalised health data returned by the target service."""
    timestamp:          datetime = field(default_factory=datetime.now)
    reachable:          bool     = False

    # Pipeline state
    pending_emails:     int      = 0
    actionable_emails:  int      = 0
    sent_today:         int      = 0
    sent_7d:            int      = 0
    bounce_rate_7d:     float    = 0.0
    stale_pending:      int      = 0
    failed_emails:      int      = 0

    # Config flags
    feature_auto_send:    bool   = False
    deliverability_paused: bool  = False
    sender_configured:    bool   = False
    scheduler_alive:      bool   = True
    enabled_plugins:      int    = 0

    # Raw dict for custom signal detection
    raw: dict = field(default_factory=dict)

    @classmethod
    def unreachable(cls) -> "HealthSnapshot":
        return cls(reachable=False)


class HealthClient:
    def __init__(self, health_url: str, action_url: str = ""):
        self._health_url = health_url.rstrip("/")
        self._action_url = action_url.rstrip("/") if action_url else ""

    def fetch(self) -> HealthSnapshot:
        try:
            resp = requests.get(self._health_url, timeout=_TIMEOUT)
            resp.raise_for_status()
            data = resp.json()
        except requests.RequestException as exc:
            logger.warning("Health check failed: %s", exc)
            return HealthSnapshot.unreachable()
        except Exception as exc:
            logger.error("Health parse error: %s", exc)
            return HealthSnapshot.unreachable()

        return HealthSnapshot(
            reachable            = True,
            pending_emails       = int(data.get("pending_emails",      0)),
            actionable_emails    = int(data.get("actionable_emails",   0)),
            sent_today           = int(data.get("sent_today",           0)),
            sent_7d              = int(data.get("sent_7d",              0)),
            bounce_rate_7d       = float(data.get("bounce_rate_7d",    0.0)),
            stale_pending        = int(data.get("stale_pending_emails",0)),
            failed_emails        = int(data.get("failed_emails",        0)),
            feature_auto_send    = bool(data.get("feature_auto_send",  False)),
            deliverability_paused= bool(data.get("deliverability_paused",False)),
            sender_configured    = bool(data.get("sender_configured",  False)),
            scheduler_alive      = bool(data.get("scheduler_alive",    True)),
            enabled_plugins      = int(data.get("enabled_plugins",     0)),
            raw                  = data,
        )

    def trigger_action(self, action: str, params: Optional[dict] = None) -> bool:
        """POST an action to the target service. Returns True on success."""
        if not self._action_url:
            logger.warning("No TARGET_ACTION_URL configured — cannot trigger %s", action)
            return False
        try:
            payload = {"action": action, **(params or {})}
            resp = requests.post(self._action_url, json=payload, timeout=_TIMEOUT)
            resp.raise_for_status()
            logger.info("Action '%s' triggered successfully", action)
            return True
        except requests.RequestException as exc:
            logger.error("Action trigger failed (%s): %s", action, exc)
            return False

    def set_config(self, key: str, value: str) -> bool:
        """POST a config change to the target service's /config endpoint."""
        url = self._health_url.replace("/health", "/config")
        try:
            resp = requests.post(url, json={"key": key, "value": value}, timeout=_TIMEOUT)
            resp.raise_for_status()
            return True
        except requests.RequestException as exc:
            logger.error("Config set failed (%s=%s): %s", key, value, exc)
            return False
