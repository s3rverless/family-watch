"""Settings, secrets and the language table.

Secrets are read from .env on every call, so filling in .env takes effect without a restart.
"""

from __future__ import annotations

import os
import re
import time
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data"
WEB_DIR = ROOT / "web"
ENV_FILE = ROOT / ".env"
FIXTURE_DIR = Path(__file__).resolve().parent / "fixtures"

MODEL = "claude-opus-5-5"

TUNNEL_FILE = DATA_DIR / "public_url.txt"
TUNNEL_FRESH_S = 30  # the tunnel rewrites its file every 10 s; older than this means it is gone

# Sources counted as official when deciding whether an alert may ring a phone.
OFFICIAL_HOSTS = {"ocfa.org", "ocgov.com", "sce.com", "sdge.com"}
OFFICIAL_SUFFIXES = (".gov", ".ca.us")
OFFICIAL_SEARCH_DOMAINS = [
    "ocfa.org", "fire.ca.gov", "weather.gov", "ocsheriff.gov", "ocgov.com",
    "sce.com", "sdge.com", "aqmd.gov", "dot.ca.gov", "caloes.ca.gov",
]

# twilio_voice values come from Twilio's <Say> text-to-speech voice list.
# Each language also has a fallback voice in case the first one fails a test call.
# menu, thanks, help, bye, drill and the ask lines are fixed text: the model never writes them.
# Languages with "ask" let the person ask a question out loud (Twilio speech recognition).
LANGUAGES: dict[str, dict[str, str]] = {
    "es": {
        "label": "Español",
        "name_en": "Spanish",
        "speech_lang": "es-US",
        "twilio_lang": "es-US",
        "twilio_voice": "Polly.Lupe-Neural",
        "fallback_voice": "Google.es-US-Chirp3-HD-Aoede",
        "menu": "Presione 1 para escuchar este mensaje otra vez. Presione 2 para avisarle a su familia que está a salvo. Presione 3 si necesita ayuda.",
        "thanks": "Gracias. Su familia ya sabe que usted está a salvo. Adiós.",
        "help": "Le avisamos a su familia que usted necesita ayuda. Si está en peligro, cuelgue y llame al nueve uno uno.",
        "bye": "Vamos a terminar esta llamada. Si necesita ayuda, llame al nueve uno uno. Adiós.",
        "drill": "Esta es una prueba de Family Watch. No es una emergencia real.",
        "n911": "nueve uno uno",
        "help911": "Si necesita ayuda, llame al nueve uno uno.",
        "speech_in": "es-US",
        "menu_ask": "Presione 4 para hacer una pregunta.",
        "ask": "Diga su pregunta ahora.",
        "wait": "Un momento, estoy buscando la respuesta.",
        "unknown": "No tengo esa información en este momento.",
        "unheard": "No pude escuchar su pregunta.",
    },
    "vi": {
        "label": "Tiếng Việt",
        "name_en": "Vietnamese",
        "speech_lang": "vi-VN",
        "twilio_lang": "vi-VN",
        "twilio_voice": "Google.vi-VN-Wavenet-A",
        "fallback_voice": "Google.vi-VN-Standard-A",
        "menu": "Xin bấm số 1 để nghe lại tin này. Xin bấm số 2 để báo cho gia đình biết quý vị được an toàn. Xin bấm số 3 nếu quý vị cần giúp đỡ.",
        "thanks": "Cảm ơn. Gia đình đã biết quý vị được an toàn. Tạm biệt.",
        "help": "Chúng tôi đã báo cho gia đình biết quý vị cần giúp đỡ. Nếu đang gặp nguy hiểm, xin gác máy và gọi chín một một.",
        "bye": "Cuộc gọi này sẽ kết thúc. Nếu cần giúp đỡ, xin gọi chín một một. Tạm biệt.",
        "drill": "Đây là cuộc gọi thử nghiệm của Family Watch. Đây không phải là tình huống khẩn cấp thật.",
        "n911": "chín một một",
        "help911": "Nếu cần giúp đỡ, xin gọi chín một một.",
    },
    "ko": {
        "label": "한국어",
        "name_en": "Korean",
        "speech_lang": "ko-KR",
        "twilio_lang": "ko-KR",
        "twilio_voice": "Polly.Seoyeon-Neural",
        "fallback_voice": "Google.ko-KR-Chirp3-HD-Aoede",
        "menu": "이 메시지를 다시 들으시려면 1번을 누르세요. 가족에게 안전하다고 알리시려면 2번을 누르세요. 도움이 필요하시면 3번을 누르세요.",
        "thanks": "감사합니다. 가족에게 안전하다고 알렸습니다. 안녕히 계세요.",
        "help": "가족에게 도움이 필요하다고 알렸습니다. 위험한 상황이면 전화를 끊고 구일일에 전화하세요.",
        "bye": "이제 전화를 마치겠습니다. 도움이 필요하시면 구일일에 전화하세요. 안녕히 계세요.",
        "drill": "이것은 Family Watch 테스트 전화입니다. 실제 비상 상황이 아닙니다.",
        "n911": "구일일",
        "help911": "도움이 필요하시면 구일일에 전화하세요.",
    },
    "zh": {
        "label": "中文 (普通话)",
        "name_en": "Mandarin Chinese (Simplified)",
        "speech_lang": "zh-CN",
        "twilio_lang": "cmn-CN",
        "twilio_voice": "Polly.Zhiyu-Neural",
        "fallback_voice": "Google.cmn-CN-Chirp3-HD-Aoede",
        "menu": "重听这条消息，请按1。告诉家人您平安，请按2。如果需要帮助，请按3。",
        "thanks": "谢谢。您的家人已经知道您平安了。再见。",
        "help": "我们已经通知您的家人您需要帮助。如果有危险，请挂断电话并拨打九一一。",
        "bye": "本次通话即将结束。如需帮助，请拨打九一一。再见。",
        "drill": "这是 Family Watch 的测试电话，不是真正的紧急情况。",
        "n911": "九一一",
        "help911": "如需帮助，请拨打九一一。",
    },
    "en": {
        "label": "English",
        "name_en": "English",
        "speech_lang": "en-US",
        "twilio_lang": "en-US",
        "twilio_voice": "Polly.Joanna-Neural",
        "fallback_voice": "Google.en-US-Chirp3-HD-Aoede",
        "menu": "Press 1 to hear this again. Press 2 to tell your family you are safe. Press 3 if you need help.",
        "thanks": "Thank you. Your family now knows you are safe. Goodbye.",
        "help": "We told your family you need help. If you are in danger, hang up and call nine one one.",
        "bye": "This call will now end. If you need help, call nine one one. Goodbye.",
        "drill": "This is a Family Watch test. It is not a real emergency.",
        "n911": "nine one one",
        "help911": "If you need help, call nine one one.",
        "speech_in": "en-US",
        "menu_ask": "Press 4 to ask a question.",
        "ask": "Ask your question now.",
        "wait": "One moment, I am looking for the answer.",
        "unknown": "I do not have that information right now.",
        "unheard": "I could not hear your question.",
    },
}


