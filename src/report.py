"""HTML pages in the style of the October Escape page (~/projects/october-getaway).

site/public/r/<date>/index.html is the report of one day; site/public/index.html is the newest report.
site/public/best/index.html is the "Best of the last 7 days" page (best.py), new on each run.
"""

from datetime import date, datetime, timedelta
from html import escape
from pathlib import Path

import links
from config import ROOT, Config
from deals import Trip
from scoring import FULL_DISCOUNT, PLACE_MAX, PRICE_MAX, TIMES_MAX

SITE = ROOT / "site" / "public"
KEEP_DAYS = 60
BEST_PATH = "/best/"

STATUS = {  # older picks: today's flight price compared with the price on the day they were found
    "same": ("Same price today", "green"),
    "lower": ("Cheaper today", "green"),
    "higher": ("More expensive today", "warn"),
    "unchecked": ("Not checked today", "warn"),
}


def _day(d: date) -> str:
    return d.strftime("%a %-d %b")


def _eur(x: float) -> str:
    return f"€{x:,.0f}"


def _btn(href: str, label: str, primary: bool = False, small: bool = False) -> str:
    cls = "btn" + (" primary" if primary else "") + (" small" if small else "")
    return f'<a class="{cls}" href="{escape(href)}" target="_blank" rel="noopener">{label}</a>'


def _stay_search(t: Trip, cfg: Config) -> str:
    return links.booking_search(f"{t.city}, {t.country}", t.out_date, t.in_date, cfg.adults, cfg.min_hotel_score)


def _pts(x: float) -> str:
    return f"{round(x, 1):g}"


def _found_note(t: Trip, stays: bool) -> str:
    """Older picks: when the trip was found and how today's flight price compares."""
    if not t.found or not t.status:
        return ""
    text, cls = STATUS.get(t.status, ("", ""))
    was = t.found_price or t.price
    if t.status == "unchecked":
        detail = f"Found {_day(t.found)} at {_eur(was)}. The price could not be checked today."
    elif t.status == "same":
        detail = f"Found {_day(t.found)} at {_eur(was)}, still {_eur(t.price)} today."
    else:
        detail = f"Found {_day(t.found)} at {_eur(was)}, {_eur(t.price)} today ({t.price / was - 1:+.0%})."
    if stays and t.hotel:
        detail += f" The stay price is from {_day(t.found)}."
    return f'<p class="status {cls}"><b>{escape(text)}</b> {escape(detail)}</p>'


