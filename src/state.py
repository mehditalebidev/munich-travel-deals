"""Persistent state in one JSON file: price history, sent deals, active routes, runs, SerpApi usage,
the picks of each day (best.py)."""

import json
import os
from datetime import date, timedelta
from pathlib import Path
from statistics import median

KEEP_DAYS = 60


class State:
    def __init__(self, path: Path):
        self.path = path
        self.data = {"obs": {}, "sent": {}, "runs": {}, "serpapi": {}, "routes": {}, "picks": {}}
        if path.is_file():
            self.data.update(json.loads(path.read_text()))

    def save(self) -> None:
        cutoff = (date.today() - timedelta(days=KEEP_DAYS)).isoformat()
        obs = self.data["obs"]
        for key in list(obs):
            obs[key] = {d: v for d, v in obs[key].items() if d >= cutoff}
            if not obs[key]:
                del obs[key]
        for section in ("sent", "runs", "serpapi", "picks"):
            self.data[section] = {
                k: v for k, v in self.data[section].items() if (v["day"] if section == "sent" else k) >= cutoff
            }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=1, sort_keys=True))
        os.replace(tmp, self.path)

    # Price history: one value per key per day.

    def observe(self, key: str, day: date, value: float) -> None:
        self.data["obs"].setdefault(key, {})[day.isoformat()] = round(value, 2)

    def history(self, key: str, today: date, days: int = 30) -> dict[str, float]:
        start = (today - timedelta(days=days)).isoformat()
        return {d: v for d, v in self.data["obs"].get(key, {}).items() if d >= start}

    def usual(self, key: str, today: date, min_points: int = 1) -> float | None:
        values = list(self.history(key, today).values())
        return median(values) if len(values) >= min_points else None

    def lowest_before(self, key: str, today: date) -> float | None:
        values = [v for d, v in self.history(key, today).items() if d < today.isoformat()]
        return min(values) if values else None

    # Sent deals: do not repeat a route unless the price drops further.

    def recently_sent(self, key: str, price: float, today: date, days: int = 7) -> bool:
        sent = self.data["sent"].get(key)
        if not sent or sent["day"] < (today - timedelta(days=days)).isoformat():
            return False
        return price >= sent["price"] * 0.9

    def mark_sent(self, key: str, price: float, today: date) -> None:
        self.data["sent"][key] = {"price": round(price, 2), "day": today.isoformat()}

    # Runs and SerpApi usage.

    def ran_on(self, day: date) -> bool:
        """True after the scheduled run of `day`. Manual runs (--force) do not count."""
        run = self.data["runs"].get(day.isoformat(), {})
        return run.get("status") == "ok" and run.get("scheduled", True)

    def finish_run(self, day: date, **info) -> None:
        self.data["runs"][day.isoformat()] = {"status": "ok", **info}

    def serpapi_used(self, day: date) -> int:
        return self.data["serpapi"].get(day.isoformat(), 0)

    def add_serpapi_use(self, day: date, n: int) -> None:
        self.data["serpapi"][day.isoformat()] = self.serpapi_used(day) + n

    # Airport pairs with nonstop flights: {"MUC-BCN": {"active": true, "checked": "2026-11-01"}}.

    def checked_routes(self) -> set[str]:
        return set(self.data["routes"])

    def mark_route(self, route: str, active: bool, today: date) -> None:
        self.data["routes"][route] = {"active": active, "checked": today.isoformat()}

    def active_routes(self, today: date, max_age_days: int = 14) -> list[tuple[str, str]]:
        cutoff = (today - timedelta(days=max_age_days)).isoformat()
        return sorted(tuple(r.split("-")) for r, v in self.data["routes"].items()
                      if v["active"] and v["checked"] >= cutoff)
