/* Rizq Creation command center. Vanilla JS, no build step. */
const S = { report: null, cfg: null, status: null, selected: [], timer: null };
const $ = (s) => document.querySelector(s);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const pct = (r) => (r === null || r === undefined ? "–" : (r * 100).toFixed(1) + "%");
const money = (n) => "$" + Number(n || 0).toLocaleString(undefined, { maximumFractionDigits: 0 });
const fmtDate = (s) => { if (!s) return "–"; const d = new Date(s.length === 10 ? s + "T12:00:00" : s); return d.toLocaleDateString(undefined, { month: "short", day: "numeric" }); };
const TZ = () => (S.report && S.report.timezone) || "America/New_York";
const fmtDT = (s) => s ? new Date(s).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZone: TZ(), timeZoneName: "short" }) : "–";
const hrs = (h) => h == null ? "–" : h < 48 ? Math.round(h) + "h" : Math.round(h / 24) + "d";
const pill = (t) => `<span class="pill ${esc(t)}">${esc(t === "unknown" ? "not in CRM" : t)}</span>`;
const toast = (m, ms = 3500) => { const t = $("#toast"); t.textContent = m; t.classList.remove("hidden"); clearTimeout(t._h); t._h = setTimeout(() => t.classList.add("hidden"), ms); };
const card = (title, count, hint, body, cls = "") => `<div class="card"><h3>${esc(title)}${count !== null && count !== undefined ? `<span class="count ${cls}">${count}</span>` : ""}</h3>${hint ? `<p class="hint">${hint}</p>` : ""}${body || ""}</div>`;
const empty = (m) => `<div class="empty">${m}</div>`;
const STAGES = ["New", "Prospect", "Contacted", "Replied", "Negotiating", "Won", "Lost"];

async function api(path, opts = {}) {
  const r = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
  if (!r.ok) { let m = r.statusText; try { m = (await r.json()).detail || m; } catch (e) {} throw new Error(m); }
  return r.json();
}

async function boot() {
  const params = new URLSearchParams(location.search);
  S.selected = params.has("mailboxes") ? params.get("mailboxes").split(",").filter(Boolean) : JSON.parse(localStorage.getItem("rizq_mb") || "[]");
  document.querySelectorAll("#jump a").forEach((a) => a.onclick = () => setTimeout(markJump, 50));
  window.onscroll = markJump;
  $("#refreshBtn").onclick = getReport;
  $("#mbBtn").onclick = (e) => { e.stopPropagation(); $("#mbMenu").classList.toggle("hidden"); };
  document.addEventListener("click", (e) => { if (!$("#mbsel").contains(e.target)) $("#mbMenu").classList.add("hidden"); });
  $("#settingsBtn").onclick = () => openSettings(true);
  $("#settingsClose").onclick = () => openSettings(false);
  $("#settingsDrawer").addEventListener("click", (e) => { if (e.target.id === "settingsDrawer") openSettings(false); });
  S.cfg = await api("/api/config");
  await loadReport();
  setupAuto();
}

function openSettings(on) {
  $("#settingsDrawer").classList.toggle("hidden", !on);
  if (on) bindSettings().catch((e) => { $("#settings").innerHTML = `<div class="warn">${esc(e.message)}</div>`; });
}

function markJump() {
  const ids = ["handoffs", ...[...document.querySelectorAll("main .section[id]")].map((el) => el.id)].filter((id) => document.getElementById(id));
  let cur = ids[0];
  for (const id of ids) {
    const el = document.getElementById(id);
    if (el && el.getBoundingClientRect().top < 140) cur = id;
  }
  document.querySelectorAll("#jump a").forEach((a) => a.classList.toggle("active", a.getAttribute("href") === "#" + cur));
}

async function loadReport() {
  const q = S.selected.length ? "?mailboxes=" + encodeURIComponent(S.selected.join(",")) : "";
  const [report, status] = await Promise.all([api("/api/report" + q), api("/api/status")]);
  S.report = report; S.status = status;
  S.selected = S.selected.filter((m) => S.report.mailboxes.includes(m));
  render();
}

async function getReport() {
  const b = $("#refreshBtn"); b.disabled = true; b.textContent = "Syncing…";
  try {
    const res = await api("/api/refresh", { method: "POST" });
    const bad = Object.entries(res.sources || {}).filter(([, v]) => !v.ok);
    await loadReport();
    toast(bad.length ? "Synced with errors: " + bad.map(([k, v]) => k + ": " + v.error).join("; ") : "Synced");
  } catch (e) { toast("Sync failed: " + e.message, 6000); }
  b.disabled = false; b.textContent = "Sync now";
}

function setupAuto() {
  clearInterval(S.timer);
  let mins = Number((S.cfg && S.cfg.auto_refresh_minutes) ?? 5);
  if (!mins || mins < 0) mins = 5;
  S.timer = setInterval(getReport, mins * 60 * 1000);
}

function relativeSync(iso) {
  if (!iso) return "Never synced";
  const t = new Date(iso);
  const sec = Math.max(0, (Date.now() - t.getTime()) / 1000);
  const when = t.toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZone: TZ(), timeZoneName: "short" });
  if (sec < 45) return "Last synced just now · " + when;
  if (sec < 3600) return `Last synced ${Math.round(sec / 60)} min ago · ${when}`;
  return "Last synced " + when;
}

function renderHeader() {
  const r = S.report, st = S.status || {};
  $("#sampleBadge").classList.toggle("hidden", !r.sample_mode);
  $("#lastRefresh").textContent = relativeSync(r.last_refresh || r.generated_at);
  const meta = r.meta || {};
  const src = (meta.sources || {});
  const chips = [];
  const sheetChip = (name, state, label) => chips.push(chip(state === "connected" ? name : `${name} · ${state === "snapshot" ? "snapshot" : (state === "error" ? "problem" : "not connected")}`,
    state === "connected" ? "on" : (state === "snapshot" ? "snap" : (state === "error" ? "warn" : "idle")), state === "connected" ? label : name));
  sheetChip("Creators sheet", src.creators_sheet, "Live");
  sheetChip("Brands sheet", src.brands_sheet, "Live");
  const inboxOn = src.inbox === "connected";
  if (inboxOn) chips.push(chip("Inbox & Ops", "on", "Mail connected"));
  if (src.backup === "in_use") chips.push(chip("Backup", "warn", "In use"));
  $("#sourceChips").innerHTML = chips.join("");
  const boxes = r.mailboxes || [];
  $("#mbBtn").textContent = "Mailboxes: " + (S.selected.length ? S.selected.length + " selected" : "All");
  $("#mbMenu").innerHTML = boxes.map((m) => `<label><input type="checkbox" value="${esc(m)}" ${S.selected.includes(m) ? "checked" : ""}> ${esc(m)}</label>`).join("") +
    `<div class="foot"><button class="small" id="mbAll">All</button><button class="small primary" id="mbApply">Apply</button></div>`;
  $("#mbAll").onclick = () => applyMb([]);
  $("#mbApply").onclick = () => applyMb([...$("#mbMenu").querySelectorAll("input:checked")].map((i) => i.value));
}

