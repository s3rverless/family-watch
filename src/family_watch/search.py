"""Tavily searches for hazards near one person."""

from __future__ import annotations

import asyncio
import hashlib
import time
from typing import Any
from urllib.parse import urlparse

from tavily import AsyncTavilyClient
from tavily.errors import InvalidAPIKeyError, MissingAPIKeyError, UsageLimitExceededError

from .config import OFFICIAL_HOSTS, OFFICIAL_SEARCH_DOMAINS, OFFICIAL_SUFFIXES, env, place
from .scenarios import SCENARIOS

LIVE_QUERIES = [
    "{place} wildfire evacuation order OR red flag warning OR smoke advisory",
    "{place} power outage OR public safety power shutoff OR road closure OR heat warning OR flood",
]
OFFICIAL_QUERY = "{place} evacuation order OR warning OR advisory OR power shutoff OR road closure"

MAX_CONTENT_CHARS = 1500
SEARCH_TIMEOUT_S = 12

# Last thing Tavily told us about the key, for the health light.
last_status: dict[str, Any] = {"ok": None, "detail": ""}


class SearchError(RuntimeError):
    pass


def _client() -> AsyncTavilyClient:
    key = env("TAVILY_API_KEY")
    if not key:
        last_status.update(ok=False, detail="Tavily key missing")
        raise SearchError("TAVILY_API_KEY is missing in .env")
    return AsyncTavilyClient(api_key=key)


def is_official(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower().removeprefix("www.")
    return host.endswith(OFFICIAL_SUFFIXES) or any(host == h or host.endswith("." + h) for h in OFFICIAL_HOSTS)


def results_hash(results: list[dict[str, Any]]) -> str:
    return hashlib.sha1("\n".join(sorted(r["url"] for r in results)).encode()).hexdigest()[:16]


def _describe(error: BaseException) -> str:
    if isinstance(error, (InvalidAPIKeyError, MissingAPIKeyError)):
        last_status.update(ok=False, detail="Tavily key rejected")
        return "Tavily rejected the API key"
    if isinstance(error, UsageLimitExceededError):
        last_status.update(ok=False, detail="Tavily quota used up")
        return "Tavily quota used up"
    if isinstance(error, (asyncio.TimeoutError, TimeoutError)):
        return "Tavily timed out"
    return f"Tavily search failed: {str(error)[:120] or type(error).__name__}"


async def _one(client: AsyncTavilyClient, query: str, official: bool, **params: Any) -> dict[str, Any]:
    start = time.monotonic()
    try:
        response = await asyncio.wait_for(client.search(query, **params), timeout=SEARCH_TIMEOUT_S)
        error = None
    except Exception as e:  # noqa: BLE001 - one failed query must not sink the others
        response, error = {}, e
    return {"q": query, "official": official, "response": response, "error": error,
            "ms": int((time.monotonic() - start) * 1000)}


def _collect(runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    results: list[dict[str, Any]] = []
    for run in runs:
        for item in run["response"].get("results", []) if not run["error"] else []:
            url = item.get("url") or ""
            if not url.startswith(("http://", "https://")) or url in seen:
                continue
            seen.add(url)
            results.append({
                "title": (item.get("title") or url)[:200],
                "url": url,
                "published_date": item.get("published_date") or "",
                "content": (item.get("content") or "")[:MAX_CONTENT_CHARS],
                "official": is_official(url),
            })
    return results


async def search_near(
    person: dict[str, Any], scenario: str, depth: str = "advanced"
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Return (results, meta). results: [{title, url, published_date, content, official}].

    meta: {queries: [{q, ok, count, ms, official}], results, partial, ms}. Raises SearchError only when
    every query failed.
    """
    client = _client()
    spec = SCENARIOS[scenario]
    where = place(person["city"])
    start = time.monotonic()

    if spec.get("replay"):
        jobs = [
            _one(client, q.format(city=person["city"]), False, topic="general", start_date=spec["start_date"],
                 end_date=spec["end_date"], max_results=6, search_depth="advanced")
            for q in spec["queries"]
        ]
    else:
        jobs = [
            _one(client, q.format(place=where), False, topic="news", days=3, max_results=6, search_depth=depth)
            for q in LIVE_QUERIES
        ]
        jobs.append(_one(client, OFFICIAL_QUERY.format(place=where), True, topic="general", time_range="week",
                         max_results=5, search_depth=depth, include_domains=OFFICIAL_SEARCH_DOMAINS))

    runs = await asyncio.gather(*jobs)
    failed = [r for r in runs if r["error"]]
    if len(failed) == len(runs):
        raise SearchError(_describe(failed[0]["error"]))
    for run in failed:
        _describe(run["error"])  # still record a key or quota problem for the health light
    if not failed:
        last_status.update(ok=True, detail="")

    results = _collect(runs)
    meta = {
        "queries": [
            {"q": r["q"], "ok": not r["error"], "official": r["official"], "ms": r["ms"],
             "count": len(r["response"].get("results", [])) if not r["error"] else 0}
            for r in runs
        ],
        "results": len(results),
        "partial": bool(failed),
        "ms": int((time.monotonic() - start) * 1000),
    }
    return results, meta


async def search_question(person: dict[str, Any], alert: dict[str, Any]) -> list[dict[str, Any]]:
    """One quick, fresh search to help answer a question asked on the call. Never raises."""
    try:
        client = _client()
    except SearchError:
        return []
    query = f"{alert.get('headline_en', '')} {place(person['city'])} latest update"
    if SCENARIOS[alert.get("scenario", "live")].get("replay"):
        spec = SCENARIOS[alert["scenario"]]
        run = await _one(client, query, False, topic="general", start_date=spec["start_date"],
                         end_date=spec["end_date"], max_results=5, search_depth="basic")
    else:
        run = await _one(client, query, False, topic="news", days=2, max_results=5, search_depth="basic")
    return _collect([run])
