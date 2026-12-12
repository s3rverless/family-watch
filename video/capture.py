"""Capture what the demo video needs from the running app (http://127.0.0.1:8000):
full-page screenshots of each state plus the position of every element the camera points at.

Run: uv run python video/capture.py
Real Tavily and Claude are used for the checks. No phone call is placed: the call states come from the
page's demo mode, which is labeled as simulated in the video.
"""

from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cdp import Chrome  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SHOTS = ROOT / "video" / "shots"
BASE = "http://127.0.0.1:8000"
PERSON = "María"
VIEW_W, VIEW_H, SCALE = 1440, 2700, 2

RECTS = r"""(() => {
  const out = {};
  const put = (name, node) => {
    if (!node) return;
    const r = node.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) return;
    out[name] = {x: r.left + scrollX, y: r.top + scrollY, w: r.width, h: r.height};
  };
  const $ = (selector, root = document) => root.querySelector(selector);
  put('masthead', $('.masthead')); put('controls', $('.controls')); put('check', $('#check-live'));
  put('replay', $('#check-replay')); put('health', $('#status-strip')); put('needs', $('#needs-bar'));
  put('n-actions', $('.needs-actions')); put('list', $('#family-list')); put('form', $('#add-person'));
  put('f-name', $('#person-form [name=name]')); put('f-phone', $('#person-form [name=phone]'));
  put('f-city', $('#person-form [name=city]')); put('f-language', $('#language'));
  for (const card of document.querySelectorAll('.person-card')) {
    const name = $('.person-name', card)?.textContent.trim();
    if (!name) continue;
    put('card:' + name, card); put('badge:' + name, $('.badge', card)); put('progress:' + name, $('.progress-line', card));
  }
  const d = $('#detail');
  if (d) {
    put('detail', d); put('d-head', $('.detail-heading', d)); put('d-badge', $('.detail-heading .badge', d));
    put('d-headline', $('.headline', d)); put('d-summary', $('.summary', d)); put('d-why', $('.why', d));
    const boxes = d.querySelectorAll('.message-box');
    put('d-native', boxes[0]); put('d-english', boxes[1]); put('d-messages', $('.messages', d));
    put('d-sources', $('.sources', d)); put('d-actions', $('.detail-actions', d));
    put('d-ask', $('.ask-form', d)?.closest('section')); put('d-answer', $('.question', d));
    put('d-timeline', $('.timeline', d)?.closest('section'));
  }
  const bottoms = [...document.querySelectorAll('.workspace > *, #needs-bar, .controls')].map((n) => n.getBoundingClientRect().bottom + scrollY);
  return {h: Math.ceil(Math.max(900, ...bottoms) + 48), rects: out};
})()"""

FILL_FORM = r"""(() => {
  const details = document.getElementById('add-person');
  details.open = true;
  const form = document.getElementById('person-form');
  const set = (name, value) => { const input = form.querySelector(`[name=${name}]`); if (input) input.value = value; };
  set('name', 'María'); set('relation', 'Grandma'); set('phone', '+1 714 555 0123'); set('city', 'Rancho Santa Margarita');
  const language = document.getElementById('language');
  if (language) language.value = 'es';
})()"""


def api(method: str, path: str, body: dict | None = None, timeout: int = 90):
    request = urllib.request.Request(BASE + path, method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.loads(response.read() or b"null")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"null")


def state() -> dict:
    return api("GET", "/api/state")[1]


def wait_check() -> dict:
    while True:
        time.sleep(0.7)
        s = state()
        if not s["checking"]:
            return s


def badge_is(name: str, prefix: str) -> str:
    return ("[...document.querySelectorAll('.person-card')].some((c) => "
            f"c.querySelector('.person-name')?.textContent.trim() === {json.dumps(name)} && "
            f"(c.querySelector('.badge')?.textContent || '').startsWith({json.dumps(prefix)}))")


