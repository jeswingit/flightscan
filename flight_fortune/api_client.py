"""Ignav API client for fetching flight prices."""
import requests
from datetime import datetime, timedelta

IGNAV_ONE_WAY = "https://ignav.com/api/fares/one-way"
IGNAV_ROUND_TRIP = "https://ignav.com/api/fares/round-trip"
IGNAV_BOOKING_LINKS = "https://ignav.com/api/fares/booking-links"

# Market/currency for pricing: (market_code, display)
MARKETS = [
    ("US", "USD - US Dollar"),
    ("GB", "GBP - British Pound"),
    ("CA", "CAD - Canadian Dollar"),
    ("AU", "AUD - Australian Dollar"),
    ("DE", "EUR - Euro (Germany)"),
    ("FR", "EUR - Euro (France)"),
    ("IN", "INR - Indian Rupee"),
    ("JP", "JPY - Japanese Yen"),
    ("CH", "CHF - Swiss Franc"),
    ("AE", "AED - UAE Dirham"),
    ("SG", "SGD - Singapore Dollar"),
]

# Common airlines for dropdown: (code, display name)
AIRLINES = [
    ("Any", "Any airline"),
    ("AA", "American Airlines"),
    ("BA", "British Airways"),
    ("UA", "United Airlines"),
    ("DL", "Delta Air Lines"),
    ("LH", "Lufthansa"),
    ("AF", "Air France"),
    ("EK", "Emirates"),
    ("VS", "Virgin Atlantic"),
    ("B6", "JetBlue"),
    ("WN", "Southwest"),
    ("AS", "Alaska Airlines"),
    ("AC", "Air Canada"),
    ("KL", "KLM"),
    ("IB", "Iberia"),
    ("QR", "Qatar Airways"),
    ("SQ", "Singapore Airlines"),
    ("CX", "Cathay Pacific"),
    ("JL", "Japan Airlines"),
    ("NH", "ANA"),
]


def _build_payload(origin: str, destination: str, departure_date: str, filters: dict) -> dict:
    """Build base payload with optional filters."""
    payload = {
        "origin": origin.upper(),
        "destination": destination.upper(),
        "departure_date": departure_date,
    }
    if filters.get("market"):
        payload["market"] = filters["market"]
    if filters.get("max_stops") is not None:
        payload["max_stops"] = filters["max_stops"]
    if filters.get("airlines_include"):
        payload["airlines_include"] = filters["airlines_include"]
    if filters.get("allow_separate_tickets") is False:
        payload["allow_separate_tickets"] = False
    if filters.get("max_price") is not None:
        payload["max_price"] = filters["max_price"]
    return payload


def _compute_max_layover_minutes(itinerary: dict) -> float:
    """Compute max layover in minutes across outbound and inbound legs."""
    max_layover = 0.0
    for leg_key in ("outbound", "inbound"):
        leg = itinerary.get(leg_key)
        if not leg:
            continue
        segments = leg.get("segments") or []
        for i in range(len(segments) - 1):
            arr = segments[i].get("arrival_time_utc") or segments[i].get("arrival_time_local")
            dep_next = segments[i + 1].get("departure_time_utc") or segments[i + 1].get("departure_time_local")
            if arr and dep_next:
                try:
                    arr_dt = datetime.fromisoformat(arr.replace("Z", "+00:00"))
                    dep_dt = datetime.fromisoformat(dep_next.replace("Z", "+00:00"))
                    layover = (dep_dt - arr_dt).total_seconds() / 60
                    max_layover = max(max_layover, layover)
                except (ValueError, TypeError):
                    pass
    return max_layover


def _filter_long_layovers(itineraries: list[dict], max_layover_minutes: float) -> list[dict]:
    """Exclude itineraries with any layover exceeding max_layover_minutes."""
    if max_layover_minutes <= 0:
        return itineraries
    return [it for it in itineraries if _compute_max_layover_minutes(it) <= max_layover_minutes]


def fetch_prices(api_key: str, origin: str, destination: str, departure_date: str, market: str | None = None) -> dict | None:
    """
    Fetch one-way flight prices for a single date.
    Returns {date, price, currency} for the lowest fare, or None on error.
    """
    headers = {"X-Api-Key": api_key, "Content-Type": "application/json"}
    payload = {"origin": origin.upper(), "destination": destination.upper(), "departure_date": departure_date}
    if market:
        payload["market"] = market
    try:
        r = requests.post(IGNAV_ONE_WAY, json=payload, headers=headers, timeout=30)
        r.raise_for_status()
        data = r.json()
    except (requests.RequestException, ValueError) as e:
        raise RuntimeError(f"API error: {e}") from e

    itineraries = data.get("itineraries") or []
    if not itineraries:
        return {"date": departure_date, "price": None, "currency": "USD"}

    lowest = min(itineraries, key=lambda x: x.get("price", {}).get("amount", float("inf")))
    price_obj = lowest.get("price", {})
    amount = price_obj.get("amount")
    currency = price_obj.get("currency", "USD")

    return {
        "date": departure_date,
        "price": float(amount) if amount is not None else None,
        "currency": currency,
    }


