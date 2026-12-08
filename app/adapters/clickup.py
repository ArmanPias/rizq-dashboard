"""ClickUp adapter: RETIRED on Dec 8, 2026 (Arman). The dashboard reads Google Sheets and makes NO ClickUp
API calls. Every network function below now refuses. Only the pure helpers (stage/field mapping) remain,
used by tests and the sheets stage mapping.

Previous description: ClickUp adapter (read-only). Source of truth: Team Space > Rizq Creation folder only.

Lists (Crew Manager, Dec 6 2026):
  Creators 901423439770, Brands 901423439771, Deals 901423439772, Activity Log 901423439773
Older lists are being archived and are never pulled. The dashboard never writes to ClickUp.

The token lives only in the local .env as CLICKUP_API_TOKEN. It is never written to
config.json, the repo, or API responses.
"""
import json, os, re, tempfile, time
from datetime import datetime, timezone

import requests

from ..util import emails_in
from ..config import ROOT, CACHE_DIR
from ..stages import normalize_stage, is_closed_status

NAME = "ClickUp (retired)"
RETIRED = True
API = "https://api.clickup.com/api/v2"
ENV_KEY = "CLICKUP_API_TOKEN"
CACHE_FILE = CACHE_DIR / "clickup-cache.json"

# Canonical lists — the only source. Folder id is recorded for docs, not walked at runtime.
RIZQ_FOLDER = {"id": "901415387103", "name": "Rizq Creation", "space": "Team Space"}
RIZQ_LISTS = [
    {"id": "901423439770", "name": "Creators", "type": "creator",
     "folder": "Rizq Creation", "space": "Team Space"},
    {"id": "901423439771", "name": "Brands", "type": "brand",
     "folder": "Rizq Creation", "space": "Team Space"},
    {"id": "901423439772", "name": "Deals", "type": "deal",
     "folder": "Rizq Creation", "space": "Team Space"},
    {"id": "901423439773", "name": "Activity Log", "type": "outreach",
     "folder": "Rizq Creation", "space": "Team Space"},
]

# Default custom-field name candidates. Crew Manager has not posted field names yet;
# once they do, set clickup_fields in config.json (exact names win, these remain fallbacks).
DEFAULT_FIELDS = {
    "creator": {
        "email": ["Email", "Notes and othere Emails", "Video email", "Alt emails"],
        "sub_niche": ["Sub-niche", "Content sub-niche", "Niche", "Category"],
        "trade": ["Trade", "Sub-niche", "Content sub-niche"],
        "touch_num": ["Touch #", "Touch number", "Touches", "Touch"],
        "last_contact": ["Last Email Date", "Last email date", "Last Email", "Last contact", "Last contacted", "Date contacted"],
        "next_followup": ["Next Follow-up Date", "Next follow-up date", "Next Follow-up", "Next follow-up", "Next follow up", "Follow-up date"],
        "personalization": ["Personalization", "Personalization line", "Opener", "Custom line"],
        "email_verified": ["Verified email", "Email verified", "Verified"],
        "found_date": ["Date found", "Found date", "Added"],
        "draft": ["Draft", "Draft ready", "Drafted"],
    },
    "brand": {
        "email": ["Email", "Notes and othere Emails"],
        "category": ["Category", "Brand CTG", "Trade"],
        "company": ["Brand", "Company", "Brand Name"],
        "trade": ["Trade", "Category", "Brand CTG"],
        "touch_num": ["Touch #", "Touch number", "Touches", "Touch"],
        "last_contact": ["Last Email Date", "Last email date", "Last Email", "Last contact", "Last contacted", "Date pitched", "Date contacted"],
        "next_followup": ["Next Follow-up Date", "Next follow-up date", "Next Follow-up", "Next follow-up", "Next follow up"],
        "personalization": ["Personalization", "Personalization line", "Opener", "Custom line"],
        "email_verified": ["Verified email", "Email verified", "Verified"],
        "found_date": ["Date found", "Found date", "Added"],
        "draft": ["Draft", "Draft ready", "Drafted"],
    },
    "deal": {
        "brand": ["Brand", "Brand Name", "Company"],
        "creators": ["Creators", "Creator"],
        "creator_price": ["Creator price", "Lock Rate", "Price"],
        "cut": ["Agency cut", "Cut"],
        "brand_total": ["Brand total", "Value", "Deal value", "Total"],
        "deadline": ["Deadline", "Due", "Due date"],
        "delivered": ["Delivered"],
        "payment": ["Payment", "Paid"],
        "brief": ["Brief"],
        "usage": ["Usage"],
    },
    "outreach": {
        "date": ["Date", "Sent", "Contact date", "Activity date"],
        "direction": ["Direction", "Type"],
        "contact": ["Contact", "Name", "Creator", "Brand"],
        "contact_email": ["Email", "Contact email"],
        "subject": ["Subject"],
        "step": ["Step", "Follow-up"],
        "bounce": ["Bounce", "Bounced", "Bounce status"],
    },
}


