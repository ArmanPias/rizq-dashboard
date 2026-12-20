"""Google Sheets adapter (read-only). Source of truth from Dec 8, 2026.

Two sheets, read with the Sheets API v4 values:batchGet, one request per sheet for all tabs,
authenticated with a service account JSON key that lives only on this computer
(credentials/service-account.json by default, or the path set in Settings). The key is never
printed, returned by the API, cached, or committed.

  Creators sheet: Creators, Outreach Log, Settings
  Brands sheet:   Brands, Contacts, Brands from Creators, Outreach Log, Settings

Columns are found by header name (case/punctuation-insensitive) and every one may be missing.
Next Follow-up Date, Touch # and the Follow-up flag are the sheet's own formulas: they are read,
never recomputed. Results are cached in data-cache/sheets-cache.json and live reads happen at most
every min_refresh_minutes (default 5).
"""
import csv, io, json, os, re, time
from datetime import datetime, date, timedelta
from pathlib import Path

from ..config import CACHE_DIR, resolve
from ..stages import normalize_stage

NAME = "Google Sheets"
API = "https://sheets.googleapis.com/v4/spreadsheets"
SCOPE = "https://www.googleapis.com/auth/spreadsheets.readonly"
CACHE_FILE = CACHE_DIR / "sheets-cache.json"
DEFAULT_KEY = "credentials/service-account.json"
TITLES_TTL = 3600

DEFAULT_IDS = {"creators": "1eckPa7NKXNs__nUlEqeGYF95LRXIIgBD9FkqaGy-a_Q",
               "brands": "1YOJM3kBxz6DcKGZPpK8xPAtaX4hEAPDb4JQE-uOCwcw"}
DEFAULT_TABS = {
    "creators": {"creators": "Creators", "log": "Outreach Log", "settings": "Settings"},
    "brands": {
        "brands": "Brands",
        "contacts": "Contacts",
        "brands_from_creators": "Brands from Creators",
        "log": "Outreach Log",
        "settings": "Settings",
    },
}

RIZQ_VERTICALS = (
    "Automotive & Mechanics",
    "DIY & Home Builds",
    "Construction",
    "Electrical",
    "HVAC",
    "Plumbing",
)

_SHEET_ERRORS = {"#ref!", "#n/a", "#value!", "#name?", "#div/0!", "#error!", "#num!"}

# Header names (first match wins). Override any of them in config.sources.sheets.columns.
COLUMNS = {
    "name": ["Display name", "Creator", "Name"],
    "status": ["Status", "Outreach Status"],
    "priority": ["Priority"],
    "score": ["Qualification Score", "Score"],
    "inbox": ["Outreach Inbox", "Inbox"],
    "email": ["Email"],
    "touch": ["Touch #", "Touch", "Touches"],
    "last_email": ["Last Email Date", "Last email", "Last contact"],
    "next_followup": ["Next Follow-up Date", "Next Follow-up", "Next follow up"],
    "followup_flag": ["Follow-up", "Follow-up flag", "Follow up"],
    "dnc": ["Do-Not-Contact", "Do Not Contact", "DNC"],
    "notes": ["Notes / last reply", "Notes"],
    "truth": ["Truth status"],
    "channel_id": ["YouTube channel ID"],
    "channel_link": ["YouTube channel link"],
    "niche": ["Niche"],
    "sub_niche": ["Content sub-niche"],
    "days_since_upload": ["Days since upload"],
    "date_added": ["Date added"],
    # expanded creator fields
    "subscribers": ["Subscribers"],
    "avg_views": ["Avg views"],
    "engaged_avg_views": ["Engaged Avg Views"],
    "engagement": ["Engagement"],
    "upload_pace": ["Upload pace"],
    "trend": ["Trend"],
    "stability": ["Stability"],
    "avg_duration": ["Avg duration"],
    "lifetime_views": ["Lifetime views"],
    "bio_niche": ["Bio niche"],
    "bio_niche_tags": ["Bio niche tags"],
    "promo_categories": ["Promo categories"],
    "promoted_brands": ["Promoted brands"],
    "country": ["Country"],
    "top_audience_countries": ["Top Audience Countries"],
    "video_email": ["Video email"],
    "alt_emails": ["Alt emails"],
    "ima_display_name": ["IMA display name"],
    "instagram": ["Instagram"],
    "facebook": ["Facebook"],
    "channel_tag": ["Channel tag"],
    "channel_bio": ["Channel bio"],
    "managed": ["Managed"],
    "decision_maker": ["Decision Maker"],
    "deliverable": ["Deliverable"],
    "media_kit": ["Media KIT", "Media kit"],
    "tier": ["Tier"],
    "est_avg_views": ["Est. avg views (course method)"],
    "est_creator_price": ["Est. creator price, integration (estimate)"],
    "est_brand_quote": ["Est. brand quote, integration (estimate)"],
    "pricing_notes": ["Pricing estimate notes"],
    # brand sheet
    "brand": ["Brand"],
    "contact_name": ["Contact name", "Contact"],
    "title": ["Title"],
    "linkedin": ["LinkedIn"],
    "route": ["Route / notes", "Public email / route"],
    "source": ["Source"],
    "category": ["Category"],
    "category_group": ["Category group"],
    "products": ["Products", "Product shown"],
    "creators_fit": ["Creators fit"],
    "universal": ["Universal"],
    "why_qualified": ["Why qualified"],
    "best_contact": ["Best contact"],
    "best_contact_title": ["Best contact title"],
    "sponsored_creators": ["Sponsored creators"],
    "creators_worked_with": ["Creators worked with"],
    "video_links": ["Video links"],
    "outreach_rank": ["Outreach rank"],
    "outreach_status_best": ["Outreach status (best)"],
    "website": ["Website"],
}

BFC_COLUMNS = {
    "brand": ["Brand"],
    "website": ["Website"],
    "category": ["Category"],
    "product_shown": ["Product shown"],
    "creator": ["Creator"],
    "creator_channel_link": ["Creator channel link"],
    "video_title": ["Video title"],
    "video_link": ["Video link"],
    "video_date": ["Video date"],
    "timestamp": ["Timestamp"],
    "evidence_type": ["Evidence type"],
    "repeat_count": ["Repeat count (this creator)", "Repeat count"],
    "spending_signal": ["Spending signal"],
    "found_by": ["Found by"],
    "date_found": ["Date found"],
    "in_brands_tab": ["Already in Brands tab?"],
    "rep_status": ["Rep status"],
    "rep_name": ["Rep name"],
    "rep_title": ["Rep title"],
    "rep_email": ["Rep email"],
    "rep_linkedin": ["Rep LinkedIn"],
    "rep_source_url": ["Rep source URL"],
    "rep_truth_status": ["Rep truth status"],
    "promoted_date": ["Promoted to Brands (date)"],
    "notes": ["Notes"],
}

