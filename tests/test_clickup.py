"""Run:  .venv/bin/python -m tests.test_clickup
Unit tests for Rizq Creation list selection, stage mapping, clean-slate pipeline,
token file writes, field maps and report merge. Never calls the live ClickUp API
and never prints a token."""
import tempfile
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from app import config, report
from app.adapters import clickup
from app.stages import STAGES, normalize_stage, is_closed_status

TZ = ZoneInfo("America/New_York")
NOW = datetime(2026, 12, 9, 15, 0, tzinfo=TZ)


def test_classify_and_pick():
    assert clickup.classify_list("Creators", "Rizq Creation", "Team Space") == "creator"
    assert clickup.classify_list("Brands", "Rizq Creation", "Team Space") == "brand"
    assert clickup.classify_list("Deals", "Rizq Creation", "Team Space") == "deal"
    assert clickup.classify_list("Activity Log", "Rizq Creation", "Team Space") == "outreach"
    assert clickup.classify_list("Influncers", "", "Space") == "creator"
    assert clickup.classify_list("Brand Cluster", "", "Brand Cluster") is None
    inventory = [
        {"id": "1", "name": "Creators", "type": "creator", "folder": "Rizq Creation", "space": "Team Space"},
        {"id": "5", "name": "Influncers", "type": "creator", "folder": "", "space": "Influncers CRM"},
        {"id": "6", "name": "Brands", "type": "brand", "folder": "", "space": "Brands CRM"},
    ]
    # Old lists are never a fallback, even if they classify as creator/brand.
    assert [c["id"] for c in clickup.pick_lists(inventory)] == ["1"]
    assert clickup.pick_lists([c for c in inventory if c["id"] != "1"]) == []


def test_map_stage():
    assert normalize_stage("New") == "New"
    assert clickup.map_stage("to do") == "New"
    assert clickup.map_stage("Prospect") == "Prospect"
    assert clickup.map_stage("need review") == "Prospect"
    assert clickup.map_stage("Contacted") == "Contacted"
    assert clickup.map_stage("fu2") == "Contacted"
    assert clickup.map_stage("Replied") == "Replied"
    assert clickup.map_stage("in coverstion") == "Replied"          # old typo alias
    assert clickup.map_stage("In conversation") == "Replied"
    assert clickup.map_stage("Negotiating") == "Negotiating"
    assert clickup.map_stage("Won") == "Won"
    assert clickup.map_stage("Deal") == "Won"                       # old name
    assert clickup.map_stage("lock $$🤝") == "Won"
    assert clickup.map_stage("Lost") == "Lost"
    assert clickup.map_stage("Closed") == "Lost"
    assert is_closed_status("Closed") and not is_closed_status("Lost")
    assert clickup.map_stage("complete", "deal") == "Won"
    assert clickup.map_stage("to do", "deal") == "Negotiating"
    assert STAGES == ["New", "Prospect", "Contacted", "Replied", "Negotiating", "Won", "Lost"]


def test_resolve_lists():
    cfg = {"sources": {"clickup": {"enabled": True, "lists": [], "auto_discover": False}}}
    used, oth, _ = clickup.resolve_lists(cfg)
    assert [u["id"] for u in used] == ["901423439770", "901423439771", "901423439772", "901423439773"]
    assert [u["type"] for u in used] == ["creator", "brand", "deal", "outreach"]
    assert oth == []
    # An override is honored (for tests / emergencies) but defaults stay the Rizq lists.
    cfg["sources"]["clickup"]["lists"] = [{"id": "901423439770", "type": "creator"}]
    used, _, _ = clickup.resolve_lists(cfg)
    assert [u["id"] for u in used] == ["901423439770"]


