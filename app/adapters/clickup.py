"""Optional ClickUp adapter (off by default). Free plan includes the API.

Put CLICKUP_API_TOKEN=pk_... in .env and add list IDs in Settings, each tagged creator or brand.
Task name -> contact name, task status -> CRM stage via clickup_status_map, and any custom field
whose name contains "email" -> contact email. The CRM workbook stays primary: ClickUp tasks that
match a CRM row by email or name only fill in gaps; unmatched tasks are added as extra contacts.
"""
import os
import requests
from ..util import emails_in

NAME = "ClickUp"
API = "https://api.clickup.com/api/v2"


def _token():
    return os.environ.get("CLICKUP_API_TOKEN", "").strip()


def status(cfg):
    s = cfg["sources"]["clickup"]
    if not s.get("enabled"):
        return {"state": "off", "detail": "Off (optional)"}
    if not _token():
        return {"state": "error", "detail": "CLICKUP_API_TOKEN missing in .env"}
    if not s.get("lists"):
        return {"state": "error", "detail": "No list IDs set"}
    return {"state": "connected", "detail": f"{len(s['lists'])} list(s)"}


def test(cfg):
    r = requests.get(f"{API}/user", headers={"Authorization": _token()}, timeout=20)
    r.raise_for_status()
    return r.json().get("user", {}).get("username")


def fetch(cfg):
    s = cfg["sources"]["clickup"]
    smap = {k.lower(): v for k, v in cfg.get("clickup_status_map", {}).items()}
    hdr = {"Authorization": _token()}
    tasks = []
    for lst in s.get("lists", []):
        lid, ltype = str(lst.get("id", "")).strip(), lst.get("type", "creator")
        if not lid:
            continue
        page = 0
        while True:
            r = requests.get(f"{API}/list/{lid}/task", headers=hdr, timeout=60,
                             params={"page": page, "include_closed": "true", "subtasks": "true"})
            r.raise_for_status()
            batch = r.json().get("tasks", [])
            for t in batch:
                emails = []
                for f in t.get("custom_fields", []):
                    if "email" in (f.get("name") or "").lower():
                        emails += emails_in(f.get("value"))
                st = (t.get("status") or {}).get("status", "")
                tasks.append({
                    "id": t.get("id"), "name": t.get("name"), "type": ltype, "list_id": lid,
                    "status": st, "stage": smap.get(st.lower(), "Prospect"),
                    "emails": emails, "url": t.get("url"),
                })
            if len(batch) < 100 or r.json().get("last_page"):
                break
            page += 1
    return {"tasks": tasks}