LOG_COLUMNS = {
    "date": ["Date"], "inbox": ["Inbox", "Outreach Inbox"],
    "name": ["Creator", "Contact", "Contact name", "Brand", "Name"],
    "creator_id": ["Creator ID"], "touch": ["Touch #", "Touch"],
    "type": ["Type"], "subject": ["Subject"], "thread": ["Gmail thread link", "Thread"],
    "logged_by": ["Logged by"],
    "contact_key": ["Contact key"],
    "cta": ["CTA variant"],
}


def _n(s):
    return re.sub(r"[^a-z0-9#]+", " ", str(s or "").lower()).strip()


def col(headers, names, skip=()):
    """Index of the first header matching any name (exact, then prefix); None when absent.
    Headers containing a word from skip are ignored (e.g. the Brands roll-up "Outreach status (best)")."""
    if isinstance(names, str):
        names = [names]
    hn = ["" if any(k in _n(h).split() for k in skip) else _n(h) for h in headers]
    want = [_n(x) for x in names if x]
    for w in want:
        if w in hn:
            return hn.index(w)
    for w in want:
        for i, h in enumerate(hn):
            if h and (h.startswith(w) or w.startswith(h)) and len(h) > 2:
                return i
    return None


def colmap(headers, table, over=None):
    out = {}
    for k, names in table.items():
        names = list((over or {}).get(k) or []) + list(names)
        out[k] = col(headers, names, skip=("best",) if k == "status" else ())
    return out


def cell(row, i):
    if i is None or i >= len(row):
        return ""
    s = str(row[i]).strip()
    if s.lower() in _SHEET_ERRORS:
        return ""
    return s


# ---------- value parsing ----------
_DATE_FORMATS = ("%b %d, %Y %I:%M %p", "%b %d, %Y", "%B %d, %Y", "%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y",
                 "%a, %b %d, %Y", "%a %b %d, %Y", "%d %b %Y", "%b %d", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S")


def parse_date(v, today=None):
    v = str(v or "").strip()
    if not v or v.lower() in _SHEET_ERRORS:
        return None
    v = re.sub(r"\s+", " ", v)
    for fmt in _DATE_FORMATS:
        try:
            d = datetime.strptime(v, fmt)
            if fmt == "%b %d":
                y = (today or date.today()).year
                d = d.replace(year=y)
            return d.date()
        except ValueError:
            continue
    m = re.match(r"^(\d{4}-\d{2}-\d{2})", v)
    if m:
        try:
            return date.fromisoformat(m.group(1))
        except ValueError:
            return None
    return None


def iso(d):
    return d.isoformat() if d else None


def to_int(v):
    v = str(v or "").strip().replace(",", "")
    if re.fullmatch(r"-?\d+", v):
        return int(v)
    m = re.fullmatch(r"(?:touch\s*)?#?\s*(\d+)", v.lower())
    return int(m.group(1)) if m else None


def parse_compact_number(v):
    """Parse '48.8K', '1.2M', '47,500' -> float/int or None."""
    s = str(v or "").strip().replace(",", "").replace(" ", "")
    if not s or s.lower() in _SHEET_ERRORS:
        return None
    m = re.fullmatch(r"(-?\d+(?:\.\d+)?)([kmbKMB])?", s)
    if not m:
        return None
    num = float(m.group(1))
    suf = (m.group(2) or "").lower()
    mult = {"": 1, "k": 1_000, "m": 1_000_000, "b": 1_000_000_000}[suf]
    val = num * mult
    return int(round(val)) if val == int(val) or mult >= 1000 else round(val, 2)


def parse_percent(v):
    s = str(v or "").strip().replace("%", "").replace(",", "")
    if not s or s.lower() in _SHEET_ERRORS:
        return None
    try:
        return round(float(s), 2)
    except ValueError:
        return None


def truthy(v):
    return str(v or "").strip().lower() in ("true", "yes", "y", "1", "x", "✓", "✔", "checked", "dnc")


def split_emails(v):
    out = []
    for e in re.findall(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}", str(v or "")):
        if e.lower() not in [x.lower() for x in out]:
            out.append(e)
    return out


def _rows_to_dicts(rows):
    return rows[0] if rows else [], [r for r in rows[1:] if any(str(c).strip() for c in r)]


def _map_vertical(niche, bio_niche=None, sub_niche=None):
    """Map raw sheet niche/bio-niche text to one of Rizq's 6 core verticals or 'Other'."""
    text = " ".join(str(x or "") for x in (niche, bio_niche, sub_niche)).lower()
    if any(k in text for k in ("automotive", "mechanic", "car ", "cars", "truck", "diesel", "motorcycle", "off-road", "auto ", "garage", "motorsport")):
        return "Automotive & Mechanics"
    if any(k in text for k in ("hvac", "heating", "cooling", "air condition")):
        return "HVAC"
    if any(k in text for k in ("plumb", "pipefit")):
        return "Plumbing"
    if any(k in text for k in ("electric", "lineman", "wiring", "solar")):
        return "Electrical"
    if any(k in text for k in ("construct", "carpent", "framing", "masonry", "concrete", "roofing", "excavat", "welding", "builder", "contractor", "trade")):
        return "Construction"
    if any(k in text for k in ("diy", "home build", "home improvement", "woodwork", "renovat", "remodel", "workshop", "maker")):
        return "DIY & Home Builds"
    return "Other"


def _normalize_url(u):
    s = str(u or "").strip()
    if not s or s.lower() in _SHEET_ERRORS:
        return None
    if s.startswith("http://") or s.startswith("https://"):
        return s
    if "." in s and " " not in s and "@" not in s:
        return "https://" + s
    return None


def _creator_channel_url(channel_link, channel_tag, channel_id):
    for cand in (channel_link, channel_tag):
        s = str(cand or "").strip()
        if s.startswith("http://") or s.startswith("https://"):
            return s
        if s.startswith("@"):
            return "https://www.youtube.com/" + s
    if channel_id and str(channel_id).strip().startswith("UC"):
        return f"https://www.youtube.com/channel/{str(channel_id).strip()}"
    return None


# ---------- key handling ----------
def key_path(cfg):
    p = ((cfg.get("sources") or {}).get("sheets") or {}).get("key_path") or DEFAULT_KEY
    path = resolve(p)
    if path and path.exists():
        return path
    env = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS")
    if env and Path(env).expanduser().exists():
        return Path(env).expanduser()
    return path


def _load_key(cfg):
    p = key_path(cfg)
    if not p or not p.exists():
        return None
    try:
        data = json.loads(p.read_text())
    except Exception:
        return None
    return data if data.get("type") == "service_account" and data.get("client_email") and data.get("private_key") else None


def service_account_email(cfg):
    k = _load_key(cfg)
    return k.get("client_email") if k else None


def validate_key_text(text):
    """Parse pasted/uploaded key JSON. Returns (dict, error). Never echoes content."""
    try:
        data = json.loads(text)
    except Exception:
        return None, "That is not valid JSON."
    if not isinstance(data, dict) or data.get("type") != "service_account":
        return None, "That JSON is not a Google service account key (type must be service_account)."
    if not data.get("client_email") or not data.get("private_key"):
        return None, "The key is missing client_email or private_key."
    return data, None


def save_key(cfg, text):
    data, err = validate_key_text(text)
    if err:
        raise ValueError(err)
    p = resolve(DEFAULT_KEY)
    p.parent.mkdir(exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data))
    os.chmod(tmp, 0o600)
    os.replace(tmp, p)
    return data["client_email"]


