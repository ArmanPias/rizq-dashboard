"""Google Sheets adapter (read-only). Source of truth from Dec 8, 2026.

Two sheets, read with the Sheets API v4 `values:batchGet`, one request per sheet for all tabs,
authenticated with a service account JSON key that lives only on this computer
(credentials/service-account.json by default, or the path set in Settings). The key is never
printed, returned by the API, cached, or committed.

  Creators sheet: Creators, Outreach Log, Settings
  Brands sheet:   Brands, Contacts, and (when it exists) Status/Outreach columns + Outreach Log

Columns are found by header name (case/punctuation-insensitive) and every one may be missing.
Next Follow-up Date, Touch # and the Follow-up flag are the sheet's own formulas: they are read,
never recomputed. Results are cached in data-cache/sheets-cache.json and live reads happen at most
every `min_refresh_minutes` (default 5).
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
    "brands": {"brands": "Brands", "contacts": "Contacts", "log": "Outreach Log", "settings": "Settings"},
}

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
    # brand sheet
    "brand": ["Brand"],
    "contact_name": ["Contact name", "Contact"],
    "title": ["Title"],
    "route": ["Route / notes", "Public email / route"],
    "source": ["Source"],
    "category_group": ["Category group"],
    "best_contact": ["Best contact"],
    "website": ["Website"],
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
    Headers containing a word from `skip` are ignored (e.g. the Brands roll-up "Outreach status (best)")."""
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
    return str(row[i]).strip()


# ---------- value parsing ----------
_DATE_FORMATS = ("%b %d, %Y %I:%M %p", "%b %d, %Y", "%B %d, %Y", "%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y",
                 "%a, %b %d, %Y", "%a %b %d, %Y", "%d %b %Y", "%b %d", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S")


def parse_date(v, today=None):
    v = str(v or "").strip()
    if not v:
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
    """One batchGet for every wanted tab that exists. `want` = {role: tab title}; optional tabs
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
        # A tab was renamed since we cached titles: refresh them once and retry.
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
        t = {
            "id": f"{kind}:{i}", "row": i, "name": name, "type": kind,
            # A blank outreach status on a brand contact means "not started", not New.
            "status": status or ("Not started" if kind == "brand" else "New"),
            "stage": _status_stage(status or "New"), "emails": emails,
            "url": cell(r, cm["channel_link"]) if kind == "creator" else cell(r, cm["website"]),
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
            "closed": closed, "channel_id": cell(r, cm["channel_id"]) or None,
            "days_since_upload": to_int(cell(r, cm["days_since_upload"])),
            "notes": cell(r, cm["notes"]) or None,
        }
        tasks.append(t)
    return tasks, cm, headers


def _log_rows(rows, today):
    headers, data = _rows_to_dicts(rows)
    cm = colmap(headers, LOG_COLUMNS)
    out = []
    for i, r in enumerate(data, start=2):
        d = parse_date(cell(r, cm["date"]), today)
        if not d:
            continue
        # Creator ID (creators) or Contact key (brands); guarded because a bare "Contact" header
        # would otherwise prefix-match "Contact key".
        kid = None
        for k in ("creator_id", "contact_key"):
            i = cm.get(k)
            if i is not None and _n(headers[i]) in (_n("Creator ID"), _n("Contact key")):
                kid = cell(r, i) or kid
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
            # "n/a (inbound only)" marks an inbox that does no outreach: leave it out.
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
    # Brand outreach tracking (Status, Outreach Inbox, Touch #, dates, Outreach Log) is detected by
    # header name on Contacts first (one row per person), then Brands. Absent columns are fine.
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
    if bsettings and bsettings.get("inboxes"):
        have = {i["email"] for i in settings["inboxes"]}
        settings["inboxes"] += [i for i in bsettings["inboxes"] if i["email"] not in have]
    book = _brand_book(rows(br, "brands"), rows(br, "contacts"), over)
    book["tracking"] = brand_tracking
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
        "tracking": {"brands": brand_tracking,
                     "creators": {"columns": [k for k in ("status", "inbox", "touch", "last_email", "next_followup", "followup_flag", "dnc") if creator_cm.get(k) is not None]}},
        "as_of": cache.get("at"), "via": cache.get("via"),
        "counts": {"creators": len(tasks), "brand_tasks": len(brand_tasks), "log_rows": len(logs),
                   "brands": book["totals"]["brands"], "brand_contacts": book["totals"]["contacts"]},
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
