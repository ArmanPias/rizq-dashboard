import os, shutil
from pathlib import Path
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, UploadFile, File, Body
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from . import config, service
from .config import ROOT, IMPORTS_DIR, CADENCE_PRESETS
from .adapters import gmail, clickup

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
def refresh():
    return service.refresh()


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


@app.post("/api/clickup/test")
def clickup_test():
    load_dotenv(ROOT / ".env", override=True)
    try:
        return {"ok": True, "user": clickup.test(service.effective_cfg()), "token_set": clickup.token_set()}
    except Exception as e:
        return {"ok": False, "error": str(e), "token_set": clickup.token_set()}


@app.post("/api/clickup/token")
def clickup_token(body: dict = Body(...)):
    """Save a ClickUp personal API token to this computer's .env only. The value is never returned."""
    load_dotenv(ROOT / ".env", override=True)
    token = (body or {}).get("token") or ""
    if (body or {}).get("clear"):
        clickup.clear_token()
        return {"ok": True, "token_set": False}
    try:
        user = clickup.set_token(token)
        return {"ok": True, "user": user, "token_set": True}
    except Exception as e:
        return {"ok": False, "error": str(e), "token_set": clickup.token_set()}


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
