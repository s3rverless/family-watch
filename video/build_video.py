"""Build the demo video (under 2 minutes): narration, then an animated stage rendered frame by frame.

Run:  uv run python video/capture.py            (screenshots and element positions; the app must be running)
      uv run python video/build_video.py         (writes video/family-watch-demo.mp4)
      uv run python video/build_video.py preview (a contact sheet at video/build/preview.jpg, no video)

The stage (video/stage.html) moves a camera over full-page screenshots of the real app, with a cursor,
highlight boxes, an on-screen phone and animated text. Narration uses ElevenLabs when a key is in .env
(ELEVENLABS_API_KEY or Eleven_API_Key), otherwise the Mac's voice; unchanged lines are reused.
If video/assets/call-recording.m4a (or .wav) exists, that real recording is used for the call scene.
"""

from __future__ import annotations

import array
import json
import re
import subprocess
import sys
import time
import urllib.request
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cdp import Chrome  # noqa: E402
from family_watch.config import env  # noqa: E402

VIDEO = ROOT / "video"
SHOTS = VIDEO / "shots"
ASSETS = VIDEO / "assets"
BUILD = VIDEO / "build"
OUT = VIDEO / "family-watch-demo.mp4"
FPS = 30
PAD = 0.35  # silence after each scene
LIMIT_S = 118
PRESS_2, PRESS_3 = 0.95, 0.6  # when the key is pressed, seconds into its scene

