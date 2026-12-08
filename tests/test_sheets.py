"""Sheets adapter + report wiring, on fake rows (no network, no real data)."""
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from app import config, report
from app.adapters import sheets, clickup

TZ = ZoneInfo("America/New_York")
TODAY = datetime.now(TZ).date()
D = lambda n: (TODAY + timedelta(days=n)).isoformat()

CR_H = ["Display name", "Status", "Priority", "Outreach Inbox", "Email", "Touch #", "Last Email Date",
        "Next Follow-up Date", "Follow-up", "Do-Not-Contact", "YouTube channel ID", "Days since upload", "Date added"]
CREATORS = [CR_H,
    ["Alpha", "Contacted", "", "arman@rizqcreation.us", "a@example.test", "1", D(-4), D(-1), "Overdue", "", "UC1", "5", D(-6)],
    ["Beta", "Contacted", "", "pias@rizqcreation.us", "b@example.test", "2", D(-3), D(0), "Due today", "", "UC2", "70", D(-6)],
    ["Gamma", "Replied", "", "pias@rizqcreation.us", "c@example.test", "1", D(-3), "", "", "", "UC3", "3", D(-6)],
    ["Delta", "Contacted", "", "arman@rizqcreation.us", "d@example.test", "1", D(-3), D(-2), "Overdue", "TRUE", "UC4", "3", D(-6)],
    ["Echo", "New", "", "", "", "", "", "", "", "", "", "", D(-1)],
    ["Foxtrot", "Closed", "", "", "f@example.test", "", "", "", "", "", "UC1", "", D(-1)],
]
LOG = [["Date", "Inbox", "Creator", "Creator ID", "Touch #", "Type", "Subject", "Gmail thread link", "Logged by"],
       [D(0), "arman@rizqcreation.us", "Alpha", "UC1", "1", "Initial", "Hi", "", "x"],
       [D(-1), "arman@rizqcreation.us", "Beta", "UC2", "1", "Initial", "Hi", "", "x"]]
BRANDS = [["Brand", "Website", "Category", "Priority", "Category group"], ["Acme", "acme.test", "Gear", "P1", "Outdoor"], ["Bolt", "", "Tech", "", "Tech"]]
CONTACTS_H = ["Brand", "Contact name", "Title", "Priority", "Email", "Route / notes", "Truth status", "Source"]
CONTACTS = [CONTACTS_H, ["Acme", "Pat", "Head of Influencer", "P1", "pat@example.test", "", "Cross-checked", "x"],
            ["Acme", "Lee", "Manager", "P2", "", "form", "Conflict", "x"], ["Bolt", "Sam", "Lead", "", "", "", "Left company", "x"]]


def cache(brand_log=None, contacts=CONTACTS):
    br = {"brands": {"title": "Brands", "rows": BRANDS}, "contacts": {"title": "Contacts", "rows": contacts}}
    if brand_log:
        br["log"] = {"title": "Outreach Log", "rows": brand_log}
    return {"fetched_at": 0, "at": "x", "via": "test", "sheets": {
        "creators": {"tabs": {"creators": {"title": "Creators", "rows": CREATORS}, "log": {"title": "Outreach Log", "rows": LOG}, "settings": {"title": "Settings", "rows": []}}},
        "brands": {"tabs": br}}}


def run(c, cfg=None):
    cfg = cfg or config._merge(config.DEFAULTS, {})
    p = sheets.build_payload(c, cfg, TZ)
    assert clickup.RETIRED is True
    return p, report.compute({}, [], p, cfg, now=datetime.now(TZ))


def test_creators_and_brands():
    p, r = run(cache())
    assert p["counts"]["creators"] == 6 and p["counts"]["brands"] == 2 and p["counts"]["brand_contacts"] == 3
    bb = r["brand_book"]
    assert bb["contacts_by_priority"]["P1"] == 1 and bb["contacts_by_priority"]["Untagged"] == 1
    assert bb["contacts_by_truth"]["Left company"] == 1 and len(bb["p1"]) == 1
    assert bb["tracking"]["present"] is False  # no Status column on Contacts: handled
    assert r["meta"]["mode"] == "sheets"
    assert r["kpis"]["creators"] == 6


def test_sheet_columns_are_authoritative():
    p, r = run(cache())
    names = {x["name"] for x in r["action_items"]["followups_due"]}
    assert {"Alpha", "Beta"} <= names and "Delta" not in names  # DNC never due
    assert "Gamma" not in names  # replied: sequence stopped
    assert "Gamma" in {x["name"] for x in r["action_items"]["replied_needs_response"]}
    hyg = {h["check"]: h["count"] for h in r["hygiene"]["creators"]}
    assert hyg["Missing email"] == 1 and hyg["Duplicate channel IDs"] == 1 and hyg["Channels inactive (60+ days)"] == 1