function chip(name, state, detail) {
  return `<span class="chip ${state}" title="${esc(detail)}"><span class="dot"></span>${esc(name)}</span>`;
}

function applyMb(list) { S.selected = list; localStorage.setItem("rizq_mb", JSON.stringify(list)); $("#mbMenu").classList.add("hidden"); loadReport(); }

function kpisBounceWarn(r) { return !!(r.kpis && r.kpis.bounce_available && r.kpis.bounce_warning); }

function renderBanners() {
  const r = S.report, m = r.meta || {};
  const bits = [];
  if (r.sample_mode) bits.push(`<div class="banner fresh">Sample mode is on. Fake test data only — turn it off in Settings to see the live data.</div>`);
  if (m.not_connected_label) bits.push(`<div class="banner backup">${esc(m.not_connected_label)} <a class="link" href="#" id="bnSettings">Open Settings</a></div>`);
  if (m.snapshot_label) bits.push(`<div class="banner backup">${esc(m.snapshot_label)}</div>`);
  Object.entries(m.sheet_errors || {}).forEach(([k, v]) => { if (k !== "key") bits.push(`<div class="banner warn">${esc(k === "creators" ? "Creators sheet" : k === "brands" ? "Brands sheet" : k)}: ${esc(v)}</div>`); });
  if (m.starting_fresh) bits.push(`<div class="banner fresh">Starting fresh. Add creators in the Creator Tracker sheet. This view stays at zero until the sheet has rows.</div>`);
  if (m.backup_label) bits.push(`<div class="banner backup">${esc(m.backup_label)}</div>`);
  if (m.closed_count && m.mode !== "sheets") bits.push(`<div class="banner warn">${m.closed_count} task${m.closed_count === 1 ? " is" : "s are"} in Closed (counted as Lost).</div>`);
  if (r.insights && r.insights.spam_warning) bits.push(`<div class="banner warn">Spam warning: 500+ emails sent with 5 or fewer replies.</div>`);
  if (kpisBounceWarn(r)) bits.push(`<div class="banner warn">Bounce rate is ${pct(r.kpis.bounce_rate)} — keep it under ${pct(r.kpis.bounce_rate_max || 0.03)}.</div>`);
  const cap = r.send_capacity || {};
  if (cap.warmup_banner) bits.push(`<div class="banner warmup">${esc(cap.warmup_banner)}</div>`);
  if (cap.warning) bits.push(`<div class="banner warn">Send capacity: ${cap.needed} needed today, ${cap.capacity == null ? "–" : cap.capacity} available — ${esc(cap.warning)}.</div>`);
  $("#banners").innerHTML = bits.join("");
  const bs = $("#bnSettings"); if (bs) bs.onclick = (e) => { e.preventDefault(); openSettings(true); };
}

function renderKpis() {
  const r = S.report, k = r.kpis, bm = ((r.insights || {}).reply_rates || {}).creator || {};
  const stages = (k.contacts_by_stage || {});
  const sheetsMode = (r.meta || {}).mode === "sheets";
  const stSrc = sheetsMode ? (k.creators_by_status || {}) : stages;
  const stOrder = sheetsMode ? ((r.meta || {}).status_order || STAGES) : STAGES;
  const stageHtml = stOrder.map((s) => `<span>${esc(s)} <b>${stSrc[s] || 0}</b></span>`).join("");
  const sent = k.sent_today || 0, sendTarget = k.daily_target || 50;
  const found = k.found_today || 0, findTarget = k.find_target || 50;
  const rate = k.reply_rate, lo = (bm.benchmark && bm.benchmark.low) || 0.03, hi = (bm.benchmark && bm.benchmark.high) || 0.05;
  const rateNote = rate == null ? "No outreach yet" : (rate < lo ? "Below the 3–5% creator benchmark" : (rate <= hi ? "Inside the 3–5% benchmark" : "At or above the 3–5% benchmark"));
  const overdue = k.followups_overdue || 0;
  const foundBar = Math.min(100, findTarget ? (found / findTarget) * 100 : 0);
  const sentBar = Math.min(100, sendTarget ? (sent / sendTarget) * 100 : 0);
  const floorsOn = k.floors_active !== false;
  const floorNote = !floorsOn && k.floors_start ? `Floors start ${fmtDate(k.floors_start)} · paused for warm-up` : "";
  let bounceCard = "";
  if (k.bounce_available) {
    bounceCard = `<div class="kpi ${k.bounce_warning ? "alert" : ""}"><div class="l">Bounce rate</div><div class="v">${pct(k.bounce_rate)}</div><div class="s">Must stay under ${pct(k.bounce_rate_max || 0.03)} · ${k.bounces || 0} bounce${k.bounces === 1 ? "" : "s"}</div></div>`;
  }
  let readyCard = "";
  if (k.ready_fields_present) {
    readyCard = `<div class="kpi accent"><div class="l">Ready for outreach</div><div class="v">${k.ready_for_outreach || 0}</div><div class="s">Has a personalization line and a verified email</div></div>`;
  }
  $("#kpis").innerHTML =
    `<div class="kpi accent"><div class="l">${sheetsMode ? "Creators by status" : "Contacts by stage"}</div><div class="v">${sheetsMode ? (k.creators || 0) : (k.contacts || 0)}</div><div class="s">${k.creators || 0} creators · ${k.brands || 0} brands${k.brand_contacts ? ` · ${k.brand_contacts} brand contacts` : ""}</div><div class="stagepills">${stageHtml}</div></div>` +
    `<div class="kpi${floorsOn ? "" : " paused"}"><div class="l">Daily input floor${floorsOn ? "" : " · paused"}</div><div class="v">${found}<span class="s"> / ${findTarget}</span></div><div class="s">${floorNote || "New contacts found today"}</div><div class="bar"><i style="width:${foundBar}%"></i></div><div class="v" style="font-size:20px;margin-top:10px">${sent}<span class="s"> / ${sendTarget}</span></div><div class="s">${floorsOn ? (`Emailed today${k.inboxes_over_cap ? ` · ${k.inboxes_over_cap} inbox${k.inboxes_over_cap === 1 ? "" : "es"} over the ${k.inbox_cap}/inbox cap` : ` · cap ${k.inbox_cap} per inbox`}`) : (floorNote || "Paused for warm-up")}</div><div class="bar"><i style="width:${sentBar}%"></i></div></div>` +
    `<div class="kpi"><div class="l">Reply rate</div><div class="v">${pct(rate)}</div><div class="s">${rateNote}</div></div>` +
    bounceCard +
    readyCard +
    (k.deals_available === false
      ? `<div class="kpi"><div class="l">Negotiating · Won</div><div class="v">${k.negotiating || 0}<span class="s"> / ${k.won || 0}</span></div><div class="s">Creators by Status. Deals are not in the sheets yet.</div></div>`
      : `<div class="kpi"><div class="l">Active deals · revenue</div><div class="v">${k.open_deals || 0}</div><div class="s">${money(k.revenue_paid)} paid · ${money(k.revenue_unpaid)} unpaid</div></div>`) +
    `<div class="kpi ${overdue && !k.paused_warmup ? "alert" : ""}"><div class="l">Overdue follow-ups</div><div class="v">${overdue}</div><div class="s">${k.followups_due_today || 0} due today · ${k.final_due || 0} final emails</div></div>`;
}


