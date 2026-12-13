"""Daily HTML report in the style of the October Escape page (~/projects/october-getaway).

site/public/r/<date>/index.html is the report of one day; site/public/index.html is the newest report.
"""

from datetime import date, datetime, timedelta
from html import escape
from pathlib import Path

import links
from config import ROOT, Config
from deals import Trip

SITE = ROOT / "site" / "public"
KEEP_DAYS = 60


def _day(d: date) -> str:
    return d.strftime("%a %-d %b")


def _eur(x: float) -> str:
    return f"€{x:,.0f}"


def _kind(t: Trip) -> str:
    return f"{t.nights} nights"


def _btn(href: str, label: str, primary: bool = False, small: bool = False) -> str:
    cls = "btn" + (" primary" if primary else "") + (" small" if small else "")
    return f'<a class="{cls}" href="{escape(href)}" target="_blank" rel="noopener">{label}</a>'


def _stay_search(t: Trip, cfg: Config) -> str:
    return links.booking_search(f"{t.city}, {t.country}", t.out_date, t.in_date, cfg.adults, cfg.min_hotel_score)


def _card(n: int, t: Trip, why: str, estimate: float | None, cfg: Config) -> str:
    flight_note = f"round trip for 2 · usual {_eur(t.usual)}"
    if t.origin == "FMM":
        flight_note += " · plus the trip to Memmingen"
    tags = [(_kind(t), "")]
    if t.discount > 0:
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
    if t.hotel:
        h = t.hotel
        score = h.rating.split("/")[0]
        stay = (f'<div class="hotel"><div class="score">{escape(score)}</div><div><div class="h-name">'
                f'{escape(h.name)}</div><div class="h-note">{escape(h.rating)} · {h.reviews:,} reviews · '
                f'{escape(h.source)}</div></div><div class="h-price">{_eur(h.total)}<small>{t.nights} nights'
                f'</small></div></div>')
        stay_fact = f"from {_eur(h.total)}"
    else:
        stay = ('<div class="hotel"><div class="score na">n/a</div><div><div class="h-name">Not checked</div>'
                '<div class="h-note">Use the search below: stays rated 8+, cheapest first</div></div>'
                '<div class="h-price"></div></div>')
        stay_fact = "—"
    buttons = [_btn(t.flight_link(cfg.adults), "See these flights", primary=True)]
    if t.hotel:
        buttons.append(_btn(t.hotel.link, "See this stay"))
    buttons.append(_btn(_stay_search(t, cfg), "Other stays rated 8+"))
    why_html = f'<div class="why"><b>Why this one</b>{escape(why)}</div>' if why else ""
    return f'''
    <article class="option" id="t{n}">
      <div class="o-head">
        <span class="n">{n}</span>
        <div class="o-title"><h2>{escape(t.city)} <span>{escape(t.country)}</span></h2>
          <p class="o-via">{t.origin} ⇄ {t.dest} nonstop{airline} · {_day(t.out_date)} → {_day(t.in_date)}, {t.nights} nights</p></div>
        <div class="o-total"><b>{_eur(t.price)}</b><span>{flight_note}</span></div>
      </div>
      <ul class="tags">{tag_html}</ul>
      <dl class="facts">
        <div><dt>Flights, 2 people</dt><dd>{_eur(t.price)}</dd></div>
        <div><dt>Usual flights</dt><dd>{_eur(t.usual)}</dd></div>
        <div><dt>You save</dt><dd>{_eur(t.usual - t.price)} (−{t.discount * 100:.0f}%)</dd></div>
        <div><dt>Stay (info)</dt><dd>{stay_fact}</dd></div>
      </dl>
      <div class="cols">
        <section class="sec"><h3>Flights</h3>
          <div class="leg"><span class="leg-dir">Out</span><span class="leg-times">{out_time}{_day(t.out_date)}<small>{t.origin} → {t.dest}</small></span><span></span></div>
          <div class="leg"><span class="leg-dir">Back</span><span class="leg-times">{back_time}{_day(t.in_date)}<small>{t.dest} → {t.origin}</small></span><span class="leg-price">{_eur(t.price)}</span></div>
          <p class="note">Round trip for 2, without checked bags. Source: {escape(t.fare.source)}.</p>
        </section>
        <section class="sec"><h3>Stay (for information)</h3>{stay}</section>
      </div>
      {why_html}
      <div class="links">{"".join(buttons)}</div>
    </article>'''


