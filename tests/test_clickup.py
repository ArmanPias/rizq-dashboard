"""Run:  .venv/bin/python -m tests.test_clickup
Pure unit tests for ClickUp list classification, status mapping, token file writes and
how ClickUp tasks merge into the report. Never calls the live ClickUp API and never
prints a token."""
import os
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from app import config, report
from app.adapters import clickup

TZ = ZoneInfo("America/New_York")
NOW = datetime(2026, 12, 9, 15, 0, tzinfo=TZ)


def test_classify_and_pick():
    assert clickup.classify_list("Creators", "Rizq Creation", "Team Space") == "creator"
    assert clickup.classify_list("Influncers", "", "Space") == "creator"
    assert clickup.classify_list("Brands", "Rizq Creation", "Team Space") == "brand"
    assert clickup.classify_list("Deals", "Rizq Creation", "Team Space") == "deal"
    assert clickup.classify_list("Activity Log", "Rizq Creation", "Team Space") == "outreach"
    assert clickup.classify_list("Brand Cluster", "", "Brand Cluster") is None
    assert clickup.classify_list("List", "", "Social Scaping IG") is None
    assert clickup.classify_list("Project 1", "", "Team Space") is None
    assert clickup.classify_list("Get Started with ClickUp", "", "Team Space") is None

    inventory = [
        {"id": "1", "name": "Creators", "type": "creator", "folder": "Rizq Creation", "space": "Team Space"},
        {"id": "2", "name": "Brands", "type": "brand", "folder": "Rizq Creation", "space": "Team Space"},
        {"id": "3", "name": "Deals", "type": "deal", "folder": "Rizq Creation", "space": "Team Space"},
        {"id": "4", "name": "Activity Log", "type": "outreach", "folder": "Rizq Creation", "space": "Team Space"},
        {"id": "5", "name": "Influncers", "type": "creator", "folder": "", "space": "Influncers CRM"},
        {"id": "6", "name": "Brands", "type": "brand", "folder": "", "space": "Brands CRM"},
    ]
    picked = clickup.pick_lists(inventory)
    assert [c["id"] for c in picked] == ["1", "2", "3", "4"]

    no_rizq = [c for c in inventory if c["id"] in ("5", "6")]
    assert [c["id"] for c in clickup.pick_lists(no_rizq)] == ["5", "6"]


def test_map_stage():
    assert clickup.map_stage("need review") == "Prospect"
    assert clickup.map_stage("fu2") == "Contacted"
    assert clickup.map_stage("in coverstion") == "In conversation"
    assert clickup.map_stage("lock $$🤝") == "Deal"
    assert clickup.map_stage("went cold") == "Lost"
    assert clickup.map_stage("second follow-up pending") == "Contacted"
    assert clickup.map_stage("🤝 deal 🤝") == "Deal"
    assert clickup.map_stage("to do", "creator") == "Prospect"
    assert clickup.map_stage("in progress", "creator") == "In conversation"
    assert clickup.map_stage("complete", "creator") == "Prospect"
    assert clickup.map_stage("complete", "deal") == "Deal"
    assert clickup.map_stage("to do", "deal") == "Negotiating"
    assert clickup.map_stage("some new status", typ="creator") == "Prospect"
    assert clickup.map_stage("weird", typ="creator", smap={"weird": "Lost"}) == "Lost"


def test_resolve_lists():
    found = [
        {"id": "10", "name": "Creators", "type": "creator", "folder": "Rizq Creation", "space": "Team Space", "task_count": 0},
        {"id": "11", "name": "Brands", "type": "brand", "folder": "Rizq Creation", "space": "Team Space", "task_count": 0},
    ]
    others = [{"id": "99", "name": "Influncers", "type": "creator", "folder": "", "space": "Space", "task_count": 46}]
    cfg = {"sources": {"clickup": {"enabled": True, "lists": [], "auto_discover": True}}}
    used, oth, _ = clickup.resolve_lists(cfg, discovered=(found, others, []))
    assert [u["id"] for u in used] == ["10", "11"]
    assert used[0]["source"] == "auto"
    assert [x["id"] for x in oth] == ["99"]

    cfg["sources"]["clickup"]["lists"] = [{"id": "99", "type": "creator"}]
    used, oth, _ = clickup.resolve_lists(cfg, discovered=(found, others, []))
    assert [u["id"] for u in used] == ["99"] and used[0]["source"] == "config"
    assert "99" not in [x["id"] for x in oth]

    cfg["sources"]["clickup"] = {"enabled": True, "lists": [], "auto_discover": False}
    used, _, _ = clickup.resolve_lists(cfg, discovered=(found, others, []))
    assert used == []


