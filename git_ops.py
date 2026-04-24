"""
git_ops.py — Apply code patches to the target repo via GitHub REST API.
No local git required — everything goes through the API.
"""
from __future__ import annotations

import base64
import logging
from typing import Optional

import requests

logger = logging.getLogger(__name__)

_BASE    = "https://api.github.com"
_TIMEOUT = 20


class GitOps:
    def __init__(self, token: str, repo: str, branch: str = "main"):
        self._token  = token
        self._repo   = repo    # e.g. "faju85/saudi_job_bot_v12"
        self._branch = branch

    @property
    def _headers(self) -> dict:
        return {
            "Authorization": f"Bearer {self._token}",
            "Accept":        "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    def is_configured(self) -> bool:
        return bool(self._token and self._repo)

    def _get_file(self, path: str) -> Optional[dict]:
        url = f"{_BASE}/repos/{self._repo}/contents/{path}"
        try:
            resp = requests.get(
                url,
                headers=self._headers,
                params={"ref": self._branch},
                timeout=_TIMEOUT,
            )
            resp.raise_for_status()
            return resp.json()
        except requests.RequestException as exc:
            logger.error("GitHub get_file failed (%s): %s", path, exc)
            return None

    def apply_patch(
        self,
        file_path: str,
        old_code:  str,
        new_code:  str,
        commit_msg: str,
    ) -> bool:
        """
        Replace old_code with new_code in file_path via GitHub API.
        Returns True on success.
        """
        if not self.is_configured():
            logger.warning("GitHub credentials not configured — cannot apply patch")
            return False

        file_data = self._get_file(file_path)
        if not file_data:
            return False

        try:
            current_content = base64.b64decode(file_data["content"]).decode("utf-8")
        except Exception as exc:
            logger.error("Failed to decode file content: %s", exc)
            return False

        if old_code not in current_content:
            logger.error("old_code not found verbatim in %s — patch aborted", file_path)
            return False

        new_content    = current_content.replace(old_code, new_code, 1)
        encoded        = base64.b64encode(new_content.encode("utf-8")).decode("utf-8")

        url = f"{_BASE}/repos/{self._repo}/contents/{file_path}"
        payload = {
            "message": commit_msg,
            "content": encoded,
            "sha":     file_data["sha"],
            "branch":  self._branch,
        }
        try:
            resp = requests.put(url, headers=self._headers, json=payload, timeout=_TIMEOUT)
            resp.raise_for_status()
            logger.info("Patch applied to %s via GitHub API", file_path)
            return True
        except requests.RequestException as exc:
            logger.error("GitHub apply_patch failed (%s): %s", file_path, exc)
            return False

    def get_file_content(self, path: str) -> Optional[str]:
        """Fetch raw file content from the repo."""
        file_data = self._get_file(path)
        if not file_data:
            return None
        try:
            return base64.b64decode(file_data["content"]).decode("utf-8")
        except Exception:
            return None
