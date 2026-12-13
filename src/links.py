"""Deep links that open the exact offer: the same route, dates, travellers and (for stays) the same hotel."""

import base64
import urllib.parse
from datetime import date


# --- Google Flights: /travel/flights/search?tfs=<protobuf> --------------------------------------
# Message layout from the MIT-licensed fast-flights project (flights.proto):
#   Info { repeated FlightData data = 3; repeated Passenger passengers = 8; Seat seat = 9; Trip trip = 19; }
#   FlightData { string date = 2; int32 max_stops = 5; Airport from_airport = 13; Airport to_airport = 14; }
#   Airport { string airport = 2; }   Passenger.ADULT = 1, Seat.ECONOMY = 1, Trip.ROUND_TRIP = 1

def _varint(n: int) -> bytes:
    out = bytearray()
    while True:
        byte, n = n & 0x7F, n >> 7
        out.append(byte | (0x80 if n else 0))
        if not n:
            return bytes(out)


def _field(number: int, value: bytes | int) -> bytes:
    if isinstance(value, int):
        return _varint(number << 3) + _varint(value)
    return _varint(number << 3 | 2) + _varint(len(value)) + value


def _leg(day: date, src: str, dst: str, nonstop: bool) -> bytes:
    leg = _field(2, day.isoformat().encode())
    if nonstop:
        leg += _field(5, 0)
    return leg + _field(13, _field(2, src.encode())) + _field(14, _field(2, dst.encode()))


def google_flights(origin: str, dest: str, out: date, back: date, adults: int, nonstop: bool = True) -> str:
    info = (_field(3, _leg(out, origin, dest, nonstop)) + _field(3, _leg(back, dest, origin, nonstop))
            + _field(8, b"\x01" * adults) + _field(9, 1) + _field(19, 1))
    tfs = base64.urlsafe_b64encode(info).decode().rstrip("=")
    return "https://www.google.com/travel/flights/search?" + urllib.parse.urlencode(
        {"tfs": tfs, "hl": "en", "gl": "DE", "curr": "EUR"})


# --- Ryanair: the flight selection page for both dates ------------------------------------------

def ryanair(origin: str, dest: str, out: date, back: date, adults: int) -> str:
    a, b = out.isoformat(), back.isoformat()
    q = {"adults": adults, "teens": 0, "children": 0, "infants": 0, "dateOut": a, "dateIn": b,
         "isConnectedFlight": "false", "isReturn": "true", "discount": 0, "promoCode": "",
         "originIata": origin, "destinationIata": dest,
         "tpAdults": adults, "tpTeens": 0, "tpChildren": 0, "tpInfants": 0, "tpStartDate": a, "tpEndDate": b,
         "tpDiscount": 0, "tpPromoCode": "", "tpOriginIata": origin, "tpDestinationIata": dest}
    return "https://www.ryanair.com/ie/en/trip/flights/select?" + urllib.parse.urlencode(q)


# --- Booking.com: the hotel page for the dates, or the filtered city search ---------------------

def _stay(checkin: date, checkout: date, adults: int) -> dict:
    return {"checkin": checkin.isoformat(), "checkout": checkout.isoformat(), "group_adults": adults,
            "no_rooms": 1, "group_children": 0, "selected_currency": "EUR", "lang": "en-gb"}


def booking_hotel(hotel_url: str, checkin: date, checkout: date, adults: int) -> str:
    return hotel_url.split("?")[0] + "?" + urllib.parse.urlencode(_stay(checkin, checkout, adults))


def booking_search(place: str, checkin: date, checkout: date, adults: int, min_score: float = 8.0) -> str:
    # Booking.com filters by whole scores only: 8.5 → 8+.
    q = {"ss": place, **_stay(checkin, checkout, adults), "nflt": f"review_score={int(min_score) * 10}",
         "order": "price"}
    return "https://www.booking.com/searchresults.en-gb.html?" + urllib.parse.urlencode(q)
