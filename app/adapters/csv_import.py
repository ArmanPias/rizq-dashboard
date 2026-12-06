"""Manual import: CSV files of sent/received emails dropped in imports/ (or uploaded in Settings).

Columns (header names, case-insensitive; only date + direction + one address are required):
  date, mailbox, direction (sent/received), from, to, subject, contact, contact_email, thread_id
For a sent row the contact is the "to" address; for a received row it is the "from" address.
"""
import csv
from ..config import resolve
from ..util import iso, first_addr, addr_list

NAME = "CSV import"


def _files(cfg):
    folder = resolve(cfg["sources"]["csv_import"].get("folder") or "imports")
    return sorted(folder.glob("*.csv")) if folder and folder.exists() else []


def status(cfg):
    if not cfg["sources"]["csv_import"].get("enabled"):
        return {"state": "off", "detail": "Turned off"}
    files = _files(cfg)
    if not files:
        return {"state": "idle", "detail": "No CSV files in imports/ yet"}
    return {"state": "connected", "detail": f"{len(files)} file(s): " + ", ".join(f.name for f in files[:5])}


def parse_file(path):
    msgs = []
    with open(path, newline="", encoding="utf-8-sig") as fh:
        for i, row in enumerate(csv.DictReader(fh)):
            row = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
            d = iso(row.get("date"))
            if not d:
                continue
            direction = "received" if row.get("direction", "sent").lower().startswith("rec") else "sent"
            frm_name, frm = first_addr(row.get("from"))
            to = addr_list(row.get("to"))
            mailbox = (row.get("mailbox") or (frm if direction == "sent" else (to[0][1] if to else "")) or "csv").lower()
            if direction == "sent":
                cp_name, cp = (to[0] if to else ("", ""))
            else:
                cp_name, cp = frm_name, frm
            msgs.append({
                "id": f"csv:{path.name}:{i}", "thread_id": row.get("thread_id") or None,
                "mailbox": mailbox, "direction": direction, "date": d,
                "counterpart_email": (row.get("contact_email") or cp or "").lower() or None,
                "counterpart_name": row.get("contact") or cp_name or None,
                "subject": row.get("subject") or "", "source": "csv",
            })
    return msgs


def fetch(cfg):
    out = []
    for f in _files(cfg):
        out.extend(parse_file(f))
    return {"messages": out, "mailboxes": sorted({m["mailbox"] for m in out})}
