"""AI evaluation with Claude Code in headless mode (`claude -p`).

rate_places: for each trip, the place in that season (0-3 points) and a short reason. The price and
flight-time points are calculated (scoring.py): the AI does not see the prices and does not rank the trips.
"""

import json
import shutil
import subprocess
from datetime import date
from pathlib import Path

from config import Config
from deals import Trip
from scoring import PLACE_MAX

PLACES_SCHEMA = {
    "type": "object",
    "properties": {
        "trips": {
            "type": "array",
            "description": "One entry for each trip in the input.",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "place": {"type": "integer", "minimum": 0, "maximum": PLACE_MAX},
                    "why": {"type": "string", "description": "One or two short sentences: the place on those "
                                                             "dates, then the weak point of the trip if any."},
                },
                "required": ["id", "place", "why"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["trips"],
    "additionalProperties": False,
}

PLACES = """You help {adults} travellers who live in Munich, Germany, choose trips of 4 or 5 nights in Europe.
Today is {today}. The trips are in the JSON on stdin. Their flights are scored already: the price against
the usual price of the route, and the flight times. Your part is only the place on those dates.

Give each trip "place" points:
- 3: one of the best choices for those dates: weather that suits the place (warm and sunny for a beach or
  an island, mild and mostly dry for a city), enough daylight, everything open, enough to do for 4-5 days.
- 2: a good place for those dates.
- 1: acceptable, with a clear weak point in that season: cold, rain, short days, many places closed, or
  little to do for 4-5 days.
- 0: not worth a trip on those dates.
Judge the place, not the price. The same city on other dates can get other points.

"why": one or two short sentences in plain English: what the place offers on those dates, then the weak
point of the trip if any, for example a return flight before 09:00, an outbound flight before 07:00, or
the transfer to Memmingen (origin FMM, about 1h15 from Munich). Do not write prices.

Fields: departure_time and return_departure_time are local departure times (null: not known).
"""


def _claude_bin(cfg: Config) -> str:
    found = shutil.which(cfg.claude_bin)
    if found:
        return found
    fallback = Path.home() / ".local/bin/claude"
    return str(fallback) if fallback.exists() else cfg.claude_bin


def trips_json(trips: list[Trip]) -> str:
    return json.dumps([{
        "id": t.id, "city": t.city, "country": t.country, "origin": t.origin, "destination_airport": t.dest,
        "depart": t.out_date.strftime("%a %Y-%m-%d"), "return": t.in_date.strftime("%a %Y-%m-%d"),
        "nights": t.nights, "departure_time": t.fare.out_time or None,
        "return_departure_time": t.fare.back_time or None,
    } for t in trips], ensure_ascii=False)


def _ask(prompt: str, schema: dict, stdin: str, cfg: Config) -> dict:
    cmd = [
        _claude_bin(cfg), "-p", prompt,
        "--output-format", "json", "--json-schema", json.dumps(schema),
        "--tools", "", "--strict-mcp-config", "--no-session-persistence", "--disable-slash-commands",
        "--effort", cfg.claude_effort,
    ]
    if cfg.claude_model:
        cmd += ["--model", cfg.claude_model]
    proc = subprocess.run(cmd, input=stdin, capture_output=True, text=True, timeout=600, cwd=cfg.data_dir)
    if proc.returncode != 0:
        raise RuntimeError(f"claude exited with {proc.returncode}: {proc.stderr.strip()[:300]}")
    result = json.loads(proc.stdout)
    if result.get("is_error") or not result.get("structured_output"):
        raise RuntimeError(f"claude returned no result: {str(result.get('result'))[:300]}")
    return result["structured_output"]


def rate_places(trips: list[Trip], cfg: Config, today: date) -> int:
    """Set place and why on the trips (by their id). Returns the number of trips rated."""
    prompt = PLACES.format(adults=cfg.adults, today=today.strftime("%A %Y-%m-%d"))
    out = _ask(prompt, PLACES_SCHEMA, trips_json(trips), cfg)
    by_id, rated = {t.id: t for t in trips}, 0
    for r in out["trips"]:
        t = by_id.pop(r["id"], None)
        if t:
            t.place, t.why = max(0, min(PLACE_MAX, r["place"])), r["why"]
            rated += 1
    return rated
