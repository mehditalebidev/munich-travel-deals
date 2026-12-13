"""Drive the logged-in Brave from the Hermes setup through the Chrome DevTools Protocol (CDP).

Same browser, port and profile as ~/.hermes/scripts/kz_espresso_collect.py: if Brave is not running,
it is started on a virtual screen. Each user of the browser opens its own tab and closes it after use.
"""

import json
import os
import subprocess
import time
import urllib.request
from pathlib import Path

from websockets.sync.client import connect

CDP = "http://127.0.0.1:9222"
PROFILE = Path.home() / ".hermes" / "chrome-debug"


def _http_json(path: str, method: str = "GET"):
    with urllib.request.urlopen(urllib.request.Request(CDP + path, method=method), timeout=5) as r:
        return json.loads(r.read())


def ensure_browser() -> None:
    try:
        _http_json("/json/version")
        return
    except Exception:
        pass
    env = {k: v for k, v in os.environ.items() if k != "WAYLAND_DISPLAY"}
    subprocess.Popen(
        ["xvfb-run", "-a", "-s", "-screen 0 1920x1080x24", "brave", "--ozone-platform=x11",
         "--remote-debugging-port=9222", f"--user-data-dir={PROFILE}", "--no-first-run",
         "--no-default-browser-check"],
        env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    for _ in range(30):
        time.sleep(1)
        try:
            _http_json("/json/version")
            return
        except Exception:
            pass
    raise RuntimeError("Brave did not open its debug port within 30 s")


class Tab:
    def __init__(self):
        ensure_browser()
        self.target = _http_json("/json/new?about:blank", method="PUT")
        self.ws = connect(self.target["webSocketDebuggerUrl"], max_size=None, open_timeout=10)
        self.n = 0

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def call(self, method: str, **params):
        self.n += 1
        self.ws.send(json.dumps({"id": self.n, "method": method, "params": params}))
        while True:
            msg = json.loads(self.ws.recv(timeout=60))
            if msg.get("id") == self.n:
                if "error" in msg:
                    raise RuntimeError(f"{method}: {msg['error']}")
                return msg.get("result", {})

    def eval(self, expr: str):
        return self.call("Runtime.evaluate", expression=expr, returnByValue=True,
                         awaitPromise=True).get("result", {}).get("value")

    def goto(self, url: str, settle: float = 2.0) -> None:
        # Mark the old document, so a "complete" readyState is from the new page, not the old one.
        self.eval("window.__mtdOld = 1")
        self.call("Page.navigate", url=url)
        for _ in range(80):
            time.sleep(0.5)
            if self.eval("window.__mtdOld === undefined && document.readyState === 'complete'"):
                break
        time.sleep(settle)

    def text(self, limit: int = 200_000) -> str:
        return self.eval(f"document.body ? document.body.innerText.slice(0, {limit}) : ''") or ""

    def close(self) -> None:
        try:
            self.ws.close()
            urllib.request.urlopen(CDP + "/json/close/" + self.target["id"], timeout=5)
        except Exception:
            pass
