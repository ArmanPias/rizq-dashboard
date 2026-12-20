import os, shutil
from pathlib import Path
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, UploadFile, File, Body, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from . import config, service
from .config import ROOT, IMPORTS_DIR, CADENCE_PRESETS
from .adapters import gmail, sheets, youtube_rss, quotes

load_dotenv(ROOT / ".env")
app = FastAPI(title="Rizq Creation Dashboard", docs_url="/api/docs", redoc_url=None)
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")

@app.middleware("http")
async def _no_stale_static(request, call_next):
    resp = await call_next(request)
    if request.url.path.startswith("/static/"):
        resp.headers["Cache-Control"] = "no-cache"
    return resp



@app.get("/")
def index():
    return FileResponse(ROOT / "static" / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/api/health")
def health():
    return {"ok": True}


@app.get("/api/report")
def get_report(mailboxes: str = ""):
    """Full metrics. ?mailboxes=a@x.com,b@y.com filters every section except leaderboards."""
    sel = [m.strip() for m in mailboxes.split(",") if m.strip()]
    return JSONResponse(service.build_report(sel or None))


@app.get("/api/summary")
def summary():
    """Small payload for scheduled routines: KPIs + leaderboard totals + pipeline money."""
    r = service.build_report(None)
    p = r["pipeline"]
    return {"generated_at": r["generated_at"], "last_refresh": r["last_refresh"], "kpis": r["kpis"],
            "reply_rates": r["insights"]["reply_rates"], "spam_warning": r["insights"]["spam_warning"],
            "leaderboard_totals": r["leaderboards"]["totals"], "mailboxes": r["mailboxes"],
            "pipeline": {k: p[k] for k in ("creators_by_stage", "brands_by_stage", "open_deals",
                                            "open_deal_value", "revenue_paid", "revenue_unpaid")},
            "sample_mode": r["sample_mode"]}


@app.post("/api/refresh")
def refresh(force: bool = False):
    return service.refresh(force=force)


@app.get("/api/status")
def status():
    return service.statuses()


@app.get("/api/config")
def get_config():
    return config.load()


@app.post("/api/config")
def set_config(patch: dict = Body(...)):
    return config.update(patch)


@app.post("/api/cadence/preset/{name}")
def preset(name: str):
    p = CADENCE_PRESETS.get((name or "").strip().lower())
    if not p:
        raise HTTPException(404, "Unknown preset")
    return config.update({"cadence": dict(p)})


@app.post("/api/gmail/add")
def gmail_add():
    try:
        return gmail.start_add_mailbox(service.effective_cfg())
    except Exception as e:
        raise HTTPException(400, str(e))


@app.get("/api/gmail/auth-status")
def gmail_auth_status():
    return gmail.auth_status()


@app.post("/api/gmail/remove")
def gmail_remove(body: dict = Body(...)):
    gmail.remove_mailbox(body.get("email", ""))
    return {"ok": True, "mailboxes": gmail.mailboxes()}


@app.post("/api/sheets/test")
def sheets_test():
    """Titles-only connectivity check (one request per sheet). Never returns key contents."""
    try:
        return {"ok": True, "sheets": sheets.test(service.effective_cfg()),
                "service_account": sheets.service_account_email(service.effective_cfg())}
    except Exception as e:
        return {"ok": False, "error": str(e)[:300], "service_account": sheets.service_account_email(service.effective_cfg())}


@app.post("/api/sheets/key")
async def sheets_key(request: Request):
    """Save a service account key (pasted JSON body {"json": "..."} or an uploaded file) to
    credentials/service-account.json on this computer (chmod 600). Contents are never echoed."""
    ctype = request.headers.get("content-type", "")
    try:
        if "multipart" in ctype:
            form = await request.form()
            f = form.get("file")
            text = (await f.read()).decode("utf-8", "replace")
        else:
            body = await request.json()
            if body.get("clear"):
                p = sheets.resolve(sheets.DEFAULT_KEY)
                if p.exists():
                    p.unlink()
                return {"ok": True, "key_present": False}
            text = body.get("json") or ""
        email = sheets.save_key(service.effective_cfg(), text)
        return {"ok": True, "service_account": email, "key_present": True}
    except Exception as e:
        return {"ok": False, "error": str(e)[:200]}


@app.post("/api/upload/{kind}")
async def upload(kind: str, file: UploadFile = File(...)):
    name = Path(file.filename or "upload").name
    if kind == "csv":
        if not name.lower().endswith(".csv"):
            raise HTTPException(400, "Please upload a .csv file")
        dest = IMPORTS_DIR / name
    elif kind == "crm":
        if not name.lower().endswith(".xlsx"):
            raise HTTPException(400, "Please upload an .xlsx workbook")
        (ROOT / "crm").mkdir(exist_ok=True)
        dest = ROOT / "crm" / name
        config.update({"sources": {"crm_xlsx": {"enabled": True, "path": f"crm/{name}"}}})
    elif kind == "credentials":
        dest = ROOT / "credentials" / "credentials.json"
    else:
        raise HTTPException(404, "Unknown upload type")
    with open(dest, "wb") as fh:
        shutil.copyfileobj(file.file, fh)
    return {"ok": True, "saved": str(dest.relative_to(ROOT))}


@app.get("/api/creators/tracked")
def get_tracked_creators():
    return youtube_rss.load_tracked()


@app.post("/api/creators/{creator_id}/track")
def toggle_track_creator(creator_id: str, body: dict = Body(...)):
    tracked = bool(body.get("tracked", True))
    channel_id = body.get("channel_id")
    name = body.get("name")
    do_refresh = bool(body.get("refresh", False))
    entry = youtube_rss.toggle_track(creator_id, tracked=tracked, channel_id=channel_id, name=name)
    if tracked and do_refresh and (channel_id or entry.get("channel_id")):
        entry = youtube_rss.refresh_creator(creator_id, channel_id=channel_id or entry.get("channel_id"), name=name or entry.get("name"))
    return {"ok": True, "creator_id": creator_id, "entry": entry}


@app.post("/api/creators/track/refresh")
def refresh_tracked_creators(body: dict = Body(default={})):
    creator_id = body.get("creator_id")
    stale_only = bool(body.get("stale_only", False))
    stale_days = int(body.get("stale_days", 7))
    if creator_id:
        entry = youtube_rss.refresh_creator(
            creator_id,
            channel_id=body.get("channel_id"),
            name=body.get("name"),
        )
        return {"ok": not bool(entry.get("error")), "creator_id": creator_id, "entry": entry}
    rep = service.build_report(None)
    lookup = {c["id"]: c for c in (rep.get("creators_catalog") or [])}
    res = youtube_rss.refresh_all_tracked(creators_lookup=lookup, stale_only=stale_only, stale_days=stale_days)
    return {"ok": True, **res}


@app.get("/api/creators/quotes")
def get_creator_quotes():
    return quotes.load_quotes()


@app.post("/api/creators/{creator_id}/quote")
def save_creator_quote(creator_id: str, body: dict = Body(...)):
    entry = quotes.upsert_quote(
        creator_id=creator_id,
        actual_creator_quote=body.get("actual_creator_quote"),
        brand_quote=body.get("brand_quote"),
        final_locked_quote=body.get("final_locked_quote"),
        locked=bool(body.get("locked", False)),
        notes=body.get("notes", ""),
    )
    return {"ok": True, "creator_id": creator_id, "quote": entry}