def _session(cfg):
    from google.oauth2 import service_account
    from google.auth.transport.requests import AuthorizedSession
    info = _load_key(cfg)
    if not info:
        raise RuntimeError("Not connected: no service account key found")
    creds = service_account.Credentials.from_service_account_info(info, scopes=[SCOPE])
    return AuthorizedSession(creds)


def _get(sess, url, params, tries=3):
    last = None
    for i in range(tries):
        r = sess.get(url, params=params, timeout=40)
        if r.status_code in (429, 500, 502, 503, 504) and i < tries - 1:
            time.sleep(min(8, float(r.headers.get("Retry-After") or (2 ** i))))
            continue
        last = r
        break
    return last


def _explain(r):
    try:
        msg = (r.json().get("error") or {}).get("message") or r.reason
    except Exception:
        msg = r.reason
    if r.status_code in (403, 404):
        return f"HTTP {r.status_code}: the sheet is not shared with the service account (share it as Viewer). {msg}"
    return f"HTTP {r.status_code}: {msg}"


# ---------- cache + fetch ----------
def read_cache():
    try:
        return json.loads(CACHE_FILE.read_text())
    except Exception:
        return {}


def write_cache(c):
    tmp = CACHE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(c))
    os.replace(tmp, CACHE_FILE)


def sheet_cfg(cfg):
    s = dict((cfg.get("sources") or {}).get("sheets") or {})
    ids = {**DEFAULT_IDS, **{k: v for k, v in (s.get("ids") or {}).items() if v}}
    tabs = {k: {**DEFAULT_TABS[k], **((s.get("tabs") or {}).get(k) or {})} for k in DEFAULT_TABS}
    return {"enabled": s.get("enabled", True), "ids": ids, "tabs": tabs,
            "min_refresh_minutes": float(s.get("min_refresh_minutes") or 5),
            "columns": s.get("columns") or {}}


def _titles(sess, sid, cache_entry):
    t = (cache_entry or {})
    if t.get("titles") and time.time() - t.get("titles_at", 0) < TITLES_TTL:
        return t["titles"], t.get("titles_at")
    r = _get(sess, f"{API}/{sid}", {"fields": "sheets.properties.title"})
    if r.status_code != 200:
        raise RuntimeError(_explain(r))
    titles = [s["properties"]["title"] for s in r.json().get("sheets", [])]
    return titles, time.time()


def _fetch_sheet(sess, sid, want, old):
    """One batchGet for every wanted tab that exists. want = {role: tab title}; optional tabs
    are skipped when absent (titles are cached for an hour, so this is normally a single request)."""
    titles, tat = _titles(sess, sid, old)
    have = {_n(t): t for t in titles}
    roles = {role: have[_n(name)] for role, name in want.items() if _n(name) in have}
    ranges = [("'" + t.replace("'", "''") + "'") for t in roles.values()]
    if not ranges:
        return {"titles": titles, "titles_at": tat, "tabs": {}}
    params = [("ranges", r) for r in ranges] + [("valueRenderOption", "FORMATTED_VALUE"), ("majorDimension", "ROWS")]
    r = _get(sess, f"{API}/{sid}/values:batchGet", params)
    if r.status_code == 400 and old.get("titles"):
        titles, tat = _titles(sess, sid, {})
        have = {_n(t): t for t in titles}
        roles = {role: have[_n(name)] for role, name in want.items() if _n(name) in have}
        params = [("ranges", "'" + t.replace("'", "''") + "'") for t in roles.values()] + params[-2:]
        r = _get(sess, f"{API}/{sid}/values:batchGet", params)
    if r.status_code != 200:
        raise RuntimeError(_explain(r))
    vr = r.json().get("valueRanges", [])
    tabs = {}
    for (role, title), v in zip(roles.items(), vr):
        tabs[role] = {"title": title, "rows": v.get("values", [])}
    return {"titles": titles, "titles_at": tat, "tabs": tabs}


def fetch(cfg, force=False, tz=None):
    """Return the payload the report consumes. Live read at most every min_refresh_minutes;
    falls back to the saved cache (flagged snapshot) when there is no key or the read fails."""
    sc = sheet_cfg(cfg)
    cache = read_cache()
    now = time.time()
    fresh = cache.get("fetched_at") and now - cache["fetched_at"] < sc["min_refresh_minutes"] * 60
    errors = {}
    live = False
    if fresh and not force and cache.get("via") == "api":
        pass
    elif _load_key(cfg):
        sess = _session(cfg)
        sheets = dict(cache.get("sheets") or {})
        ok_any = False
        for which in ("creators", "brands"):
            try:
                sheets[which] = _fetch_sheet(sess, sc["ids"][which], sc["tabs"][which], sheets.get(which) or {})
                ok_any = True
            except Exception as e:
                errors[which] = str(e)[:300]
        if ok_any:
            cache = {"fetched_at": now, "at": datetime.now().isoformat(timespec="seconds"), "via": "api",
                     "sheets": sheets, "errors": errors}
            write_cache(cache)
            live = True
        else:
            cache = {**cache, "errors": errors}
    else:
        errors["key"] = "Not connected: add the service account key in Settings"
    if not cache.get("sheets"):
        return {"ok": False, "source": "sheets", "error": errors.get("key") or "; ".join(errors.values()) or "no data",
                "not_connected": not _load_key(cfg), "tasks": [], "lists": [], "errors": errors,
                "service_account": service_account_email(cfg)}
    p = build_payload(cache, cfg, tz)
    via = cache.get("via")
    p["snapshot"] = via != "api" or bool(errors and not live and not fresh)
    p["via"] = via
    p["errors"] = {**(cache.get("errors") or {}), **errors} if (errors or not live) else {}
    p["service_account"] = service_account_email(cfg)
    return p


# ---------- parsing the tabs into the report payload ----------
def _status_stage(status):
    return normalize_stage(status, "creator")


