"""Daily travel deals from Munich / Memmingen, scored by the flights and the place (scoring.py), sent to
Telegram, with a "Best of the last 7 days" page.

  .venv/bin/python src/main.py run [--force] [--dry-run [--keep-state]] [--no-ai]
                                     daily job (once a day unless --force); --dry-run prints the message
  .venv/bin/python src/main.py chat-id                               chat IDs that wrote to the bot
  .venv/bin/python src/main.py proxies                               test the free public proxies now
"""

import json
import os
import sys
import time
import traceback
import urllib.request
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import free_proxies  # noqa: E402
import best  # noqa: E402
from ai import rate_places  # noqa: E402
from config import Config  # noqa: E402
from deals import Trip, build_trips, collect_options, shortlist  # noqa: E402
from hotels import add_hotels  # noqa: E402
from message import build_message, send_telegram  # noqa: E402
from proxies import DIRECT, ProxyPool, load_proxies  # noqa: E402
from publish import publish  # noqa: E402
import report  # noqa: E402
from scoring import PLACE_DEFAULT, PLACE_MAX  # noqa: E402
from sources import SerpApi  # noqa: E402
from state import State  # noqa: E402


def proxy_pool(cfg: Config, notes: list[str]) -> ProxyPool:
    try:
        proxies = load_proxies(cfg.proxies, cfg.proxy_file, cfg.proxy_list_url)
    except Exception as e:
        proxies = []
        notes.append(f"could not load the proxy list ({e})")
    if cfg.free_proxies:
        try:
            proxies += free_proxies.load_or_refresh(cfg.data_dir / "proxies.txt")
        except Exception as e:
            notes.append(f"free proxy check failed ({e})")
    pool = ProxyPool(proxies, include_direct=cfg.proxy_direct, rest_seconds=cfg.proxy_rest_minutes * 60)
    print(f"connections: {len(proxies)} proxies" + (" + direct" if DIRECT in pool.entries else ""))
    return pool


def serpapi_client(cfg: Config, state: State, today: date) -> SerpApi | None:
    if not cfg.serpapi_key:
        return None
    try:
        left = SerpApi(cfg.serpapi_key, 0).searches_left()
    except Exception:
        return None
    return SerpApi(cfg.serpapi_key, max(0, min(cfg.serpapi_per_day - state.serpapi_used(today), left)))


def one_per_city(trips: list[Trip], n: int) -> list[Trip]:
    out, cities = [], set()
    for t in trips:
        if t.city not in cities and len(out) < n:
            out.append(t)
            cities.add(t.city)
    return out


