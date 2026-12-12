"""Build the demo video (under 2 minutes) from screenshots of the running app and a narration script.

Run:  uv run python video/capture.py        (takes the screenshots; the app must be running)
      uv run python video/build_video.py    (writes video/family-watch-demo.mp4)

Narration uses ElevenLabs when ELEVENLABS_API_KEY is in .env, otherwise the Mac's built-in voice.
If video/assets/call-recording.m4a (or .wav) exists, that real recording is used for the call scene.
"""

from __future__ import annotations

import html
import json
import subprocess
import sys
import urllib.request
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from family_watch.config import env  # noqa: E402

VIDEO = ROOT / "video"
SHOTS = VIDEO / "shots"
ASSETS = VIDEO / "assets"
BUILD = VIDEO / "build"
OUT = VIDEO / "family-watch-demo.mp4"
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
PAD = 0.35  # silence after each scene
LIMIT_S = 118

DEFAULT_CALL = (
    "Esta es una prueba de Family Watch. No es una emergencia real. Hola, abuela María. Le habla Family Watch, "
    "llamando de parte de Miguel. Hay un incendio grande cerca de Rancho Santa Margarita. "
    "Presione 2 para avisarle a su familia que está a salvo."
)

# Each scene: narration (English unless lang is set), the frames shown while it plays, and a caption.
SCENES = [
    {"id": "problem", "card": ["Family Watch", "A phone call they can understand, when danger is near."],
     "say": "About six hundred thousand people in Orange County speak English less than very well. "
            "Emergency alerts reach them as English texts and apps. My grandmother doesn't read those. "
            "But she always answers her phone."},
    {"id": "setup", "shots": ["family"], "caption": "Add each relative once: city, language, phone. Nothing for them to install.",
     "say": "Family Watch lets one bilingual relative add the family once: their city, their language, their phone. "
            "There is nothing for them to install."},
    {"id": "live", "shots": ["checking", "live"], "caption": "Tavily searches news and official sources. Claude reads them and decides.",
     "say": "Press Check now. Tavily searches fresh local news and official sources near each person. "
            "Claude reads the articles and decides: no alerts, watch, or act now. "
            "Today it found a real wind advisory from the National Weather Service."},
    {"id": "replay", "shots": ["act", "act-detail"], "caption": "Replay of the September 2024 Airport Fire: mandatory evacuations near María.",
     "say": "To show an emergency, we replay the twenty twenty-four Airport Fire. For María in Rancho Santa Margarita, "
            "Claude finds mandatory evacuation orders, cites its sources, and writes the call in Spanish."},
    {"id": "call", "shots": ["calling", "on-call"], "caption": "The phone rings. The call is in her language.",
     "call": True},
    {"id": "safe", "shots": ["safe"], "caption": "She presses 2. Her family sees she is safe.",
     "say": "She presses two, and the family's dashboard shows she is safe."},
    {"id": "outcomes", "shots": ["needs-you"], "caption": "3 means \"I need help\". No answer: it calls again, then tells the family to step in.",
     "say": "Pressing three means I need help. If nobody answers, it calls once more, then tells the family to step in."},
    {"id": "ask", "shots": ["ask"], "caption": "She can ask a question out loud. Tavily searches again; Claude answers from the sources.",
     "say": "She can even ask a question out loud. Tavily searches again, and Claude answers in Spanish, "
            "using only what the sources say."},
    {"id": "trust", "card": ["Built to be trusted",
                             "Repeats only what sources say · Removes every phone number except 911 · "
                             "Rings only on an official source or two independent ones"],
     "say": "It repeats only what sources say. Code removes every phone number except nine one one, "
            "and a phone rings only on an official source, or two independent ones. "
            "Family Watch: a call they can understand, when it matters."},
]


def run(*cmd: str) -> None:
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def duration(wav: Path) -> float:
    with wave.open(str(wav)) as w:
        return w.getnframes() / w.getframerate()


def to_wav(src: Path, dst: Path, limit: float | None = None) -> None:
    cmd = ["ffmpeg", "-y", "-i", str(src)]
    if limit:
        cmd += ["-t", str(limit)]
    run(*cmd, "-ar", "44100", "-ac", "1", "-c:a", "pcm_s16le", str(dst))


def eleven_key() -> str | None:
    return env("ELEVENLABS_API_KEY") or env("Eleven_API_Key") or env("ELEVEN_API_KEY")