def _person_rows(rows, over, kind, today):
    """Rows of a Creators or Contacts/Brands tab -> tasks (only when a Status column exists)."""
    headers, data = _rows_to_dicts(rows)
    cm = colmap(headers, COLUMNS, over)
    tasks = []
    for i, r in enumerate(data, start=2):
        status = cell(r, cm["status"])
        if kind == "creator":
            name = cell(r, cm["name"])
        else:
            name = cell(r, cm["contact_name"]) or cell(r, cm["brand"]) or cell(r, cm["name"])
        if not name:
            continue
        emails = split_emails(cell(r, cm["email"]))
        touch = to_int(cell(r, cm["touch"]))
        last = parse_date(cell(r, cm["last_email"]), today)
        nxt = parse_date(cell(r, cm["next_followup"]), today)
        added = parse_date(cell(r, cm["date_added"]), today)
        closed = _n(status) == "closed"
        ch_id = cell(r, cm["channel_id"]) or None
        ch_url = _creator_channel_url(cell(r, cm["channel_link"]), cell(r, cm["channel_tag"]), ch_id) if kind == "creator" else _normalize_url(cell(r, cm["website"]))
        t = {
            "id": f"{kind}:{i}", "row": i, "name": name, "type": kind,
            "status": status or ("Not started" if kind == "brand" else "New"),
            "stage": _status_stage(status or "New"), "emails": emails,
            "url": ch_url or (cell(r, cm["channel_link"]) if kind == "creator" else cell(r, cm["website"])),
            "company": cell(r, cm["brand"]) if kind == "brand" else None,
            "sub": cell(r, cm["sub_niche"]) or cell(r, cm["niche"]) or None,
            "trade": cell(r, cm["niche"]) or None,
            "touch_num": touch, "last_contact": iso(last), "next_followup": iso(nxt),
            "followup_flag": cell(r, cm["followup_flag"]) or None,
            "dnc": truthy(cell(r, cm["dnc"])), "inbox": (cell(r, cm["inbox"]) or "").lower() or None,
            "priority": cell(r, cm["priority"]) or None,
            "score": to_int(cell(r, cm["score"])),
            "truth": cell(r, cm["truth"]) or None,
            "found_date": iso(added), "date_created": iso(added),
            "closed": closed, "channel_id": ch_id,
            "days_since_upload": to_int(cell(r, cm["days_since_upload"])),
            "notes": cell(r, cm["notes"]) or None,
        }
        tasks.append(t)
    return tasks, cm, headers


def _parse_creators_catalog(rows, over, today):
    """Full creator records with all 52 columns + estimated pricing + vertical mapping."""
    headers, data = _rows_to_dicts(rows)
    if not headers:
        return []
    cm = colmap(headers, COLUMNS, over)
    out = []
    for i, r in enumerate(data, start=2):
        name = cell(r, cm["name"])
        if not name:
            continue
        ch_id = cell(r, cm["channel_id"]) or None
        ch_link = cell(r, cm["channel_link"]) or None
        ch_tag = cell(r, cm["channel_tag"]) or None
        ch_url = _creator_channel_url(ch_link, ch_tag, ch_id)
        niche = cell(r, cm["niche"]) or None
        sub_niche = cell(r, cm["sub_niche"]) or None
        bio_niche = cell(r, cm["bio_niche"]) or None
        status = cell(r, cm["status"]) or "New"
        subs = cell(r, cm["subscribers"]) or None
        avg_v = cell(r, cm["avg_views"]) or None
        eng_avg_v = cell(r, cm["engaged_avg_views"]) or None
        life_v = cell(r, cm["lifetime_views"]) or None
        eng = cell(r, cm["engagement"]) or None
        est_avg = cell(r, cm["est_avg_views"]) or None
        est_cp = cell(r, cm["est_creator_price"]) or None
        est_bq = cell(r, cm["est_brand_quote"]) or None
        p_notes = cell(r, cm["pricing_notes"]) or None
        promo_brands_raw = cell(r, cm["promoted_brands"]) or None

        handle = None
        for cand in (ch_tag, ch_link):
            m = re.search(r"@([A-Za-z0-9._-]+)", str(cand or ""))
            if m:
                handle = "@" + m.group(1)
                break

        out.append({
            "id": f"creator:{i}",
            "row": i,
            "name": name,
            "ima_display_name": cell(r, cm["ima_display_name"]) or None,
            "handle": handle,
            "channel_id": ch_id,
            "channel_link": ch_link,
            "channel_tag": ch_tag,
            "channel_url": ch_url,
            "email": cell(r, cm["email"]) or None,
            "emails": split_emails(cell(r, cm["email"])),
            "video_email": cell(r, cm["video_email"]) or None,
            "alt_emails": cell(r, cm["alt_emails"]) or None,
            "instagram": cell(r, cm["instagram"]) or None,
            "facebook": cell(r, cm["facebook"]) or None,
            "country": cell(r, cm["country"]) or None,
            "top_audience_countries": cell(r, cm["top_audience_countries"]) or None,
            "tier": cell(r, cm["tier"]) or None,
            "niche": niche,
            "sub_niche": sub_niche,
            "bio_niche": bio_niche,
            "bio_niche_tags": cell(r, cm["bio_niche_tags"]) or None,
            "vertical": _map_vertical(niche, bio_niche, sub_niche),
            "promo_categories": cell(r, cm["promo_categories"]) or None,
            "promoted_brands_raw": promo_brands_raw,
            "subscribers": subs,
            "subscribers_num": parse_compact_number(subs),
            "avg_views": avg_v,
            "avg_views_num": parse_compact_number(avg_v),
            "engaged_avg_views": eng_avg_v,
            "engaged_avg_views_num": parse_compact_number(eng_avg_v),
            "lifetime_views": life_v,
            "lifetime_views_num": parse_compact_number(life_v),
            "engagement": eng,
            "engagement_pct": parse_percent(eng),
            "upload_pace": cell(r, cm["upload_pace"]) or None,
            "days_since_upload": to_int(cell(r, cm["days_since_upload"])),
            "avg_duration": cell(r, cm["avg_duration"]) or None,
            "trend": cell(r, cm["trend"]) or None,
            "stability": cell(r, cm["stability"]) or None,
            "channel_bio": cell(r, cm["channel_bio"]) or None,
            "managed": cell(r, cm["managed"]) or None,
            "decision_maker": cell(r, cm["decision_maker"]) or None,
            "deliverable": cell(r, cm["deliverable"]) or None,
            "media_kit": cell(r, cm["media_kit"]) or None,
            "source": cell(r, cm["source"]) or None,
            "date_added": iso(parse_date(cell(r, cm["date_added"]), today)),
            "status": status,
            "stage": _status_stage(status),
            "priority": cell(r, cm["priority"]) or None,
            "score": to_int(cell(r, cm["score"])),
            "inbox": (cell(r, cm["inbox"]) or "").lower() or None,
            "touch_num": to_int(cell(r, cm["touch"])),
            "last_email_date": iso(parse_date(cell(r, cm["last_email"]), today)),
            "next_followup_date": iso(parse_date(cell(r, cm["next_followup"]), today)),
            "followup_flag": cell(r, cm["followup_flag"]) or None,
            "dnc": truthy(cell(r, cm["dnc"])),
            "notes": cell(r, cm["notes"]) or None,
            "truth": cell(r, cm["truth"]) or None,
            "pricing": {
                "estimated": True,
                "avg_views_course": est_avg,
                "avg_views_course_num": parse_compact_number(est_avg),
                "creator_price_est": est_cp,
                "brand_quote_est": est_bq,
                "notes": p_notes,
                "has_estimate": bool(est_cp or est_bq or est_avg),
            },
            "linked_brands": [],
        })
    return out


_GENERIC_NOISE = {
    "gmail", "yahoo", "outlook", "hotmail", "icloud", "protonmail", "aol", "live", "msn",
    "youtube", "youtu", "instagram", "facebook", "twitter", "tiktok", "linkedin", "reddit",
    "none", "none found", "n a", "na", "tbd", "unknown", "com", "net", "org", "www",
}


