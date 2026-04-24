"""
notifier.py — Telegram notifications to admin
Thread-safe, works from background threads via run_coroutine_threadsafe.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Optional

logger = logging.getLogger(__name__)


class Notifier:
    def __init__(self, bot, chat_id: int, loop: asyncio.AbstractEventLoop):
        self._bot     = bot
        self._chat_id = chat_id
        self._loop    = loop

    def send(self, text: str, parse_mode: str = "Markdown") -> None:
        if not self._bot or not self._loop or not self._chat_id:
            return
        try:
            asyncio.run_coroutine_threadsafe(
                self._bot.send_message(
                    chat_id    = self._chat_id,
                    text       = text[:4000],
                    parse_mode = parse_mode,
                ),
                self._loop,
            )
        except Exception as exc:
            logger.error("Notifier send failed: %s", exc)

    def repair_start(self, issue: str, action: str) -> None:
        self.send(f"🔧 *REPAL* — repairing `{issue}`\nAction: `{action}`")

    def repair_success(self, issue: str, action: str, mttr: float) -> None:
        self.send(
            f"✅ *REPAL Repair*\n"
            f"Issue: `{issue}`\n"
            f"Action: `{action}`\n"
            f"Status: success\n"
            f"MTTR: {mttr:.1f}s"
        )

    def repair_failed(self, issue: str, action: str, detail: str) -> None:
        self.send(
            f"❌ *REPAL Repair*\n"
            f"Issue: `{issue}`\n"
            f"Action: `{action}`\n"
            f"Status: failed\n"
            f"Detail: {detail[:200]}"
        )

    def escalate(self, issue: str, detail: str) -> None:
        self.send(
            f"⚠️ *REPAL — Human Action Required*\n"
            f"Issue: `{issue}`\n"
            f"Detail: {detail[:300]}\n\n"
            f"Auto-repair was unable to resolve this."
        )

    def circuit_open(self, pause_min: int) -> None:
        self.send(
            f"🔴 *REPAL — Circuit Breaker Opened*\n"
            f"Too many failed repairs in the last hour.\n"
            f"Auto-repair suspended for {pause_min} minutes."
        )

    def recurrence(self, issue: str, count: int) -> None:
        self.send(
            f"🔁 *REPAL — Recurring Issue*\n"
            f"Issue: `{issue}`\n"
            f"Recurred {count}× in 24h — auto-repair suspended.\n"
            f"Human review required."
        )

    def patch_proposed(self, patch_id: str, file: str, issue: str, diff_preview: str) -> None:
        self.send(
            f"🤖 *REPAL — Code Fix Proposed*\n"
            f"File: `{file}`\n"
            f"Issue: {issue}\n\n"
            f"```\n{diff_preview[:500]}\n```\n\n"
            f"Approve: `/repal apply {patch_id}`\n"
            f"Skip:    `/repal skip {patch_id}`"
        )

    def patch_applied(self, file: str, issue: str) -> None:
        self.send(f"✅ *REPAL — Patch Applied*\nFile: `{file}`\nFix: {issue}")

    def service_down(self, label: str) -> None:
        self.send(f"🔴 *REPAL — {label} unreachable*\nHealth check failed.")

    def service_recovered(self, label: str) -> None:
        self.send(f"✅ *REPAL — {label} recovered*")