function dash(v) { return v === null || v === undefined ? "–" : String(v); }

function renderHandoffs() {
  const el = $("#handoffs");
  if (!el) return;
  const r = S.report || {};
  const h = r.handoffs || {};
  const steps = h.steps || [];
  const cap = r.send_capacity || {};
  const paused = !!(h.paused || (r.kpis && r.kpis.paused_warmup));
  const cards = steps.map((st) => {
    const val = st.available === false || st.value === null || st.value === undefined ? "–" : (st.target != null ? `${st.value}<span class="s"> / ${st.target}</span>` : String(st.value));
    const cls = paused || st.paused ? "paused" : (st.blocker ? "blocker" : "");
    return `<div class="handoff ${cls}">
      ${!paused && st.blocker ? '<span class="tag">Blocker</span>' : (paused ? '<span class="pause-tag">Paused</span>' : "")}
      <div class="who">${esc(st.owner)}</div>
      <div class="lab">${esc(st.label)}</div>
      <div class="v">${val}</div>
      ${st.note ? `<div class="note">${esc(st.note)}</div>` : ""}
    </div>`;
  }).join("");
  const capVal = cap.available === false || cap.capacity == null ? "–" : String(cap.capacity);
  const needVal = cap.needed == null ? "–" : String(cap.needed);
  const capCls = cap.warning ? "capacity warn" : "capacity";
  const capMsg = cap.warning
    ? `<div class="warn-msg">${needVal} needed vs ${capVal} capacity — ${esc(cap.warning)}</div>`
    : (cap.warmup_banner && (cap.available === false || cap.capacity === 0)
        ? `<div class="note">${esc(cap.warmup_banner)} · this inbox is excluded from capacity until then</div>`
        : `<div class="note">${cap.inboxes || 0} ready inbox${(cap.inboxes || 0) === 1 ? "" : "es"} × ${cap.inbox_cap || 35} cap${(cap.warming && cap.warming.length) ? ` · ${cap.warming.length} warming` : ""}</div>`);
  el.classList.toggle("paused", paused);
  el.innerHTML = `<div class="section" style="margin:0 0 8px"><h2>Daily handoffs${paused ? '<span class="pause-tag">Paused for warm-up</span>' : ""}</h2></div>
    <div class="handoffs">${cards || empty("Handoff numbers will appear once the lists have rows.")}</div>
    <div class="${capCls}"><div><div class="l">Send capacity</div><div class="v">${needVal} needed <span class="s">vs</span> ${capVal} capacity</div></div>${capMsg}</div>
    ${h.eod_note ? `<div class="eod">${esc(h.eod_note)}</div>` : ""}`;
}

function table(cols, rows, opts = {}) {

  if (!rows || !rows.length) return empty(opts.empty || "None yet.");
  const head = `<tr>${cols.map((c) => `<th class="${c.num ? "num" : ""}">${c.h}</th>`).join("")}</tr>`;
  const body = rows.map((row, i) => `<tr class="${opts.rowClass ? (opts.rowClass(row) || "") : ""}">${cols.map((c) => {
    const v = c.f ? c.f(row, i) : row[c.k];
    return `<td class="${c.num ? "num" : ""}">${v == null || v === "" ? "–" : v}</td>`;
  }).join("")}</tr>`).join("");
  return `<div style="overflow:auto"><table><thead>${head}</thead><tbody>${body}</tbody></table></div>`;
}

function nameCell(x) {
  return `<b>${esc(x.name || x.brand || "")}</b><div class="muted small">${pill(x.type || "")} ${esc(x.stage || "")}${x.email ? " · " + esc(x.email) : ""}</div>`;
}

