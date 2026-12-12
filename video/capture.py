"""Take the screenshots the demo video uses, from the running app (http://127.0.0.1:8000).

Run: uv run python video/capture.py          real checks, no phone call; call frames come from the labeled demo mode
     uv run python video/capture.py call     also places ONE real call to María and captures it live
                                             (answer the phone, press any key for the trial notice, then press 2)
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHOTS = ROOT / "video" / "shots"
BASE = "http://127.0.0.1:8000"
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
PERSON = "María"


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


def shot(name: str, budget_ms: int = 3500, **query: str) -> None:
    url = f"{BASE}/?{urllib.parse.urlencode(query)}"
    subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars",
                    f"--user-data-dir={ROOT / 'video' / 'build' / 'chrome'}", "--window-size=1440,800",
                    "--force-device-scale-factor=1.25", f"--virtual-time-budget={budget_ms}",
                    f"--screenshot={SHOTS / (name + '.png')}", url],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print(f"  shot {name}")


def wait_check() -> dict:
    while True:
        time.sleep(1)
        s = state()
        if not s["checking"]:
            return s


def main() -> None:
    SHOTS.mkdir(parents=True, exist_ok=True)
    (ROOT / "video" / "build").mkdir(parents=True, exist_ok=True)
    real_call = "call" in sys.argv[1:]
    people = {p["name"]: p for p in state()["people"]}
    maria = people[PERSON]["id"]

    api("POST", "/api/reset")
    shot("family", select=PERSON)

    print("live check")
    api("POST", "/api/check", {"scenario": "live", "auto_call": False})
    time.sleep(5)
    shot("checking", budget_ms=1500, select=PERSON)
    s = wait_check()
    watch = next((p["name"] for p in s["people"] if s["status"][p["id"]]["state"] == "watch"), "Jin")
    shot("live", select=watch)

    print("replay")
    api("POST", "/api/check", {"scenario": "airport-fire-2024", "auto_call": False})
    s = wait_check()
    alert = s["alerts"][maria]
    print("  María:", s["status"][maria]["label"])
    shot("act", select=PERSON)
    shot("act-detail", select=PERSON, focus="What they hear")
    sentences = [part.strip() for part in alert["message_native"].replace("\n", " ").split(". ") if part.strip()]
    spoken = ". ".join(sentences[:3]) + "."
    text = f"Esta es una prueba de Family Watch. No es una emergencia real. {spoken} Presione 2 para avisarle a su familia que está a salvo."
    (SHOTS / "call.json").write_text(json.dumps({"text": text}, ensure_ascii=False), encoding="utf-8")

    print("question")
    code, answer = api("POST", f"/api/ask/{maria}", {"question": "¿Tengo que salir de mi casa?"})
    print("  ask:", code, answer.get("status"))
    shot("ask", select=PERSON, focus="Ask as")

    if real_call:
        print("REAL CALL to María: answer, press any key, wait for the Spanish voice, press 2")
        code, call = api("POST", f"/api/call/{maria}")
        if code != 200:
            print("  call not placed:", call)
        seen: set[str] = set()
        deadline = time.time() + 150
        while time.time() < deadline:
            st = state()["status"][maria]["state"]
            name = {"calling": "calling", "on_call": "on-call", "safe": "safe"}.get(st)
            if name and name not in seen:
                seen.add(name)
                shot(name, budget_ms=1500, select=PERSON)
            if st in ("safe", "needs_help", "unconfirmed", "no_answer"):
                break
            time.sleep(1)
        print("  captured:", sorted(seen))
    else:
        # Clearly labeled demo mode ("Demo · simulated data & calls" is on screen) for the call frames.
        shot("calling", budget_ms=6800, mock="1", demo="check")
        shot("on-call", budget_ms=9500, mock="1", demo="check")
        shot("safe", budget_ms=14500, mock="1", demo="check")
    shot("needs-you", budget_ms=3000, mock="1", demo="needs")


if __name__ == "__main__":
    main()
