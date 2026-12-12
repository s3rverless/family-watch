"""FastAPI app: the page, the JSON API, the Twilio webhooks, and the background engine."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import secrets
import time
import urllib.request
from contextlib import asynccontextmanager, suppress
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from . import brain, config, fixtures, phone, search
from .config import LANGUAGES, WEB_DIR, ask_enabled, clean_city, env, public_languages, public_url, twilio_ready
from .scenarios import SCENARIOS
from .status import OPEN, TERMINAL, clock, parse, person_status
from .store import new_call_id, new_id, now_iso, store

log = logging.getLogger("family_watch")

LOCAL_HOSTS = {"localhost", "127.0.0.1", "[::1]", "::1"}
E164 = re.compile(r"^\+[1-9]\d{7,14}$")

MAX_ATTEMPTS = 2  # one automatic retry when a call ends without a confirmation
MAX_PLAYS = 3  # the message is spoken at most this many times per call
CALL_EXPIRE = timedelta(minutes=5)  # an open call we lost track of is closed after this
RECALL_ANSWERED = timedelta(hours=6)  # no second automatic live call once they picked up
RECALL_UNANSWERED = timedelta(minutes=30)  # nobody picked up: allow another automatic try after this
REUSE_WINDOW = timedelta(hours=6)  # same articles within this window: keep the message, skip Claude
CLAUDE_TIMEOUT_S = 75
ANSWER_TIMEOUT_S = 40
PERSON_TIMEOUT_S = 150
TICK_S = 2
HEALTH_EVERY_S = 30
TUNNEL_DOWN = "Tunnel is not running. Run: uv run python -m family_watch.tunnel"
BOOT_NONCE = secrets.token_hex(8)

HEALTH: dict[str, dict[str, Any]] = {
    "claude": {"ok": None, "detail": ""},
    "twilio": {"ok": None, "detail": ""},
}
_health_at = 0.0
_tasks: set[asyncio.Task] = set()


def _spawn(coro: Any) -> asyncio.Task:
    task = asyncio.create_task(coro)
    _tasks.add(task)  # keep a reference so the task is not garbage-collected mid-flight
    task.add_done_callback(_tasks.discard)
    return task


@asynccontextmanager
async def lifespan(_: FastAPI):
    task = asyncio.create_task(engine_loop())
    yield
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task


app = FastAPI(title="Family Watch", lifespan=lifespan)


@app.middleware("http")
async def local_only_except_twilio(request: Request, call_next):
    """The tunnel makes this app public. From outside, only Twilio's webhooks are served."""
    host = (request.headers.get("host") or "").rsplit(":", 1)[0].lower()
    from_tunnel = "cf-connecting-ip" in request.headers or host not in LOCAL_HOSTS
    if from_tunnel and not request.url.path.startswith("/twilio/"):
        return Response(status_code=404)
    return await call_next(request)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(when: datetime) -> str:
    return when.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


# ---------- models ----------


def _norm_phone(v: Any) -> str:
    digits = re.sub(r"[\s().-]", "", str(v or ""))
    if re.fullmatch(r"\d{10}", digits):
        digits = "+1" + digits  # US number typed without country code
    elif re.fullmatch(r"1\d{10}", digits):
        digits = "+" + digits  # US number typed with the 1 but no plus
    if not E164.match(digits):
        raise ValueError("Phone must look like +17145550123")
    return digits


def _norm_city(v: Any) -> str:
    city = clean_city(str(v or ""))
    if len(city) < 2:
        raise ValueError("City is required")
    return city


def _known_language(v: str) -> str:
    if v not in LANGUAGES:
        raise ValueError(f"Language must be one of {', '.join(LANGUAGES)}")
    return v


class PersonIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    relation: str = Field(default="", max_length=40)
    phone: str
    city: str = Field(max_length=80)
    language: str
    channel: Literal["call", "none"] = "call"

    @field_validator("name", "relation", mode="before")
    @classmethod
    def strip(cls, v: Any) -> Any:
        return v.strip() if isinstance(v, str) else v

    @field_validator("phone", mode="before")
    @classmethod
    def normalize_phone(cls, v: Any) -> str:
        return _norm_phone(v)

    @field_validator("city", mode="before")
    @classmethod
    def normalize_city(cls, v: Any) -> str:
        return _norm_city(v)

    @field_validator("language")
    @classmethod
    def known_language(cls, v: str) -> str:
        return _known_language(v)


class PersonPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=60)
    relation: str | None = Field(default=None, max_length=40)
    phone: str | None = None
    city: str | None = Field(default=None, max_length=80)
    language: str | None = None
    channel: Literal["call", "none"] | None = None

    @field_validator("name", "relation", mode="before")
    @classmethod
    def strip(cls, v: Any) -> Any:
        return v.strip() if isinstance(v, str) else v

    @field_validator("phone", mode="before")
    @classmethod
    def normalize_phone(cls, v: Any) -> Any:
        return v if v is None else _norm_phone(v)

    @field_validator("city", mode="before")
    @classmethod
    def normalize_city(cls, v: Any) -> Any:
        return v if v is None else _norm_city(v)

    @field_validator("language")
    @classmethod
    def known_language(cls, v: Any) -> Any:
        return v if v is None else _known_language(v)


