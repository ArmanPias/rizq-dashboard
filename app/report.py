from .adapters import youtube_rss
"""Report engine: joins CRM rows with email threads and computes every tab.

Pure function of (crm data, messages, clickup tasks, config, now, selected mailboxes), so it can
be re-run instantly from the cached raw data whenever the mailbox selector changes.
"""
import re
from collections import defaultdict, Counter
from datetime import datetime, date, timedelta
from zoneinfo import ZoneInfo
from .cadence import add_gap, step_label, business_days_between, next_business_day, next_touch_due, total_touches, to_date as cadence_to_date
from .util import norm_name
from .stages import (STAGES, RANK, FUNNEL_STEPS, REPLIED_STAGES, PRE_CONTACT_STAGES,
                     normalize_stage, deal_is_open, is_closed_status)
from .adapters import clickup as clickup_adapter

REPLIED_STATUSES = {"interested", "not now", "no"}
LOG_MAILBOX = "Outreach Log"
CRM_ONLY = "CRM only (no mailbox)"


def _parse_day(v):
    """Parse a YYYY-MM-DD (or datetime) into a date. None if missing or unusable."""
    if v in (None, ""):
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v).strip()[:10])
    except ValueError:
        return None


def inbox_states(cfg):
    """Collect per-inbox state from inbox_states and outreach_inboxes (dict entries)."""
    out = {}
    for src in ((cfg or {}).get("inbox_states") or [], (cfg or {}).get("outreach_inboxes") or []):
        if isinstance(src, dict):
            # {"email@x": "2026-12-20"} or {"email@x": {"warming_until": "..."}}
            items = src.items()
            for email, val in items:
                rec = val if isinstance(val, dict) else {"warming_until": val}
                rec = {**rec, "email": email}
                if rec.get("email"):
                    out[str(rec["email"]).strip().lower()] = rec
            continue
        for rec in src:
            if isinstance(rec, str):
                continue
            if isinstance(rec, dict) and (rec.get("email") or rec.get("address")):
                email = (rec.get("email") or rec.get("address")).strip().lower()
                out[email] = rec
    return out


def warming_until(cfg, email):
    """Date sends may start (exclusive of earlier days), or None if the inbox is not warming."""
    rec = inbox_states(cfg).get((email or "").strip().lower()) or {}
    return _parse_day(rec.get("warming_until") or rec.get("warmup_until") or rec.get("sends_start"))


def is_warming(cfg, email, today):
    until = warming_until(cfg, email)
    return bool(until and today < until)


def outreach_inboxes(cfg, mailboxes, today):
    """Ready vs warming outreach mailboxes. Capacity uses ready inboxes only."""
    raw = (cfg or {}).get("outreach_inboxes") or []
    emails = []
    for x in raw:
        if isinstance(x, str) and x.strip():
            emails.append(x.strip())
        elif isinstance(x, dict) and (x.get("email") or x.get("address")):
            emails.append((x.get("email") or x.get("address")).strip())
    if not emails:
        emails = [m for m in (mailboxes or []) if m and m not in (LOG_MAILBOX, CRM_ONLY)]
    # Known warming inboxes still count as listed even when nothing is connected yet.
    for email in inbox_states(cfg):
        if email and email not in {e.lower() for e in emails}:
            # Only add when we have no connected/configured list to extend? If outreach_inboxes
            # was empty and mailboxes empty, surface configured warming inboxes so capacity
            # can explain a zero with the warm-up banner instead of inventing nothing.
            if not raw and not mailboxes:
                emails.append(email)
    seen, listed = set(), []
    for e in emails:
        k = e.lower()
        if k in seen:
            continue
        seen.add(k)
        listed.append(e)
    ready, warming = [], []
    for e in listed:
        until = warming_until(cfg, e)
        if until and today < until:
            warming.append({"email": e, "warming_until": until.isoformat(), "sends_start": until.isoformat()})
        else:
            ready.append(e)
    return {"listed": listed, "ready": ready, "warming": warming}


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
    if not d:
        return None
    if isinstance(d, datetime):
        return d.date().isoformat()
    if isinstance(d, date):
        return d.isoformat()
    return str(d)[:10]


class Contact:
    __slots__ = ("key", "name", "type", "company", "stage", "reply_status", "emails", "followup_num",
                 "manual_last", "override", "sub", "gate", "score", "row", "source", "clickup_status",
                 "msgs", "aliases", "trade", "personalization", "email_verified", "found_date",
                 "touch_num", "draft", "dnc", "priority", "inbox", "fu_flag", "truth")

    def __init__(self, **kw):
        for k in self.__slots__:
            setattr(self, k, kw.get(k))
        self.emails = list(self.emails or [])
        self.msgs = []
        self.aliases = list(self.aliases or [])


def clickup_live(clickup):
    """True when this refresh successfully pulled ClickUp (empty lists still count as live)."""
    if not clickup or clickup.get("ok") is False or clickup.get("error"):
        return False
    # A payload with lists or an explicit ok=True, or tasks/lists from a successful fetch.
    return bool(clickup.get("ok") or clickup.get("lists") is not None or clickup.get("source") in ("rizq_creation", "sheets"))


def build_contacts(crm, clickup, tz, use_crm=True):
    contacts = []
    if use_crm:
        for c in crm.get("creators", []):
            contacts.append(Contact(key=f"creator:{c['row']}", name=c["name"], type="creator", company=None,
                                    stage=normalize_stage(c["stage"]), reply_status=c.get("reply_status"), emails=c.get("emails"),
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
                                    stage=normalize_stage(b["stage"]), reply_status=b.get("reply_status"), emails=b.get("emails"),
                                    followup_num=b.get("followup_num"),
                                    manual_last=_d(b.get("last_contact_manual"), tz) or _d(b.get("date_pitched"), tz),
                                    override=_d(b.get("next_override"), tz), sub=b.get("category"), row=b["row"],
                                    source="CRM"))
    by_email, by_name = _index(contacts)
    for t in (clickup or {}).get("tasks", []):
        typ = t.get("type") or "creator"
        if typ in ("outreach", "activity", "deal"):
            continue
        emails = list(t.get("emails") or [])
        hit = None
        if use_crm:
            hit = next((by_email[e] for e in emails if e in by_email), None) or by_name.get(norm_name(t["name"]))
        if hit:
            hit.clickup_status = t.get("status")
            hit.stage = normalize_stage(t.get("stage") or t.get("status"), typ)
            for e in emails:
                if e not in hit.emails:
                    hit.emails.append(e)
            if t.get("last_contact"):
                hit.manual_last = _d(t.get("last_contact"), tz) or hit.manual_last
            if t.get("next_followup") or t.get("due_date"):
                hit.override = _d(t.get("next_followup") or t.get("due_date"), tz) or hit.override
            if t.get("sub") and not hit.sub:
                hit.sub = t.get("sub")
            if t.get("trade"):
                hit.trade = t.get("trade")
            if t.get("personalization"):
                hit.personalization = t.get("personalization")
            if t.get("email_verified") is not None:
                hit.email_verified = t.get("email_verified")
            if t.get("found_date") or t.get("date_created"):
                hit.found_date = _d(t.get("found_date") or t.get("date_created"), tz) or hit.found_date
            if t.get("touch_num") is not None:
                hit.touch_num = t.get("touch_num")
            if t.get("draft") is not None:
                hit.draft = t.get("draft")
        else:
            c = Contact(key=f"clickup:{t['id']}", name=t["name"], type=typ,
                        company=t.get("company"),
                        stage=normalize_stage(t.get("stage") or t.get("status"), typ),
                        emails=emails, source="ClickUp", clickup_status=t.get("status"),
                        sub=t.get("sub"),
                        manual_last=_d(t.get("last_contact"), tz),
                        override=_d(t.get("next_followup") or t.get("due_date"), tz),
                        trade=t.get("trade"),
                        personalization=t.get("personalization"),
                        email_verified=t.get("email_verified"),
                        found_date=_d(t.get("found_date") or t.get("date_created"), tz),
                        touch_num=t.get("touch_num"),
                        draft=t.get("draft"), dnc=t.get("dnc"), priority=t.get("priority"),
                        inbox=t.get("inbox"), fu_flag=t.get("followup_flag"), truth=t.get("truth"),
                        score=t.get("score"),
                        aliases=[t["company"]] if t.get("company") and t.get("company") != t["name"] else [])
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


