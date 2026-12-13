# munich-travel-deals

A personal flight-deal finder. Every day at 09:00 it searches for European trips for 2 travellers from Munich (MUC) and
Memmingen (FMM). Each trip gets a score from 0 to 10, and the flight decides most of it (`src/scoring.py`):

| Part | Points | Rule |
|---|---|---|
| Price | 0–5 | discount against the usual price of the route: 10% below usual = 1 point, 50% or more = 5 |
| Flight times | 0–2 | per flight: outbound 08:00–14:59 = 1, before 06:30 = 0; return 12:00–20:59 = 1, before 09:00 = 0; not known = 0.5 |
| Place | 0–3 | the place on those dates (weather, daylight, what is open), rated by Claude, who does not see the prices |

The stay does not count: the daily picks get a stay suggestion only. The best trips go to Telegram, a daily
report and a "Best of the last 7 days" page. The pattern is a deterministic collector, then an AI
evaluation.

```
08:45  travel-deals-proxies.timer ─► test free public proxies ─► data/proxies.txt
09:00  travel-deals.timer (runs later if the computer was off or asleep), about 10 minutes:
  │
  ├─ 1. FLIGHTS (target: SEARCH_MINUTES = 8)
  │     ├─ Ryanair API ─────── FMM ⇄ all Ryanair routes, with flight times        (free, official)
  │     ├─ Travelpayouts ───── MUC/FMM, all airlines, cached 48 h            (free token, optional)
  │     └─ Google Flights ──── price calendars for the routes Ryanair does not cover   (free, no key)
  │          · 1/7 of all airport pairs are checked each day for new or ended nonstop routes
  │          · active routes × 4/5 nights; your IP (1 request / 2.5 s) + free proxies as extra
  │     → the cheapest fare per route, date and trip length (4/5 nights); prices are round trip for 2
  ├─ 2. FILTER  usual price per route = median of all dates, 30-day average
  │             → the 50 best flights by price + time points (max 3 per city, no city sent in 7 days)
  ├─ 3. CHECK   the picks of the last 7 days (data/state.json "picks"): today's price from today's
  │             search, "gone" if a complete search no longer finds them, else up to 20 price checks
  ├─ 4. AI      claude -p rates the place on those dates (0-3) for the 50 and for earlier picks
  │             without a rating (stored with the pick: each trip is rated once)
  ├─ 5. RANK    score = price + times + place → today's 6 picks (score 6+, MIN_SCORE) and the
  │             12 trips of the best-of page, one per city
  ├─ 6. STAYS   a suggestion for the 6 picks: Booking.com through a local Brave (CDP 127.0.0.1:9222),
  │             8.5+/10, private, 30+ reviews; the best rating for at most 1.5 × the cheapest such stay
  ├─ 7. PAGES   site/public/r/<date>/ and site/public/best/,
  │             deployed to Wasmer Edge, e.g. https://munich-travel-deals.wasmer.app (newest)
  │             · /best/ (best of the last 7 days) · /r/<date>/ (one page per day)
  └─ 8. SEND    Telegram with links to both pages. Prices and links come from the data, never from the AI.
               If the AI step fails, each place gets 1.5 points. If a source fails, the message says so.
```

