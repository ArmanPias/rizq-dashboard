"""Local-only 4-stage creator deal quote store (data-cache/creator-quotes.json).

Never writes to Google Sheets. Stores:
  - actual_creator_quote (float | None): what the creator quoted
  - brand_quote (float | None): what Rizq pitches to brands
  - final_locked_quote (float | None): final agreed deal price
  - locked (bool): whether the final quote is locked
  - notes (str): optional internal deal note
  - updated_at (str): UTC ISO timestamp
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from ..config import CACHE_DIR

QUOTES_FILE = CACHE_DIR / "creator-quotes.json"


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _clean_num(val) -> float | None:
    if val is None or val == "":
        return None
    if isinstance(val, (int, float)):
        return round(float(val), 2) if val >= 0 else None
    s = str(val).strip().replace("$", "").replace(",", "")
    if not s:
        return None
    try:
        n = float(s)
        return round(n, 2) if n >= 0 else None
    except ValueError:
        return None


def load_quotes(path: Path | None = None) -> dict:
    p = path or QUOTES_FILE
    if not p.exists():
        return {"quotes": {}}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("quotes"), dict):
            return data
    except Exception:
        pass
    return {"quotes": {}}


def save_quotes(data: dict, path: Path | None = None) -> None:
    p = path or QUOTES_FILE
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(p)


def upsert_quote(
    creator_id: str,
    actual_creator_quote=None,
    brand_quote=None,
    final_locked_quote=None,
    locked: bool = False,
    notes: str = "",
    path: Path | None = None,
) -> dict:
    data = load_quotes(path)
    actual = _clean_num(actual_creator_quote)
    brand = _clean_num(brand_quote)
    final = _clean_num(final_locked_quote)
    margin_dollars = None
    margin_pct = None
    sell = final if final is not None else brand
    if actual is not None and sell is not None and sell > 0:
        margin_dollars = round(sell - actual, 2)
        margin_pct = round(((sell - actual) / sell) * 100.0, 1)

    entry = {
        "creator_id": creator_id,
        "actual_creator_quote": actual,
        "brand_quote": brand,
        "final_locked_quote": final,
        "locked": bool(locked and (final is not None or brand is not None)),
        "margin_dollars": margin_dollars,
        "margin_pct": margin_pct,
        "notes": str(notes or "").strip()[:300],
        "updated_at": _now_iso(),
    }
    data["quotes"][creator_id] = entry
    save_quotes(data, path)
    return entry
