"""Offline checks: no Tavily, Claude or Twilio calls. Run: uv run python -m family_watch.selftest"""

from __future__ import annotations

import asyncio
import os
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient
from twilio.request_validator import RequestValidator

from . import app as app_module
from . import brain, config, phone, search
from .status import person_status
from .store import _empty, new_id, now_iso, store

PUBLIC = "https://example.trycloudflare.com"
TOKEN = "test-token"

ALERT = {
    "id": "a_test",
    "person_id": "",
    "created_at": "2024-09-10T01:00:00Z",
    "checked_at": "2024-09-10T01:00:00Z",
    "scenario": "airport-fire-2024",
    "scenario_label": "Replay",
    "level": "act",
    "hazard": "fire",
    "headline_en": "Evacuation order near Rancho Santa Margarita",
    "summary_en": "Test.",
    "message_native": "Hola María. Esto es una prueba. Si necesita ayuda, llame al 911.",
    "message_en": "Hi María. This is a test. If you need help, call 911.",
    "sources": [],
    "origin": "live",
    "search": {"queries": [], "results": 0, "partial": False, "ms": 0},
}

RESULTS = [
    {"title": "Evacuation order", "url": "https://news.example/one", "published_date": "2024-09-10",
     "content": "Evacuation order for Rancho Santa Margarita.", "official": False},
    {"title": "Fire update", "url": "https://ocfa.org/update", "published_date": "2024-09-10",
     "content": "Airport Fire update.", "official": True},
]


def fake_env(name: str) -> str | None:
    return {
        "TWILIO_ACCOUNT_SID": "AC_test",
        "TWILIO_AUTH_TOKEN": TOKEN,
        "TWILIO_FROM_NUMBER": "+15005550006",
        "PUBLIC_URL": PUBLIC,
    }.get(name)


def signed(client: TestClient, path: str, form: dict[str, str]):
    sig = RequestValidator(TOKEN).compute_signature(PUBLIC + path, form)
    # Arrives through the tunnel, like real Twilio traffic
    return client.post(path, data=form, headers={"X-Twilio-Signature": sig, "host": "example.trycloudflare.com"})


async def fake_assess(person, results, scenario, *, organizer="", meta=None):
    ts = now_iso()
    return {**ALERT, "id": new_id("a"), "person_id": person["id"], "created_at": ts, "checked_at": ts,
            "scenario": scenario, "message_native": f"Hola {person['name']}. Llame al nueve uno uno.",
            "search": meta or ALERT["search"], "timing": {"search_ms": 0, "claude_ms": 1},
            "evidence": results, "results_hash": search.results_hash(results), "who": brain.who(person, organizer)}


async def failing_search(*_a, **_k):
    raise search.SearchError("Tavily timed out")


async def failing_assess(*_a, **_k):
    raise brain.BrainError("Claude rate limit reached")


async def no_health():
    return None


def state_of(client: TestClient, person_id: str) -> dict:
    return client.get("/api/state").json()["status"][person_id]


