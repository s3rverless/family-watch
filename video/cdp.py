"""A minimal Chrome DevTools client: drive headless Chrome from Python (no Node needed)."""

from __future__ import annotations

import base64
import json
import shutil
import subprocess
import tempfile
import time
import urllib.request

from websockets.sync.client import connect

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


class Chrome:
    def __init__(self, width: int, height: int, scale: float = 1.0, port: int = 9333) -> None:
        self.dir = tempfile.mkdtemp(prefix="fw-chrome-")
        self.proc = subprocess.Popen(
            [CHROME, "--headless=new", "--hide-scrollbars", "--mute-audio", f"--remote-debugging-port={port}",
             "--remote-allow-origins=*", f"--user-data-dir={self.dir}", f"--window-size={width},{height}", "about:blank"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        target = None
        deadline = time.time() + 25
        while time.time() < deadline and not target:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=2) as response:
                    target = next((t for t in json.loads(response.read()) if t.get("type") == "page"), None)
            except OSError:
                time.sleep(0.2)
        if not target:
            self.close()
            raise RuntimeError("Chrome did not start")
        self.ws = connect(target["webSocketDebuggerUrl"], max_size=None)
        self.n = 0
        self.call("Page.enable")
        self.size(width, height, scale)

    def call(self, method: str, **params):
        self.n += 1
        self.ws.send(json.dumps({"id": self.n, "method": method, "params": params}))
        while True:
            message = json.loads(self.ws.recv())
            if message.get("id") == self.n:
                if "error" in message:
                    raise RuntimeError(f"{method}: {message['error'].get('message')}")
                return message.get("result", {})

    def size(self, width: int, height: int, scale: float = 1.0) -> None:
        self.call("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=scale, mobile=False)

    def js(self, expression: str, wait: bool = False):
        result = self.call("Runtime.evaluate", expression=expression, returnByValue=True, awaitPromise=wait)
        if "exceptionDetails" in result:
            detail = result["exceptionDetails"]
            raise RuntimeError(detail.get("exception", {}).get("description") or detail.get("text"))
        return result["result"].get("value")

    def until(self, expression: str, seconds: float = 15, every: float = 0.1) -> bool:
        deadline = time.time() + seconds
        while time.time() < deadline:
            try:
                if self.js(expression):
                    return True
            except RuntimeError:
                pass
            time.sleep(every)
        return False

    def goto(self, url: str) -> None:
        self.call("Page.navigate", url=url)
        time.sleep(0.2)
        self.until("document.readyState === 'complete'", 20)

    def shot(self, fmt: str = "png", quality: int | None = None, clip: dict | None = None) -> bytes:
        params: dict = {"format": fmt}
        if quality:
            params["quality"] = quality
        if fmt == "jpeg":
            params["optimizeForSpeed"] = True
        if clip:
            params["clip"] = {**clip, "scale": 1}
            params["captureBeyondViewport"] = True
        return base64.b64decode(self.call("Page.captureScreenshot", **params)["data"])

    def close(self) -> None:
        try:
            self.ws.close()
        except Exception:  # noqa: BLE001
            pass
        self.proc.terminate()
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        shutil.rmtree(self.dir, ignore_errors=True)