def _norm(s):
    return (s or "").strip().lower()


def _token():
    return os.environ.get(ENV_KEY, "").strip()


def token_set():
    return bool(_token())


def classify_list(name, folder="", space=""):
    """Kept for tests and any future override lists. Live pulls use RIZQ_LISTS only."""
    n, f, sp = _norm(name), _norm(folder), _norm(space)
    if any(k in " ".join((n, f, sp)) for k in ("cluster", "scaping", "scrape", "scraping", "get started")):
        return None
    if n in ("project 1", "project 2"):
        return None

    def typ(s):
        if any(k in s for k in ("creator", "influencer", "influncer")):
            return "creator"
        if "deal" in s:
            return "deal"
        if "outreach" in s or "activity log" in s or s == "activity":
            return "outreach"
        if "brand" in s:
            return "brand"
        return None

    return typ(n) or typ(f) or typ(sp)


def is_rizq(folder="", space=""):
    return "rizq" in _norm(folder) or "rizq" in _norm(space)


def pick_lists(candidates):
    """Only lists in the Rizq Creation folder/space. Never fall back to archived lists."""
    return [c for c in candidates if c.get("type") and is_rizq(c.get("folder"), c.get("space"))]


def map_stage(status, typ="creator", smap=None):
    return normalize_stage(status, typ, smap)


def field_map(cfg, typ):
    """Merge defaults with config.clickup_fields[typ] (config names come first)."""
    out = {k: list(v) for k, v in (DEFAULT_FIELDS.get(typ) or {}).items()}
    over = ((cfg or {}).get("clickup_fields") or {}).get(typ) or {}
    for k, v in over.items():
        names = [v] if isinstance(v, str) else list(v or [])
        # configured names first, then defaults not already listed
        seen = {_norm(n) for n in names}
        out[k] = names + [n for n in (out.get(k) or []) if _norm(n) not in seen]
    return out


def pick_field(fields, names):
    """Return the first non-empty custom field whose name matches (exact, then contains)."""
    if not fields or not names:
        return None
    if isinstance(names, str):
        names = [names]
    want = [_norm(n) for n in names if n]
    items = fields.items() if isinstance(fields, dict) else []
    exact, fuzzy = {}, []
    for name, val in items:
        if val in (None, "", [], {}):
            continue
        plain = _plain_cf(val)
        if plain in (None, ""):
            continue
        key = _norm(name)
        exact[key] = plain
        fuzzy.append((key, plain))
    for w in want:
        if w in exact:
            return exact[w]
    for w in want:
        for key, plain in fuzzy:
            if w and (w in key or key in w):
                return plain
    return None


def _plain_cf(val):
    """Turn a ClickUp custom-field value into a useful scalar (no option-id dumps)."""
    if val is None or val == "":
        return None
    if isinstance(val, (int, float, bool)):
        return val
    if isinstance(val, str):
        return val.strip() or None
    if isinstance(val, dict):
        for k in ("value", "name", "email", "url", "formatted"):
            if val.get(k) not in (None, ""):
                return _plain_cf(val[k])
        return None
    if isinstance(val, list):
        parts = [str(_plain_cf(x)) for x in val if _plain_cf(x) not in (None, "")]
        return ", ".join(parts) or None
    return str(val)


