"""Gmail adapter: any number of mailboxes, read-only (gmail.readonly). It never sends email.

Setup: credentials/credentials.json = an OAuth client of type "Desktop app" from Google Cloud.
"Add mailbox" runs Google's installed-app (loopback) flow on this computer and saves one token
per mailbox in tokens/<email>.json.
"""
import json, re, socket, threading, time, webbrowser, wsgiref.simple_server
from datetime import datetime, timezone, timedelta
from urllib.parse import parse_qs
from ..config import TOKENS_DIR, CACHE_DIR, resolve
from ..util import addr_list, first_addr

NAME = "Gmail"
SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]
_auth = {"state": "idle", "url": None, "error": None, "email": None}
_auth_lock = threading.Lock()


def _safe(email):
    return re.sub(r"[^a-z0-9@._-]", "_", email.lower())


def mailboxes():
    return sorted(p.stem for p in TOKENS_DIR.glob("*.json"))


def creds_file(cfg):
    return resolve(cfg["sources"]["gmail"].get("credentials_file") or "credentials/credentials.json")


def status(cfg):
    s = cfg["sources"]["gmail"]
    if not s.get("enabled"):
        return {"state": "off", "detail": "Turned off"}
    boxes = mailboxes()
    cf = creds_file(cfg)
    if not cf.exists():
        return {"state": "not_connected", "detail": "Not connected. Add credentials/credentials.json (see README), then Add mailbox.", "mailboxes": boxes}
    if not boxes:
        return {"state": "not_connected", "detail": "credentials.json found. No mailbox added yet.", "mailboxes": []}
    return {"state": "connected", "detail": f"{len(boxes)} mailbox(es)", "mailboxes": boxes}


def auth_status():
    with _auth_lock:
        return dict(_auth)


# ---------- OAuth (installed-app loopback flow, run in a background thread) ----------
def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def start_add_mailbox(cfg):
    from google_auth_oauthlib.flow import InstalledAppFlow
    cf = creds_file(cfg)
    if not cf.exists():
        raise FileNotFoundError("credentials/credentials.json is missing. See README: Connect Gmail.")
    with _auth_lock:
        if _auth["state"] == "waiting":
            return dict(_auth)
    flow = InstalledAppFlow.from_client_secrets_file(str(cf), scopes=SCOPES)
    port = _free_port()
    flow.redirect_uri = f"http://127.0.0.1:{port}/"
    url, _ = flow.authorization_url(access_type="offline", prompt="consent select_account",
                                    include_granted_scopes="true")
    result = {}

    def app(environ, start_response):
        result["qs"] = environ.get("QUERY_STRING", "")
        start_response("200 OK", [("Content-Type", "text/html; charset=utf-8")])
        return [b"<html><body style='font-family:Arial;padding:40px'><h2>Mailbox connected.</h2>"
                b"You can close this tab and go back to the Rizq dashboard.</body></html>"]

    class Quiet(wsgiref.simple_server.WSGIRequestHandler):
        def log_message(self, *a):
            pass

    server = wsgiref.simple_server.make_server("127.0.0.1", port, app, handler_class=Quiet)
    server.timeout = 1

    def run():
        deadline = time.time() + 300
        try:
            while "qs" not in result and time.time() < deadline:
                server.handle_request()
            if "qs" not in result:
                raise TimeoutError("Timed out waiting for Google sign-in (5 min).")
            q = parse_qs(result["qs"])
            if "error" in q:
                raise RuntimeError(q["error"][0])
            flow.fetch_token(code=q["code"][0])
            creds = flow.credentials
            from googleapiclient.discovery import build
            svc = build("gmail", "v1", credentials=creds, cache_discovery=False)
            email = svc.users().getProfile(userId="me").execute()["emailAddress"].lower()
            (TOKENS_DIR / f"{_safe(email)}.json").write_text(creds.to_json())
            with _auth_lock:
                _auth.update(state="done", email=email, error=None, url=None)
        except Exception as e:
            with _auth_lock:
                _auth.update(state="error", error=str(e), url=None)
        finally:
            server.server_close()

    with _auth_lock:
        _auth.update(state="waiting", url=url, error=None, email=None)
    threading.Thread(target=run, daemon=True).start()
    try:
        webbrowser.open(url)
    except Exception:
        pass
    return auth_status()


