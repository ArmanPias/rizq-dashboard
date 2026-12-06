"""Builds sample/sample_crm.xlsx + sample/imports/sample_mail.csv with dates relative to today.

It copies the CRM workbook as a template (never writes to the original) and adds fake creators,
brand contacts, 10 Outreach Log rows and 3 deals. If no workbook is found it builds a minimal one.
Run directly:  python -m sample.make_sample
"""
import csv, shutil
from datetime import datetime, date, timedelta, time
from pathlib import Path
from zoneinfo import ZoneInfo
import openpyxl

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OUT = HERE / "sample_crm.xlsx"
CSV_DIR = HERE / "imports"
TZ = ZoneInfo("America/New_York")
TEMPLATES = [ROOT / "crm" / "Rizq_Creation_CRM.xlsx"]

A, O1, O2 = "owner@sample-agency.test", "outreach1@sample-agency.test", "outreach2@sample-agency.test"

CREATORS = [  # name, stage, reply, sub-niche, email, gate, score
    ("Sample: Dave Fixes Trucks", "Contacted", "No reply", "Automotive mechanics", "dave@sample-trades.test", True, 82),
    ("Sample: Volt Lady Electric", "Contacted", "No reply", "Electrical", "volt@sample-trades.test", True, 77),
    ("Sample: PipeDream Plumbing", "In conversation", "Interested", "Plumbing", "pipe@sample-trades.test", True, 90),
    ("Sample: Ridge Roofing Co", "Contacted", None, "Other", "roof@sample-trades.test", True, 70),
    ("Sample: ArcWeld Andy", "Contacted", "No reply", "Welding / Fabrication", "andy@sample-trades.test", True, 65),
    ("Sample: Cool Air Tom", "Negotiating", "Interested", "HVAC", "tom@sample-trades.test", True, 88),
    ("Sample: BuildRight Bob", "Prospect", None, "Carpentry / Woodworking", "bob@sample-trades.test", True, 95),
    ("Sample: Torque Tess", "Prospect", None, "Automotive mechanics", None, True, 80),
]
BRANDS = [  # brand, contact, row type, stage, reply, category, email
    ("Sample: GripMax Tools", None, "Brand", "Contacted", None, "Tools / DIY", None),
    ("Sample: GripMax Tools", "Jenna Park", "Contact", "Contacted", "No reply", "Tools / DIY", "jenna@gripmax.test"),
    ("Sample: VoltPro Testers", None, "Brand", "In conversation", None, "Diag tools", None),
    ("Sample: VoltPro Testers", "Sam Lee", "Contact", "In conversation", "Interested", "Diag tools", "sam@voltpro.test"),
]


def bd(n, today):
    """n business days before today."""
    d = today
    while n > 0:
        d -= timedelta(days=1)
        if d.weekday() < 5:
            n -= 1
    return d


def at(d, hh, mm=0):
    return datetime.combine(d, time(hh, mm), tzinfo=TZ)


