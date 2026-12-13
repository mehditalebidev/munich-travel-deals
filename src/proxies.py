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
# Your own IP after a block: 1 minute, twice as long after each further block, at most 15 minutes,
# back to 1 minute after a good answer (as FareBot does). A long rest ended the whole search.
DIRECT_FIRST_PAUSE = 60
DIRECT_MAX_PAUSE = 15 * 60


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
    connection rests for a time: a proxy `rest_seconds`, your own IP a pause that grows with each block."""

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
        self.direct_pause = DIRECT_FIRST_PAUSE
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
        with self._lock:
            if seconds is None and proxy is DIRECT:
                seconds = self.direct_pause
                self.direct_pause = min(self.direct_pause * 2, DIRECT_MAX_PAUSE)
            elif seconds is None:
                seconds = self.rest_seconds
            self.rest_until[proxy] = time.time() + seconds
            self.blocks[label(proxy)] = self.blocks.get(label(proxy), 0) + 1

    def good(self, proxy: str | None) -> None:
        """A good answer: the next block of your own IP starts again with the first pause."""
        if proxy is DIRECT:
            with self._lock:
                self.direct_pause = DIRECT_FIRST_PAUSE

    def seconds_until_free(self) -> float:
        return max(0.0, min(self.rest_until.get(p, 0) for p in self.entries) - time.time())
