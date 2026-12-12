"""Start a cloudflared quick tunnel to the local app and publish its URL to data/public_url.txt.

Run: uv run python -m family_watch.tunnel   (Ctrl+C stops it and removes the URL file)

While the tunnel is alive this rewrites the file every 10 seconds. The app ignores a file older than
30 seconds, so a tunnel that was killed can never leave a dead address behind.
"""

from __future__ import annotations

import re
import signal
import subprocess
import threading

from .config import DATA_DIR, TUNNEL_FILE

# Quick-tunnel names are several words joined by hyphens; "api.trycloudflare.com" appears in error lines.
URL_RE = re.compile(r"https://[a-z0-9]+(?:-[a-z0-9]+)+\.trycloudflare\.com")
HEARTBEAT_S = 10


def _write(url: str) -> None:
    tmp = TUNNEL_FILE.with_suffix(".tmp")
    tmp.write_text(url, encoding="utf-8")
    tmp.replace(TUNNEL_FILE)


def main() -> None:
    DATA_DIR.mkdir(exist_ok=True)

    def on_term(*_: object) -> None:
        raise KeyboardInterrupt  # so the cleanup below also runs on SIGTERM

    signal.signal(signal.SIGTERM, on_term)
    try:
        proc = subprocess.Popen(
            ["cloudflared", "tunnel", "--url", "http://localhost:8000", "--no-autoupdate"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
    except FileNotFoundError:
        print("cloudflared is not installed. Run: brew install cloudflared", flush=True)
        return

    url: dict[str, str | None] = {"value": None}
    stop = threading.Event()

    def heartbeat() -> None:
        while not stop.wait(HEARTBEAT_S):
            if url["value"] and proc.poll() is None:
                _write(url["value"])

    threading.Thread(target=heartbeat, daemon=True).start()
    try:
        assert proc.stdout is not None
        for line in proc.stdout:
            match = URL_RE.search(line)
            if match and not url["value"]:
                url["value"] = match.group(0)
                _write(match.group(0))
                print(f"Public URL: {match.group(0)}", flush=True)
            elif "ERR" in line:
                print(line.rstrip(), flush=True)
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        TUNNEL_FILE.unlink(missing_ok=True)
        proc.terminate()


if __name__ == "__main__":
    main()
