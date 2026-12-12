"""Twilio voice calls: the alert, the keypress menu, the fixed replies, and spoken questions."""

from __future__ import annotations

import asyncio
import json
from typing import Any
from urllib.parse import urlencode

from twilio.base.exceptions import TwilioRestException
from twilio.http.http_client import TwilioHttpClient
from twilio.request_validator import RequestValidator
from twilio.rest import Client
from twilio.twiml.voice_response import Gather, VoiceResponse

from .config import LANGUAGES, ask_enabled, env, from_number, public_url, twilio_ready, voice_for


class PhoneError(RuntimeError):
    pass


def mask(number: str) -> str:
    """Never put a full phone number in logs or the activity trail."""
    return f"···{number[-4:]}" if number else "···"


def _say_args(lang: str) -> dict[str, str]:
    language, voice = voice_for(lang)
    return {"language": language, "voice": voice}


def _url(path: str, **params: Any) -> str:
    return f"{public_url()}{path}?{urlencode(params)}"


def _menu(lang: str) -> str:
    spec = LANGUAGES[lang]
    return f"{spec['menu']} {spec['menu_ask']}" if ask_enabled(lang) else spec["menu"]


def alert_twiml(alert: dict[str, Any], lang: str, call_id: str, attempt: int = 0) -> str:
    """Speak the alert; with a public URL, offer 1 = repeat, 2 = safe, 3 = help (4 = ask where supported)."""
    say = _say_args(lang)
    spec = LANGUAGES[lang]
    drill = alert.get("scenario") != "live"  # replays always announce they are a test
    vr = VoiceResponse()
    if public_url():
        gather = Gather(num_digits=1, timeout=8, method="POST", action=_url("/twilio/gather", call_id=call_id))
        if drill:
            gather.say(spec["drill"], **say)
        gather.say(alert["message_native"], **say)
        gather.pause(length=1)
        gather.say(_menu(lang), **say)  # fixed wording: the model never writes the menu
        vr.append(gather)
        if attempt < 1:
            # No key pressed: play it once more, then end.
            vr.redirect(_url("/twilio/gather", call_id=call_id, noinput=attempt + 1), method="POST")
    else:
        if drill:
            vr.say(spec["drill"], **say)
        vr.say(alert["message_native"], **say)
        vr.pause(length=1)
        vr.say(alert["message_native"], **say)
    return str(vr)


def menu_twiml(lang: str, call_id: str, before: str | None = None) -> str:
    """Optionally say one line, then offer the menu again without repeating the alert."""
    say = _say_args(lang)
    vr = VoiceResponse()
    gather = Gather(num_digits=1, timeout=8, method="POST", action=_url("/twilio/gather", call_id=call_id))
    if before:
        gather.say(before, **say)
        gather.pause(length=1)
    gather.say(_menu(lang), **say)
    vr.append(gather)
    return str(vr)


def _line_then_hangup(lang: str, key: str) -> str:
    vr = VoiceResponse()
    vr.say(LANGUAGES[lang][key], **_say_args(lang))
    vr.hangup()
    return str(vr)


def thanks_twiml(alert: dict[str, Any], lang: str) -> str:
    return _line_then_hangup(lang, "thanks")


def help_twiml(lang: str) -> str:
    return _line_then_hangup(lang, "help")


def bye_twiml(lang: str) -> str:
    return _line_then_hangup(lang, "bye")


def hangup_twiml() -> str:
    vr = VoiceResponse()
    vr.hangup()
    return str(vr)


def ask_twiml(lang: str, call_id: str) -> str:
    """Listen for one spoken question. Twilio posts the transcript as SpeechResult."""
    spec = LANGUAGES[lang]
    vr = VoiceResponse()
    gather = Gather(
        input="speech",
        language=spec["speech_in"],
        speech_timeout="auto",
        timeout=6,
        action_on_empty_result=True,
        method="POST",
        action=_url("/twilio/ask", call_id=call_id),
    )
    gather.say(spec["ask"], **_say_args(lang))
    vr.append(gather)
    return str(vr)