def scenario(now):
    today = now.date()
    hours_ago = lambda h: now - timedelta(hours=h)
    # (datetime, mailbox, direction, counterpart email, name, subject)
    mail = [
        (at(bd(3, today), 9, 15), O1, "sent", "dave@sample-trades.test", "Dave", "Your brake job video"),
        (at(bd(6, today), 10), O1, "sent", "volt@sample-trades.test", "Volt Lady", "Quick question about your panel videos"),
        (at(bd(3, today), 10, 5), O1, "sent", "volt@sample-trades.test", "Volt Lady", "Re: Quick question about your panel videos"),
        (at(bd(5, today), 11), O2, "sent", "pipe@sample-trades.test", "PipeDream", "Your PEX repair video"),
        (hours_ago(30), O2, "received", "pipe@sample-trades.test", "PipeDream", "Re: Your PEX repair video"),
        (hours_ago(3), O2, "sent", "roof@sample-trades.test", "Ridge Roofing", "Your metal roof tear-off"),
        (at(bd(8, today), 9), A, "sent", "tom@sample-trades.test", "Tom", "Your mini-split install"),
        (at(bd(6, today), 14), A, "received", "tom@sample-trades.test", "Tom", "Re: Your mini-split install"),
        (at(bd(5, today), 9, 30), A, "sent", "tom@sample-trades.test", "Tom", "Re: Your mini-split install"),
        (hours_ago(2), A, "received", "tom@sample-trades.test", "Tom", "Re: rates for January"),
        (at(bd(2, today), 13), A, "sent", "jenna@gripmax.test", "Jenna Park", "Trades creators for GripMax"),
        (at(bd(7, today), 10), A, "sent", "sam@voltpro.test", "Sam Lee", "VoltPro on real job sites"),
        (at(bd(6, today), 16), A, "received", "sam@voltpro.test", "Sam Lee", "Re: VoltPro on real job sites"),
        (at(bd(6, today), 17), A, "sent", "sam@voltpro.test", "Sam Lee", "Re: VoltPro on real job sites"),
        (hours_ago(1), O1, "sent", "newlead@unknowncreator.test", "New Lead", "Your shop tour video"),
        (hours_ago(5), O1, "received", "news@toolnewsletter.test", "Tool Weekly", "This week's deals"),
    ]
    # Outreach Log rows: (date, contact, type, Sent/Received, step, subject, outcome, logged by, email)
    log = [
        (bd(3, today), "Sample: Dave Fixes Trucks", "Creator", "Sent", "Email 1", "Your brake job video", None, "Outreach Specialist", "dave@sample-trades.test"),
        (bd(4, today), "Sample: ArcWeld Andy", "Creator", "Sent", "Email 1", "Your TIG welding video", None, "Outreach Specialist", "andy@sample-trades.test"),
        (bd(5, today), "Sample: PipeDream Plumbing", "Creator", "Sent", "Email 1", "Your PEX repair video", None, "Outreach Specialist", "pipe@sample-trades.test"),
        (bd(1, today), "Sample: PipeDream Plumbing", "Creator", "Received", "Replied", "Re: Your PEX repair video", "Interested", "Inbox & Ops Manager", "pipe@sample-trades.test"),
        (bd(8, today), "Sample: Cool Air Tom", "Creator", "Sent", "Email 1", "Your mini-split install", None, "Outreach Specialist", "tom@sample-trades.test"),
        (bd(6, today), "Sample: Cool Air Tom", "Creator", "Received", "Replied", "Re: Your mini-split install", "Interested", "Inbox & Ops Manager", "tom@sample-trades.test"),
        (bd(2, today), "Jenna Park", "Brand", "Sent", "Email 1", "Trades creators for GripMax", None, "Outreach Specialist", "jenna@gripmax.test"),
        (bd(7, today), "Sam Lee", "Brand", "Sent", "Email 1", "VoltPro on real job sites", None, "Outreach Specialist", "sam@voltpro.test"),
        (bd(6, today), "Sam Lee", "Brand", "Received", "Replied", "Re: VoltPro on real job sites", "Interested", "Inbox & Ops Manager", "sam@voltpro.test"),
        (today, "Sample: Ridge Roofing Co", "Creator", "Sent", "Email 1", "Your metal roof tear-off", None, "Outreach Specialist", "roof@sample-trades.test"),
    ]
    deals = [  # brand, creators, price, brief, deadline, usage, delivered, payment, stage
        ("Sample: GripMax Tools", "Sample: Cool Air Tom", 1500, "60s integration, 1 short", today + timedelta(days=10), "90 days organic", "No", "Unpaid", "In production"),
        ("Sample: VoltPro Testers", "Sample: PipeDream Plumbing", 800, "Dedicated review", today - timedelta(days=12), "30 days", "Yes", "Paid", "Paid"),
        ("Sample: VoltPro Testers", "Sample: Volt Lady Electric", 1200, "Mid-roll mention", today - timedelta(days=2), "60 days", "No", "Unpaid", "Negotiating"),
    ]
    return mail, log, deals


def _first_empty(ws, cols=(1,), start=2):
    """First row at or after the last used row in any of cols (all blank from there on)."""
    last = start - 1
    for r in range(start, ws.max_row + 1):
        if any(ws.cell(r, c).value not in (None, "") for c in cols):
            last = r
    return last + 1


