"""Run:  .venv/bin/python -m tests.test_cadence

Course sequence, per-step gaps, ClickUp date overrides, daily handoffs,
send capacity, and inbox warm-up. Never calls live APIs or prints a token.
"""
from datetime import datetime, date
from zoneinfo import ZoneInfo
from app import config, report, cadence
from app.adapters import clickup
from app.config import CADENCE_COURSE, CADENCE_PRESETS

TZ = ZoneInfo("America/New_York")
# Wednesday, Dec 9, 2026 — same clock as the other report tests.
NOW = datetime(2026, 12, 9, 15, 0, tzinfo=TZ)


def test_course_gaps():
    cad = CADENCE_COURSE
    # Creator: FU1 = 1 business day after Touch 1.
    # Monday Dec 7 → Tuesday Dec 8.
    d = cadence.next_touch_due(date(2026, 12, 7), "creator", 0, cad)
    assert d == date(2026, 12, 8), d
    # Friday Dec 4 → Monday Dec 7 (skip weekend).
    d = cadence.next_touch_due(date(2026, 12, 4), "creator", 0, cad)
    assert d == date(2026, 12, 7), d
    # Brand: FU1 = 24h. Date-only last email → next calendar day.
    d = cadence.next_touch_due(date(2026, 12, 8), "brand", 0, cad)
    assert d == date(2026, 12, 9), d
    # Brand with a real send time: Tue Dec 8 15:00 → Wed Dec 9 15:00.
    sent = datetime(2026, 12, 8, 15, 0, tzinfo=TZ)
    d = cadence.next_touch_due(sent, "brand", 0, cad, tz=TZ)
    assert d == datetime(2026, 12, 9, 15, 0, tzinfo=TZ), d
    # FU2 = 2 business days after FU1, prefer Tue/Thu.
    # FU1 sent Tuesday Dec 8 → Thursday Dec 10 (already Thu).
    d = cadence.next_touch_due(date(2026, 12, 8), "creator", 1, cad)
    assert d == date(2026, 12, 10), d
    # Same gap for brands after FU1.
    d = cadence.next_touch_due(date(2026, 12, 8), "brand", 1, cad)
    assert d == date(2026, 12, 10), d
    # FU1 sent Monday Dec 7 → +2bd = Wednesday, prefer Tue/Thu → Thursday Dec 10.
    d = cadence.next_touch_due(date(2026, 12, 7), "creator", 1, cad)
    assert d == date(2026, 12, 10), d
    # Touch 4 (last) = 2 business days after FU2. FU2 on Thu Dec 10 → Mon 14, prefer → Tue Dec 15.
    d = cadence.next_touch_due(date(2026, 12, 10), "creator", 2, cad)
    assert d == date(2026, 12, 15), d
    assert cadence.total_touches(cad) == 4
    assert cadence.step_label(0, 3, cad) == "Touch 1"
    assert cadence.step_label(1, 3, cad) == "FU1"
    assert cadence.step_label(2, 3, cad) == "FU2"
    assert cadence.step_label(3, 3, cad) == "Touch 4 (last email)"
    # Gaps live in config as a per-step list (gaps, with step_gaps accepted as an alias).
    assert "gaps" in cad and len(cad["gaps"]) == 3
    d_alias = cadence.next_touch_due(date(2026, 12, 7), "creator", 0, {"followups": 3, "gap_days": 2, "step_gaps": cad["gaps"]})
    assert d_alias == date(2026, 12, 8)


def test_presets_exist():
    assert set(CADENCE_PRESETS) == {"tracker", "rizq", "sparkstate", "course"}
    assert CADENCE_PRESETS["course"]["total_touches"] == 4


def test_reply_stops_and_lost_no_reply():
    cfg = config._merge(config.DEFAULTS, {"cadence": dict(CADENCE_COURSE)})
    # Four sent touches, no reply → Lost, reason "no reply".
    days = ["2026-12-01T15:00:00-05:00", "2026-12-02T15:00:00-05:00",
            "2026-12-04T15:00:00-05:00", "2026-12-08T15:00:00-05:00"]
    msgs = [{"id": f"s{i}", "mailbox": "out@x.test", "direction": "sent", "date": d,
             "counterpart_email": "c@x.test", "counterpart_name": "No Reply Ned",
             "subject": f"Touch {i+1}", "source": "csv"} for i, d in enumerate(days)]
    cu = {"ok": True, "source": "rizq_creation", "tasks": [
        {"id": "c1", "name": "No Reply Ned", "type": "creator", "status": "Contacted",
         "stage": "Contacted", "emails": ["c@x.test"]},
    ], "lists": []}
    r = report.compute({}, msgs, cu, cfg, now=NOW)
    ned = next(s for xs in r["pipeline"]["creator_roster"].values() for s in xs if s["name"] == "No Reply Ned")
    assert ned["stage"] == "Lost"
    assert ned.get("lost_reason") == "no reply"
    assert any(s["name"] == "No Reply Ned" for s in r["action_items"]["sequence_done"])

    # A reply after Touch 1 stops the sequence and moves them to Replied.
    msgs2 = [
        {"id": "s1", "mailbox": "out@x.test", "direction": "sent", "date": "2026-12-07T10:00:00-05:00",
         "counterpart_email": "r@x.test", "counterpart_name": "Replier", "subject": "Touch 1", "source": "csv"},
        {"id": "r1", "mailbox": "out@x.test", "direction": "received", "date": "2026-12-07T16:00:00-05:00",
         "counterpart_email": "r@x.test", "counterpart_name": "Replier", "subject": "Re: Touch 1", "source": "csv"},
    ]
    cu2 = {"ok": True, "source": "rizq_creation", "tasks": [
        {"id": "c2", "name": "Replier", "type": "creator", "status": "Contacted",
         "stage": "Contacted", "emails": ["r@x.test"]},
    ], "lists": []}
    r2 = report.compute({}, msgs2, cu2, cfg, now=NOW)
    rep = next(s for xs in r2["pipeline"]["creator_roster"].values() for s in xs if s["name"] == "Replier")
    assert rep["stage"] == "Replied" and rep["replied"] is True
    # Reply is older than 24h as of Wed Dec 9 15:00 (received Mon 4pm) → flagged red.
    waiting = r2["action_items"]["replies_waiting"]
    assert waiting and waiting[0]["name"] == "Replier" and waiting[0]["sla_breached"] is True


