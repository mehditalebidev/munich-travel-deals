"""Hotel and apartment prices for the top trips.

1. Booking.com through the logged-in Brave from the Hermes setup (free). Review score 8.0+/10,
   private rooms only (no dorms), at least 30 reviews, cheapest first.
2. SerpApi Google Hotels (4.0+/5) if Booking fails and a SERPAPI_KEY is set.
"""

import re
import time
import urllib.parse
from dataclasses import dataclass

import links
from config import Config
from sources import SerpApi


@dataclass
class Hotel:
    name: str
    rating: str  # "8.6/10" or "4.3/5"
    reviews: int
    total: float  # whole stay, all travellers
    link: str
    source: str


BOOKING_CARDS_JS = """(() => [...document.querySelectorAll('[data-testid="property-card"]')].map(c => ({
  name: (c.querySelector('[data-testid="title"]')||{}).innerText||'',
  price: (c.querySelector('[data-testid="price-and-discounted-price"]')||{}).innerText||'',
  score: (c.querySelector('[data-testid="review-score"]')||{}).innerText||'',
  link: ((c.querySelector('a[data-testid="title-link"]')||{}).href||'').split('?')[0],
  text: c.innerText.slice(0, 600)
})))()"""
SHARED_ROOM = re.compile(r"dormitor|\bdorm\b|bunk bed|bed in \d|capsule|shared bathroom", re.I)
SCORE = re.compile(r"Scored (\d+(?:\.\d+)?)")
REVIEWS = re.compile(r"([\d,.]+) reviews?")
PRICE = re.compile(r"€\s?([\d,.]+)")
BLOCK_MARKS = ("are you a robot", "verify you are human", "captcha")


def _number(text: str) -> float:
    return float(text.replace(",", "").replace(".", "") if re.search(r"\d[.,]\d{3}\b", text) else text)


def booking_search(tab, trip, cfg: Config) -> Hotel | None:
    stay = {"checkin": trip.out_date.isoformat(), "checkout": trip.in_date.isoformat(),
            "group_adults": cfg.adults, "no_rooms": 1, "group_children": 0, "selected_currency": "EUR"}
    query = {"ss": f"{trip.city}, {trip.country}", **stay, "lang": "en-gb",
             "nflt": f"review_score={int(cfg.min_hotel_score * 10)}", "order": "price"}
    tab.goto("https://www.booking.com/searchresults.en-gb.html?" + urllib.parse.urlencode(query), settle=3)
    cards = tab.eval(BOOKING_CARDS_JS) or []
    if not cards and any(m in tab.text(3000).lower() for m in BLOCK_MARKS):
        raise PermissionError("Booking.com shows a robot check")
    best = None
    for c in cards:
        score, reviews, price = SCORE.search(c["score"]), REVIEWS.search(c["score"]), PRICE.search(c["price"])
        if not (score and reviews and price) or SHARED_ROOM.search(c["text"]):
            continue
        n_reviews = int(reviews.group(1).replace(",", "").replace(".", ""))
        if float(score.group(1)) < cfg.min_hotel_score or n_reviews < cfg.min_hotel_reviews:
            continue
        total = _number(price.group(1))
        if best is None or total < best.total:
            link = (links.booking_hotel(c["link"], trip.out_date, trip.in_date, cfg.adults) if c["link"] else
                    links.booking_search(f"{trip.city}, {trip.country}", trip.out_date, trip.in_date, cfg.adults))
            best = Hotel(c["name"], f"{float(score.group(1)):.1f}/10", n_reviews, total, link, "Booking.com")
    return best


def serpapi_search(serp: SerpApi, trip, cfg: Config) -> Hotel | None:
    data = serp.search(
        engine="google_hotels", q=f"{trip.city}, {trip.country}",
        check_in_date=trip.out_date.isoformat(), check_out_date=trip.in_date.isoformat(),
        adults=cfg.adults, currency="EUR", gl="de", hl="en", rating=8, sort_by=3,
    )
    best = None
    for p in data.get("properties", []):
        total = (p.get("total_rate") or {}).get("extracted_lowest")
        rating, reviews = p.get("overall_rating") or 0, p.get("reviews") or 0
        if not total or rating < cfg.min_hotel_score / 2 or reviews < cfg.min_hotel_reviews:
            continue
        if best is None or total < best.total:
            link = p.get("link") or "https://www.google.com/travel/search?" + urllib.parse.urlencode(
                {"q": f"{p.get('name', '')} {trip.city}"})
            best = Hotel(p.get("name", "?"), f"{rating:.1f}/5", reviews, float(total), link, "Google Hotels")
    return best


def add_hotels(trips: list, cfg: Config, serp: SerpApi | None, notes: list[str]) -> None:
    """Add the cheapest good stay to the best trip of the first `cfg.hotel_lookups` cities."""
    todo, cities = [], set()
    for t in trips:
        if t.city not in cities and len(todo) < cfg.hotel_lookups:
            todo.append(t)
            cities.add(t.city)
    tab = None
    try:
        from browser import Tab  # needs the websockets package (.venv)
        tab = Tab()
    except Exception as e:
        notes.append(f"Booking.com search not available ({type(e).__name__})")
    try:
        for trip in todo:
            if tab:
                try:
                    trip.hotel = booking_search(tab, trip, cfg)
                    time.sleep(2.2)
                    continue
                except PermissionError as e:
                    notes.append(str(e))
                    tab.close()
                    tab = None
                except Exception as e:
                    print(f"Booking.com search for {trip.city} failed: {e}")
            if serp:
                try:
                    trip.hotel = serpapi_search(serp, trip, cfg)
                except Exception as e:
                    print(f"SerpApi hotel search for {trip.city} failed: {e}")
    finally:
        if tab:
            tab.close()