def _norm_entity_key(text):
    s = str(text or "").strip().lower()
    if not s:
        return ""
    s = re.sub(r"^https?://", "", s)
    s = re.sub(r"^www\.", "", s)
    s = s.split("/")[0] if ("." in s and " " not in s) else s
    s = s.lstrip("@")
    s = re.sub(r"\s+x\d+\b", "", s)
    s = re.sub(r"\.(com|io|co|us|net|org|shop|store|tools|auto|tv|gg|ai)$", "", s)
    s = re.sub(r"[^a-z0-9]+", " ", s).strip()
    if not s or s in _GENERIC_NOISE or len(s) < 2:
        return ""
    return s


def _norm_compact(text):
    return _norm_entity_key(text).replace(" ", "")


def _split_tokens(raw):
    if not raw:
        return []
    parts = re.split(r"[,;\n|]+", str(raw))
    out = []
    for p in parts:
        p = p.strip()
        if not p:
            continue
        # Strip trailing repeat counts like "x7"
        clean = re.sub(r"\s*\(x?\d+\)\s*$", "", p, flags=re.I)
        clean = re.sub(r"\s+x\d+\s*$", "", clean, flags=re.I).strip()
        if not clean:
            continue
        low = clean.lower()
        if low in ("none", "none found", "n/a", "-", "–") or "@gmail.com" in low or "@yahoo.com" in low or "@outlook.com" in low:
            continue
        out.append(clean)
    return out


_SIGNAL_RANK = {"strong": 3, "medium": 2, "weak": 1}
_PRI_RANK = {"P1": 1, "P2": 2, "P3": 3, "Untagged": 4, "Avoid": 5}


def _is_verified_truth(truth):
    t = str(truth or "").strip().lower()
    if not t:
        return False
    if any(bad in t for bad in ("conflict", "stale", "left company", "unverified", "wrong", "bounce")):
        return False
    return any(good in t for good in ("verified", "cross-checked", "cross checked", "confirmed"))


def _parse_bfc_rows(rows):
    """Parse Brands from Creators tab (auto-detecting row 2 headers when row 1 is section labels)."""
    if not rows:
        return []
    header_idx = 0
    if len(rows) >= 2 and col(rows[0], ["Brand"]) is None or (len(rows) >= 2 and col(rows[1], ["Spending signal"]) is not None):
        header_idx = 1
    headers = rows[header_idx]
    data = [r for r in rows[header_idx + 1:] if any(str(c).strip() for c in r)]
    cm = colmap(headers, BFC_COLUMNS)
    out = []
    for r in data:
        brand = cell(r, cm["brand"])
        if not brand:
            continue
        sig_raw = cell(r, cm["spending_signal"])
        sig = None
        if sig_raw:
            sl = sig_raw.strip().lower()
            if "strong" in sl:
                sig = "Strong"
            elif "medium" in sl:
                sig = "Medium"
            elif "weak" in sl:
                sig = "Weak"
            else:
                sig = sig_raw.strip()
        out.append({
            "brand": brand,
            "website": cell(r, cm["website"]) or None,
            "category": cell(r, cm["category"]) or None,
            "product_shown": cell(r, cm["product_shown"]) or None,
            "creator": cell(r, cm["creator"]) or None,
            "creator_channel_link": cell(r, cm["creator_channel_link"]) or None,
            "video_title": cell(r, cm["video_title"]) or None,
            "video_link": cell(r, cm["video_link"]) or None,
            "video_date": cell(r, cm["video_date"]) or None,
            "evidence_type": cell(r, cm["evidence_type"]) or None,
            "repeat_count": to_int(cell(r, cm["repeat_count"])),
            "spending_signal": sig,
            "in_brands_tab": cell(r, cm["in_brands_tab"]) or None,
            "rep_status": cell(r, cm["rep_status"]) or None,
            "rep_name": cell(r, cm["rep_name"]) or None,
            "rep_title": cell(r, cm["rep_title"]) or None,
            "rep_email": cell(r, cm["rep_email"]) or None,
            "rep_linkedin": cell(r, cm["rep_linkedin"]) or None,
            "rep_source_url": cell(r, cm["rep_source_url"]) or None,
            "rep_truth_status": cell(r, cm["rep_truth_status"]) or None,
            "notes": cell(r, cm["notes"]) or None,
        })
    return out