# One narration line per scene. The stage syncs its moves to the sentences of each line.
SCENES = [
    ("problem", "About six hundred thousand people in Orange County speak English less than very well. "
                "Emergency alerts reach them as English texts and apps. My grandmother doesn't read those. "
                "But she always answers her phone."),
    ("setup", "Family Watch lets one bilingual relative add the family once: their city, their language, their phone. "
              "There is nothing for them to install."),
    ("live", "Press Check now. Tavily searches fresh local news and official sources near each person. "
             "Claude reads the articles and decides: no alerts, watch, or act now. {today}"),
    ("replay", "To show an emergency, we replay the twenty twenty-four Airport Fire. For María in Rancho Santa Margarita, "
               "Claude finds mandatory evacuation orders, cites its sources, and writes the call in Spanish."),
    ("call", None),
    ("safe", "She presses two, and the family's dashboard shows she is safe."),
    ("outcomes", "Pressing three means I need help. If nobody answers, it calls once more, then tells the family to step in."),
    ("ask", "She can even ask a question out loud. Tavily searches again, and Claude answers in Spanish, "
            "using only what the sources say."),
    ("trust", "It repeats only what sources say. Code removes every phone number except nine one one, "
              "and a phone rings only on an official source, or two independent ones. "
              "Family Watch: a call they can understand, when it matters."),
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


def tone(path: Path, a: int, b: int, seconds: float, volume: float, bursts: bool = False) -> None:
    """Two sine tones mixed: a phone ring (bursts) or a keypad beep."""
    chain = f"[0][1]amix=inputs=2:normalize=0,volume={volume}"
    if bursts:
        chain += ",volume=0:enable='between(t,0.62,0.9)'"
    chain += f",afade=t=in:d=0.03,afade=t=out:st={seconds - 0.08}:d=0.08"
    run("ffmpeg", "-y", "-f", "lavfi", "-i", f"sine=frequency={a}:duration={seconds}", "-f", "lavfi", "-i",
        f"sine=frequency={b}:duration={seconds}", "-filter_complex", chain, "-ar", "44100", "-ac", "1", str(path))


def beats(text: str, seconds: float) -> list[float]:
    """When each sentence of a narration line ends, estimated from its share of the characters."""
    parts = [p for p in re.split(r"(?<=[.!?])\s+", text.strip()) if p]
    total = sum(len(p) for p in parts)
    out, done = [], 0
    for part in parts:
        done += len(part)
        out.append(round(seconds * done / total, 3))
    return out


def envelope(wav: Path) -> list[float]:
    """Loudness per video frame, 0 to 1, for the waveform on the phone."""
    with wave.open(str(wav)) as w:
        rate = w.getframerate()
        samples = array.array("h", w.readframes(w.getnframes()))
    step = rate // FPS
    levels = []
    for i in range(0, len(samples), step):
        chunk = samples[i:i + step]
        levels.append((sum(x * x for x in chunk) / max(1, len(chunk))) ** 0.5)
    peak = max(levels) or 1
    return [round(min(1.0, (v / peak) ** 0.6), 3) for v in levels]


def live_result(meta: dict) -> dict:
    """What today's live check really found, so the video never claims more than the footage shows."""
    live = meta.get("live") or {}
    if live.get("state") == "watch":
        return {"say": "Today it flagged one thing for the family to keep an eye on.",
                "caption": "Today: one thing to keep an eye on", "sub": live.get("headline", "")}
    return {"say": "Today, it found nothing urgent near them.",
            "caption": "Today: nothing urgent near them", "sub": live.get("headline", "")}


def build_audio(meta: dict) -> tuple[list[dict], dict, set[str]]:
    """Narration and sound effects per scene. Returns scenes with timings, the call details, and the voices used."""
    engines: set[str] = set()
    recording = next((p for p in (ASSETS / "call-recording.m4a", ASSETS / "call-recording.wav") if p.exists()), None)
    lines = meta["call_lines"]
    tone(BUILD / "ring.wav", 440, 480, 1.5, 0.2, bursts=True)
    tone(BUILD / "key2.wav", 697, 1336, 0.22, 0.16)
    tone(BUILD / "key3.wav", 697, 1477, 0.22, 0.16)

    scenes, call, start = [], {}, 0.0
    for scene_id, text in SCENES:
        if text:
            text = text.replace("{today}", live_result(meta)["say"])
        voice = BUILD / f"{scene_id}.wav"
        final = BUILD / f"{scene_id}-scene.wav"
        if scene_id == "call":
            if recording:
                to_wav(recording, voice, limit=22)
                ring, shown = 0.0, []
                note = "Recording of the real call · screens from demo mode"
                run("ffmpeg", "-y", "-i", str(voice), "-af", f"apad=pad_dur={PAD}", "-ar", "44100", "-ac", "1", str(final))
            else:
                engines.add(speak(" ".join(line["es"] for line in lines), voice, spanish=True))
                ring = duration(BUILD / "ring.wav") + 0.25
                note = "Demo mode: simulated call, audio re-created"
                run("ffmpeg", "-y", "-i", str(BUILD / "ring.wav"), "-i", str(voice), "-filter_complex",
                    f"[0]apad=pad_dur=0.25[r];[r][1]concat=n=2:v=0:a=1,apad=pad_dur={PAD}", "-ar", "44100", "-ac", "1", str(final))
                speech = duration(voice)
                total, done, shown = sum(len(line["es"]) for line in lines), 0, []
                for line in lines:
                    begin = ring + speech * done / total
                    done += len(line["es"])
                    shown.append({**line, "from": round(begin, 3), "to": round(ring + speech * done / total, 3)})
            call = {"ring": round(ring, 3), "lines": shown, "env": envelope(voice), "note": note}
            marks: list[float] = []
        else:
            engines.add(speak(text, voice))
            marks = beats(text, duration(voice))
            beep = {"safe": ("key2.wav", PRESS_2), "outcomes": ("key3.wav", PRESS_3)}.get(scene_id)
            if beep:
                run("ffmpeg", "-y", "-i", str(voice), "-i", str(BUILD / beep[0]), "-filter_complex",
                    f"[1]adelay={int(beep[1] * 1000)}[b];[0][b]amix=inputs=2:normalize=0:duration=first,apad=pad_dur={PAD}",
                    "-ar", "44100", "-ac", "1", str(final))
            else:
                run("ffmpeg", "-y", "-i", str(voice), "-af", f"apad=pad_dur={PAD}", "-ar", "44100", "-ac", "1", str(final))
        seconds = duration(final)
        scenes.append({"id": scene_id, "start": round(start, 3), "dur": round(seconds, 3), "beats": marks})
        start += seconds
    (BUILD / "audio.txt").write_text("".join(f"file '{BUILD / (s['id'] + '-scene.wav')}'\n" for s in scenes), encoding="utf-8")
    run("ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(BUILD / "audio.txt"), "-c:a", "pcm_s16le", str(BUILD / "audio.wav"))
    return scenes, call, engines


def main() -> None:
    preview = "preview" in sys.argv[1:]
    BUILD.mkdir(parents=True, exist_ok=True)
    meta = json.loads((SHOTS / "layout.json").read_text(encoding="utf-8"))
    scenes, call, engines = build_audio(meta)
    total = scenes[-1]["start"] + scenes[-1]["dur"]
    for scene in scenes:
        print(f"{scene['id']:<9} {scene['start']:6.1f} s  +{scene['dur']:.1f}")

    layout = {state: {**info, "src": (SHOTS / f"{state}.png").as_uri()}
              for state, info in meta["layout"].items() if (SHOTS / f"{state}.png").exists()}
    data = {
        "fps": FPS, "total": round(total, 3), "scenes": scenes, "layout": layout, "person": meta["person"],
        "call": call, "press2": PRESS_2, "press3": PRESS_3, "question": meta["question"], "live": live_result(meta),
        "credit": "Built with Claude, Tavily and Twilio" + (" · Narration voice: ElevenLabs" if "elevenlabs" in engines else ""),
    }

    chrome = Chrome(1920, 1080, 1, port=9334)
    try:
        chrome.goto((VIDEO / "stage.html").as_uri())
        print("stage:", chrome.js(f"setup({json.dumps(data, ensure_ascii=False)})", wait=True))
        if preview:
            times = []
            for scene in scenes:
                n = 4 if scene["dur"] > 9 else 2
                times += [scene["start"] + scene["dur"] * (i + 0.6) / n for i in range(n)]
            files = []
            for i, t in enumerate(times):
                chrome.js(f"seek({t:.3f})")
                path = BUILD / f"preview-{i:02d}.jpg"
                path.write_bytes(chrome.shot("jpeg", 80))
                files.append(path)
            cols = 4
            rows = -(-len(files) // cols)
            inputs = [arg for f in files for arg in ("-i", str(f))]
            grid = "".join(f"[{i}]scale=640:-2[s{i}];" for i in range(len(files)))
            grid += "".join(f"[s{i}]" for i in range(len(files))) + f"xstack=inputs={len(files)}:layout=" + "|".join(
                f"{(i % cols) * 640}_{(i // cols) * 360}" for i in range(len(files))) + ":fill=black"
            run("ffmpeg", "-y", *inputs, "-filter_complex", grid, "-frames:v", "1", str(BUILD / "preview.jpg"))
            print(f"preview: {BUILD / 'preview.jpg'}  ({len(files)} frames, {rows} rows) at", [round(t, 1) for t in times])
            return

        frames = int(total * FPS)
        encoder = subprocess.Popen(
            ["ffmpeg", "-y", "-f", "image2pipe", "-framerate", str(FPS), "-c:v", "mjpeg", "-i", "-",
             "-i", str(BUILD / "audio.wav"), "-vf", "scale=1920:1080:in_range=pc:out_range=tv,format=yuv420p",
             "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-c:a", "aac", "-b:a", "160k",
             "-shortest", "-movflags", "+faststart", str(OUT)],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        began = time.time()
        for i in range(frames):
            chrome.js(f"seek({i / FPS:.4f})")
            encoder.stdin.write(chrome.shot("jpeg", 92))
            if i and i % 450 == 0:
                print(f"  {i}/{frames} frames, {time.time() - began:.0f} s")
        encoder.stdin.close()
        encoder.wait()
    finally:
        chrome.close()
    print(f"\n{OUT}  {total:.1f} s  voice: {', '.join(sorted(engines)) or 'recording'}")
    if total > LIMIT_S:
        print(f"WARNING: over {LIMIT_S} s. Shorten the narration in SCENES.")


if __name__ == "__main__":
    main()
