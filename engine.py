"""
engine.py — REPAL Core Monitoring Loop
Receive → Evaluate → Plan → Act → Learn

Generic: monitors any service that exposes a /health HTTP endpoint.
Does NOT know about the Saudi Job Bot specifically.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Callable, Optional

from config      import Config
from database    import Database
from health_client import HealthClient, HealthSnapshot
from notifier    import Notifier
from northflank_client import NorthflankClient
from git_ops     import GitOps
from log_reader  import LogReader
from ai_client   import AIClient
from models      import (
    AnomalyDecision, TriagePromptData, TriageResponse,
    AuditPatch, AuditFindings, AuditPromptData,
    PendingPatch, AppliedPatch, TRIAGE_TOOL, AUDIT_TOOL,
)

logger = logging.getLogger(__name__)


class Severity(str, Enum):
    INFO = "info"
    WARN = "warn"
    CRIT = "crit"


@dataclass
class HealthSignal:
    name:      str
    value:     float
    threshold: float
    severity:  Severity
    context:   dict = field(default_factory=dict)

    @property
    def is_anomalous(self) -> bool:
        return self.value > self.threshold


# ── Signal detectors (pure functions, no I/O) ─────────────────────────────────

def detect_signals(snap: HealthSnapshot) -> list[HealthSignal]:
    """Derive health signals from a HealthSnapshot."""
    signals: list[HealthSignal] = []

    if not snap.reachable:
        signals.append(HealthSignal("service_unreachable", 1, 0, Severity.CRIT))
        return signals

    if snap.actionable_emails > 100 and snap.sent_today == 0:
        signals.append(HealthSignal(
            "zero_sends_with_pending", snap.actionable_emails, 100, Severity.CRIT,
            {"actionable": snap.actionable_emails, "feature_auto_send": snap.feature_auto_send,
             "deliverability_paused": snap.deliverability_paused},
        ))

    if snap.bounce_rate_7d >= 10.0:
        signals.append(HealthSignal(
            "high_bounce_rate", snap.bounce_rate_7d, 10.0, Severity.CRIT,
            {"rate": snap.bounce_rate_7d},
        ))
    elif snap.bounce_rate_7d >= 5.0:
        signals.append(HealthSignal(
            "elevated_bounce_rate", snap.bounce_rate_7d, 5.0, Severity.WARN,
            {"rate": snap.bounce_rate_7d},
        ))

    if snap.stale_pending >= 50:
        signals.append(HealthSignal(
            "stale_pending_spike", snap.stale_pending, 50, Severity.WARN,
            {"stale": snap.stale_pending},
        ))

    if not snap.scheduler_alive:
        signals.append(HealthSignal("scheduler_dead", 1, 0, Severity.CRIT))

    if snap.enabled_plugins == 0 and snap.reachable:
        signals.append(HealthSignal("no_plugins_enabled", 1, 0, Severity.WARN))

    if snap.deliverability_paused and snap.bounce_rate_7d < 5.0:
        signals.append(HealthSignal(
            "deliverability_paused_stale", 1, 0, Severity.WARN,
            {"bounce_rate": snap.bounce_rate_7d},
        ))

    return [s for s in signals if s.is_anomalous]


# ── Repair playbooks ──────────────────────────────────────────────────────────

PLAYBOOKS: dict[str, dict] = {
    "zero_sends_with_pending": {
        "action":      "trigger_action",
        "params":      {"action": "send"},
        "description": "Trigger a manual send cycle",
    },
    "stale_pending_spike": {
        "action":      "trigger_action",
        "params":      {"action": "drain_stale"},
        "description": "Drain stale pending emails",
    },
    "scheduler_dead": {
        "action":      "restart_service",
        "params":      {},
        "description": "Restart the service via Northflank",
    },
    "service_unreachable": {
        "action":      "restart_service",
        "params":      {},
        "description": "Restart the service via Northflank",
    },
    "deliverability_paused_stale": {
        "action":      "trigger_action",
        "params":      {"action": "clear_deliverability_pause"},
        "description": "Clear stale DELIVERABILITY_PAUSED flag",
    },
}


# ── Engine ────────────────────────────────────────────────────────────────────

class REPALEngine:
    def __init__(
        self,
        cfg:         Config,
        db:          Database,
        health:      HealthClient,
        notifier:    Notifier,
        northflank:  NorthflankClient,
        git:         GitOps,
        logs:        LogReader,
        ai:          AIClient,
    ):
        self._cfg        = cfg
        self._db         = db
        self._health     = health
        self._notifier   = notifier
        self._northflank = northflank
        self._git        = git
        self._logs       = logs
        self._ai         = ai

        self._thread: Optional[threading.Thread] = None
        self._stop        = threading.Event()
        self._circuit_open       = False
        self._circuit_open_until: Optional[datetime] = None
        self._last_code_audit:    Optional[datetime]  = None
        self._last_snap:          Optional[HealthSnapshot] = None
        self._was_unreachable     = False

        self._pending_patches: dict[str, PendingPatch] = {}
        self._applied_patches: dict[str, AppliedPatch] = {}
        self._patch_lock = threading.Lock()

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run, name="repal-engine", daemon=True
        )
        self._thread.start()
        logger.info("REPAL engine started (interval=%ds)", self._cfg.INTERVAL_SEC)

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)

    def is_alive(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def run_cycle_now(self) -> None:
        self._cycle()

    # ── Main loop ─────────────────────────────────────────────────────────────

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self._cycle()
            except Exception as exc:
                logger.error("REPAL cycle error: %s", exc, exc_info=True)
            self._stop.wait(timeout=self._cfg.INTERVAL_SEC)

    def _cycle(self) -> None:
        # Circuit breaker
        if self._circuit_open:
            if datetime.now() < (self._circuit_open_until or datetime.now()):
                return
            self._circuit_open = False
            logger.info("REPAL circuit breaker reset")

        snap    = self._health.fetch()
        signals = detect_signals(snap)
        self._last_snap = snap

        # Service down / recovered notification
        if not snap.reachable and not self._was_unreachable:
            self._notifier.service_down(self._cfg.TARGET_LABEL)
            self._was_unreachable = True
        elif snap.reachable and self._was_unreachable:
            self._notifier.service_recovered(self._cfg.TARGET_LABEL)
            self._was_unreachable = False

        if not signals:
            return

        anomalous = [s for s in signals if s.severity in (Severity.WARN, Severity.CRIT)]
        if not anomalous:
            return

        # Check circuit breaker
        repairs_last_hour = self._db.count_repairs_last_hour()
        if repairs_last_hour >= self._cfg.MAX_REPAIRS_PER_HOUR:
            pause_until = datetime.now() + timedelta(minutes=self._cfg.CIRCUIT_BREAKER_PAUSE_MINUTES)
            self._circuit_open       = True
            self._circuit_open_until = pause_until
            self._notifier.circuit_open(self._cfg.CIRCUIT_BREAKER_PAUSE_MINUTES)
            logger.warning("REPAL circuit breaker opened — %d repairs in last hour", repairs_last_hour)
            return

        for signal in anomalous:
            self._handle_signal(signal, snap)

        # Optional code audit
        self._maybe_code_audit(snap)

    def _handle_signal(self, signal: HealthSignal, snap: HealthSnapshot) -> None:
        issue = signal.name

        # Recurrence guard
        recurrences = self._db.count_recurrences_in_window(
            issue, self._cfg.RECURRENCE_WINDOW_HOURS
        )
        if recurrences >= self._cfg.RECURRENCE_THRESHOLD:
            self._notifier.recurrence(issue, recurrences)
            logger.warning("REPAL: %s recurred %d× — suppressing auto-repair", issue, recurrences)
            return

        # Try known playbook first, then KB best action, then AI triage
        playbook = PLAYBOOKS.get(issue)
        if playbook:
            self._execute_playbook(issue, playbook, signal)
        else:
            kb_action = self._db.kb_best_action(issue)
            if kb_action:
                self._execute_playbook(issue, {"action": kb_action, "params": {}, "description": kb_action}, signal)
            else:
                self._ai_triage([signal], snap)

    def _execute_playbook(
        self,
        issue:    str,
        playbook: dict,
        signal:   HealthSignal,
    ) -> None:
        action = playbook["action"]
        params = playbook.get("params", {})
        desc   = playbook.get("description", action)

        start = datetime.now()
        self._notifier.repair_start(issue, desc)
        logger.info("REPAL executing playbook: issue=%s action=%s", issue, action)

        success = False
        detail  = ""

        try:
            if action == "restart_service":
                success = self._northflank.trigger_redeploy()
                detail  = "Northflank redeploy triggered" if success else "Northflank not configured"

            elif action == "trigger_action":
                target_action = params.get("action", "")
                success = self._health.trigger_action(target_action, params)
                detail  = f"Triggered: {target_action}"

            elif action == "escalate":
                self._notifier.escalate(issue, desc)
                success = True
                detail  = "Escalated to admin"

            else:
                logger.warning("Unknown playbook action: %s", action)
                detail = f"Unknown action: {action}"

        except Exception as exc:
            detail  = str(exc)[:200]
            logger.error("Playbook execution error: %s", exc)

        mttr = (datetime.now() - start).total_seconds()
        status = "success" if success else "failed"

        self._db.record_repair(issue, action, status, detail, mttr, start)
        self._db.kb_record_outcome(issue, action, success)

        if success:
            self._notifier.repair_success(issue, desc, mttr)
        else:
            self._notifier.repair_failed(issue, desc, detail)

    # ── AI triage ─────────────────────────────────────────────────────────────

    def _ai_triage(self, signals: list[HealthSignal], snap: HealthSnapshot) -> None:
        if not self._ai.is_configured():
            for s in signals:
                self._notifier.escalate(s.name, "No AI configured for triage")
            return

        signals_text = "\n".join(
            f"- {s.name}: value={s.value:.1f} (threshold={s.threshold:.1f})"
            f" severity={s.severity} context={s.context}"
            for s in signals
        )
        overview_text = (
            f"pending={snap.pending_emails} actionable={snap.actionable_emails}"
            f" sent_today={snap.sent_today} bounce_rate={snap.bounce_rate_7d:.1f}%"
            f" auto_send={snap.feature_auto_send}"
            f" dlv_paused={snap.deliverability_paused}"
        )

        log_lines = self._logs.get_recent_errors(minutes=15)
        logs_text = "\n".join(log_lines[:30]) if log_lines else "none"

        history   = self._db.get_repair_history(limit=5)
        history_text = "\n".join(
            f"  {r.repaired_at[:16]} {r.issue_type} → {r.action} ({r.status})"
            for r in history
        ) or "  none"

        kb_rows  = self._db.kb_summary()
        kb_text  = "\n".join(
            f"  {r['issue_type']} → {r['action']}"
            f" (✓{r['success_count']} ✗{r['fail_count']})"
            for r in kb_rows
        ) or "  none yet"

        try:
            prompt_data = TriagePromptData(
                signals_text  = signals_text,
                overview_text = overview_text,
                logs_text     = logs_text,
                history_text  = history_text,
                kb_text       = kb_text,
            )
        except Exception as exc:
            logger.error("TriagePromptData validation failed: %s", exc)
            return

        system = (
            "You are REPAL, an autonomous DevOps repair engine. "
            "Analyse the anomalies and decide one repair action per signal. "
            "Prefer known successful actions from the KB. "
            "Only use 'escalate' as a last resort."
        )

        raw = self._ai.call_structured(prompt_data.render(), TRIAGE_TOOL, system)
        if not raw:
            for s in signals:
                self._notifier.escalate(s.name, "AI triage returned no result")
            return

        try:
            triage = TriageResponse(**raw)
        except Exception as exc:
            logger.error("TriageResponse validation failed: %s — raw: %s", exc, raw)
            return

        for decision in triage.decisions:
            playbook = {
                "action":      decision.action,
                "params":      {},
                "description": decision.diagnosis,
            }
            signal = next((s for s in signals if s.name == decision.signal), signals[0])
            self._execute_playbook(decision.signal, playbook, signal)

    # ── Code audit ────────────────────────────────────────────────────────────

    def _maybe_code_audit(self, snap: HealthSnapshot) -> None:
        if not self._ai.is_configured() or not self._git.is_configured():
            return
        interval = timedelta(minutes=self._cfg.CODE_AUDIT_INTERVAL_MIN)
        if self._last_code_audit and datetime.now() - self._last_code_audit < interval:
            return
        self._last_code_audit = datetime.now()
        threading.Thread(
            target=self._run_code_audit,
            args=(snap,),
            daemon=True,
            name="repal-audit",
        ).start()

    def _run_code_audit(self, snap: HealthSnapshot) -> None:
        log_lines = self._logs.get_recent_errors(minutes=60, limit=30)
        if not log_lines:
            logger.debug("Code audit skipped — no recent errors in logs")
            return

        symptom = "\n".join(log_lines[:10])

        # Fetch key source files from the target repo
        source_files: dict[str, str] = {}
        for path in ["core/pipeline.py", "modules/email_sender.py", "core/database.py"]:
            content = self._git.get_file_content(path)
            if content:
                source_files[path] = content[:8000]

        if not source_files:
            logger.warning("Code audit: no source files fetched from repo")
            return

        stats = (
            f"pending={snap.pending_emails} sent_today={snap.sent_today}"
            f" bounce_rate={snap.bounce_rate_7d:.1f}%"
        )

        try:
            prompt_data = AuditPromptData(
                symptom      = symptom,
                stats        = stats,
                recent_logs  = "\n".join(log_lines),
                source_files = source_files,
            )
        except Exception as exc:
            logger.error("AuditPromptData validation failed: %s", exc)
            return

        system = (
            "You are a Python code auditor. Find bugs in the provided source code "
            "that explain the observed symptoms. Only report patches where old_code "
            "appears verbatim in the file. Never change logic unless directly linked "
            "to a symptom."
        )

        raw = self._ai.call_structured(prompt_data.render(), AUDIT_TOOL, system, max_tokens=4096)
        if not raw:
            return

        try:
            findings = AuditFindings(**raw)
        except Exception as exc:
            logger.error("AuditFindings validation failed: %s", exc)
            return

        if not findings.patches:
            logger.info("Code audit complete — no bugs found")
            return

        for patch in findings.patches:
            self._propose_patch(patch)

    def _propose_patch(self, patch: AuditPatch) -> None:
        import hashlib
        patch_id = hashlib.md5(
            f"{patch.file}:{patch.old_code[:50]}".encode()
        ).hexdigest()[:8]

        with self._patch_lock:
            self._pending_patches[patch_id] = PendingPatch(
                file        = patch.file,
                old_code    = patch.old_code,
                new_code    = patch.new_code,
                issue       = patch.issue,
                severity    = patch.severity,
                proposed_at = datetime.now(),
            )

        diff_preview = (
            f"- {patch.old_code[:200]}\n"
            f"+ {patch.new_code[:200]}"
        )
        self._notifier.patch_proposed(patch_id, patch.file, patch.issue, diff_preview)

    def apply_patch(self, patch_id: str) -> bool:
        with self._patch_lock:
            patch = self._pending_patches.pop(patch_id, None)
        if not patch:
            return False

        original = self._git.get_file_content(patch.file)
        if not original:
            return False

        msg = f"fix: REPAL auto-fix — {patch.issue[:60]}"
        ok  = self._git.apply_patch(patch.file, patch.old_code, patch.new_code, msg)
        if ok:
            with self._patch_lock:
                self._applied_patches[patch_id] = AppliedPatch(
                    file       = patch.file,
                    original   = original,
                    issue      = patch.issue,
                    severity   = patch.severity,
                    applied_at = datetime.now(),
                )
            self._notifier.patch_applied(patch.file, patch.issue)
            self._northflank.trigger_redeploy()
        return ok

    def skip_patch(self, patch_id: str) -> bool:
        with self._patch_lock:
            return bool(self._pending_patches.pop(patch_id, None))

    def revert_patch(self, patch_id: str) -> bool:
        with self._patch_lock:
            applied = self._applied_patches.pop(patch_id, None)
        if not applied:
            return False
        current = self._git.get_file_content(applied.file)
        if not current:
            return False
        # Find the new code and replace with original
        # (just overwrite entire file via a direct commit)
        msg = f"revert: REPAL revert — {applied.issue[:60]}"
        ok  = self._git.apply_patch(applied.file, current, applied.original, msg)
        if ok:
            self._northflank.trigger_redeploy()
        return ok

    # ── Status ────────────────────────────────────────────────────────────────

    def status(self) -> dict:
        snap = self._last_snap
        return {
            "running":          self.is_alive(),
            "circuit_open":     self._circuit_open,
            "repairs_last_hour": self._db.count_repairs_last_hour(),
            "pending_patches":  len(self._pending_patches),
            "last_snap_reachable": snap.reachable if snap else None,
        }