def test_field_map_tolerates_absence():
    fields = {"Notes and othere Emails": "ada@example.test", "Channel tag": "https://x.test"}
    fmap = clickup.field_map({}, "creator")
    assert "ada@example.test" in (clickup.pick_field(fields, fmap["email"]) or "")
    assert clickup.pick_field(fields, fmap["trade"]) is None  # no Trade field yet
    # Configured names win.
    cfg = {"clickup_fields": {"creator": {"email": ["Channel tag"]}}}
    fmap2 = clickup.field_map(cfg, "creator")
    assert fmap2["email"][0] == "Channel tag"


def test_token_file(tmp_path):
    clickup.ROOT = Path(tmp_path)
    env = Path(tmp_path) / ".env"
    env.write_text("# comment\nCLICKUP_API_TOKEN=\nOTHER=1\n")
    clickup._write_env_token("pk_fake")
    text = env.read_text()
    assert "CLICKUP_API_TOKEN=pk_fake" in text
    assert "OTHER=1" in text
    assert oct(env.stat().st_mode)[-3:] == "600"
    clickup._write_env_token("pk_fake2")
    text2 = env.read_text()
    assert "CLICKUP_API_TOKEN=pk_fake\n" not in text2
    assert "CLICKUP_API_TOKEN=pk_fake2" in text2
    assert "OTHER=1" in text2


def _crm_legacy():
    return {
        "creators": [{"row": i, "name": f"Old Creator {i}", "stage": "Prospect",
                      "emails": [f"c{i}@old.test"], "reply_status": None, "followup_num": None,
                      "last_contact_manual": None, "next_override": None, "sub_niche": "HVAC",
                      "gate_passed": None, "research_score": None} for i in range(1, 4)],
        "brands": [{"row": 1, "brand": "Old Brand", "contact": None, "row_type": "Brand",
                    "stage": "Contacted", "emails": [], "reply_status": None, "followup_num": None,
                    "last_contact_manual": None, "date_pitched": None, "next_override": None,
                    "category": "Tools"}],
        "deals": [], "log": [], "file": "old.xlsx",
    }


def test_clean_slate_ignores_workbook():
    cfg = config._merge(config.DEFAULTS, {})
    cu = {"ok": True, "source": "rizq_creation", "tasks": [],
          "lists": [{"id": "901423439770", "name": "Creators", "type": "creator", "task_count": 0},
                    {"id": "901423439771", "name": "Brands", "type": "brand", "task_count": 0},
                    {"id": "901423439772", "name": "Deals", "type": "deal", "task_count": 0},
                    {"id": "901423439773", "name": "Activity Log", "type": "outreach", "task_count": 0}],
          "closed_count": 0}
    r = report.compute(_crm_legacy(), [], cu, cfg, now=NOW)
    assert r["kpis"]["contacts"] == 0
    assert r["kpis"]["creators"] == 0 and r["kpis"]["open_deals"] == 0
    assert r["meta"]["source"] == "clickup" and r["meta"]["starting_fresh"] is True
    assert "add creators in the Creator Tracker sheet" in r["meta"]["empty"]["creators"]
    assert r["data_notes"]["workbook_ignored"] is True
    assert r["data_notes"]["creators"] == 0
    assert r["pipeline"]["deals"] == []
    # All stage columns exist and are zero — not an error.
    assert r["kpis"]["contacts_by_stage"] == {s: 0 for s in STAGES}
    assert r["insights"]["funnel"]["creator"]["total"] == 0


def test_backup_when_clickup_unreachable():
    cfg = config._merge(config.DEFAULTS, {})
    cu = {"ok": False, "error": "ClickUp unreachable", "tasks": [], "lists": []}
    r = report.compute(_crm_legacy(), [], cu, cfg, now=NOW)
    assert r["meta"]["source"] == "backup"
    assert "backup" in (r["meta"]["backup_label"] or "").lower()
    assert r["kpis"]["creators"] == 3
    assert r["data_notes"]["workbook_ignored"] is False


