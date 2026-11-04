"""Conversation persistence: one JSON file per session id (survives restarts)."""
import json
import re

from . import config


def _path(session_id: str):
    safe = re.sub(r"[^A-Za-z0-9_-]", "_", session_id)
    return config.CONV_DIR / f"{safe}.json"


def load(session_id: str) -> list[dict]:
    p = _path(session_id)
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return []
    return []


def save(session_id: str, messages: list[dict]) -> None:
    config.CONV_DIR.mkdir(exist_ok=True)
    _path(session_id).write_text(json.dumps(messages, ensure_ascii=False, indent=1), encoding="utf-8")
