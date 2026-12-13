"""Telegram message text (HTML) and sending."""

import json
import urllib.error
import urllib.request
from datetime import date
from html import escape

from deals import Trip
from scoring import PLACE_MAX, PRICE_MAX, TIMES_MAX

TELEGRAM_LIMIT = 4000


def fmt_day(d: date) -> str:
    return d.strftime("%a %-d %b")


def eur(x: float) -> str:
    return f"€{x:,.0f}"


def points(t: Trip) -> str:
    place = "not rated" if t.place is None else f"{t.place:g}/{PLACE_MAX}"
    return (f"price {t.price_points:.1f}/{PRICE_MAX:g} · times {t.time_points:.1f}/{TIMES_MAX:g} · "
            f"place {place}")


def trip_block(n: int, t: Trip, adults: int) -> str:
    """One trip: the flights and the score first; the stay is a suggestion at the end."""
    out_time = f" {t.fare.out_time}" if t.fare.out_time else ""
    back_time = f" {t.fare.back_time}" if t.fare.back_time else ""
    airline = f" · {escape(t.fare.airline)}" if t.fare.airline else ""
    flights = f"✈️ <b>Flights {eur(t.price)}</b> for {adults}"
    if t.discount >= 0.1:
        flights += f" · −{t.discount * 100:.0f}% vs usual {eur(t.usual)}"
    if t.lowest_seen:
        flights += " 📉"
    if t.fare.source.startswith("Travelpayouts"):
        flights += " · cached price"
    lines = [
        f"<b>{n}. {escape(t.city)}, {escape(t.country)}</b> · {t.nights} nights · ⭐ {t.score:.1f}/10",
        f"📅 {fmt_day(t.out_date)}{out_time} → {fmt_day(t.in_date)}{back_time} · {t.origin} ⇄ {t.dest}{airline}"
        + (" (+ trip to Memmingen)" if t.origin == "FMM" else ""),
        flights,
        f"📊 {points(t)}",
    ]
    if t.why:
        lines.append(f"💬 {escape(t.why)}")
    links = [f'<a href="{escape(t.flight_link(adults))}">flights</a>']
    if t.hotel:
        h = t.hotel
        lines.append(f"🏨 Stay idea: {escape(h.name)} ({h.rating}, {h.reviews:,} reviews), {eur(h.total)} for "
                     f"{t.nights} nights")
        links.append(f'<a href="{escape(h.link)}">stay</a>')
    lines.append("🔗 " + " · ".join(links))
    return "\n".join(lines)


def build_message(today: date, picks: list[Trip], adults: int, stats: str, notes: list[str],
                  report_url: str = "", best_url: str = "", best_days: int = 7) -> list[str]:
    blocks = [f"<b>✈️ Travel deals · {fmt_day(today)}</b>"]
    if best_url:
        blocks[0] += f'\n🏆 <a href="{escape(best_url)}">Best of the last {best_days} days</a> (checked again today)'
    if report_url:
        blocks[0] += f'\n📄 <a href="{escape(report_url)}">Today\'s report with {stats.split(" options")[0]} options</a>'
    if picks:
        blocks += [trip_block(i, t, adults) for i, t in enumerate(picks, 1)]
    else:
        blocks.append("No good new trips today.")
    footer = f"<i>{stats}. Flight prices are round trip for {adults}, without checked bags."
    footer += (f" ⭐ = price against the usual price ({PRICE_MAX:g}) + flight times ({TIMES_MAX:g}) + place in"
               f" that season ({PLACE_MAX}); the stay does not count. 📉 = lowest flight price in 30 days.</i>")
    blocks.append(footer)
    if notes:
        blocks.append("⚠️ " + escape("; ".join(notes)))
    # Telegram allows 4096 characters per message: split between blocks.
    messages, current = [], ""
    for block in blocks:
        if current and len(current) + len(block) + 2 > TELEGRAM_LIMIT:
            messages.append(current)
            current = ""
        current = f"{current}\n\n{block}" if current else block
    messages.append(current)
    return messages


def send_telegram(token: str, chat_id: str, text: str) -> None:
    body = json.dumps({
        "chat_id": chat_id, "text": text, "parse_mode": "HTML",
        "link_preview_options": {"is_disabled": True},
    }).encode()
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage", data=body,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            json.load(resp)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Telegram: {json.load(e).get('description', e.code)}") from None
