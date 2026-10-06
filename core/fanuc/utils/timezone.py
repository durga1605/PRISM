"""Timezone utilities for the FANUC monitoring dashboard."""

from datetime import datetime
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")


def get_ist_now():
    """Return current datetime in IST timezone.

    Uses datetime.now(tz) instead of utcnow().astimezone() to avoid
    any ambiguity around naive/aware conversions.
    """
    return datetime.now(IST)


def ensure_ist(dt):
    """Ensure datetime is timezone-aware in IST.

    - None input returns None.
    - Naive datetime is localized to IST without conversion.
    - Already timezone-aware datetime is converted to IST via astimezone().

    Never double-converts an already +05:30 timestamp because astimezone()
    on an IST-aware datetime is a no-op.
    """
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=IST)
    return dt.astimezone(IST)


def to_naive_ist(dt):
    """Convert aware datetime to naive IST datetime for MongoDB queries.

    MongoDB stores naive IST timestamps. This helper strips the timezone
    after normalizing to IST so the resulting naive datetime represents
    the same wall-clock time in IST.
    """
    if dt is None:
        return None
    return ensure_ist(dt).replace(tzinfo=None)


def parse_iso(value):
    """Parse ISO-8601 datetime string to timezone-aware datetime in IST.

    Accepts:
      - "2026-10-05T08:30:00Z"       (UTC)
      - "2026-10-05T14:00:00+05:30"  (IST)
      - "2026-10-05T14:00:00"        (naive, treated as UTC then converted to IST)
      - datetime objects             (passed through ensure_ist)
      - None (returns None)

    Returns datetime in IST timezone, never naive.
    """
    if value is None:
        return None
    if isinstance(value, datetime):
        return ensure_ist(value)

    text = str(value).strip()
    if not text:
        return None

    normalized = text.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(normalized)
    except (TypeError, ValueError):
        return None

    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=ZoneInfo("UTC")).astimezone(IST)
    return parsed.astimezone(IST)