def _parse_brands_catalog(brand_rows, contact_rows, bfc_entries, over, today):
    """Build full Brand catalog combining Brands tab + Contacts reps + Brands from Creators evidence."""
    bh, bd = _rows_to_dicts(brand_rows or [])
    ch, cd = _rows_to_dicts(contact_rows or [])
    bcm = colmap(bh, COLUMNS, over)
    ccm = colmap(ch, COLUMNS, over)

    # Index contacts by normalized brand key
    reps_by_brand = {}
    for idx, r in enumerate(cd, start=2):
        bname = cell(r, ccm["brand"])
        if not bname:
            continue
        bk = _norm_compact(bname) or bname.lower()
        pri_raw = cell(r, ccm["priority"])
        pri = pri_raw if pri_raw in ("P1", "P2", "P3", "Avoid") else ("Untagged" if not pri_raw else pri_raw)
        truth = cell(r, ccm["truth"]) or None
        rep = {
            "id": f"contact:{idx}",
            "brand": bname,
            "name": cell(r, ccm["contact_name"]) or None,
            "title": cell(r, ccm["title"]) or None,
            "priority": pri,
            "email": cell(r, ccm["email"]) or None,
            "linkedin": _normalize_url(cell(r, ccm["linkedin"])) or (cell(r, ccm["linkedin"]) or None),
            "route": cell(r, ccm["route"]) or None,
            "truth": truth,
            "verified": _is_verified_truth(truth),
            "source": cell(r, ccm["source"]) or None,
            "outreach_status": cell(r, ccm["status"]) or "Not started",
            "outreach_inbox": (cell(r, ccm["inbox"]) or "").lower() or None,
            "touch": to_int(cell(r, ccm["touch"])),
            "last_email": iso(parse_date(cell(r, ccm["last_email"]), today)),
            "next_followup": iso(parse_date(cell(r, ccm["next_followup"]), today)),
            "followup_flag": cell(r, ccm["followup_flag"]) or None,
            "dnc": truthy(cell(r, ccm["dnc"])),
            "notes": cell(r, ccm["notes"]) or None,
        }
        reps_by_brand.setdefault(bk, []).append(rep)

    # Index BFC evidence by normalized brand key
    bfc_by_brand = {}
    for e in bfc_entries:
        bk = _norm_compact(e["brand"])
        if bk:
            bfc_by_brand.setdefault(bk, []).append(e)

    brands = []
    seen_keys = set()
    for i, r in enumerate(bd, start=2):
        name = cell(r, bcm["brand"])
        if not name:
            continue
        bk = _norm_compact(name) or f"row{i}"
        seen_keys.add(bk)
        website = cell(r, bcm["website"]) or None
        reps = list(reps_by_brand.get(bk) or [])
        reps.sort(key=lambda x: (_PRI_RANK.get(x["priority"], 9), not x["verified"], not bool(x["email"]), (x["name"] or "").lower()))

        evs = list(bfc_by_brand.get(bk) or [])
        best_sig = None
        best_sig_rank = 0
        for ev in evs:
            s = ev.get("spending_signal")
            rk = _SIGNAL_RANK.get((s or "").lower(), 0)
            if rk > best_sig_rank:
                best_sig_rank = rk
                best_sig = s

        p1_n = sum(1 for x in reps if x["priority"] == "P1")
        p2_n = sum(1 for x in reps if x["priority"] == "P2")
        p3_n = sum(1 for x in reps if x["priority"] == "P3")
        vp1_n = sum(1 for x in reps if x["priority"] == "P1" and x["verified"])
        vp23_n = sum(1 for x in reps if x["priority"] in ("P2", "P3") and x["verified"])
        vany_n = sum(1 for x in reps if x["verified"] and x["priority"] in ("P1", "P2", "P3"))
        if vp1_n > 0:
            readiness = "Verified P1"
        elif vp23_n > 0:
            readiness = "Verified P2/P3"
        elif (p1_n + p2_n + p3_n) > 0:
            readiness = "Unverified rep"
        else:
            readiness = "No rep"

        pri_raw = cell(r, bcm["priority"])
        pri = pri_raw if pri_raw in ("P1", "P2", "P3", "Avoid") else (pri_raw or "Untagged")

        brands.append({
            "id": f"brand:{i}",
            "row": i,
            "norm_key": bk,
            "name": name,
            "website": website,
            "website_url": _normalize_url(website),
            "category": cell(r, bcm["category"]) or None,
            "category_group": cell(r, bcm["category_group"]) or None,
            "products": cell(r, bcm["products"]) or None,
            "creators_fit": cell(r, bcm["creators_fit"]) or None,
            "universal": cell(r, bcm["universal"]) or None,
            "why_qualified": cell(r, bcm["why_qualified"]) or None,
            "best_contact": cell(r, bcm["best_contact"]) or None,
            "best_contact_title": cell(r, bcm["best_contact_title"]) or None,
            "priority": pri,
            "public_email_route": cell(r, bcm["route"]) or None,
            "sponsored_creators": cell(r, bcm["sponsored_creators"]) or None,
            "creators_worked_with": cell(r, bcm["creators_worked_with"]) or None,
            "video_links": cell(r, bcm["video_links"]) or None,
            "outreach_rank": cell(r, bcm["outreach_rank"]) or None,
            "outreach_status": cell(r, bcm["outreach_status_best"]) or None,
            "spending_signal": best_sig,
            "evidence_count": len(evs),
            "evidence": [
                {
                    "creator": e.get("creator"),
                    "video_title": e.get("video_title"),
                    "video_link": e.get("video_link"),
                    "video_date": e.get("video_date"),
                    "evidence_type": e.get("evidence_type"),
                    "repeat_count": e.get("repeat_count"),
                    "spending_signal": e.get("spending_signal"),
                    "product_shown": e.get("product_shown"),
                }
                for e in evs[:12]
            ],
            "reps": reps,
            "rep_counts": {"P1": p1_n, "P2": p2_n, "P3": p3_n, "total": len(reps),
                           "verified_p1": vp1_n, "verified_any": vany_n},
            "rep_readiness": readiness,
            "linked_creators": [],
        })
    return brands


def cross_link_creators_and_brands(creators_catalog, brands_catalog, bfc_entries):
    """Auto-link Creators <-> Brands across Creators.Promoted brands, Brands.Creators worked with,
    Brands.Sponsored creators, and Brands from Creators."""
    creator_by_key = {}
    for c in creators_catalog:
        keys = set()
        for raw in (c.get("name"), c.get("ima_display_name"), c.get("handle")):
            k = _norm_compact(raw)
            if k and len(k) >= 3:
                keys.add(k)
        # Also handle from channel_tag URL like youtube.com/@chrisfix
        for raw in (c.get("channel_tag"), c.get("channel_link"), c.get("channel_url")):
            m = re.search(r"@([A-Za-z0-9._-]+)", str(raw or ""))
            if m:
                k = _norm_compact(m.group(1))
                if k and len(k) >= 3:
                    keys.add(k)
        for k in keys:
            creator_by_key.setdefault(k, c)

    brand_by_key = {}
    for b in brands_catalog:
        keys = set()
        k1 = _norm_compact(b.get("name"))
        if k1 and len(k1) >= 2:
            keys.add(k1)
        if b.get("website"):
            k2 = _norm_compact(b.get("website"))
            if k2 and len(k2) >= 3:
                keys.add(k2)
        for k in keys:
            brand_by_key.setdefault(k, b)

    c_links = {c["id"]: {} for c in creators_catalog}
    b_links = {b["id"]: {} for b in brands_catalog}

    def add_pair(c, b, source):
        if c and b:
            c_links[c["id"]].setdefault(b["id"], {
                "name": b["name"],
                "brand_id": b["id"],
                "spending_signal": b.get("spending_signal"),
                "category_group": b.get("category_group"),
                "rep_readiness": b.get("rep_readiness"),
                "source": source,
            })
            b_links[b["id"]].setdefault(c["id"], {
                "name": c["name"],
                "creator_id": c["id"],
                "niche": c.get("niche"),
                "vertical": c.get("vertical"),
                "subscribers": c.get("subscribers"),
                "avg_views": c.get("avg_views"),
                "channel_url": c.get("channel_url"),
                "source": source,
            })

    # 1. Creators.Promoted brands -> match Brands
    for c in creators_catalog:
        for tok in _split_tokens(c.get("promoted_brands_raw")):
            k = _norm_compact(tok)
            if not k:
                continue
            b = brand_by_key.get(k)
            if not b and len(k) >= 4:
                # Substring fallback for domain-like tokens e.g. redtigercam -> redtiger
                for bk, bcand in brand_by_key.items():
                    if len(bk) >= 5 and (bk in k or k in bk):
                        b = bcand
                        break
            if b:
                add_pair(c, b, "creator_promoted")
            else:
                # Skip raw @handle tags (e.g. @dannyzee, @hungrymindsart) that aren't matched sponsors
                if str(tok).strip().startswith("@"):
                    continue
                # Keep unlinked promoted brand token (without fabricating a brand_id)
                uk = "raw:" + k
                c_links[c["id"]].setdefault(uk, {
                    "name": tok,
                    "brand_id": None,
                    "spending_signal": None,
                    "category_group": None,
                    "rep_readiness": None,
                    "source": "creator_promoted",
                })

    # 2. Brands.Creators worked with & Sponsored creators -> match Creators
    for b in brands_catalog:
        for field in ("creators_worked_with", "sponsored_creators"):
            for tok in _split_tokens(b.get(field)):
                k = _norm_compact(tok)
                if not k:
                    continue
                c = creator_by_key.get(k)
                if c:
                    add_pair(c, b, field)

    # 3. Brands from Creators tab -> link Brand <-> Creator
    for ev in bfc_entries:
        bk = _norm_compact(ev.get("brand"))
        b = brand_by_key.get(bk)
        c = None
        for cand in (ev.get("creator"), ev.get("creator_channel_link")):
            if not cand:
                continue
            m = re.search(r"@([A-Za-z0-9._-]+)", str(cand))
            ck = _norm_compact(m.group(1) if m else cand)
            if ck and ck in creator_by_key:
                c = creator_by_key[ck]
                break
        if c and b:
            add_pair(c, b, "brands_from_creators")

    linked_pairs = 0
    for c in creators_catalog:
        items = list(c_links[c["id"]].values())
        items.sort(key=lambda x: (x["brand_id"] is None, x["name"].lower()))
        c["linked_brands"] = items
        linked_pairs += sum(1 for x in items if x["brand_id"])

    for b in brands_catalog:
        items = list(b_links[b["id"]].values())
        items.sort(key=lambda x: x["name"].lower())
        b["linked_creators"] = items

    return {
        "creators_with_linked_brands": sum(1 for c in creators_catalog if any(x["brand_id"] for x in c["linked_brands"])),
        "brands_with_linked_creators": sum(1 for b in brands_catalog if b["linked_creators"]),
        "total_matched_links": linked_pairs,
    }


