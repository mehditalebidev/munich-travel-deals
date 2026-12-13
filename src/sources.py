"""Price sources: Google Flights price calendars (free, no key) and SerpApi Google Hotels."""

import json
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"


# One TLS context (one copy of the CA certificates) for all requests: a new context per request loads
# the certificate store again, which used gigabytes of memory with 200 parallel proxy checks.
_TLS = ssl.create_default_context()
_openers: dict[str | None, urllib.request.OpenerDirector] = {}


def _opener(proxy: str | None) -> urllib.request.OpenerDirector:
    if proxy in _openers:
        return _openers[proxy]
    # No proxy: the default proxy handler (system proxy settings, if any).
    handlers = [urllib.request.HTTPSHandler(context=_TLS)]
    if proxy:
        handlers.append(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
    opener = urllib.request.build_opener(*handlers)
    if len(_openers) < 500:  # the daily pool; the proxy check tries thousands once
        _openers[proxy] = opener
    return opener


def http(url: str, data: bytes | None = None, headers: dict | None = None, retries: int = 2, timeout: int = 30,
         proxy: str | None = None) -> str:
    req = urllib.request.Request(url, data=data, headers={"User-Agent": UA, **(headers or {})})
    for attempt in range(retries + 1):
        try:
            with _opener(proxy).open(req, timeout=timeout) as resp:
                return resp.read().decode()
        except urllib.error.HTTPError as e:
            if (e.code < 500 and e.code != 429) or attempt == retries:
                raise
        except (urllib.error.URLError, TimeoutError):
            if attempt == retries:
                raise
        time.sleep(3 * (attempt + 1))


# --- Google Flights price calendar ---------------------------------------------------------------
# The same internal endpoint the Google Flights date picker uses (request format from the MIT-licensed
# fast-flights project). One request returns the cheapest round-trip price for every departure day in
# a date range, for a fixed number of nights, all airlines, for all passengers together.

class Blocked(Exception):
    pass


CALENDAR_URL = (
    "https://www.google.com/_/FlightsFrontendUi/data/"
    "travel.frontend.flights.FlightsFrontendService/GetCalendarPicker"
)


def _segment(src: str, dst: str, day: str, stops: int) -> list:
    return [[[[src, 0]]], [[[dst, 0]]], None, stops, None, None, day, None, None, None, None, None, None, None, 3]


def google_calendar(
    origin: str, dest: str, first: date, last: date, nights: int, adults: int, nonstop: bool = True,
    proxy: str | None = None, timeout: int = 30,
) -> dict[date, float]:
    """{departure day: round-trip price in EUR for all adults} for trips of `nights` nights."""
    stops = 1 if nonstop else 0  # 0 = any, 1 = nonstop
    back = (first + timedelta(days=nights)).isoformat()
    inner = [
        None,
        [
            None, None, 1, None, [], 1, [adults, 0, 0, 0], None, None, None, None, None, None,
            [_segment(origin, dest, first.isoformat(), stops), _segment(dest, origin, back, stops)],
            None, None, None, 1, None, None, None, None, None, [dest],
        ],
        [first.isoformat(), last.isoformat()],
        None,
        [nights, nights],
    ]
    payload = json.dumps([None, json.dumps(inner, separators=(",", ":"))], separators=(",", ":"))
    query = urllib.parse.urlencode({"hl": "en", "gl": "DE", "curr": "EUR", "rt": "c"})
    try:
        text = http(
            f"{CALENDAR_URL}?{query}",
            data=("f.req=" + urllib.parse.quote(payload)).encode(),
            headers={"Content-Type": "application/x-www-form-urlencoded;charset=UTF-8"},
            retries=0,
            proxy=proxy,
            timeout=timeout,
        )
    except urllib.error.HTTPError as e:
        if e.code == 429:
            raise Blocked("Google Flights returned HTTP 429 (too many requests)") from e
        raise
    prices = {}
    for line in text.splitlines():
        if not line.startswith("["):
            continue
        try:
            rows = json.loads(line)
        except json.JSONDecodeError:
            continue
        for row in rows:
            if not (isinstance(row, list) and len(row) > 2 and row[0] == "wrb.fr"):
                continue
            if not row[2]:
                # An error code instead of data: Google limits the request rate.
                raise Blocked(f"Google Flights returned error {row[5] if len(row) > 5 else '?'}")
            try:
                offers = json.loads(row[2])[1] or []
            except (json.JSONDecodeError, IndexError, TypeError):
                raise ValueError("unexpected Google Flights response") from None
            for offer in offers:
                try:
                    price = offer[2][0][1]
                except (IndexError, TypeError):
                    continue
                if price:
                    prices[date.fromisoformat(offer[0])] = float(price)
    return prices


# --- SerpApi (hotels) --------------------------------------------------------------------------

SERPAPI = "https://serpapi.com"


class BudgetExceeded(Exception):
    pass


class SerpApi:
    """SerpApi client with a hard cap on the number of searches."""

    def __init__(self, key: str, budget: int):
        self.key = key
        self.budget = budget
        self.used = 0

    def searches_left(self) -> int:
        # account.json is free: it does not count as a search.
        data = json.loads(http(f"{SERPAPI}/account.json?" + urllib.parse.urlencode({"api_key": self.key})))
        return int(data.get("total_searches_left", 0))

    def search(self, **params) -> dict:
        if self.used >= self.budget:
            raise BudgetExceeded(f"SerpApi budget of {self.budget} searches used")
        self.used += 1
        url = f"{SERPAPI}/search.json?" + urllib.parse.urlencode({**params, "api_key": self.key})
        data = json.loads(http(url, retries=1, timeout=90))
        if data.get("error"):
            raise RuntimeError(f"SerpApi: {data['error']}")
        return data