Search area: 184 airports in 38 European countries (`src/destinations.py`), nonstop flights only.
Search window: departures from 45 to 180 days ahead (`LEAD_DAYS`, `HORIZON_DAYS`).
Trips: 4 or 5 nights, any weekday. The best-of page shows the flight price only (today's price for 2).

## Links

Every link opens the offer itself (`src/links.py`):

| Link | Opens |
|---|---|
| Ryanair fares | ryanair.com/ie/en flight selection for both dates and 2 adults |
| Other fares | Google Flights search (`tfs` protobuf URL): round trip, both dates, 2 adults, nonstop filter |
| Stay | the Booking.com page of that property with the check-in/check-out dates and 2 adults |
| Other stays | Booking.com search for the city and dates, rated 8+, cheapest first |

## Requirements

- Linux with systemd (for the daily timers). The scripts also run by hand.
- Python 3.11 or newer and [uv](https://docs.astral.sh/uv/) (one package: `websockets`).
- [Claude Code](https://docs.claude.com/en/docs/claude-code) (`claude` CLI), logged in, for the place
  rating. Without it, use `--no-ai`.
- A Telegram bot token from **@BotFather**.
- Optional: Brave and `xvfb-run` for the Booking.com stay step.
- Optional: the [Wasmer CLI](https://docs.wasmer.io), logged in, to publish the pages. To use your own
  account, edit `site/app.yaml`: set `owner` to your Wasmer user name, change `name`, and remove
  `app_id`. `PUBLISH_REPORT=0` keeps the pages local.

## Setup

1. Telegram: send `/newbot` to **@BotFather**, copy the token, send `/start` to the new bot.
2. `cp .env.example .env`, fill in `TELEGRAM_BOT_TOKEN`, then `.venv/bin/python src/main.py chat-id`
   and put the number in `TELEGRAM_CHAT_ID`.
3. Optional: free account at [travelpayouts.com](https://www.travelpayouts.com) → API token in
   `TRAVELPAYOUTS_TOKEN`.
4. Python environment: `uv venv .venv && uv pip install --python .venv/bin/python websockets`.
5. Test: `.venv/bin/python src/main.py run --force --dry-run` prints the message, sends and saves nothing.
6. Timers. The unit files expect the project in `~/projects/munich-travel-deals`. Edit the paths in
   `systemd/` if you use a different folder.

   ```bash
   mkdir -p ~/.config/systemd/user
   ln -sf ~/projects/munich-travel-deals/systemd/travel-deals*.{service,timer} ~/.config/systemd/user/
   systemctl --user daemon-reload
   systemctl --user enable --now travel-deals.timer travel-deals-proxies.timer
   ```

## Use

```bash
.venv/bin/python tools/seed_picks.py 2026-11-08 2026-11-14   # add the picks of older reports (once)
.venv/bin/python src/main.py run --force          # run and send now
.venv/bin/python src/main.py run --force --no-ai  # without the AI step
.venv/bin/python src/main.py proxies              # test the free proxies now
systemctl --user list-timers 'travel-deals*'
journalctl --user -u travel-deals.service -n 80
```

User timers run while you are logged in (`loginctl enable-linger $USER` to run them when you are not).
State (price history, routes, sent cities) is in `data/state.json`; the proxy list in `data/proxies.txt`.

## Proxies

Only the Google requests use proxies. Telegram, SerpApi, Ryanair and Travelpayouts always use your own
connection, and HTTPS certificates are checked, so a proxy cannot read or change the data.

- `FREE_PROXIES=1`: public lists (proxyscrape, TheSpeedX, monosans, proxifly, clarketm) are tested in
  two stages (HTTPS tunnel to Cloudflare, then one Google Flights request). Some public proxies are
  machines whose owners do not know that they are open.
- Your own proxies: `PROXIES`, `PROXY_FILE` or `PROXY_LIST_URL`. Formats: `http://user:pass@host:port`,
  `host:port:user:pass`, `host:port`. HTTP proxies only.
- A blocked request is sent once more after 5 seconds on the same connection. If it is blocked again,
  the connection rests: a proxy for `PROXY_REST_MINUTES` (30; use 0 for a rotating gateway), your own IP
  for 1 minute, twice as long after each further block (max 15 minutes), back to 1 minute after a good
  answer. A dead proxy rests for 10 minutes. The search waits for a resting connection while
  `SEARCH_MINUTES` has time left, then stops; the other sources still give a message.
- Your own IP uses one kept HTTPS connection for all Google requests (gzip, no cookies), as
  [FareBot](https://github.com/nikosklms/FareBot) does. Proxies use a new connection for each request.
- `tools/benchmark_google.py` measures how Google answers the calendar requests from your own IP
  (`calendar`) or the results page (`page`). Each request counts toward Google's limit for your IP.

## Notes

- The Google prices come from the internal endpoint of the Google Flights date picker (request format
  from the MIT-licensed [fast-flights](https://github.com/jumping2000/google-flights) project). It is not
  an official API, and Google limits it per IP.
- The Booking.com step uses Brave with the profile `~/.hermes/chrome-debug` and the CDP port 9222
  (`src/browser.py`). If Brave is not running, it is started on a virtual screen (`xvfb-run`). Change
  `PROFILE` in `src/browser.py` to use a different profile. Without Brave, the stay step uses SerpApi
  (`SERPAPI_KEY`) or is skipped.
- The report site is public (no index by search engines: `noindex`). It holds no personal data.
  `PUBLISH_REPORT=0` keeps it local. Reports older than 60 days are deleted.
- Prices are round trip for all travellers, without checked bags. Check the price before you book.

## License

MIT, see `LICENSE`.