def _ms_or_iso(val):
    """ClickUp dates are often millisecond timestamps."""
    if val in (None, ""):
        return None
    if isinstance(val, (int, float)) or (isinstance(val, str) and val.isdigit()):
        try:
            ms = int(val)
            if ms > 1e12:
                ms //= 1  # already ms
            elif ms > 1e9:
                ms *= 1000
            else:
                return None
            return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).isoformat(timespec="seconds")
        except (ValueError, OverflowError, OSError):
            return None
    if isinstance(val, str):
        return val.strip() or None
    return None


def _write_env_token(token):
    """Set or replace CLICKUP_API_TOKEN in the local .env. Never prints the value."""
    path = ROOT / ".env"
    lines = path.read_text().splitlines() if path.exists() else []
    out, found = [], False
    for line in lines:
        key = line.split("=", 1)[0].strip() if "=" in line and not line.lstrip().startswith("#") else ""
        if key == ENV_KEY:
            out.append(f"{ENV_KEY}={token}")
            found = True
        else:
            out.append(line)
    if not found:
        if out and out[-1] != "":
            out.append("")
        out.append(f"{ENV_KEY}={token}")
    data = "\n".join(out) + "\n"
    fd, tmp = tempfile.mkstemp(prefix=".env.", suffix=".tmp", dir=str(ROOT))
    try:
        os.write(fd, data.encode())
        os.close(fd)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
        os.chmod(path, 0o600)
    except Exception:
        try:
            os.close(fd)
        except Exception:
            pass
        try:
            os.unlink(tmp)
        except Exception:
            pass
        raise


def clear_token():
    path = ROOT / ".env"
    if path.exists():
        lines = []
        for line in path.read_text().splitlines():
            key = line.split("=", 1)[0].strip() if "=" in line and not line.lstrip().startswith("#") else ""
            if key == ENV_KEY:
                lines.append(f"{ENV_KEY}=")
            else:
                lines.append(line)
        path.write_text("\n".join(lines) + "\n")
        os.chmod(path, 0o600)
    os.environ.pop(ENV_KEY, None)
    os.environ[ENV_KEY] = ""


def set_token(token):
    token = (token or "").strip()
    if not token:
        raise ValueError("Paste a ClickUp API token first")
    if any(c in token for c in "\n\r\t") or len(token) < 10:
        raise ValueError("That doesn't look like a ClickUp token")
    if not token.startswith("pk_"):
        raise ValueError("ClickUp personal tokens start with pk_. Get one from ClickUp > Settings > Apps.")
    raise RuntimeError("ClickUp is retired: the dashboard reads Google Sheets.")
    r = requests.get(f"{API}/user", headers={"Authorization": token}, timeout=20)
    if r.status_code >= 400:
        raise ValueError("ClickUp rejected that token. Check you copied the whole personal API token.")
    username = (r.json().get("user") or {}).get("username") or "ok"
    _write_env_token(token)
    os.environ[ENV_KEY] = token
    return username


def _get(path, token=None, params=None, timeout=30):
    raise RuntimeError("ClickUp is retired: the dashboard reads Google Sheets.")
    """GET with a few retries on 429. Never logs the Authorization header."""
    last = None
    for attempt in range(5):
        r = requests.get(API + path, headers={"Authorization": token or _token()},
                         params=params or {}, timeout=timeout)
        if r.status_code in (429, 502, 503, 504):
            wait = r.headers.get("Retry-After")
            try:
                wait = int(float(wait))
            except (TypeError, ValueError):
                wait = 2 ** attempt
            time.sleep(min(max(wait, 1), 30))
            last = r
            continue
        r.raise_for_status()
        return r.json()
    if last is not None:
        last.raise_for_status()
    raise RuntimeError("ClickUp rate limit: too many retries")


def test(cfg=None):
    raise RuntimeError("ClickUp is retired.")
    r = _get("/user")
    return (r.get("user") or {}).get("username")