def fetch_booking_links(api_key: str, ignav_id: str, market: str | None = None) -> list[dict]:
    """Fetch booking URLs for an itinerary. Returns list of {provider_name, url, price}."""
    headers = {"X-Api-Key": api_key, "Content-Type": "application/json"}
    payload = {"ignav_id": ignav_id}
    if market:
        payload["market"] = market
    try:
        r = requests.post(IGNAV_BOOKING_LINKS, json=payload, headers=headers, timeout=30)
        if r.status_code == 404:
            raise RuntimeError(
                "Booking links endpoint not found (404). This may require a paid Ignav plan or the API may have changed. "
                "Check https://ignav.com/docs for the latest docs, or contact Ignav support."
            )
        r.raise_for_status()
        data = r.json()
    except RuntimeError:
        raise
    except (requests.RequestException, ValueError) as e:
        raise RuntimeError(f"Booking links: {e}") from e
    links = data.get("booking_links") or []
    return [{"provider_name": b.get("provider_name", ""), "url": b.get("url", ""), "price": b.get("price")} for b in links]


def fetch_round_trip(
    api_key: str,
    origin: str,
    destination: str,
    departure_date: str,
    return_date: str,
    filters: dict | None = None,
    exclude_long_layover_hours: float = 0,
) -> list[dict]:
    """
    Fetch round-trip flight prices for a specific date pair.
    Returns list of {departure_date, return_date, price, currency, carrier, itineraries}.
    filters: max_stops, airlines_include, allow_separate_tickets, max_price
    exclude_long_layover_hours: if > 0, filter out itineraries with layover > N hours (client-side)
    """
    filters = filters or {}
    headers = {"X-Api-Key": api_key, "Content-Type": "application/json"}
    payload = _build_payload(origin, destination, departure_date, filters)
    payload["return_date"] = return_date

    try:
        r = requests.post(IGNAV_ROUND_TRIP, json=payload, headers=headers, timeout=30)
        r.raise_for_status()
        data = r.json()
    except (requests.RequestException, ValueError) as e:
        raise RuntimeError(f"API error: {e}") from e

    itineraries = data.get("itineraries") or []
    if exclude_long_layover_hours > 0:
        itineraries = _filter_long_layovers(itineraries, exclude_long_layover_hours * 60)

    results = []
    for it in itineraries:
        price_obj = it.get("price", {})
        amount = price_obj.get("amount")
        if amount is None:
            continue
        outbound = it.get("outbound", {})
        carrier = outbound.get("carrier", "Unknown")
        ignav_id = it.get("ignav_id", "")
        results.append({
            "departure_date": departure_date,
            "return_date": return_date,
            "price": float(amount),
            "currency": price_obj.get("currency", "USD"),
            "carrier": carrier,
            "itinerary": it,
            "ignav_id": ignav_id,
        })
    return results


def fetch_best_trip_dates(
    api_key: str,
    origin: str,
    destination: str,
    trip_days: int,
    search_start: str,
    search_end: str,
    filters: dict | None = None,
    exclude_long_layover_hours: float = 0,
    max_departure_dates: int = 14,
    depart_weekday: int | None = None,
    return_weekday: int | None = None,
    progress_callback=None,
) -> list[dict]:
    """
    Find best round-trip dates for a trip of N days within a search window.
    Samples departure dates (every 2-3 days to limit API calls).
    Returns list of {departure_date, return_date, price, currency, carrier} sorted by price.
    """
    filters = filters or {}
    start = datetime.strptime(search_start, "%Y-%m-%d").date()
    end = datetime.strptime(search_end, "%Y-%m-%d").date()
    if start > end:
        start, end = end, start

    # Sample departure dates (every 2 days to cap API calls)
    step = max(1, (end - start).days // max_departure_dates) if (end - start).days > 0 else 1
    departure_dates = []
    d = start
    while d <= end and len(departure_dates) < max_departure_dates:
        if depart_weekday is not None and d.weekday() != depart_weekday:
            d += timedelta(days=1)
            continue
        return_d = d + timedelta(days=trip_days)
        if return_weekday is not None and return_d.weekday() != return_weekday:
            d += timedelta(days=1)
            continue
        if return_d <= end + timedelta(days=30):  # allow return slightly past window
            departure_dates.append(d.strftime("%Y-%m-%d"))
        d += timedelta(days=step)

    all_results = []
    total = len(departure_dates)
    for i, dep_date in enumerate(departure_dates):
        return_date = (datetime.strptime(dep_date, "%Y-%m-%d").date() + timedelta(days=trip_days)).strftime("%Y-%m-%d")
        try:
            trips = fetch_round_trip(
                api_key, origin, destination, dep_date, return_date,
                filters=filters, exclude_long_layover_hours=exclude_long_layover_hours,
            )
            for t in trips:
                all_results.append(t)
            if progress_callback:
                progress_callback(i + 1, total, dep_date, None)
        except RuntimeError as e:
            if progress_callback:
                progress_callback(i + 1, total, dep_date, str(e))

    all_results.sort(key=lambda x: x["price"])
    return all_results[:20]  # top 20


def fetch_price_range(
    api_key: str,
    origin: str,
    destination: str,
    start_date: str,
    end_date: str,
    market: str | None = None,
    progress_callback=None,
) -> list[dict]:
    """
    Fetch prices for each date in the range (inclusive).
    Returns list of {date, price, currency}.
    """
    start = datetime.strptime(start_date, "%Y-%m-%d")
    end = datetime.strptime(end_date, "%Y-%m-%d")
    if start > end:
        start, end = end, start

    results = []
    current = start
    total_days = (end - start).days + 1
    count = 0

    while current <= end:
        date_str = current.strftime("%Y-%m-%d")
        try:
            result = fetch_prices(api_key, origin, destination, date_str, market=market)
            results.append(result)
        except RuntimeError as e:
            results.append({"date": date_str, "price": None, "currency": "USD"})
            if progress_callback:
                progress_callback(count + 1, total_days, date_str, str(e))
        count += 1
        if progress_callback:
            progress_callback(count, total_days, date_str, None)
        current += timedelta(days=1)

    return results
