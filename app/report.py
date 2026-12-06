"""Report engine: joins CRM rows with email threads and computes every tab.

Pure function of (crm data, messages, clickup tasks, config, now, selected mailboxes), so it can
be re-run instantly from the cached raw data whenever the mailbox selector changes.
"""
from collections import defaultdict, Counter
from datetime import datetime, date, timedelta
from zoneinfo import ZoneInfo
from .cadence import add_gap, step_label, business_days_between, next_business_day
from .util import norm_name

STAGES = ["Prospect", "Contacted", "In conversation", "Negotiating", "Deal", "Lost"]
RANK = {s: i for i, s in enumerate(STAGES[:-1])}
REPLIED_STATUSES = {"interested", "not now", "no"}
LOG_MAILBOX = "Outreach Log"
CRM_ONLY = "CRM only (no mailbox)"


def _dt(s, tz):
    if not s:
        return None
    try:
        d = datetime.fromisoformat(s)
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=tz)
    return d.astimezone(tz)


def _d(s, tz):
    d = _dt(s, tz)
    return d.date() if d else None


def _ds(d):
    return d.isoformat() if d else None


class Contact:
    __slots__ = ("key", "name", "type", "company", "stage", "reply_status", "emails", "followup_num",
                 "manual_last", "override", "sub", "gate", "score", "row", "source", "clickup_status",
                 "msgs", "aliases")

    def __init__(self, **kw):
        for k in self.__slots__:
            setattr(self, k, kw.get(k))
        self.emails = list(self.emails or [])
        self.msgs = []
        self.aliases = list(self.aliases or [])


def build_contacts(crm, clickup, tz):
    contacts = []
    for c in crm.get("creators", []):
        contacts.append(Contact(key=f"creator:{c['row']}", name=c["name"], type="creator", company=None,
                                stage=c["stage"], reply_status=c.get("reply_status"), emails=c.get("emails"),
                                followup_num=c.get("followup_num"), manual_last=_d(c.get("last_contact_manual"), tz),
                                override=_d(c.get("next_override"), tz), sub=c.get("sub_niche"),
                                gate=c.get("gate_passed"), score=c.get("research_score"), row=c["row"],
                                source="CRM", aliases=[c.get("display_name")] if c.get("display_name") else []))
    brands = crm.get("brands", [])
    with_contacts = {b["brand"] for b in brands if b.get("row_type") == "Contact" and b.get("brand")}
    for b in brands:
        is_contact = b.get("row_type") == "Contact"
        if not is_contact and b.get("brand") in with_contacts and not b.get("emails"):
            continue  # company row whose people are listed separately
        name = b.get("contact") if is_contact and b.get("contact") else b.get("brand")
        contacts.append(Contact(key=f"brand:{b['row']}", name=name, type="brand", company=b.get("brand"),
                                stage=b["stage"], reply_status=b.get("reply_status"), emails=b.get("emails"),
                                followup_num=b.get("followup_num"),
                                manual_last=_d(b.get("last_contact_manual"), tz) or _d(b.get("date_pitched"), tz),
                                override=_d(b.get("next_override"), tz), sub=b.get("category"), row=b["row"],
                                source="CRM"))
    by_email, by_name = _index(contacts)
    for t in (clickup or {}).get("tasks", []):
        typ = t.get("type") or "creator"
        if typ in ("outreach", "activity", "deal"):
            # Outreach/activity-log rows are not contacts. Deal tasks go to the deals tab.
            continue
        hit = next((by_email[e] for e in t.get("emails", []) if e in by_email), None) or by_name.get(norm_name(t["name"]))
        if hit:
            hit.clickup_status = t.get("status")
            for e in t.get("emails", []):
                if e not in hit.emails:
                    hit.emails.append(e)
        else:
            c = Contact(key=f"clickup:{t['id']}", name=t["name"], type=typ, stage=t["stage"],
                        emails=t.get("emails"), source="ClickUp", clickup_status=t.get("status"))
            contacts.append(c)
            by_name.setdefault(norm_name(c.name), c)
            for e in c.emails:
                by_email.setdefault(e, c)
    return contacts


