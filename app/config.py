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
    "daily_send_target": 50,
    "auto_refresh_minutes": 0,          # 0 = off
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
        "clickup": {"enabled": True, "lists": [], "auto_discover": True},  # lists [] = auto-discover
        "csv_import": {"enabled": True, "folder": "imports"},
    },
    # Old ClickUp status -> CRM stage (from the Lists tab of the workbook).
    "clickup_status_map": {
        "need review": "Prospect", "need to reach": "Prospect", "qualified": "Prospect",
        "to do": "Prospect", "backlog": "Prospect", "prospect": "Prospect", "drafted": "Prospect",
        "not contacted": "Prospect", "research brands": "Prospect",
        "contacted": "Contacted", "fu1": "Contacted", "fu2": "Contacted", "fu3": "Contacted",
        "fu4": "Contacted", "final one": "Contacted", "never replied": "Contacted",
        "reached out": "Contacted", "initial email sent": "Contacted", "follow up": "Contacted",
        "first follow-up pending": "Contacted", "second follow-up pending": "Contacted",
        "third follow-up pending": "Contacted", "fourth follow-up pending": "Contacted",
        "in coverstion": "In conversation", "in conversation": "In conversation",
        "in progress": "In conversation", "works with ma": "In conversation",
        "negotiating": "Negotiating", "developing contract": "Negotiating", "contract": "Negotiating",
        "looking for influncers": "Negotiating",
        "lock $$🤝": "Deal", "deal": "Deal", "locked": "Deal", "🤝 deal 🤝": "Deal",
        "launching campaign": "Deal", "campaign complete": "Deal", "active campaign": "Deal",
        "active partner agency": "Lost", "not interested": "Lost", "went cold": "Lost",
        "not now": "Lost", "stopped": "Lost", "cancelled": "Lost",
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
