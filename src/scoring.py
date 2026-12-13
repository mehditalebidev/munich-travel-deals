"""The score of a trip, 0 to 10. The flights give 7 of the 10 points, the place 3, the stay none.

- Price, up to PRICE_MAX: the discount against the usual price of the route. FULL_DISCOUNT below the
  usual price gives all the points, half of it half the points, the usual price or more none.
- Flight times, up to TIMES_MAX: up to 1 for each flight, for a time that keeps the days useful
  (out_points, back_points). A time that is not known gives half (Google Flights gives no times).
- Place, up to PLACE_MAX: the place in that season, from Claude (ai.py). Not rated: PLACE_DEFAULT.

A more expensive trip ranks higher only when its flight times or the place make up for the price:
10% of the usual price is 1 point.
"""

PRICE_MAX = 5.0
FULL_DISCOUNT = 0.5
TIMES_MAX = 2.0
PLACE_MAX = 3
PLACE_DEFAULT = 1.5


def _minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def out_points(hhmm: str) -> float:
    """The outbound flight, by its local departure time."""
    if not hhmm:
        return 0.5
    m = _minutes(hhmm)
    if m < 6 * 60 + 30:
        return 0.0  # up at about 03:30, earlier for Memmingen
    if m < 8 * 60:
        return 0.5
    if m < 15 * 60:
        return 1.0
    if m < 18 * 60:
        return 0.75
    return 0.5  # an evening flight: the first day is a travel day


def back_points(hhmm: str) -> float:
    """The return flight, by its local departure time."""
    if not hhmm:
        return 0.5
    m = _minutes(hhmm)
    if m < 9 * 60:
        return 0.0  # the last day is lost
    if m < 12 * 60:
        return 0.5
    if m < 21 * 60:
        return 1.0
    return 0.5  # home after midnight


def price_points(discount: float) -> float:
    return max(0.0, min(PRICE_MAX, discount / FULL_DISCOUNT * PRICE_MAX))


def time_points(out_time: str, back_time: str) -> float:
    return out_points(out_time) + back_points(back_time)