def _log_rows(rows, today):
    headers, data = _rows_to_dicts(rows)
    cm = colmap(headers, LOG_COLUMNS)
    out = []
    for i, r in enumerate(data, start=2):
        d = parse_date(cell(r, cm["date"]), today)
        if not d:
            continue
        kid = None
        for k in ("creator_id", "contact_key"):
            idx = cm.get(k)
            if idx is not None and _n(headers[idx]) in (_n("Creator ID"), _n("Contact key")):
                kid = cell(r, idx) or kid
        out.append({"date": iso(d), "inbox": (cell(r, cm["inbox"]) or "").lower() or None,
                    "name": cell(r, cm["name"]) or None, "type": cell(r, cm["type"]) or "Initial",
                    "touch": to_int(cell(r, cm["touch"])), "subject": cell(r, cm["subject"]) or None,
                    "key": kid or None, "cta": (cell(r, cm.get("cta")) or "").strip().upper() or None,
                    "order": i})
    return out


def _settings(rows):
    """Settings tab: daily cap, max touches, cadence waits and the INBOXES table. All optional."""
    out = {"daily_cap": None, "max_touches": None, "gaps": [], "inboxes": []}
    mode = None
    for r in rows:
        a, b = cell(r, 0), cell(r, 1)
        an = _n(a)
        if an == "daily cap per inbox":
            out["daily_cap"] = to_int(b)
        elif an in ("max touches per creator", "max touches per contact"):
            out["max_touches"] = to_int(b)
        elif an.startswith("follow up cadence"):
            mode = "gaps"
        elif an == "inboxes":
            mode = "inboxes"
        elif mode == "gaps" and re.fullmatch(r"\d+", a.strip() or "x"):
            out["gaps"].append(to_int(b))
        elif mode == "inboxes" and "@" in a:
            if "inbound" not in _n(b) and "n a" != _n(b):
                out["inboxes"].append({"email": a.strip().lower(), "cap": to_int(b), "role": cell(r, 2)})
        elif mode == "inboxes" and not a and not b and not cell(r, 2):
            pass
    return out


def hygiene_creators(tasks, cm_has):
    dup = {}
    for t in tasks:
        if t.get("channel_id"):
            dup[t["channel_id"]] = dup.get(t["channel_id"], 0) + 1
    contacted = [t for t in tasks if t["stage"] not in ("New", "Prospect") and not t["closed"]]
    items = [
        ("Missing email", sum(1 for t in tasks if not t["emails"]), "Check"),
        ("Missing channel ID", sum(1 for t in tasks if not t.get("channel_id")), "Check"),
        ("Duplicate channel IDs", sum(c - 1 for c in dup.values() if c > 1), "Check"),
        ("Contacted, no inbox assigned", sum(1 for t in contacted if not t.get("inbox")), "Check"),
        ("Conflict or stale data", sum(1 for t in tasks if (t.get("truth") or "").lower() in ("conflict", "stale")), "Check"),
        ("Channels inactive (60+ days)", sum(1 for t in tasks if (t.get("days_since_upload") or 0) >= 60), "Check"),
        ("Do-Not-Contact (info)", sum(1 for t in tasks if t.get("dnc")), "Info"),
    ]
    return [{"check": n, "count": c, "status": "Info" if s == "Info" else ("OK" if c == 0 else "Check")} for n, c, s in items]


def _brand_book(brand_rows, contact_rows, over):
    bh, bd = _rows_to_dicts(brand_rows or [])
    ch, cd = _rows_to_dicts(contact_rows or [])
    bcm = colmap(bh, COLUMNS, over)
    ccm = colmap(ch, COLUMNS, over)
    pri = lambda v: v if v in ("P1", "P2", "P3", "Avoid") else ("Untagged" if not v else v)
    cp, ct, bp, groups, p1 = {}, {}, {}, {}, []
    for r in cd:
        p = pri(cell(r, ccm["priority"]))
        cp[p] = cp.get(p, 0) + 1
        tr = cell(r, ccm["truth"]) or "Untagged"
        ct[tr] = ct.get(tr, 0) + 1
        if p == "P1":
            p1.append({"brand": cell(r, ccm["brand"]), "name": cell(r, ccm["contact_name"]),
                       "title": cell(r, ccm["title"]), "email": cell(r, ccm["email"]) or None,
                       "route": cell(r, ccm["route"]) or None, "truth": cell(r, ccm["truth"]) or None,
                       "source": cell(r, ccm["source"]) or None})
    for r in bd:
        p = pri(cell(r, bcm["priority"]))
        bp[p] = bp.get(p, 0) + 1
        g = cell(r, bcm["category_group"])
        if g:
            groups[g] = groups.get(g, 0) + 1
    for k in ("P1", "P2", "P3", "Avoid", "Untagged"):
        cp.setdefault(k, 0)
        bp.setdefault(k, 0)
    p1.sort(key=lambda x: ((x["truth"] or "") in ("Conflict", "Stale", "Left company"), x["brand"].lower()))
    return {"available": bool(brand_rows or contact_rows),
            "totals": {"brands": len(bd), "contacts": len(cd), "brands_with_p1": bp.get("P1", 0)},
            "contacts_by_priority": cp, "contacts_by_truth": ct, "brands_by_priority": bp,
            "brands_by_group": dict(sorted(groups.items(), key=lambda x: -x[1])), "p1": p1}


