"""
models.py — Pydantic models and tool schemas for REPAL
Moved verbatim from saudi_job_bot core/repal_models.py with bot-specific
references removed so the models are fully standalone.
"""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, field_validator, model_validator


# ── AI output models ──────────────────────────────────────────────────────────

class AuditPatch(BaseModel):
    """One bug + proposed fix returned by the AI code audit."""
    file:     str
    severity: Literal["critical", "high", "medium", "low"]
    issue:    str
    old_code: str
    new_code: str

    @model_validator(mode="after")
    def validate_codes(self) -> "AuditPatch":
        if not self.old_code.strip():
            raise ValueError("old_code is empty")
        if not self.new_code.strip():
            raise ValueError("new_code is empty")
        if self.old_code == self.new_code:
            raise ValueError("old_code and new_code are identical — no change")
        if not self.file.endswith(".py"):
            raise ValueError(f"file must be a .py path, got: {self.file!r}")
        return self


class AuditFindings(BaseModel):
    patches: list[AuditPatch]


_VALID_ACTIONS = Literal[
    "restart_service",
    "trigger_action",
    "pause_sends",
    "checkpoint_db",
    "drain_stale",
    "reset_pipeline",
    "escalate",
    "no_action",
]


class AnomalyDecision(BaseModel):
    signal:    str
    diagnosis: str
    action:    _VALID_ACTIONS
    notify:    bool = True


class TriageResponse(BaseModel):
    decisions: list[AnomalyDecision]


# ── Internal data models ──────────────────────────────────────────────────────

class PendingPatch(BaseModel):
    file:        str
    old_code:    str
    new_code:    str
    issue:       str
    severity:    str
    proposed_at: datetime

    model_config = {"arbitrary_types_allowed": True}


class AppliedPatch(BaseModel):
    file:       str
    original:   str
    issue:      str
    severity:   str
    applied_at: datetime

    model_config = {"arbitrary_types_allowed": True}


# ── Typed prompt builders ─────────────────────────────────────────────────────

class AuditPromptData(BaseModel):
    symptom:      str
    stats:        str
    recent_logs:  str = "none"
    source_files: dict[str, str]

    @field_validator("source_files")
    @classmethod
    def must_have_files(cls, v: dict) -> dict:
        if not v:
            raise ValueError("source_files is empty")
        return v

    @field_validator("symptom")
    @classmethod
    def symptom_not_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("symptom must not be blank")
        return v

    def render(self) -> str:
        files_text = "\n\n".join(
            f"=== {path} ===\n{content}"
            for path, content in self.source_files.items()
        )
        return (
            f"Observed symptoms: {self.symptom}\n\n"
            f"OPERATIONAL STATS:\n{self.stats}\n\n"
            f"RECENT LOG ERRORS:\n{self.recent_logs[:1500]}\n\n"
            f"SOURCE CODE:\n{files_text[:20000]}"
        )


class TriagePromptData(BaseModel):
    signals_text:  str
    overview_text: str
    logs_text:     str = "none available"
    history_text:  str = "  none"
    kb_text:       str = "  none yet"

    @field_validator("signals_text")
    @classmethod
    def must_have_signals(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("signals_text is empty")
        return v

    def render(self) -> str:
        return (
            f"ANOMALIES DETECTED:\n{self.signals_text}\n\n"
            f"SYSTEM STATE: {self.overview_text}\n\n"
            f"RECENT LOG ERRORS:\n{self.logs_text}\n\n"
            f"PAST FIXES (repair knowledge base):\n{self.kb_text}\n\n"
            f"RECENT REPAIR HISTORY:\n{self.history_text}\n\n"
            "Output ONE JSON entry per anomaly. JSON array only."
        )


# ── Tool schemas ──────────────────────────────────────────────────────────────

AUDIT_TOOL: dict = {
    "name": "report_findings",
    "description": (
        "Report code bugs found during the audit. "
        "Call with an empty patches list if no bugs are found. "
        "ONLY include patches where old_code appears verbatim in the file shown."
    ),
    "input_schema": {
        "type": "object",
        "required": ["patches"],
        "properties": {
            "patches": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["file", "severity", "issue", "old_code", "new_code"],
                    "additionalProperties": False,
                    "properties": {
                        "file":     {"type": "string"},
                        "severity": {"type": "string", "enum": ["critical","high","medium","low"]},
                        "issue":    {"type": "string"},
                        "old_code": {"type": "string"},
                        "new_code": {"type": "string"},
                    },
                },
            }
        },
    },
}

TRIAGE_TOOL: dict = {
    "name": "report_decisions",
    "description": "Report one repair decision per detected anomaly.",
    "input_schema": {
        "type": "object",
        "required": ["decisions"],
        "properties": {
            "decisions": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["signal", "diagnosis", "action", "notify"],
                    "additionalProperties": False,
                    "properties": {
                        "signal":    {"type": "string"},
                        "diagnosis": {"type": "string"},
                        "action": {
                            "type": "string",
                            "enum": [
                                "restart_service", "trigger_action", "pause_sends",
                                "checkpoint_db", "drain_stale", "reset_pipeline",
                                "escalate", "no_action",
                            ],
                        },
                        "notify": {"type": "boolean"},
                    },
                },
            }
        },
    },
}