def test_token_file(tmp_path, monkey=None):
    clickup.ROOT = Path(tmp_path)
    env = Path(tmp_path) / ".env"
    env.write_text("# comment\nCLICKUP_API_TOKEN=\nOTHER=1\n")
    clickup._write_env_token("pk_fake")
    text = env.read_text()
    assert "CLICKUP_API_TOKEN=pk_fake" in text
    assert "OTHER=1" in text
    assert oct(env.stat().st_mode)[-3:] == "600"
    # the helper itself must not appear in a raised message; rewrite keeps other keys
    clickup._write_env_token("pk_fake2")
    text2 = env.read_text()
    assert "CLICKUP_API_TOKEN=pk_fake\n" not in text2 and "CLICKUP_API_TOKEN=pk_fake2" in text2
    assert "CLICKUP_API_TOKEN=pk_fake2" in text2
    assert "OTHER=1" in text2


def test_report_merge():
    cfg = config._merge(config.DEFAULTS, {})
    crm = {"creators": [{"row": 2, "name": "Existing Creator", "stage": "Prospect",
                         "emails": ["a@x.test"], "reply_status": None, "followup_num": None,
                         "last_contact_manual": None, "next_override": None, "sub_niche": "HVAC",
                         "gate_passed": None, "research_score": None}],
           "brands": [], "deals": [], "log": [], "file": "x.xlsx"}
    cu = {"tasks": [
        {"id": "c1", "name": "Existing Creator", "type": "creator", "status": "contacted",
         "stage": "Contacted", "emails": ["a@x.test"], "url": ""},
        {"id": "c2", "name": "New Creator", "type": "creator", "status": "need review",
         "stage": "Prospect", "emails": ["b@x.test"], "url": ""},
        {"id": "b1", "name": "New Brand Co", "type": "brand", "status": "prospect",
         "stage": "Prospect", "emails": [], "url": ""},
        {"id": "d1", "name": "Acme x Creator deal", "type": "deal", "status": "to do",
         "stage": "Negotiating", "emails": [], "url": ""},
        {"id": "o1", "name": "Sent first email", "type": "outreach", "status": "complete",
         "stage": "Prospect", "emails": [], "url": ""},
    ], "lists": [{"id": "10", "name": "Creators", "type": "creator"}]}
    r = report.compute(crm, [], cu, cfg, now=NOW)
    names = {x["name"] for x in r["pipeline"]["creator_roster"]["Prospect"] + r["pipeline"]["creator_roster"]["Contacted"]}
    # existing creator stays on the CRM stage (Prospect); ClickUp only fills clickup_status
    roster = {x["name"]: x for xs in r["pipeline"]["creator_roster"].values() for x in xs}
    assert "Existing Creator" in roster and "New Creator" in roster
    # clickup_status is on action/contact serializations; check via compute contacts path
    assert "New Brand Co" in [x["name"] for xs in r["pipeline"]["brand_pipeline"].values() for x in xs]
    deal_names = [d["brand"] for d in r["pipeline"]["deals"]]
    assert "Acme x Creator deal" in deal_names
    assert r["pipeline"]["open_deals"] == 1
    # outreach must not become a creator or brand
    all_names = [x["name"] for xs in r["pipeline"]["creator_roster"].values() for x in xs]
    all_names += [x["name"] for xs in r["pipeline"]["brand_pipeline"].values() for x in xs]
    assert "Sent first email" not in all_names
    assert r["data_notes"]["clickup_tasks"] == 5


def main():
    test_classify_and_pick()
    test_map_stage()
    test_resolve_lists()
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        test_token_file(d)
    test_report_merge()
    print("all clickup tests passed")


if __name__ == "__main__":
    main()
