"""The "Best of the last 7 days": the picks of the last days, checked against today's prices.

The picks of each day are stored in data/state.json ("picks"). Each run checks the older picks:
1. In today's search results: the same route, departure day and nights → today's price.
2. Not in the results, but the route and nights had a complete live search today for that departure day
   → sold out or no longer flying ("gone").
3. Not covered today (for example a departure before today's search window): one price check, at most
   RECHECKS of them (Ryanair fare calendar, or one Google price calendar request for that day).
The score is calculated again with today's price (scoring.py). The place points and the reason are
stored with the pick, so the AI rates each trip once.
"""

import time
from datetime import date, timedelta

from config import Config
from deals import Trip
from destinations import DESTINATIONS
from hotels import Hotel
from official import Fare, Options, ryanair_options
from sources import Blocked, google_calendar
from state import State

LIVE = ("Ryanair API", "Google Flights")
SAME = 0.03  # a price change below 3% counts as the same price


def to_dict(t: Trip, today: date) -> dict:
    f, h = t.fare, t.hotel
    return {
        "origin": t.origin, "dest": t.dest, "out": t.out_date.isoformat(), "back": t.in_date.isoformat(),
        "price": round(t.price, 2), "usual": round(t.usual, 2), "source": f.source, "airline": f.airline,
        "out_time": f.out_time, "back_time": f.back_time, "place": t.place, "why": t.why,
        "found": (t.found or today).isoformat(),
        "found_price": round(t.found_price if t.found_price is not None else t.price, 2),
        "hotel": None if not h else {"name": h.name, "rating": h.rating, "reviews": h.reviews,
                                     "total": h.total, "link": h.link, "source": h.source},
    }


def from_dict(d: dict) -> Trip | None:
    if d["dest"] not in DESTINATIONS:
        return None
    city, country = DESTINATIONS[d["dest"]]
    out, back = date.fromisoformat(d["out"]), date.fromisoformat(d["back"])
    fare = Fare(d["price"], d["source"], d.get("out_time", ""), d.get("back_time", ""), d.get("airline", ""))
    hotel = Hotel(**d["hotel"]) if d.get("hotel") else None
    return Trip(d["origin"], d["dest"], city, country, out, back, fare, f"{(back - out).days} nights", d["usual"],
                hotel=hotel, place=d.get("place"), why=d.get("why", ""), found=date.fromisoformat(d["found"]),
                found_price=d.get("found_price", d["price"]))


def _key(d: dict) -> str:
    return f"{d['origin']}-{d['dest']}:{d['out']}:{d['back']}"


def store(state: State, today: date, trips: list[Trip]) -> None:
    """Add today's picks to the stored picks of today (a second run on the same day adds to the first)."""
    day = state.data.setdefault("picks", {}).setdefault(today.isoformat(), [])
    new = {t.key: to_dict(t, today) for t in trips}
    day[:] = [d for d in day if _key(d) not in new] + list(new.values())


def remember(state: State, trips: list[Trip]) -> None:
    """Save the place points and the reason of older picks in their stored records."""
    for t in trips:
        for d in state.data.get("picks", {}).get(t.found.isoformat() if t.found else "", []):
            if _key(d) == t.key:
                d["place"], d["why"] = t.place, t.why


def earlier(state: State, today: date, days: int, skip: set[str]) -> list[Trip]:
    """The stored picks of the last `days` days (today included), newest record of each trip first.

    `skip`: keys of today's options (they are in the ranking already)."""
    first = (today - timedelta(days=days - 1)).isoformat()
    found: dict[str, Trip] = {}
    for day in sorted(state.data.get("picks", {}), reverse=True):
        if day < first:
            break
        for d in state.data["picks"][day]:
            t = from_dict(d)
            if t and t.key not in skip and t.key not in found and t.out_date > today:
                found[t.key] = t
    return list(found.values())


def _status(t: Trip, fare: Fare) -> None:
    """Today's fare for an older pick. Flight times from the same source stay known when today's fare has none."""
    was = t.found_price or t.price
    same = fare.source == t.fare.source
    t.fare = Fare(fare.price, fare.source, fare.out_time or (t.fare.out_time if same else ""),
                  fare.back_time or (t.fare.back_time if same else ""), fare.airline or t.fare.airline)
    change = fare.price / was - 1 if was else 0
    t.status = "same" if abs(change) < SAME else ("lower" if change < 0 else "higher")


def check(trips: list[Trip], options: Options, searched: set, window: tuple[date, date] | None, cfg: Config,
          notes: list[str]) -> tuple[list[Trip], list[Trip]]:
    """Set today's price and status on the older picks. Returns (still available or not checked, gone)."""
    available, gone, todo = [], [], []
    for t in trips:
        fare = options.get((t.origin, t.dest), {}).get((t.out_date, t.nights))
        in_window = window is not None and window[0] <= t.out_date <= window[1]
        if fare:
            _status(t, fare)
            available.append(t)
        elif in_window and (t.origin, t.dest, t.nights) in searched:
            t.status = "gone"
            gone.append(t)
        else:
            todo.append(t)
    google_blocked = 0
    for i, t in enumerate(sorted(todo, key=lambda t: -t.score)):
        if i >= cfg.rechecks or (google_blocked >= 2 and t.fare.source != "Ryanair API"):
            t.status = "unchecked"
            available.append(t)
            continue
        try:
            if t.fare.source == "Ryanair API":
                found = ryanair_options(t.origin, {t.dest}, t.out_date, t.out_date, (t.nights,), cfg.adults)
                fare = found.get((t.origin, t.dest), {}).get((t.out_date, t.nights))
                checked = (t.origin, t.dest) in found
            else:
                prices = google_calendar(t.origin, t.dest, t.out_date, t.out_date, t.nights, cfg.adults, cfg.nonstop)
                fare = Fare(prices[t.out_date], "Google Flights") if t.out_date in prices else None
                checked = True
                time.sleep(cfg.request_delay)
        except Blocked:
            google_blocked += 1
            fare, checked = None, False
        except Exception as e:
            print(f"price check {t.key} failed: {type(e).__name__} {e}")
            fare, checked = None, False
        if fare:
            _status(t, fare)
            available.append(t)
        elif checked:
            t.status = "gone"
            gone.append(t)
        else:
            t.status = "unchecked"
            available.append(t)
    unchecked = sum(t.status == "unchecked" for t in available)
    if unchecked:
        notes.append(f"{unchecked} earlier picks could not be checked today (shown with their old price)")
    print(f"earlier picks: {len(available) - unchecked} available, {len(gone)} gone, {unchecked} not checked "
          f"({min(len(todo), cfg.rechecks)} price checks)")
    return available, gone
