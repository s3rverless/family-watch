"""Check scenarios: live news, or a replay of a past Orange County emergency."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

PACIFIC = ZoneInfo("America/Los_Angeles")

SCENARIOS: dict[str, dict] = {
    "live": {
        "label": "Live check",
        "replay": False,
    },
    "airport-fire-2024": {
        "label": "Replay: Airport Fire, September 2024",
        "replay": True,
        # The assessment is written as if it were this moment.
        "now": datetime(2024, 9, 10, 18, 0, tzinfo=PACIFIC),
        "start_date": "2024-09-09",
        "end_date": "2024-09-12",
        "queries": [
            "Airport Fire evacuation orders {city} September 2024",
            "Airport Fire Orange County smoke air quality power shutoff {city}",
        ],
    },
}


def now_for(scenario: str) -> datetime:
    spec = SCENARIOS[scenario]
    return spec["now"] if spec.get("replay") else datetime.now(PACIFIC)
