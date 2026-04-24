"""
northflank_client.py — Northflank REST API client
Triggers redeployments and checks service health.
"""
from __future__ import annotations

import logging
from typing import Optional

import requests

logger = logging.getLogger(__name__)

_BASE = "https://api.northflank.com/v1"
_TIMEOUT = 15


class NorthflankClient:
    def __init__(self, api_token: str, project_id: str, service_id: str):
        self._token      = api_token
        self._project_id = project_id
        self._service_id = service_id

    @property
    def _headers(self) -> dict:
        return {
            "Authorization": f"Bearer {self._token}",
            "Content-Type":  "application/json",
        }

    def get_service_status(self) -> Optional[str]:
        """Return service status string: 'running', 'stopped', etc."""
        if not self._token or not self._project_id or not self._service_id:
            return None
        url = f"{_BASE}/projects/{self._project_id}/services/{self._service_id}"
        try:
            resp = requests.get(url, headers=self._headers, timeout=_TIMEOUT)
            resp.raise_for_status()
            return resp.json().get("data", {}).get("status")
        except requests.RequestException as exc:
            logger.error("Northflank get_service_status failed: %s", exc)
            return None

    def trigger_redeploy(self) -> bool:
        """Trigger a fresh deployment of the service. Returns True on success."""
        if not self._token or not self._project_id or not self._service_id:
            logger.warning("Northflank credentials not configured — cannot redeploy")
            return False
        url = (
            f"{_BASE}/projects/{self._project_id}"
            f"/services/{self._service_id}/deployment/redeploy"
        )
        try:
            resp = requests.post(url, headers=self._headers, timeout=_TIMEOUT)
            resp.raise_for_status()
            logger.info("Northflank redeploy triggered for %s/%s",
                        self._project_id, self._service_id)
            return True
        except requests.RequestException as exc:
            logger.error("Northflank redeploy failed: %s", exc)
            return False

    def is_configured(self) -> bool:
        return bool(self._token and self._project_id and self._service_id)