class CheckIn(BaseModel):
    scenario: Literal["live", "airport-fire-2024"] = "live"
    auto_call: bool = True


class MonitorIn(BaseModel):
    enabled: bool | None = None
    interval_min: int | None = Field(default=None, ge=1, le=1440)


class SettingsIn(BaseModel):
    organizer_name: str | None = Field(default=None, max_length=60)
    monitor: MonitorIn | None = None


class AskIn(BaseModel):
    question: str = Field(min_length=2, max_length=300)


# ---------- health ----------


def _reaches_me(url: str) -> bool:
    """Does this public URL lead back to this very process? Used for a PUBLIC_URL typed into .env."""
    try:
        request = urllib.request.Request(f"{url}/twilio/ping", headers={"User-Agent": "family-watch"})
        with urllib.request.urlopen(request, timeout=5) as response:  # noqa: S310 - https URL from .env
            return json.loads(response.read().decode()).get("nonce") == BOOT_NONCE
    except Exception:  # noqa: BLE001
        return False


_strikes = {"claude": 0, "twilio": 0}


def _set_health(name: str, ok: bool, detail: str) -> None:
    """One missed ping on shaky Wi-Fi is not an outage: 'unreachable' turns the light red on the second miss."""
    if not ok and "unreachable" in detail:
        _strikes[name] += 1
        if _strikes[name] < 2 and HEALTH[name]["ok"] is not False:
            return
    else:
        _strikes[name] = 0
    HEALTH[name] = {"ok": ok, "detail": detail}


async def refresh_health() -> None:
    _set_health("claude", *await brain.ping())
    if twilio_ready():
        _set_health("twilio", *await asyncio.to_thread(phone.account_info))
    else:
        _set_health("twilio", False, "Add Twilio keys to .env")
    url = config.env_url()
    if not url:
        config.env_url_ok = None
    elif not config.tunnel_url():
        config.env_url_ok = await asyncio.to_thread(_reaches_me, url)


def health_view() -> dict[str, dict[str, Any]]:
    if not env("TAVILY_API_KEY"):
        tavily = {"ok": False, "detail": "Tavily key missing"}
    elif search.last_status["ok"] is False:
        tavily = {"ok": False, "detail": search.last_status["detail"]}
    else:
        tavily = {"ok": True, "detail": ""}
    if config.tunnel_url():
        tunnel = {"ok": True, "detail": ""}
    elif public_url():
        tunnel = {"ok": True, "detail": "Using PUBLIC_URL from .env"}
    else:
        tunnel = {"ok": False, "detail": TUNNEL_DOWN}
    return {"claude": HEALTH["claude"], "tavily": tavily, "twilio": HEALTH["twilio"], "tunnel": tunnel}


def calls_blocked() -> str | None:
    """Why a call cannot be placed right now, or None when it can."""
    if not twilio_ready():
        return "Calls are off: add Twilio keys to .env"
    if HEALTH["twilio"]["ok"] is False:
        return f"Calls are off: {HEALTH['twilio']['detail']}"
    if not public_url():
        return TUNNEL_DOWN
    return None


# ---------- state ----------


def _find_person(data: dict[str, Any], person_id: str) -> dict[str, Any] | None:
    return next((p for p in data["people"] if p["id"] == person_id), None)


def _public_alert(alert: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in alert.items() if k not in ("evidence", "results_hash", "who")}


@app.get("/api/state")
def get_state() -> dict[str, Any]:
    data = store.snapshot()
    now = _now()
    blocked = calls_blocked()
    status = {
        p["id"]: person_status(
            p, data["alerts"].get(p["id"]), data["calls"].get(p["id"]),
            now=now, calls_blocked=blocked, check_error=data["check_errors"].get(p["id"]),
        )
        for p in data["people"]
    }
    return {
        "people": data["people"],
        "alerts": {pid: _public_alert(a) for pid, a in data["alerts"].items()},
        "calls": data["calls"],
        "status": status,
        "progress": dict(store.progress),
        "events": data["events"][-100:],
        "questions": data["questions"],
        "health": health_view(),
        "settings": data["settings"],
        "next_check_at": data["next_check_at"],
        "check_errors": data["check_errors"],
        "config": {
            "twilio_ready": twilio_ready(),
            "public_url": public_url(),
            "calls_blocked": blocked,
            "languages": public_languages(),
        },
        "checking": store.checking,
        "last_check_at": data["last_check_at"],
        "last_error": data["last_error"],
    }