def test_log_combined_per_inbox_cap():
    # Brand tracking on Contacts (Status + inbox) plus a brand Outreach Log: both logs count per inbox.
    ch = CONTACTS_H + ["Status", "Outreach Inbox", "Touch #", "Next Follow-up Date"]
    cts = [ch, ["Acme", "Pat", "Head", "P1", "pat@example.test", "", "", "x", "Contacted", "arman@rizqcreation.us", "1", D(-1)]]
    blog = [["Date", "Inbox", "Contact", "Touch #", "Type"], [D(0), "arman@rizqcreation.us", "Pat", "1", "Initial"], [D(0), "pias@rizqcreation.us", "Pat", "1", "Initial"]]
    p, r = run(cache(brand_log=blog, contacts=cts))
    assert p["tracking"]["brands"]["present"] and p["tracking"]["brands"]["log"]
    today = {x["inbox"]: x["sent_today"] for x in r["inbox_today"]}
    assert today["arman@rizqcreation.us"] == 2 and today["pias@rizqcreation.us"] == 1  # creator log 1 + brand log 1
    assert any(x["name"] == "Pat" for x in r["action_items"]["followups_due"])  # brand overdue uses the same logic


def test_warmup_is_neutral_and_clickup_dead():
    p, r = run(cache())
    assert r["handoffs"]["paused"] is True and r["handoffs"]["blocker"] is None
    try:
        clickup.fetch({})
        assert False
    except RuntimeError:
        pass
    assert clickup.status({})["state"] == "retired"


def test_status_without_key():
    st = sheets.status(config._merge(config.DEFAULTS, {"sources": {"sheets": {"key_path": "/nonexistent/key.json"}}}))
    assert st["state"] in ("not_connected", "off")


REAL_CONTACTS_H = ["Brand", "Contact name", "Title", "Priority", "LinkedIn", "Email", "Route / notes", "Truth status", "Source",
                   "Outreach Status", "Outreach Inbox", "Touch #", "Last Email Date", "Next Follow-up Date", "Follow-up",
                   "Do-Not-Contact", "Notes / last reply", "Contact key (auto)", "Status rank (auto)"]
REAL_BRANDS_H = ["Brand", "Website", "Category", "Products", "Creators fit", "Universal", "Why qualified", "Best contact",
                 "Best contact title", "Priority", "Public email / route", "Sponsored creators", "Category group", "Outreach status (best)"]
REAL_SETTINGS = [["Defaults"], [], ["SENDING LIMITS (defaults)"], ["Setting", "Value"],
                 ["Daily cap per inbox", "35"], ["Max touches per contact", "4"], [],
                 ["FOLLOW-UP CADENCE (defaults)"], ["After touch #", "Wait (business days)"],
                 ["1", "3"], ["2", "4"], ["3", "5"], ["4", "7"], [],
                 ["INBOXES"], ["Inbox", "Daily cap (shared, both trackers)", "Brand sends today (Initial + Follow-up)"],
                 ["arman@rizqcreation.us", "35", "0"], ["pias@rizqcreation.us", "35", "0"],
                 ["inquiry@rizqcreation.com", "n/a (inbound only)", "0"]]


def test_real_brand_headers():
    cts = [REAL_CONTACTS_H,
           ["Acme", "Pat", "Head", "P1", "", "pat@example.test", "", "Cross-checked", "x", "", "", "0", "", "", "", "", "", "k1", ""],
           ["Acme", "Lee", "Mgr", "P2", "", "", "", "Conflict", "x", "Contacted", "arman@rizqcreation.us", "1", D(-3), D(-1), "Overdue", "", "", "k2", ""],
           ["Bolt", "Sam", "Lead", "P3", "", "", "", "", "x", "Replied", "pias@rizqcreation.us", "1", D(-3), "", "", "TRUE", "", "k3", ""]]
    br = [REAL_BRANDS_H, ["Acme"] + [""] * 12 + [""], ["Bolt"] + [""] * 12 + [""]]
    c = cache(contacts=cts)
    c["sheets"]["brands"]["tabs"]["brands"]["rows"] = br
    c["sheets"]["brands"]["tabs"]["settings"] = {"title": "Settings", "rows": REAL_SETTINGS}
    c["sheets"]["brands"]["tabs"]["log"] = {"title": "Outreach Log", "rows": [["Date", "Inbox", "Contact", "Contact key", "Touch #", "Type", "Subject", "Gmail thread link", "Logged by"]]}
    p, r = run(c)
    tr = p["tracking"]["brands"]
    assert tr["present"] and tr["tab"] == "Contacts" and tr["log"]
    assert set(tr["columns"]) == {"status", "inbox", "touch", "last_email", "next_followup", "followup_flag", "dnc"}, tr
    bs = r["pipeline"]["brand_status_counts"]
    assert bs["Not started"] == 1 and bs["New"] == 0 and bs["Contacted"] == 1 and bs["Replied"] == 1, bs
    due = {x["name"] for x in r["action_items"]["followups_due"]}
    assert "Lee" in due and "Pat" not in due and "Sam" not in due  # Sam is DNC
    assert p["settings"]["max_touches"] == 4 and p["settings"]["gaps"] == [3, 4, 5, 7]
    assert [i["email"] for i in p["settings"]["inboxes"]] == ["arman@rizqcreation.us", "pias@rizqcreation.us"]
    # The Brands roll-up column "Outreach status (best)" is never taken as a contact status.
    h = REAL_BRANDS_H
    assert sheets.col(h, sheets.COLUMNS["status"], skip=("best",)) is None


def main():
    test_creators_and_brands(); test_sheet_columns_are_authoritative(); test_log_combined_per_inbox_cap()
    test_warmup_is_neutral_and_clickup_dead(); test_status_without_key()
    print("all sheets tests passed")


if __name__ == "__main__":
    main()
