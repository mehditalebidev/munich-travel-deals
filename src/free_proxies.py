"""Free public HTTP proxies: download public lists, test them, keep the ones that work with Google Flights.

Public proxies change all the time: a timer tests them every day at 08:45 (`main.py proxies`). The daily
run uses that list, and tests the proxies itself only when the list is older than 48 hours.
Only flight searches go through them, and HTTPS certificates are checked, so they cannot read or change
the data. Some public proxies are machines whose owners do not know that they are open.
"""

import re
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

from sources import Blocked, google_calendar, http

SOURCES = [
    "https://api.proxyscrape.com/v4/free-proxy-list/get?request=display_proxies&protocol=http"
    "&proxy_format=ipport&format=text&timeout=10000",
    "https://raw.githubusercontent.com/TheSpeedX/PROXY-List/master/http.txt",
    "https://raw.githubusercontent.com/monosans/proxy-list/main/proxies/http.txt",
    "https://raw.githubusercontent.com/proxifly/free-proxy-list/main/proxies/protocols/http/data.txt",
    "https://raw.githubusercontent.com/clarketm/proxy-list/master/proxy-list-raw.txt",
]
IP_PORT = re.compile(r"^(?:http://)?(\d{1,3}(?:\.\d{1,3}){3}):(\d{2,5})$")
TUNNEL_CHECK = "https://www.cloudflare.com/cdn-cgi/trace"
MAX_AGE = 48 * 3600
MAX_SECONDS = 6.0  # slowest Google response to keep
MAX_KEEP = 300


def candidates() -> list[str]:
    found = []
    for url in SOURCES:
        try:
            with urllib.request.urlopen(url, timeout=30) as resp:
                text = resp.read(5_000_000).decode(errors="replace")
        except Exception as e:
            print(f"proxy list failed: {url.split('/')[2]}: {e}")
            continue
        for line in text.splitlines():
            m = IP_PORT.match(line.strip())
            if m and all(int(x) < 256 for x in m.group(1).split(".")) and 0 < int(m.group(2)) < 65536:
                found.append(f"http://{m.group(1)}:{m.group(2)}")
    return list(dict.fromkeys(found))


def _tunnels(proxy: str) -> bool:
    try:
        return "ip=" in http(TUNNEL_CHECK, retries=0, timeout=8, proxy=proxy)
    except Exception:
        return False


def _google_seconds(proxy: str) -> float | None:
    """Seconds for one Google Flights request through the proxy, or None if it does not work."""
    day = date.today() + timedelta(days=14)
    started = time.time()
    try:
        ok = google_calendar("MUC", "BCN", day, day + timedelta(days=7), 2, 1, proxy=proxy, timeout=10)
    except (Blocked, Exception):
        return None
    return time.time() - started if ok else None


def refresh(path: Path) -> list[str]:
    started = time.time()
    found = candidates()
    with ThreadPoolExecutor(150) as pool:
        tunnel_ok = [p for p, ok in zip(found, pool.map(_tunnels, found)) if ok]
    with ThreadPoolExecutor(50) as pool:
        timed = [(sec, p) for p, sec in zip(tunnel_ok, pool.map(_google_seconds, tunnel_ok)) if sec is not None]
    # Keep the fast ones, fastest first: slow proxies make the daily search take too long.
    working = [p for sec, p in sorted(timed) if sec <= MAX_SECONDS][:MAX_KEEP]
    print(f"free proxies: {len(found)} listed, {len(tunnel_ok)} tunnel HTTPS, {len(timed)} work with "
          f"Google Flights, {len(working)} kept (≤ {MAX_SECONDS:.0f} s) ({time.time() - started:.0f}s)")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(f"{p}\n" for p in working))
    return working


def load_or_refresh(path: Path, max_age: float = MAX_AGE) -> list[str]:
    if path.is_file() and time.time() - path.stat().st_mtime < max_age:
        return [line for line in path.read_text().splitlines() if line]
    return refresh(path)