@app.post("/api/people", status_code=201)
def add_person(body: PersonIn) -> dict[str, Any]:
    person = {"id": new_id("p"), **body.model_dump()}

    def fn(d: dict[str, Any]) -> bool:
        if any(p["phone"] == person["phone"] and p["name"].casefold() == person["name"].casefold() for p in d["people"]):
            return False
        d["people"].append(person)
        return True

    if not store.update(fn):
        raise HTTPException(409, "This person is already on the list")
    return person


@app.patch("/api/people/{person_id}")
def edit_person(person_id: str, body: PersonPatch) -> dict[str, Any]:
    changes = {k: v for k, v in body.model_dump().items() if v is not None}

    def fn(d: dict[str, Any]) -> dict[str, Any] | None:
        person = _find_person(d, person_id)
        if not person:
            return None
        # The message was written for this name, relation, place and language: a change makes it wrong.
        if any(k in changes and changes[k] != person.get(k) for k in ("name", "relation", "city", "language")):
            d["alerts"].pop(person_id, None)
            d["calls"].pop(person_id, None)
            d["check_errors"].pop(person_id, None)
        person.update(changes)
        return person

    person = store.update(fn)
    if not person:
        raise HTTPException(404, "No such person")
    return person


@app.delete("/api/people/{person_id}")
def remove_person(person_id: str) -> dict[str, bool]:
    def fn(d: dict[str, Any]) -> bool:
        before = len(d["people"])
        d["people"] = [p for p in d["people"] if p["id"] != person_id]
        for key in ("alerts", "calls", "check_errors", "questions", "auto_calls"):
            d[key].pop(person_id, None)
        return len(d["people"]) != before

    if not store.update(fn):
        raise HTTPException(404, "No such person")
    return {"ok": True}


@app.post("/api/reset")
def reset() -> dict[str, bool]:
    def fn(d: dict[str, Any]) -> None:
        for key in ("alerts", "calls", "call_alerts", "check_errors", "questions", "auto_calls"):
            d[key] = {}
        d["events"] = []
        d["last_check_at"], d["last_error"] = None, None

    store.update(fn)
    return {"ok": True}


@app.put("/api/settings")
def put_settings(body: SettingsIn) -> dict[str, Any]:
    def fn(d: dict[str, Any]) -> dict[str, Any]:
        settings = d["settings"]
        if body.organizer_name is not None:
            settings["organizer_name"] = body.organizer_name.strip()
        if body.monitor is not None:
            monitor = settings["monitor"]
            if body.monitor.enabled is not None:
                monitor["enabled"] = body.monitor.enabled
            if body.monitor.interval_min is not None:
                monitor["interval_min"] = body.monitor.interval_min
            d["next_check_at"] = (
                _iso(_now() + timedelta(minutes=monitor["interval_min"])) if monitor["enabled"] else None
            )
        return settings

    return store.update(fn)


# ---------- check ----------


def _reason(error: BaseException) -> str:
    if isinstance(error, (asyncio.TimeoutError, TimeoutError)):
        return "timed out"
    if isinstance(error, (search.SearchError, brain.BrainError)):
        return str(error)
    return "unexpected error (see the server log)"


async def _shared_search(person: dict[str, Any], scenario: str, memo: dict[Any, asyncio.Future], depth: str):
    """Two relatives in the same place share one set of searches."""
    key = (scenario, config.place(person["city"]).lower())
    if key not in memo:
        memo[key] = asyncio.ensure_future(search.search_near(person, scenario, depth))
    return await memo[key]


def _no_results_alert(person: dict[str, Any], scenario: str, meta: dict[str, Any]) -> dict[str, Any]:
    ts = now_iso()
    return {
        "id": new_id("a"), "person_id": person["id"], "created_at": ts, "checked_at": ts,
        "scenario": scenario, "scenario_label": SCENARIOS[scenario]["label"],
        "level": "clear", "hazard": "none",
        "headline_en": f"No alerts found near {person['city']}",
        "summary_en": f"Tavily found no recent reports for {config.place(person['city'])}.",
        "message_native": "", "message_en": "", "sources": [],
        "origin": "no-results", "search": meta, "timing": {"search_ms": meta.get("ms", 0), "claude_ms": 0},
        "evidence": [], "results_hash": "", "who": "",
    }