def build_payload(cache, cfg, tz=None):
    sc = sheet_cfg(cfg)
    over = sc["columns"]
    today = datetime.now(tz).date() if tz else date.today()
    sheets = cache.get("sheets") or {}
    cr = (sheets.get("creators") or {}).get("tabs", {})
    br = (sheets.get("brands") or {}).get("tabs", {})
    rows = lambda tabs, role: (tabs.get(role) or {}).get("rows") or []

    tasks, creator_cm, _ = _person_rows(rows(cr, "creators"), over, "creator", today)
    brand_tasks, brand_tracking = [], {"present": False, "tab": None, "columns": [], "log": False}
    for role in ("contacts", "brands"):
        rws = rows(br, role)
        if not rws:
            continue
        h = rws[0]
        if col(h, COLUMNS["status"]) is not None:
            bt, bcm, _ = _person_rows(rws, over, "brand", today)
            brand_tasks = bt
            found = [k for k in ("status", "inbox", "touch", "last_email", "next_followup", "followup_flag", "dnc") if bcm.get(k) is not None]
            brand_tracking = {"present": True, "tab": (br.get(role) or {}).get("title"), "columns": found, "log": False}
            break
    logs = []
    creator_log = _log_rows(rows(cr, "log"), today)
    for r in creator_log:
        r["kind"] = "creator"
    brand_log = _log_rows(rows(br, "log"), today) if br.get("log") else []
    for r in brand_log:
        r["kind"] = "brand"
    brand_tracking["log"] = bool(br.get("log"))
    logs = creator_log + brand_log
    settings = _settings(rows(cr, "settings"))
    bsettings = _settings(rows(br, "settings")) if br.get("settings") else None
    if bsettings:
        if settings.get("daily_cap") is None and bsettings.get("daily_cap") is not None:
            settings["daily_cap"] = bsettings["daily_cap"]
        if settings.get("max_touches") is None and bsettings.get("max_touches") is not None:
            settings["max_touches"] = bsettings["max_touches"]
        if not settings.get("gaps") and bsettings.get("gaps"):
            settings["gaps"] = list(bsettings["gaps"])
        if bsettings.get("inboxes"):
            have = {i["email"] for i in settings["inboxes"]}
            settings["inboxes"] += [i for i in bsettings["inboxes"] if i["email"] not in have]

    book = _brand_book(rows(br, "brands"), rows(br, "contacts"), over)
    book["tracking"] = brand_tracking

    creators_catalog = _parse_creators_catalog(rows(cr, "creators"), over, today)
    bfc_entries = _parse_bfc_rows(rows(br, "brands_from_creators"))
    brands_catalog = _parse_brands_catalog(rows(br, "brands"), rows(br, "contacts"), bfc_entries, over, today)
    cross_link_stats = cross_link_creators_and_brands(creators_catalog, brands_catalog, bfc_entries)

    hyg = {"creators": hygiene_creators(tasks, creator_cm)}
    cc = book["contacts_by_truth"]
    hyg["brands"] = [
        {"check": "Contacts with Conflict or Stale truth status", "count": cc.get("Conflict", 0) + cc.get("Stale", 0),
         "status": "Check" if (cc.get("Conflict", 0) + cc.get("Stale", 0)) else "OK"},
        {"check": "Contacts who left the company", "count": cc.get("Left company", 0),
         "status": "Check" if cc.get("Left company", 0) else "OK"},
        {"check": "Contacts with no priority tag", "count": book["contacts_by_priority"].get("Untagged", 0),
         "status": "Check" if book["contacts_by_priority"].get("Untagged", 0) else "OK"},
    ]
    if brand_tracking["present"]:
        bc = [t for t in brand_tasks if t["stage"] not in ("New", "Prospect") and not t["closed"]]
        hyg["brands"].append({"check": "Contacted, no inbox assigned", "count": sum(1 for t in bc if not t.get("inbox")),
                              "status": "Check" if any(not t.get("inbox") for t in bc) else "OK"})
        started = [t for t in brand_tasks if (t.get("status") or "").strip().lower() not in ("", "not started")]
        hyg["brands"].append({"check": "Missing email (started contacts)", "count": sum(1 for t in started if not t["emails"]),
                              "status": "Check" if any(not t["emails"] for t in started) else "OK"})
        hyg["brands"].append({"check": "Do-Not-Contact (info)", "count": sum(1 for t in brand_tasks if t.get("dnc")), "status": "Info"})
    return {
        "ok": True, "source": "sheets", "tasks": tasks + brand_tasks, "lists": [],
        "log_sends": logs, "settings": settings, "brand_book": book, "hygiene": hyg,
        "creators_catalog": creators_catalog,
        "brands_catalog": brands_catalog,
        "cross_link_stats": cross_link_stats,
        "tracking": {"brands": brand_tracking,
                     "creators": {"columns": [k for k in ("status", "inbox", "touch", "last_email", "next_followup", "followup_flag", "dnc") if creator_cm.get(k) is not None]}},
        "as_of": cache.get("at"), "via": cache.get("via"),
        "counts": {"creators": len(tasks), "brand_tasks": len(brand_tasks), "log_rows": len(logs),
                   "brands": book["totals"]["brands"], "brand_contacts": book["totals"]["contacts"],
                   "bfc_rows": len(bfc_entries)},
        "closed_count": sum(1 for t in tasks + brand_tasks if t["closed"]),
        "closed_tasks": [],
    }


# ---------- status / test ----------
def status(cfg):
    sc = sheet_cfg(cfg)
    cache = read_cache()
    email = service_account_email(cfg)
    base = {"service_account": email, "key_path": str(((cfg.get("sources") or {}).get("sheets") or {}).get("key_path") or DEFAULT_KEY),
            "key_present": bool(email), "ids": sc["ids"], "min_refresh_minutes": sc["min_refresh_minutes"],
            "cached_at": cache.get("at"), "via": cache.get("via")}
    errs = cache.get("errors") or {}
    if not sc["enabled"]:
        return {**base, "state": "off", "detail": "Off"}
    if not email:
        snap = f" Showing a saved snapshot from {cache.get('at')}." if cache.get("sheets") else ""
        return {**base, "state": "not_connected",
                "detail": "Not connected. Add the service account key in Settings, then share both sheets with its email as Viewer." + snap}
    if cache.get("via") == "api" and not errs:
        return {**base, "state": "connected", "detail": f"Connected as {email}. Last live read {cache.get('at')}."}
    if errs:
        return {**base, "state": "error", "detail": "; ".join(f"{k}: {v}" for k, v in errs.items())}
    return {**base, "state": "idle", "detail": f"Key found for {email}. Press Sync now to read the sheets."}


def test(cfg):
    """Cheap connectivity test: titles only, one request per sheet."""
    sc = sheet_cfg(cfg)
    sess = _session(cfg)
    out = {}
    for which in ("creators", "brands"):
        r = _get(sess, f"{API}/{sc['ids'][which]}", {"fields": "properties.title,sheets.properties.title"})
        out[which] = {"ok": r.status_code == 200,
                      "title": (r.json().get("properties") or {}).get("title") if r.status_code == 200 else None,
                      "tabs": [s["properties"]["title"] for s in r.json().get("sheets", [])] if r.status_code == 200 else [],
                      "error": None if r.status_code == 200 else _explain(r)}
    return out