def _due_status(due, today, now):
    if due is None:
        return None
    if isinstance(due, datetime):
        due_day = due.date()
        try:
            late = due < now
        except TypeError:
            late = due_day < today
        if late:
            return "overdue"
        return "today" if due_day == today else "upcoming"
    if due < today:
        return "overdue"
    return "today" if due == today else "upcoming"


def contact_state(c, msgs, cad, today, now):
    followups = int(cad.get("followups") or 0)
    total = total_touches(cad)
    followups = total - 1
    sla = float(cad.get("reply_sla_hours") or 24)
    sent = [m for m in msgs if m["direction"] == "sent"]
    recv = [m for m in msgs if m["direction"] == "received"]
    stage = c.stage if c.stage in STAGES else normalize_stage(c.stage)
    if stage in PRE_CONTACT_STAGES and sent:
        stage = "Contacted"
    rs = (c.reply_status or "").lower()
    replied = bool(recv) or rs in REPLIED_STATUSES or stage in REPLIED_STAGES
    # Any reply stops the sequence and moves the contact to Replied (unless already further along).
    if replied and stage in PRE_CONTACT_STAGES | {"Contacted"}:
        stage = "Replied"
    last_sent_dt = sent[-1]["_dt"] if sent else None
    touch_num = getattr(c, "touch_num", None)
    # Sheet mode: Touch # and Next Follow-up Date are the sheet's own formulas. Use them, never recompute.
    auth = bool(cad.get("authoritative"))
    dnc = bool(getattr(c, "dnc", False))
    if auth and touch_num is not None:
        touches = int(touch_num)
        last_sent = c.manual_last if touches else None
        last_sent_dt = last_sent
    elif sent:
        touches = len(sent)
        last_sent = sent[-1]["_dt"].date()
    elif touch_num is not None:
        touches = int(touch_num)
        last_sent = c.manual_last if touches else None
        last_sent_dt = last_sent
    elif c.followup_num is not None and stage not in PRE_CONTACT_STAGES:
        touches = int(c.followup_num) + 1
        last_sent = c.manual_last
        last_sent_dt = last_sent
    else:
        touches = 0 if stage in PRE_CONTACT_STAGES else (1 if stage == "Contacted" else 0)
        last_sent = c.manual_last if touches else None
        last_sent_dt = last_sent
    last_msg = msgs[-1] if msgs else None
    last_contact = max([d for d in [last_msg["_dt"].date() if last_msg else None, c.manual_last] if d], default=None)
    awaiting = bool(last_msg and last_msg["direction"] == "received" and stage != "Lost")
    age_h = (now - last_msg["_dt"]).total_seconds() / 3600 if awaiting else None
    st = {
        "key": c.key, "name": c.name, "type": c.type, "company": c.company, "stage": stage,
        "crm_stage": c.stage, "reply_status": c.reply_status, "email": c.emails[0] if c.emails else None,
        "sub": c.sub, "trade": getattr(c, "trade", None),
        "found_date": _ds(getattr(c, "found_date", None)),
        "personalization": getattr(c, "personalization", None),
        "email_verified": getattr(c, "email_verified", None),
        "ready": bool(getattr(c, "personalization", None) and getattr(c, "email_verified", None) is True and c.emails),
        "draft": getattr(c, "draft", None),
        "dnc": dnc, "inbox": getattr(c, "inbox", None), "priority": getattr(c, "priority", None),
        "truth": getattr(c, "truth", None), "followup_flag": getattr(c, "fu_flag", None),
        "source": c.source, "row": c.row, "clickup_status": c.clickup_status,
        "touches": touches, "total_touches": total, "replied": replied,
        "last_contact": _ds(last_contact), "last_sent": _ds(last_sent),
        "last_received": recv[-1]["_dt"].isoformat() if recv else None,
        "awaiting_reply": awaiting, "awaiting_hours": round(age_h, 1) if age_h is not None else None,
        "sla_breached": bool(awaiting and age_h > sla),
        "last_subject": last_msg["subject"] if last_msg else None,
        "owner_mailbox": last_msg["mailbox"] if last_msg else None,
        "next_due": None, "next_due_at": None, "next_step": None, "is_final": False, "due_status": None,
        "sequence_done": False, "missing_date": False, "planned": [], "lost_reason": None,
    }
    in_cadence = stage == "Contacted" and not replied and touches > 0 and not dnc
    if in_cadence and touches < total:
        if auth:
            due = c.override  # the sheet's Next Follow-up Date, as is
        else:
            # Prefer a Next Follow-up Date typed in the source (e.g. out-of-office push).
            due = c.override or (next_touch_due(last_sent_dt or last_sent, c.type, touches - 1, cad) if (last_sent_dt or last_sent) else None)
        flag = (getattr(c, "fu_flag", None) or "").lower()
        if due is None and auth and ("overdue" in flag or "due" in flag):
            # No date but the sheet's Follow-up flag says it is due: honor the flag.
            st["next_due"] = _ds(today)
            st["next_due_at"] = _ds(today)
            st["next_step"] = step_label(touches, followups, cad)
            st["is_final"] = touches == followups
            st["due_status"] = "overdue" if "overdue" in flag else "today"
            st["due_from_flag"] = True
            st["planned"].append({"date": _ds(today), "step": st["next_step"]})
        elif due is None:
            st["missing_date"] = True
        else:
            st["next_due"] = _ds(due)
            st["next_due_at"] = due.isoformat() if isinstance(due, datetime) else _ds(due)
            st["next_step"] = step_label(touches, followups, cad)
            st["is_final"] = touches == followups
            st["due_status"] = _due_status(due, today, now)
            if auth and st["due_status"] == "upcoming" and ("overdue" in flag or "due today" in flag):
                st["due_status"] = "overdue" if "overdue" in flag else "today"
            d = due
            for i in range(touches, total):
                st["planned"].append({"date": _ds(d), "step": step_label(i, followups, cad)})
                if auth:
                    break  # later dates are the sheet's to compute
                if i + 1 < total:
                    d = next_touch_due(d, c.type, i, cad)
    elif in_cadence and touches >= total:
        st["sequence_done"] = True
        if not auth:
            st["stage"] = "Lost"
            st["lost_reason"] = cad.get("lost_reason") or "no reply"
    return st


def _rate(n, d):
    return round(n / d, 4) if d else None


def log_category(typ):
    """Outreach Log Type -> send | reply | bounce | optout | other.
    Reply variants look like "Reply – interested" (en dash or hyphen). A blank Type is a send
    (old logs had no Type)."""
    t = re.sub(r"\s+", " ", str(typ or "").replace("\u2013", "-").replace("\u2014", "-").strip().lower())
    if not t or t in ("initial", "follow-up", "follow up", "followup"):
        return "send"
    if t.startswith("reply"):
        return "reply"
    if t.startswith("bounce"):
        return "bounce"
    if t.startswith("opt"):
        return "optout"
    return "other"


def log_is_positive(typ):
    t = str(typ or "").replace("\u2013", "-").replace("\u2014", "-").lower()
    return "interested" in t and "not interested" not in t


