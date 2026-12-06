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
CADENCE_RIZQ = {"followups": 1, "gap_days": 3, "skip_weekends": True, "reply_sla_hours": 24}
# Old Sparkstate Outreaches dashboard: 5 touches, 2 business days apart, 24h SLA.
CADENCE_SPARKSTATE = {"followups": 4, "gap_days": 2, "skip_weekends": True, "reply_sla_hours": 24}

DEFAULTS = {
    "agency_name": "Rizq Creation",
    "agency_domain": "rizqcreation.com",
    "timezone": "America/New_York",
    "cadence": dict(CADENCE_RIZQ),
    "daily_send_target": 50,          # emails to send per day (floor)
    "daily_find_target": 50,          # new contacts to find per day (floor)
    "per_inbox_send_cap": 35,         # soft cap on emails per mailbox per day
    "bounce_rate_max": 0.03,          # warn when bounce rate exceeds this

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
        "clickup": {
            "enabled": True,
            "auto_discover": False,
            "folder": "Rizq Creation",
            "lists": [
                {"id": "901423439770", "name": "Creators", "type": "creator"},
                {"id": "901423439771", "name": "Brands", "type": "brand"},
                {"id": "901423439772", "name": "Deals", "type": "deal"},
                {"id": "901423439773", "name": "Activity Log", "type": "outreach"},
            ],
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
                    "last_contact": ["Last contact"], "next_followup": ["Next follow-up"],
                    "personalization": ["Personalization", "Personalization line", "Opener"],
                    "email_verified": ["Verified email", "Email verified", "Verified"]},
        "brand": {"email": ["Email"], "category": ["Category"], "company": ["Brand"],
                  "trade": ["Trade"], "last_contact": ["Last contact"], "next_followup": ["Next follow-up"],
                  "personalization": ["Personalization", "Personalization line", "Opener"],
                  "email_verified": ["Verified email", "Email verified", "Verified"]},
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
        if isinstance(v, dict) and isinstance(out.get(k), dict):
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
