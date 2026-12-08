"""Settings stored in config.json next to the app. Missing keys fall back to DEFAULTS."""
import copy, json, os, threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config.json"
CACHE_DIR = ROOT / "data-cache"
TOKENS_DIR = ROOT / "tokens"
CREDS_DIR = ROOT / "credentials"
IMPORTS_DIR = ROOT / "imports"
SAMPLE_DIR = ROOT / "sample"
for d in (CACHE_DIR, TOKENS_DIR, CREDS_DIR, IMPORTS_DIR):
    d.mkdir(exist_ok=True)

# Rizq brief: first email + 1 follow-up, 3-day gap.
CADENCE_RIZQ = {
    "followups": 1, "gap_days": 3, "skip_weekends": True, "reply_sla_hours": 24,
    "gaps": [{"business_days": 3, "skip_weekends": True}],
}
# Old Sparkstate Outreaches dashboard: 5 touches, 2 business days apart, 24h SLA.
CADENCE_SPARKSTATE = {
    "followups": 4, "gap_days": 2, "skip_weekends": True, "reply_sla_hours": 24,
    "gaps": [{"business_days": 2, "skip_weekends": True} for _ in range(4)],
}
# Researcher course sequence (IMA Team, Dec 6 2026): 4 touches.
# Gaps is a per-step list (after Touch 1, after FU1, after FU2):
#   Creators: FU1 = 1 business day after Touch 1; FU2 = 2 business days after FU1;
#             Touch 4 (last) = 2 business days after FU2 (prefer Tue/Thu, never weekend).
#   Brands: FU1 after 24h, then the same 2-business-day gaps.
# No reply after Touch 4 → Lost, reason "no reply". Any reply stops the sequence.
CADENCE_COURSE = {
    "followups": 3, "gap_days": 2, "skip_weekends": True, "reply_sla_hours": 24,
    "total_touches": 4, "lost_reason": "no reply",
    "gaps": [
        {"creator_business_days": 1, "brand_hours": 24, "skip_weekends": True},
        {"business_days": 2, "prefer_tue_thu": True, "skip_weekends": True},
        {"business_days": 2, "prefer_tue_thu": True, "skip_weekends": True},
    ],
}
# Creator Tracker / Brand sheets (Dec 8, 2026, Arman): at most 4 touches; waits of 3, 4, 5 and 7
# business days (after touch 1, 2, 3 and the 7 before closing out). Replies and Do-Not-Contact stop
# the sequence. Touch # and Next Follow-up Date are the sheet's own formulas and are never recomputed
# here; these gaps are only used by non-sheet (sample/backup) data and for labels.
CADENCE_TRACKER = {
    "followups": 3, "gap_days": 3, "skip_weekends": True, "reply_sla_hours": 24,
    "total_touches": 4, "lost_reason": "no reply",
    "gaps": [{"business_days": 3, "skip_weekends": True}, {"business_days": 4, "skip_weekends": True},
             {"business_days": 5, "skip_weekends": True}, {"business_days": 7, "skip_weekends": True}],
}
CADENCE_PRESETS = {"tracker": CADENCE_TRACKER, "rizq": CADENCE_RIZQ, "sparkstate": CADENCE_SPARKSTATE, "course": CADENCE_COURSE}

