"""Pull enabled sources, cache raw results in data-cache/, compute reports from the cache."""
import json, threading, time, traceback
from datetime import datetime
from . import config, report
from .config import CACHE_DIR, SAMPLE_DIR
from .adapters import crm_xlsx, gsheet, gmail, clickup, csv_import

_lock = threading.Lock()
RAW = CACHE_DIR / "raw.json"
LAST = CACHE_DIR / "last_refresh.json"


def effective_cfg():
    cfg = config.load()
    if cfg.get("sample_mode"):
        cfg["sources"]["crm_xlsx"] = {"enabled": True, "path": str(SAMPLE_DIR / "sample_crm.xlsx")}
        cfg["sources"]["gsheet"]["enabled"] = False
        cfg["sources"]["gmail"]["enabled"] = False
        cfg["sources"]["clickup"]["enabled"] = False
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
    for key, mod in (("crm_xlsx", crm_xlsx), ("gsheet", gsheet), ("gmail", gmail), ("clickup", clickup), ("csv_import", csv_import)):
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
    # Workbook is a backup while ClickUp is the live pipeline.
    src = last.get("pipeline_source")
    if src == "clickup" and "crm_xlsx" in out and out["crm_xlsx"].get("state") == "connected":
        out["crm_xlsx"]["detail"] = "Workbook kept as backup (not used while ClickUp is connected)"
        out["crm_xlsx"]["role"] = "backup"
    elif src == "backup" and "crm_xlsx" in out:
        out["crm_xlsx"]["role"] = "in_use"
        if out["crm_xlsx"].get("state") == "connected":
            out["crm_xlsx"]["detail"] = "Backup in use because ClickUp is unreachable — " + (out["crm_xlsx"].get("detail") or "")
    return {"sources": out, "sample_mode": cfg.get("sample_mode"), "last_refresh": last.get("at"),
            "version": version(), "pipeline_source": src}


def refresh():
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
        if s["gsheet"].get("enabled"):
            run("crm", lambda: gsheet.fetch(cfg))
        elif s["crm_xlsx"].get("enabled"):
            run("crm", lambda: crm_xlsx.fetch(cfg))
        else:
            raw["crm"] = {}
        if s["gmail"].get("enabled") and gmail.mailboxes() and gmail.creds_file(cfg).exists():
            run("gmail", lambda: gmail.fetch(cfg))
        else:
            raw["gmail"] = None
        if s["clickup"].get("enabled"):
            run("clickup", lambda: clickup.fetch(cfg))
            cu = result["sources"].get("clickup") or {}
            if cu.get("ok") and isinstance(raw.get("clickup"), dict):
                raw["clickup"]["ok"] = True
            else:
                # Do not reuse a stale successful pull as "live" — fall back to the workbook.
                err = (cu or {}).get("error") or "ClickUp unreachable"
                raw["clickup"] = {"ok": False, "error": err, "tasks": [], "lists": []}
        else:
            raw["clickup"] = None
        if s["csv_import"].get("enabled"):
            run("csv", lambda: csv_import.fetch(cfg))
        else:
            raw["csv"] = None
        raw["sample_mode"] = bool(cfg.get("sample_mode"))
        clickup_ok = bool(isinstance(raw.get("clickup"), dict) and raw["clickup"].get("ok"))
        raw["pipeline_source"] = "sample" if cfg.get("sample_mode") else ("clickup" if clickup_ok else "backup")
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
        rep["meta"]["sources"] = {**(rep["meta"].get("sources") or {}), "clickup": "off", "backup": "idle"}
        rep["meta"]["backup_label"] = None
        rep["meta"]["starting_fresh"] = False
    rep["agency"] = {"name": cfg.get("agency_name"), "domain": cfg.get("agency_domain")}
    return rep
