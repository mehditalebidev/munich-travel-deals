"""Add the picks of older daily reports (site/public/r/<date>/index.html) to the stored picks.

  .venv/bin/python tools/seed_picks.py 2026-11-08 2026-11-14 [--dry-run]

For the reports from before the "Best of the last 7 days" page (2026-11-14): the run did not store its
picks then. The trips have no place points; the next run rates them and scores them with today's prices.
"""

import base64
import re
import sys
import urllib.parse
from datetime import date, timedelta
from html import unescape
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import best  # noqa: E402
from config import Config  # noqa: E402
from destinations import DESTINATIONS  # noqa: E402
from deals import Trip  # noqa: E402
from hotels import Hotel  # noqa: E402
from official import Fare  # noqa: E402
from report import SITE  # noqa: E402
from state import State  # noqa: E402

ARTICLE = re.compile(r'<article class="option".*?</article>', re.S)


def _eur(text: str) -> float:
    return float(text.replace(",", ""))


def _find(pattern: str, text: str, default: str = "") -> str:
    m = re.search(pattern, text, re.S)
    return unescape(m.group(1)) if m else default


def _dates(flight_link: str) -> tuple[date, date] | None:
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(flight_link).query)
    if "dateOut" in q:
        return date.fromisoformat(q["dateOut"][0]), date.fromisoformat(q["dateIn"][0])
    if "tfs" in q:
        raw = base64.urlsafe_b64decode(q["tfs"][0] + "=" * (-len(q["tfs"][0]) % 4))
        days = re.findall(rb"\d{4}-\d{2}-\d{2}", raw)
        if len(days) >= 2:
            return date.fromisoformat(days[0].decode()), date.fromisoformat(days[1].decode())
    return None


def parse(html: str, day: date) -> list[Trip]:
    trips = []
    for a in ARTICLE.findall(html):
        via = re.search(r'<p class="o-via">(\w{3}) ⇄ (\w{3}) nonstop(?: · (.*?))? · ', a)
        hrefs = re.findall(r'<a class="btn[^"]*" href="([^"]+)"[^>]*>([^<]+)</a>', a)
        flight = next((unescape(h) for h, label in hrefs if label == "See these flights"), "")
        dates = _dates(flight)
        if not via or not dates or via.group(2) not in DESTINATIONS:
            continue
        origin, dest, airline = via.group(1), via.group(2), unescape(via.group(3) or "")
        city, country = DESTINATIONS[dest]
        times = re.findall(r'<span class="leg-times">(?:<b>(\d\d:\d\d)</b>)?', a)
        fare = Fare(_eur(_find(r'<div class="o-total"><b>€([\d,]+)</b>', a)),
                    _find(r"Source: (.*?)\.</p>", a, "Google Flights"),
                    times[0] if times else "", times[1] if len(times) > 1 else "", airline)
        hotel = None
        name = _find(r'<div class="h-name">(.*?)</div>', a)
        note = re.search(r'<div class="h-note">([\d.]+/\d+) · ([\d,]+) reviews · (.*?)</div>', a)
        stay_link = next((unescape(h) for h, label in hrefs if label == "See this stay"), "")
        if name and note and stay_link:
            hotel = Hotel(name, note.group(1), int(note.group(2).replace(",", "")),
                          _eur(_find(r'<div class="h-price">€([\d,]+)', a)), stay_link, unescape(note.group(3)))
        trips.append(Trip(origin, dest, city, country, dates[0], dates[1], fare, f"{(dates[1] - dates[0]).days} nights",
                          _eur(_find(r"<dt>Usual flights</dt><dd>€([\d,]+)", a)), hotel=hotel,
                          why=_find(r'<div class="why"><b>Why this one</b>(.*?)</div>', a), found=day,
                          found_price=fare.price))
    return trips


def main(argv: list[str]) -> int:
    first, last = date.fromisoformat(argv[0]), date.fromisoformat(argv[1])
    cfg = Config.from_env()
    state = State(cfg.data_dir / "state.json")
    day = first
    while day <= last:
        path = SITE / "r" / day.isoformat() / "index.html"
        if path.is_file():
            trips = parse(path.read_text(), day)
            best.store(state, day, trips)
            print(f"{day}: {len(trips)} picks: " + ", ".join(f"{t.city} {t.out_date:%d %b}" for t in trips))
        day += timedelta(days=1)
    if "--dry-run" not in argv:
        state.save()
        print("saved")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
