"""One honest status per person, computed in one place from the alert and the latest call."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from .scenarios import PACIFIC

OPEN = {"queued", "ringing", "in-progress", "waiting"}
TERMINAL = {"completed", "busy", "failed", "no-answer", "canceled"}
STALE_AFTER = timedelta(minutes=60)


def parse(iso: str) -> datetime:
    return datetime.fromisoformat(iso.replace("Z", "+00:00"))


def clock(iso: str) -> str:
    """'11:42 AM' in Pacific time."""
    return parse(iso).astimezone(PACIFIC).strftime("%-I:%M %p")


def person_status(
    person: dict[str, Any],
    alert: dict[str, Any] | None,
    call: dict[str, Any] | None,
    *,
    now: datetime,
    calls_blocked: str | None = None,
    check_error: dict[str, str] | None = None,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "state": "unchecked", "label": "Not checked", "at": None,
        "needs_you": False, "stale": False, "retry_at": None, "reason": "",
    }
    if not alert:
        if check_error:
            out.update(state="check_failed", label=f"Check failed: {check_error['message']}", at=check_error["at"])
        return out

    checked = alert.get("checked_at") or alert["created_at"]
    out["at"] = checked
    # A live alert ages; so does any alert whose latest check failed.
    if check_error or (alert.get("scenario") == "live" and now - parse(checked) > STALE_AFTER):
        out["stale"] = True
    level = alert["level"]

    # A call counts only for the alert it was about: a new alert never inherits an old "safe".
    mine = call if call and call.get("alert_id") == alert["id"] else None
    if mine:
        status = mine["status"]
        attempt = mine.get("attempt", 1)
        at = mine.get("outcome_at") or mine["updated_at"]
        out["at"] = at
        calls = "1 call" if attempt == 1 else f"{attempt} calls"
        if mine.get("help"):
            out.update(state="needs_help", label=f"Needs help · pressed 3 at {clock(at)}",
                       needs_you=True, reason="Pressed 3: needs help")
        elif mine.get("safe"):
            out.update(state="safe", label=f"Safe · pressed 2 at {clock(at)}")
        elif status == "waiting":
            out.update(state="calling", label="Waiting for the line")
        elif status in ("queued", "ringing"):
            out.update(state="calling", label="Calling..." if attempt == 1 else "Calling again...")
        elif status == "in-progress":
            out.update(state="on_call", label="On the call")
        else:
            final = bool(mine.get("final"))
            if status == "completed":
                out.update(state="unconfirmed", label="Answered, did not confirm",
                           reason=f"Answered but did not confirm ({calls})")
            elif status in ("no-answer", "busy"):
                out.update(state="no_answer", label="No answer" if status == "no-answer" else "Line busy",
                           reason=f"No answer after {calls}")
            else:
                why = mine.get("error") or f"Call {status}"
                out.update(state="no_answer", label=f"Call failed: {why}", reason=f"Call failed: {why}")
            if mine.get("retry_at"):
                out["label"] += " · will try again"
                out["retry_at"] = mine["retry_at"]
            out["needs_you"] = final and level == "act"
        return out

    if level == "act":
        out.update(state="act", label="Act now · not called")
        if person.get("channel") == "none":
            out.update(label="Act now · dashboard only", needs_you=True,
                       reason="Act now alert. Dashboard only: phone them yourself")
        elif calls_blocked:
            out.update(needs_you=True, reason="Act now alert, but calls are off")
    elif level == "watch":
        out.update(state="watch", label=f"Watch · {clock(checked)}")
    elif (alert.get("search") or {}).get("partial"):
        out.update(state="incomplete", label="Check incomplete")
    else:
        out.update(state="clear", label=f"No alerts found · {clock(checked)}")
    return out
