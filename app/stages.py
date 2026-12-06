"""Pipeline stages for the Rizq Creation dashboard (Crew Manager spec, Dec 6 2026).

Canonical creator/brand stages:
  New → Prospect → Contacted → Replied → Negotiating → Won / Lost
Closed is not a pipeline column: treat it as Lost and flag the list if it is not empty.
Won replaces the old "Deal" stage. Older status names are mapped as harmless aliases.
"""

STAGES = ["New", "Prospect", "Contacted", "Replied", "Negotiating", "Won", "Lost"]
# Rank for funnel "reached this far". Lost is terminal and has no rank.
RANK = {s: i for i, s in enumerate(STAGES) if s != "Lost"}
FUNNEL_STEPS = ["New", "Prospect", "Contacted", "Replied", "Negotiating", "Won"]
# Stages that mean the contact has replied (or gone further).
REPLIED_STAGES = {"Replied", "Negotiating", "Won"}
# Not yet in outreach.
PRE_CONTACT_STAGES = {"New", "Prospect"}
# Deal-list stages that mean the deal is no longer open.
CLOSED_DEAL_STAGES = {"Won", "Lost", "Paid", "Closed"}

# Raw ClickUp / workbook names → canonical stage. Keys are matched case-insensitively.
ALIASES = {
    "new": "New", "to do": "New", "todo": "New",
    "prospect": "Prospect", "backlog": "Prospect", "need review": "Prospect",
    "need to reach": "Prospect", "qualified": "Prospect", "drafted": "Prospect",
    "not contacted": "Prospect", "research brands": "Prospect",
    "reach out / drafted": "Prospect", "planning": "Prospect",
    "contacted": "Contacted", "reached out": "Contacted", "initial email sent": "Contacted",
    "follow up": "Contacted", "fu1": "Contacted", "fu2": "Contacted", "fu3": "Contacted",
    "fu4": "Contacted", "final one": "Contacted", "never replied": "Contacted",
    "first follow-up pending": "Contacted", "second follow-up pending": "Contacted",
    "third follow-up pending": "Contacted", "fourth follow-up pending": "Contacted",
    "replied": "Replied", "in conversation": "Replied", "in coverstion": "Replied",
    "in progress": "Replied", "works with ma": "Replied",
    "negotiating": "Negotiating", "developing contract": "Negotiating",
    "contract": "Negotiating", "looking for influncers": "Negotiating",
    "won": "Won", "deal": "Won", "locked": "Won", "lock $$🤝": "Won", "🤝 deal 🤝": "Won",
    "launching campaign": "Won", "campaign complete": "Won", "active campaign": "Won",
    "lost": "Lost", "closed": "Lost", "active partner agency": "Lost",
    "not interested": "Lost", "went cold": "Lost", "not now": "Lost",
    "stopped": "Lost", "cancelled": "Lost", "canceled": "Lost",
}


def _norm(s):
    return (s or "").strip().lower()


def is_closed_status(status):
    return _norm(status) == "closed"


def normalize_stage(status, typ="creator", smap=None):
    """Map a ClickUp status or workbook stage to a canonical pipeline stage."""
    s = _norm(status)
    merged = dict(ALIASES)
    for k, v in (smap or {}).items():
        nk = _norm(k)
        # Config values may still say "Deal" or "In conversation".
        merged[nk] = ALIASES.get(_norm(v), v) if isinstance(v, str) else v
        if merged[nk] == "Deal":
            merged[nk] = "Won"
        if merged[nk] == "In conversation":
            merged[nk] = "Replied"
    if typ == "deal":
        # Keep deal-ops statuses that are not pipeline names (In production, Paid, …).
        if s in ("to do", "todo", "new"):
            return "Negotiating"
        if s in merged:
            mapped = merged[s]
            # A deal list is not a contact funnel: pre-contact aliases collapse to Negotiating.
            if mapped in ("New", "Prospect", "Contacted", "Replied"):
                return "Negotiating"
            return mapped
        if s in ("complete", "done") or "lock" in s or s == "deal" or "campaign" in s or s == "won":
            return "Won"
        if s in ("paid", "in production", "delivered", "in progress"):
            return status.strip() if status else "Negotiating"
        if is_closed_status(s) or any(k in s for k in ("not interested", "went cold", "not now", "stopped", "cancel")):
            return "Lost"
        return (status or "Negotiating").strip() or "Negotiating"
    if s in merged:
        return merged[s]
    if is_closed_status(s):
        return "Lost"
    if "won" in s or "lock" in s or s == "deal" or "campaign" in s:
        return "Won"
    if any(k in s for k in ("not interested", "went cold", "not now", "stopped", "cancel")):
        return "Lost"
    if "negotiat" in s or "contract" in s:
        return "Negotiating"
    if "replied" in s or "conversation" in s or "coverstion" in s:
        return "Replied"
    if s.startswith("fu") or "follow" in s or "contacted" in s or "reached out" in s \
            or "email sent" in s or "final" in s or "never replied" in s:
        return "Contacted"
    if s in ("to do", "todo", "new"):
        return "New"
    return "Prospect"


def deal_is_open(stage, paid=False, delivered=""):
    st = (stage or "").strip()
    if paid or st in CLOSED_DEAL_STAGES or _norm(st) in ("paid", "closed"):
        return False
    if paid and (delivered or "").lower() == "yes":
        return False
    return True