def _card(n: int, t: Trip, cfg: Config, stays: bool = True) -> str:
    """One trip. The flights decide the score; with `stays`, the stay suggestion follows the flights."""
    flight_note = f"flights for {cfg.adults}, round trip"
    if t.origin == "FMM":
        flight_note += " · plus the trip to Memmingen"
    tags = [(f"Score {_pts(t.score)}/10", "green" if t.score >= 8 else ""), (f"{t.nights} nights", "")]
    if t.discount >= 0.1:
        tags.append((f"−{t.discount * 100:.0f}% vs usual", "hot"))
    if t.lowest_seen:
        tags.append(("Lowest price in 30 days", "green"))
    if t.fare.source.startswith("Travelpayouts"):
        tags.append(("Cached price, check it", "warn"))
    tags.append(("Nonstop", ""))
    tag_html = "".join(f'<li class="tag {c}">{escape(x)}</li>' for x, c in tags)
    airline = f" · {escape(t.fare.airline)}" if t.fare.airline else ""
    out_time = f"<b>{escape(t.fare.out_time)}</b> " if t.fare.out_time else ""
    back_time = f"<b>{escape(t.fare.back_time)}</b> " if t.fare.back_time else ""
    place = "not rated" if t.place is None else f"{t.place:g} of {PLACE_MAX}"
    times = "" if t.fare.out_time and t.fare.back_time else " (times not known)"
    flights = f'''<section class="sec"><h3>Flights</h3>
          <div class="leg"><span class="leg-dir">Out</span><span class="leg-times">{out_time}{_day(t.out_date)}<small>{t.origin} → {t.dest}</small></span><span></span></div>
          <div class="leg"><span class="leg-dir">Back</span><span class="leg-times">{back_time}{_day(t.in_date)}<small>{t.dest} → {t.origin}</small></span><span class="leg-price">{_eur(t.price)}</span></div>
          <p class="note">Round trip for {cfg.adults}, without checked bags. Source: {escape(t.fare.source)}.</p>
        </section>'''
    buttons = [_btn(t.flight_link(cfg.adults), "See these flights", primary=True)]
    if stays:
        if t.hotel:
            h = t.hotel
            stay = (f'<div class="hotel"><div class="score">{escape(h.rating.split("/")[0])}</div><div><div class="h-name">'
                    f'{escape(h.name)}</div><div class="h-note">{escape(h.rating)} · {h.reviews:,} reviews · '
                    f'{escape(h.source)}</div></div><div class="h-price">{_eur(h.total)}<small>{t.nights} nights'
                    f'</small></div></div>')
            buttons.append(_btn(h.link, "See this stay"))
        else:
            stay = ('<div class="hotel"><div class="score na">n/a</div><div><div class="h-name">No stay found</div>'
                    f'<div class="h-note">Use the search below: stays rated {int(cfg.min_hotel_score)}+</div></div>'
                    '<div class="h-price"></div></div>')
        body = (f'<div class="cols">{flights}<section class="sec"><h3>Stay idea</h3>{stay}'
                f'<p class="note">A suggestion only: the stay does not count in the score.</p></section></div>')
        buttons.append(_btn(_stay_search(t, cfg), f"Other stays rated {int(cfg.min_hotel_score)}+"))
    else:
        body = flights
        buttons.append(_btn(_stay_search(t, cfg), "Stays for these dates"))
    why_html = f'<div class="why"><b>Why this one</b>{escape(t.why)}</div>' if t.why else ""
    return f'''
    <article class="option" id="t{n}">
      <div class="o-head">
        <span class="n">{n}</span>
        <div class="o-title"><h2>{escape(t.city)} <span>{escape(t.country)}</span></h2>
          <p class="o-via">{t.origin} ⇄ {t.dest} nonstop{airline} · {_day(t.out_date)} → {_day(t.in_date)}, {t.nights} nights</p></div>
        <div class="o-total"><b>{_eur(t.price)}</b><span>{flight_note}</span></div>
      </div>
      <ul class="tags">{tag_html}</ul>
      {_found_note(t, stays)}
      <dl class="facts">
        <div><dt>Usual flights</dt><dd>{_eur(t.usual)}{f" (−{t.discount * 100:.0f}%)" if t.discount > 0 else ""}</dd></div>
        <div><dt>Price vs usual</dt><dd>{_pts(t.price_points)} of {PRICE_MAX:g}</dd></div>
        <div><dt>Flight times</dt><dd>{_pts(t.time_points)} of {TIMES_MAX:g}{times}</dd></div>
        <div><dt>Place in season</dt><dd>{place}</dd></div>
      </dl>
      {body}
      {why_html}
      <div class="links">{"".join(buttons)}</div>
    </article>'''


def _more_row(t: Trip, cfg: Config) -> str:
    return f'''<li>
        <div class="m-place"><b>{escape(t.city)}</b> <span>{escape(t.country)} · {t.origin} ⇄ {t.dest} · {t.nights} nights</span></div>
        <div class="m-dates">{_day(t.out_date)} → {_day(t.in_date)}{' · ' + escape(t.fare.out_time) + ' / ' + escape(t.fare.back_time) if t.fare.out_time else ''}</div>
        <div class="m-price">{_eur(t.price)}<small>{_pts(t.score)}/10 · {f"−{t.discount * 100:.0f}%" if t.discount > 0 else "usual price"}</small></div>
        <div class="m-links">{_btn(t.flight_link(cfg.adults), "Flights", small=True)}{_btn(_stay_search(t, cfg), "Stays", small=True)}</div>
      </li>'''


