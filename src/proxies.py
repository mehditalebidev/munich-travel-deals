"""Proxy rotation for the Google Flights requests.

Only Google requests use proxies. Telegram and SerpApi always use the direct connection.
Supported: HTTP proxies (HTTPS goes through CONNECT, so certificates are still checked end to end).
"""

import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

DIRECT = None  # a pool entry that means "no proxy"
REST_SECONDS = 30 * 60


class AllBlocked(Exception):
    pass


def parse_proxy(line: str) -> str | None:
    """Accept http://user:pass@host:port, host:port:user:pass or host:port."""
    line = line.strip()
    if not line or line.startswith("#"):
        return None
    if "://" in line:
        return line
    parts = line.split(":")
    if len(parts) == 4:
        host, port, user, password = parts
        return f"http://{urllib.parse.quote(user, safe='')}:{urllib.parse.quote(password, safe='')}@{host}:{port}"
    if len(parts) == 2:
        return f"http://{line}"
    raise ValueError(f"unknown proxy format: {line.split(':')[0]}:…")


def load_proxies(inline: str = "", file: str = "", list_url: str = "") -> list[str]:
    lines = inline.split(",") if inline else []
    if file:
        lines += Path(file).expanduser().read_text().splitlines()
    if list_url:
        with urllib.request.urlopen(list_url, timeout=30) as resp:  # the provider's download link
            lines += resp.read().decode().splitlines()
    proxies = []
    for line in lines:
        proxy = parse_proxy(line)
        if proxy and proxy not in proxies:
            proxies.append(proxy)
    return proxies


def label(proxy: str | None) -> str:
    """Proxy name for logs, without the password."""
    if proxy is DIRECT:
        return "direct"
    p = urllib.parse.urlsplit(proxy)
    return f"{p.hostname}:{p.port}"


class ProxyPool:
    """Round robin over the proxies (and the direct connection).

    Each connection waits a minimum time between two requests (`direct_interval` for your own IP,
    `proxy_interval` for a proxy), however many workers ask at the same time. A blocked or dead
    connection rests for a time."""

    def __init__(self, proxies: list[str], include_direct: bool = True, rest_seconds: float = REST_SECONDS,
                 proxy_interval: float = 2.5, direct_interval: float = 5.0):
        self.rest_seconds = rest_seconds
        self.proxy_interval = proxy_interval
        self.direct_interval = direct_interval
        self.entries: list[str | None] = list(proxies)
        if include_direct or not self.entries:
            self.entries.append(DIRECT)
        self.rest_until: dict[str | None, float] = {}
        self.ready_at: dict[str | None, float] = {}
        self.blocks: dict[str, int] = {}
        self._next = 0
        self._lock = threading.Lock()

    def __len__(self) -> int:
        return len(self.entries)

    def next(self) -> str | None:
        """The next connection that is not resting and has waited its minimum time (waits if needed)."""
        while True:
            with self._lock:
                now, n, soonest = time.time(), len(self.entries), None
                for i in range(n):
                    proxy = self.entries[(self._next + i) % n]
                    if self.rest_until.get(proxy, 0) > now:
                        continue
                    ready = self.ready_at.get(proxy, 0)
                    if ready <= now:
                        self._next = (self._next + i + 1) % n
                        interval = self.direct_interval if proxy is DIRECT else self.proxy_interval
                        self.ready_at[proxy] = now + interval
                        return proxy
                    soonest = ready if soonest is None else min(soonest, ready)
                if soonest is None:
                    raise AllBlocked(f"all {n} connections are blocked or failed")
            time.sleep(min(max(soonest - time.time(), 0.05), 1.0))

    def rest(self, proxy: str | None, seconds: float | None = None) -> None:
        # The direct connection always rests the full time: it is one fixed IP.
        if seconds is None:
            seconds = REST_SECONDS if proxy is DIRECT else self.rest_seconds
        with self._lock:
            self.rest_until[proxy] = time.time() + seconds
            self.blocks[label(proxy)] = self.blocks.get(label(proxy), 0) + 1

    def seconds_until_free(self) -> float:
        return max(0.0, min(self.rest_until.get(p, 0) for p in self.entries) - time.time())