async def _assess_person(person: dict[str, Any], scenario: str, memo: dict[Any, asyncio.Future], depth: str) -> dict[str, Any]:
    pid = person["id"]
    replay = bool(SCENARIOS[scenario].get("replay"))
    organizer = store.snapshot()["settings"].get("organizer_name", "")
    origin = "live"

    store.progress[pid] = {"step": "searching", "text": f"Tavily: searching near {person['city']}"}
    try:
        results, meta = await _shared_search(person, scenario, memo, depth)
        failed = sum(1 for q in meta["queries"] if not q["ok"])
        store.log(pid, "search",
                  f"Tavily: {len(results)} articles from {len(meta['queries'])} searches in {meta['ms'] / 1000:.1f} s"
                  + (f" ({failed} search failed)" if failed else ""))
    except search.SearchError as e:
        saved = fixtures.load(scenario, person["city"]) if replay else None
        if not saved:
            raise
        results, origin = saved, "fixture"
        meta = {"queries": [], "results": len(saved), "partial": False, "ms": 0}
        store.log(pid, "search", f"Tavily unavailable ({e}): used {len(saved)} saved articles for this replay")

    if not results:
        store.log(pid, "assess", "No articles found, so there was nothing for Claude to read")
        return _no_results_alert(person, scenario, meta)

    digest, me = search.results_hash(results), brain.who(person, organizer)
    cache_key = f"{scenario}:{pid}"
    data = store.snapshot()
    cached = data["replay_cache"].get(cache_key) if replay else None
    timing = {"search_ms": meta.get("ms", 0), "claude_ms": 0}

    # Same articles as last time: the message is still right, so do not pay Claude to rewrite it.
    for candidate, same_alert in ((data["alerts"].get(pid), True), (cached, False)):
        if not candidate or candidate.get("scenario") != scenario or candidate.get("who") != me:
            continue
        if candidate.get("results_hash") != digest or candidate.get("origin") not in ("live", "fixture"):
            continue
        if not replay and _now() - parse(candidate["created_at"]) > REUSE_WINDOW:
            continue
        ts = now_iso()
        alert = {**candidate, "checked_at": ts, "search": meta, "timing": timing, "origin": origin}
        if not same_alert:
            alert.update(id=new_id("a"), person_id=pid, created_at=ts)
        store.log(pid, "assess",
                  f"Same {len(results)} articles as the last check: message kept ({brain.LEVEL_LABELS[alert['level']]})")
        return alert

    language = LANGUAGES[person["language"]]["name_en"]
    store.progress[pid] = {"step": "reading",
                           "text": f"Claude: reading {len(results)} articles, writing the call in {language}"}
    try:
        alert = await asyncio.wait_for(
            brain.assess(person, results, scenario, organizer=organizer, meta=meta), timeout=CLAUDE_TIMEOUT_S
        )
    except (brain.BrainError, asyncio.TimeoutError) as e:
        reason = "Claude timed out" if isinstance(e, asyncio.TimeoutError) else str(e)
        if cached and cached.get("who") == me:  # never reuse a message written for someone else
            ts = now_iso()
            store.log(pid, "assess", f"Claude unavailable ({reason}): used this person's saved message")
            return {**cached, "id": new_id("a"), "person_id": pid, "created_at": ts, "checked_at": ts,
                    "origin": "cached", "search": meta, "timing": timing}
        raise brain.BrainError(reason) from e

    alert["origin"] = origin
    store.log(pid, "assess",
              f"Claude cited {len(alert['sources'])} of {len(results)} articles in "
              f"{alert['timing']['claude_ms'] / 1000:.1f} s: {brain.LEVEL_LABELS[alert['level']]}")
    if replay:
        store.update(lambda d: d["replay_cache"].__setitem__(cache_key, alert))
    return alert


def _auto_call_allowed(person_id: str, scenario: str) -> str | None:
    """None when an automatic call may go out; otherwise the reason it will not."""
    data = store.snapshot()
    if (data["calls"].get(person_id) or {}).get("status") in OPEN:
        return "a call is already underway"
    if scenario != "live":
        return None  # a replay is started by hand, on purpose
    last = data["auto_calls"].get(person_id)
    if not last:
        return None
    age = _now() - parse(last["at"])
    if last.get("answered") and age < RECALL_ANSWERED:
        return "they already answered a call about this in the last 6 hours"
    if not last.get("answered") and age < RECALL_UNANSWERED:
        return "an automatic call was tried in the last 30 minutes"
    return None


def start_check(scenario: str, auto_call: bool, depth: str = "advanced", source: str = "manual") -> None:
    if store.checking:
        raise HTTPException(409, "A check is already running")
    people = store.snapshot()["people"]
    if not people:
        raise HTTPException(400, "Add a family member first")
    store.checking = True
    store.progress = {p["id"]: {"step": "queued", "text": "Waiting to start"} for p in people}
    who = "Automatic check" if source == "monitor" else SCENARIOS[scenario]["label"]
    store.log(None, "check", f"{who} started for {len(people)} {'person' if len(people) == 1 else 'people'}")
    _spawn(_run_check(people, scenario, auto_call, depth))