function sectionQueue(r) {
  const a = r.action_items, e = (r.meta && r.meta.empty) || {};
  const replyCols = [
    { h: "Contact", f: nameCell },
    { h: "Waiting", num: true, f: (x) => x.sla_breached ? `<span class="flag">${hrs(x.awaiting_hours)} past 24h</span>` : hrs(x.awaiting_hours) },
    { h: "Mailbox", k: "owner_mailbox" },
    { h: "Subject", k: "last_subject" },
  ];
  const fuCols = [
    { h: "Contact", f: nameCell },
    { h: "Step", k: "next_step" },
    { h: "Due", f: (x) => `${fmtDate(x.next_due)} ${x.due_status === "overdue" ? '<span class="pill red">overdue</span>' : x.due_status === "today" ? '<span class="pill o">today</span>' : ""}` },
    { h: "Inbox", f: (x) => esc(x.inbox || x.owner_mailbox || "–") },
  ];
  const repliedCols = [{ h: "Contact", f: nameCell }, { h: "Inbox", f: (x) => esc(x.inbox || "–") }, { h: "Priority", k: "priority" }];
  const needs = a.replied_needs_response || [];
  const has = (a.replies_waiting.length + a.followups_due.length + a.final_due.length + needs.length) > 0;
  const kinds = (x) => `${pill(x.type || "")}`;
  return `<section class="section" id="queue"><h2>Today’s queue</h2>` +
    (has ? `<div class="grid3">` +
      (needs.length ? card("Replied: needs a response", needs.length, "Status is Replied in the sheet. Newest first is not tracked; answer these first.", table(repliedCols, needs), "r") : "") +
      (a.replies_waiting.length ? card("Replies waiting", a.replies_waiting.length, "Oldest first. Red means past the 24-hour reply deadline.",
        table(replyCols, a.replies_waiting, { empty: "No unreplied messages.", rowClass: (x) => x.sla_breached ? "q-sla" : "" }), a.replies_waiting.some((x) => x.sla_breached) ? "r" : "") : "") +
      card("Follow-ups due", a.followups_due.length, "Due today or overdue, from Next Follow-up Date and the sheet's Follow-up flag.", table(fuCols, a.followups_due, { empty: "No follow-ups due." }), a.followups_due.length ? "o" : "") +
      card("Final emails due", a.final_due.length, "Last touch in the cadence.", table(fuCols, a.final_due, { empty: "No final emails due." })) +
      `</div>` : empty(e.queue || "Nothing in today's queue.")) +
    `</section>`;
}

function funnelHtml(fun, emptyNote) {
  const steps = (fun && fun.steps) || fun || [];
  if (!steps.length || (fun && fun.total === 0)) return empty(emptyNote || "No contacts in this pipeline yet.");
  const max = Math.max(...steps.map((s) => s.count), 1);
  return `<div class="funnel">` + steps.map((s) => {
    const w = Math.max(2, Math.round((s.count / max) * 100));
    const conv = s.step === "New" ? "" : (s.conv_from_prev == null ? "–" : pct(s.conv_from_prev));
    return `<div class="row"><div class="lab">${esc(s.step)}</div><div class="track"><div class="barf" style="width:${w}%">${s.count}</div></div><div class="pct">${conv}</div></div>`;
  }).join("") + (fun && fun.lost ? `<div class="lost">${fun.lost} lost (not in the Won conversion)</div>` : "") + `</div>`;
}

function statusChips(counts, order) {
  if (!counts) return "";
  return `<div class="stagepills" style="margin:10px 0 4px">` + (order || Object.keys(counts)).map((k) => `<span>${esc(k)} <b>${counts[k] || 0}</b></span>`).join("") + `</div>`;
}

function sectionPipeline(r) {
  const f = (r.insights && r.insights.funnel) || {};
  const p = r.pipeline;
  const m = r.meta || {};
  const e = m.empty || {};
  const sheetsMode = m.mode === "sheets";
  const order = STAGES;
  const cols = (groups, fmt, ord) => `<div class="stagecols">${(ord || order).map((s) => { const it = (groups && groups[s]) || []; return `<div class="stagecol"><h4><span class="lab">${s}</span><span class="n">${it.length}</span></h4>${it.slice(0, 8).map((x) => `<div class="it">${fmt(x)}</div>`).join("")}${it.length > 8 ? `<div class="more">+${it.length - 8} more</div>` : (it.length ? "" : `<div class="more">—</div>`)}</div>`; }).join("")}</div>`;
  const creatorsTotal = p.creators_by_stage ? Object.values(p.creators_by_stage).reduce((a, b) => a + b, 0) : 0;
  const brandTracked = !sheetsMode || !!p.brand_status_counts;
  const brandsTotal = p.brands_by_stage ? Object.values(p.brands_by_stage).reduce((a, b) => a + b, 0) : 0;
  const brandCard = brandTracked
    ? card("Brands", brandsTotal, sheetsMode ? "Brand contacts by Status, from the Brand Contacts sheet." : "Same stages as creators. Won replaces the old Deal stage.",
        funnelHtml(f.brand, e.brands) + (sheetsMode ? statusChips(p.brand_status_counts, p.brand_status_order || m.status_order) : "") +
        (p.brand_pipeline && Object.values(p.brands_by_stage).some(Boolean) ? `<div style="margin-top:16px">${cols(p.brand_pipeline, (x) => `<b>${esc(x.name)}</b><div class="muted">${esc(x.category || "")}${x.contacts ? " · " + x.contacts + " contact(s)" : ""}</div>`, Object.keys(p.brand_pipeline || {}).includes("Not started") ? ["Not started", ...order] : null)}</div>` : ""))
    : card("Brands", null, "Pipeline by Status needs outreach tracking on the Brand Contacts sheet.", empty(e.brands || "Brand outreach tracking is not in the Brand Contacts sheet yet. See the Brands &amp; contacts section below for counts by Priority and Truth status."));
  return `<section class="section" id="pipeline"><h2>Pipeline by status</h2>
    <div class="grid2">
      ${card("Creators", creatorsTotal, "Conversion is the share of the previous step that reached this one.", funnelHtml(f.creator, e.creators) + (sheetsMode ? statusChips(p.creator_status_counts, m.status_order) : "") + (p.creator_roster && Object.values(p.creators_by_stage).some(Boolean) ? `<div style="margin-top:16px">${cols(p.creator_roster, (x) => `<b>${esc(x.name)}</b><div class="muted">${esc(x.sub || "")}</div>`)}</div>` : ""))}
      ${brandCard}
    </div>
    ${sectionTrade(r)}
  </section>`;
}

function sectionTrade(r) {
  const rows = (r.pipeline && r.pipeline.by_trade) || [];
  if (!rows.length) return "";
  return card("Per-trade breakdown", rows.length, "Shown because a trade field is present on at least one contact.",
    table([{ h: "Trade", k: "trade" }, { h: "Creators", k: "creators", num: true }, { h: "Brands", k: "brands", num: true }], rows));
}

