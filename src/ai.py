"""AI evaluation of the shortlist with Claude Code in headless mode (`claude -p`)."""

import json
import shutil
import subprocess
from datetime import date
from pathlib import Path

from config import Config
from deals import Trip

SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string", "description": "One or two sentences about today's best flight deals."},
        "picks": {
            "type": "array",
            "description": "The best trips, best first. Empty if nothing is a good deal.",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "why": {"type": "string", "description": "1-2 short sentences: why this trip is worth it."},
                },
                "required": ["id", "why"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["summary", "picks"],
    "additionalProperties": False,
}

PROMPT = """You choose flight deals for {adults} travellers who live in Munich, Germany.
Today is {today}. They want trips of 4 or 5 nights in Europe that leave between {lead} days and {months}
months from today, and only great flight deals: round trips that are clearly cheaper than usual.
The flight is what matters. The cost of the stay is not important.

The JSON on stdin lists the options found today. For each option:
- flights_round_trip_eur: the price of the outbound AND return flights for all {adults} travellers together
- usual_round_trip_eur: the usual round-trip price on this route (median of all dates, last 30 days)
- discount_pct: how much cheaper than usual; lowest_in_30_days: cheapest price seen in 30 days
- price_source: "Ryanair API" and "Google Flights" are live prices; "Travelpayouts (cached)" was found by
  other users in the last 48 hours and can be out of date. departure_time / return_departure_time are
  local departure times when known (a 06:00 flight back shortens the last day)
- origin MUC is Munich airport; FMM is Memmingen, about 1h15 from Munich (bus about €20-40 per person
  return, or car + parking). Prices are without checked bags.

Choose up to {max_picks} options. Judge each one on, in this order:
1. The flight deal: how far below the usual price the round trip is, and how cheap it is for the
   distance. Memmingen flights must also be good after the transfer to Memmingen.
2. Flight times: departure and return times that keep the 4-5 days useful.
3. Value of the destination in that season (weather, daylight, events, off-season closures).
Pick at most one option per city. Prefer variety. Do not pick weak deals to fill the list.
Write "why" in plain English, short and concrete: the deal, the flight times, the weather and what to do
then. Do not write prices in "why" or "summary": the message shows them next to each pick.
"""


def _claude_bin(cfg: Config) -> str:
    found = shutil.which(cfg.claude_bin)
    if found:
        return found
    fallback = Path.home() / ".local/bin/claude"
    return str(fallback) if fallback.exists() else cfg.claude_bin


def options_json(trips: list[Trip]) -> str:
    rows = []
    for t in trips:
        rows.append({
            "id": t.id,
            "city": t.city, "country": t.country, "origin": t.origin, "destination_airport": t.dest,
            "trip_type": t.kind, "depart": t.out_date.strftime("%a %Y-%m-%d"),
            "return": t.in_date.strftime("%a %Y-%m-%d"), "nights": t.nights,
            "flights_round_trip_eur": round(t.price), "usual_round_trip_eur": round(t.usual),
            "discount_pct": round(t.discount * 100), "lowest_in_30_days": t.lowest_seen,
            "price_source": t.fare.source, "airline": t.fare.airline or None,
            "departure_time": t.fare.out_time or None, "return_departure_time": t.fare.back_time or None,
            "hotel": None if not t.hotel else {
                "name": t.hotel.name, "rating": t.hotel.rating, "reviews": t.hotel.reviews,
                "total_eur": round(t.hotel.total), "source": t.hotel.source,
            },
        })
    return json.dumps(rows, ensure_ascii=False)


def evaluate(trips: list[Trip], cfg: Config, today: date) -> dict:
    """Return {"summary": str, "picks": [{"id", "why"}]} from Claude."""
    cmd = [
        _claude_bin(cfg), "-p",
        PROMPT.format(adults=cfg.adults, today=today.strftime("%A %Y-%m-%d"), max_picks=cfg.max_picks,
                      months=round(cfg.horizon_days / 30), lead=cfg.lead_days),
        "--output-format", "json", "--json-schema", json.dumps(SCHEMA),
        "--tools", "", "--strict-mcp-config", "--no-session-persistence", "--disable-slash-commands",
        "--effort", cfg.claude_effort,
    ]
    if cfg.claude_model:
        cmd += ["--model", cfg.claude_model]
    proc = subprocess.run(
        cmd, input=options_json(trips), capture_output=True, text=True, timeout=600, cwd=cfg.data_dir,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"claude exited with {proc.returncode}: {proc.stderr.strip()[:300]}")
    result = json.loads(proc.stdout)
    if result.get("is_error") or not result.get("structured_output"):
        raise RuntimeError(f"claude returned no result: {str(result.get('result'))[:300]}")
    out = result["structured_output"]
    valid = {t.id for t in trips}
    out["picks"] = [p for p in out["picks"] if p["id"] in valid][: cfg.max_picks]
    return out