DEFAULTS = {
    "agency_name": "Rizq Creation",
    "agency_domain": "rizqcreation.com",
    "timezone": "America/New_York",
    "cadence": dict(CADENCE_TRACKER),
    "daily_send_target": 50,          # emails to send per day (floor)
    "daily_find_target": 50,          # new contacts to find per day (floor)
    "per_inbox_send_cap": 35,         # soft cap on emails per mailbox per day
    "bounce_rate_max": 0.03,          # warn when bounce rate exceeds this
    # Outreach mailboxes used for send-capacity (inboxes × per_inbox_send_cap).
    # The Settings tab INBOXES table of the Creator Tracker overrides this when the sheet is connected.
    "outreach_inboxes": ["arman@rizqcreation.us", "pias@rizqcreation.us"],
    # Per-inbox state. An inbox with warming_until (YYYY-MM-DD) is excluded from send
    # capacity until that date (sends may start on that day). Both outreach inboxes are in
    # warm-up until Dec 20, 2026 (sends start about then).
    "inbox_states": [
        {"email": "arman@rizqcreation.us", "warming_until": "2026-12-20"},
        {"email": "pias@rizqcreation.us", "warming_until": "2026-12-20"},
    ],

    "auto_refresh_minutes": 5,          # 0 = off
    "agency_cut": 0.20,                 # used when the Deals tab has no computed cut
    "sample_mode": False,
    "benchmarks": {
        "creator_low": 0.03, "creator_high": 0.05, "creator_great": 0.10,
        "brand_low": 0.01, "brand_high": 0.03,
        "spam_min_sent": 500, "spam_max_replies": 5,
    },
    "sources": {
        "crm_xlsx": {"enabled": True, "path": "crm/Rizq_Creation_CRM.xlsx"},
        "gsheet": {"enabled": False, "mode": "export_url", "export_url": "",
                    "sheet_id": "", "service_account_json": "credentials/service-account.json"},
        "gmail": {"enabled": True, "credentials_file": "credentials/credentials.json",
                   "lookback_days": 180, "max_messages_per_mailbox": 3000},
        # Google Sheets (read-only) replaced ClickUp on Dec 8, 2026. ClickUp is never called.
        "sheets": {
            "enabled": True,
            "key_path": "credentials/service-account.json",
            "min_refresh_minutes": 5,
            "ids": {"creators": "1eckPa7NKXNs__nUlEqeGYF95LRXIIgBD9FkqaGy-a_Q",
                    "brands": "1YOJM3kBxz6DcKGZPpK8xPAtaX4hEAPDb4JQE-uOCwcw"},
            "tabs": {"creators": {"creators": "Creators", "log": "Outreach Log", "settings": "Settings"},
                     "brands": {"brands": "Brands", "contacts": "Contacts", "log": "Outreach Log", "settings": "Settings"}},
            "columns": {},
        },
        "csv_import": {"enabled": True, "folder": "imports"},
    },
    # ClickUp / workbook status -> pipeline stage. Won replaces Deal; Replied replaces
    # "In conversation". Closed maps to Lost (and is flagged if any tasks use it).
    "clickup_status_map": {
        "new": "New", "to do": "New",
        "need review": "Prospect", "need to reach": "Prospect", "qualified": "Prospect",
        "backlog": "Prospect", "prospect": "Prospect", "drafted": "Prospect",
        "not contacted": "Prospect", "research brands": "Prospect",
        "contacted": "Contacted", "fu1": "Contacted", "fu2": "Contacted", "fu3": "Contacted",
        "fu4": "Contacted", "final one": "Contacted", "never replied": "Contacted",
        "reached out": "Contacted", "initial email sent": "Contacted", "follow up": "Contacted",
        "first follow-up pending": "Contacted", "second follow-up pending": "Contacted",
        "third follow-up pending": "Contacted", "fourth follow-up pending": "Contacted",
        "replied": "Replied", "in coverstion": "Replied", "in conversation": "Replied",
        "in progress": "Replied", "works with ma": "Replied",
        "negotiating": "Negotiating", "developing contract": "Negotiating", "contract": "Negotiating",
        "looking for influncers": "Negotiating",
        "won": "Won", "lock $$🤝": "Won", "deal": "Won", "locked": "Won", "🤝 deal 🤝": "Won",
        "launching campaign": "Won", "campaign complete": "Won", "active campaign": "Won",
        "lost": "Lost", "closed": "Lost",
        "active partner agency": "Lost", "not interested": "Lost", "went cold": "Lost",
        "not now": "Lost", "stopped": "Lost", "cancelled": "Lost",
    },
    # Custom-field names in ClickUp (first match wins). Crew Manager has not posted names yet;
    # add them here (or in Settings later) without a code change. Absence is fine.
    "clickup_fields": {
        "creator": {"email": ["Email"], "sub_niche": ["Sub-niche"], "trade": ["Trade"],
                    "touch_num": ["Touch #", "Touch number", "Touches", "Touch"],
                    "last_contact": ["Last Email Date", "Last email date", "Last Email", "Last contact"],
                    "next_followup": ["Next Follow-up Date", "Next follow-up date", "Next Follow-up", "Next follow-up"],
                    "personalization": ["Personalization", "Personalization line", "Opener"],
                    "email_verified": ["Verified email", "Email verified", "Verified"],
                    "draft": ["Draft", "Draft ready", "Drafted"]},
        "brand": {"email": ["Email"], "category": ["Category"], "company": ["Brand"],
                  "trade": ["Trade"],
                  "touch_num": ["Touch #", "Touch number", "Touches", "Touch"],
                  "last_contact": ["Last Email Date", "Last email date", "Last Email", "Last contact"],
                  "next_followup": ["Next Follow-up Date", "Next follow-up date", "Next Follow-up", "Next follow-up"],
                  "personalization": ["Personalization", "Personalization line", "Opener"],
                  "email_verified": ["Verified email", "Email verified", "Verified"],
                  "draft": ["Draft", "Draft ready", "Drafted"]},
        "deal": {"brand": ["Brand"], "creators": ["Creators"], "creator_price": ["Creator price"],
                 "cut": ["Agency cut"], "brand_total": ["Brand total", "Value"],
                 "deadline": ["Deadline"], "delivered": ["Delivered"], "payment": ["Payment"],
                 "brief": ["Brief"], "usage": ["Usage"]},
        "outreach": {"date": ["Date"], "direction": ["Direction"], "contact": ["Contact"],
                     "contact_email": ["Email"], "subject": ["Subject"], "step": ["Step"],
                     "bounce": ["Bounce", "Bounced", "Bounce status"]},
    },
}

_lock = threading.Lock()


def _merge(base, over):
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if k == "cadence" and isinstance(v, dict):
            out[k] = copy.deepcopy(v)  # a cadence is replaced as a whole, never mixed with another preset
        elif isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load():
    with _lock:
        data = {}
        if CONFIG_PATH.exists():
            try:
                data = json.loads(CONFIG_PATH.read_text())
            except Exception:
                data = {}
            # Migration: the old built-in default cadence (1 follow-up, 3 days), saved by an earlier
            # version, is dropped so the Creator Tracker cadence becomes the default (Dec 8, 2026).
            cad = data.get("cadence")
            if isinstance(cad, dict) and cad == {"followups": 1, "gap_days": 3, "skip_weekends": True, "reply_sla_hours": 24}:
                data.pop("cadence", None)
            data.get("sources", {}).pop("clickup", None)  # ClickUp is retired
        return _merge(DEFAULTS, data)


def save(cfg):
    with _lock:
        tmp = CONFIG_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(cfg, indent=2, ensure_ascii=False))
        os.replace(tmp, CONFIG_PATH)


def update(patch):
    cfg = _merge(load(), patch)
    save(cfg)
    return cfg


def resolve(path_str):
    """Relative paths are relative to the app folder, so the folder can move to a Mac."""
    if not path_str:
        return None
    p = Path(os.path.expanduser(path_str))
    return p if p.is_absolute() else ROOT / p
