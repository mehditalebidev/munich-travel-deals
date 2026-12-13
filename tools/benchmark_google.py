"""Measure how Google Flights answers the requests of the daily job, from your own IP (no proxies).

  .venv/bin/python tools/benchmark_google.py calendar [--client urllib|keepalive] [--max N] [--pause S]
                                           [--routes MUC-BCN,..] [--split N] [--retry S]
      The price calendar requests of the daily job (src/sources.py google_calendar), in the same order:
      active routes, 4 and 5 nights. keepalive = the job's client since 2026-11-14 (sources.post_google:
      one kept connection, gzip, no cookies, as FareBot); urllib = the client before (a new connection
      for each request).
  .venv/bin/python tools/benchmark_google.py page [--max N] [--pause S]
      The Google Flights results page (one route, one date pair), as FareBot reads it, with the
      "typical price" range that Google shows.

Each answer that is not a normal result is saved in data/benchmark/. The run continues after it, to see
if the next requests get normal results again (a block continues, a format problem does not).
It stops after 5 failures in a row or at HTTP 429.
"""

import gzip
import json
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import links  # noqa: E402
import sources  # noqa: E402
from config import Config  # noqa: E402
from state import State  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "data" / "benchmark"
NIGHTS = (4, 5)
_job_post = sources.post_google


def calendar(cfg: Config, client: str, max_requests: int, pause: float, only: str = "", split: int = 1,
             retry: float = 0) -> None:
    today = date.today()
    first, last = today + timedelta(days=cfg.lead_days), today + timedelta(days=cfg.horizon_days)
    routes = State(cfg.data_dir / "state.json").active_routes(today)
    if only:
        routes = [tuple(r.split("-")) for r in only.split(",")]
    # --split N: N shorter date windows for each route instead of one window of all days.
    step = (last - first).days // split + 1
    windows = [(first + timedelta(days=i * step), min(last, first + timedelta(days=(i + 1) * step - 1)))
               for i in range(split)]
    jobs = [(o, d, n, w) for o, d in routes for n in NIGHTS for w in windows][:max_requests]
    last_text = {"text": ""}

    def recording_post(url, data, headers, proxy=None, timeout=30):
        if client == "urllib":
            text = sources.http(url, data=data, headers=headers, retries=0, proxy=proxy, timeout=timeout)
        else:
            text = _job_post(url, data, headers, proxy, timeout)
        last_text["text"] = text
        return text

    sources.post_google = recording_post
    print(f"calendar, client {client}: {len(jobs)} requests, {pause} s pause, {first} to {last}, "
          f"{split} window(s)")
    run(jobs, pause, lambda o, d, n, w: _calendar_one(o, d, n, w[0], w[1], cfg, last_text), retry)


def _calendar_one(o, d, n, first, last, cfg, last_text) -> tuple[str, str, str]:
    last_text["text"] = ""
    try:
        prices = sources.google_calendar(o, d, first, last, n, cfg.adults, cfg.nonstop)
    except sources.Blocked as e:
        return "blocked", str(e)[:80], last_text["text"]
    except ValueError as e:
        return "unexpected", str(e), last_text["text"]
    except urllib.error.HTTPError as e:
        return ("429" if e.code == 429 else "error"), f"HTTP {e.code}", ""
    except Exception as e:
        return "error", f"{type(e).__name__} {e}"[:80], ""
    cheapest = f", cheapest {min(prices.values()):.0f}" if prices else ""
    return "ok", f"{len(prices)} days{cheapest}", ""


# --- Results page ---------------------------------------------------------------------------------
# The flight data is the JSON in the AF_initDataCallback of the "ds:1" script. Google's price insight
# ("prices are usually X to Y") is at data[5]: [.., [None, now], .., .., [None, low], [None, high]]
# (positions from the MIT-licensed FareBot project, providers/fast_flights.py).

DS1 = re.compile(r"AF_initDataCallback\(\{key: 'ds:1'.*?data:(.*?), sideChannel: \{\}\}\);</script>", re.S)
CAPTCHA = ("unusual traffic", "sorry/index", 'id="recaptcha"', "consent.google")