def _index(contacts):
    by_email, by_name = {}, {}
    for c in contacts:
        for e in c.emails:
            by_email.setdefault(e.lower(), c)
        for n in [c.name] + c.aliases:
            k = norm_name(n)
            if k:
                by_name.setdefault(k, c)
    return by_email, by_name


def log_messages(crm):
    out = []
    for r in crm.get("log", []):
        by = r.get("logged_by") or ""
        mb = by.lower() if "@" in by else LOG_MAILBOX
        out.append({"id": f"log:{r['row']}", "thread_id": None, "mailbox": mb, "direction": r["direction"],
                    "date": r["date"], "counterpart_email": r.get("contact_email"),
                    "counterpart_name": r["contact"], "subject": r.get("subject") or "", "source": "log",
                    "step": r.get("step"), "log_type": r.get("type")})
    return out


def attach_messages(contacts, messages, tz):
    """Match each message to a contact by email, then by name. Unknown senders are kept only when
    we emailed them first (that filters out newsletters and notifications)."""
    by_email, by_name = _index(contacts)
    extra, unmatched = {}, 0
    parsed = []
    for m in messages:
        dt = _dt(m.get("date"), tz)
        if not dt:
            continue
        mm = dict(m)
        mm["_dt"] = dt
        parsed.append(mm)
    sent_to_unknown = {m["counterpart_email"] for m in parsed if m["direction"] == "sent"
                       and m.get("counterpart_email") and m["counterpart_email"] not in by_email}
    for m in sorted(parsed, key=lambda x: x["_dt"]):
        e = (m.get("counterpart_email") or "").lower()
        c = by_email.get(e) if e else None
        if c is None and m.get("counterpart_name"):
            c = by_name.get(norm_name(m["counterpart_name"]))
        if c is None:
            if e and e in sent_to_unknown:
                c = extra.get(e)
                if c is None:
                    c = Contact(key=f"email:{e}", name=m.get("counterpart_name") or e, type="unknown",
                                stage="Contacted", emails=[e], source="Email only (not in CRM)")
                    extra[e] = c
            else:
                unmatched += 1
                continue
        m["_ck"] = c.key
        c.msgs.append(m)
    # The Outreach Log often duplicates real mail: drop a log row when the same contact already has
    # a mailbox message in the same direction on the same day.
    for c in list(contacts) + list(extra.values()):
        real = {(m["direction"], m["_dt"].date()) for m in c.msgs if m["source"] != "log"}
        c.msgs = sorted([m for m in c.msgs if m["source"] != "log" or (m["direction"], m["_dt"].date()) not in real],
                        key=lambda x: x["_dt"])
    return contacts + list(extra.values()), unmatched