def test_next_followup_override_and_touch_field():
    cfg = config._merge(config.DEFAULTS, {"cadence": dict(CADENCE_COURSE)})
    # Last Email Date = Mon Dec 7, so computed FU1 would be Tue Dec 8.
    # Next Follow-up Date is set to Fri Dec 11 (OOO push) and must win.
    cu = {"ok": True, "source": "rizq_creation", "tasks": [
        {"id": "c1", "name": "OOO Olivia", "type": "creator", "status": "Contacted",
         "stage": "Contacted", "emails": ["o@x.test"],
         "last_contact": "2026-12-07", "next_followup": "2026-12-11", "touch_num": 1},
    ], "lists": []}
    r = report.compute({}, [], cu, cfg, now=NOW)
    # touches from Touch #, next due from the ClickUp date, not the computed Tue.
    states = [s for s in r["action_items"]["upcoming"] + r["action_items"]["followups_due"] + r["action_items"]["final_due"]]
    # Dec 11 is Friday, two days after Wed Dec 9 → upcoming.
    olivia = next((s for s in states if s["name"] == "OOO Olivia"), None)
    assert olivia is not None, r["action_items"]
    assert olivia["next_due"] == "2026-12-11"
    assert olivia["touches"] == 1
    assert olivia["next_step"] == "FU1"


def test_field_map_course_defaults():
    fmap = clickup.field_map({}, "creator")
    assert fmap["touch_num"][0] == "Touch #"
    assert fmap["last_contact"][0] == "Last Email Date"
    assert fmap["next_followup"][0] == "Next Follow-up Date"
    # A task custom field by those names is picked up.
    fields = {"Touch #": 2, "Last Email Date": "2026-12-07", "Next Follow-up Date": "2026-12-11"}
    assert clickup._touch_num(clickup.pick_field(fields, fmap["touch_num"])) == 2
    assert "2026-12-07" in str(clickup.pick_field(fields, fmap["last_contact"]))
    assert "2026-12-11" in str(clickup.pick_field(fields, fmap["next_followup"]))


