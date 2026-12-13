# munich-travel-deals

Every day at 09:00 this computer searches for cheap European trips for 2 travellers from Munich
(MUC) and Memmingen (FMM). Claude evaluates the options and sends the best ones to Telegram.
Same pattern as the Hermes Kleinanzeigen jobs: a deterministic collector, then an AI evaluation.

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
  │             → 50 biggest discounts (max 3 per city, no city sent in the last 7 days)
  ├─ 3. AI      claude -p ranks the flight deals: discount, price for the distance, FMM transfer,
  │             flight times, season → up to 6 picks
  ├─ 4. STAYS   for the picks only, as information: Booking.com through the Hermes Brave
  │             (CDP 127.0.0.1:9222), 8.0+/10, private rooms and apartments, 30+ reviews
  ├─ 5. REPORT  site/public/r/<date>/ (style of ~/projects/october-getaway), deployed to Wasmer Edge:
  │             https://munich-travel-deals.wasmer.app (newest) · /r/<date>/ (one page per day)
  └─ 6. SEND    Telegram with a link to the report. Prices and links come from the data, never from the AI.
               If the AI step fails, the top discounts are sent. If a source fails, the message says so.
```

Search area: 184 airports in 38 European countries (`src/destinations.py`), nonstop flights only.
Search window: departures from 45 to 180 days ahead (`LEAD_DAYS`, `HORIZON_DAYS`).
Trips: 4 or 5 nights, any weekday. The flight deal decides; stays are checked for the picks, as information.

## Links

Every link opens the offer itself (`src/links.py`):

| Link | Opens |
|---|---|
| Ryanair fares | ryanair.com/ie/en flight selection for both dates and 2 adults |
| Other fares | Google Flights search (`tfs` protobuf URL): round trip, both dates, 2 adults, nonstop filter |
| Stay | the Booking.com page of that property with the check-in/check-out dates and 2 adults |
| Other stays | Booking.com search for the city and dates, rated 8+, cheapest first |

## Setup

1. Telegram: send `/newbot` to **@BotFather**, copy the token, send `/start` to the new bot.
2. `cp .env.example .env`, fill in `TELEGRAM_BOT_TOKEN`, then `.venv/bin/python src/main.py chat-id`
   and put the number in `TELEGRAM_CHAT_ID`.
3. Optional: free account at [travelpayouts.com](https://www.travelpayouts.com) → API token in
   `TRAVELPAYOUTS_TOKEN`.
4. Python environment: `uv venv .venv && uv pip install --python .venv/bin/python websockets`.
5. Test: `.venv/bin/python src/main.py run --force --dry-run` prints the message, sends and saves nothing.
6. Timers:

   ```bash
   mkdir -p ~/.config/systemd/user
   ln -sf ~/projects/munich-travel-deals/systemd/travel-deals*.{service,timer} ~/.config/systemd/user/
   systemctl --user daemon-reload
   systemctl --user enable --now travel-deals.timer travel-deals-proxies.timer
   ```

## Use

```bash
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
- The Booking.com step uses the same Brave, profile and CDP port as `~/.hermes/scripts/kz_*_collect.py`.
  If Brave is not running, it is started on a virtual screen (xvfb), like the Hermes collectors do.
- The report site is public (no index by search engines: `noindex`). It holds no personal data.
  `PUBLISH_REPORT=0` keeps it local. Reports older than 60 days are deleted.
- Prices are round trip for all travellers, without checked bags. Check the price before you book.
