"""Pull enabled sources, cache raw results in data-cache/, compute reports from the cache."""
import json, threading, time, traceback
from datetime import datetime
from . import config, report
from .config import CACHE_DIR, SAMPLE_DIR
from .adapters import crm_xlsx, gsheet, gmail, sheets, csv_import

_lock = threading.Lock()
RAW = CACHE_DIR / "raw.json"
LAST = CACHE_DIR / "last_refresh.json"


def effective_cfg():
    cfg = config.load()
    if cfg.get("sample_mode"):
        cfg["sources"]["crm_xlsx"] = {"enabled": True, "path": str(SAMPLE_DIR / "sample_crm.xlsx")}
        cfg["sources"]["gsheet"]["enabled"] = False
        cfg["sources"]["gmail"]["enabled"] = False
        cfg["sources"]["sheets"]["enabled"] = False
        cfg["sources"]["csv_import"] = {"enabled": True, "folder": str(SAMPLE_DIR / "imports")}
    return cfg


def version():
    """Commit this copy was last updated to (written by update.sh/install.sh into data-cache/.version)."""
    try:
        sha = (config.CACHE_DIR / ".version").read_text().strip().splitlines()[0]
    except Exception:
        return {"sha": None, "short": "unversioned", "updated_at": None}
    try:
        at = (config.CACHE_DIR / ".version-updated").read_text().strip()
    except Exception:
        at = None
    return {"sha": sha, "short": sha[:7], "updated_at": at}


def statuses():
    cfg = effective_cfg()
    out = {}
    for key, mod in (("sheets", sheets), ("crm_xlsx", crm_xlsx), ("gsheet", gsheet), ("gmail", gmail), ("csv_import", csv_import)):
        try:
            st = mod.status(cfg)
        except Exception as e:
            st = {"state": "error", "detail": str(e)}
        st["name"] = mod.NAME
        out[key] = st
    last = json.loads(LAST.read_text()) if LAST.exists() else {}
    for k, v in last.get("sources", {}).items():
        if k in out:
            out[k]["last_pull"] = v
    src = last.get("pipeline_source")
    # The old workbook is no longer a data source (ClickUp was retired Dec 8, 2026; sheets replaced it).
    if "crm_xlsx" in out and src in ("sheets", "snapshot", "not_connected"):
        out["crm_xlsx"]["detail"] = "Not used. The dashboard reads the two Google Sheets."
        out["crm_xlsx"]["role"] = "unused"
    return {"sources": out, "sample_mode": cfg.get("sample_mode"), "last_refresh": last.get("at"),
            "version": version(), "pipeline_source": src}


def refresh(force=False):
    with _lock:
        cfg = effective_cfg()
        if cfg.get("sample_mode"):
            from sample.make_sample import build as build_sample
            build_sample()
        raw = json.loads(RAW.read_text()) if RAW.exists() else {}
        from zoneinfo import ZoneInfo
        result = {"at": datetime.now(ZoneInfo(cfg.get("timezone") or "America/New_York")).isoformat(timespec="seconds"), "sources": {}}

        def run(key, fn):
            t = time.time()
            try:
                raw[key] = fn()
                result["sources"][key] = {"ok": True, "secs": round(time.time() - t, 2),
                                          "at": result["at"]}
            except Exception as e:
                traceback.print_exc()
                result["sources"][key] = {"ok": False, "error": str(e), "at": result["at"]}

        s = cfg["sources"]
        sheets_on = bool((s.get("sheets") or {}).get("enabled")) and not cfg.get("sample_mode")
        if sheets_on:
            # One batchGet per sheet, at most every min_refresh_minutes (cached in between).
            raw["crm"] = {}
            raw["clickup"] = None
            raw["sheets"] = None
            run("sheets", lambda: sheets.fetch(cfg, force=bool(force), tz=ZoneInfo(cfg.get("timezone") or "America/New_York")))
            sh = raw.get("sheets")
            if not isinstance(sh, dict):
                sh = {"ok": False, "source": "sheets", "error": (result["sources"].get("sheets") or {}).get("error") or "unreachable",
                      "tasks": [], "lists": []}
            raw["clickup"] = sh  # report.compute consumes the payload under this key (legacy name)
            raw.pop("sheets", None)
        else:
            raw.pop("sheets", None)
            if s["gsheet"].get("enabled"):
                run("crm", lambda: gsheet.fetch(cfg))
            elif s["crm_xlsx"].get("enabled") and cfg.get("sample_mode"):
                run("crm", lambda: crm_xlsx.fetch(cfg))
            else:
                raw["crm"] = {}
            raw["clickup"] = None
        if s["gmail"].get("enabled") and gmail.mailboxes() and gmail.creds_file(cfg).exists() and not sheets_on:
            run("gmail", lambda: gmail.fetch(cfg))
        else:
            raw["gmail"] = None
        if s["csv_import"].get("enabled") and not sheets_on:
            run("csv", lambda: csv_import.fetch(cfg))
        else:
            raw["csv"] = None
        raw["sample_mode"] = bool(cfg.get("sample_mode"))
        cu = raw.get("clickup") if isinstance(raw.get("clickup"), dict) else None
        if cfg.get("sample_mode"):
            raw["pipeline_source"] = "sample"
        elif cu and cu.get("source") == "sheets":
            raw["pipeline_source"] = ("snapshot" if cu.get("snapshot") else "sheets") if cu.get("ok") else "not_connected"
        else:
            raw["pipeline_source"] = "backup"
        result["pipeline_source"] = raw["pipeline_source"]
        RAW.write_text(json.dumps(raw, default=str))
        LAST.write_text(json.dumps(result))
        rep = build_report(None, raw=raw, cfg=cfg)
        (CACHE_DIR / "report.json").write_text(json.dumps(rep, default=str))
        return result


def build_report(selected=None, raw=None, cfg=None):
    cfg = cfg or effective_cfg()
    if raw is None:
        if not RAW.exists() or json.loads(RAW.read_text()).get("sample_mode") != bool(cfg.get("sample_mode")):
            refresh()
        raw = json.loads(RAW.read_text())
    msgs = []
    for k in ("gmail", "csv"):
        if raw.get(k):
            msgs += raw[k].get("messages", [])
    rep = report.compute(raw.get("crm") or {}, msgs, raw.get("clickup"), cfg, selected=selected)
    last = json.loads(LAST.read_text()) if LAST.exists() else {}
    rep["last_refresh"] = last.get("at")
    rep["source_results"] = last.get("sources", {})
    rep["sample_mode"] = bool(cfg.get("sample_mode"))
    if cfg.get("sample_mode") and rep.get("meta"):
        rep["meta"]["source"] = "sample"
        rep["meta"]["sources"] = {**(rep["meta"].get("sources") or {}), "backup": "idle"}
        rep["meta"]["backup_label"] = None
        rep["meta"]["starting_fresh"] = False
    rep["agency"] = {"name": cfg.get("agency_name"), "domain": cfg.get("agency_domain")}
    return rep