def remove_mailbox(email):
    p = TOKENS_DIR / f"{_safe(email)}.json"
    if p.exists():
        p.unlink()
    c = CACHE_DIR / f"gmail_{_safe(email)}.json"
    if c.exists():
        c.unlink()


# ---------- Fetch ----------
def _service(email):
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build
    path = TOKENS_DIR / f"{_safe(email)}.json"
    creds = Credentials.from_authorized_user_file(str(path), SCOPES)
    if not creds.valid and creds.refresh_token:
        creds.refresh(Request())
        path.write_text(creds.to_json())
    return build("gmail", "v1", credentials=creds, cache_discovery=False)


def _list_ids(svc, q, cap):
    ids, token = [], None
    while len(ids) < cap:
        resp = svc.users().messages().list(userId="me", q=q, maxResults=500, pageToken=token).execute()
        ids += [m["id"] for m in resp.get("messages", [])]
        token = resp.get("nextPageToken")
        if not token:
            break
    return ids[:cap]


def _to_msg(raw, mailbox):
    h = {x["name"].lower(): x["value"] for x in raw.get("payload", {}).get("headers", [])}
    labels = raw.get("labelIds", [])
    sent = "SENT" in labels
    dt = datetime.fromtimestamp(int(raw.get("internalDate", "0")) / 1000, tz=timezone.utc)
    if sent:
        to = [a for a in addr_list(h.get("to", "")) + addr_list(h.get("cc", "")) if a[1] != mailbox]
        cp_name, cp = to[0] if to else ("", "")
    else:
        cp_name, cp = first_addr(h.get("from"))
        if cp == mailbox:
            return None
    return {"id": raw["id"], "thread_id": raw.get("threadId"), "mailbox": mailbox,
            "direction": "sent" if sent else "received", "date": dt.isoformat(),
            "counterpart_email": cp or None, "counterpart_name": cp_name or None,
            "subject": h.get("subject", ""), "source": "gmail"}


def fetch_mailbox(cfg, email):
    s = cfg["sources"]["gmail"]
    days, cap = int(s.get("lookback_days", 180)), int(s.get("max_messages_per_mailbox", 3000))
    cache_path = CACHE_DIR / f"gmail_{_safe(email)}.json"
    cache = json.loads(cache_path.read_text()) if cache_path.exists() else {"messages": {}}
    svc = _service(email)
    ids = _list_ids(svc, f"in:sent newer_than:{days}d", cap)
    ids += _list_ids(svc, f"in:inbox newer_than:{days}d -category:promotions -category:social -category:forums", cap)
    known = cache["messages"]
    new = [i for i in dict.fromkeys(ids) if i not in known]
    for start in range(0, len(new), 50):
        batch = svc.new_batch_http_request()
        got = {}

        def cb(rid, resp, exc, got=got):
            if exc is None:
                got[rid] = resp
        for mid in new[start:start + 50]:
            batch.add(svc.users().messages().get(userId="me", id=mid, format="metadata",
                                                 metadataHeaders=["From", "To", "Cc", "Subject", "Date"]),
                      callback=cb, request_id=mid)
        batch.execute()
        for mid, raw in got.items():
            m = _to_msg(raw, email)
            known[mid] = m  # None = noise we keep skipping
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    cache["messages"] = {k: v for k, v in known.items() if v is None or v["date"] >= cutoff}
    cache["fetched_at"] = datetime.now(timezone.utc).isoformat()
    cache_path.write_text(json.dumps(cache))
    return [m for m in cache["messages"].values() if m]


def cached_messages(email):
    p = CACHE_DIR / f"gmail_{_safe(email)}.json"
    if not p.exists():
        return []
    return [m for m in json.loads(p.read_text()).get("messages", {}).values() if m]


def fetch(cfg):
    out, errors = [], {}
    for mb in mailboxes():
        try:
            out += fetch_mailbox(cfg, mb)
        except Exception as e:
            errors[mb] = str(e)
            out += cached_messages(mb)
    return {"messages": out, "mailboxes": mailboxes(), "errors": errors}