async def _run_check(people: list[dict[str, Any]], scenario: str, auto_call: bool, depth: str = "advanced") -> None:
    store.checking = True
    errors: list[str] = []
    alerts: list[dict[str, Any]] = []
    memo: dict[Any, asyncio.Future] = {}
    try:
        outcomes = await asyncio.gather(
            *(asyncio.wait_for(_assess_person(p, scenario, memo, depth), timeout=PERSON_TIMEOUT_S) for p in people),
            return_exceptions=True,
        )
        for person, outcome in zip(people, outcomes):
            pid = person["id"]
            if isinstance(outcome, BaseException):
                if not isinstance(outcome, (search.SearchError, brain.BrainError, asyncio.TimeoutError)):
                    log.error("Check failed for %s: %r", person["name"], outcome)
                reason = _reason(outcome)
                errors.append(f"{person['name']}: {reason}")
                failure = {"message": reason, "at": now_iso()}

                def fail(d: dict[str, Any], pid: str = pid, failure: dict[str, str] = failure) -> None:
                    if _find_person(d, pid):
                        d["check_errors"][pid] = failure

                store.update(fail)
                store.log(pid, "error", f"Check failed: {reason}")
                continue

            def save(d: dict[str, Any], a: dict[str, Any] = outcome) -> bool:
                if not _find_person(d, a["person_id"]):
                    return False  # removed during the check: drop the alert
                d["alerts"][a["person_id"]] = a
                d["check_errors"].pop(a["person_id"], None)
                return True

            if store.update(save):
                alerts.append(outcome)
            store.progress.pop(pid, None)

        if auto_call:
            by_id = {p["id"]: p for p in store.snapshot()["people"]}  # re-read: skip anyone removed
            for alert in alerts:
                person = by_id.get(alert["person_id"])
                if not person or alert["level"] != "act" or person["channel"] != "call" or not alert["message_native"]:
                    continue
                blocked = calls_blocked()
                if blocked:
                    errors.append(f"{person['name']}: not called. {blocked}")
                    store.log(person["id"], "error", f"Not called: {blocked}")
                    continue
                why_not = _auto_call_allowed(person["id"], scenario)
                if why_not:
                    store.log(person["id"], "call", f"Not called again: {why_not}")
                    continue
                store.progress[person["id"]] = {"step": "calling", "text": "Calling"}
                call = await _start_call(person, alert, auto=True)
                if call.get("error"):
                    errors.append(f"{person['name']}: {call['error']}")
    finally:
        store.checking = False
        store.progress = {}

        def finish(d: dict[str, Any]) -> None:
            if alerts:  # "last check" moves only when at least one person was really checked
                d["last_check_at"] = now_iso()
            d["last_error"] = "; ".join(errors) or None

        store.update(finish)


@app.post("/api/check", status_code=202)
async def check(body: CheckIn) -> dict[str, bool]:
    start_check(body.scenario, body.auto_call)
    return {"started": True}


# ---------- calls ----------


def _phone_busy(data: dict[str, Any], number: str, exclude: str) -> bool:
    """Is another person's call to this same phone number in flight? (Two relatives can share a landline.)"""
    phones = {p["id"]: p["phone"] for p in data["people"]}
    return any(
        pid != exclude and phones.get(pid) == number and call["status"] in OPEN and call["status"] != "waiting"
        for pid, call in data["calls"].items()
    )


async def _start_call(person: dict[str, Any], alert: dict[str, Any], *, attempt: int = 1, auto: bool = False) -> dict[str, Any]:
    pid, ts = person["id"], now_iso()
    busy = _phone_busy(store.snapshot(), person["phone"], pid)
    call = {
        "id": new_call_id(),
        "person_id": pid,
        "alert_id": alert["id"],
        "sid": None,
        "status": "waiting" if busy else "queued",
        "digits": [],
        "safe": False,
        "help": False,
        "attempt": attempt,
        "plays": 0,
        "retry_at": None,
        "final": False,
        "auto": auto,
        "outcome_at": None,
        "created_at": ts,
        "updated_at": ts,
        "error": None,
    }

    def save(d: dict[str, Any]) -> None:
        d["calls"][pid] = call
        d["call_alerts"][call["id"]] = _public_alert(alert)
        live = {c["id"] for c in d["calls"].values()}
        d["call_alerts"] = {cid: a for cid, a in d["call_alerts"].items() if cid in live}

    store.update(save)
    if busy:
        store.log(pid, "call", "Waiting: another call to this phone is underway")
        return call
    return await _place(person, alert, call)


async def _place(person: dict[str, Any], alert: dict[str, Any], call: dict[str, Any]) -> dict[str, Any]:
    pid = person["id"]
    attempt = call.get("attempt", 1)
    store.log(pid, "call", f"Calling {phone.mask(person['phone'])}" + (f" (attempt {attempt})" if attempt > 1 else ""))
    try:
        sid = await phone.place_call(person, alert, call["id"])
        changes: dict[str, Any] = {"sid": sid, "status": "queued"}
        if call.get("auto") and alert.get("scenario") == "live":
            stamp = {"at": now_iso(), "answered": False}
            store.update(lambda d: d["auto_calls"].__setitem__(pid, stamp))
    except phone.PhoneError as e:
        changes = {"status": "failed", "error": str(e)}
        store.log(pid, "error", str(e))
    return _update_call(pid, call["id"], changes) or {**call, **changes}


