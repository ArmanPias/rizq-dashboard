"""Business-day math for follow-up cadence."""
from datetime import date, datetime, timedelta


def to_date(v):
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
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


def step_label(index, followups):
    """index 0 = first email. The last touch is the final / goodbye email."""
    if index == 0:
        return "Email 1"
    if index >= followups and followups > 0:
        return "Final follow-up"
    return f"Follow-up {index}"
