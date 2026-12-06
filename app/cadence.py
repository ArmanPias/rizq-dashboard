"""Business-day math and sequence labels for follow-up cadence."""
from datetime import date, datetime, timedelta, time


# Preferred send days for later course follow-ups (never weekends).
TUE, THU = 1, 3


def to_date(v):
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    return None


def to_dt(v, tz=None):
    """Normalize a date or datetime. Dates become midnight (optionally tz-aware)."""
    if v is None:
        return None
    if isinstance(v, datetime):
        return v
    if isinstance(v, date):
        d = datetime.combine(v, time.min)
        return d.replace(tzinfo=tz) if tz is not None else d
    return None


def add_gap(d, gap_days, skip_weekends=True):
    d = to_date(d)
    if d is None:
        return None
    if not skip_weekends:
        return d + timedelta(days=gap_days)
    n = 0
    while n < gap_days:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n += 1
    return d


def next_business_day(d, skip_weekends=True):
    d = to_date(d)
    if d is None or not skip_weekends:
        return d
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def prefer_tue_thu(d):
    """Advance d to the next Tuesday or Thursday (leave it if it already is one)."""
    d = to_date(d)
    if d is None:
        return None
    while d.weekday() not in (TUE, THU):
        d += timedelta(days=1)
    return d


def business_days_between(a, b, skip_weekends=True):
    """Whole days from a to b (b later), counting only weekdays if skip_weekends."""
    a, b = to_date(a), to_date(b)
    if a is None or b is None:
        return None
    sign = 1
    if b < a:
        a, b, sign = b, a, -1
    if not skip_weekends:
        return sign * (b - a).days
    n, d = 0, a
    while d < b:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n += 1
    return sign * n


def total_touches(cad):
    cad = cad or {}
    if cad.get("total_touches"):
        return max(1, int(cad["total_touches"]))
    return 1 + int(cad.get("followups") or 0)


def step_label(index, followups, cad=None):
    """index 0 = first email (Touch 1). The last touch is the final / goodbye email."""
    followups = int(followups if followups is not None else ((cad or {}).get("followups") or 0))
    total = 1 + followups
    if index == 0:
        return "Touch 1"
    if index >= followups and followups > 0:
        return f"Touch {total} (last email)"
    return f"FU{index}"


def _gap_for_step(cad, after_index, typ):
    """Return the gap spec used after sending touch `after_index` (0 = Touch 1)."""
    cad = cad or {}
    typ = (typ or "creator").lower()
    if typ not in ("creator", "brand"):
        typ = "creator"
    steps = cad.get("gaps") or cad.get("step_gaps") or []
    if after_index < len(steps) and isinstance(steps[after_index], dict):
        return steps[after_index], typ
    return {
        "business_days": int(cad.get("gap_days") or 1),
        "skip_weekends": bool(cad.get("skip_weekends", True)),
        "prefer_tue_thu": bool(cad.get("prefer_tue_thu")),
    }, typ


def next_touch_due(last_sent, typ, after_index, cad, tz=None):
    """When the next touch is due after sending touch `after_index` (0 = just sent Touch 1).

    Returns a date, or a datetime when the gap is in hours (brand FU1 = 24h).
    If last_sent is missing, returns None — the caller should not invent a due date.
    """
    last_d = to_date(last_sent)
    if last_d is None:
        return None
    cad = cad or {}
    gap, typ = _gap_for_step(cad, after_index, typ)
    skip = gap["skip_weekends"] if "skip_weekends" in gap else bool(cad.get("skip_weekends", True))

    # Hour-level gap (Course brand FU1 is 24 hours, not a business day).
    hours = None
    if typ == "brand" and gap.get("brand_hours") is not None:
        hours = float(gap["brand_hours"])
    elif typ == "creator" and gap.get("creator_hours") is not None:
        hours = float(gap["creator_hours"])
    elif gap.get("hours") is not None and "business_days" not in gap and "creator_business_days" not in gap:
        hours = float(gap["hours"])
    if hours is not None:
        has_time = isinstance(last_sent, datetime) and (
            last_sent.hour or last_sent.minute or last_sent.second or last_sent.microsecond
        )
        if has_time:
            dt = to_dt(last_sent, tz)
            return dt + timedelta(hours=hours)
        # Date-only Last Email Date: 24h → the next calendar day, no invented clock time.
        return last_d + timedelta(days=max(1, int(round(hours / 24.0))))

    if typ == "creator" and gap.get("creator_business_days") is not None:
        days = int(gap["creator_business_days"])
    elif typ == "brand" and gap.get("brand_business_days") is not None:
        days = int(gap["brand_business_days"])
    else:
        days = int(gap.get("business_days") if gap.get("business_days") is not None else (cad.get("gap_days") or 1))
    due = add_gap(last_d, days, skip)
    prefer = gap.get("prefer_tue_thu")
    if prefer is None:
        prefer = bool(cad.get("prefer_tue_thu"))
    if prefer:
        due = prefer_tue_thu(due)
    return due