def resolve_lists(cfg, discovered=None):
    """Always the Rizq Creation lists, unless Settings names a non-empty override.

    `discovered` is ignored for the default path (we do not walk the workspace).
    It is still accepted so older tests can pass a stub.
    """
    s = (cfg or {}).get("sources", {}).get("clickup") or {}
    configured = [l for l in (s.get("lists") or []) if str(l.get("id") or "").strip()]
    base = [dict(x) for x in RIZQ_LISTS]
    by_id = {x["id"]: x for x in base}
    if configured:
        used = []
        for l in configured:
            lid = str(l["id"]).strip()
            row = dict(by_id.get(lid) or {"id": lid, "name": l.get("name") or lid,
                                          "folder": "", "space": "", "task_count": None})
            row["type"] = l.get("type") or row.get("type") or classify_list(row.get("name"), row.get("folder"), row.get("space")) or "creator"
            row["source"] = "config"
            used.append(row)
        return used, [], []
    for row in base:
        row["source"] = "rizq"
        row.setdefault("task_count", None)
    return base, [], []


def _load_cache():
    try:
        if CACHE_FILE.exists():
            return json.loads(CACHE_FILE.read_text())
    except Exception:
        return {}
    return {}


def _save_cache(payload):
    try:
        CACHE_DIR.mkdir(exist_ok=True)
        tmp = CACHE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, default=str))
        os.replace(tmp, CACHE_FILE)
    except Exception:
        pass


def status(cfg):
    return {"state": "retired", "detail": "ClickUp is retired. The dashboard reads Google Sheets."}
    s = cfg["sources"]["clickup"]
    if not s.get("enabled"):
        return {"state": "off", "detail": "Off", "token_set": token_set()}
    if not token_set():
        return {"state": "not_connected", "token_set": False,
                "detail": "Add a ClickUp API token in Settings (ClickUp > avatar > Settings > Apps > API Token)."}
    used, _, _ = resolve_lists(cfg)
    cache = _load_cache()
    cached_lists = {str(l.get("id")): l for l in (cache.get("lists") or [])}
    for lst in used:
        lst.setdefault("task_count", None)
        hit = cached_lists.get(lst["id"])
        if hit and hit.get("task_count") is not None:
            lst["task_count"] = hit["task_count"]
    n_tasks = sum(int(l.get("task_count") or 0) for l in used)
    names = ", ".join((l.get("folder") + "/" if l.get("folder") else "") + (l.get("name") or l["id"]) for l in used)
    if cache.get("at"):
        detail = f"ClickUp connected, {n_tasks} task{'s' if n_tasks != 1 else ''} from {len(used)} list{'s' if len(used) != 1 else ''} ({names})"
    else:
        detail = f"ClickUp connected to Rizq Creation ({names}). Press Get Report to sync."
    closed = cache.get("closed_count") or 0
    out = {
        "state": "connected", "token_set": True, "detail": detail,
        "tasks": n_tasks if cache else None, "lists": used, "other_lists": [],
        "folder": RIZQ_FOLDER["name"], "cached_at": cache.get("at"),
        "closed_count": closed,
    }
    if closed:
        out["detail"] += f" · warning: {closed} task(s) in Closed (should be empty; counted as Lost)"
    return out