def _page_one(o, d, n, out_day, cfg) -> tuple[str, str, str]:
    url = links.google_flights(o, d, out_day, out_day + timedelta(days=n), cfg.adults, cfg.nonstop)
    # No cookie handler: a stored consent cookie makes Google show its consent page instead of results.
    req = urllib.request.Request(url, headers={"User-Agent": sources.UA, "Accept-Language": "en-US,en;q=0.9",
                                               "Accept-Encoding": "gzip"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = resp.read()
            if resp.headers.get("Content-Encoding") == "gzip":
                body = gzip.decompress(body)
            text = body.decode()
    except urllib.error.HTTPError as e:
        return ("429" if e.code == 429 else "error"), f"HTTP {e.code}", ""
    except Exception as e:
        return "error", f"{type(e).__name__} {e}"[:80], ""
    if any(mark in text for mark in CAPTCHA):
        return "blocked", "captcha or consent page", text
    m = DS1.search(text)
    if not m:
        return "unexpected", f"no ds:1 data ({len(text) // 1000} kB)", text
    try:
        data = json.loads(m.group(1))
        insight = data[5]
        now, low, high = insight[1][1], insight[4][1], insight[5][1]
        return "ok", f"now {now}, usually {low} to {high} ({len(text) // 1000} kB)", ""
    except (json.JSONDecodeError, IndexError, TypeError):
        return "ok", f"flight data, no price insight ({len(text) // 1000} kB)", ""


def page(cfg: Config, max_requests: int, pause: float) -> None:
    today = date.today()
    out_day = today + timedelta(days=cfg.lead_days + 14)
    routes = State(cfg.data_dir / "state.json").active_routes(today)
    jobs = [(o, d, NIGHTS[0], None) for o, d in routes][:max_requests]
    print(f"results page: {len(jobs)} requests, {pause} s pause, departure {out_day}")
    run(jobs, pause, lambda o, d, n, _: _page_one(o, d, n, out_day, cfg))


# --- Common loop ----------------------------------------------------------------------------------

def run(jobs, pause: float, one, retry: float = 0) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    counts: dict[str, int] = {}
    in_a_row = 0
    started = time.time()
    for i, (o, d, n, window) in enumerate(jobs, 1):
        t0 = time.time()
        status, info, raw = one(o, d, n, window)
        if retry and status != "ok":
            # --retry S: send the same request once more after S seconds.
            time.sleep(retry)
            status2, info2, raw2 = one(o, d, n, window)
            counts["retry-" + status2] = counts.get("retry-" + status2, 0) + 1
            info = f"{info[:40]} | retry: {status2} {info2[:40]}"
            if status2 == "ok":
                status, raw = "ok-retry", ""
        if window:
            info = f"[{window[0]} to {window[1]}] {info}"
        seconds = time.time() - t0
        counts[status] = counts.get(status, 0) + 1
        saved = ""
        if raw:
            path = OUT / f"{date.today()}-{i:03d}-{o}-{d}-{n}-{status}.txt"
            path.write_text(raw)
            saved = f"  -> {path.name}"
        print(f"{i:>3} {time.time() - started:6.1f}s {o}-{d} {n}n {status:10} {seconds:4.1f}s {info}{saved}",
              flush=True)
        in_a_row = 0 if status in ("ok", "ok-retry") else in_a_row + 1
        if status == "429" or in_a_row >= 5:
            print("stop: Google limits the requests")
            break
        time.sleep(pause)
    minutes = (time.time() - started) / 60
    print(f"result: {counts} in {minutes:.1f} min")


def main(argv: list[str]) -> int:
    cfg = Config.from_env()
    args = dict(zip(argv[1::2], argv[2::2]))
    max_requests, pause = int(args.get("--max", 40)), float(args.get("--pause", 2.5))
    if argv and argv[0] == "calendar":
        calendar(cfg, args.get("--client", "keepalive"), max_requests, pause, args.get("--routes", ""),
                 int(args.get("--split", 1)), float(args.get("--retry", 0)))
    elif argv and argv[0] == "page":
        page(cfg, max_requests, pause)
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
