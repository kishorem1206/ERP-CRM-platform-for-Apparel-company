"""Business dates. The companies work in India, so "today" is today in IST,
not on the server's clock (UTC), which is behind for the first 5½ hours of
the day."""
from datetime import date, datetime
from zoneinfo import ZoneInfo

BUSINESS_TZ = ZoneInfo("Asia/Kolkata")


def business_today() -> date:
    return datetime.now(BUSINESS_TZ).date()


def future_date_error(value: date | None, what: str = "The date") -> str | None:
    """A message when `value` is after today, else None."""
    if value is not None and value > business_today():
        return f"{what} can't be in the future ({value:%d %b %Y}). Use today or an earlier date."
    return None
