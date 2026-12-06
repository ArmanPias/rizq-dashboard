"""Optional Google Sheet CRM source (off by default). Same tab layout as the workbook.

mode "export_url": a link that downloads the sheet as .xlsx, e.g.
    https://docs.google.com/spreadsheets/d/<ID>/export?format=xlsx   (sheet shared "anyone with link")
    or a File > Share > Publish to web link with output=xlsx.
mode "service_account": a service-account JSON key + the sheet ID; share the sheet with the
    service account's email (Viewer). Uses the Drive API export with a read-only scope.
"""
import requests
from ..config import CACHE_DIR, resolve
from .crm_xlsx import parse_workbook

NAME = "Google Sheet CRM"
DRIVE_SCOPE = "https://www.googleapis.com/auth/drive.readonly"


def status(cfg):
    s = cfg["sources"]["gsheet"]
    if not s.get("enabled"):
        return {"state": "off", "detail": "Off. When on, it replaces the workbook as the CRM."}
    if s.get("mode") == "service_account":
        p = resolve(s.get("service_account_json"))
        if not s.get("sheet_id"):
            return {"state": "error", "detail": "Sheet ID missing"}
        if not p or not p.exists():
            return {"state": "error", "detail": f"Service-account JSON not found: {s.get('service_account_json')}"}
        return {"state": "connected", "detail": f"Service account, sheet {s['sheet_id']}"}
    if not s.get("export_url"):
        return {"state": "error", "detail": "Export URL missing"}
    return {"state": "connected", "detail": "Export URL"}


def fetch(cfg):
    s = cfg["sources"]["gsheet"]
    dest = CACHE_DIR / "gsheet.xlsx"
    if s.get("mode") == "service_account":
        from google.oauth2 import service_account
        from google.auth.transport.requests import AuthorizedSession
        creds = service_account.Credentials.from_service_account_file(
            str(resolve(s["service_account_json"])), scopes=[DRIVE_SCOPE])
        sess = AuthorizedSession(creds)
        url = (f"https://www.googleapis.com/drive/v3/files/{s['sheet_id']}/export"
               "?mimeType=application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        r = sess.get(url, timeout=60)
    else:
        r = requests.get(s["export_url"], timeout=60, allow_redirects=True)
    r.raise_for_status()
    if not r.content.startswith(b"PK"):
        raise ValueError("Download is not an .xlsx file. Check the sheet is shared and the link ends in format=xlsx.")
    dest.write_bytes(r.content)
    data = parse_workbook(dest)
    data["file"] = "Google Sheet"
    return data
