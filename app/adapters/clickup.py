"""ClickUp adapter (read-only). Free plan includes the API.

The token lives only in the local .env as CLICKUP_API_TOKEN (paste it in Settings, or
set the env var). It is never written to config.json, the repo, or API responses.

When no list IDs are set, lists are auto-discovered from the workspace. List or folder
names containing creator/influencer, brand, deal or outreach/activity are mapped to a
type. If a Rizq Creation folder or space is present, only those lists are used (so older
research/outreach lists in other spaces are not mixed into a clean-slate dashboard).
Empty lists are fine. Tasks that match a CRM row by email or name fill in gaps;
unmatched creator/brand tasks are added as contacts. Deal tasks are added to the deals
tab. Outreach/activity-log tasks are counted but not turned into contacts.

The dashboard never creates or changes anything in ClickUp.
"""
import os
import re
import tempfile
import requests

from ..util import emails_in
from ..config import ROOT

NAME = "ClickUp"
API = "https://api.clickup.com/api/v2"
ENV_KEY = "CLICKUP_API_TOKEN"

# List/folder/space names that are research inboxes or ClickUp templates, not CRM lists.
_SKIP = ("cluster", "scaping", "scrape", "scraping", "get started")
_SKIP_EXACT = ("project 1", "project 2")

# Extra status names seen in Arman's workspace, merged with config.clickup_status_map.
STATUS_DEFAULTS = {
    "to do": "Prospect", "todo": "Prospect", "backlog": "Prospect",
    "not contacted": "Prospect", "prospect": "Prospect", "research brands": "Prospect",
    "drafted": "Prospect", "reach out / drafted": "Prospect", "planning": "Prospect",
    "need review": "Prospect", "need to reach": "Prospect", "qualified": "Prospect",
    "contacted": "Contacted", "reached out": "Contacted", "initial email sent": "Contacted",
    "follow up": "Contacted", "fu1": "Contacted", "fu2": "Contacted", "fu3": "Contacted",
    "fu4": "Contacted", "final one": "Contacted", "never replied": "Contacted",
    "first follow-up pending": "Contacted", "second follow-up pending": "Contacted",
    "third follow-up pending": "Contacted", "fourth follow-up pending": "Contacted",
    "in progress": "In conversation", "in coverstion": "In conversation",
    "in conversation": "In conversation", "works with ma": "In conversation",
    "negotiating": "Negotiating", "developing contract": "Negotiating",
    "contract": "Negotiating", "looking for influncers": "Negotiating",
    "deal": "Deal", "locked": "Deal", "lock $$🤝": "Deal", "🤝 deal 🤝": "Deal",
    "launching campaign": "Deal", "campaign complete": "Deal", "active campaign": "Deal",
    "active partner agency": "Lost", "not interested": "Lost", "went cold": "Lost",
    "not now": "Lost", "stopped": "Lost", "cancelled": "Lost",
}


def _norm(s):
    return (s or "").strip().lower()


def _token():
    return os.environ.get(ENV_KEY, "").strip()


def token_set():
    return bool(_token())


def classify_list(name, folder="", space=""):
    """Return 'creator', 'brand', 'deal', 'outreach', or None if this list should be ignored."""
    n, f, sp = _norm(name), _norm(folder), _norm(space)
    blob = " ".join((n, f, sp))
    if any(k in blob for k in _SKIP) or n in _SKIP_EXACT:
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
    """Prefer lists in a Rizq Creation folder/space when any exist."""
    classified = [c for c in candidates if c.get("type")]
    rizq = [c for c in classified if is_rizq(c.get("folder"), c.get("space"))]
    return rizq if rizq else classified


