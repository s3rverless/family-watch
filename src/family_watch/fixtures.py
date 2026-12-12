"""Saved search results for replays, so a replay still works when Tavily cannot be reached.

Record them once with: uv run python -m family_watch.record
"""

from __future__ import annotations

import json
from typing import Any

from .config import FIXTURE_DIR


def load(scenario: str, city: str) -> list[dict[str, Any]] | None:
    """Saved results for this scenario and city, or None when none were recorded."""
    path = FIXTURE_DIR / f"{scenario}.json"
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    results = saved.get(city.strip().lower())
    return results or None


def save(scenario: str, by_city: dict[str, list[dict[str, Any]]]) -> None:
    FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
    path = FIXTURE_DIR / f"{scenario}.json"
    saved: dict[str, Any] = {}
    if path.exists():
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            saved = {}
    saved.update({city.strip().lower(): results for city, results in by_city.items()})
    path.write_text(json.dumps(saved, ensure_ascii=False, indent=1), encoding="utf-8")
