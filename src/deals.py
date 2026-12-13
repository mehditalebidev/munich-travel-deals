"""Collect round trips from all sources, compare them with the usual route price, and shortlist them."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, timedelta
from statistics import median

import links
import scoring
from config import Config
from destinations import DESTINATIONS
from hotels import Hotel
from official import Fare, Options, ryanair_options, travelpayouts_options
from proxies import DIRECT, AllBlocked, ProxyPool, label
from sources import Blocked, google_calendar
from state import State

NIGHTS = (4, 5)  # trip lengths in nights
DISCOVERY_NIGHTS = NIGHTS[0]
DISCOVERY_DAYS = 7  # every airport pair is checked for nonstop flights once in this many days
NEW_PAIRS_PER_DAY = 100  # never-checked pairs added to the daily check
DIRECT_INTERVAL = 2.5  # seconds between two Google requests from your own IP when proxies share the work
RETRY_SECONDS = 5  # a blocked request is sent once more on the same connection after this time


@dataclass
class Trip:
    origin: str
    dest: str
    city: str
    country: str
    out_date: date
    in_date: date
    fare: Fare  # round-trip flights for all travellers
    kind: str
    usual: float  # usual round-trip price on this route for all travellers
    lowest_seen: bool = False
    hotel: Hotel | None = None
    id: int = 0
    place: float | None = None  # 0-3 from the AI: the place in that season (scoring.py); None = not rated
    why: str = ""
    found: date | None = None  # the day the trip was found (older picks); None = today
    found_price: float | None = None  # the flight price on that day
    status: str = ""  # older picks: "same", "lower", "higher" (today's price) or "unchecked"

    @property
    def key(self) -> str:
        """The same flights on another day: route, dates."""
        return f"{self.origin}-{self.dest}:{self.out_date.isoformat()}:{self.in_date.isoformat()}"

    @property
    def price(self) -> float:
        return self.fare.price

    @property
    def nights(self) -> int:
        return (self.in_date - self.out_date).days

    @property
    def discount(self) -> float:
        return 1 - self.price / self.usual if self.usual else 0.0

    @property
    def price_points(self) -> float:
        return scoring.price_points(self.discount)

    @property
    def time_points(self) -> float:
        return scoring.time_points(self.fare.out_time, self.fare.back_time)

    @property
    def flight_points(self) -> float:
        return self.price_points + self.time_points

    @property
    def score(self) -> float:
        """0-10 (scoring.py): the flights (price, times) and the place. The stay does not count."""
        return self.flight_points + (scoring.PLACE_DEFAULT if self.place is None else self.place)

    def flight_link(self, adults: int) -> str:
        """The booking page for exactly these flights: Ryanair for Ryanair fares, Google Flights otherwise."""
        if self.fare.source == "Ryanair API":
            return links.ryanair(self.origin, self.dest, self.out_date, self.in_date, adults)
        return links.google_flights(self.origin, self.dest, self.out_date, self.in_date, adults)


@dataclass
class SearchStats:
    google_requests: int = 0
    google_failed: int = 0
    blocked: bool = False
    seconds: dict[str, float] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    # (origin, dest, nights) with a complete live search today (Ryanair calendars, Google calendars),
    # for departures from window[0] to window[1]: a trip missing there is sold out or no longer flies.
    searched: set[tuple[str, str, int]] = field(default_factory=set)
    window: tuple[date, date] | None = None


def trip_kind(out_date: date, nights: int) -> str | None:
    """Every trip of 4 or 5 nights, on any weekday."""
    return f"{nights} nights" if nights in NIGHTS else None


def _fetch_google(jobs: list[tuple[str, str, int]], first: date, last: date, cfg: Config, pool: ProxyPool,
                  deadline: float):
    """Google calendar requests, rotated over the proxy pool, in the order of `jobs`.

    Your own IP alone: one request at a time, paced so that all requests end near `deadline`.
    With proxies: up to 16 requests at the same time, and each IP waits REQUEST_DELAY between requests.
    A blocked request is sent once more after RETRY_SECONDS (in a test, 3 of 7 then got prices). If it is
    blocked again, the connection rests (proxies.py), and the search waits for it while time is left.
    No new request starts after `deadline`.
    Returns ({job: {day: price}}, failed requests, blocked)."""
    stop = threading.Event()
    if len(pool) == 1:
        # Your own IP only: one request at a time, spread over the time that is left.
        workers = 1
        pool.direct_interval = min(max((deadline - time.time()) / max(1, len(jobs)), cfg.min_pause),
                                   cfg.request_delay)
    else:
        # The pool paces each connection; your own IP gets at most one request every DIRECT_INTERVAL.
        workers = max(1, min(16, len(pool) // 4))
        pool.proxy_interval = cfg.request_delay
        pool.direct_interval = DIRECT_INTERVAL
    max_attempts = min(len(pool) + 1, 6)

    def request(job, proxy):
        return google_calendar(job[0], job[1], first, last, job[2], cfg.adults, cfg.nonstop,
                               proxy=proxy, timeout=8 if proxy else 30)

    def fetch(job):
        attempts = 0
        while attempts < max_attempts and not stop.is_set():
            if time.time() > deadline:
                return None, "late"
            try:
                proxy = pool.next()
            except AllBlocked:
                # Wait for the first connection that ends its rest, if that is before the deadline.
                wait = pool.seconds_until_free()
                if time.time() + wait > deadline:
                    stop.set()
                    return None, "blocked"
                time.sleep(max(wait, 0.1))
                continue
            attempts += 1
            try:
                prices = request(job, proxy)
                pool.good(proxy)
                return prices, "ok"
            except Blocked as e:
                if time.time() + RETRY_SECONDS < deadline:
                    time.sleep(RETRY_SECONDS)
                    try:
                        prices = request(job, proxy)
                        print(f"blocked on {label(proxy)}, the retry got prices: {e}")
                        pool.good(proxy)
                        return prices, "ok"
                    except Exception:
                        pass  # blocked again, or failed: the connection rests
                print(f"blocked on {label(proxy)}: {e}")
                pool.rest(proxy)
            except ValueError as e:
                # An answer in a format the parser does not know: Google changed it. This is not a block.
                print(f"Google request {job} on {label(proxy)}: {e}")
                return None, "failed"
            except Exception as e:
                # Your own IP: the request failed. A proxy: dead or slow.
                if proxy is DIRECT and not isinstance(e, (TimeoutError, ConnectionError)):
                    print(f"Google request {job} failed: {type(e).__name__} {e}")
                    return None, "failed"
                pool.rest(proxy, None if proxy is DIRECT else 10 * 60)
        return None, "blocked" if stop.is_set() else "failed"

    with ThreadPoolExecutor(workers) as executor:
        outcomes = list(executor.map(fetch, jobs))
    results = {job: prices for job, (prices, status) in zip(jobs, outcomes) if status == "ok"}
    failed = sum(status == "failed" for _, status in outcomes)
    late = sum(status == "late" for _, status in outcomes)
    if late:
        print(f"google: {late} requests skipped (time limit)")
    return results, failed, stop.is_set()


def _merge(into: Options, new: Options) -> None:
    for route, fares in new.items():
        target = into.setdefault(route, {})
        for key, fare in fares.items():
            if key not in target or fare.price < target[key].price:
                target[key] = fare


def collect_options(cfg: Config, state: State, today: date, pool: ProxyPool) -> tuple[Options, SearchStats]:
    first, last = today + timedelta(days=cfg.lead_days), today + timedelta(days=cfg.horizon_days)
    dests = set(DESTINATIONS)
    stats, options = SearchStats(window=(first, last)), {}
    run_started = time.time()

    # 1. Official free sources.
    covered = set()
    if "FMM" in cfg.origins:
        started = time.time()
        try:
            ryanair = ryanair_options("FMM", dests, first, last, NIGHTS, cfg.adults)
            _merge(options, ryanair)
            covered |= {route for route, fares in ryanair.items() if fares}
            stats.searched |= {(o, d, n) for o, d in ryanair for n in NIGHTS}
        except Exception as e:
            stats.errors.append(f"Ryanair API failed ({type(e).__name__})")
        stats.seconds["ryanair"] = round(time.time() - started)
    if cfg.travelpayouts_token:
        started = time.time()
        for origin in cfg.origins:
            try:
                _merge(options, travelpayouts_options(origin, dests, first, last, NIGHTS, cfg.adults,
                                                      cfg.travelpayouts_token, cfg.nonstop))
            except Exception as e:
                stats.errors.append(f"Travelpayouts {origin} failed ({type(e).__name__})")
        stats.seconds["travelpayouts"] = round(time.time() - started)

    # 2. Google Flights calendars for the routes that Ryanair does not cover.
    started = time.time()
    pairs = sorted((o, d) for o in cfg.origins for d in DESTINATIONS if (o, d) not in covered)
    # Check 1/7 of the pairs each day for new or ended routes (all of them on the first run),
    # plus up to NEW_PAIRS_PER_DAY pairs that were never checked (for example new destinations).
    checked = state.checked_routes()
    if not checked:
        discovery = pairs
    else:
        discovery = pairs[today.toordinal() % DISCOVERY_DAYS::DISCOVERY_DAYS]
        in_slice = set(discovery)
        discovery += [p for p in pairs if f"{p[0]}-{p[1]}" not in checked and p not in in_slice][:NEW_PAIRS_PER_DAY]
    rest = set(pairs) - set(discovery)
    active = [p for p in state.active_routes(today) if p in rest]
    # Known routes first, then the discovery: if time runs out, the known routes have their prices.
    jobs = [(o, d, n) for o, d in active for n in NIGHTS] + [(o, d, DISCOVERY_NIGHTS) for o, d in discovery]
    deadline = run_started + cfg.search_minutes * 60
    # Reserve time for the other trip lengths of the routes the discovery finds (about 1 in 2 pairs).
    share = len(jobs) / max(1, len(jobs) + len(discovery))
    results, stats.google_failed, stats.blocked = _fetch_google(
        jobs, first, last, cfg, pool, started + (deadline - started) * share)
    found = [(o, d) for o, d in discovery if results.get((o, d, DISCOVERY_NIGHTS))]
    if found and not stats.blocked and time.time() < deadline:
        more_jobs = [(o, d, n) for o, d in found for n in NIGHTS if n != DISCOVERY_NIGHTS]
        more, more_failed, stats.blocked = _fetch_google(more_jobs, first, last, cfg, pool, deadline)
        results |= more
        stats.google_failed += more_failed
    for o, d in discovery:
        if (o, d, DISCOVERY_NIGHTS) in results:
            state.mark_route(f"{o}-{d}", bool(results[(o, d, DISCOVERY_NIGHTS)]), today)
    # A known route with prices stays active. Without this, a route expires 14 days after its last
    # discovery check (State.active_routes), also when it has prices every day and no discovery runs.
    for o, d in active:
        if any(results.get((o, d, n)) for n in NIGHTS):
            state.mark_route(f"{o}-{d}", True, today)
    stats.google_requests = len(results) + stats.google_failed
    stats.searched |= set(results)
    google: Options = {}
    for (o, d, n), prices in results.items():
        for day, price in prices.items():
            if first <= day <= last:
                google.setdefault((o, d), {})[(day, n)] = Fare(price, "Google Flights")
    _merge(options, google)
    stats.seconds["google"] = round(time.time() - started)
    return options, stats


def build_trips(options: Options, state: State, today: date) -> list[Trip]:
    """Weekend and short trips, each with the usual price of its route."""
    trips = []
    for (origin, dest), fares in options.items():
        valid = [(day, n, fare) for (day, n), fare in fares.items() if trip_kind(day, n)]
        if not valid or dest not in DESTINATIONS:
            continue
        # Usual price = median of all options on the route, averaged over the last 30 days.
        key = f"route:{origin}-{dest}"
        state.observe(key, today, median(f.price for _, _, f in valid))
        usual = state.usual(key, today)
        city, country = DESTINATIONS[dest]
        route_trips = [Trip(origin, dest, city, country, day, day + timedelta(days=n), fare, trip_kind(day, n),
                            usual) for day, n, fare in valid]
        for kind in sorted({t.kind for t in route_trips}):
            of_kind = [t for t in route_trips if t.kind == kind]
            if not of_kind:
                continue
            best_key = f"best:{origin}-{dest}:{kind}"
            lowest = state.lowest_before(best_key, today)
            state.observe(best_key, today, min(t.price for t in of_kind))
            for t in of_kind:
                t.lowest_seen = lowest is not None and t.price < lowest
            trips += of_kind
    return trips


def shortlist(trips: list[Trip], cfg: Config, state: State, today: date) -> list[Trip]:
    """The best flights (price and time points): max 3 per city, different dates, no city sent in the last 7 days."""
    picked, per_city, seen = [], {}, set()
    for t in sorted(trips, key=lambda t: (-t.flight_points, t.price)):
        if state.recently_sent(t.city, t.price, today) or per_city.get(t.city, 0) >= cfg.max_per_city:
            continue
        # Skip near-copies: same city, same trip type, departure within 2 days of one already picked.
        if any((t.city, t.kind, t.out_date + timedelta(days=k)) in seen for k in range(-2, 3)):
            continue
        picked.append(t)
        per_city[t.city] = per_city.get(t.city, 0) + 1
        seen.add((t.city, t.kind, t.out_date))
        if len(picked) == cfg.shortlist:
            break
    for i, t in enumerate(picked, 1):
        t.id = i
    return picked