def fetch(cfg):
    raise RuntimeError("ClickUp is retired.")
    """Pull only the four Rizq Creation lists. Empty lists are a successful zero, not an error."""
    smap = {k.lower(): v for k, v in (cfg.get("clickup_status_map") or {}).items()}
    used, _, _ = resolve_lists(cfg)
    tasks, closed, closed_items, list_errors = [], 0, [], []
    for lst in used:
        lid, ltype = lst["id"], lst.get("type") or "creator"
        fmap = field_map(cfg, "outreach" if ltype in ("outreach", "activity") else ltype)
        page, fetched = 0, 0
        try:
            while True:
                data = _get(f"/list/{lid}/task", params={
                    "page": page, "include_closed": "true", "subtasks": "true",
                }, timeout=60)
                batch = data.get("tasks") or []
                for t in batch:
                    row = _task_row(t, lid, ltype, smap, fmap)
                    tasks.append(row)
                    if is_closed_status(row.get("status")):
                        closed += 1
                        closed_items.append({"id": row.get("id"), "name": row.get("name"),
                                             "list": lst.get("name"), "type": ltype})
                fetched += len(batch)
                if len(batch) < 100 or data.get("last_page"):
                    break
                page += 1
            lst["task_count"] = fetched
            lst["ok"] = True
        except Exception as e:
            msg = re.sub(r"pk_[A-Za-z0-9]+", "pk_…", str(e))
            lst["ok"] = False
            lst["error"] = msg
            lst.setdefault("task_count", None)
            list_errors.append({"list": lst.get("name") or lid, "error": msg})
    if list_errors and len(list_errors) == len(used):
        raise RuntimeError("ClickUp unreachable: " + "; ".join(e["list"] + ": " + e["error"] for e in list_errors))
    payload = {
        "ok": True, "tasks": tasks, "lists": used, "other_lists": [],
        "folder": RIZQ_FOLDER["name"], "closed_count": closed, "closed_tasks": closed_items,
        "source": "rizq_creation",
        "list_errors": list_errors,
    }
    _save_cache({"at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                 "lists": used, "closed_count": closed, "tasks": len(tasks)})
    return payload


def _task_row(t, lid, ltype, smap, fmap):
    fields = {}
    for f in t.get("custom_fields") or []:
        name = f.get("name") or ""
        val = f.get("value")
        # Resolve dropdown option ids to names when ClickUp sends the option list.
        if f.get("type") == "drop_down" and val not in (None, "") and f.get("type_config"):
            opts = {str(o.get("id")): o.get("name") for o in (f.get("type_config") or {}).get("options") or []}
            val = opts.get(str(val), val)
        fields[name] = val
    emails = []
    for key in (fmap.get("email") or fmap.get("contact_email") or []) + ["Email", "Notes and othere Emails"]:
        got = pick_field(fields, [key])
        emails += emails_in(got)
    # de-dupe, preserve order
    seen, uniq = set(), []
    for e in emails:
        el = (e or "").lower()
        if el and el not in seen:
            seen.add(el)
            uniq.append(e)
    st = (t.get("status") or {}).get("status", "")
    row = {
        "id": t.get("id"), "name": t.get("name"), "type": ltype, "list_id": lid,
        "status": st, "stage": map_stage(st, ltype, smap),
        "emails": uniq, "url": t.get("url"),
        "due_date": _ms_or_iso(t.get("due_date")),
        "date_created": _ms_or_iso(t.get("date_created")),
        "date_updated": _ms_or_iso(t.get("date_updated")),
        "fields": {k: _plain_cf(v) for k, v in fields.items() if _plain_cf(v) not in (None, "")},
        "closed": is_closed_status(st),
    }
    # Mapped convenience keys (absent fields stay None — that is expected until names are posted).
    if ltype in ("creator", "brand"):
        row["sub"] = pick_field(fields, fmap.get("sub_niche") or fmap.get("category") or [])
        row["trade"] = pick_field(fields, fmap.get("trade") or [])
        row["company"] = pick_field(fields, fmap.get("company") or [])
        row["last_contact"] = _ms_or_iso(pick_field(fields, fmap.get("last_contact") or []))
        # Prefer the named Next Follow-up Date field; due_date is only a fallback.
        row["next_followup"] = _ms_or_iso(pick_field(fields, fmap.get("next_followup") or [])) or row["due_date"]
        row["touch_num"] = _touch_num(pick_field(fields, fmap.get("touch_num") or []))
        row["personalization"] = pick_field(fields, fmap.get("personalization") or [])
        row["email_verified"] = _truthy(pick_field(fields, fmap.get("email_verified") or []))
        row["found_date"] = _ms_or_iso(pick_field(fields, fmap.get("found_date") or [])) or row["date_created"]
        row["draft"] = _truthy(pick_field(fields, fmap.get("draft") or []))
    if ltype == "deal":
        row["brand"] = pick_field(fields, fmap.get("brand") or []) or t.get("name")
        row["creators"] = pick_field(fields, fmap.get("creators") or []) or ""
        row["creator_price"] = _num(pick_field(fields, fmap.get("creator_price") or []))
        row["cut"] = _num(pick_field(fields, fmap.get("cut") or []))
        row["brand_total"] = _num(pick_field(fields, fmap.get("brand_total") or []))
        row["deadline"] = _ms_or_iso(pick_field(fields, fmap.get("deadline") or [])) or row["due_date"]
        row["delivered"] = pick_field(fields, fmap.get("delivered") or []) or ""
        row["payment"] = pick_field(fields, fmap.get("payment") or []) or ""
        row["brief"] = pick_field(fields, fmap.get("brief") or []) or ""
        row["usage"] = pick_field(fields, fmap.get("usage") or []) or ""
    if ltype in ("outreach", "activity"):
        row["log_date"] = _ms_or_iso(pick_field(fields, fmap.get("date") or [])) or row["date_updated"] or row["date_created"]
        row["direction"] = _direction(pick_field(fields, fmap.get("direction") or []))
        row["contact"] = pick_field(fields, fmap.get("contact") or []) or t.get("name")
        row["contact_email"] = pick_field(fields, fmap.get("contact_email") or [])
        row["subject"] = pick_field(fields, fmap.get("subject") or []) or t.get("name")
        row["step"] = pick_field(fields, fmap.get("step") or [])
        bounced = _truthy(pick_field(fields, fmap.get("bounce") or [])) or row["direction"] == "bounce"
        row["bounced"] = bool(bounced)
        if bounced:
            row["direction"] = "bounce"
    return row


def _truthy(v):
    """Interpret a custom-field value as a yes/no without inventing a yes."""
    if v in (None, "", [], {}):
        return None
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(v)
    s = str(v).strip().lower()
    if s in ("yes", "y", "true", "verified", "ok", "1", "done"):
        return True
    if s in ("no", "n", "false", "unverified", "0"):
        return False
    return True  # a non-empty personalization-like value is present


def _touch_num(v):
    """Parse a Touch # custom field (1, '2', 'Touch 3') without inventing a number."""
    if v in (None, ""):
        return None
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return int(v)
    m = re.search(r"(\d+)", str(v).strip())
    return int(m.group(1)) if m else None


def _num(v):
    if v in (None, ""):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).replace(",", "").replace("$", "").strip())
    except (TypeError, ValueError):
        return None


