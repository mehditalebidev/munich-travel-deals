"""Official free flight price sources (no Google rate limit).

Ryanair: the fare calendar API of ryanair.com (no key). Cheapest one-way fare per day and route, with
departure times. Round trip = outbound + return fare.
Travelpayouts (Aviasales Data API): free token from travelpayouts.com. Round trips found by Aviasales
users in the last 48 hours, all airlines. Cached prices, so some are out of date.

Both return {(origin, dest): {(departure day, nights): Fare}} with prices for all travellers.
"""

import json
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sources import http


@dataclass
class Fare:
    price: float  # round trip, all travellers
    source: str
    out_time: str = ""
    back_time: str = ""
    airline: str = ""


Options = dict[tuple[str, str], dict[tuple[date, int], Fare]]

RYANAIR = "https://www.ryanair.com/api"


def _months(first: date, last: date) -> list[date]:
    months, m = [], first.replace(day=1)
    while m <= last:
        months.append(m)
        m = (m + timedelta(days=32)).replace(day=1)
    return months


def ryanair_options(origin: str, dests: set[str], first: date, last: date, nights: tuple[int, ...],
                    adults: int) -> Options:
    """Round trips on all Ryanair routes from `origin` to the airports in `dests`."""
    routes = json.loads(http(f"{RYANAIR}/views/locate/searchWidget/routes/en/airport/{origin}"))
    codes = [r["arrivalAirport"]["code"] for r in routes if r["arrivalAirport"]["code"] in dests]
    months = _months(first, last + timedelta(days=max(nights)))

    def calendar(src: str, dst: str) -> dict[date, tuple[float, str]]:
        fares = {}
        for m in months:
            data = json.loads(http(f"{RYANAIR}/farfnd/v4/oneWayFares/{src}/{dst}/cheapestPerDay?"
                                   + urllib.parse.urlencode({"outboundMonthOfDate": m.isoformat(),
                                                             "currency": "EUR"})))
            for f in data["outbound"]["fares"]:
                if f.get("price") and not f.get("unavailable") and not f.get("soldOut"):
                    fares[date.fromisoformat(f["day"])] = (f["price"]["value"], f["departureDate"][11:16])
        return fares

    def route(dest: str):
        try:
            return dest, calendar(origin, dest), calendar(dest, origin)
        except Exception:
            return dest, None, None

    options: Options = {}
    with ThreadPoolExecutor(3) as pool:
        for dest, out, back in pool.map(route, codes):
            if out is None:
                continue
            found = options.setdefault((origin, dest), {})
            for day, (price, time) in out.items():
                if not first <= day <= last:
                    continue
                for n in nights:
                    ret = back.get(day + timedelta(days=n))
                    if ret:
                        found[(day, n)] = Fare(round((price + ret[0]) * adults, 2), "Ryanair API", time, ret[1],
                                               "Ryanair")
    return options


TRAVELPAYOUTS = "https://api.travelpayouts.com/aviasales/v3/prices_for_dates"


def travelpayouts_options(origin: str, dests: set[str], first: date, last: date, nights: tuple[int, ...],
                          adults: int, token: str, nonstop: bool = True) -> Options:
    """Cached round trips from `origin` to all destinations, one request per (departure, return) month."""
    options: Options = {}
    for m in _months(first, last):
        for back_month in {m, (m + timedelta(days=32)).replace(day=1)}:
            params = {"origin": origin, "departure_at": m.strftime("%Y-%m"),
                      "return_at": back_month.strftime("%Y-%m"), "one_way": "false",
                      "direct": "true" if nonstop else "false", "sorting": "price", "limit": 1000,
                      "currency": "eur", "market": "de"}
            data = json.loads(http(f"{TRAVELPAYOUTS}?" + urllib.parse.urlencode(params),
                                   headers={"X-Access-Token": token}))
            for row in data.get("data", []):
                dest = row.get("destination_airport") or row.get("destination")
                if dest not in dests or not row.get("return_at"):
                    continue
                out = datetime.fromisoformat(row["departure_at"])
                back = datetime.fromisoformat(row["return_at"])
                n = (back.date() - out.date()).days
                if n not in nights or not first <= out.date() <= last:
                    continue
                fare = Fare(round(row["price"] * adults, 2), "Travelpayouts (cached)", out.strftime("%H:%M"),
                            back.strftime("%H:%M"), row.get("airline", ""))
                key = (out.date(), n)
                route = options.setdefault((origin, dest), {})
                if key not in route or fare.price < route[key].price:
                    route[key] = fare
    return options