def contact_state(c, msgs, cad, today, now):
    followups, gap, skip = int(cad["followups"]), int(cad["gap_days"]), bool(cad["skip_weekends"])
    sla = float(cad["reply_sla_hours"])
    total = 1 + followups
    sent = [m for m in msgs if m["direction"] == "sent"]
    recv = [m for m in msgs if m["direction"] == "received"]
    stage = c.stage if c.stage in STAGES else "Prospect"
    if stage == "Prospect" and sent:
        stage = "Contacted"
    rs = (c.reply_status or "").lower()
    replied = bool(recv) or rs in REPLIED_STATUSES or stage in ("In conversation", "Negotiating", "Deal")
    if sent:
        touches = len(sent)
        last_sent = sent[-1]["_dt"].date()
    else:
        touches = int(c.followup_num) + 1 if c.followup_num is not None and stage != "Prospect" else (1 if stage != "Prospect" else 0)
        last_sent = c.manual_last if stage != "Prospect" else None
    last_msg = msgs[-1] if msgs else None
    last_contact = max([d for d in [last_msg["_dt"].date() if last_msg else None, c.manual_last] if d], default=None)
    awaiting = bool(last_msg and last_msg["direction"] == "received" and stage != "Lost")
    age_h = (now - last_msg["_dt"]).total_seconds() / 3600 if awaiting else None
    st = {
        "key": c.key, "name": c.name, "type": c.type, "company": c.company, "stage": stage,
        "crm_stage": c.stage, "reply_status": c.reply_status, "email": c.emails[0] if c.emails else None,
        "sub": c.sub, "source": c.source, "row": c.row, "clickup_status": c.clickup_status,
        "touches": touches, "total_touches": total, "replied": replied,
        "last_contact": _ds(last_contact), "last_sent": _ds(last_sent),
        "last_received": recv[-1]["_dt"].isoformat() if recv else None,
        "awaiting_reply": awaiting, "awaiting_hours": round(age_h, 1) if age_h is not None else None,
        "sla_breached": bool(awaiting and age_h > sla),
        "last_subject": last_msg["subject"] if last_msg else None,
        "owner_mailbox": last_msg["mailbox"] if last_msg else None,
        "next_due": None, "next_step": None, "is_final": False, "due_status": None,
        "sequence_done": False, "missing_date": False, "planned": [],
    }
    in_cadence = stage == "Contacted" and not replied and touches > 0
    if in_cadence and touches < total:
        due = c.override or (add_gap(last_sent, gap, skip) if last_sent else None)
        if due is None:
            st["missing_date"] = True
        else:
            st["next_due"] = _ds(due)
            st["next_step"] = step_label(touches, followups)
            st["is_final"] = touches == followups
            st["due_status"] = "overdue" if due < today else ("today" if due == today else "upcoming")
            d = due
            for i in range(touches, total):
                st["planned"].append({"date": _ds(d), "step": step_label(i, followups)})
                d = add_gap(d, gap, skip)
    elif in_cadence and touches >= total:
        st["sequence_done"] = True
    return st


def _rate(n, d):
    return round(n / d, 4) if d else None


