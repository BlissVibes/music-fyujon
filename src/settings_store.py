"""Music Fyujon — Local API Key & Model Settings Store.

Persists user-supplied OpenAI / ChatGPT and Gemini API keys locally in
`.fyujon_settings.json` (gitignored, never logged, masked in API responses).
"""

from __future__ import annotations

import json
import os
import threading
import uuid
from pathlib import Path
from typing import Any

from src import REPO_ROOT

SETTINGS_PATH = REPO_ROOT / ".fyujon_settings.json"
_SETTINGS_LOCK = threading.Lock()

DEFAULT_SETTINGS: dict[str, Any] = {
    "openai_api_key": "",
    "openai_model": "gpt-5.4",
    "openai_reasoning_effort": "medium",
    "gemini_api_key": "",
    "gemini_model": "gemini-2.5-pro",
}


def mask_key(key: str) -> str:
    raw = str(key or "").strip()
    if not raw:
        return ""
    if len(raw) < 10:
        return "••••"
    return f"{raw[:4]}…{raw[-4:]}"


def load_settings() -> dict[str, Any]:
    """Load merged local settings, falling back to env vars if keys are blank."""
    with _SETTINGS_LOCK:
        merged = dict(DEFAULT_SETTINGS)
        if SETTINGS_PATH.exists():
            try:
                raw = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    for k in DEFAULT_SETTINGS:
                        if k in raw and raw[k] is not None:
                            merged[k] = str(raw[k]).strip()
            except Exception:
                pass
        if not merged.get("openai_api_key"):
            env_oai = os.environ.get("OPENAI_API_KEY", "").strip()
            if env_oai:
                merged["openai_api_key"] = env_oai
        if not merged.get("gemini_api_key"):
            env_gem = os.environ.get("GEMINI_API_KEY", "").strip()
            if env_gem:
                merged["gemini_api_key"] = env_gem
        return merged


def save_settings(updates: dict[str, Any]) -> dict[str, Any]:
    """Update non-None keys in `.fyujon_settings.json` atomically and return merged settings."""
    with _SETTINGS_LOCK:
        current = dict(DEFAULT_SETTINGS)
        if SETTINGS_PATH.exists():
            try:
                raw = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    for k in DEFAULT_SETTINGS:
                        if k in raw and raw[k] is not None:
                            current[k] = str(raw[k]).strip()
            except Exception:
                pass

        for k in DEFAULT_SETTINGS:
            if k in updates and updates[k] is not None:
                val = str(updates[k]).strip()
                if k in ("openai_model", "openai_reasoning_effort", "gemini_model") and not val:
                    val = str(DEFAULT_SETTINGS[k])
                current[k] = val

        tmp = SETTINGS_PATH.with_name(f".{SETTINGS_PATH.name}.{uuid.uuid4().hex[:8]}.tmp")
        tmp.write_text(json.dumps(current, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(SETTINGS_PATH)
        return current


def get_public_settings() -> dict[str, Any]:
    """Return UI-safe settings with keys masked (never exposes raw API keys)."""
    cfg = load_settings()
    oai = str(cfg.get("openai_api_key") or "")
    gem = str(cfg.get("gemini_api_key") or "")
    return {
        "has_openai_key": bool(oai),
        "openai_key_hint": mask_key(oai),
        "openai_model": cfg.get("openai_model") or DEFAULT_SETTINGS["openai_model"],
        "openai_reasoning_effort": cfg.get("openai_reasoning_effort") or DEFAULT_SETTINGS["openai_reasoning_effort"],
        "has_gemini_key": bool(gem),
        "gemini_key_hint": mask_key(gem),
        "gemini_model": cfg.get("gemini_model") or DEFAULT_SETTINGS["gemini_model"],
    }