def _overview(trips: list[Trip]) -> str:
    rows = []
    for i, t in enumerate(trips, 1):
        score = f" <small>{_pts(t.score)}/10</small>"
        rows.append(
            f'<li><a href="#t{i}"><span class="n">{i}</span><span class="ov-place"><b>{escape(t.city)}</b> '
            f'<span>{escape(t.country)}</span></span><span class="ov-dates">{_day(t.out_date)} → {_day(t.in_date)}'
            f'</span><span class="ov-price">{_eur(t.price)}{score}</span></a></li>')
    return f'<nav class="overview" aria-label="Trips"><ol>{"".join(rows)}</ol></nav>' if rows else ""


def _head(title: str, description: str) -> str:
    return f'''<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
  <title>{escape(title)}</title>
  <meta name="description" content="{escape(description)}">
  <meta name="robots" content="noindex">
  <meta name="theme-color" content="#f6efe2">
  <link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' rx='8' fill='%23d4572f'/%3E%3Cpath d='M6 17 26 8l-6 17-4-7z' fill='%23fff6e8'/%3E%3C/svg%3E">
  <link rel="stylesheet" href="/style.css">
</head>'''


def _archive(today: date, archive: list[str], current: str = "") -> str:
    days = "".join(
        f'<li><a href="/r/{d}/"{" class=current" if d == current else ""}>'
        f'{datetime.strptime(d, "%Y-%m-%d").strftime("%a %-d %b")}</a></li>' for d in archive)
    return f'<section class="block"><h2>Daily reports</h2><ul class="archive">{days}</ul></section>'


def _score_rule(cfg: Config) -> str:
    return (f"The score (0–10) is mostly the flight: up to <b>{PRICE_MAX:g} points for the price</b> against the usual "
            f"price of that route ({FULL_DISCOUNT:.0%} below usual or more: all {PRICE_MAX:g}; 10% below usual: 1), "
            f"up to <b>{TIMES_MAX:g} for the flight times</b> (no flight before 06:30, no return before 09:00), and up "
            f"to <b>{PLACE_MAX} for the place in that season</b>, rated by Claude. The stay does not count.")


def _footer(cfg: Config) -> str:
    return f'''<footer class="sources">
      Sources: Ryanair fare API, Google Flights price calendars{", Travelpayouts (cached)" if cfg.travelpayouts_token else ""}, Booking.com
      for the stay ideas in the daily report ({cfg.adults} adults, 1 room, private, rated {cfg.min_hotel_score:g}+ with
      {cfg.min_hotel_reviews}+ reviews). The price and flight-time points are calculated (src/scoring.py); the place points
      and the reasons are by Claude. The usual price of a route is the median of all its dates in the search window,
      averaged over the last 30 days. Flight prices are without checked bags.
    </footer>'''


def build(today: date, picks: list[Trip], options: list[Trip], n_trips: int, n_routes: int, notes: list[str],
          cfg: Config, archive: list[str]) -> str:
    picked = {t.key for t in picks}
    more = [t for t in options if t.key not in picked]
    cards = "".join(_card(i, t, cfg) for i, t in enumerate(picks, 1))
    months = round(cfg.horizon_days / 30)
    warn = f'<div class="warn-box">⚠️ {escape("; ".join(notes))}</div>' if notes else ""
    no_picks = '<p class="lede">No good trips today.</p>' if not picks else ""
    return f'''{_head(f"Travel deals · {_day(today)}", "Daily 4-5 night trips for 2 from Munich and Memmingen: flights below the usual price, good flight times, good places.")}
<body>
  <main class="page">
    <header class="intro">
      <div class="micro">Daily travel deals · {today.strftime("%A %-d %B %Y")}</div>
      <h1>Getaways from Munich</h1>
      <p class="lede">Today's best flights of <b>{n_trips:,} round trips</b> on {n_routes} nonstop routes from Munich &amp; Memmingen,
        leaving {cfg.lead_days} days to {months} months from today: <b>4–5 nights for {cfg.adults} people</b>.
        {_score_rule(cfg)} A pick needs {cfg.min_score:g} or more.</p>
      <p class="checked"><span class="dot" aria-hidden="true"></span>Prices checked {datetime.now().strftime("%-d %b %Y, %H:%M")} · they change daily</p>
      <p class="best-link"><a href="{BEST_PATH}">Best of the last {cfg.best_days} days →</a> the top trips of the week, checked again today</p>
      {warn}
    </header>
    {no_picks}
    {_overview(picks)}
    {cards}
    <section class="block">
      <h2>More flights today</h2>
      <p class="group-sub">Other flights rated today, for {cfg.adults}, best score first. "Stays" opens Booking.com for those dates.</p>
      <ul class="more">{"".join(_more_row(t, cfg) for t in more)}</ul>
    </section>
    {_archive(today, archive, today.isoformat())}
    {_footer(cfg)}
  </main>
</body>
</html>
'''


