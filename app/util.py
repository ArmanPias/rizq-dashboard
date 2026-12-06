import re
from datetime import date, datetime
from email.utils import parseaddr, getaddresses, parsedate_to_datetime

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+'-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def clean(v):
    """Drop formula strings (no cached value in the workbook) and blank strings."""
    if isinstance(v, str):
        v = v.strip()
        if not v or v.startswith("="):
            return None
    return v


def iso(v):
    v = clean(v)
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.isoformat()
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, (int, float)):
        return None
    s = str(v).strip()
    for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S",
                "%m/%d/%Y", "%m/%d/%Y %H:%M", "%m/%d/%y", "%d %b %Y", "%b %d, %Y"):
        try:
            return datetime.strptime(s, fmt).isoformat()
        except ValueError:
            pass
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).isoformat()
    except ValueError:
        pass
    try:
        return parsedate_to_datetime(s).isoformat()
    except Exception:
        return None


def num(v):
    v = clean(v)
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).replace("$", "").replace(",", "").strip())
    except ValueError:
        return None


def text(v):
    v = clean(v)
    return None if v is None else str(v).strip()


def emails_in(v):
    if not v:
        return []
    return [e.lower() for e in EMAIL_RE.findall(str(v))]


def norm_name(s):
    if not s:
        return ""
    return re.sub(r"[^a-z0-9]+", "", str(s).lower())


def addr_list(header):
    if not header:
        return []
    return [(n.strip(), a.lower()) for n, a in getaddresses([header]) if a and "@" in a]


def first_addr(header):
    n, a = parseaddr(header or "")
    return n.strip(), (a or "").lower()