def _more_row(t: Trip, cfg: Config) -> str:
    return f'''<li>
        <div class="m-place"><b>{escape(t.city)}</b> <span>{escape(t.country)} · {t.origin} ⇄ {t.dest} · {_kind(t).lower()}</span></div>
        <div class="m-dates">{_day(t.out_date)} → {_day(t.in_date)} · {t.nights} nights{' · ' + escape(t.fare.out_time) + ' / ' + escape(t.fare.back_time) if t.fare.out_time else ''}</div>
        <div class="m-price">{_eur(t.price)}<small>−{t.discount * 100:.0f}%</small></div>
        <div class="m-links">{_btn(t.flight_link(cfg.adults), "Flights", small=True)}{_btn(_stay_search(t, cfg), "Stays", small=True)}</div>
      </li>'''


def build(today: date, summary: str, picks: list[tuple[Trip, str, float | None]], options: list[Trip],
          n_trips: int, n_routes: int, notes: list[str], cfg: Config, archive: list[str]) -> str:
    picked = {t.id for t, _, _ in picks}
    more = [t for t in options if t.id not in picked]
    overview = "".join(
        f'<li><a href="#t{i}"><span class="n">{i}</span><span class="ov-place"><b>{escape(t.city)}</b> '
        f'<span>{escape(t.country)}</span></span><span class="ov-dates">{_day(t.out_date)} → {_day(t.in_date)}'
        f'</span><span class="ov-price">{_eur(t.price)} <small>−{t.discount * 100:.0f}%</small></span></a></li>'
        for i, (t, _, est) in enumerate(picks, 1))
    cards = "".join(_card(i, t, why, est, cfg) for i, (t, why, est) in enumerate(picks, 1))
    months = round(cfg.horizon_days / 30)
    warn = f'<div class="warn-box">⚠️ {escape("; ".join(notes))}</div>' if notes else ""
    summary_html = f'<div class="ai-summary"><b>Today in short:</b> {escape(summary)}</div>' if summary else ""
    archive_html = "".join(
        f'<li><a href="/r/{d}/"{" class=current" if d == today.isoformat() else ""}>'
        f'{datetime.strptime(d, "%Y-%m-%d").strftime("%a %-d %b")}</a></li>' for d in archive)
    no_picks = '<p class="lede">No great deals today.</p>' if not picks else ""
    return f'''<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
  <title>Travel deals · {_day(today)}</title>
  <meta name="description" content="Daily cheap nonstop trips for 2 from Munich and Memmingen, with stays rated 8+.">
  <meta name="robots" content="noindex">
  <meta name="theme-color" content="#f6efe2">
  <link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' rx='8' fill='%23d4572f'/%3E%3Cpath d='M6 17 26 8l-6 17-4-7z' fill='%23fff6e8'/%3E%3C/svg%3E">
  <link rel="stylesheet" href="/style.css">
</head>
<body>
  <main class="page">
    <header class="intro">
      <div class="micro">Daily travel deals · {today.strftime("%A %-d %B %Y")}</div>
      <h1>Getaways from Munich</h1>
      <p class="lede">The best of <b>{n_trips:,} round trips</b> on {n_routes} nonstop routes from Munich &amp; Memmingen,
        leaving {cfg.lead_days} days to {months} months from today: <b>4–5 night trips for 2 people</b>.
        The flight is what counts: a deal is a round trip that costs much less than the usual price of its route.
        Prices are for 2 people together; stays (rated 8+) are shown for information.</p>
      <p class="checked"><span class="dot" aria-hidden="true"></span>Prices checked {datetime.now().strftime("%-d %b %Y, %H:%M")} · they change daily</p>
      {summary_html}
      {warn}
    </header>
    {no_picks}
    <nav class="overview" aria-label="Today's picks"><ol>{overview}</ol></nav>
    {cards}
    <section class="block">
      <h2>More good deals today</h2>
      <p class="group-sub">Flight prices for 2, biggest discount first. "Stays" opens Booking.com for those dates, rated 8+, cheapest first.</p>
      <ul class="more">{"".join(_more_row(t, cfg) for t in more)}</ul>
    </section>
    <section class="block">
      <h2>Earlier reports</h2>
      <ul class="archive">{archive_html}</ul>
    </section>
    <footer class="sources">
      Sources: Ryanair fare API, Google Flights price calendars{", Travelpayouts (cached)" if cfg.travelpayouts_token else ""}, Booking.com
      (2 adults, 1 room, rated 8+). Picks and reasons by Claude. The usual price of a route is the median of all its
      dates in the search window, averaged over the last 30 days. Flight prices are without checked bags.
    </footer>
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


def archive_days(today: date) -> list[str]:
    days = {p.name for p in (SITE / "r").glob("*") if p.is_dir()} if (SITE / "r").is_dir() else set()
    return sorted(days | {today.isoformat()}, reverse=True)[:30]