def build_best(today: date, best: list[Trip], gone: list[Trip], notes: list[str], cfg: Config,
               archive: list[str]) -> str:
    cards = "".join(_card(i, t, cfg, stays=False) for i, t in enumerate(best, 1))
    warn = f'<div class="warn-box">⚠️ {escape("; ".join(notes))}</div>' if notes else ""
    gone_html = ""
    if gone:
        rows = "".join(
            f'<li><div class="m-place"><b>{escape(t.city)}</b> <span>{escape(t.country)} · {t.origin} ⇄ {t.dest}</span></div>'
            f'<div class="m-dates">{_day(t.out_date)} → {_day(t.in_date)} · found {_day(t.found or today)}</div>'
            f'<div class="m-price">{_eur(t.found_price or t.price)}<small>no longer found</small></div>'
            f'<div class="m-links"></div></li>' for t in gone)
        gone_html = (f'<section class="block"><h2>No longer available</h2><p class="group-sub">Earlier picks that '
                     f'today\'s search did not find again for the same dates: sold out, or the flight no longer '
                     f'goes on that day.</p><ul class="more">{rows}</ul></section>')
    no_best = '<p class="lede">No trips yet.</p>' if not best else ""
    first = today - timedelta(days=cfg.best_days - 1)
    return f'''{_head(f"Best of the last {cfg.best_days} days · {_day(today)}", "The best trips for 2 from Munich of the last 7 days, checked again today.")}
<body>
  <main class="page">
    <header class="intro">
      <div class="micro">Best of the last {cfg.best_days} days · {_day(first)} – {_day(today)}</div>
      <h1>This week's best trips</h1>
      <p class="lede">The best flights found from {_day(first)} to today, scored again with today's price.
        {_score_rule(cfg)} The price shown is the round trip for {cfg.adults}, checked again today. Trips that are gone are
        at the end of the page.</p>
      <p class="checked"><span class="dot" aria-hidden="true"></span>Checked {datetime.now().strftime("%-d %b %Y, %H:%M")} · the page is new every day</p>
      <p class="best-link"><a href="/r/{today.isoformat()}/">Today's report →</a> all of today's picks and more flights</p>
      {warn}
    </header>
    {no_best}
    {_overview(best)}
    {cards}
    {gone_html}
    {_archive(today, archive)}
    {_footer(cfg)}
  </main>
</body>
</html>
'''


def write(today: date, html: str) -> Path:
    """Save the day's report, make it the home page, and remove reports older than KEEP_DAYS."""
    day_dir = SITE / "r" / today.isoformat()
    day_dir.mkdir(parents=True, exist_ok=True)
    (day_dir / "index.html").write_text(html)
    (SITE / "index.html").write_text(html)
    cutoff = (today - timedelta(days=KEEP_DAYS)).isoformat()
    for old in (SITE / "r").iterdir():
        if old.is_dir() and old.name < cutoff:
            for f in old.iterdir():
                f.unlink()
            old.rmdir()
    return day_dir / "index.html"


def write_best(html: str) -> Path:
    path = SITE / "best" / "index.html"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html)
    return path


def archive_days(today: date) -> list[str]:
    days = {p.name for p in (SITE / "r").glob("*") if p.is_dir()} if (SITE / "r").is_dir() else set()
    return sorted(days | {today.isoformat()}, reverse=True)[:30]
