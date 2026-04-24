"""
config.py — REPAL Engine configuration
All settings are read from environment variables.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field


@dataclass
class Config:
    # ── Telegram ──────────────────────────────────────────────────────────────
    BOT_TOKEN:    str = ""   # REPAL's own Telegram bot token
    ADMIN_CHAT_ID: int = 0   # Telegram chat ID to send notifications to

    # ── Target service (the app REPAL monitors) ───────────────────────────────
    TARGET_HEALTH_URL: str = ""   # e.g. http://saudi-job-bot:8081/health
    TARGET_ACTION_URL: str = ""   # e.g. http://saudi-job-bot:8081/action
    TARGET_LABEL:      str = "service"  # friendly name shown in notifications

    # ── Northflank ────────────────────────────────────────────────────────────
    NORTHFLANK_API_TOKEN:  str = ""
    NORTHFLANK_PROJECT_ID: str = ""
    NORTHFLANK_SERVICE_ID: str = ""   # service to redeploy after code fix

    # ── GitHub ────────────────────────────────────────────────────────────────
    GITHUB_TOKEN:  str = ""
    GITHUB_REPO:   str = ""   # e.g. faju85/saudi_job_bot_v12
    GITHUB_BRANCH: str = "main"

    # ── Log source (Mezmo / LogDNA) ───────────────────────────────────────────
    MEZMO_API_KEY:        str = ""
    MEZMO_APP_FILTER:     str = ""   # filter logs to this app name (optional)

    # ── AI providers (at least one required for AI triage / code audit) ───────
    GEMINI_API_KEY:      str = ""
    GROQ_API_KEY:        str = ""
    OPENROUTER_API_KEY:  str = ""
    ANTHROPIC_API_KEY:   str = ""

    # ── REPAL behaviour ───────────────────────────────────────────────────────
    INTERVAL_SEC:                  int   = 60
    MAX_REPAIRS_PER_HOUR:          int   = 8
    CIRCUIT_BREAKER_PAUSE_MIN:     int   = 30
    RECURRENCE_THRESHOLD:          int   = 3
    RECURRENCE_WINDOW_HOURS:       int   = 24
    STABILITY_WINDOW_MIN:          int   = 5
    CODE_AUDIT_INTERVAL_MIN:       int   = 60
    ANOMALY_DETECTION_ENABLED:     bool  = True

    # ── Storage ───────────────────────────────────────────────────────────────
    DATA_DIR: str = "/data"

    @classmethod
    def from_env(cls) -> "Config":
        return cls(
            BOT_TOKEN              = os.getenv("REPAL_BOT_TOKEN",           ""),
            ADMIN_CHAT_ID          = int(os.getenv("ADMIN_CHAT_ID",         "0")),
            TARGET_HEALTH_URL      = os.getenv("TARGET_HEALTH_URL",         ""),
            TARGET_ACTION_URL      = os.getenv("TARGET_ACTION_URL",         ""),
            TARGET_LABEL           = os.getenv("TARGET_LABEL",              "service"),
            NORTHFLANK_API_TOKEN   = os.getenv("NORTHFLANK_API_TOKEN",      ""),
            NORTHFLANK_PROJECT_ID  = os.getenv("NORTHFLANK_PROJECT_ID",     ""),
            NORTHFLANK_SERVICE_ID  = os.getenv("NORTHFLANK_SERVICE_ID",     ""),
            GITHUB_TOKEN           = os.getenv("GITHUB_TOKEN",              ""),
            GITHUB_REPO            = os.getenv("GITHUB_REPO",               ""),
            GITHUB_BRANCH          = os.getenv("GITHUB_BRANCH",             "main"),
            MEZMO_API_KEY          = os.getenv("MEZMO_API_KEY",             ""),
            MEZMO_APP_FILTER       = os.getenv("MEZMO_APP_FILTER",          ""),
            GEMINI_API_KEY         = os.getenv("GEMINI_API_KEY",            ""),
            GROQ_API_KEY           = os.getenv("GROQ_API_KEY",              ""),
            OPENROUTER_API_KEY     = os.getenv("OPENROUTER_API_KEY",        ""),
            ANTHROPIC_API_KEY      = os.getenv("ANTHROPIC_API_KEY",         ""),
            INTERVAL_SEC           = int(os.getenv("REPAL_INTERVAL_SEC",    "60")),
            MAX_REPAIRS_PER_HOUR   = int(os.getenv("REPAL_MAX_REPAIRS",     "8")),
            CIRCUIT_BREAKER_PAUSE_MIN = int(os.getenv("REPAL_CB_PAUSE_MIN","30")),
            RECURRENCE_THRESHOLD   = int(os.getenv("REPAL_RECURRENCE_THR",  "3")),
            RECURRENCE_WINDOW_HOURS= int(os.getenv("REPAL_RECURRENCE_WIN",  "24")),
            STABILITY_WINDOW_MIN   = int(os.getenv("REPAL_STABILITY_MIN",   "5")),
            CODE_AUDIT_INTERVAL_MIN= int(os.getenv("REPAL_AUDIT_INTERVAL",  "60")),
            ANOMALY_DETECTION_ENABLED = os.getenv("REPAL_ANOMALY_DETECT","true").lower() == "true",
            DATA_DIR               = os.getenv("DATA_DIR",                  "/data"),
        )

    def validate(self) -> list[str]:
        """Return list of missing required config keys."""
        missing = []
        if not self.BOT_TOKEN:
            missing.append("REPAL_BOT_TOKEN")
        if not self.ADMIN_CHAT_ID:
            missing.append("ADMIN_CHAT_ID")
        if not self.TARGET_HEALTH_URL:
            missing.append("TARGET_HEALTH_URL")
        if not any([self.GEMINI_API_KEY, self.GROQ_API_KEY,
                    self.OPENROUTER_API_KEY, self.ANTHROPIC_API_KEY]):
            missing.append("at least one AI key (GEMINI_API_KEY / GROQ_API_KEY / OPENROUTER_API_KEY / ANTHROPIC_API_KEY)")
        return missing