def map_stage(status, typ="creator", smap=None):
    """Map a ClickUp status name to a CRM pipeline stage."""
    s = _norm(status)
    merged = dict(STATUS_DEFAULTS)
    merged.update({_norm(k): v for k, v in (smap or {}).items()})
    if typ == "deal":
        if s in ("complete", "done", "closed") or "lock" in s or "deal" in s or "campaign" in s:
            return "Deal"
        if s in merged and merged[s] in ("Lost", "Deal", "Negotiating", "In conversation"):
            return merged[s]
        if any(k in s for k in ("not interested", "went cold", "not now", "stopped", "cancel")):
            return "Lost"
        return "Negotiating"
    if s in merged:
        return merged[s]
    if "lock" in s or "deal" in s or "campaign" in s:
        return "Deal"
    if any(k in s for k in ("not interested", "went cold", "not now", "stopped", "cancel")):
        return "Lost"
    if "negotiat" in s or "contract" in s:
        return "Negotiating"
    if "conversation" in s or "coverstion" in s:
        return "In conversation"
    if s.startswith("fu") or "follow" in s or "contacted" in s or "reached out" in s \
            or "email sent" in s or "final" in s or "never replied" in s:
        return "Contacted"
    return "Prospect"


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
    """Remove the token from .env and the process environment."""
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
    """Validate a personal token against ClickUp, then save it to the local .env only."""
    token = (token or "").strip()
    if not token:
        raise ValueError("Paste a ClickUp API token first")
    if any(c in token for c in "\n\r\t") or len(token) < 10:
        raise ValueError("That doesn't look like a ClickUp token")
    if not token.startswith("pk_"):
        raise ValueError("ClickUp personal tokens start with pk_. Get one from ClickUp > Settings > Apps.")
    r = requests.get(f"{API}/user", headers={"Authorization": token}, timeout=20)
    if r.status_code >= 400:
        raise ValueError("ClickUp rejected that token. Check you copied the whole personal API token.")
    username = (r.json().get("user") or {}).get("username") or "ok"
    _write_env_token(token)
    os.environ[ENV_KEY] = token
    return username


def _get(path, token=None, params=None, timeout=30):
    r = requests.get(API + path, headers={"Authorization": token or _token()},
                     params=params or {}, timeout=timeout)
    r.raise_for_status()
    return r.json()


def test(cfg=None):
    r = _get("/user")
    return (r.get("user") or {}).get("username")


def discover_lists(token=None):
    """Walk every space (read-only) and return classified list dicts (used + others)."""
    token = token or _token()
    found = []
    teams = _get("/team", token).get("teams") or []
    for team in teams:
        spaces = _get(f"/team/{team['id']}/space", token, {"archived": "false"}).get("spaces") or []
        for sp in spaces:
            folders = _get(f"/space/{sp['id']}/folder", token, {"archived": "false"}).get("folders") or []
            for fo in folders:
                lists = _get(f"/folder/{fo['id']}/list", token, {"archived": "false"}).get("lists") or []
                for li in lists:
                    found.append(_list_row(li, fo.get("name"), sp.get("name")))
            loose = _get(f"/space/{sp['id']}/list", token, {"archived": "false"}).get("lists") or []
            for li in loose:
                found.append(_list_row(li, "", sp.get("name")))
    used = pick_lists(found)
    used_ids = {c["id"] for c in used}
    others = [c for c in found if c.get("type") and c["id"] not in used_ids]
    skipped = [c for c in found if not c.get("type")]
    return used, others, skipped


def _list_row(li, folder, space):
    name = li.get("name") or ""
    typ = classify_list(name, folder, space)
    count = li.get("task_count")
    try:
        count = int(count) if count is not None else 0
    except (TypeError, ValueError):
        count = 0
    return {
        "id": str(li.get("id") or ""),
        "name": name,
        "type": typ,
        "folder": folder or "",
        "space": space or "",
        "task_count": count,
    }


