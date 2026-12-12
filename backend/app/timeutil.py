from __future__ import annotations

from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30), "IST")


def now_ist() -> datetime:
    """Naive datetime in IST. All tender dates are stored as naive IST wall-clock,
    which is how GeM itself publishes them."""
    return datetime.now(IST).replace(tzinfo=None)


def parse_gem_solr(value: str | None) -> datetime | None:
    """GeM's Solr fields end in 'Z' but the portal renders them with UTC getters,
    i.e. the digits are IST wall-clock. Keep the digits, drop the zone."""
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "")).replace(tzinfo=None)
    except ValueError:
        return None


def parse_dmy(value: str | None) -> datetime | None:
    if not value:
        return None
    v = value.strip()
    for fmt in ("%d-%m-%Y %H:%M:%S", "%d-%m-%Y %H:%M", "%d-%m-%Y %I:%M %p", "%d-%m-%Y", "%d/%m/%Y %H:%M",
                "%d/%m/%Y", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d",
                "%d-%b-%Y %I:%M %p", "%d-%b-%Y", "%d %b %Y"):
        try:
            return datetime.strptime(v, fmt)
        except ValueError:
            continue
    return None