def sheet_log_rows(clickup, tz, sends_only=True):
    """Outreach Log rows (creators and brands combined) as events, whether or not they match a
    contact: the sends are what count against each inbox's daily cap. Reply, Bounce and Opt-out rows
    are not sends; with sends_only=False every row is returned (see log_performance)."""
    out = []
    for r in (clickup or {}).get("log_sends") or []:
        cat = log_category(r.get("type"))
        if sends_only and cat != "send":
            continue
        dt = _dt((r.get("date") or "") + "T12:00:00", tz)
        if dt:
            out.append({"id": f"sheetlog:{len(out)}", "thread_id": None, "mailbox": r.get("inbox") or LOG_MAILBOX,
                        "direction": "sent", "date": dt.isoformat(), "_dt": dt, "kind": r.get("kind"),
                        "counterpart_email": None, "counterpart_name": r.get("name"),
                        "subject": r.get("subject") or (r.get("type") or "Outreach"), "source": "log",
                        "step": r.get("touch"), "log_type": r.get("type"), "log_cat": cat,
                        "log_key": r.get("key"), "cta": r.get("cta"), "log_order": r.get("order") or 0})
    return out


CTA_MIN_SENDS = 100


def log_performance(rows):
    """Reply / positive-reply / bounce rates from Outreach Log rows (all categories).
    Each Reply or Bounce row is attributed to the most recent send (Initial / Follow-up) for the same
    creator/contact (Creator ID or Contact key, else name) on or before its date; that send's Touch #
    and CTA variant are used. Rates are per send row."""
    def ident(m, by_name=False):
        k = None if by_name else m.get("log_key")
        return (m.get("kind") or "", "k:" + str(k).strip().lower()) if k else \
            (m.get("kind") or "", "n:" + norm_name(m.get("counterpart_name")))

    sends = [m for m in rows if m.get("log_cat") == "send"]
    by_id, by_name = defaultdict(list), defaultdict(list)
    for i, m in enumerate(sends):
        m = dict(m, _i=i)
        by_id[ident(m)].append(m)
        by_name[ident(m, True)].append(m)

    def attributed(m):
        cands = by_id.get(ident(m)) or []
        if not cands or not m.get("log_key"):
            cands = by_name.get(ident(m, True)) or cands
        def on_or_before(c):
            cd, md = c["_dt"].date(), m["_dt"].date()
            if cd != md:
                return cd < md
            # Same day and same log: the send must be listed above the reply/bounce row.
            return c.get("kind") != m.get("kind") or (c.get("log_order") or 0) <= (m.get("log_order") or 0)
        prior = [c for c in cands if on_or_before(c)]
        if not prior:
            return None
        return max(prior, key=lambda c: (c["_dt"].date(), c.get("log_order") or 0, c["_i"]))

    def blank():
        return {"sends": 0, "replies": 0, "positive": 0, "bounces": 0}

    overall, inbox, touch, cta, subj = blank(), defaultdict(blank), defaultdict(blank), defaultdict(blank), defaultdict(blank)
    for m in sends:
        overall["sends"] += 1
        inbox[m["mailbox"]]["sends"] += 1
        touch[m.get("step")]["sends"] += 1
        cta[m.get("cta")]["sends"] += 1
        s_lbl = (m.get("subject") or "").strip()
        if s_lbl:
            subj[s_lbl]["sends"] += 1
    unattributed = 0
    for m in rows:
        cat = m.get("log_cat")
        if cat not in ("reply", "bounce"):
            continue
        a = attributed(m)
        fields = []
        if cat == "reply":
            fields.append("replies")
            if log_is_positive(m.get("log_type")):
                fields.append("positive")
        else:
            fields.append("bounces")
        boxes = [overall, inbox[(a or m)["mailbox"]]]
        if a is None:
            if cat == "reply":
                unattributed += 1
        else:
            boxes += [touch[a.get("step")], cta[a.get("cta")]]
            s_lbl = (a.get("subject") or "").strip()
            if s_lbl:
                boxes.append(subj[s_lbl])
        for b in boxes:
            for f in fields:
                b[f] += 1

    def rates(b):
        return {**b, "reply_rate": _rate(b["replies"], b["sends"]),
                "positive_reply_rate": _rate(b["positive"], b["sends"]),
                "bounce_rate": _rate(b["bounces"], b["sends"])}

    def tkey(k):
        return (k is None, k if isinstance(k, int) else 0)

    by_inbox = [dict(rates(b), inbox=k) for k, b in sorted(inbox.items(), key=lambda x: str(x[0]))]
    by_touch = [dict(rates(b), touch=k) for k, b in sorted(touch.items(), key=lambda x: tkey(x[0]))]
    by_subject = [
        dict(rates(b), subject=k)
        for k, b in sorted(subj.items(), key=lambda x: (-x[1]["sends"], -x[1]["replies"], x[0].lower()))[:25]
    ]
    total_sends = overall["sends"] or 0
    # Inbox split always includes arman@ and pias@ for side-by-side comparison
    split_map = {r["inbox"].lower(): r for r in by_inbox if isinstance(r.get("inbox"), str)}
    inbox_split = []
    for addr in ("arman@rizqcreation.us", "pias@rizqcreation.us"):
        r = split_map.get(addr) or dict(rates(blank()), inbox=addr)
        inbox_split.append({**r, "share_pct": round((r["sends"] / total_sends) * 100.0, 1) if total_sends else 0.0})
    for addr, r in split_map.items():
        if addr not in ("arman@rizqcreation.us", "pias@rizqcreation.us"):
            inbox_split.append({**r, "share_pct": round((r["sends"] / total_sends) * 100.0, 1) if total_sends else 0.0})

    cum_r = 0
    followup_trends = []
    for r in by_touch:
        cum_r += r["replies"]
        t_num = r["touch"]
        lbl = f"Touch {t_num}" if isinstance(t_num, int) else "Untagged"
        followup_trends.append({
            **r,
            "label": lbl,
            "cumulative_replies": cum_r,
            "cumulative_reply_rate": _rate(cum_r, total_sends),
        })

    return {
        "overall": rates(overall),
        "by_inbox": by_inbox,
        "by_touch": by_touch,
        "by_cta": [dict(rates(b), cta=k or "Untagged", too_early=b["sends"] < CTA_MIN_SENDS)
                   for k, b in sorted(cta.items(), key=lambda x: (x[0] is None, str(x[0])))],
        "by_subject": by_subject,
        "inbox_split": inbox_split,
        "followup_trends": followup_trends,
        "cta_min_sends": CTA_MIN_SENDS,
        "unattributed_replies": unattributed,
    }


RIZQ_VERTICALS = (
    "Automotive & Mechanics",
    "DIY & Home Builds",
    "Construction",
    "Electrical",
    "HVAC",
    "Plumbing",
)


def _brand_fits_vertical(brand, vertical):
    fit = " ".join(str(x or "") for x in (brand.get("creators_fit"), brand.get("category_group"), brand.get("category"))).lower()
    univ = str(brand.get("universal") or "").strip().lower() in ("yes", "true", "1")
    if univ:
        return True
    v = vertical.lower()
    if "automotive" in v:
        return any(k in fit for k in ("auto", "mechanic", "car", "vehicle", "truck", "garage", "dashcam"))
    if "diy" in v:
        return any(k in fit for k in ("diy", "home", "woodwork", "maker", "workshop", "renovat"))
    if "construction" in v:
        return any(k in fit for k in ("construct", "builder", "carpent", "contractor", "framing", "tool", "workwear", "boot"))
    if "electrical" in v:
        return any(k in fit for k in ("electric", "solar", "power", "wiring", "lineman"))
    if "hvac" in v:
        return any(k in fit for k in ("hvac", "heating", "cooling", "climate"))
    if "plumbing" in v:
        return any(k in fit for k in ("plumb", "pipe"))
    return False