function barRows(obj, order, total) {
  const keys = order || Object.keys(obj);
  const max = Math.max(1, ...keys.map((k) => obj[k] || 0));
  return `<div class="funnel">` + keys.map((k) => `<div class="row"><div class="lab">${esc(k)}</div><div class="track"><div class="barf" style="width:${Math.max(2, Math.round(((obj[k] || 0) / max) * 100))}%">${obj[k] || 0}</div></div><div class="pct">${total ? pct((obj[k] || 0) / total) : ""}</div></div>`).join("") + `</div>`;
}

function sectionBrands(r) {
  const b = r.brand_book;
  if (!b) return "";
  if (!b.available) return `<section class="section" id="brands"><h2>Brands &amp; contacts</h2>${card("Brand Contacts sheet", null, "", empty("The Brands sheet has not been read yet."))}</section>`;
  const t = b.totals;
  const trOrder = ["Cross-checked", "Single source", "Conflict", "Stale", "Left company", "Untagged"];
  const trKeys = trOrder.filter((k) => (b.contacts_by_truth || {})[k] != null).concat(Object.keys(b.contacts_by_truth || {}).filter((k) => !trOrder.includes(k)));
  const p1Cols = [
    { h: "Brand", f: (x) => `<b>${esc(x.brand)}</b>` },
    { h: "Contact", f: (x) => `${esc(x.name)}<div class="muted small">${esc(x.title || "")}</div>` },
    { h: "Truth", f: (x) => x.truth ? `<span class="pill ${["Conflict", "Stale", "Left company"].includes(x.truth) ? "o" : ""}">${esc(x.truth)}</span>` : "–" },
    { h: "Email / route", f: (x) => esc(x.email || x.route || "–") },
  ];
  const tr = b.tracking || {};
  return `<section class="section" id="brands"><h2>Brands &amp; contacts</h2>
    <div class="grid3" style="margin-bottom:12px">
      <div class="kpi accent"><div class="l">Brands</div><div class="v">${t.brands}</div><div class="s">${t.brands_with_p1} with a P1 contact</div></div>
      <div class="kpi"><div class="l">Contacts</div><div class="v">${t.contacts}</div><div class="s">${(b.contacts_by_priority || {}).P1 || 0} P1 · ${(b.contacts_by_priority || {}).P2 || 0} P2 · ${(b.contacts_by_priority || {}).P3 || 0} P3 · ${(b.contacts_by_priority || {}).Untagged || 0} untagged</div></div>
      <div class="kpi"><div class="l">Brand outreach tracking</div><div class="v" style="font-size:18px">${tr.present ? "On" : "Not yet"}</div><div class="s">${tr.present ? `Read from the ${esc(tr.tab || "")} tab${tr.log ? " + Outreach Log" : ""}` : "Status, Outreach Inbox, Touch # and an Outreach Log are picked up by header name when they appear."}</div></div>
    </div>
    <div class="grid2">
      ${card("Contacts by Priority", t.contacts, "", barRows(b.contacts_by_priority || {}, ["P1", "P2", "P3", "Avoid", "Untagged"], t.contacts))}
      ${card("Contacts by Truth status", t.contacts, "Yellow statuses need checking before outreach.", barRows(b.contacts_by_truth || {}, trKeys, t.contacts))}
    </div>
    <div style="height:12px"></div>
    <div class="grid2">
      ${card("Brands by Priority (best contact)", t.brands, "", barRows(b.brands_by_priority || {}, ["P1", "P2", "P3", "Avoid", "Untagged"], t.brands))}
      ${card("Brands by category group", t.brands, "", barRows(b.brands_by_group || {}, null, t.brands))}
    </div>
    <div style="height:12px"></div>
    ${card("P1 contacts", (b.p1 || []).length, "Influencer / creator partnerships contacts: the best people to pitch. Conflict and stale rows sort last.", `<div style="max-height:420px;overflow:auto">${table(p1Cols, b.p1 || [], { empty: "No P1 contacts." })}</div>`)}
  </section>`;
}

function sectionHygiene(r) {
  const h = r.hygiene;
  if (!h) return "";
  const rows = (list) => (list || []).map((x) => `<tr><td>${esc(x.check)}</td><td class="num">${x.count}</td><td><span class="pill ${x.status === "OK" ? "green" : (x.status === "Info" ? "" : "o")}">${esc(x.status)}</span></td></tr>`).join("");
  const tbl = (list) => `<div style="overflow:auto"><table><thead><tr><th>Check</th><th class="num">Count</th><th>Status</th></tr></thead><tbody>${rows(list)}</tbody></table></div>`;
  return `<section class="section" id="hygiene"><h2>Data hygiene</h2><div class="grid2">
    ${card("Creators", null, "Checked on the Creator Tracker. Check means someone should look at it; nothing here is an alarm.", tbl(h.creators))}
    ${card("Brand contacts", null, "Checked on the Brand Contacts sheet.", tbl(h.brands))}
  </div></section>`;
}

function sectionInboxes(r) {
  const rows = r.inbox_today || [];
  const cols = [
    { h: "Inbox", f: (x) => `<b>${esc(x.inbox)}</b>` },
    { h: "Sent today", num: true, f: (x) => `${x.sent_today}<span class="muted"> / ${x.cap}</span>` },
    { h: "Remaining", num: true, f: (x) => x.warming ? "–" : String(x.remaining) },
    { h: "Follow-ups due", num: true, f: (x) => String(x.followups_due) },
    { h: "New sends available", num: true, f: (x) => x.warming ? "–" : String(x.new_sends_available) },
    { h: "State", f: (x) => x.warming ? `<span class="pill">Warm-up until ${fmtDate(x.warming_until)}</span>` : (x.over_cap ? '<span class="pill red">over cap</span>' : '<span class="pill green">Ready</span>') },
  ];
  const sh = r.sheets || {};
  return `<section class="section" id="leaderboard"><h2>Sends today per inbox</h2>` +
    card("Inboxes", rows.length, "Counted from the Creator and Brand Outreach Logs combined, against each inbox's daily cap. Follow-ups are counted first.",
      rows.length ? table(cols, rows) + `<div class="small muted" style="margin-top:8px">${sh.log_rows_today || 0} send${sh.log_rows_today === 1 ? "" : "s"} logged today · ${sh.log_rows || 0} in the logs</div>` : empty("No outreach inboxes are set yet. They come from the Settings tab of the Creator Tracker.")) +
    logPerfHtml(r) + `</section>`;
}

