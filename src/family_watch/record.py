"""Record replay search results into the fixture file (uses Tavily credits).

Run: uv run python -m family_watch.record                       (the three demo cities)
     uv run python -m family_watch.record "Lake Forest" "Tustin"
"""

from __future__ import annotations

import asyncio
import sys

from . import fixtures, search

SCENARIO = "airport-fire-2024"
DEMO_CITIES = ["Rancho Santa Margarita", "Irvine", "Westminster"]


async def main(cities: list[str]) -> None:
    saved = {}
    for city in cities:
        try:
            results, meta = await search.search_near({"city": city}, SCENARIO)
        except search.SearchError as e:
            print(f"{city}: skipped ({e})")
            continue
        saved[city] = results
        print(f"{city}: {len(results)} articles in {meta['ms'] / 1000:.1f} s")
    if saved:
        fixtures.save(SCENARIO, saved)
        print(f"Saved {len(saved)} cities to the {SCENARIO} fixture")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:] or DEMO_CITIES))