def run(cfg: Config, force: bool, dry_run: bool, use_ai: bool, keep_state: bool = False) -> int:
    today = date.today()
    state = State(cfg.data_dir / "state.json")
    if not force and state.ran_on(today):
        print(f"skip: already ran on {today}")
        return 0
    if not dry_run and not (cfg.telegram_token and cfg.telegram_chat_id):
        print("error: TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are required (or use --dry-run)")
        return 1
    cfg.data_dir.mkdir(parents=True, exist_ok=True)
    started = time.time()
    notes: list[str] = []

    # 1. Search.
    pool = proxy_pool(cfg, notes)
    options, stats = collect_options(cfg, state, today, pool)
    notes += stats.errors
    if pool.blocks:
        print(f"connections put to rest: {len(pool.blocks)} of {len(pool)}")
    if stats.blocked:
        notes.append("Google Flights limited the requests: the search is not complete")
    trips = build_trips(options, state, today)
    print(f"search: {len(trips)} trip options on {len(options)} routes, {stats.google_requests} Google requests "
          f"({stats.google_failed} failed), seconds {stats.seconds}")
    if not trips:
        notes.append("the flight search found nothing")

    # 2. Shortlist: the best flights (price against the usual price, flight times), max 3 per city.
    options_list = shortlist(trips, cfg, state, today)

    # 3. The picks of the last days, checked against today's prices.
    earlier, gone = best.check(best.earlier(state, today, cfg.best_days, {t.key for t in options_list}),
                               options, stats.searched, stats.window, cfg, notes)

    # 4. AI: the place in that season (0-3 points) for today's options and the earlier picks not rated yet.
    to_rate = options_list + [t for t in earlier if t.place is None]
    for i, t in enumerate(to_rate, 1):
        t.id = i
    if use_ai and to_rate:
        try:
            started_ai = time.time()
            rated = rate_places(to_rate, cfg, today)
            print(f"ai: {rated} of {len(to_rate)} places rated ({time.time() - started_ai:.0f}s)")
        except Exception as e:
            notes.append(f"the AI step failed: the place counts {PLACE_DEFAULT:g} of {PLACE_MAX} points for "
                         f"each trip ({e})")
            traceback.print_exc()
    best.remember(state, [t for t in earlier if t.place is not None])

    # 5. Rank by score: today's picks (new trips only) and the best of the last days.
    new = sorted(options_list, key=lambda t: (-t.score, t.price))
    picks = one_per_city([t for t in new if t.score >= cfg.min_score], cfg.max_picks)
    best_trips = one_per_city(sorted(new + earlier, key=lambda t: (-t.score, t.price)), cfg.best_max)

    # 6. Stays for today's picks: a suggestion only, not part of the score.
    serp = serpapi_client(cfg, state, today)
    if picks:
        started_hotels = time.time()
        add_hotels(picks, cfg, serp, notes)
        print(f"stays: {sum(t.hotel is not None for t in picks)} of {len(picks)} found "
              f"({time.time() - started_hotels:.0f}s)")
    if serp:
        state.add_serpapi_use(today, serp.used)
    best.store(state, today, picks + [t for t in new if t.score >= cfg.min_score][: cfg.best_max])

    # 7. Pages (site/public), published to Wasmer Edge unless this is a dry run.
    report_url = best_url = ""
    try:
        archive = report.archive_days(today)
        path = report.write(today, report.build(today, picks, new, len(trips), len(options), notes, cfg, archive))
        best_path = report.write_best(report.build_best(today, best_trips, gone, notes, cfg, archive))
        print(f"report: {path}\nbest of {cfg.best_days} days: {best_path}")
        if not dry_run and cfg.publish_report:
            started_pub = time.time()
            site = publish()
            report_url, best_url = f"{site}/r/{today.isoformat()}/", f"{site}{report.BEST_PATH}"
            print(f"report published: {report_url} ({time.time() - started_pub:.0f}s)")
    except Exception as e:
        notes.append(f"report not published ({e})")
        traceback.print_exc()

    # 8. Send.
    stats_line = f"{len(trips):,} options on {len(options)} routes checked, the best {len(options_list)} rated"
    for text in build_message(today, picks, cfg.adults, stats_line, notes, report_url, best_url, cfg.best_days):
        if dry_run:
            print(text, end="\n\n")
        else:
            send_telegram(cfg.telegram_token, cfg.telegram_chat_id, text)

    for trip in picks:
        state.mark_sent(trip.city, trip.price, today)
    if force and state.ran_on(today):
        scheduled = True  # keep the record of today's scheduled run
    else:
        scheduled = not force
    state.finish_run(today, scheduled=scheduled, picks=len(picks), options=len(trips), notes=notes,
                     google_requests=stats.google_requests, seconds=round(time.time() - started))
    if not dry_run or keep_state:
        state.save()
    saved = "" if not dry_run or keep_state else " (dry run: state not saved)"
    print(f"done: {len(picks)} picks, {len(best_trips)} on the best-of page in {time.time() - started:.0f}s{saved}")
    return 0


def chat_id(cfg: Config) -> int:
    """Print the chat IDs of people who sent a message to the bot (setup helper)."""
    url = f"https://api.telegram.org/bot{cfg.telegram_token}/getUpdates"
    with urllib.request.urlopen(url, timeout=30) as resp:
        updates = json.load(resp).get("result", [])
    chats = {u["message"]["chat"]["id"]: u["message"]["chat"] for u in updates if "message" in u}
    if not chats:
        print("No messages yet. Send /start to the bot in Telegram, then run this again.")
    for cid, chat in chats.items():
        print(cid, chat.get("first_name") or chat.get("title") or "")
    return 0


def main(argv: list[str]) -> int:
    cfg = Config.from_env()
    cmd = argv[0] if argv else "run"
    if cmd == "run":
        return run(cfg, force="--force" in argv, dry_run="--dry-run" in argv, use_ai="--no-ai" not in argv,
                   keep_state="--keep-state" in argv)
    if cmd == "chat-id":
        return chat_id(cfg)
    if cmd == "proxies":
        free_proxies.refresh(cfg.data_dir / "proxies.txt")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