def wait_twiml(lang: str, call_id: str, question_id: str, n: int) -> str:
    """Twilio drops a webhook after about 15 s, so hold the line in short steps while the answer is prepared."""
    vr = VoiceResponse()
    if n in (0, 3):
        vr.say(LANGUAGES[lang]["wait"], **_say_args(lang))
    vr.pause(length=4)
    vr.redirect(_url("/twilio/answer", call_id=call_id, qid=question_id, n=n + 1), method="POST")
    return str(vr)


def _client() -> Client:
    if not twilio_ready():
        raise PhoneError("Twilio is not configured: add TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_FROM_NUMBER to .env")
    # A timeout, so a dropped connection fails in seconds instead of hanging a call or the shutdown.
    return Client(env("TWILIO_ACCOUNT_SID"), env("TWILIO_AUTH_TOKEN"), http_client=TwilioHttpClient(timeout=10))


def account_info() -> tuple[bool, str]:
    """(ok, detail) for the health light."""
    try:
        account = _client().api.accounts(env("TWILIO_ACCOUNT_SID")).fetch()
    except PhoneError:
        return False, "Add Twilio keys to .env"
    except TwilioRestException as e:
        return False, f"Twilio rejected the keys ({e.status})"
    except Exception:  # noqa: BLE001 - network trouble
        return False, "Twilio unreachable"
    if account.status != "active":
        return False, f"Twilio account is {account.status}"
    return True, "Trial: verified numbers only" if account.type == "Trial" else ""


TRIAL_LIMIT = "trial accounts have limited parameter access"


def _create_call(client: Client, params: dict[str, str]) -> str:
    """POST /Calls with exactly these parameters (the SDK always sends From; trials may reject it)."""
    sid = env("TWILIO_ACCOUNT_SID")
    response = client.request("POST", f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Calls.json", data=params)
    body = response.text
    if response.status_code >= 400:
        try:
            info = json.loads(body)
        except ValueError:
            info = {"code": response.status_code, "message": body[:200]}
        raise TwilioRestException(response.status_code, "", msg=info.get("message", body[:200]), code=info.get("code") or 0)
    return json.loads(body)["sid"]


def _place_call_sync(to: str, twiml: str, call_id: str) -> str:
    client = _client()
    if public_url():
        url = _url("/twilio/voice", call_id=call_id)
        # Trial accounts accept only a few parameters: try the fullest set they allow, then strip.
        attempts = [
            {"To": to, "From": from_number(), "Url": url},
            {"To": to, "Url": url},
        ]
    else:
        attempts = [{"To": to, "From": from_number(), "Twiml": twiml}]
    last: TwilioRestException | None = None
    for params in attempts:
        try:
            return _create_call(client, params)
        except TwilioRestException as e:
            last = e
            if TRIAL_LIMIT not in str(e.msg).lower():
                break
    assert last is not None
    hint = " (trial accounts can only call verified numbers)" if last.code in (21219, 21210, 21608) else ""
    if TRIAL_LIMIT in str(last.msg).lower():
        hint = " (trial account limit: start the tunnel, or upgrade Twilio)" if not public_url() else " (trial account limit: upgrade Twilio to lift it)"
    raise PhoneError(f"Twilio error {last.code}: {last.msg}{hint}") from last


async def place_call(person: dict[str, Any], alert: dict[str, Any], call_id: str) -> str:
    twiml = alert_twiml(alert, person["language"], call_id)
    return await asyncio.to_thread(_place_call_sync, person["phone"], twiml, call_id)


def fetch_status(sid: str) -> str | None:
    """Ask Twilio for a call's status. None means we could not find out."""
    try:
        return _client().calls(sid).fetch().status
    except Exception:  # noqa: BLE001 - network or Twilio trouble: keep the status we have
        return None


def valid_signature(path_and_query: str, params: dict[str, str], signature: str | None) -> bool:
    """Check a webhook really came from Twilio. Twilio signs the public URL it called."""
    token, base = env("TWILIO_AUTH_TOKEN"), public_url()
    if not token or not base or not signature:
        return False
    return RequestValidator(token).validate(f"{base}{path_and_query}", params, signature)