def _direction(v):
    s = _norm(v)
    if s in ("sent", "send", "outbound", "email 1", "follow-up", "follow up", "fu"):
        return "sent"
    if s in ("received", "replied", "reply", "inbound"):
        return "received"
    if s in ("bounce", "bounced", "undelivered", "failed"):
        return "bounce"
    return None  # unknown — do not invent a direction


def activity_messages(clickup, cfg=None):
    """Turn Activity Log tasks into mail-like events when a direction is known.

    Tasks with only a name and status (no direction field yet) are skipped so we
    do not invent sent/received counts.
    """
    out = []
    for t in (clickup or {}).get("tasks", []):
        if t.get("type") not in ("outreach", "activity"):
            continue
        direction = t.get("direction")
        if t.get("bounced"):
            direction = "bounce"
        if direction not in ("sent", "received", "bounce"):
            continue
        emails = emails_in(t.get("contact_email")) or list(t.get("emails") or [])
        out.append({
            "id": f"clickup-log:{t.get('id')}",
            "thread_id": None,
            "mailbox": "Activity Log",
            "direction": direction,
            "date": t.get("log_date") or t.get("date_updated") or t.get("date_created"),
            "counterpart_email": emails[0] if emails else None,
            "counterpart_name": t.get("contact") or t.get("name"),
            "subject": t.get("subject") or t.get("name") or "",
            "source": "clickup_log",
            "step": t.get("step"),
            "log_type": None,
        })
    return out
