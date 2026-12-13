"""Telegram message text (HTML) and sending."""

import json
import urllib.error
import urllib.request
from datetime import date
from html import escape

from deals import Trip

TELEGRAM_LIMIT = 4000


def fmt_day(d: date) -> str:
    return d.strftime("%a %-d %b")


def eur(x: float) -> str:
    return f"€{x:,.0f}"


def trip_block(n: int, t: Trip, adults: int, why: str = "", hotel_estimate: float | None = None) -> str:
    """One trip: the flight deal first, the stay only as information."""
    out_time = f" {t.fare.out_time}" if t.fare.out_time else ""
    back_time = f" {t.fare.back_time}" if t.fare.back_time else ""
    airline = f" · {escape(t.fare.airline)}" if t.fare.airline else ""
    deal = f"✈️ <b>{eur(t.price)}</b> round trip for {adults} · usual {eur(t.usual)} · <b>−{t.discount * 100:.0f}%</b>"
    if t.lowest_seen:
        deal += " 📉"
    if t.fare.source.startswith("Travelpayouts"):
        deal += " · cached price"
    lines = [
        f"<b>{n}. {escape(t.city)}, {escape(t.country)}</b> · {t.nights} nights",
        deal,
        f"📅 {fmt_day(t.out_date)}{out_time} → {fmt_day(t.in_date)}{back_time} · {t.origin} ⇄ {t.dest}{airline}"
        + (" (+ trip to Memmingen)" if t.origin == "FMM" else ""),
    ]
    links = [f'<a href="{escape(t.flight_link(adults))}">book these flights</a>']
    if t.hotel:
        h = t.hotel
        lines.append(f"🏨 Stay from {eur(h.total)} for {t.nights} nights ({escape(h.name)}, {h.rating})")
        links.append(f'<a href="{escape(h.link)}">stay</a>')
    lines.append("🔗 " + " · ".join(links))
    if why:
        lines.append(f"💬 {escape(why)}")
    return "\n".join(lines)


def build_message(today: date, summary: str, picks: list[tuple[Trip, str, float | None]], adults: int,
                  stats: str, notes: list[str], report_url: str = "") -> list[str]:
    blocks = [f"<b>✈️ Travel deals · {fmt_day(today)}</b>"]
    if report_url:
        blocks[0] += f'\n📄 <a href="{escape(report_url)}">Full report with {stats.split(" options")[0]} options</a>'
    if summary:
        blocks[0] += f"\n{escape(summary)}"
    if picks:
        blocks += [trip_block(i, t, adults, why, est) for i, (t, why, est) in enumerate(picks, 1)]
    else:
        blocks.append("No great deals today.")
    footer = f"<i>{stats}. Flight prices are round trip for {adults}, without checked bags."
    footer += " 📉 = lowest price in 30 days.</i>"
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
