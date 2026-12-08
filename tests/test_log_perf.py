"""Outreach Log: only Initial/Follow-up rows are sends; reply/bounce attribution and rates."""
from datetime import datetime
from zoneinfo import ZoneInfo

from app import config, report
from app.adapters import sheets
from tests.test_sheets import cache, D

TZ = ZoneInfo("America/New_York")
A, P = "arman@rizqcreation.us", "pias@rizqcreation.us"
H = ["Date", "Inbox", "Creator", "Creator ID", "Touch #", "Type", "Subject", "Gmail thread link", "Logged by", "CTA variant"]
BH = ["Date", "Inbox", "Contact", "Contact key", "Touch #", "Type", "Subject", "Gmail thread link", "Logged by", "CTA variant"]


def main():
    clog = [H,
            [D(-6), A, "Alpha", "UC1", "1", "Initial", "", "", "", "A"],
            [D(-3), A, "Alpha", "UC1", "2", "Follow-up", "", "", "", "B"],
            [D(-2), A, "Alpha", "UC1", "", "Reply – interested", "", "", "", ""],   # en dash -> touch 2, CTA B
            [D(-5), P, "Beta", "UC2", "1", "Initial", "", "", "", "A"],
            [D(-4), P, "Beta", "UC2", "", "Bounce", "", "", "", ""],                # -> touch 1, CTA A
            [D(-4), P, "Gamma", "UC3", "", "", "", "", "", ""],                     # blank type = send
            [D(-1), P, "Gamma", "UC3", "", "Reply - no", "", "", "", ""],
            [D(-1), P, "Delta", "UC4", "", "Opt-out", "", "", "", ""],
            [D(0), P, "Echo", "UC5", "", "Reply – not now", "", "", "", ""]]        # no earlier send
    blog = [BH,
            [D(-2), A, "Pat", "acme|pat", "1", "Initial", "", "", "", "B"],
            [D(-1), A, "Pat", "acme|pat", "", "Reply – interested", "", "", "", ""]]
    c = cache(brand_log=blog)
    c["sheets"]["creators"]["tabs"]["log"]["rows"] = clog
    p = sheets.build_payload(c, config._merge(config.DEFAULTS, {}), TZ)
    assert {r.get("key") for r in p["log_sends"]} >= {"UC1", "acme|pat"}
    assert {r.get("cta") for r in p["log_sends"]} >= {"A", "B"}
    r = report.compute({}, [], p, config._merge(config.DEFAULTS, {}), now=datetime.now(TZ))
    lp = r["log_performance"]
    o = lp["overall"]
    assert o["sends"] == 5, o          # 4 creator sends (incl. blank type) + 1 brand
    assert o["replies"] == 4 and o["positive"] == 2 and o["bounces"] == 1, o
    assert r["sheets"]["log_rows"] == 5, r["sheets"]
    t = {x["touch"]: x for x in lp["by_touch"]}
    assert t[2]["replies"] == 1 and t[2]["sends"] == 1, t
    assert t[1]["bounces"] == 1 and t[1]["replies"] == 1 and t[None]["replies"] == 1, t
    cta = {x["cta"]: x for x in lp["by_cta"]}
    assert cta["B"]["replies"] == 2 and cta["B"]["sends"] == 2, cta
    assert cta["A"]["bounces"] == 1 and cta["A"]["replies"] == 0, cta
    assert all(x["too_early"] for x in lp["by_cta"])
    assert lp["unattributed_replies"] == 1, lp
    ib = {x["inbox"]: x for x in lp["by_inbox"]}
    assert ib[A]["sends"] == 3 and ib[A]["replies"] == 2, ib
    assert ib[P]["sends"] == 2 and ib[P]["replies"] == 2 and ib[P]["bounces"] == 1, ib
    print("log performance tests passed")


if __name__ == "__main__":
    main()
