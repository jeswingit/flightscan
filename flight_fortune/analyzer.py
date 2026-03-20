"""Pattern analysis for flight prices."""
from collections import defaultdict
from datetime import datetime

WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
MONTHS = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]


def analyze_day_of_week(prices: list[dict]) -> dict:
    """Group prices by weekday, return cheapest day and stats."""
    by_weekday = defaultdict(list)
    for p in prices:
        if p.get("price") is not None:
            try:
                dt = datetime.strptime(p["departure_date"], "%Y-%m-%d")
                by_weekday[dt.weekday()].append(p["price"])
            except (KeyError, ValueError):
                pass

    if not by_weekday:
        return {"cheapest_day": None, "by_day": {}}

    avg_by_day = {d: sum(vals) / len(vals) for d, vals in by_weekday.items()}
    cheapest_idx = min(avg_by_day, key=avg_by_day.get)
    return {
        "cheapest_day": WEEKDAYS[cheapest_idx],
        "by_day": {WEEKDAYS[k]: round(v, 2) for k, v in sorted(avg_by_day.items())},
    }


def analyze_lead_time(prices: list[dict]) -> dict:
    """Analyze price vs booking lead time. Returns best_lead_days if we have scraped_at."""
    with_lead = []

    for p in prices:
        lead = p.get("booking_lead_days")
        price = p.get("price")
        if lead is not None and price is not None and lead >= 0:
            with_lead.append((lead, price))

    if not with_lead:
        return {"best_lead_days": None}

    # Group by lead-day buckets (e.g., 0-7, 8-14, 15-21, 22-28, 29+)
    buckets = defaultdict(list)
    for lead, price in with_lead:
        if lead <= 7:
            buckets["0-7"].append(price)
        elif lead <= 14:
            buckets["8-14"].append(price)
        elif lead <= 21:
            buckets["15-21"].append(price)
        elif lead <= 28:
            buckets["22-28"].append(price)
        else:
            buckets["29+"].append(price)

    avg_by_bucket = {k: sum(v) / len(v) for k, v in buckets.items()}
    best_bucket = min(avg_by_bucket, key=avg_by_bucket.get)
    return {"best_lead_days": best_bucket, "by_bucket": avg_by_bucket}


def analyze_seasonal(prices: list[dict]) -> dict:
    """Group by month, return cheapest and most expensive months."""
    by_month = defaultdict(list)
    for p in prices:
        if p.get("price") is not None:
            try:
                dt = datetime.strptime(p["departure_date"], "%Y-%m-%d")
                by_month[dt.month].append(p["price"])
            except (KeyError, ValueError):
                pass

    if not by_month:
        return {"cheapest_month": None, "expensive_month": None}

    avg_by_month = {m: sum(vals) / len(vals) for m, vals in by_month.items()}
    cheapest = min(avg_by_month, key=avg_by_month.get)
    expensive = max(avg_by_month, key=avg_by_month.get)
    return {
        "cheapest_month": MONTHS[cheapest - 1],
        "expensive_month": MONTHS[expensive - 1],
        "by_month": {MONTHS[m - 1]: round(v, 2) for m, v in sorted(avg_by_month.items())},
    }


def get_insights(prices: list[dict]) -> dict:
    """Run all analyses and return combined insights."""
    if not prices:
        return {
            "day_of_week": {"cheapest_day": None, "by_day": {}},
            "lead_time": {"best_lead_days": None},
            "seasonal": {"cheapest_month": None, "expensive_month": None},
            "summary": "No price data yet. Fetch some dates first!",
        }

    day_insight = analyze_day_of_week(prices)
    lead_insight = analyze_lead_time(prices)
    seasonal_insight = analyze_seasonal(prices)

    parts = []
    if day_insight["cheapest_day"]:
        parts.append(f"Cheapest day to fly: {day_insight['cheapest_day']}")
    if lead_insight["best_lead_days"]:
        parts.append(f"Best booking window: {lead_insight['best_lead_days']} days before departure")
    if seasonal_insight["cheapest_month"]:
        parts.append(f"Cheapest month: {seasonal_insight['cheapest_month']}")
    if seasonal_insight["expensive_month"]:
        parts.append(f"Avoid: {seasonal_insight['expensive_month']}")

    valid_prices = [p["price"] for p in prices if p.get("price") is not None]
    if valid_prices:
        avg_price = sum(valid_prices) / len(valid_prices)
        min_price = min(valid_prices)
        parts.append(f"Price range: {min_price:.0f} - {max(valid_prices):.0f} (avg {avg_price:.0f})")

    summary = " | ".join(parts) if parts else "Insufficient data for insights."

    return {
        "day_of_week": day_insight,
        "lead_time": lead_insight,
        "seasonal": seasonal_insight,
        "summary": summary,
    }