def test_report_merge_and_activity_log():
    cfg = config._merge(config.DEFAULTS, {})
    cu = {"ok": True, "source": "rizq_creation", "closed_count": 1, "closed_tasks": [{"name": "Zed", "list": "Creators"}],
          "tasks": [
        {"id": "c1", "name": "New Creator", "type": "creator", "status": "New",
         "stage": "New", "emails": ["b@x.test"], "url": "", "sub": None, "trade": None},
        {"id": "c2", "name": "Closed One", "type": "creator", "status": "Closed",
         "stage": "Lost", "emails": [], "url": "", "closed": True},
        {"id": "b1", "name": "New Brand Co", "type": "brand", "status": "Prospect",
         "stage": "Prospect", "emails": [], "url": ""},
        {"id": "d1", "name": "Acme deal", "type": "deal", "status": "Negotiating",
         "stage": "Negotiating", "brand": "Acme deal", "creator_price": 1000,
         "cut": 200, "brand_total": 1200, "deadline": "2026-12-19",
         "delivered": "", "payment": "Unpaid", "emails": []},
        {"id": "o1", "name": "Sent first email", "type": "outreach", "status": "complete",
         "direction": "sent", "log_date": NOW.isoformat(), "contact": "New Creator",
         "contact_email": "b@x.test", "subject": "Hello", "emails": ["b@x.test"]},
        {"id": "o2", "name": "They replied", "type": "outreach", "status": "complete",
         "direction": "received", "log_date": NOW.isoformat(), "contact": "New Creator",
         "contact_email": "b@x.test", "subject": "Re: Hello", "emails": ["b@x.test"]},
    ], "lists": []}
    r = report.compute(_crm_legacy(), [], cu, cfg, now=NOW)
    # Workbook ignored; only ClickUp contacts.
    names = [x["name"] for xs in r["pipeline"]["creator_roster"].values() for x in xs]
    assert "New Creator" in names and "Old Creator 1" not in names
    assert "Closed One" in [x["name"] for x in r["pipeline"]["creator_roster"]["Lost"]]
    assert "New Brand Co" in [x["name"] for xs in r["pipeline"]["brand_pipeline"].values() for x in xs]
    deals = {d["brand"]: d for d in r["pipeline"]["deals"]}
    assert "Acme deal" in deals and deals["Acme deal"]["brand_total"] == 1200
    assert r["pipeline"]["open_deals"] == 1
    assert "Sent first email" not in names
    assert r["meta"]["closed_count"] == 1
    # Activity log feeds last contact / replies (the received event).
    assert r["kpis"]["sent_today"] >= 1
    assert any(x["direction"] == "received" for x in r["todays_log"])
    nc = next(x for xs in r["pipeline"]["creator_roster"].values() for x in xs if x["name"] == "New Creator")
    assert nc["replied"] is True
    # A log row without direction would not be invented — already omitted here.
    assert r["meta"]["source"] == "clickup" and r["meta"]["starting_fresh"] is False
    # Trade section stays hidden when no trade field is present.
    assert r["pipeline"]["by_trade"] == []


def test_trade_section_only_when_present():
    cfg = config._merge(config.DEFAULTS, {})
    cu = {"ok": True, "source": "rizq_creation", "tasks": [
        {"id": "c1", "name": "Welder Wes", "type": "creator", "status": "Prospect",
         "stage": "Prospect", "emails": [], "trade": "Welders"},
    ], "lists": []}
    r = report.compute({}, [], cu, cfg, now=NOW)
    assert r["pipeline"]["by_trade"] == [{"trade": "Welders", "creators": 1, "brands": 0}]


