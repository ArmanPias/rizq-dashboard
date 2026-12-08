"""Run:  .venv/bin/python -m tests.test_report
Uses the sample fixture (copied workbook + fake mail CSV) with a fixed clock. Never touches the real CRM."""
import json, tempfile
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from app import config, report
from app.adapters import crm_xlsx, csv_import
from sample import make_sample

TZ = ZoneInfo("America/New_York")


def load(now):
    make_sample.build(now)
    crm = crm_xlsx.parse_workbook(make_sample.OUT)
    msgs = csv_import.parse_file(make_sample.CSV_DIR / "sample_mail.csv")
    return crm, msgs


def check_report(r):
    json.dumps(r)  # serializable
    lb = r["leaderboards"]
    for k in ["sent_total", "sent_today", "sent_7d", "received_total", "contacts_emailed", "replied_contacts",
              "need_reply", "sla_breached", "followups_due"]:
        assert lb["totals"][k] == sum(x[k] for x in lb["rows"]), k
    assert lb["cards"]["need_reply"] == lb["totals"]["need_reply"]
    return lb


def main():
    now = datetime(2026, 12, 9, 15, 0, tzinfo=TZ)  # a Wednesday
    crm, msgs = load(now)
    cfg = config._merge(config.DEFAULTS, {"cadence": dict(config.CADENCE_RIZQ)})
    r = report.compute(crm, msgs, None, cfg, now=now)
    lb = check_report(r)
    t = lb["totals"]
    # 11 CSV sends + 1 log-only send (ArcWeld); log rows that duplicate CSV mail are dropped.
    assert t["sent_total"] == 12, t
    assert t["received_total"] == 4, t
    assert r["data_notes"]["unmatched_messages"] == 1          # the newsletter
    assert r["kpis"]["replies_waiting"] == 2                   # PipeDream (30h) + Cool Air Tom (2h)
    assert r["kpis"]["sla_breached"] == 1                      # PipeDream > 24h
    w = {x["name"]: x for x in r["action_items"]["replies_waiting"]}
    assert w["Sample: PipeDream Plumbing"]["sla_breached"] and not w["Sample: Cool Air Tom"]["sla_breached"]
    assert r["kpis"]["sent_today"] == 2                         # Ridge Roofing + unknown new lead
    assert len(r["todays_log"]) == 3
    assert "Sample: Volt Lady Electric" in [x["name"] for x in r["action_items"]["sequence_done"]]  # 2 of 2 touches
    final = [x["name"] for x in r["action_items"]["final_due"]]
    assert "Sample: Dave Fixes Trucks" in final and "Sample: ArcWeld Andy" in final, final
    assert set(r["mailboxes"]) == {"Outreach Log", make_sample.A, make_sample.O1, make_sample.O2}
    p = r["pipeline"]
    assert p["open_deals"] == 2 and p["revenue_paid"] == 160 and p["revenue_unpaid"] == 540, p
    assert p["open_deal_value"] == 1800 + 1440
    assert [d["days_left"] for d in p["upcoming_deadlines"]] == [-2, 10]

    # Mailbox filter: leaderboards unchanged, other tabs narrowed.
    r2 = report.compute(crm, msgs, None, cfg, now=now, selected=[make_sample.O2])
    check_report(r2)
    assert r2["leaderboards"]["totals"] == r["leaderboards"]["totals"]
    assert r2["kpis"]["replies_waiting"] == 1 and r2["action_items"]["replies_waiting"][0]["name"] == "Sample: PipeDream Plumbing"
    assert all(x["mailbox"] == make_sample.O2 for x in r2["todays_log"])

    # Sparkstate preset: 5 touches, Volt Lady now has follow-up 2 due instead of being finished.
    cfg_s = config._merge(cfg, {"cadence": config.CADENCE_SPARKSTATE})
    r3 = report.compute(crm, msgs, None, cfg_s, now=now)
    check_report(r3)
    names = [x["name"] for x in r3["action_items"]["followups_due"] + r3["action_items"]["upcoming"]]
    assert "Sample: Volt Lady Electric" in names
    assert r3["calendar"]["rows"] and r3["insights"]["queue"]

    # Spam heuristic: 500+ emails, <=5 replies.
    many = [{"id": f"x{i}", "mailbox": "bulk@x.com", "direction": "sent", "date": now.isoformat(),
             "counterpart_email": f"p{i}@x.test", "counterpart_name": None, "subject": "hi", "source": "csv"} for i in range(520)]
    r4 = report.compute({"creators": [], "brands": []}, many, None, cfg, now=now)
    assert r4["insights"]["spam_warning"] is True

    # Empty workbook (old data cleared): every section still renders.
    with tempfile.TemporaryDirectory() as d:
        wb = make_sample._minimal_workbook(); f = Path(d) / "empty.xlsx"; wb.save(f)
        r5 = report.compute(crm_xlsx.parse_workbook(f), [], None, cfg, now=now)
        check_report(r5)
        assert r5["kpis"]["contacts"] == 0 and r5["pipeline"]["deals"] == [] and all(x["sent_total"] == 0 for x in r5["leaderboards"]["rows"])
    r6 = report.compute({}, [], None, cfg, now=now)
    check_report(r6)
    print("all report tests passed")


if __name__ == "__main__":
    main()