# ElevenLabs stock voices by id, so a key without the "voices_read" permission still works.
NARRATOR = [("Sarah", "EXAVITQu4vr4xnSDxMaL"), ("George", "JBFqnCBsd6RMkjVDRZzb"), ("Rachel", "21m00Tcm4TlvDq8ikWAM")]
PHONE_VOICE = [("Laura", "FGY2WhTYpPnrIDTdsKH5"), ("Charlotte", "XB0fDUnXU5powFXDhCwa"), ("Matilda", "XrExE9yKIg1WjnnlVkGX")]
_working: dict[str, str] = {}  # role -> the voice id that worked


def eleven_tts(key: str, text: str, mp3: Path, spanish: bool) -> None:
    role = "phone" if spanish else "narrator"
    override = env("ELEVENLABS_VOICE_ID")
    candidates = [("custom", override)] if override and not spanish else []
    candidates += PHONE_VOICE + NARRATOR if spanish else NARRATOR
    if role in _working:
        candidates = [(role, _working[role])]
    last: Exception | None = None
    for name, voice_id in candidates:
        body = json.dumps({"text": text, "model_id": "eleven_multilingual_v2"}).encode()
        request = urllib.request.Request(
            f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}?output_format=mp3_44100_128",
            data=body, headers={"xi-api-key": key, "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                mp3.write_bytes(response.read())
        except Exception as e:  # noqa: BLE001 - try the next stock voice
            last = e
            continue
        if role not in _working:
            print(f"  ElevenLabs {role} voice: {name}")
        _working[role] = voice_id
        return
    assert last is not None
    raise last


def speak(text: str, wav: Path, spanish: bool = False) -> str:
    """Write narration to wav. Returns the engine used. Unchanged lines are reused, so rebuilds cost no credits."""
    key = eleven_key()
    stamp = wav.with_suffix(".txt")
    wanted = f"{'elevenlabs' if key else 'mac'}|{text}"
    if wav.exists() and stamp.exists() and stamp.read_text(encoding="utf-8") == wanted:
        return wanted.split("|")[0]
    if key:
        try:
            mp3 = wav.with_suffix(".mp3")
            eleven_tts(key, text, mp3, spanish)
            to_wav(mp3, wav)
            stamp.write_text(wanted, encoding="utf-8")
            return "elevenlabs"
        except Exception as e:  # noqa: BLE001 - fall back rather than fail the build
            detail = e.read().decode()[:200] if hasattr(e, "read") else ""
            print(f"  ElevenLabs failed ({type(e).__name__} {detail}); using the Mac voice for this line")
    aiff = wav.with_suffix(".aiff")
    run("say", "-v", "Paulina" if spanish else "Samantha", "-r", "165" if spanish else "178", "-o", str(aiff), text)
    to_wav(aiff, wav)
    return "mac"


PAGE = """<!doctype html><meta charset="utf-8"><style>
html,body{{margin:0;width:1920px;height:1080px;overflow:hidden;background:#17252a;
  font-family:-apple-system,"Helvetica Neue",Arial,sans-serif;color:#fdfbf5}}
.shot{{position:absolute;left:50%;top:44px;transform:translateX(-50%);max-width:1640px;max-height:872px;
  border-radius:18px;box-shadow:0 24px 70px rgba(0,0,0,.45)}}
.cap{{position:absolute;left:0;right:0;bottom:0;height:136px;display:flex;align-items:center;justify-content:center;
  padding:0 110px;text-align:center;font-size:40px;line-height:1.25;font-weight:600;background:#10191c}}
.note{{position:absolute;right:36px;top:22px;font-size:22px;opacity:.7}}
.card{{position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;
  padding:0 180px;text-align:center}}
.card h1{{font-size:118px;margin:0 0 34px;letter-spacing:-2px}} .card p{{font-size:46px;line-height:1.35;margin:0;opacity:.92}}
.credit{{position:absolute;bottom:36px;left:0;right:0;text-align:center;font-size:24px;opacity:.6}}
</style>{body}"""


def render(name: str, body: str) -> Path:
    page = BUILD / f"{name}.html"
    png = BUILD / f"{name}.png"
    page.write_text(PAGE.format(body=body), encoding="utf-8")
    run(CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", f"--user-data-dir={BUILD / 'chrome'}",
        "--window-size=1920,1080", "--force-device-scale-factor=1", f"--screenshot={png}", page.as_uri())
    return png


def frames_for(scene: dict, note: str, credit: str) -> list[Path]:
    if "card" in scene:
        title, line = scene["card"]
        extra = f'<div class="credit">{html.escape(credit)}</div>' if credit and scene["id"] == "trust" else ""
        return [render(scene["id"], f'<div class="card"><h1>{html.escape(title)}</h1><p>{html.escape(line)}</p></div>{extra}')]
    frames = []
    for shot in scene["shots"]:
        image = SHOTS / f"{shot}.png"
        if not image.exists():
            print(f"  missing screenshot: {image.name} (skipped)")
            continue
        tag = f'<div class="note">{html.escape(note)}</div>' if note and scene.get("call") else ""
        frames.append(render(f"{scene['id']}-{shot}",
                             f'<img class="shot" src="{image.as_uri()}">{tag}<div class="cap">{html.escape(scene["caption"])}</div>'))
    return frames or [render(scene["id"], f'<div class="card"><p>{html.escape(scene["caption"])}</p></div>')]


def segment(png: Path, seconds: float, out: Path) -> None:
    fade_out = max(0.0, seconds - 0.3)
    run("ffmpeg", "-y", "-loop", "1", "-framerate", "30", "-t", f"{seconds:.3f}", "-i", str(png),
        "-vf", f"scale=2880:-2,zoompan=z='min(zoom+0.00018,1.045)':d=1:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
               f"s=1920x1080:fps=30,fade=t=in:st=0:d=0.3,fade=t=out:st={fade_out:.3f}:d=0.3,format=yuv420p",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-r", "30", str(out))


def main() -> None:
    BUILD.mkdir(parents=True, exist_ok=True)
    recording = next((p for p in (ASSETS / "call-recording.m4a", ASSETS / "call-recording.wav") if p.exists()), None)
    call_text = DEFAULT_CALL
    info = SHOTS / "call.json"
    if info.exists():
        call_text = json.loads(info.read_text(encoding="utf-8")).get("text") or DEFAULT_CALL

    engines: set[str] = set()
    audio: list[Path] = []
    segments: list[Path] = []
    total = 0.0
    for scene in SCENES:
        wav = BUILD / f"{scene['id']}.wav"
        if scene.get("call") and recording:
            to_wav(recording, wav, limit=22)
            note = "Recording of the real call"
        elif scene.get("call"):
            engines.add(speak(call_text, wav, spanish=True))
            note = "Call audio re-created for this video"
        else:
            engines.add(speak(scene["say"], wav))
            note = ""
        seconds = duration(wav) + PAD
        padded = BUILD / f"{scene['id']}-pad.wav"
        run("ffmpeg", "-y", "-i", str(wav), "-af", f"apad=pad_dur={PAD}", "-ar", "44100", "-ac", "1", str(padded))
        audio.append(padded)
        credit = "Narration voice: ElevenLabs" if "elevenlabs" in engines else ""
        frames = frames_for(scene, note, credit)
        for i, png in enumerate(frames):
            out = BUILD / f"seg-{scene['id']}-{i}.mp4"
            segment(png, seconds / len(frames), out)
            segments.append(out)
        total += seconds
        print(f"{scene['id']:<9} {seconds:5.1f} s  {len(frames)} frame(s)")

    (BUILD / "video.txt").write_text("".join(f"file '{p}'\n" for p in segments), encoding="utf-8")
    (BUILD / "audio.txt").write_text("".join(f"file '{p}'\n" for p in audio), encoding="utf-8")
    run("ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(BUILD / "video.txt"), "-c", "copy", str(BUILD / "video.mp4"))
    run("ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(BUILD / "audio.txt"), "-c:a", "pcm_s16le", str(BUILD / "audio.wav"))
    run("ffmpeg", "-y", "-i", str(BUILD / "video.mp4"), "-i", str(BUILD / "audio.wav"), "-c:v", "copy",
        "-c:a", "aac", "-b:a", "160k", "-shortest", "-movflags", "+faststart", str(OUT))
    print(f"\n{OUT}  {total:.1f} s  voice: {', '.join(sorted(engines)) or 'recording'}")
    if total > LIMIT_S:
        print(f"WARNING: over {LIMIT_S} s. Shorten the narration in SCENES.")


if __name__ == "__main__":
    main()