def main() -> None:
    SHOTS.mkdir(parents=True, exist_ok=True)
    layout: dict = {}
    chrome = Chrome(VIEW_W, VIEW_H, SCALE)

    def open_page(**query: str) -> None:
        chrome.goto(f"{BASE}/?{urllib.parse.urlencode(query)}")
        chrome.until("document.querySelectorAll('.person-card').length > 0", 15)
        time.sleep(0.5)

    def snap(name: str) -> None:
        info = chrome.js(RECTS)
        png = chrome.shot(clip={"x": 0, "y": 0, "width": VIEW_W, "height": info["h"]})
        (SHOTS / f"{name}.png").write_bytes(png)
        layout[name] = {"h": info["h"], "rects": info["rects"]}
        print(f"  {name:<11} {VIEW_W}x{info['h']}  {len(info['rects'])} regions")

    try:
        people = {p["name"]: p for p in state()["people"]}
        maria = people[PERSON]["id"]
        watcher = "Jin" if "Jin" in people else next(n for n in people if n != PERSON)

        api("POST", "/api/reset")
        open_page(select=watcher)
        snap("idle")
        chrome.js(FILL_FORM)
        time.sleep(0.3)
        snap("form")

        print("live check")
        open_page(select=watcher)
        # Press the page's own button so it shows the very first step (it then polls every second).
        chrome.js("document.getElementById('auto-call').checked = false; document.getElementById('check-live').click()")
        if chrome.until("document.body.innerText.includes('Tavily: searching')", 8, 0.03):
            snap("checking-1")
        if chrome.until("document.body.innerText.includes('Claude: reading')", 30, 0.05):
            snap("checking-2")
        s = wait_check()
        levels = {p["name"]: s["status"][p["id"]]["state"] for p in s["people"]}
        if levels.get(watcher) != "watch":
            watcher = next((n for n, lv in levels.items() if lv == "watch"), watcher)
        shown = next(p for p in s["people"] if p["name"] == watcher)
        live = {"name": watcher, "state": levels.get(watcher), "headline": s["alerts"][shown["id"]]["headline_en"]}
        open_page(select=watcher)
        snap("live")

        print("replay")
        api("POST", "/api/check", {"scenario": "airport-fire-2024", "auto_call": False})
        s = wait_check()
        alert = s["alerts"][maria]
        print("  María:", s["status"][maria]["label"])
        open_page(select=PERSON)
        snap("act")

        def sentences(text: str) -> list[str]:
            return [part.strip().rstrip(".") for part in text.replace("\n", " ").split(". ") if part.strip()]

        es, en = sentences(alert["message_native"]), sentences(alert["message_en"])
        # Keep the call short for the video: the opening of the real message, about 150 characters.
        picked, used = [], 0
        for i in range(min(len(es), len(en))):
            if picked and used + len(es[i]) > 165:
                break
            picked.append({"es": f"{es[i]}.", "en": f"{en[i]}."})
            used += len(es[i])
        if len(picked) > 1 and len(picked[0]["es"]) < 30:  # "Hola, abuela María." reads better with the next sentence
            picked[1] = {"es": f"{picked[0]['es']} {picked[1]['es']}", "en": f"{picked[0]['en']} {picked[1]['en']}"}
            picked.pop(0)
        lines = [
            {"es": "Esta es una prueba de Family Watch. No es una emergencia real.",
             "en": "This is a Family Watch test. It is not a real emergency."},
            *picked,
            {"es": "Presione 2 para avisarle a su familia que está a salvo.",
             "en": "Press 2 to tell your family you are safe."},
        ]

        print("question")
        question = "¿Tengo que salir de mi casa?"
        code, answer = api("POST", f"/api/ask/{maria}", {"question": question})
        print("  ask:", code, answer.get("status"))
        open_page(select=PERSON)
        chrome.until("!!document.querySelector('#detail .question')", 10)
        snap("asked")

        print("call states (demo mode, labeled in the video)")
        open_page(mock="1", demo="check", select=PERSON)
        for name, prefix in (("m-calling", "Calling"), ("m-oncall", "On the call"), ("m-safe", "Safe")):
            if chrome.until(badge_is(PERSON, prefix), 25, 0.05):
                snap(name)
            else:
                print(f"  missed {name}")
        open_page(mock="1", demo="needs", select=PERSON)
        chrome.until("!!document.querySelector('.needs-row')", 10)
        snap("m-needs")

        meta = {"layout": layout, "width": VIEW_W, "scale": SCALE, "watcher": watcher, "person": PERSON,
                "call_lines": lines, "question": question, "live": live}
        (SHOTS / "layout.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
        (SHOTS / "call.json").write_text(json.dumps({"text": " ".join(line["es"] for line in lines)}, ensure_ascii=False),
                                         encoding="utf-8")
    finally:
        chrome.close()


if __name__ == "__main__":
    main()
