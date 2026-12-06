# Rizq Creation · Outreach Dashboard

A local dashboard modeled on the old **Sparkstate Outreaches**. It reads the CRM workbook, your Gmail
mailboxes (read-only), optional ClickUp lists and optional CSV imports, joins every email thread to its
CRM row, and shows what needs doing. It **never sends email**.

Open it at **http://127.0.0.1:8010**

## Install on a Mac (one line, updates itself)

Open **Terminal** and paste:

```
curl -fsSL https://raw.githubusercontent.com/ArmanPias/rizq-dashboard/main/install.sh | bash
```

It installs to `~/rizq-dashboard`, sets up Python, keeps the dashboard running in the background
(starts at login, restarts if it stops) and opens **http://127.0.0.1:8010**. It also adds a second
background job that checks GitHub **every hour** and updates the app by itself. You never download or
unzip anything again. Needs Python 3.9+ (`python3 --version`, or install from python.org).

If you had an older copy (for example in Downloads), the installer stops its background job and moves your
`.env`, `config.json`, `tokens/`, `credentials/`, `crm/`, `imports/` and `data-cache/` across. The old folder is
left alone; delete it once you see your data in the new dashboard.

**Updates:** `update.sh` compares the newest commit on GitHub with `data-cache/.version`. If it is new, it
downloads to a temp folder, checks the zip, swaps in the code, reinstalls Python packages only when
`requirements.txt` changed, and restarts the dashboard. If anything fails, nothing is changed. Your data is
never touched: `.env`, `config.json`, `tokens/`, `credentials/`, `crm/`, `imports/`, `data-cache/`, `.venv`.
If GitHub's API is busy, it falls back to downloading the branch directly. Update right now: `cd ~/rizq-dashboard && ./update.sh` (log: `data-cache/update.log`; the running version is shown
as `version` in http://127.0.0.1:8010/api/status). Turn it all off with `./uninstall-autostart.command`.

## Start it by hand (no background job)

**Mac:** double-click `run.command` (first time: right-click > Open > Open), or in a terminal: `./run.sh`
The first start creates a private Python environment in `.venv/` (about a minute). Stop it with Ctrl+C.
Use another port with `PORT=8002 ./run.sh`.

## Daily use

1. Press **Get Report** (top right). It pulls every connected source, caches it in `data-cache/` and
   recomputes everything. Or set **Auto-refresh** in Settings.
2. Use the **Mailboxes** selector to filter. It filters every tab except **Leaderboards**, which always
   counts all mailboxes.

| Tab | What it shows |
|---|---|
| Action Items | Replies waiting on us (oldest first, red flag past the reply SLA), follow-ups due/overdue, final emails due, what's next, finished sequences, and Contacted rows with no date on file |
| Insights | Creator and brand funnels, reply rates vs benchmarks (creators 3–5%, up to 10%; brands 1–3%), spam warning (500+ emails, 5 or fewer replies), daily target vs actual, weekly projection, batch send queue |
| Cadence Calendar | Contacts × dates: past touches, replies, planned, due and overdue touches |
| Leaderboards | Every mailbox ranked, team cards (Sent, Need reply, Follow-ups due) and a table with totals |
| Today's Log | Everything sent or received today |
| Pipeline & Deals | Creator roster and brand pipeline by stage, deals, deal value, agency revenue paid/unpaid, deadlines |
| Settings & Connections | Status of every source, cadence, targets, uploads |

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
2. In the dashboard: **Settings & Connections**. Paste the token into **ClickUp API token** and click **Save token**.
   It is stored only in this app's local `.env` on this computer (chmod 600). It is never shown again, never written
   to `config.json`, and never pushed to GitHub.
3. Click **Test ClickUp token**, then **Get Report**.

**ClickUp enabled** is on by default once a token is saved. Leave the list IDs blank to auto-discover lists: the
app looks for list or folder names containing creator/influencer, brand, deal or outreach/activity. If a
**Rizq Creation** folder or space is present, only those lists are used (so older lists in other spaces are not
mixed in). Empty lists are fine; the status line reads "ClickUp connected, N tasks". To use a specific list,
paste `id:creator, id:brand, id:deal` (the list ID is the number in the list's URL) and save.

The workbook stays the primary CRM. ClickUp tasks that match a CRM row by email or name fill in gaps;
unmatched creator/brand tasks are added as contacts, and unmatched deal tasks appear on the Deals tab.
Outreach/activity-log tasks are counted but not turned into contacts. Status names map to pipeline stages
(Prospect, Contacted, In conversation, Negotiating, Deal, Lost). The dashboard never writes to ClickUp.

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
