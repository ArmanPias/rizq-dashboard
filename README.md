# Rizq Creation · Command Center

A local command center for Rizq Creation outreach. When ClickUp is connected, the pipeline is the
**Team Space > Rizq Creation** folder only (Creators, Brands, Deals, Activity Log). Older ClickUp lists
are not used. The workbook is an offline backup, shown only if ClickUp cannot be reached. Gmail (read-only)
and CSV imports still attach to contacts. It **never sends email** and **never writes to ClickUp**.

Open it at **http://127.0.0.1:8010**

## Start it by hand (no background job)

**Mac:** double-click `run.command` (first time: right-click > Open > Open), or in a terminal: `./run.sh`
The first start creates a private Python environment in `.venv/` (about a minute). Stop it with Ctrl+C.
Use another port with `PORT=8002 ./run.sh`.

## Daily use

The dashboard is a single scrolling command center (dark Rizq UI). It auto-refreshes every 5 minutes
and shows **last synced** plus source chips for ClickUp, Inbox & Ops, and Backup.

1. Press **Sync now** (or wait for auto-refresh) to pull ClickUp and any connected mail.
2. Use the **Mailboxes** selector to filter the queue, calendar and activity. The leaderboard always counts every mailbox.

| Section | What it shows |
|---|---|
| KPI strip | Contacts by stage; daily floor of 50 new contacts found and 50 emailed; reply rate vs the 3–5% creator benchmark; bounce rate (if the Activity Log has it, warn above 3%); ready-for-outreach count once personalization + verified-email fields exist; active deals and agency revenue; overdue follow-ups. Per-inbox send cap defaults to 35/day. Follow-up count stays configurable (1, or 2–3). |
| Today's queue | Replies past the 24h deadline (flagged red), follow-ups due, final emails |
| Pipeline funnel | New → Prospect → Contacted → Replied → Negotiating → Won / Lost, with conversion %, separately for creators and brands |
| Deals board | Value, deadline, delivered, payment |
| 7-day cadence calendar | Sent, replies, due and overdue touches |
| Leaderboard | Every mailbox ranked |
| Activity feed | Everything sent or received today |
| Per-trade breakdown | Only shown once a Trade field exists on contacts |
| Settings | Connections, cadence, token (gear in the header) |

Empty lists render as zeros with a "Starting fresh: add creators in ClickUp > Rizq Creation > Creators" note, not as errors.

## Cadence

Settings > Follow-up cadence (saved in `config.json`):
- **Rizq brief preset** (default): first email + 1 follow-up, 3 business days apart, 24h reply SLA.
- **Sparkstate preset**: first email + 4 follow-ups (5 touches), 2 business days apart, weekends skipped, 24h SLA.

The workbook's formula columns (Last contact / Next follow-up) are recomputed here from the Outreach Log,
the mail, the manual date columns and the cadence. A date typed in "Next follow-up (override)" always wins.

## Connect the CRM

By default it reads the workbook path set in Settings. On a new computer, either upload the workbook in
Settings > Connections, or drop the `.xlsx` into the `crm/` folder (the newest one there is used if the
configured path doesn't exist). Empty tabs are fine; numbers fill in as data arrives.

**Google Sheet instead (optional, off by default):** Settings > General > Google Sheet CRM enabled.
- *Export URL*: share the sheet as "Anyone with the link can view" and paste
  `https://docs.google.com/spreadsheets/d/<SHEET_ID>/export?format=xlsx`
- *Service account*: put the key at `credentials/service-account.json`, share the sheet with the service
  account's email as Viewer, paste the Sheet ID. Needs the Google Drive API enabled in that project.
The sheet must keep the same tab names (Creators, Brands, Outreach Log, Deals).

## Connect Gmail mailboxes (read-only)

One-time Google setup (about 10 minutes):
1. Go to https://console.cloud.google.com and create a project (e.g. "Rizq Dashboard").
2. **APIs & Services > Library**: search **Gmail API** and click **Enable**.
3. **APIs & Services > OAuth consent screen**: choose **External**, fill in the app name and your email.
   Under **Test users**, add every Gmail/Workspace address you'll connect. (Workspace accounts on your own
   domain can choose **Internal** instead.)
4. **APIs & Services > Credentials > Create credentials > OAuth client ID**, type **Desktop app**.
   Download the JSON.
5. In the dashboard: Settings > Connections > Gmail > **Upload credentials.json** (or save it as
   `credentials/credentials.json`).