def test_handoffs_capacity_and_warmup():
    cfg = config._merge(config.DEFAULTS, {
        "cadence": dict(CADENCE_COURSE),
        "per_inbox_send_cap": 35,
        "daily_find_target": 50,
        "daily_send_target": 50,
        "outreach_inboxes": ["ready@rizqcreation.us", "arman@rizqcreation.us"],
        "inbox_states": [{"email": "arman@rizqcreation.us", "warming_until": "2026-12-20"}],
    })
    cu = {"ok": True, "source": "rizq_creation", "tasks": [
        {"id": "c1", "name": "New One", "type": "creator", "status": "Prospect",
         "stage": "Prospect", "emails": ["n@x.test"], "found_date": NOW.isoformat()},
        {"id": "c2", "name": "New Two", "type": "creator", "status": "Prospect",
         "stage": "Prospect", "emails": ["n2@x.test"], "found_date": NOW.isoformat()},
    ], "lists": []}
    r = report.compute({}, [], cu, cfg, now=NOW)
    steps = {s["id"]: s for s in r["handoffs"]["steps"]}
    assert steps["researcher"]["value"] == 2 and steps["researcher"]["target"] == 50
    assert steps["researcher"]["display"] == "2 / 50"
    assert steps["researcher"]["short"] is True and steps["researcher"]["blocker"] is True
    assert steps["outreach"]["value"] == 2 and steps["outreach"]["target"] == 50
    assert "no draft field" in (steps["outreach"].get("note") or "").lower()
    assert steps["arman"]["value"] == 0 and steps["arman"]["display"] == "0"
    assert steps["arman"]["blocker"] is False
    assert steps["inbox"]["display"] == "0" and steps["inbox"]["short"] is False
    # Only the ready inbox counts: 1 × 35 = 35. Needed = 2 first emails + 0 FU.
    cap = r["send_capacity"]
    assert cap["needed"] == 2
    assert cap["capacity"] == 35
    assert cap["inboxes"] == 1
    assert cap["warning"] is None
    assert cap["warmup_banner"] == "Warm-up: sends start ~Dec 20"
    assert any(w["email"].lower() == "arman@rizqcreation.us" for w in cap["warming"])

    # Warming inbox is not treated as a red zero-send / over-cap problem.
    # (No mailbox row for arman unless mail exists.)
    # Capacity warning only when needed exceeds ready capacity, and warming does not explain it.
    many = [{"id": f"p{i}", "name": f"P{i}", "type": "creator", "status": "Prospect",
             "stage": "Prospect", "emails": [f"p{i}@x.test"]} for i in range(40)]
    r2 = report.compute({}, [], {"ok": True, "source": "rizq_creation", "tasks": many, "lists": []}, cfg, now=NOW)
    # 40 first emails due, capacity 35 → would also be over if arman counted (70), so warming
    # does not fully explain the shortfall → warn to add a warmed inbox.
    assert r2["send_capacity"]["needed"] == 40
    assert r2["send_capacity"]["capacity"] == 35
    assert r2["send_capacity"]["warning"] == "add a warmed inbox"

    # Only the warming inbox is listed: capacity 0, banner instead of a red warning.
    cfg3 = config._merge(config.DEFAULTS, {
        "outreach_inboxes": ["arman@rizqcreation.us"],
        "inbox_states": [{"email": "arman@rizqcreation.us", "warming_until": "2026-12-20"}],
        "per_inbox_send_cap": 35,
    })
    r3 = report.compute({}, [], cu, cfg3, now=NOW)
    assert r3["send_capacity"]["capacity"] == 0
    assert r3["send_capacity"]["warning"] is None
    assert "Warm-up: sends start ~Dec 20" == r3["send_capacity"]["warmup_banner"]
    # All inboxes warming: no Blocker, no red short, floors paused until Dec 20.
    assert r3["handoffs"]["paused"] is True
    assert r3["handoffs"]["blocker"] is None
    assert r3["handoffs"]["floors_active"] is False
    assert r3["handoffs"]["floors_start"] == "2026-12-20"
    assert r3["kpis"]["floors_active"] is False and r3["kpis"]["paused_warmup"] is True
    for st in r3["handoffs"]["steps"]:
        assert st["blocker"] is False and st["short"] is False, st
        assert "Paused for warm-up" in (st.get("note") or "")

    # After the warm-up date the inbox counts toward capacity and floors go active.
    later = datetime(2026, 12, 20, 9, 0, tzinfo=TZ)
    r4 = report.compute({}, [], cu, cfg3, now=later)
    assert r4["send_capacity"]["capacity"] == 35
    assert r4["send_capacity"]["warmup_banner"] is None
    assert r4["handoffs"]["paused"] is False
    assert r4["handoffs"]["floors_active"] is True
    steps4 = {s["id"]: s for s in r4["handoffs"]["steps"]}
    assert steps4["researcher"]["short"] is True and steps4["researcher"]["blocker"] is True
    assert steps4["researcher"]["display"] == "0 / 50"  # found_date is Dec 9, not Dec 20
    # Wait: cu found_date is NOW (Dec 9), r4 is Dec 20 so prospects_today is 0, researcher 0/50 is short/blocker. Yes.

    # No inboxes configured or connected, and no warming state → capacity is unknown (–), not invented.
    cfg5 = config._merge(config.DEFAULTS, {"outreach_inboxes": [], "inbox_states": []})
    r5 = report.compute({}, [], {"ok": True, "source": "rizq_creation", "tasks": [], "lists": []}, cfg5, now=NOW)
    assert r5["send_capacity"]["available"] is False
    assert r5["send_capacity"]["capacity"] is None
    assert r5["send_capacity"]["warning"] is None


def test_warmup_leaderboard_not_red():
    cfg = config._merge(config.DEFAULTS, {
        "outreach_inboxes": ["arman@rizqcreation.us"],
        "inbox_states": [{"email": "arman@rizqcreation.us", "warming_until": "2026-12-20"}],
        "per_inbox_send_cap": 35,
    })
    # Zero sends on a warming inbox must not be flagged, and sent-over-cap must not fire.
    r = report.compute({}, [], {"ok": True, "source": "rizq_creation", "tasks": [], "lists": []},
                       cfg, now=NOW)
    # No mailbox rows if there is no mail — that's fine.
    assert r["send_capacity"]["warmup_banner"]
    assert r["handoffs"]["paused"] is True
    assert r["handoffs"]["blocker"] is None
    assert r["kpis"]["floors_active"] is False
    assert all(not st["blocker"] and not st["short"] for st in r["handoffs"]["steps"])


def main():
    test_course_gaps()
    test_presets_exist()
    test_reply_stops_and_lost_no_reply()
    test_next_followup_override_and_touch_field()
    test_field_map_course_defaults()
    test_handoffs_capacity_and_warmup()
    test_warmup_leaderboard_not_red()
    print("all cadence tests passed")


if __name__ == "__main__":
    main()