def env(name: str) -> str | None:
    """Value from .env (read fresh each call), else the process environment."""
    value = None
    if ENV_FILE.exists():
        value = dotenv_values(ENV_FILE).get(name)
    if not value:
        value = os.environ.get(name)
    value = (value or "").strip()
    return value or None


def from_number() -> str | None:
    """TWILIO_FROM_NUMBER in E.164, forgiving a missing + or spaces/dashes."""
    raw = env("TWILIO_FROM_NUMBER")
    if not raw:
        return None
    digits = "".join(ch for ch in raw if ch.isdigit())
    if len(digits) == 10:
        digits = "1" + digits
    return "+" + digits


def twilio_ready() -> bool:
    return all(env(k) for k in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_FROM_NUMBER"))


# Set by the health check: does PUBLIC_URL from .env really reach this app? None = not checked yet.
env_url_ok: bool | None = None


def tunnel_url() -> str | None:
    """The URL written by the running tunnel, or None when its heartbeat has stopped."""
    try:
        if time.time() - TUNNEL_FILE.stat().st_mtime > TUNNEL_FRESH_S:
            return None
        return TUNNEL_FILE.read_text(encoding="utf-8").strip().rstrip("/") or None
    except OSError:
        return None


def env_url() -> str | None:
    url = env("PUBLIC_URL")
    return url.rstrip("/") if url else None


def public_url() -> str | None:
    """The live tunnel wins. PUBLIC_URL from .env counts only after the health check reached this app through it."""
    return tunnel_url() or (env_url() if env_url_ok else None)


def retry_seconds() -> int:
    try:
        return max(5, int(env("FW_RETRY_S") or 120))
    except ValueError:
        return 120


def voice_for(lang: str) -> tuple[str, str]:
    """(twilio language code, voice) for a language; FW_VOICE_<LANG> in .env overrides the voice."""
    spec = LANGUAGES[lang]
    return spec["twilio_lang"], env(f"FW_VOICE_{lang.upper()}") or spec["twilio_voice"]


def ask_enabled(lang: str) -> bool:
    return "ask" in LANGUAGES.get(lang, {})


def public_languages() -> dict[str, dict[str, object]]:
    return {
        code: {"label": s["label"], "speech_lang": s["speech_lang"], "ask": "ask" in s}
        for code, s in LANGUAGES.items()
    }


def clean_city(raw: str) -> str:
    """'Irvine, California.' -> 'Irvine'; 'Dover,NJ.' -> 'Dover, NJ'."""
    text = re.sub(r"\s+", " ", raw or "").strip(" .,;")
    text = re.sub(r"\s*,\s*", ", ", text)
    text = re.sub(r",\s*(CA|Calif\.?|California)$", "", text, flags=re.IGNORECASE).strip(" .,;")
    if text.islower():
        text = text.title()
    return text


def place(city: str) -> str:
    """What to search and tell the model: California unless the organizer typed another state."""
    return city if "," in city else f"{city}, California"