def _headers(ws):
    return {str(c.value).strip().lower(): c.column for c in ws[1] if c.value}


def _set(ws, row, hdr, name, value):
    col = hdr.get(name.lower()) or next((c for h, c in hdr.items() if h.startswith(name.lower())), None)
    if col:
        ws.cell(row, col).value = value


def _minimal_workbook():
    wb = openpyxl.Workbook()
    wb.active.title = "Creators"
    wb["Creators"].append(["Creator", "YouTube channel ID", "Stage", "Follow-up #", "Sequence step", "Reply status",
                           "Last contact date", "Last contact (manual)", "Next follow-up date", "Next follow-up (override)",
                           "Gate passed", "Research score", "Sub-niche", "Personalization line", "Email"])
    wb.create_sheet("Brands").append(["Brand", "Contact name", "Row type", "Stage", "Follow-up #", "Sequence step",
                                      "Reply status", "Date pitched", "Last contact date", "Last contact (manual)",
                                      "Next follow-up date", "Next follow-up (override)", "Personalization line",
                                      "Category", "Creators used", "Last sponsored date", "Title", "Email"])
    wb.create_sheet("Outreach Log").append(["Date", "Contact", "Type", "Email (Sent/Received)", "Sequence step",
                                            "Subject", "Outcome", "Logged by", "Contact email", "Notes"])
    wb.create_sheet("Deals").append(["Brand", "Creators", "Creator price", "Agency cut (20%)", "Brand total", "Brief",
                                     "Deadline", "Usage rights", "Delivered", "Payment status", "Stage"])
    return wb


def build(now=None):
    now = now or datetime.now(TZ)
    mail, log, deals = scenario(now)
    tpl = next((p for p in TEMPLATES if p.exists()), None)
    if tpl:
        shutil.copyfile(tpl, OUT)          # the copy is edited, never the original
        wb = openpyxl.load_workbook(OUT)
    else:
        wb = _minimal_workbook()

    ws = wb["Creators"]; h = _headers(ws); r = _first_empty(ws)
    for name, stage, reply, sub, email, gate, score in CREATORS:
        _set(ws, r, h, "creator", name); _set(ws, r, h, "stage", stage); _set(ws, r, h, "reply status", reply)
        _set(ws, r, h, "sub-niche", sub); _set(ws, r, h, "email", email); _set(ws, r, h, "gate passed", gate)
        _set(ws, r, h, "research score", score)
        r += 1
    ws = wb["Brands"]; h = _headers(ws); r = _first_empty(ws, (1, 2))
    for brand, contact, rtype, stage, reply, cat, email in BRANDS:
        _set(ws, r, h, "brand", brand); _set(ws, r, h, "contact name", contact); _set(ws, r, h, "row type", rtype)
        _set(ws, r, h, "stage", stage); _set(ws, r, h, "reply status", reply); _set(ws, r, h, "category", cat)
        _set(ws, r, h, "email", email)
        r += 1
    ws = wb["Outreach Log"]; r = _first_empty(ws)
    for row in log:
        for i, v in enumerate(row, start=1):
            ws.cell(r, i).value = datetime.combine(v, time(0)) if isinstance(v, date) and not isinstance(v, datetime) else v
        r += 1
    ws = wb["Deals"]; r = _first_empty(ws)
    for brand, creators, price, brief, deadline, usage, delivered, payment, stage in deals:
        vals = {1: brand, 2: creators, 3: price, 6: brief, 7: datetime.combine(deadline, time(0)), 8: usage,
                9: delivered, 10: payment, 11: stage}
        for c, v in vals.items():
            ws.cell(r, c).value = v
        r += 1
    wb.save(OUT)

    CSV_DIR.mkdir(exist_ok=True)
    with open(CSV_DIR / "sample_mail.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["date", "mailbox", "direction", "from", "to", "subject"])
        for dt, mb, direction, email, name, subj in mail:
            frm = mb if direction == "sent" else f"{name} <{email}>"
            to = f"{name} <{email}>" if direction == "sent" else mb
            w.writerow([dt.isoformat(), mb, direction, frm, to, subj])
    return OUT


if __name__ == "__main__":
    print(build())