def main() -> None:
    tmp = Path(tempfile.mkdtemp()) / "state.json"
    store.path, store.data = tmp, _empty()
    patches = [mock.patch(f"family_watch.{m}.env", fake_env) for m in ("config", "phone")]
    patches.append(mock.patch("family_watch.app.twilio_ready", lambda: True))
    patches.append(mock.patch("family_watch.phone.public_url", lambda: PUBLIC))
    patches.append(mock.patch("family_watch.app.public_url", lambda: PUBLIC))
    patches.append(mock.patch("family_watch.app.refresh_health", no_health))
    patches.append(mock.patch("family_watch.phone.fetch_status", lambda sid: None))
    for p in patches:
        p.start()
    client = TestClient(app_module.app, base_url="http://127.0.0.1")
    ok = 0

    # People: validation and normalization
    r = client.post("/api/people", json={"name": "María", "relation": "Grandma", "phone": "(714) 555-0123",
                                         "city": "rancho santa margarita, California.", "language": "es"})
    assert r.status_code == 201, r.text
    person = r.json()
    assert person["phone"] == "+17145550123" and person["channel"] == "call"
    assert person["city"] == "Rancho Santa Margarita"  # cleaned
    assert client.post("/api/people", json={"name": "X", "phone": "123", "city": "Irvine", "language": "es"}).status_code == 422
    assert client.post("/api/people", json={"name": "X", "phone": "+17145550123", "city": "Irvine", "language": "fr"}).status_code == 422
    dup = client.post("/api/people", json={"name": "maría", "phone": "17145550123", "city": "Irvine", "language": "es"})
    assert dup.status_code == 409, dup.text  # 11 digits accepted, duplicate refused
    assert config.clean_city("Dover,NJ.") == "Dover, NJ" and config.place("Dover, NJ") == "Dover, NJ"
    assert config.place("Irvine") == "Irvine, California"
    ok += 5

    # State shape
    s = client.get("/api/state").json()
    assert set(s) >= {"people", "alerts", "calls", "status", "progress", "events", "questions", "health",
                      "settings", "next_check_at", "check_errors", "config", "checking", "last_check_at", "last_error"}
    assert s["config"]["languages"]["vi"]["speech_lang"] == "vi-VN" and s["config"]["languages"]["es"]["ask"] is True
    assert s["status"][person["id"]]["state"] == "unchecked"
    ok += 1

    # Call now without an alert -> 409
    assert client.post(f"/api/call/{person['id']}").status_code == 409
    ok += 1

    # TwiML: gather with keypress menu, voice and language set
    alert = {**ALERT, "person_id": person["id"]}
    xml = phone.alert_twiml(alert, "es", "c_test")
    assert "<Gather" in xml and "numDigits=\"1\"" in xml and "es-US" in xml and "Polly.Lupe-Neural" in xml
    assert f"{PUBLIC}/twilio/gather?call_id=c_test" in xml
    assert config.LANGUAGES["es"]["drill"] in xml and config.LANGUAGES["es"]["menu"] in xml  # replay announces a test
    assert config.LANGUAGES["es"]["menu_ask"] in xml and "Presione 3" in xml
    assert config.LANGUAGES["es"]["drill"] not in phone.alert_twiml({**alert, "scenario": "live"}, "es", "c_test")
    assert "Presione 4" not in phone.alert_twiml(alert, "vi", "c_test")  # no spoken questions in Vietnamese yet
    ok += 1

    # Tunnel guard: from outside only /twilio/* is served
    assert client.get("/api/state", headers={"host": "abc.trycloudflare.com"}).status_code == 404
    assert client.get("/api/state", headers={"cf-connecting-ip": "1.2.3.4"}).status_code == 404
    ok += 1

    # Message safety: strip other phone numbers, keep 911 once, keep dates
    es = config.LANGUAGES["es"]
    cleaned = brain._safe_message("Llame al (714) 555-0100 ahora.", es)
    assert "555" not in cleaned and "(" not in cleaned and cleaned.count("nueve uno uno") == 1
    assert brain._safe_message("Si necesita ayuda, llame al nueve uno uno.", es).count("nueve uno uno") == 1
    assert brain._safe_message("Si necesita ayuda, llame al 9-1-1.", es).count("nueve uno uno") == 1
    assert "2024-09-10" in brain._safe_message("El 2024-09-10 hubo un incendio. Llame al 911.", es)
    assert "九一一" in brain._safe_message("请拨打９１１。", config.LANGUAGES["zh"])
    ok += 2

    # Place a call (Twilio mocked), then keys
    store.update(lambda d: d["alerts"].__setitem__(person["id"], alert))
    assert state_of(client, person["id"])["state"] == "act"
    with mock.patch("family_watch.phone._place_call_sync", return_value="CA_test"):
        r = client.post(f"/api/call/{person['id']}")
        assert r.status_code == 200, r.text
        call = r.json()
        assert call["sid"] == "CA_test" and len(call["id"]) > 20  # unguessable id
        assert client.post(f"/api/call/{person['id']}").status_code == 409  # a call is already open
    assert state_of(client, person["id"])["state"] == "calling"
    ok += 2

    # Unsigned webhook is refused in strict mode; a webhook for a different Twilio call is always refused
    with mock.patch("family_watch.app.env", lambda k: "1" if k == "FW_STRICT_SIGNATURE" else None):
        assert client.post(f"/twilio/gather?call_id={call['id']}", data={"Digits": "2"}).status_code == 403
    assert signed(client, f"/twilio/gather?call_id={call['id']}", {"Digits": "2", "CallSid": "CA_other"}).status_code == 403
    r = signed(client, f"/twilio/status?call_id={call['id']}", {"CallStatus": "ringing"})
    assert r.status_code == 204
    r = signed(client, f"/twilio/voice?call_id={call['id']}", {"CallStatus": "in-progress", "CallSid": "CA_test"})
    assert "<Gather" in r.text and config.LANGUAGES["es"]["drill"] in r.text
    assert state_of(client, person["id"])["state"] == "on_call"
    r = signed(client, f"/twilio/gather?call_id={call['id']}", {"Digits": "1"})
    assert "<Gather" in r.text
    r = signed(client, f"/twilio/gather?call_id={call['id']}", {"Digits": "3"})
    assert "necesita ayuda" in r.text and "<Hangup" in r.text
    st = state_of(client, person["id"])
    assert st["state"] == "needs_help" and st["needs_you"] is True
    r = signed(client, f"/twilio/gather?call_id={call['id']}", {"Digits": "2"})  # the last key wins
    assert "Gracias" in r.text and "<Hangup" in r.text
    s = client.get("/api/state").json()
    assert s["calls"][person["id"]]["safe"] is True and s["calls"][person["id"]]["digits"] == ["1", "3", "2"]
    assert s["status"][person["id"]]["state"] == "safe" and s["status"][person["id"]]["needs_you"] is False
    ok += 6

    # The message is spoken at most three times
    r = signed(client, f"/twilio/gather?call_id={call['id']}", {"Digits": "1"})  # third play
    assert "<Gather" in r.text
    r = signed(client, f"/twilio/gather?call_id={call['id']}", {"Digits": "1"})
    assert "Vamos a terminar" in r.text and "<Hangup" in r.text
    ok += 1

    # Spoken question: key 4 listens, the answer is prepared in the background, the line is held
    r = signed(client, f"/twilio/gather?call_id={call['id']}", {"Digits": "4"})
    assert 'input="speech"' in r.text and 'language="es-US"' in r.text
    r = signed(client, f"/twilio/ask?call_id={call['id']}", {"SpeechResult": ""})
    assert "No pude escuchar" in r.text and "<Gather" in r.text
    ok += 1

    # A new alert never inherits the old "safe"
    store.update(lambda d: d["alerts"].__setitem__(person["id"], {**alert, "id": "a_newer", "level": "watch"}))
    assert state_of(client, person["id"])["state"] == "watch"
    ok += 1

    # Status table: unconfirmed, incomplete, stale, dashboard-only act
    now = datetime.now(timezone.utc)
    base_call = {"id": "c1", "alert_id": "a_test", "status": "completed", "attempt": 2, "final": True,
                 "updated_at": now_iso(), "digits": []}
    st = person_status(person, alert, base_call, now=now)
    assert st["state"] == "unconfirmed" and st["needs_you"] is True
    st = person_status(person, alert, {**base_call, "final": False, "retry_at": now_iso(), "attempt": 1}, now=now)
    assert st["needs_you"] is False and st["retry_at"]
    clear = {**alert, "level": "clear", "search": {"partial": True}}
    assert person_status(person, clear, None, now=now)["state"] == "incomplete"
    old = {**alert, "scenario": "live", "level": "watch", "checked_at": "2024-09-10T01:00:00Z"}
    assert person_status(person, old, None, now=now)["stale"] is True
    st = person_status({**person, "channel": "none"}, alert, None, now=now)
    assert st["state"] == "act" and st["needs_you"] is True
    ok += 4

    # Dashboard-only people are never called, even through the API
    client.patch(f"/api/people/{person['id']}", json={"channel": "none"})
    store.update(lambda d: d["alerts"].__setitem__(person["id"], alert))
    assert client.post(f"/api/call/{person['id']}").status_code == 409
    client.patch(f"/api/people/{person['id']}", json={"channel": "call"})
    ok += 1

    # Engine: an unconfirmed urgent call is retried once, then handed to the organizer
    def unconfirmed(d):
        d["calls"][person["id"]].update(status="completed", safe=False, help=False, final=False, retry_at=None,
                                         attempt=1, alert_id=alert["id"])
        d["call_alerts"][d["calls"][person["id"]]["id"]] = alert

    store.update(unconfirmed)
    with mock.patch("family_watch.phone._place_call_sync", return_value="CA_retry"):
        asyncio.run(app_module.tick())
        first = store.snapshot()["calls"][person["id"]]
        assert first["retry_at"] and not first["final"]
        store.update(lambda d: d["calls"][person["id"]].update(retry_at="2024-01-01T00:00:00Z"))
        asyncio.run(app_module.tick())
        second = store.snapshot()["calls"][person["id"]]
        assert second["attempt"] == 2 and second["sid"] == "CA_retry" and second["id"] != first["id"]
        store.update(lambda d: d["calls"][person["id"]].update(status="no-answer"))
        asyncio.run(app_module.tick())
    st = state_of(client, person["id"])
    assert st["state"] == "no_answer" and st["needs_you"] is True
    ok += 2

    # A call we lost track of is closed instead of blocking Call now forever
    long_ago = (now - timedelta(minutes=9)).isoformat(timespec="seconds").replace("+00:00", "Z")
    store.update(lambda d: d["calls"][person["id"]].update(status="ringing", final=False, created_at=long_ago, updated_at=long_ago))
    asyncio.run(app_module.tick())
    assert store.snapshot()["calls"][person["id"]]["status"] == "failed"
    ok += 1

    # Replay survives Tavily being down (saved articles), and Claude being down (this person's saved message)
    client.post("/api/reset")
    people = store.snapshot()["people"]
    with mock.patch("family_watch.search.search_near", failing_search), \
         mock.patch("family_watch.fixtures.load", lambda s, c: RESULTS), \
         mock.patch("family_watch.brain.assess", fake_assess):
        asyncio.run(app_module._run_check(people, "airport-fire-2024", False))
    s = client.get("/api/state").json()
    saved = s["alerts"][person["id"]]
    assert saved["origin"] == "fixture" and "evidence" not in saved and s["last_check_at"]
    other = [{**RESULTS[0], "url": "https://news.example/two"}]
    with mock.patch("family_watch.search.search_near", failing_search), \
         mock.patch("family_watch.fixtures.load", lambda s, c: other), \
         mock.patch("family_watch.brain.assess", failing_assess):
        asyncio.run(app_module._run_check(people, "airport-fire-2024", False))
        assert client.get("/api/state").json()["alerts"][person["id"]]["origin"] == "cached"
        # ...but never a message written for someone else
        renamed = client.patch(f"/api/people/{person['id']}", json={"name": "Rosa"}).json()
        assert person["id"] not in client.get("/api/state").json()["alerts"]  # the edit dropped the old message
        asyncio.run(app_module._run_check([renamed], "airport-fire-2024", False))
    s = client.get("/api/state").json()
    assert person["id"] not in s["alerts"] and s["check_errors"][person["id"]]["message"]
    assert s["status"][person["id"]]["state"] == "check_failed"
    ok += 3

    # Same articles as last time: the message is kept and Claude is not called again
    calls_made = []

    async def counting_assess(*a, **k):
        calls_made.append(1)
        return await fake_assess(*a, **k)

    async def ok_search(*_a, **_k):
        return RESULTS, {"queries": [{"q": "x", "ok": True, "count": 2, "ms": 5, "official": False}],
                         "results": 2, "partial": False, "ms": 5}

    with mock.patch("family_watch.search.search_near", ok_search), mock.patch("family_watch.brain.assess", counting_assess):
        asyncio.run(app_module._run_check([renamed], "live", False))
        asyncio.run(app_module._run_check([renamed], "live", False))
    assert len(calls_made) == 1
    ok += 1

    # Questions from the dashboard use the same pipeline
    async def fake_answer(person, alert, question, results):
        return {"asked_en": "Do I have to leave?", "answer_native": "Siga las instrucciones. Llame al nueve uno uno.",
                "answer_en": "Follow instructions. Call 911.", "sources": []}

    async def no_fresh(*_a, **_k):
        return []

    with mock.patch("family_watch.brain.answer", fake_answer), mock.patch("family_watch.search.search_question", no_fresh):
        r = client.post(f"/api/ask/{person['id']}", json={"question": "¿Tengo que salir?"})
    assert r.status_code == 200 and r.json()["status"] == "answered" and r.json()["via"] == "dashboard"
    ok += 1

    # Settings: organizer name and the monitor schedule
    r = client.put("/api/settings", json={"organizer_name": " Miguel ", "monitor": {"enabled": True, "interval_min": 5}})
    assert r.json()["organizer_name"] == "Miguel" and client.get("/api/state").json()["next_check_at"]
    client.put("/api/settings", json={"monitor": {"enabled": False}})
    assert client.get("/api/state").json()["next_check_at"] is None
    ok += 1

    # Remove person
    assert client.delete(f"/api/people/{person['id']}").json() == {"ok": True}
    ok += 1

    for p in patches:
        p.stop()
    print(f"selftest: {ok} checks passed")


if __name__ == "__main__":
    os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
    main()