def resolve_lists(cfg, discovered=None):
    """Lists to pull: explicit Settings IDs, otherwise auto-discovered.

    `discovered` is (used, others, skipped) from discover_lists(); pass it in tests to skip the API.
    """
    s = (cfg or {}).get("sources", {}).get("clickup") or {}
    configured = [l for l in (s.get("lists") or []) if str(l.get("id") or "").strip()]
    auto = s.get("auto_discover", True)
    if discovered is None and (auto or configured):
        found, others, skipped = discover_lists()
    elif discovered is None:
        found, others, skipped = [], [], []
    else:
        found, others, skipped = discovered
    inventory = list(found) + list(others) + list(skipped)
    by_id = {d["id"]: d for d in inventory if d.get("id")}
    if configured:
        used = []
        for l in configured:
            lid = str(l["id"]).strip()
            typ = l.get("type") or (by_id.get(lid) or {}).get("type") or "creator"
            row = dict(by_id.get(lid) or {"id": lid, "name": lid, "folder": "", "space": "", "task_count": None})
            row["type"] = typ
            row["source"] = "config"
            used.append(row)
        used_ids = {u["id"] for u in used}
        others = [c for c in found + others if c["id"] not in used_ids]
        return used, others, skipped
    if not auto:
        return [], others, skipped
    used = []
    for row in found:
        row = dict(row)
        row["source"] = "auto"
        used.append(row)
    return used, others, skipped


def status(cfg):
    s = cfg["sources"]["clickup"]
    if not s.get("enabled"):
        return {"state": "off", "detail": "Off (optional)", "token_set": token_set()}
    if not token_set():
        return {"state": "not_connected", "token_set": False,
                "detail": "Add a ClickUp API token in Settings (ClickUp > avatar > Settings > Apps > API Token)."}
    try:
        used, others, _skipped = resolve_lists(cfg)
        n_tasks = sum(int(l["task_count"] or 0) for l in used)
        names = ", ".join(
            (l.get("folder") + "/" if l.get("folder") else "") + (l.get("name") or l["id"])
            for l in used
        ) or "no matching lists"
        if not used:
            detail = "ClickUp connected, no matching lists yet. Add list IDs in Settings or create Creators/Brands/Deals lists."
        else:
            detail = f"ClickUp connected, {n_tasks} task{'s' if n_tasks != 1 else ''} from {len(used)} list{'s' if len(used) != 1 else ''} ({names})"
        return {
            "state": "connected", "token_set": True, "detail": detail,
            "tasks": n_tasks, "auto_discover": s.get("auto_discover", True),
            "lists": used, "other_lists": others,
        }
    except Exception as e:
        # Never include request headers or token-like strings in the detail.
        msg = re.sub(r"pk_[A-Za-z0-9]+", "pk_…", str(e))
        return {"state": "error", "token_set": True, "detail": f"ClickUp error: {msg}"}


def fetch(cfg):
    s = cfg["sources"]["clickup"]
    smap = {k.lower(): v for k, v in cfg.get("clickup_status_map", {}).items()}
    used, others, _skipped = resolve_lists(cfg)
    tasks = []
    for lst in used:
        lid, ltype = lst["id"], lst.get("type") or "creator"
        if not lid:
            continue
        page, fetched = 0, 0
        while True:
            data = _get(f"/list/{lid}/task", params={
                "page": page, "include_closed": "true", "subtasks": "true",
            }, timeout=60)
            batch = data.get("tasks") or []
            for t in batch:
                tasks.append(_task_row(t, lid, ltype, smap))
            fetched += len(batch)
            if len(batch) < 100 or data.get("last_page"):
                break
            page += 1
        lst["task_count"] = fetched
    return {"tasks": tasks, "lists": used, "other_lists": others,
            "auto_discover": s.get("auto_discover", True)}


def _task_row(t, lid, ltype, smap):
    emails = []
    fields = {}
    for f in t.get("custom_fields") or []:
        name = f.get("name") or ""
        val = f.get("value")
        fields[name] = val
        if "email" in name.lower():
            emails += emails_in(val)
    st = (t.get("status") or {}).get("status", "")
    return {
        "id": t.get("id"), "name": t.get("name"), "type": ltype, "list_id": lid,
        "status": st, "stage": map_stage(st, ltype, smap),
        "emails": emails, "url": t.get("url"),
        "due_date": t.get("due_date"),
    }