function logPerfHtml(r) {
  const lp = r.log_performance;
  if (!lp) return "";
  const o = lp.overall || {};
  const minCta = lp.cta_min_sends || 100;
  const kpis = `<div class="grid3" style="margin-bottom:12px">
      <div class="kpi accent"><div class="l">Reply rate</div><div class="v">${pct(o.reply_rate)}</div><div class="s">${o.replies || 0} repl${o.replies === 1 ? "y" : "ies"} / ${o.sends || 0} sends</div></div>
      <div class="kpi"><div class="l">Positive reply rate</div><div class="v">${pct(o.positive_reply_rate)}</div><div class="s">${o.positive || 0} interested</div></div>
      <div class="kpi"><div class="l">Bounce rate</div><div class="v">${pct(o.bounce_rate)}</div><div class="s">${o.bounces || 0} bounce${o.bounces === 1 ? "" : "s"}</div></div>
    </div>`;
  const rateCols = (first) => [first,
    { h: "Sends", k: "sends", num: true },
    { h: "Replies", k: "replies", num: true },
    { h: "Reply rate", num: true, f: (x) => pct(x.reply_rate) },
    { h: "Positive", num: true, f: (x) => pct(x.positive_reply_rate) },
    { h: "Bounces", k: "bounces", num: true }];
  const inbox = table(rateCols({ h: "Inbox", f: (x) => `<b>${esc(x.inbox)}</b>` }), lp.by_inbox || [], { empty: "No logged sends yet." });
  const touch = table(rateCols({ h: "Touch #", f: (x) => x.touch == null ? "–" : String(x.touch) }), lp.by_touch || [], { empty: "No logged sends yet." });
  const cta = table(rateCols({ h: "CTA variant", f: (x) => `<b>${esc(x.cta)}</b>${x.too_early && x.cta !== "Untagged" ? ' <span class="pill">too early</span>' : ""}` }), lp.by_cta || [], { empty: "No logged sends yet." });
  const note = `From the Creator and Brand Outreach Logs. Only Initial and Follow-up rows count as sends; each reply or bounce is credited to the latest send to that creator or contact. A CTA variant is "too early" to judge under ${minCta} sends.` +
    (lp.unattributed_replies ? ` ${lp.unattributed_replies} repl${lp.unattributed_replies === 1 ? "y" : "ies"} had no earlier send to credit.` : "");
  return `<div style="margin-top:12px">` + card("Reply and bounce rates", null, note,
    kpis + `<div class="grid3">${card("By inbox", null, "", inbox)}${card("By touch #", null, "", touch)}${card("By CTA variant", null, "", cta)}</div>`) + `</div>`;
}

function sectionDeals(r) {
  if (r.meta && r.meta.deals_available === false) return "";
  const p = r.pipeline, e = (r.meta && r.meta.empty) || {};
  const items = p.deals || [];
  const body = !items.length ? empty(e.deals || "No deals yet.") :
    `<div class="deal-board">${items.map((d) => `<div class="deal">
        <h4>${esc(d.brand)}</h4>
        <div class="muted small">${esc(d.creators || "No creator set yet")}</div>
        <div class="amt">${money(d.brand_total)}</div>
        <div class="meta">${pill(d.stage)}${d.open ? "" : (d.paid ? '<span class="pill green">Paid</span>' : "")}${d.delivered ? `<span class="pill">${esc(d.delivered)}</span>` : ""}</div>
        <div class="small muted">Deadline ${d.deadline ? `${fmtDate(d.deadline)}${d.open && d.days_left < 0 ? ' <span class="flag">overdue</span>' : (d.open && d.days_left != null && d.days_left <= 7 ? ` · ${d.days_left}d` : "")}` : "–"} · ${d.paid ? "Paid" : esc(d.payment || "Unpaid")} · Agency ${money(d.cut)}</div>
      </div>`).join("")}</div>`;
  return `<section class="section" id="deals"><h2>Deals board</h2>` +
    `<div class="grid3" style="margin-bottom:12px">
      <div class="kpi accent"><div class="l">Open deal value</div><div class="v">${money(p.open_deal_value)}</div></div>
      <div class="kpi"><div class="l">Agency revenue paid</div><div class="v">${money(p.revenue_paid)}</div></div>
      <div class="kpi"><div class="l">Unpaid revenue</div><div class="v">${money(p.revenue_unpaid)}</div></div>
    </div>` + card("Deals", items.length, "Value, deadline, delivered and payment come from ClickUp when those fields exist.", body) +
    `</section>`;
}

function sectionCalendar(r) {
  const cal = r.calendar_7d || r.calendar || { days: [], rows: [] };
  const e = (r.meta && r.meta.empty) || {};
  const days = cal.days || [];
  if (!cal.rows.length) return `<section class="section" id="calendar"><h2>7-day cadence calendar</h2>${empty(e.calendar || "No scheduled cadence yet.")}</section>`;
  const head = `<tr><th class="name">Contact</th>${days.map((d) => `<th class="${d.today ? "td" : ""} ${d.weekend ? "we" : ""}">${fmtDate(d.date)}${d.today ? "<br>today" : ""}</th>`).join("")}</tr>`;
  const ev = (list) => (list || []).map((x) => `<span class="ev ${esc(x.kind)}" title="${esc(x.label)}">${x.kind === "sent" ? "S" : x.kind === "received" ? "R" : x.kind === "overdue" ? "!" : x.kind === "due" ? "D" : "·"}</span>`).join(" ");
  const body = cal.rows.map((row) => `<tr><td class="name"><b>${esc(row.name)}</b><div class="muted">${esc(row.stage)} · ${row.touches}/${row.total}</div></td>${days.map((d) => `<td class="${d.today ? "td" : ""} ${d.weekend ? "we" : ""}">${ev(row.events[d.date])}</td>`).join("")}</tr>`).join("");
  return `<section class="section" id="calendar"><h2>7-day cadence calendar</h2>` +
    card("Next 7 days", cal.total_rows, "", `<div class="legend"><span><span class="ev sent">S</span> Sent</span><span><span class="ev received">R</span> Reply</span><span><span class="ev due">D</span> Due</span><span><span class="ev overdue">!</span> Overdue</span><span><span class="ev overdue">B</span> Bounce</span><span><span class="ev planned">·</span> Planned</span></div><div class="cal"><table><thead>${head}</thead><tbody>${body}</tbody></table></div>`) +
    `</section>`;
}