def build_weekly_calendar(log_all, full_states, today):
    """Build a 14-day (this week Mon-Sun + next week Mon-Sun) calendar from Sheet logs & follow-up dates."""
    monday = today - timedelta(days=today.weekday())
    days = []
    by_day = {}
    for offset in range(14):
        d = monday + timedelta(days=offset)
        ds = d.isoformat()
        entry = {
            "date": ds,
            "weekday": d.strftime("%a"),
            "day_num": d.day,
            "month": d.strftime("%b"),
            "label": d.strftime("%a %b ") + str(d.day),
            "is_today": d == today,
            "is_past": d < today,
            "is_weekend": d.weekday() >= 5,
            "week_index": 0 if offset < 7 else 1,
            "emailed": [],
            "due": [],
            "overdue": [],
            "upcoming": [],
        }
        days.append(entry)
        by_day[ds] = entry

    overdue_items = []
    for m in (log_all or []):
        if m.get("log_cat") != "send":
            continue
        ds = m["_dt"].date().isoformat()
        if ds in by_day:
            by_day[ds]["emailed"].append({
                "name": m.get("counterpart_name") or "Unknown",
                "kind": m.get("kind") or "creator",
                "inbox": m.get("mailbox"),
                "touch": m.get("step"),
                "subject": m.get("subject"),
                "cta": m.get("cta"),
            })

    for s in (full_states or []):
        nf = s.get("next_due") or s.get("next_followup")
        if not nf:
            continue
        item = {
            "id": s.get("id"),
            "name": s.get("name"),
            "company": s.get("company"),
            "kind": s.get("type") or "creator",
            "inbox": s.get("inbox"),
            "touch": s.get("touch_num"),
            "status": s.get("status"),
            "due_date": nf,
            "due_status": s.get("due_status"),
        }
        if s.get("due_status") == "overdue":
            overdue_items.append(item)
            if nf in by_day:
                by_day[nf]["overdue"].append(item)
        elif s.get("due_status") == "today":
            if nf in by_day:
                by_day[nf]["due"].append(item)
        elif nf in by_day:
            by_day[nf]["upcoming"].append(item)

    for d in days:
        d["counts"] = {
            "emailed": len(d["emailed"]),
            "due": len(d["due"]),
            "overdue": len(d["overdue"]),
            "upcoming": len(d["upcoming"]),
        }

    return {
        "week_start": monday.isoformat(),
        "today": today.isoformat(),
        "days": days,
        "overdue_queue": overdue_items,
        "totals": {
            "emailed_this_week": sum(d["counts"]["emailed"] for d in days if d["week_index"] == 0),
            "due_today": sum(d["counts"]["due"] for d in days if d["is_today"]),
            "overdue": len(overdue_items),
            "upcoming_14d": sum(d["counts"]["upcoming"] for d in days),
        },
    }


def build_catalog_analytics(creators_catalog, brands_catalog, log_perf, send_capacity):
    """Merge tracked YouTube RSS state into creators and compute Rizq 6-vertical & SVG ring metrics."""
    tracked_data = youtube_rss.load_tracked().get("creators") or {}
    creators_out = []
    eng_vals = []
    creators_with_email = 0
    creators_with_pricing = 0

    for c in (creators_catalog or []):
        tinfo = tracked_data.get(c["id"]) or {}
        if c.get("engagement_pct") is not None:
            eng_vals.append(c["engagement_pct"])
        if c.get("emails"):
            creators_with_email += 1
        if (c.get("pricing") or {}).get("has_estimate"):
            creators_with_pricing += 1
        creators_out.append({
            **c,
            "tracked": bool(tinfo.get("tracked")),
            "rss_last_refreshed": tinfo.get("last_refreshed_at"),
            "rss_error": tinfo.get("error"),
            "rss_snapshot": tinfo.get("snapshot"),
        })

    total_c = len(creators_out)
    total_b = len(brands_catalog or [])
    verified_b = sum(1 for b in (brands_catalog or []) if b.get("rep_readiness") in ("Verified P1", "Verified P2/P3"))
    strong_sig_b = sum(1 for b in (brands_catalog or []) if b.get("spending_signal") == "Strong")
    tracked_n = sum(1 for c in creators_out if c["tracked"])

    verticals = []
    for v in RIZQ_VERTICALS:
        c_cnt = sum(1 for c in creators_out if c.get("vertical") == v)
        b_cnt = sum(1 for b in (brands_catalog or []) if _brand_fits_vertical(b, v))
        verticals.append({"vertical": v, "creators": c_cnt, "brands": b_cnt})
    other_c = sum(1 for c in creators_out if c.get("vertical") not in RIZQ_VERTICALS)
    if other_c:
        verticals.append({"vertical": "Other", "creators": other_c, "brands": 0})

    avg_eng = round(sum(eng_vals) / len(eng_vals), 2) if eng_vals else None
    overall_rr = ((log_perf or {}).get("overall") or {}).get("reply_rate")
    reply_rate_pct = round(overall_rr * 100.0, 1) if overall_rr is not None else 0.0
    rep_ready_pct = round((verified_b / total_b) * 100.0, 1) if total_b else 0.0
    pricing_cov_pct = round((creators_with_pricing / total_c) * 100.0, 1) if total_c else 0.0
    email_cov_pct = round((creators_with_email / total_c) * 100.0, 1) if total_c else 0.0

    cap = (send_capacity or {}).get("capacity") or 0
    needed = (send_capacity or {}).get("needed") or 0
    cap_pct = round(min(100.0, (needed / cap) * 100.0), 1) if cap else 0.0

    rings = {
        "avg_engagement_pct": avg_eng,
        "reply_rate_pct": reply_rate_pct,
        "rep_readiness_pct": rep_ready_pct,
        "pricing_coverage_pct": pricing_cov_pct,
        "email_coverage_pct": email_cov_pct,
        "capacity_utilization_pct": cap_pct,
        "tracked_creators": tracked_n,
        "verified_brands": verified_b,
        "strong_signal_brands": strong_sig_b,
    }
    return creators_out, verticals, rings


STATUS_ORDER = ["New", "Prospect", "Contacted", "Replied", "Negotiating", "Won", "Lost", "Closed"]


