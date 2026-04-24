"""
ai_client.py — AI provider integration for REPAL triage and code audit.
Provider priority: Gemini → Groq → OpenRouter → Anthropic
"""
from __future__ import annotations

import json
import logging
import time
from typing import Any, Optional

import requests

logger = logging.getLogger(__name__)

_TIMEOUT = 30


class AIClient:
    def __init__(
        self,
        gemini_key:      str = "",
        groq_key:        str = "",
        openrouter_key:  str = "",
        anthropic_key:   str = "",
    ):
        self._gemini     = gemini_key
        self._groq       = groq_key
        self._openrouter = openrouter_key
        self._anthropic  = anthropic_key

    def is_configured(self) -> bool:
        return bool(self._gemini or self._groq or self._openrouter or self._anthropic)

    def call(self, prompt: str, system: str = "", max_tokens: int = 2048) -> Optional[str]:
        """Call AI with text prompt, return text response. Tries providers in order."""
        for provider_fn in [
            self._call_gemini,
            self._call_groq,
            self._call_openrouter,
            self._call_anthropic,
        ]:
            try:
                result = provider_fn(prompt, system, max_tokens)
                if result:
                    return result
            except Exception as exc:
                logger.warning("AI provider failed: %s", exc)
        logger.error("All AI providers exhausted")
        return None

    def call_structured(
        self,
        prompt:    str,
        tool:      dict,
        system:    str = "",
        max_tokens: int = 2048,
    ) -> Optional[dict]:
        """
        Call AI with structured tool use, return parsed dict input.
        Falls back to parsing JSON from text if tool use is unsupported.
        """
        for provider_fn in [
            lambda p, s, m: self._call_anthropic_tool(p, tool, s, m),
            lambda p, s, m: self._call_openrouter_tool(p, tool, s, m),
        ]:
            try:
                result = provider_fn(prompt, system, max_tokens)
                if result:
                    return result
            except Exception as exc:
                logger.warning("Structured AI provider failed: %s", exc)

        # Text fallback: ask for JSON directly
        text = self.call(
            prompt + "\n\nRespond with ONLY valid JSON matching the tool schema.",
            system, max_tokens,
        )
        if text:
            return self._extract_json(text)
        return None

    # ── Providers ─────────────────────────────────────────────────────────────

    def _call_gemini(self, prompt: str, system: str, max_tokens: int) -> Optional[str]:
        if not self._gemini:
            return None
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"gemini-2.0-flash:generateContent?key={self._gemini}"
        )
        body: dict = {
            "contents": [{"parts": [{"text": prompt}], "role": "user"}],
            "generationConfig": {"maxOutputTokens": max_tokens},
        }
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}

        resp = requests.post(url, json=body, timeout=_TIMEOUT)
        resp.raise_for_status()
        return (
            resp.json()
            .get("candidates", [{}])[0]
            .get("content", {})
            .get("parts", [{}])[0]
            .get("text")
        )

    def _call_groq(self, prompt: str, system: str, max_tokens: int) -> Optional[str]:
        if not self._groq:
            return None
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        resp = requests.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": f"Bearer {self._groq}"},
            json={"model": "llama-3.3-70b-versatile", "messages": messages, "max_tokens": max_tokens},
            timeout=_TIMEOUT,
        )
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]["content"]

    def _call_openrouter(self, prompt: str, system: str, max_tokens: int) -> Optional[str]:
        if not self._openrouter:
            return None
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        resp = requests.post(
            "https://openrouter.ai/api/v1/chat/completions",
            headers={"Authorization": f"Bearer {self._openrouter}"},
            json={"model": "google/gemini-2.0-flash-exp:free",
                  "messages": messages, "max_tokens": max_tokens},
            timeout=_TIMEOUT,
        )
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]["content"]

    def _call_anthropic(self, prompt: str, system: str, max_tokens: int) -> Optional[str]:
        if not self._anthropic:
            return None
        body: dict = {
            "model":      "claude-sonnet-4-6",
            "max_tokens": max_tokens,
            "messages":   [{"role": "user", "content": prompt}],
        }
        if system:
            body["system"] = system

        resp = requests.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key":         self._anthropic,
                "anthropic-version": "2023-06-01",
            },
            json=body,
            timeout=_TIMEOUT,
        )
        resp.raise_for_status()
        return resp.json()["content"][0]["text"]

    def _call_anthropic_tool(
        self, prompt: str, tool: dict, system: str, max_tokens: int
    ) -> Optional[dict]:
        if not self._anthropic:
            return None
        # Convert AUDIT_TOOL / TRIAGE_TOOL schema to Anthropic format
        anthropic_tool = {
            "name":         tool["name"],
            "description":  tool.get("description", ""),
            "input_schema": tool["input_schema"],
        }
        body: dict = {
            "model":      "claude-sonnet-4-6",
            "max_tokens": max_tokens,
            "tools":      [anthropic_tool],
            "tool_choice": {"type": "tool", "name": tool["name"]},
            "messages":   [{"role": "user", "content": prompt}],
        }
        if system:
            body["system"] = system

        resp = requests.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key":         self._anthropic,
                "anthropic-version": "2023-06-01",
            },
            json=body,
            timeout=_TIMEOUT,
        )
        resp.raise_for_status()
        for block in resp.json().get("content", []):
            if block.get("type") == "tool_use":
                return block.get("input")
        return None

    def _call_openrouter_tool(
        self, prompt: str, tool: dict, system: str, max_tokens: int
    ) -> Optional[dict]:
        if not self._openrouter:
            return None
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        openai_tool = {
            "type":     "function",
            "function": {
                "name":        tool["name"],
                "description": tool.get("description", ""),
                "parameters":  tool["input_schema"],
            },
        }
        resp = requests.post(
            "https://openrouter.ai/api/v1/chat/completions",
            headers={"Authorization": f"Bearer {self._openrouter}"},
            json={
                "model":       "google/gemini-2.0-flash-exp:free",
                "messages":    messages,
                "tools":       [openai_tool],
                "tool_choice": {"type": "function", "function": {"name": tool["name"]}},
                "max_tokens":  max_tokens,
            },
            timeout=_TIMEOUT,
        )
        resp.raise_for_status()
        tc = resp.json()["choices"][0]["message"].get("tool_calls", [])
        if tc:
            return json.loads(tc[0]["function"]["arguments"])
        return None

    @staticmethod
    def _extract_json(text: str) -> Optional[dict]:
        """Extract JSON from a text response (strip markdown fences)."""
        import re
        text = text.strip()
        # Strip markdown code fences
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return None