def compute(crm, messages, clickup, cfg, now=None, selected=None):
    tz = ZoneInfo(cfg.get("timezone") or "America/New_York")
    now = (now or datetime.now(tz)).astimezone(tz)
    today = now.date()
    cad = cfg["cadence"]
    bm = cfg["benchmarks"]
    target = int(cfg.get("daily_send_target") or 50)

    contacts = build_contacts(crm, clickup, tz)
    all_msgs = list(messages) + log_messages(crm)
    contacts, unmatched = attach_messages(contacts, all_msgs, tz)
    mailboxes = sorted({m["mailbox"] for c in contacts for m in c.msgs})
    sel = [s for s in (selected or []) if s]
    sel_set = set(sel) if sel else None

    # ---------- states: full view (leaderboards) and selected view (every other tab) ----------
    full = [contact_state(c, c.msgs, cad, today, now) for c in contacts]
    if sel_set is None:
        view, view_msgs = full, [m for c in contacts for m in c.msgs]
    else:
        view, view_msgs = [], []
        for c in contacts:
            ms = [m for m in c.msgs if m["mailbox"] in sel_set]
            if ms:
                view.append(contact_state(c, ms, cad, today, now))
                view_msgs += ms
    key2c = {c.key: c for c in contacts}

    def slim(s, *extra):
        keys = ["key", "name", "type", "company", "stage", "email", "sub", "owner_mailbox", "last_contact",
                "touches", "total_touches", "next_due", "next_step", "due_status", "last_subject"] + list(extra)
        return {k: s.get(k) for k in keys}

    # ---------- Action items ----------
    waiting = sorted([s for s in view if s["awaiting_reply"]], key=lambda s: -(s["awaiting_hours"] or 0))
    due = [s for s in view if s["due_status"] in ("overdue", "today")]
    fu_due = sorted([s for s in due if not s["is_final"]], key=lambda s: s["next_due"])
    final_due = sorted([s for s in due if s["is_final"]], key=lambda s: s["next_due"])
    action = {
        "replies_waiting": [slim(s, "awaiting_hours", "sla_breached", "last_received") for s in waiting],
        "followups_due": [slim(s) for s in fu_due],
        "final_due": [slim(s) for s in final_due],
        "sequence_done": [slim(s) for s in view if s["sequence_done"]],
        "missing_date": [slim(s, "crm_stage") for s in view if s["missing_date"]],
        "upcoming": [slim(s) for s in sorted([s for s in view if s["due_status"] == "upcoming"], key=lambda s: s["next_due"])][:50],
    }

    # ---------- Insights ----------
    def funnel(kind):
        rows = [s for s in view if s["type"] == kind]
        def reached(s, stage):
            if stage == "Prospect":
                return True
            if s["stage"] == "Lost":
                return stage == "Contacted" or (stage == "Replied" and s["replied"])
            if stage == "Replied":
                return s["replied"]
            return RANK.get(s["stage"], 0) >= RANK[stage]
        steps = ["Prospect", "Contacted", "Replied", "In conversation", "Negotiating", "Deal"]
        return [{"step": st, "count": sum(1 for s in rows if reached(s, st))} for st in steps]

    def rate_block(kind):
        rows = [s for s in view if s["type"] == kind]
        contacted = [s for s in rows if s["stage"] != "Prospect"]
        replied = sum(1 for s in contacted if s["replied"])
        rate = _rate(replied, len(contacted))
        if kind == "creator":
            lo, hi, great = bm["creator_low"], bm["creator_high"], bm["creator_great"]
        else:
            lo, hi, great = bm["brand_low"], bm["brand_high"], bm["brand_high"] * 2
        if rate is None:
            verdict = "No outreach yet"
        elif len(contacted) < 30:
            verdict = "Too early to judge (under 30 contacted)"
        elif rate >= great:
            verdict = "Great: follow-ups are working"
        elif rate >= lo:
            verdict = "Normal range"
        else:
            verdict = "Below benchmark: check list quality, personalization and deliverability"
        sent_msgs = sum(1 for m in view_msgs if m["direction"] == "sent" and key2c[m["_ck"]].type == kind)
        return {"type": kind, "contacted": len(contacted), "replied": replied, "rate": rate,
                "benchmark": {"low": lo, "high": hi, "great": great}, "verdict": verdict, "emails_sent": sent_msgs}

    sent_view = [m for m in view_msgs if m["direction"] == "sent"]
    replied_contacts = sum(1 for s in view if s["replied"] and s["stage"] != "Prospect")
    spam = len(sent_view) >= bm["spam_min_sent"] and replied_contacts <= bm["spam_max_replies"]

    per_day = Counter(m["_dt"].date() for m in sent_view)
    series = []
    for i in range(13, -1, -1):
        d = today - timedelta(days=i)
        series.append({"date": _ds(d), "sent": per_day.get(d, 0), "weekend": d.weekday() >= 5,
                       "target": 0 if (d.weekday() >= 5 and cad["skip_weekends"]) else target})
    last7 = sum(per_day.get(today - timedelta(days=i), 0) for i in range(7))
    pace = round(last7 / 5, 1)
    creators_rb, brands_rb = rate_block("creator"), rate_block("brand")
    obs = _rate(replied_contacts, sum(1 for s in view if s["stage"] != "Prospect"))
    use_rate = obs if obs is not None and sum(1 for s in view if s["stage"] != "Prospect") >= 50 else (bm["creator_low"] + bm["creator_high"]) / 2
    week_end = today + timedelta(days=7)
    scheduled = sum(1 for s in view for p in s["planned"] if today <= date.fromisoformat(p["date"]) < week_end)
    overdue_n = sum(1 for s in view if s["due_status"] == "overdue")
    projection = {
        "pace_per_day": pace, "sent_last_7d": last7, "projected_sends_next_week": round(pace * 5),
        "projected_new_replies": round(pace * 5 * use_rate, 1), "reply_rate_used": round(use_rate, 4),
        "rate_basis": "observed" if use_rate == obs else "benchmark (under 50 contacted)",
        "scheduled_followups_next_7d": scheduled, "overdue_followups": overdue_n,
        "target_week": target * 5, "target_week_replies": round(target * 5 * use_rate, 1),
    }
    # Batch send queue: due follow-ups first, then fresh prospects (gate passed, best score first).
    queue = [dict(slim(s), queue_reason="Follow-up " + ("overdue" if s["due_status"] == "overdue" else "due today")) for s in sorted(due, key=lambda s: s["next_due"])]
    # Fresh prospects belong to no mailbox yet, so they are queued whatever the selector says.
    prospects = [s for s in full if s["stage"] == "Prospect" and s["touches"] == 0]
    pros_sorted = sorted(prospects, key=lambda s: (not key2c[s["key"]].gate, -(key2c[s["key"]].score or 0),
                                                    0 if s["type"] == "creator" else 1, s["name"].lower()))
    for s in pros_sorted:
        r = slim(s)
        r["next_step"] = "Email 1"
        r["queue_reason"] = "New prospect" + ("" if s["email"] else " (no email yet)")
        queue.append(r)
    sent_today = per_day.get(today, 0)
    insights = {
        "funnel": {"creator": funnel("creator"), "brand": funnel("brand")},
        "reply_rates": {"creator": creators_rb, "brand": brands_rb},
        "spam_warning": spam, "emails_sent_total": len(sent_view), "replied_contacts": replied_contacts,
        "projection": projection,
        "daily": {"target": target, "sent_today": sent_today, "remaining": max(0, target - sent_today), "series": series},
        "queue": queue[:max(target, len(due))], "queue_total": len(queue),
        "prospects_without_email": sum(1 for s in prospects if not s["email"]),
    }

    # ---------- Cadence calendar ----------
    start, end = today - timedelta(days=14), today + timedelta(days=14)
    days = [{"date": _ds(start + timedelta(days=i)), "weekend": (start + timedelta(days=i)).weekday() >= 5,
             "today": start + timedelta(days=i) == today} for i in range((end - start).days + 1)]
    cal_rows = []
    vmap = {s["key"]: s for s in view}
    for c in contacts:
        s = vmap.get(c.key)
        if not s:
            continue
        ms = [m for m in c.msgs if (sel_set is None or m["mailbox"] in sel_set)]
        events = defaultdict(list)
        idx, got_reply = 0, False
        for m in ms:
            if m["direction"] == "sent":
                label = "Our reply" if got_reply else step_label(idx, int(cad["followups"]))
                idx += 0 if got_reply else 1
            else:
                label, got_reply = "Reply", True
            d = m["_dt"].date()
            if start <= d <= end:
                events[_ds(d)].append({"kind": m["direction"], "label": label})
        for i, p in enumerate(s["planned"]):
            pd = date.fromisoformat(p["date"])
            if start <= pd <= end:
                kind = "overdue" if pd < today else ("due" if pd == today else "planned")
                events[p["date"]].append({"kind": kind, "label": p["step"]})
        if s["planned"] and date.fromisoformat(s["planned"][0]["date"]) < start:
            events[_ds(today)].append({"kind": "overdue", "label": s["planned"][0]["step"] + " (overdue since " + s["planned"][0]["date"] + ")"})
        if not events:
            continue
        cal_rows.append({"key": c.key, "name": c.name, "type": c.type, "stage": s["stage"],
                         "touches": s["touches"], "total": s["total_touches"], "next_due": s["next_due"],
                         "events": events})
    cal_rows.sort(key=lambda r: (r["next_due"] or "9999", r["name"].lower()))
    calendar = {"days": days, "rows": cal_rows[:300], "total_rows": len(cal_rows)}

    # ---------- Leaderboards (always ALL mailboxes) ----------
    lb = {}
    def row(mb):
        return lb.setdefault(mb, {"mailbox": mb, "sent_total": 0, "sent_today": 0, "sent_7d": 0, "received_total": 0,
                                  "contacts_emailed": 0, "replied_contacts": 0, "need_reply": 0, "sla_breached": 0,
                                  "followups_due": 0})
    for mb in mailboxes:
        row(mb)
    emailed, replied_by = defaultdict(set), defaultdict(set)
    for c in contacts:
        first_sent_mb = None
        for m in c.msgs:
            r = row(m["mailbox"])
            if m["direction"] == "sent":
                r["sent_total"] += 1
                if m["_dt"].date() == today:
                    r["sent_today"] += 1
                if (today - m["_dt"].date()).days < 7:
                    r["sent_7d"] += 1
                emailed[m["mailbox"]].add(c.key)
            else:
                r["received_total"] += 1
                if c.key in emailed[m["mailbox"]]:
                    replied_by[m["mailbox"]].add(c.key)
    for s in full:
        owner = s["owner_mailbox"]
        if s["awaiting_reply"]:
            r = row(owner)
            r["need_reply"] += 1
            r["sla_breached"] += int(s["sla_breached"])
        if s["due_status"] in ("overdue", "today"):
            row(owner or CRM_ONLY)["followups_due"] += 1
    for mb, r in lb.items():
        r["contacts_emailed"] = len(emailed[mb])
        r["replied_contacts"] = len(replied_by[mb])
        r["reply_rate"] = _rate(r["replied_contacts"], r["contacts_emailed"])
    rows = sorted(lb.values(), key=lambda r: (r["mailbox"] == CRM_ONLY, -r["sent_7d"], -r["sent_total"], -(r["reply_rate"] or 0)))
    for i, r in enumerate([r for r in rows if r["mailbox"] != CRM_ONLY], start=1):
        r["rank"] = i
    num_keys = ["sent_total", "sent_today", "sent_7d", "received_total", "contacts_emailed", "replied_contacts",
                "need_reply", "sla_breached", "followups_due"]
    totals = {k: sum(r[k] for r in rows) for k in num_keys}
    totals["reply_rate"] = _rate(totals["replied_contacts"], totals["contacts_emailed"])
    leaderboards = {"rows": rows, "totals": totals,
                    "cards": {"sent": totals["sent_total"], "sent_7d": totals["sent_7d"],
                              "need_reply": totals["need_reply"], "followups_due": totals["followups_due"]}}

    # ---------- Today's log ----------
    todays = []
    for c in contacts:
        for m in c.msgs:
            if m["_dt"].date() == today and (sel_set is None or m["mailbox"] in sel_set):
                todays.append({"time": m["_dt"].strftime("%H:%M") if m["source"] != "log" else "",
                               "dt": m["_dt"].isoformat(), "mailbox": m["mailbox"], "direction": m["direction"],
                               "contact": c.name, "type": c.type, "stage": vmap.get(c.key, {}).get("stage", c.stage),
                               "subject": m["subject"], "source": m["source"]})
    todays.sort(key=lambda x: x["dt"], reverse=True)

    # ---------- Pipeline & deals (CRM-wide, not mailbox-filtered) ----------
    def by_stage(items):
        out = {s: [] for s in STAGES}
        for it in items:
            out.setdefault(it["stage"] if it["stage"] in STAGES else "Prospect", []).append(it)
        return out
    roster = by_stage([{"name": s["name"], "stage": s["stage"], "sub": s["sub"], "email": s["email"],
                        "last_contact": s["last_contact"], "replied": s["replied"]} for s in full if s["type"] == "creator"])
    companies = {}
    for b in crm.get("brands", []):
        name = b.get("brand") or b.get("contact")
        cur = companies.get(name)
        stg = b["stage"] if b["stage"] in STAGES else "Prospect"
        def score(x):
            return 99 if x == "Deal" else (-1 if x == "Lost" else RANK.get(x, 0))
        if cur is None or score(stg) > score(cur["stage"]):
            companies[name] = {"name": name, "stage": stg, "category": b.get("category"),
                               "contacts": (cur or {}).get("contacts", 0)}
        if b.get("row_type") == "Contact":
            companies[name]["contacts"] = companies[name].get("contacts", 0) + 1
    for b in full:
        if b["type"] != "brand":
            continue
        name = b.get("company") or b["name"]
        if not name or name in companies:
            continue
        stg = b["stage"] if b["stage"] in STAGES else "Prospect"
        companies[name] = {"name": name, "stage": stg, "category": b.get("sub"), "contacts": 1, "source": "ClickUp"}
    brand_pipe = by_stage(list(companies.values()))
    cut_rate = float(crm.get("settings", {}).get("agency_cut") or cfg.get("agency_cut") or 0.2)
    deals = []
    for d in crm.get("deals", []):
        price = d.get("creator_price") or 0
        cut = d.get("cut") if d.get("cut") is not None else round(price * cut_rate, 2)
        total = d.get("brand_total") if d.get("brand_total") is not None else price + cut
        stage = d.get("stage") or "Negotiating"
        paid = (d.get("payment") or "").lower() == "paid" or stage == "Paid"
        dl = _d(d.get("deadline"), tz)
        deals.append({**{k: d.get(k) for k in ("brand", "creators", "brief", "usage", "delivered", "payment")},
                      "stage": stage, "creator_price": price, "cut": cut, "brand_total": total, "paid": paid,
                      "open": stage not in ("Paid", "Lost") and not (paid and (d.get("delivered") or "").lower() == "yes"),
                      "deadline": _ds(dl), "days_left": (dl - today).days if dl else None, "source": "CRM"})
    have = {(d.get("brand") or "").lower() for d in deals if d.get("brand")}
    for t in (clickup or {}).get("tasks", []):
        if t.get("type") != "deal":
            continue
        name = t.get("name") or "Untitled"
        if name.lower() in have:
            continue
        stage = t.get("stage") or "Negotiating"
        if stage not in STAGES:
            stage = "Negotiating"
        deals.append({"brand": name, "creators": "", "brief": "", "usage": "", "delivered": "",
                      "payment": "", "stage": stage, "creator_price": 0, "cut": 0, "brand_total": 0,
                      "paid": False, "open": stage not in ("Paid", "Lost"), "deadline": None,
                      "days_left": None, "source": "ClickUp", "clickup_status": t.get("status")})
        have.add(name.lower())
    open_deals = [d for d in deals if d["open"]]
    pipeline = {
        "creators_by_stage": {k: len(v) for k, v in roster.items()},
        "creator_roster": roster,
        "brands_by_stage": {k: len(v) for k, v in brand_pipe.items()},
        "brand_pipeline": brand_pipe,
        "creators_by_sub": dict(Counter((s["sub"] or "Unassigned") for s in full if s["type"] == "creator").most_common()),
        "deals": deals, "open_deals": len(open_deals),
        "open_deal_value": round(sum(d["brand_total"] for d in open_deals), 2),
        "total_deal_value": round(sum(d["brand_total"] for d in deals if d["stage"] != "Lost"), 2),
        "revenue_paid": round(sum(d["cut"] for d in deals if d["paid"]), 2),
        "revenue_unpaid": round(sum(d["cut"] for d in deals if not d["paid"] and d["stage"] != "Lost"), 2),
        "upcoming_deadlines": sorted([d for d in open_deals if d["deadline"]], key=lambda d: d["deadline"])[:20],
        "agency_cut": cut_rate,
    }

    kpis = {
        "replies_waiting": len(waiting), "sla_breached": sum(1 for s in waiting if s["sla_breached"]),
        "followups_due_today": sum(1 for s in view if s["due_status"] == "today"),
        "followups_overdue": overdue_n, "final_due": len(final_due),
        "sent_today": sent_today, "daily_target": target, "sent_7d": last7,
        "creator_reply_rate": creators_rb["rate"], "brand_reply_rate": brands_rb["rate"],
        "open_deals": len(open_deals), "revenue_unpaid": pipeline["revenue_unpaid"],
        "revenue_paid": pipeline["revenue_paid"], "contacts": len(view),
    }
    return {
        "generated_at": now.isoformat(), "today": _ds(today), "timezone": str(tz),
        "selected_mailboxes": sel, "mailboxes": mailboxes, "cadence": cad,
        "kpis": kpis, "action_items": action, "insights": insights, "calendar": calendar,
        "leaderboards": leaderboards, "todays_log": todays, "pipeline": pipeline,
        "data_notes": {"unmatched_messages": unmatched, "crm_file": crm.get("file"),
                       "creators": len(crm.get("creators", [])), "brand_rows": len(crm.get("brands", [])),
                       "log_rows": len(crm.get("log", [])), "deal_rows": len(crm.get("deals", [])),
                       "clickup_tasks": len((clickup or {}).get("tasks", [])),
                       "clickup_lists": (clickup or {}).get("lists") or []},
    }