Then for each mailbox: click **+ Add mailbox**, sign in with that account in the browser tab that opens and
approve read-only access. A token is saved in `tokens/<email>.json`. Repeat for each inbox, then press
**Get Report**. Remove a mailbox with "remove" (deletes only the local token and cache).

Scope used: `gmail.readonly`. It reads sent mail and the inbox (skipping Promotions/Social/Forums) for the
last 180 days (Settings > Gmail lookback). Threads are matched to CRM rows by email address, then by name.
Unknown senders are ignored unless you emailed them first. While the Google app is in "Testing", Google
expires tokens after 7 days; publish the consent screen (or use Internal) to stop that.

## Connect ClickUp

1. In ClickUp, click your avatar > Settings > **Apps** > generate an **API Token** (the free plan works).
2. In the dashboard, open **Settings**. Paste the token into **ClickUp API token** and click **Save token**.
   It is stored only in this app's local `.env` on this computer (chmod 600). It is never shown again, never written
   to `config.json`, and never pushed to GitHub.
3. Click **Test ClickUp token**, then **Sync now**.

The source of truth is **Team Space > Rizq Creation**:
Creators `901423439770`, Brands `901423439771`, Deals `901423439772`, Activity Log `901423439773`.
Older lists are being archived and are not pulled. Empty lists are a successful zero (starting fresh).
If ClickUp is unreachable, the workbook is used and clearly labeled as backup.

Creator and brand statuses map to **New, Prospect, Contacted, Replied, Negotiating, Won, Lost**.
**Closed** is treated as Lost and flagged if it is not empty. Older names (`Deal` → Won, `In conversation` → Replied)
still map correctly. Custom fields (email, trade, deal value, activity direction, and so on) are mapped by field
name in `clickup_fields` in config — add the names Crew Manager posts; missing fields are fine and are not invented.

The dashboard never writes to ClickUp. Auto-refresh defaults to every 5 minutes. The last applied version is in
`/api/status` as `version`.

## Import mail from CSV (no Google setup needed)

Settings > Connections > CSV import > Upload, or drop files in `imports/`. Columns (header row):
`date, mailbox, direction, from, to, subject` (optional: `contact, contact_email, thread_id`).
`direction` is `sent` or `received`. Example: `sample/imports/sample_mail.csv`.

## JSON API (for scheduled refresh routines)

- `POST /api/refresh` pull all sources and recompute
- `GET /api/report` everything (add `?mailboxes=a@x.com,b@y.com` to filter)
- `GET /api/summary` KPIs, reply rates, leaderboard totals, pipeline money
- `GET /api/status` connection status · `GET /api/docs` interactive docs

## Sample mode and tests

Settings > General > **Sample data mode** shows fake data (a copy of the workbook in `sample/` with
fake contacts, 10 Outreach Log rows, 3 deals and a fake mail CSV, dated relative to today). The real
workbook is never written to. Turn it off to return to real data.
Tests: `.venv/bin/python -m tests.test_report && .venv/bin/python -m tests.test_clickup`

## Files

```
app/            FastAPI server, report engine, cadence math
app/adapters/   crm_xlsx, gsheet, gmail, clickup, csv_import (one per source)
static/         the single-page dashboard (HTML/CSS/JS, no build step) + logos
config.json     your settings · .env  ClickUp token
update.sh       self-updater (hourly via LaunchAgent) · install.sh  one-line installer · dev/publish.sh  box-side push
credentials/    credentials.json (Google OAuth client) · tokens/  one token per mailbox
crm/            drop a CRM workbook here · imports/  mail CSVs
data-cache/     cached pulls (safe to delete) · sample/  sample data builder · tests/
```
Keep `tokens/`, `credentials/` and `.env` private: they grant read access to your mail.

## Publishing improvements (box side)

The box app in `/workspace/rizq-dashboard` stays the place where improvements are made (it runs on port 8001).
To ship them to every Mac:

```
cd /workspace/rizq-dashboard-repo && dev/publish.sh "what changed"      # same as: copy code, git commit, git push
```

`dev/publish.sh` copies only code (`app/ static/ tests/ sample/*.py requirements.txt`), refuses to continue if it
sees data files or anything that looks like a key/token/email address, commits and runs `git push origin main`.
Macs pick it up within the hour. The Mac-only files (`run.sh`, `install.sh`, `update.sh`, `*-autostart.command`,
this README) are edited directly in this repo. Never commit `crm/`, spreadsheets/CSVs, `data-cache/`, `tokens/`,
`credentials/`, `.env` or `config.json` (the `.gitignore` blocks them).