function sectionLeaderboard(r) {
  if (r.meta && r.meta.mode === "sheets") return sectionInboxes(r);
  const lb = r.leaderboards, rows = lb.rows || [];
  const cols = [
    { h: "Mailbox", f: (x) => `<b>${esc(x.mailbox)}</b>` },
    { h: "Sent today", num: true, f: (x) => x.warming ? `${x.sent_today ?? 0}<div class="muted">Warm-up until ${fmtDate(x.warming_until)}</div>` : (x.over_cap ? `<span class="flag">${x.sent_today}</span><div class="muted">over ${x.inbox_cap} cap</div>` : String(x.sent_today ?? 0)) },
    { h: "Sent 7d", k: "sent_7d", num: true },
    { h: "Sent total", k: "sent_total", num: true },
    { h: "Need reply", k: "need_reply", num: true },
    { h: "Follow-ups due", k: "followups_due", num: true },
    { h: "Reply rate", num: true, f: (x) => pct(x.reply_rate) },
    { h: "Bounces", num: true, f: (x) => x.bounces ? `<span class="flag">${x.bounces}</span>` : "0" },
  ];
  const totals = lb.totals || {};
  return `<section class="section" id="leaderboard"><h2>Per-mailbox leaderboard</h2>` +
    card("Leaderboard", rows.length, "Always counts every mailbox, even when the mailbox filter is on.",
      rows.length ? table(cols, rows) + `<div class="small muted" style="margin-top:8px">Team totals · sent today ${totals.sent_today || 0} · need reply ${totals.need_reply || 0} · follow-ups due ${totals.followups_due || 0}</div>` : empty("No mailbox activity yet.")) +
    `</section>`;
}

function sectionActivity(r) {
  const rows = r.todays_log || [];
  const e = (r.meta && r.meta.empty) || {};
  const items = rows.map((x) => `<div class="item"><div class="mono muted">${esc(x.time || "logged")}</div><div>${x.direction === "sent" ? '<span class="pill creator">SENT</span>' : '<span class="pill green">RECEIVED</span>'}</div><div><b>${esc(x.contact)}</b><div class="muted small">${esc(x.subject || "")}</div></div><div class="muted small">${pill(x.type)} ${esc(x.mailbox || "")}</div></div>`).join("");
  return `<section class="section" id="activity"><h2>Activity feed</h2>` +
    card(`Today · ${fmtDate(r.today)}`, rows.length, "Sent and received today, from mail and the ClickUp Activity Log.",
      rows.length ? `<div class="feed">${items}</div>` : empty(e.activity || "Nothing sent or received today yet.")) +
    `</section>`;
}

function render() {
  if (!S.report) return;
  renderHeader();
  renderBanners();
  renderKpis();
  renderHandoffs();
  const r = S.report;
  $("#main").innerHTML = sectionQueue(r) + sectionPipeline(r) + sectionBrands(r) + sectionHygiene(r) + sectionDeals(r) + sectionCalendar(r) + sectionLeaderboard(r) + sectionActivity(r);
  document.querySelectorAll("#jump a").forEach((a) => { const id = a.getAttribute("href").slice(1); if (id !== "handoffs") a.style.display = document.getElementById(id) ? "" : "none"; });
  markJump();
}

