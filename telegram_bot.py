"""
telegram_bot.py — REPAL's own Telegram bot for admin commands.
Runs independently — does NOT share a token with the target bot.
"""
from __future__ import annotations

import asyncio
import logging

from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

logger = logging.getLogger(__name__)

_engine = None   # set by main.py after engine creation


def set_engine(eng) -> None:
    global _engine
    _engine = eng


def _admin_only(fn):
    """Decorator: only allow the configured admin chat."""
    from functools import wraps
    @wraps(fn)
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
        from main import cfg
        if update.effective_chat.id != cfg.ADMIN_CHAT_ID:
            return
        return await fn(update, context)
    return wrapper


@_admin_only
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        "🔁 *REPAL Engine*\n\n"
        "Available commands:\n"
        "/status — engine + target service status\n"
        "/history — last 10 repairs\n"
        "/kb — repair knowledge base\n"
        "/run — force a monitoring cycle now\n"
        "/patches — list pending code patches\n"
        "/apply <id> — apply a proposed patch\n"
        "/skip <id> — skip a proposed patch\n"
        "/revert <id> — revert an applied patch",
        parse_mode="Markdown",
    )


@_admin_only
async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _engine:
        await update.message.reply_text("⚠️ Engine not initialised")
        return
    s = _engine.status()
    snap = _engine._last_snap
    lines = [
        "🔁 *REPAL Status*\n",
        f"Engine:         `{'running' if s['running'] else 'stopped'}`",
        f"Circuit breaker: `{'OPEN ⛔' if s['circuit_open'] else 'closed ✅'}`",
        f"Repairs (1h):   `{s['repairs_last_hour']}`",
        f"Pending patches:`{s['pending_patches']}`",
    ]
    if snap:
        lines += [
            "",
            "📡 *Target Service:*",
            f"  Reachable:   `{'✅' if snap.reachable else '❌'}`",
            f"  Pending:     `{snap.pending_emails}`",
            f"  Actionable:  `{snap.actionable_emails}`",
            f"  Sent today:  `{snap.sent_today}`",
            f"  Bounce rate: `{snap.bounce_rate_7d:.1f}%`",
            f"  Auto-send:   `{snap.feature_auto_send}`",
            f"  Dlv paused:  `{snap.deliverability_paused}`",
        ]
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


@_admin_only
async def cmd_history(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _engine:
        return
    records = _engine._db.get_repair_history(limit=10)
    if not records:
        await update.message.reply_text("No repair history yet.")
        return
    lines = ["📋 *Last 10 Repairs:*\n"]
    for r in records:
        icon = "✅" if r.status == "success" else "❌"
        lines.append(
            f"{icon} `{r.repaired_at[:16]}` | `{r.issue_type}` → `{r.action}` ({r.mttr_seconds:.1f}s)"
        )
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


@_admin_only
async def cmd_kb(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _engine:
        return
    rows = _engine._db.kb_summary()
    if not rows:
        await update.message.reply_text("Knowledge base is empty.")
        return
    lines = ["🧠 *Repair Knowledge Base:*\n"]
    for r in rows:
        pct = round(r["success_count"] / max(r["success_count"] + r["fail_count"], 1) * 100)
        lines.append(
            f"• `{r['issue_type']}` → `{r['action']}` — {pct}% success"
            f" (✓{r['success_count']} ✗{r['fail_count']})"
        )
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


@_admin_only
async def cmd_run(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _engine:
        return
    await update.message.reply_text("🔄 Running REPAL cycle now...")
    import threading
    threading.Thread(target=_engine.run_cycle_now, daemon=True).start()


@_admin_only
async def cmd_patches(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _engine:
        return
    with _engine._patch_lock:
        patches = dict(_engine._pending_patches)
    if not patches:
        await update.message.reply_text("No pending patches.")
        return
    lines = ["🤖 *Pending Patches:*\n"]
    for pid, p in patches.items():
        lines.append(
            f"`{pid}` | `{p.file}` | [{p.severity}] {p.issue}\n"
            f"  /apply {pid}  |  /skip {pid}"
        )
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


@_admin_only
async def cmd_apply(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _engine or not context.args:
        await update.message.reply_text("Usage: /apply <patch_id>")
        return
    patch_id = context.args[0]
    ok = _engine.apply_patch(patch_id)
    if ok:
        await update.message.reply_text(f"✅ Patch `{patch_id}` applied and redeploy triggered.")
    else:
        await update.message.reply_text(f"❌ Patch `{patch_id}` not found or failed.")


@_admin_only
async def cmd_skip(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _engine or not context.args:
        await update.message.reply_text("Usage: /skip <patch_id>")
        return
    ok = _engine.skip_patch(context.args[0])
    msg = "✅ Skipped." if ok else "❌ Patch not found."
    await update.message.reply_text(msg)


@_admin_only
async def cmd_revert(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _engine or not context.args:
        await update.message.reply_text("Usage: /revert <patch_id>")
        return
    ok = _engine.revert_patch(context.args[0])
    msg = "✅ Reverted and redeploy triggered." if ok else "❌ Patch not found or revert failed."
    await update.message.reply_text(msg)


def build_app(token: str) -> Application:
    app = Application.builder().token(token).build()
    app.add_handler(CommandHandler("start",   cmd_start))
    app.add_handler(CommandHandler("status",  cmd_status))
    app.add_handler(CommandHandler("history", cmd_history))
    app.add_handler(CommandHandler("kb",      cmd_kb))
    app.add_handler(CommandHandler("run",     cmd_run))
    app.add_handler(CommandHandler("patches", cmd_patches))
    app.add_handler(CommandHandler("apply",   cmd_apply))
    app.add_handler(CommandHandler("skip",    cmd_skip))
    app.add_handler(CommandHandler("revert",  cmd_revert))
    return app