def test_daily_floors_bounce_ready_and_cap():
    cfg = config._merge(config.DEFAULTS, {"per_inbox_send_cap": 35, "daily_find_target": 50, "daily_send_target": 50, "bounce_rate_max": 0.03})
    # 2 found today, 1 ready (personalization + verified email), 1 bounce on 2 sends = 50% (warn)
    cu = {"ok": True, "source": "rizq_creation", "tasks": [
        {"id": "c1", "name": "Ready Rita", "type": "creator", "status": "New", "stage": "New",
         "emails": ["rita@x.test"], "personalization": "Loved your brake-job video",
         "email_verified": True, "found_date": NOW.isoformat(), "date_created": NOW.isoformat()},
        {"id": "c2", "name": "Not Ready Ned", "type": "creator", "status": "New", "stage": "New",
         "emails": ["ned@x.test"], "personalization": None, "email_verified": None,
         "found_date": NOW.isoformat()},
        {"id": "c3", "name": "Old Find", "type": "creator", "status": "Prospect", "stage": "Prospect",
         "emails": ["old@x.test"], "found_date": "2026-01-01T00:00:00+00:00"},
        {"id": "o1", "name": "send 1", "type": "outreach", "direction": "sent",
         "log_date": NOW.isoformat(), "contact": "Ready Rita", "contact_email": "rita@x.test",
         "subject": "Hi", "emails": ["rita@x.test"]},
        {"id": "o2", "name": "send 2", "type": "outreach", "direction": "sent",
         "log_date": NOW.isoformat(), "contact": "Not Ready Ned", "contact_email": "ned@x.test",
         "subject": "Hi", "emails": ["ned@x.test"]},
        {"id": "o3", "name": "bounce", "type": "outreach", "direction": "bounce", "bounced": True,
         "log_date": NOW.isoformat(), "contact": "Not Ready Ned", "contact_email": "ned@x.test",
         "subject": "Undelivered", "emails": ["ned@x.test"]},
    ], "lists": []}
    r = report.compute({}, [], cu, cfg, now=NOW)
    assert r["kpis"]["found_today"] == 2, r["kpis"]
    assert r["kpis"]["find_target"] == 50 and r["kpis"]["daily_target"] == 50
    assert r["kpis"]["sent_today"] == 2
    assert r["kpis"]["ready_fields_present"] is True
    assert r["kpis"]["ready_for_outreach"] == 1
    assert r["kpis"]["bounce_available"] is True
    assert r["kpis"]["bounces"] == 1
    assert r["kpis"]["bounce_rate"] == 0.5
    assert r["kpis"]["bounce_warning"] is True
    # No bounce data → rate hidden
    cu2 = {"ok": True, "source": "rizq_creation", "tasks": [
        {"id": "c1", "name": "X", "type": "creator", "status": "New", "stage": "New", "emails": ["x@x.test"]},
    ], "lists": []}
    r2 = report.compute({}, [], cu2, cfg, now=NOW)
    assert r2["kpis"]["bounce_available"] is False and r2["kpis"]["bounce_rate"] is None
    assert r2["kpis"]["ready_fields_present"] is False
    # Per-inbox cap: 36 sends today on one mailbox
    many = [{"id": f"m{i}", "mailbox": "box@x.test", "direction": "sent", "date": NOW.isoformat(),
             "counterpart_email": f"p{i}@x.test", "counterpart_name": None, "subject": "hi", "source": "csv"}
            for i in range(36)]
    r3 = report.compute({}, many, {"ok": True, "source": "rizq_creation", "tasks": [], "lists": []}, cfg, now=NOW)
    assert r3["kpis"]["inboxes_over_cap"] == 1
    row = next(x for x in r3["leaderboards"]["rows"] if x["mailbox"] == "box@x.test")
    assert row["over_cap"] is True and row["inbox_cap"] == 35 and row["sent_today"] == 36


def main():
    test_classify_and_pick()
    test_map_stage()
    test_resolve_lists()
    test_field_map_tolerates_absence()
    with tempfile.TemporaryDirectory() as d:
        test_token_file(d)
    test_clean_slate_ignores_workbook()
    test_backup_when_clickup_unreachable()
    test_report_merge_and_activity_log()
    test_trade_section_only_when_present()
    test_daily_floors_bounce_ready_and_cap()
    print("all clickup tests passed")


if __name__ == "__main__":
    main()
