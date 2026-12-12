"""JSON-file state shared by the API, the check runner, the engine and the Twilio webhooks."""

from __future__ import annotations

import copy
import json
import secrets
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from .config import DATA_DIR

MAX_EVENTS = 300


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(4)}"


def new_call_id() -> str:
    """Call ids appear in webhook URLs, so they must not be guessable."""
    return f"c_{secrets.token_urlsafe(16)}"


def _empty() -> dict[str, Any]:
    return {
        "people": [],
        "alerts": {},  # person_id -> Alert
        "calls": {},  # person_id -> Call (latest)
        "call_alerts": {},  # call_id -> the Alert that call speaks
        "replay_cache": {},  # "<scenario>:<person_id>:<who>" -> Alert, used when Claude fails during a replay
        "events": [],  # [{at, person_id, kind, text}], newest last
        "questions": {},  # person_id -> [Question]
        "check_errors": {},  # person_id -> {message, at}
        "auto_calls": {},  # person_id -> {at, answered}: last automatic live call
        "settings": {"organizer_name": "", "monitor": {"enabled": False, "interval_min": 30}},
        "next_check_at": None,
        "last_check_at": None,
        "last_error": None,
    }


class Store:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.lock = threading.RLock()
        self.checking = False  # runtime only, not persisted
        self.progress: dict[str, dict[str, str]] = {}  # runtime only: person_id -> {step, text}
        self.data = self._load()

    def _load(self) -> dict[str, Any]:
        data = _empty()
        if self.path.exists():
            try:
                saved = json.loads(self.path.read_text(encoding="utf-8"))
                settings = {**data["settings"], **(saved.pop("settings", None) or {})}
                settings["monitor"] = {**data["settings"]["monitor"], **(settings.get("monitor") or {})}
                data.update(saved)
                data["settings"] = settings
            except (OSError, json.JSONDecodeError, AttributeError, TypeError):
                pass  # unreadable state file: start clean rather than crash the demo
        return data

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            return copy.deepcopy(self.data)

    def update(self, fn: Callable[[dict[str, Any]], Any]) -> Any:
        with self.lock:
            result = fn(self.data)
            self._save()
            return copy.deepcopy(result)

    def log(self, person_id: str | None, kind: str, text: str) -> None:
        """Append one finished sentence to the activity trail."""
        event = {"at": now_iso(), "person_id": person_id, "kind": kind, "text": text}

        def fn(d: dict[str, Any]) -> None:
            d.setdefault("events", []).append(event)
            del d["events"][:-MAX_EVENTS]

        self.update(fn)

    def find_call(self, call_id: str) -> tuple[str, dict[str, Any]] | None:
        with self.lock:
            for person_id, call in self.data["calls"].items():
                if call.get("id") == call_id:
                    return person_id, copy.deepcopy(call)
        return None


store = Store(DATA_DIR / "state.json")
