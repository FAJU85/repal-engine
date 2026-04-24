#!/usr/bin/env python3
"""
main.py — REPAL Engine entry point
Starts the monitoring engine and Telegram bot in parallel.
"""
from __future__ import annotations

import asyncio
import logging
import os
import sys
from pathlib import Path

# ── Logging ───────────────────────────────────────────────────────────────────
logging.basicConfig(
    level  = logging.INFO,
    format = "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    stream = sys.stdout,
)
logger = logging.getLogger(__name__)

# ── Config ────────────────────────────────────────────────────────────────────
from config import Config
cfg = Config.from_env()

errors = cfg.validate()
if errors:
    logger.critical("Missing required config: %s", ", ".join(errors))
    sys.exit(1)

Path(cfg.DATA_DIR).mkdir(parents=True, exist_ok=True)

# ── Instantiate components ────────────────────────────────────────────────────
from database          import Database
from health_client     import HealthClient
from northflank_client import NorthflankClient
from git_ops           import GitOps
from log_reader        import LogReader
from ai_client         import AIClient
from notifier          import Notifier
from engine            import REPALEngine
import telegram_bot as tg_bot

db          = Database(path=os.path.join(cfg.DATA_DIR, "repal.db"))
health      = HealthClient(cfg.TARGET_HEALTH_URL, cfg.TARGET_ACTION_URL)
northflank  = NorthflankClient(
    cfg.NORTHFLANK_API_TOKEN,
    cfg.NORTHFLANK_PROJECT_ID,
    cfg.NORTHFLANK_SERVICE_ID,
)
git         = GitOps(cfg.GITHUB_TOKEN, cfg.GITHUB_REPO, cfg.GITHUB_BRANCH)
logs        = LogReader(cfg.MEZMO_API_KEY, cfg.MEZMO_APP_FILTER)
ai          = AIClient(
    gemini_key     = cfg.GEMINI_API_KEY,
    groq_key       = cfg.GROQ_API_KEY,
    openrouter_key = cfg.OPENROUTER_API_KEY,
    anthropic_key  = cfg.ANTHROPIC_API_KEY,
)


async def _on_start(application) -> None:
    """Called once the Telegram bot is ready — wire up the engine."""
    loop     = asyncio.get_running_loop()
    notifier = Notifier(application.bot, cfg.ADMIN_CHAT_ID, loop)

    engine = REPALEngine(
        cfg        = cfg,
        db         = db,
        health     = health,
        notifier   = notifier,
        northflank = northflank,
        git        = git,
        logs       = logs,
        ai         = ai,
    )
    engine.start()
    tg_bot.set_engine(engine)

    logger.info("✅ REPAL Engine started — monitoring %s", cfg.TARGET_HEALTH_URL)

    try:
        await application.bot.send_message(
            chat_id    = cfg.ADMIN_CHAT_ID,
            text       = (
                f"✅ *REPAL Engine* started\n"
                f"Monitoring: `{cfg.TARGET_LABEL}`\n"
                f"Interval: `{cfg.INTERVAL_SEC}s`\n\n"
                f"Commands: /status /history /kb /run"
            ),
            parse_mode = "Markdown",
        )
    except Exception as exc:
        logger.warning("Startup notification failed: %s", exc)


def main() -> None:
    logger.info("=" * 50)
    logger.info("🔁 REPAL Engine — Autonomous DevOps")
    logger.info("   Target: %s", cfg.TARGET_HEALTH_URL)
    logger.info("=" * 50)

    app = tg_bot.build_app(cfg.BOT_TOKEN)
    app.post_init = _on_start

    logger.info("Telegram bot polling started")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
