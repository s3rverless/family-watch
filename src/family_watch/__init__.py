def main() -> None:
    """One command for the demo: the app plus its tunnel. Run: uv run family-watch"""
    import atexit
    import os
    import signal
    import subprocess
    import sys
    import threading

    import uvicorn

    stop = threading.Event()
    child: dict[str, subprocess.Popen | None] = {"proc": None}

    def supervise() -> None:
        # Keep a tunnel running; if cloudflared dies, start a new one after a short pause.
        while not stop.is_set():
            child["proc"] = subprocess.Popen([sys.executable, "-m", "family_watch.tunnel"])
            child["proc"].wait()
            if stop.wait(3):
                break

    def cleanup() -> None:
        stop.set()
        proc = child["proc"]
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()

    def on_term(*_: object) -> None:
        # uvicorn re-raises SIGTERM after it shuts down; without this the tunnel would be left running.
        cleanup()
        os._exit(0)  # state is saved on every change, so there is nothing to wait for

    threading.Thread(target=supervise, daemon=True).start()
    atexit.register(cleanup)
    signal.signal(signal.SIGTERM, on_term)
    print("Family Watch: http://localhost:8000  (the tunnel light turns green in a few seconds)", flush=True)
    uvicorn.run("family_watch.app:app", host="127.0.0.1", port=8000, reload=False)