def _update_call(person_id: str, call_id: str, changes: dict[str, Any]) -> dict[str, Any] | None:
    def fn(d: dict[str, Any]) -> dict[str, Any] | None:
        call = d["calls"].get(person_id)
        if not call or call["id"] != call_id:
            return None  # a newer call replaced this one
        call.update(changes, updated_at=now_iso())
        return call

    return store.update(fn)


RANK = {"waiting": 0, "queued": 1, "ringing": 2, "in-progress": 3}


def _mark_status(person_id: str, call: dict[str, Any], status: str | None) -> None:
    """Apply a status Twilio reported. Only moves forward, and writes one line to the trail per change."""
    if not status:
        return
    mapped = "queued" if status == "initiated" else status
    current = call["status"]
    if current in TERMINAL:
        return
    if mapped == current or RANK.get(mapped, 9) < RANK.get(current, 0):
        _update_call(person_id, call["id"], {})  # touch, so polling stays throttled
        return
    changes: dict[str, Any] = {"status": mapped}
    text = None
    if mapped == "ringing":
        text = "Ringing"
    elif mapped == "in-progress":
        text = "Answered"

        def answered(d: dict[str, Any]) -> None:
            if call.get("auto") and person_id in d["auto_calls"]:
                d["auto_calls"][person_id]["answered"] = True

        store.update(answered)
    elif mapped == "completed":
        text = "Call ended" if call.get("safe") or call.get("help") else "Call ended without a confirmation"
    elif mapped in ("no-answer", "busy"):
        text = "No answer" if mapped == "no-answer" else "Line busy"
        changes["error"] = text
    elif mapped in ("failed", "canceled"):
        text = f"Call {mapped}"
        changes["error"] = text
    _update_call(person_id, call["id"], changes)
    if text:
        store.log(person_id, "call", text)


@app.post("/api/call/{person_id}")
async def call_now(person_id: str) -> dict[str, Any]:
    data = store.snapshot()
    person = _find_person(data, person_id)
    if not person:
        raise HTTPException(404, "No such person")
    alert = data["alerts"].get(person_id)
    if not alert:
        raise HTTPException(409, "Run a check first so there is a message to send")
    if not alert.get("message_native"):
        raise HTTPException(409, "Nothing to say: no alerts were found")
    if person["channel"] != "call":
        raise HTTPException(409, "This person is set to Dashboard only")
    if (data["calls"].get(person_id) or {}).get("status") in OPEN:
        raise HTTPException(409, "A call is already underway")
    blocked = calls_blocked()
    if blocked:
        raise HTTPException(503, blocked)
    if store.checking:
        raise HTTPException(409, "Wait for the check to finish")
    call = await _start_call(person, alert)
    if call.get("error"):
        raise HTTPException(502, call["error"])
    return call


# ---------- questions ----------


def _new_question(person_id: str, via: str, asked: str) -> dict[str, Any]:
    question = {
        "id": new_id("q"), "at": now_iso(), "via": via, "asked": asked.strip()[:300], "asked_en": "",
        "answer_native": "", "answer_en": "", "sources": [], "status": "pending",
    }

    def fn(d: dict[str, Any]) -> None:
        items = d["questions"].setdefault(person_id, [])
        items.append(question)
        del items[:-10]

    store.update(fn)
    return question


def _get_question(person_id: str, question_id: str) -> dict[str, Any] | None:
    return next((q for q in store.snapshot()["questions"].get(person_id, []) if q["id"] == question_id), None)


def _set_question(person_id: str, question_id: str, changes: dict[str, Any]) -> dict[str, Any] | None:
    def fn(d: dict[str, Any]) -> dict[str, Any] | None:
        for q in d["questions"].get(person_id, []):
            if q["id"] == question_id:
                q.update(changes)
                return q
        return None

    return store.update(fn)


