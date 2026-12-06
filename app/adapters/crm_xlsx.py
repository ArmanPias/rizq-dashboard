"""CRM adapter: reads the Rizq Creation CRM workbook (Creators, Brands, Outreach Log, Deals).

Columns are found by header name, so moving a column does not break it. Formula cells have no
cached values (the workbook is written by scripts), so they are ignored and the engine computes
last contact / next follow-up itself.
"""
from pathlib import Path
import openpyxl
from ..util import clean, iso, num, text, emails_in

NAME = "CRM workbook"


def _headers(ws):
    hdr = {}
    for i, c in enumerate(next(ws.iter_rows(min_row=1, max_row=1, values_only=True), ()), start=0):
        if c:
            hdr[str(c).strip().lower()] = i
    return hdr


def _col(hdr, *names, default=None):
    for n in names:
        n = n.lower()
        if n in hdr:
            return hdr[n]
        for h, i in hdr.items():
            if h.startswith(n):
                return i
    return default


def _get(row, idx):
    if idx is None or idx >= len(row):
        return None
    return row[idx]


def _sheet(wb, *names):
    lower = {s.lower(): s for s in wb.sheetnames}
    for n in names:
        if n.lower() in lower:
            return wb[lower[n.lower()]]
    return None


def parse_workbook(path):
    path = Path(path)
    wb = openpyxl.load_workbook(path, data_only=False, read_only=True)
    out = {"creators": [], "brands": [], "log": [], "deals": [], "settings": {}, "file": str(path),
           "tabs": wb.sheetnames}

    ws = _sheet(wb, "Lists")
    if ws is not None:
        for r in ws.iter_rows(min_row=2, max_row=40, values_only=True):
            k, v = _get(r, 15), _get(r, 16)   # P Setting / Q Value
            if isinstance(k, str) and isinstance(v, (int, float)):
                kl = k.lower()
                if "interval" in kl:
                    out["settings"]["followup_interval_days"] = v
                elif "cut" in kl:
                    out["settings"]["agency_cut"] = v

    ws = _sheet(wb, "Creators")
    if ws is not None:
        h = _headers(ws)
        c = {k: _col(h, *names) for k, names in {
            "name": ["creator"], "stage": ["stage"], "fu": ["follow-up #"], "step": ["sequence step"],
            "reply": ["reply status"], "manual": ["last contact (manual)"],
            "override": ["next follow-up (override)"], "gate": ["gate passed"], "score": ["research score"],
            "sub": ["sub-niche"], "email": ["email"], "video_email": ["video email"],
            "other": ["other emails"], "display": ["display name"], "tier": ["tier"],
            "subs": ["subscribers"], "poc": ["point of contact"], "link": ["youtube channel link"],
        }.items()}
        for i, r in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
            name = text(_get(r, c["name"]))
            if not name:
                continue
            emails = []
            for k in ("email", "video_email", "other"):
                for e in emails_in(_get(r, c[k])):
                    if e not in emails:
                        emails.append(e)
            gate = clean(_get(r, c["gate"]))
            out["creators"].append({
                "row": i, "name": name, "stage": text(_get(r, c["stage"])) or "Prospect",
                "followup_num": num(_get(r, c["fu"])), "seq_step": text(_get(r, c["step"])),
                "reply_status": text(_get(r, c["reply"])),
                "last_contact_manual": iso(_get(r, c["manual"])),
                "next_override": iso(_get(r, c["override"])),
                "gate_passed": gate is True or str(gate).upper() == "TRUE",
                "research_score": num(_get(r, c["score"])), "sub_niche": text(_get(r, c["sub"])),
                "email": emails[0] if emails else None, "emails": emails,
                "display_name": text(_get(r, c["display"])), "tier": text(_get(r, c["tier"])),
                "subscribers": num(_get(r, c["subs"])), "link": text(_get(r, c["link"])),
            })

    ws = _sheet(wb, "Brands")
    if ws is not None:
        h = _headers(ws)
        c = {k: _col(h, *names) for k, names in {
            "brand": ["brand"], "contact": ["contact name"], "type": ["row type"], "stage": ["stage"],
            "fu": ["follow-up #"], "step": ["sequence step"], "reply": ["reply status"],
            "pitched": ["date pitched"], "manual": ["last contact (manual)"],
            "override": ["next follow-up (override)"], "category": ["category"], "title": ["title"],
            "email": ["email"], "site": ["brand website"],
        }.items()}
        for i, r in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
            brand, contact = text(_get(r, c["brand"])), text(_get(r, c["contact"]))
            if not brand and not contact:
                continue
            emails = emails_in(_get(r, c["email"]))
            out["brands"].append({
                "row": i, "brand": brand, "contact": contact,
                "row_type": text(_get(r, c["type"])) or ("Contact" if contact else "Brand"),
                "stage": text(_get(r, c["stage"])) or "Prospect",
                "followup_num": num(_get(r, c["fu"])), "seq_step": text(_get(r, c["step"])),
                "reply_status": text(_get(r, c["reply"])), "date_pitched": iso(_get(r, c["pitched"])),
                "last_contact_manual": iso(_get(r, c["manual"])),
                "next_override": iso(_get(r, c["override"])),
                "category": text(_get(r, c["category"])), "title": text(_get(r, c["title"])),
                "email": emails[0] if emails else None, "emails": emails,
                "website": text(_get(r, c["site"])),
            })

    ws = _sheet(wb, "Outreach Log")
    if ws is not None:
        h = _headers(ws)
        c = {k: _col(h, *names) for k, names in {
            "date": ["date"], "contact": ["contact"], "type": ["type"],
            "dir": ["email (sent/received)", "sent/received", "direction"], "step": ["sequence step"],
            "subject": ["subject"], "outcome": ["outcome"], "by": ["logged by"],
            "email": ["contact email"], "notes": ["notes"],
        }.items()}
        for i, r in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
            d, contact = iso(_get(r, c["date"])), text(_get(r, c["contact"]))
            if not d or not contact:
                continue
            direction = (text(_get(r, c["dir"])) or "Sent").lower()
            out["log"].append({
                "row": i, "date": d, "contact": contact, "type": text(_get(r, c["type"])),
                "direction": "received" if direction.startswith("rec") else "sent",
                "step": text(_get(r, c["step"])), "subject": text(_get(r, c["subject"])),
                "outcome": text(_get(r, c["outcome"])), "logged_by": text(_get(r, c["by"])),
                "contact_email": (emails_in(_get(r, c["email"])) or [None])[0],
                "notes": text(_get(r, c["notes"])),
            })

    ws = _sheet(wb, "Deals")
    if ws is not None:
        h = _headers(ws)
        c = {k: _col(h, *names) for k, names in {
            "brand": ["brand"], "creators": ["creators"], "price": ["creator price"],
            "cut": ["torch cut", "agency cut", "rizq cut", "cut"], "total": ["brand total"],
            "brief": ["brief"], "deadline": ["deadline"], "usage": ["usage rights"],
            "delivered": ["delivered"], "payment": ["payment status"], "stage": ["stage"],
        }.items()}
        for i, r in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
            brand = text(_get(r, c["brand"]))
            if not brand:
                continue
            out["deals"].append({
                "row": i, "brand": brand, "creators": text(_get(r, c["creators"])),
                "creator_price": num(_get(r, c["price"])), "cut": num(_get(r, c["cut"])),
                "brand_total": num(_get(r, c["total"])), "brief": text(_get(r, c["brief"])),
                "deadline": iso(_get(r, c["deadline"])), "usage": text(_get(r, c["usage"])),
                "delivered": text(_get(r, c["delivered"])), "payment": text(_get(r, c["payment"])),
                "stage": text(_get(r, c["stage"])),
            })
    wb.close()
    return out


def _path(cfg):
    """Configured path, or else the newest .xlsx dropped in the crm/ folder."""
    from ..config import resolve, ROOT
    p = resolve(cfg["sources"]["crm_xlsx"].get("path"))
    if p and p.exists():
        return p
    found = sorted((ROOT / "crm").glob("*.xlsx"), key=lambda f: f.stat().st_mtime, reverse=True)
    found = [f for f in found if not f.name.startswith("~$")]
    return found[0] if found else p


def status(cfg):
    src = cfg["sources"]["crm_xlsx"]
    p = _path(cfg)
    if not src.get("enabled"):
        return {"state": "off", "detail": "Turned off"}
    if not p or not p.exists():
        return {"state": "error", "detail": f"Workbook not found: {src.get('path')}"}
    return {"state": "connected", "detail": str(p)}


def fetch(cfg):
    p = _path(cfg)
    if not p or not p.exists():
        raise FileNotFoundError(f"CRM workbook not found: {p}")
    return parse_workbook(p)