def compute(crm, messages, clickup, cfg, now=None, selected=None):
    tz = ZoneInfo(cfg.get("timezone") or "America/New_York")
    now = (now or datetime.now(tz)).astimezone(tz)
    today = now.date()
    cad = cfg["cadence"]
    bm = cfg["benchmarks"]
    target = int(cfg.get("daily_send_target") or 50)

    live = clickup_live(clickup)
    sheets_mode = bool(clickup and clickup.get("source") == "sheets")
    use_crm = not live and not sheets_mode  # sheets/ClickUp is the pipeline when the pull succeeded
    sheet_settings = (clickup or {}).get("settings") or {} if sheets_mode else {}
    if sheets_mode:
        # The sheet's formulas are the source of truth; Settings tab can narrow touches.
        cad = {**cad, "authoritative": True}
        mt = sheet_settings.get("max_touches")
        if mt:
            cad = {**cad, "total_touches": int(mt), "followups": int(mt) - 1}
    sheet_inboxes = [i["email"] for i in sheet_settings.get("inboxes", []) if i.get("email")]
    cfg_in = {**cfg, "outreach_inboxes": sheet_inboxes or cfg.get("outreach_inboxes") or []}
    cap_default = int(sheet_settings.get("daily_cap") or cfg.get("per_inbox_send_cap") or 35)
    cap_by = {i["email"]: int(i["cap"]) for i in sheet_settings.get("inboxes", []) if i.get("email") and i.get("cap")}

    def cap_for(email):
        return int(cap_by.get((email or "").lower()) or cap_default)

    contacts = build_contacts(crm, clickup, tz, use_crm=use_crm)
    all_msgs = list(messages)
    log_sent, log_all = [], []
    if sheets_mode:
        log_sent = sheet_log_rows(clickup, tz) if live else []
        log_all = sheet_log_rows(clickup, tz, sends_only=False) if live else []
        all_msgs += [{k: v for k, v in m.items() if k != "_dt"} for m in log_sent]
    elif live:
        all_msgs += clickup_adapter.activity_messages(clickup, cfg)
    else:
        all_msgs += log_messages(crm)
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
        keys = ["key", "name", "type", "company", "stage", "email", "sub", "trade", "owner_mailbox", "last_contact",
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
        "replied_needs_response": [slim(s, "inbox", "priority") for s in view
                                   if sheets_mode and s["stage"] == "Replied" and not s["dnc"]],
        "missing_date": [slim(s, "crm_stage") for s in view if s["missing_date"]],
        "upcoming": [slim(s) for s in sorted([s for s in view if s["due_status"] == "upcoming"], key=lambda s: s["next_due"])][:50],
    }

    # ---------- Insights ----------
    def funnel(kind):
        rows = [s for s in view if s["type"] == kind]
        n = len(rows)
        by = Counter(s["stage"] for s in rows)

        def reached(s, stage):
            if stage == "New":
                return True
            if stage == "Replied":
                if s["replied"]:
                    return True
            if s["stage"] == "Lost":
                return stage == "Prospect"
            return RANK.get(s["stage"], -1) >= RANK.get(stage, 99)

        out, prev = [], None
        for st in FUNNEL_STEPS:
            count = sum(1 for s in rows if reached(s, st))
            conv_prev = (round(count / prev, 4) if prev else (1 if n else None))
            # If previous step was 0, conversion is None (not 0/0).
            if prev == 0:
                conv_prev = None
            out.append({
                "step": st, "count": count, "in_stage": by.get(st, 0),
                "conv_from_prev": conv_prev,
                "conv_from_top": (round(count / n, 4) if n else None),
            })
            prev = count
        res = {"steps": out, "lost": by.get("Lost", 0), "total": n, "closed": 0}
        if kind == "brand" and sheets_mode:
            ns = sum(1 for s in rows if (s.get("clickup_status") or "").strip().lower() in ("", "not started"))
            if ns:
                res["steps"] = [{"step": "Not started", "count": ns, "in_stage": ns, "conv_from_prev": None, "conv_from_top": None}] + \
                    [dict(x, count=x["count"] - ns) if x["step"] == "New" else x for x in out]
        return res

    def rate_block(kind):
        rows = [s for s in view if s["type"] == kind]
        contacted = [s for s in rows if s["stage"] not in PRE_CONTACT_STAGES]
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

    if sheets_mode:
        sent_view = [m for m in log_sent if sel_set is None or m["mailbox"] in sel_set]
    else:
        sent_view = [m for m in view_msgs if m["direction"] == "sent"]
    replied_contacts = sum(1 for s in view if s["replied"] and s["stage"] not in PRE_CONTACT_STAGES)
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
    n_contacted = sum(1 for s in view if s["stage"] not in PRE_CONTACT_STAGES)
    obs = _rate(replied_contacts, n_contacted)
    use_rate = obs if obs is not None and n_contacted >= 50 else (bm["creator_low"] + bm["creator_high"]) / 2
    week_end = today + timedelta(days=7)
    scheduled = sum(1 for s in view for p in s["planned"] if today <= date.fromisoformat(p["date"]) < week_end)
    overdue_n = sum(1 for s in view if s["due_status"] == "overdue")
    projection = {
        "pace_per_day": pace, "sent_last_7d": last7, "projected_sends_next_week": round(pace * 5),
        "projected_new_replies": round(pace * 5 * use_rate, 1), "reply_rate_used": round(use_rate, 4),
        "rate_basis": "observed" if (obs is not None and n_contacted >= 50) else "benchmark (under 50 contacted)",
        "scheduled_followups_next_7d": scheduled, "overdue_followups": overdue_n,
        "target_week": target * 5, "target_week_replies": round(target * 5 * use_rate, 1),
    }
    # Batch send queue: due follow-ups first, then fresh prospects (gate passed, best score first).
    queue = [dict(slim(s), queue_reason="Follow-up " + ("overdue" if s["due_status"] == "overdue" else "due today")) for s in sorted(due, key=lambda s: s["next_due"])]
    # Fresh prospects belong to no mailbox yet, so they are queued whatever the selector says.
    def not_started(s):
        return sheets_mode and s["type"] == "brand" and (s.get("clickup_status") or "").strip().lower() in ("", "not started")
    prospects = [s for s in full if s["stage"] in PRE_CONTACT_STAGES and s["touches"] == 0 and not s.get("dnc") and not not_started(s)]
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
                label = "Our reply" if got_reply else step_label(idx, int(cad.get("followups") or 0), cad)
                idx += 0 if got_reply else 1
            elif m["direction"] == "bounce":
                label = "Bounce"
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
    week_dates = [_ds(today + timedelta(days=i)) for i in range(7)]
    week_days = [{"date": d, "weekend": date.fromisoformat(d).weekday() >= 5, "today": d == _ds(today)} for d in week_dates]
    week_rows = []
    for row in cal_rows:
        ev = {d: row["events"].get(d, []) for d in week_dates if row["events"].get(d)}
        # Surface overdue planned work on today even if the original date is outside the 7 days.
        if row.get("next_due") and row["next_due"] < _ds(today):
            ev.setdefault(_ds(today), []).append({"kind": "overdue", "label": "Overdue"})
        if ev:
            week_rows.append({**{k: row[k] for k in ("key", "name", "type", "stage", "touches", "total", "next_due")}, "events": ev})
    calendar_7d = {"days": week_days, "rows": week_rows[:200], "total_rows": len(week_rows)}

    # ---------- Leaderboards (always ALL mailboxes) ----------
    lb = {}
    def row(mb):
        return lb.setdefault(mb, {"mailbox": mb, "sent_total": 0, "sent_today": 0, "sent_7d": 0, "received_total": 0,
                                  "contacts_emailed": 0, "replied_contacts": 0, "need_reply": 0, "sla_breached": 0,
                                  "followups_due": 0, "bounces": 0, "over_cap": False})
    for mb in mailboxes:
        row(mb)
    for mb in (cfg_in.get("outreach_inboxes") or []):
        row(mb.lower() if isinstance(mb, str) else mb)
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
            elif m["direction"] == "bounce":
                r["bounces"] += 1
            else:
                r["received_total"] += 1
                if c.key in emailed[m["mailbox"]]:
                    replied_by[m["mailbox"]].add(c.key)
    if sheets_mode:
        # Sends per inbox come from the combined Outreach Logs (creators + brands), matched or not.
        for r_ in lb.values():
            r_["sent_total"] = r_["sent_today"] = r_["sent_7d"] = 0
        for m in log_sent:
            r_ = row(m["mailbox"])
            r_["sent_total"] += 1
            if m["_dt"].date() == today:
                r_["sent_today"] += 1
            if (today - m["_dt"].date()).days < 7:
                r_["sent_7d"] += 1
    for s in full:
        owner = s["owner_mailbox"] or (s.get("inbox") if sheets_mode else None)
        if s["awaiting_reply"]:
            r = row(owner)
            r["need_reply"] += 1
            r["sla_breached"] += int(s["sla_breached"])
        if s["due_status"] in ("overdue", "today"):
            row(owner or CRM_ONLY)["followups_due"] += 1
    inbox_cap = cap_default
    for mb, r in lb.items():
        r["contacts_emailed"] = len(emailed[mb])
        r["replied_contacts"] = len(replied_by[mb])
        r["reply_rate"] = _rate(r["replied_contacts"], r["contacts_emailed"])
        r["inbox_cap"] = cap_for(r["mailbox"])
        r["warming"] = is_warming(cfg, r["mailbox"], today)
        r["warming_until"] = warming_until(cfg, r["mailbox"]).isoformat() if warming_until(cfg, r["mailbox"]) else None
        # Warming inboxes are not flagged for being over cap or for sending nothing.
        r["over_cap"] = (not r["warming"]) and r["sent_today"] > r["inbox_cap"]
        r["bounce_rate"] = _rate(r["bounces"], r["sent_total"]) if r["bounces"] or r["sent_total"] else None
    rows = sorted(lb.values(), key=lambda r: (r["mailbox"] == CRM_ONLY, -r["sent_7d"], -r["sent_total"], -(r["reply_rate"] or 0)))
    for i, r in enumerate([r for r in rows if r["mailbox"] != CRM_ONLY], start=1):
        r["rank"] = i
    num_keys = ["sent_total", "sent_today", "sent_7d", "received_total", "contacts_emailed", "replied_contacts",
                "need_reply", "sla_breached", "followups_due", "bounces"]
    totals = {k: sum(r[k] for r in rows) for k in num_keys}
    totals["reply_rate"] = _rate(totals["replied_contacts"], totals["contacts_emailed"])
    totals["bounce_rate"] = _rate(totals["bounces"], totals["sent_total"])
    totals["inbox_cap"] = inbox_cap
    totals["over_cap"] = sum(1 for r in rows if r.get("over_cap"))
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
        if any(it["stage"] == "Not started" for it in items):
            out = {"Not started": [], **out}
        for it in items:
            out.setdefault(it["stage"] if it["stage"] in out else "Prospect", []).append(it)
        return out
    roster = by_stage([{"name": s["name"], "stage": s["stage"], "sub": s["sub"], "email": s["email"],
                        "last_contact": s["last_contact"], "replied": s["replied"],
                        "lost_reason": s.get("lost_reason")} for s in full if s["type"] == "creator"])
    companies = {}
    def score(x):
        return 99 if x == "Won" else (-1 if x == "Lost" else RANK.get(x, 0))
    if use_crm:
        for b in crm.get("brands", []):
            name = b.get("brand") or b.get("contact")
            cur = companies.get(name)
            stg = b["stage"] if b["stage"] in STAGES else normalize_stage(b["stage"])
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
        if sheets_mode and (b.get("clickup_status") or "").strip().lower() in ("", "not started"):
            stg = "Not started"  # blank Outreach Status on the Brand Contacts sheet
        companies[name] = {"name": name, "stage": stg, "category": b.get("sub"), "contacts": 1, "source": "ClickUp"}
    brand_pipe = by_stage(list(companies.values()))
    cut_rate = float(crm.get("settings", {}).get("agency_cut") or cfg.get("agency_cut") or 0.2)
    deals = []
    if use_crm:
        for d in crm.get("deals", []):
            price = d.get("creator_price") or 0
            cut = d.get("cut") if d.get("cut") is not None else round(price * cut_rate, 2)
            total = d.get("brand_total") if d.get("brand_total") is not None else price + cut
            stage = d.get("stage") or "Negotiating"
            paid = (d.get("payment") or "").lower() == "paid" or stage == "Paid"
            dl = _d(d.get("deadline"), tz)
            deals.append({**{k: d.get(k) for k in ("brand", "creators", "brief", "usage", "delivered", "payment")},
                          "stage": stage, "creator_price": price, "cut": cut, "brand_total": total, "paid": paid,
                          "open": deal_is_open(stage, paid=paid, delivered=d.get("delivered") or ""),
                          "deadline": _ds(dl), "days_left": (dl - today).days if dl else None, "source": "CRM"})
    have = {(d.get("brand") or "").lower() for d in deals if d.get("brand")}
    if live:
        for t in (clickup or {}).get("tasks", []):
            if t.get("type") != "deal":
                continue
            name = t.get("brand") or t.get("name") or "Untitled"
            if name.lower() in have:
                continue
            price = t.get("creator_price") or 0
            cut = t.get("cut") if t.get("cut") is not None else round((price or 0) * cut_rate, 2)
            total = t.get("brand_total") if t.get("brand_total") is not None else (price or 0) + cut
            stage = t.get("stage") or "Negotiating"
            payment = t.get("payment") or ""
            paid = (payment or "").lower() == "paid" or stage == "Paid"
            dl = _d(t.get("deadline") or t.get("due_date"), tz)
            deals.append({"brand": name, "creators": t.get("creators") or "",
                          "brief": t.get("brief") or "", "usage": t.get("usage") or "",
                          "delivered": t.get("delivered") or "", "payment": payment,
                          "stage": stage, "creator_price": price or 0, "cut": cut or 0,
                          "brand_total": total or 0, "paid": paid,
                          "open": deal_is_open(stage, paid=paid, delivered=t.get("delivered") or ""),
                          "deadline": _ds(dl), "days_left": (dl - today).days if dl else None,
                          "source": "ClickUp", "clickup_status": t.get("status"), "url": t.get("url")})
            have.add(name.lower())
    open_deals = [d for d in deals if d["open"]]
    trade_rows = [s for s in full if s.get("trade")]
    by_trade = {}
    if trade_rows:
        for srow in trade_rows:
            by_trade.setdefault(srow["trade"], {"trade": srow["trade"], "creators": 0, "brands": 0})
            if srow["type"] == "creator":
                by_trade[srow["trade"]]["creators"] += 1
            elif srow["type"] == "brand":
                by_trade[srow["trade"]]["brands"] += 1
    pipeline = {
        "creators_by_stage": {k: len(v) for k, v in roster.items()},
        "creator_roster": roster,
        "brands_by_stage": {k: len(v) for k, v in brand_pipe.items()},
        "brand_pipeline": brand_pipe,
        "creators_by_sub": dict(Counter((s["sub"] or "Unassigned") for s in full if s["type"] == "creator").most_common()),
        "by_trade": sorted(by_trade.values(), key=lambda x: -(x["creators"] + x["brands"])) if by_trade else [],
        "deals": deals, "open_deals": len(open_deals),
        "open_deal_value": round(sum(d["brand_total"] for d in open_deals), 2),
        "total_deal_value": round(sum(d["brand_total"] for d in deals if d["stage"] not in ("Lost", "Closed")), 2),
        "revenue_paid": round(sum(d["cut"] for d in deals if d["paid"]), 2),
        "revenue_unpaid": round(sum(d["cut"] for d in deals if not d["paid"] and d["stage"] not in ("Lost", "Closed")), 2),
        "upcoming_deadlines": sorted([d for d in open_deals if d["deadline"]], key=lambda d: d["deadline"])[:20],
        "agency_cut": cut_rate,
    }

    bounce_msgs = [m for m in view_msgs if m.get("direction") == "bounce"]
    cu_bounce = any((t.get("bounced") or t.get("direction") == "bounce")
                    for t in (clickup or {}).get("tasks", [])
                    if t.get("type") in ("outreach", "activity"))
    bounce_available = bool(bounce_msgs or cu_bounce)
    bounce_rate = _rate(len(bounce_msgs), len(sent_view)) if bounce_available and sent_view else (0 if bounce_available and not bounce_msgs else None)
    bounce_max = float(cfg.get("bounce_rate_max") or 0.03)
    bounce_warning = bounce_rate is not None and bounce_rate > bounce_max

    contacts_by_stage = {st: sum(1 for s in view if s["stage"] == st) for st in STAGES}
    overall_rate = _rate(
        (creators_rb["replied"] or 0) + (brands_rb["replied"] or 0),
        (creators_rb["contacted"] or 0) + (brands_rb["contacted"] or 0),
    )
    kpis = {
        "replies_waiting": len(waiting), "sla_breached": sum(1 for s in waiting if s["sla_breached"]),
        "followups_due_today": sum(1 for s in view if s["due_status"] == "today"),
        "followups_overdue": overdue_n, "final_due": len(final_due),
        "sent_today": sent_today, "daily_target": target, "sent_7d": last7,
        "creator_reply_rate": creators_rb["rate"], "brand_reply_rate": brands_rb["rate"],
        "reply_rate": overall_rate,
        "open_deals": len(open_deals), "revenue_unpaid": pipeline["revenue_unpaid"],
        "revenue_paid": pipeline["revenue_paid"],
        "revenue": round(pipeline["revenue_paid"] + pipeline["revenue_unpaid"], 2),
        "contacts": len(view),
        "contacts_by_stage": contacts_by_stage,
        "creators": sum(1 for s in view if s["type"] == "creator"),
        "brands": sum(1 for s in view if s["type"] == "brand"),
        "found_today": sum(1 for s in view if s.get("found_date") == _ds(today)),
        "find_target": int(cfg.get("daily_find_target") or 50),
        "inbox_cap": cap_default,
        "bounce_rate": bounce_rate, "bounce_rate_max": bounce_max,
        "bounce_warning": bounce_warning, "bounce_available": bounce_available,
        "bounces": len(bounce_msgs),
        "inboxes_over_cap": sum(1 for r in (leaderboards.get("rows") or []) if r.get("over_cap")),
        "ready_fields_present": any(s.get("personalization") not in (None, "") or s.get("email_verified") is not None for s in full),
        "ready_for_outreach": sum(1 for s in view if s.get("ready")),
    }
    book = (clickup or {}).get("brand_book") if sheets_mode else None
    brand_tracking = ((book or {}).get("tracking") or {})

    def status_counts(kind):
        out = {k: 0 for k in STATUS_ORDER}
        for t in (clickup or {}).get("tasks", []):
            if t.get("type") != kind:
                continue
            raw_st = (t.get("status") or "").strip()
            if kind == "brand" and raw_st.lower() in ("", "not started"):
                k = "Not started"  # blank Outreach Status on the Brand Contacts sheet
            else:
                k = "Closed" if t.get("closed") else normalize_stage(raw_st or "New")
            out[k] = out.get(k, 0) + 1
        return out

    pipeline["creator_status_counts"] = status_counts("creator")
    pipeline["brand_status_counts"] = status_counts("brand") if brand_tracking.get("present") else None
    pipeline["brand_status_order"] = (["Not started"] if (pipeline["brand_status_counts"] or {}).get("Not started") else []) + STATUS_ORDER if pipeline["brand_status_counts"] is not None else None
    if sheets_mode and book:
        kpis["brands"] = book["totals"]["brands"]
        kpis["brand_contacts"] = book["totals"]["contacts"]
        kpis["brand_p1_contacts"] = book["contacts_by_priority"].get("P1", 0)
        kpis["brand_tracking"] = bool(brand_tracking.get("present"))
    kpis["creators_by_status"] = pipeline["creator_status_counts"]
    kpis["deals_available"] = not sheets_mode
    kpis["won"] = pipeline["creator_status_counts"].get("Won", 0)
    kpis["negotiating"] = pipeline["creator_status_counts"].get("Negotiating", 0)
    n_creator_tasks = sum(1 for t in (clickup or {}).get("tasks", []) if t.get("type") == "creator")
    n_brand_tasks = sum(1 for t in (clickup or {}).get("tasks", []) if t.get("type") == "brand")
    n_deal_tasks = sum(1 for t in (clickup or {}).get("tasks", []) if t.get("type") == "deal")
    starting_fresh = live and n_creator_tasks == 0 and n_brand_tasks == 0 and n_deal_tasks == 0
    closed_n = int((clickup or {}).get("closed_count") or 0)
    empty = {}
    if starting_fresh or (live and n_creator_tasks == 0):
        empty["creators"] = "Starting fresh: add creators in the Creator Tracker sheet (Creators tab)"
    if (starting_fresh or (live and n_brand_tasks == 0)) and not (sheets_mode and book and brand_tracking.get("present") is False and book.get("available")):
        empty["brands"] = ("Brand outreach tracking (Status, Outreach Inbox, Touch #) is not in the Brand Contacts sheet yet. "
                           "Brand pipeline columns will appear when it is." if sheets_mode else
                           "Starting fresh: add brands to the Brand Contacts sheet")
    if (starting_fresh or (live and n_deal_tasks == 0)) and not sheets_mode:
        empty["deals"] = "Deals are not tracked in the sheets yet."
    if sheets_mode:
        empty["deals"] = "Deals are not tracked in the two sheets yet, so there is nothing to show (nothing is invented)."
    if not waiting and not fu_due and not final_due:
        empty["queue"] = ("Nothing in today's queue. When a creator replies or a follow-up comes due, it will show up here."
                          if not starting_fresh else
                          "Starting fresh: today's queue fills once creators are added to the Creator Tracker sheet and outreach begins.")
    if not todays:
        empty["activity"] = "No sends logged today. Rows added to the Outreach Log tabs will appear here."
    if not calendar_7d["rows"]:
        empty["calendar"] = "The 7-day cadence calendar will fill in as you send emails and log activity."
    errs = (clickup or {}).get("errors") or {}
    snap = bool((clickup or {}).get("snapshot"))
    if sheets_mode:
        source = ("snapshot" if snap else "sheets") if live else "not_connected"
        def sheet_state(which):
            if not live:
                return "error" if errs.get(which) else "off"
            if errs.get(which):
                return "error"
            return "snapshot" if snap else "connected"
        sources_meta = {"creators_sheet": sheet_state("creators"), "brands_sheet": sheet_state("brands"),
                        "inbox": "idle", "backup": "idle"}
        backup_label = None
        not_connected_label = None if live else (
            "Google Sheets are not connected yet. Add the service account key in Settings, then share both sheets with its email as Viewer.")
        snapshot_label = (f"Showing a saved snapshot ({(clickup or {}).get('as_of') or 'time unknown'}). "
                          "Live sync starts once the service account key is added in Settings.") if (live and snap) else None
    else:
        source = "clickup" if live else "backup"
        sources_meta = {"sheets": "connected" if live else "off",
                        "inbox": "connected" if any(m.get("source") in ("gmail", "csv") for m in messages) else "idle",
                        "backup": "idle" if live else "in_use"}
        backup_label = None if live else "Showing the workbook backup because the data source is unreachable."
        not_connected_label = snapshot_label = None
    meta = {
        "source": source, "mode": "sheets" if sheets_mode else "legacy",
        "starting_fresh": starting_fresh,
        "empty": empty,
        "stages": STAGES,
        "funnel_steps": FUNNEL_STEPS,
        "status_order": STATUS_ORDER,
        "closed_count": closed_n,
        "closed_tasks": (clickup or {}).get("closed_tasks") or [],
        "backup_label": backup_label,
        "not_connected_label": not_connected_label,
        "snapshot_label": snapshot_label,
        "as_of": (clickup or {}).get("as_of"),
        "sheet_errors": errs,
        "deals_available": not sheets_mode,
        "sources": sources_meta,
    }
    # ---------- Daily handoffs (Crew Manager) + send capacity ----------
    find_target = int(cfg.get("daily_find_target") or 50)
    send_target = int(cfg.get("daily_send_target") or 50)
    # Prospects added today: found_date is real when ClickUp (or a found-date field) provides it.
    prospects_today = sum(1 for s in full if s.get("found_date") == _ds(today))
    first_emails_due = sum(
        1 for s in full
        if s["stage"] in PRE_CONTACT_STAGES and s["touches"] == 0 and s.get("email") and not s.get("dnc") and not not_started(s)
    )
    # Draft count only when a draft field is actually present on at least one row.
    draft_rows = [s for s in full if s.get("draft") is not None]
    drafts_available = bool(draft_rows)
    drafts_ready = sum(1 for s in draft_rows if s.get("draft") is True)
    fu_due_n = sum(1 for s in view if s["due_status"] in ("overdue", "today"))
    replies_unanswered = len(waiting)
    overdue_fu = overdue_n
    inbox_load = replies_unanswered + overdue_fu

    boxes = outreach_inboxes(cfg_in, mailboxes, today)
    # Surface known warming inboxes even when they are not in the connected list, so the
    # banner and pause state can appear (they still do not count toward capacity unless listed).
    seen_w = {w["email"].lower() for w in boxes["warming"]}
    for email, rec in inbox_states(cfg).items():
        until = warming_until(cfg, email)
        if until and today < until and email not in seen_w:
            boxes["warming"].append({"email": rec.get("email") or email, "warming_until": until.isoformat(), "sends_start": until.isoformat()})
            seen_w.add(email)
    start_dates = [_parse_day(w.get("sends_start") or w.get("warming_until")) for w in boxes["warming"]]
    start_dates = [d for d in start_dates if d]
    floors_start = min(start_dates) if start_dates else None
    # Floors and Blocker highlighting stay paused while every outreach inbox is still
    # warming, or before the first send date. They become active on that date.
    paused_warmup = (not boxes["ready"]) and (bool(boxes["warming"]) or (floors_start is not None and today < floors_start))
    floors_active = not paused_warmup

    def _step(sid, owner, label, value, target=None, available=True, note=None, short=None, floor=False):
        display = "–" if not available or value is None else (
            f"{value} / {target}" if target is not None else str(value)
        )
        if paused_warmup:
            short = False
        elif short is None:
            # Daily floors only count as a miss once they are active (warm-up end date).
            if floor and not floors_active:
                short = False
            else:
                short = bool(available and value is not None and target is not None and value < target)
        return {"id": sid, "owner": owner, "label": label, "value": value if available else None,
                "target": target, "display": display, "available": available, "short": short,
                "blocker": False, "note": note, "floor": floor, "paused": paused_warmup}

    pause_note = None
    if paused_warmup and floors_start:
        pause_note = "Paused for warm-up · floors start " + floors_start.strftime("%b ") + str(floors_start.day)
    elif paused_warmup:
        pause_note = "Paused for warm-up"

    handoff_steps = [
        _step("researcher", "Researcher", "Prospects added today", prospects_today, find_target, True,
              note=pause_note, floor=True),
        _step("outreach", "Outreach", "Drafts / first emails due",
              first_emails_due, send_target, True,
              note=(pause_note or (None if drafts_available else "Drafts – (no draft field yet)")),
              floor=True),
        _step("arman", "Arman", "Sends today", sent_today, None, True, short=False,
              note=pause_note if paused_warmup else None),
        _step("inbox", "Inbox & Ops", "Replies unanswered + follow-ups overdue",
              inbox_load, None, True,
              note=pause_note if paused_warmup else f"{replies_unanswered} unanswered · {overdue_fu} overdue",
              short=False if paused_warmup else inbox_load > 0),
    ]
    blocker_id = None
    if floors_active:
        for step in handoff_steps:
            if step["short"] and blocker_id is None:
                step["blocker"] = True
                blocker_id = step["id"]
    handoffs = {
        "steps": handoff_steps, "blocker": blocker_id,
        "paused": paused_warmup,
        "floors_active": floors_active,
        "floors_start": _ds(floors_start),
        "eod_note": "Inbox & Ops posts an end-of-day summary in the IMA Team room; this view does not ingest it.",
    }

    cap_n = cap_default
    ready_n = len(boxes["ready"])
    capacity_available = bool(boxes["listed"])
    capacity = sum(cap_for(e) for e in boxes["ready"]) if capacity_available else None
    needed = first_emails_due + fu_due_n
    over = bool(capacity_available and capacity is not None and needed > capacity)
    # If every listed inbox is still warming, prefer the warm-up banner over a red
    # "add a warmed inbox" / zero-send warning. A ready inbox that is still short still warns.
    warming_explains = bool(boxes["warming"]) and not boxes["ready"]
    warn = over and not warming_explains and not paused_warmup
    banner = None
    if boxes["warming"]:
        labels = []
        for d0 in sorted({w["sends_start"] for w in boxes["warming"]}):
            dd = date.fromisoformat(d0)
            labels.append(dd.strftime("%b ") + str(dd.day))
        banner = "Warm-up: sends start ~" + ", ".join(labels)
    send_capacity = {
        "needed": needed,
        "first_emails_due": first_emails_due,
        "followups_due": fu_due_n,
        "capacity": capacity,
        "inboxes": ready_n,
        "inboxes_listed": len(boxes["listed"]),
        "inbox_cap": cap_n,
        "inbox_list": boxes["ready"],
        "warming": boxes["warming"],
        "available": capacity_available,
        "over": over,
        "warning": "add a warmed inbox" if warn else None,
        "warmup_banner": banner,
        "warming_inboxes": boxes["warming"],
    }

    lbrows = {r_["mailbox"].lower(): r_ for r_ in leaderboards["rows"] if isinstance(r_["mailbox"], str)}
    inbox_today = []
    for e in boxes["listed"]:
        r_ = lbrows.get(e.lower()) or {}
        warm = is_warming(cfg_in, e, today)
        wu = warming_until(cfg_in, e)
        cap_e = cap_for(e)
        sent_e = r_.get("sent_today", 0)
        fu_e = sum(1 for s_ in full if (s_.get("inbox") or "").lower() == e.lower() and s_["due_status"] in ("overdue", "today"))
        rem = None if warm else max(0, cap_e - sent_e)
        inbox_today.append({"inbox": e, "sent_today": sent_e, "cap": cap_e, "remaining": rem,
                            "followups_due": fu_e, "new_sends_available": None if warm else max(0, (rem or 0) - fu_e),
                            "warming": warm, "warming_until": wu.isoformat() if wu else None,
                            "over_cap": (not warm) and sent_e > cap_e,
                            "sent_7d": r_.get("sent_7d", 0)})
    kpis["send_needed"] = needed
    kpis["send_capacity"] = capacity
    kpis["send_capacity_warning"] = bool(warn)
    kpis["warming_inboxes"] = len(boxes["warming"])
    kpis["floors_active"] = floors_active
    kpis["floors_start"] = _ds(floors_start)
    kpis["paused_warmup"] = paused_warmup

    log_perf_out = log_performance([m for m in log_all if sel_set is None or m["mailbox"] in sel_set]) if sheets_mode else None
    creators_cat_raw = (clickup or {}).get("creators_catalog") or []
    brands_cat_raw = (clickup or {}).get("brands_catalog") or []
    creators_cat, vertical_breakdown, overview_rings = build_catalog_analytics(
        creators_cat_raw, brands_cat_raw, log_perf_out, send_capacity
    )
    weekly_cal = build_weekly_calendar(log_all, full, today)

    return {
        "generated_at": now.isoformat(), "today": _ds(today), "timezone": str(tz),
        "selected_mailboxes": sel, "mailboxes": mailboxes, "cadence": cad,
        "kpis": kpis, "action_items": action, "insights": insights, "calendar": calendar,
        "calendar_7d": calendar_7d,
        "leaderboards": leaderboards, "todays_log": todays, "pipeline": pipeline,
        "log_performance": log_perf_out,
        "creators_catalog": creators_cat,
        "brands_catalog": brands_cat_raw,
        "cross_link_stats": (clickup or {}).get("cross_link_stats") if sheets_mode else None,
        "weekly_calendar": weekly_cal,
        "vertical_breakdown": vertical_breakdown,
        "overview_rings": overview_rings,
        "meta": meta, "handoffs": handoffs, "send_capacity": send_capacity,
        "inbox_today": inbox_today,
        "brand_book": book if sheets_mode else None,
        "hygiene": (clickup or {}).get("hygiene") if sheets_mode else None,
        "sheets": ({"as_of": clickup.get("as_of"), "via": clickup.get("via"), "snapshot": snap, "errors": errs,
                    "tracking": clickup.get("tracking"), "counts": clickup.get("counts"),
                    "log_rows_today": sum(1 for m in log_sent if m["_dt"].date() == today),
                    "log_rows": len(log_sent)} if sheets_mode else None),
        "data_notes": {"unmatched_messages": unmatched, "crm_file": crm.get("file"),
                       "creators": 0 if live else len(crm.get("creators", [])),
                       "brand_rows": 0 if live else len(crm.get("brands", [])),
                       "log_rows": 0 if live else len(crm.get("log", [])),
                       "deal_rows": len(deals),
                       "clickup_tasks": len((clickup or {}).get("tasks", [])),
                       "clickup_lists": (clickup or {}).get("lists") or [],
                       "pipeline_source": source,
                       "workbook_ignored": live},
    }