async def _answer_question(person_id: str, question_id: str, alert: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """Fresh Tavily search plus what Claude already read, then a short answer in the person's language."""
    data = store.snapshot()
    person = _find_person(data, person_id)
    current = data["alerts"].get(person_id)
    if current and (alert is None or current["id"] == alert["id"]):
        alert = current  # the stored alert also carries the articles Claude read
    question = _get_question(person_id, question_id)
    if not person or not alert or not question:
        return _set_question(person_id, question_id, {"status": "failed"})
    store.log(person_id, "question", f"Asked: {question['asked']}")
    try:
        fresh = await search.search_question(person, alert)
        seen: set[str] = set()
        results = []
        for item in [*alert.get("evidence", []), *fresh]:
            if item["url"] not in seen:
                seen.add(item["url"])
                results.append(item)
        out = await asyncio.wait_for(
            brain.answer(person, alert, question["asked"], results[:14]), timeout=ANSWER_TIMEOUT_S
        )
        changes = {**out, "status": "answered"}
        store.log(person_id, "question", f"Answered: {out['answer_en']}")
    except (brain.BrainError, asyncio.TimeoutError) as e:
        changes = {"status": "failed"}
        store.log(person_id, "error", f"Could not answer the question: {_reason(e)}")
    return _set_question(person_id, question_id, changes)


@app.post("/api/ask/{person_id}")
async def ask(person_id: str, body: AskIn) -> dict[str, Any]:
    data = store.snapshot()
    if not _find_person(data, person_id):
        raise HTTPException(404, "No such person")
    if not data["alerts"].get(person_id):
        raise HTTPException(409, "Run a check first so there is something to ask about")
    question = _new_question(person_id, "dashboard", body.question)
    return await _answer_question(person_id, question["id"]) or question


# ---------- Twilio webhooks ----------


def _xml(body: str) -> Response:
    return Response(content=body, media_type="application/xml")


async def _verified_form(request: Request) -> dict[str, str]:
    form = {k: str(v) for k, v in (await request.form()).items()}
    path = request.url.path + (f"?{request.url.query}" if request.url.query else "")
    if not phone.valid_signature(path, form, request.headers.get("X-Twilio-Signature")):
        # Trial calls arrive via a Twilio proxy without a signature; block only in strict mode.
        if env("FW_STRICT_SIGNATURE") == "1":
            raise HTTPException(403, "Invalid Twilio signature")
    return form


def _call_context(call_id: str, form: dict[str, str]) -> tuple[str, dict[str, Any], dict[str, Any], str] | None:
    """(person_id, call, alert, language) for a webhook, or None when the call is unknown."""
    found = store.find_call(call_id)
    data = store.snapshot()
    alert = data["call_alerts"].get(call_id)
    if not found or not alert:
        return None
    person_id, call = found
    # The call id in the URL is unguessable, and Twilio's own id for the call must match the one it gave us.
    if call.get("sid") and form.get("CallSid") and form["CallSid"] != call["sid"]:
        raise HTTPException(403, "Wrong call")
    person = _find_person(data, person_id)
    return person_id, call, alert, (person or {}).get("language", "en")


def _play(person_id: str, call: dict[str, Any], alert: dict[str, Any], lang: str, attempt: int = 0) -> Response:
    """Speak the alert again, unless this call has already heard it enough."""
    if call.get("plays", 0) >= MAX_PLAYS:
        return _xml(phone.bye_twiml(lang))
    _update_call(person_id, call["id"], {"plays": call.get("plays", 0) + 1})
    return _xml(phone.alert_twiml(alert, lang, call["id"], attempt=attempt))


@app.get("/twilio/ping")
def twilio_ping() -> dict[str, str]:
    return {"nonce": BOOT_NONCE}


@app.post("/twilio/voice")
async def twilio_voice(request: Request, call_id: str) -> Response:
    """Twilio fetches the call script here when the person answers."""
    form = await _verified_form(request)
    context = _call_context(call_id, form)
    if not context:
        return _xml(phone.hangup_twiml())
    person_id, call, alert, lang = context
    _mark_status(person_id, call, "in-progress")
    return _play(person_id, call, alert, lang)


@app.post("/twilio/gather")
async def twilio_gather(request: Request, call_id: str, noinput: int = 0) -> Response:
    form = await _verified_form(request)
    context = _call_context(call_id, form)
    if not context:
        return _xml(phone.hangup_twiml())
    person_id, call, alert, lang = context

    digit = (form.get("Digits") or "").strip()[:1]
    if digit:
        _update_call(person_id, call_id, {"digits": [*call["digits"], digit]})
    if digit == "2":  # the last key pressed wins
        _update_call(person_id, call_id, {"safe": True, "help": False, "outcome_at": now_iso()})
        store.log(person_id, "key", "Pressed 2: safe")
        return _xml(phone.thanks_twiml(alert, lang))
    if digit == "3":
        _update_call(person_id, call_id, {"help": True, "safe": False, "outcome_at": now_iso()})
        store.log(person_id, "key", "Pressed 3: needs help")
        store.log(person_id, "needs_you", "Needs you: they pressed 3 for help")
        return _xml(phone.help_twiml(lang))
    if digit == "4" and ask_enabled(lang):
        store.log(person_id, "key", "Pressed 4: asking a question")
        return _xml(phone.ask_twiml(lang, call_id))
    if digit:
        store.log(person_id, "key", f"Pressed {digit}: message repeated")
        return _play(person_id, call, alert, lang)
    if noinput >= 2:
        return _xml(phone.hangup_twiml())
    return _play(person_id, call, alert, lang, attempt=noinput)


@app.post("/twilio/ask")
async def twilio_ask(request: Request, call_id: str) -> Response:
    """The person spoke a question. Start answering in the background and hold the line."""
    form = await _verified_form(request)
    context = _call_context(call_id, form)
    if not context:
        return _xml(phone.hangup_twiml())
    person_id, _call, alert, lang = context
    if not ask_enabled(lang):
        return _xml(phone.menu_twiml(lang, call_id))
    speech = (form.get("SpeechResult") or "").strip()
    if not speech:
        return _xml(phone.menu_twiml(lang, call_id, before=LANGUAGES[lang]["unheard"]))
    question = _new_question(person_id, "phone", speech)
    _spawn(_answer_question(person_id, question["id"], alert))
    return _xml(phone.wait_twiml(lang, call_id, question["id"], 0))


@app.post("/twilio/answer")
async def twilio_answer(request: Request, call_id: str, qid: str, n: int = 1) -> Response:
    form = await _verified_form(request)
    context = _call_context(call_id, form)
    if not context:
        return _xml(phone.hangup_twiml())
    person_id, _call, _alert, lang = context
    question = _get_question(person_id, qid)
    if question and question["status"] == "answered":
        return _xml(phone.menu_twiml(lang, call_id, before=question["answer_native"]))
    if not question or question["status"] == "failed" or n >= 6:
        return _xml(phone.menu_twiml(lang, call_id, before=LANGUAGES[lang].get("unknown")))
    return _xml(phone.wait_twiml(lang, call_id, qid, n))


@app.post("/twilio/status", status_code=204)
async def twilio_status(request: Request, call_id: str) -> Response:
    form = await _verified_form(request)
    context = _call_context(call_id, form)
    if context and form.get("CallStatus"):
        _mark_status(context[0], context[1], form["CallStatus"])
    return Response(status_code=204)


# ---------- engine: runs every 2 seconds whether or not the page is open ----------


async def tick() -> None:
    now = _now()
    data = store.snapshot()
    people = {p["id"]: p for p in data["people"]}

    for pid, call in data["calls"].items():
        person = people.get(pid)
        status = call["status"]
        alert = data["call_alerts"].get(call["id"])
        age = now - parse(call["created_at"])

        if status in OPEN:
            # "Lost track" means no word from Twilio for 5 minutes, not that the call is long.
            if age > CALL_EXPIRE and now - parse(call["updated_at"]) > CALL_EXPIRE:
                _update_call(pid, call["id"], {"status": "failed", "error": "Lost track of this call"})
                store.log(pid, "error", "Lost track of this call: closed after 5 minutes")
            elif status == "waiting":
                if person and alert and not _phone_busy(data, person["phone"], pid):
                    await _place(person, alert, call)
            elif call.get("sid") and now - parse(call["updated_at"]) >= timedelta(seconds=3):
                _mark_status(pid, call, await asyncio.to_thread(phone.fetch_status, call["sid"]))
            continue

        if call.get("safe") or call.get("help") or call.get("final"):
            continue

        if call.get("retry_at"):
            if parse(call["retry_at"]) <= now and person and alert and not _phone_busy(data, person["phone"], pid):
                await _start_call(person, alert, attempt=call.get("attempt", 1) + 1, auto=bool(call.get("auto")))
            continue

        # The call ended with no 2 and no 3: try once more for an urgent alert, then hand it to the organizer.
        current = (data["alerts"].get(pid) or {}).get("id") == call.get("alert_id")
        urgent = bool(alert) and alert["level"] == "act"
        if (person and current and urgent and person["channel"] == "call"
                and call.get("attempt", 1) < MAX_ATTEMPTS and not calls_blocked()):
            retry_at = _iso(now + timedelta(seconds=config.retry_seconds()))
            _update_call(pid, call["id"], {"retry_at": retry_at})
            store.log(pid, "retry", f"No confirmation. Will call again at {clock(retry_at)}")
        else:
            _update_call(pid, call["id"], {"final": True})
            if current and urgent:
                store.log(pid, "needs_you", "Needs you: no confirmation after the last call")

    # Automatic checks
    monitor = data["settings"]["monitor"]
    if monitor.get("enabled") and data["people"]:
        due = data.get("next_check_at")
        if not due or parse(due) <= now:
            if not store.checking:
                if due:
                    with suppress(HTTPException):
                        start_check("live", True, depth="basic", source="monitor")
                nxt = _iso(now + timedelta(minutes=monitor.get("interval_min", 30)))
                store.update(lambda d: d.__setitem__("next_check_at", nxt))

    global _health_at
    if time.monotonic() - _health_at > HEALTH_EVERY_S:
        _health_at = time.monotonic()
        _spawn(refresh_health())


async def engine_loop() -> None:
    while True:
        try:
            await tick()
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - the engine must survive any single bad tick
            log.exception("engine tick failed")
        await asyncio.sleep(TICK_S)


# ---------- page ----------

WEB_DIR.mkdir(exist_ok=True)
app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