async function bindSettings() {
  const [st, cfg] = await Promise.all([api("/api/status"), api("/api/config")]);
  S.status = st; S.cfg = cfg;
  const c = cfg.cadence, sh = (st.sources || {}).sheets || {};
  const sc = (cfg.sources || {}).sheets || {};
  const ids = sc.ids || {};
  const stateCls = sh.state === "connected" ? "on" : (sh.state === "not_connected" || sh.state === "off" ? "idle" : "warn");
  const sheetBlock = `<div class="conn"><span class="dot ${esc(sh.state || "")}"></span><div class="body"><div class="t">Google Sheets <span class="pill">${esc((sh.state || "").replace("_", " "))}</span></div>
      <div class="d">${esc(sh.detail || "")}</div>
      ${sh.service_account ? `<div class="small" style="margin-top:6px">Service account: <b>${esc(sh.service_account)}</b>. Share both sheets with this email as <b>Viewer</b>.</div>` : `<div class="small muted" style="margin-top:6px">After the key is saved, its email appears here. Share both sheets with it as Viewer.</div>`}
      <div class="form" style="margin-top:8px">
        <label>Service account key file path (the key stays on this computer, never committed; ~ works)</label>
        <input type="text" id="shKeyPath" value="${esc(sc.key_path || "credentials/service-account.json")}">
        <label>Or paste the key JSON here (saved to credentials/service-account.json, never shown again)</label>
        <textarea id="shKeyPaste" rows="3" placeholder="{ &quot;type&quot;: &quot;service_account&quot;, … }" autocomplete="off"></textarea>
        <label>Or upload the key file <input type="file" id="shKeyFile" accept=".json"></label>
        <label>Creator Tracker sheet id</label><input type="text" id="shIdCreators" value="${esc(ids.creators || "")}">
        <label>Brand Contacts sheet id</label><input type="text" id="shIdBrands" value="${esc(ids.brands || "")}">
        <label>Live read at most every (minutes)</label><input type="number" id="shMin" min="1" value="${sc.min_refresh_minutes || 5}">
      </div>
      <div class="row-actions"><button class="primary small" id="shSave">Save</button><button class="small" id="shTest">Test connection</button><span id="shRes" class="small"></span></div></div></div>`;
  $("#settings").innerHTML = (st.sample_mode ? `<div class="warn">Sample mode is ON. The dashboard shows fake test data. Turn it off below to see the live data.</div>` : "") +
    card("Connections", null, "Read-only. The dashboard reads the two Google Sheets and nothing else. ClickUp is retired.", sheetBlock) +
    card("Follow-up cadence", null, "Touch # and Next Follow-up Date come from the sheet's own formulas and are never recomputed. This cadence is the default for labels and non-sheet data. Saved to config.json.",
      `<div class="form">
        <label>Follow-ups after first email (at most 4 touches in total: 3 follow-ups)</label><input type="number" id="cFu" min="0" max="10" value="${c.followups}">
        <label>Fallback gap between touches (business days)</label><input type="number" id="cGap" min="1" max="30" value="${c.gap_days}">
        <label>Skip weekends</label><input type="checkbox" id="cWe" ${c.skip_weekends ? "checked" : ""}>
        <label>Reply SLA (hours)</label><input type="number" id="cSla" min="1" max="240" value="${c.reply_sla_hours}">
      </div>
      <p class="hint">Default (Creator Tracker): follow-ups 3, 4, 5 and 7 business days apart, at most 4 touches. Replies and Do-Not-Contact stop the sequence.</p>
      <div class="row-actions"><button class="primary" id="saveCad">Save cadence</button><button id="preTracker">Creator Tracker (3/4/5/7 days, 4 touches)</button><button id="preCourse">Course (4 touches)</button><button id="preRizq">Rizq brief</button><button id="preSpark">Sparkstate</button></div>`) +
    card("General", null, "",
      `<div class="form">
        <label>Daily floor — new contacts found</label><input type="number" id="gFind" min="0" value="${cfg.daily_find_target || 50}">
        <label>Daily floor — emails sent</label><input type="number" id="gTarget" min="1" value="${cfg.daily_send_target}">
        <label>Per-inbox send cap (per day). The Settings tab of the Creator Tracker overrides this per inbox.</label><input type="number" id="gCap" min="1" value="${cfg.per_inbox_send_cap || 35}">
        <label>Outreach inboxes (one per line). The sheet's INBOXES table overrides this when connected.</label>
        <textarea id="gInboxes" rows="3">${esc((cfg.outreach_inboxes || []).map((x) => typeof x === "string" ? x : (x.email || "")).join("\n"))}</textarea>
        <label>Inbox warm-up (one per line: email, YYYY-MM-DD). A warming inbox is excluded from send capacity until that date.</label>
        <textarea id="gWarm" rows="3">${esc((cfg.inbox_states || []).map((x) => typeof x === "string" ? x : ((x.email || "") + (x.warming_until ? ", " + x.warming_until : ""))).join("\n"))}</textarea>
        <label>Bounce-rate ceiling (percent)</label><input type="number" id="gBounce" min="0" max="100" step="0.1" value="${((cfg.bounce_rate_max || 0.03) * 100)}">
        <label>Auto-refresh (minutes, 0 = off; live reads are limited to the interval above)</label><input type="number" id="gAuto" min="0" value="${cfg.auto_refresh_minutes}">
        <label>Timezone</label><input type="text" id="gTz" value="${esc(cfg.timezone)}">
        <label>Sample data mode</label><input type="checkbox" id="gSample" ${cfg.sample_mode ? "checked" : ""}>
      </div><div class="row-actions"><button class="primary" id="saveGen">Save settings</button></div>`);

  const num = (id) => Number($(id).value);
  const saveCfg = async (patch, msg) => { S.cfg = await api("/api/config", { method: "POST", body: JSON.stringify(patch) }); setupAuto(); toast(msg || "Saved"); };
  $("#saveCad").onclick = async () => { await saveCfg({ cadence: { ...(c || {}), followups: num("#cFu"), gap_days: num("#cGap"), skip_weekends: $("#cWe").checked, reply_sla_hours: num("#cSla") } }, "Cadence saved"); await loadReport(); };
  const preset = (id, name, label) => { $(id).onclick = async () => { await api("/api/cadence/preset/" + name, { method: "POST" }); toast(label + " cadence applied"); await loadReport(); }; };
  preset("#preTracker", "tracker", "Creator Tracker"); preset("#preCourse", "course", "Course (4 touches)"); preset("#preRizq", "rizq", "Rizq brief"); preset("#preSpark", "sparkstate", "Sparkstate");
  $("#saveGen").onclick = async () => {
    const outreach_inboxes = $("#gInboxes").value.split(/[\n,]/).map((x) => x.trim()).filter(Boolean);
    const inbox_states = $("#gWarm").value.split("\n").map((line) => line.trim()).filter(Boolean).map((line) => {
      const [email, until] = line.split(",").map((x) => x.trim());
      return until ? { email, warming_until: until } : { email };
    }).filter((x) => x.email);
    const sampleChanged = $("#gSample").checked !== !!S.cfg.sample_mode;
    await saveCfg({ daily_send_target: num("#gTarget"), daily_find_target: num("#gFind"), per_inbox_send_cap: num("#gCap"), bounce_rate_max: num("#gBounce") / 100, auto_refresh_minutes: num("#gAuto"), timezone: $("#gTz").value.trim(), sample_mode: $("#gSample").checked, outreach_inboxes, inbox_states });
    if (sampleChanged) await getReport(); else await loadReport();
  };
  $("#shSave").onclick = async () => {
    const res = $("#shRes"); res.textContent = "Saving…";
    try {
      const pasted = $("#shKeyPaste").value.trim();
      if (pasted) {
        const r = await api("/api/sheets/key", { method: "POST", body: JSON.stringify({ json: pasted }) });
        $("#shKeyPaste").value = "";
        if (!r.ok) { res.textContent = "Key not saved: " + r.error; return; }
      }
      const f = $("#shKeyFile").files[0];
      if (f) {
        const fd = new FormData(); fd.append("file", f);
        const r = await (await fetch("/api/sheets/key", { method: "POST", body: fd })).json();
        if (!r.ok) { res.textContent = "Key not saved: " + r.error; return; }
      }
      await saveCfg({ sources: { sheets: { key_path: $("#shKeyPath").value.trim() || "credentials/service-account.json", min_refresh_minutes: num("#shMin") || 5, ids: { creators: $("#shIdCreators").value.trim(), brands: $("#shIdBrands").value.trim() } } } }, "Sheets settings saved");
      await getReport(); await bindSettings();
    } catch (e) { res.textContent = "Failed: " + e.message; }
  };
  $("#shTest").onclick = async () => {
    const res = $("#shRes"); res.textContent = "Testing…";
    const r = await api("/api/sheets/test", { method: "POST" });
    if (!r.ok) { res.textContent = "Not connected: " + r.error; return; }
    res.textContent = ["creators", "brands"].map((k) => `${k}: ` + (r.sheets[k].ok ? "OK, " + r.sheets[k].tabs.length + " tabs" : r.sheets[k].error)).join(" · ");
  };
}

boot().catch((e) => { $("#main").innerHTML = `<div class="warn">Could not load the dashboard: ${esc(e.message)}</div>`; });
