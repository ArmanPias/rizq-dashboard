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
  const cu = src.clickup === "connected" || (st.sources && st.sources.clickup && st.sources.clickup.state === "connected");
  chips.push(chip("ClickUp", cu ? "on" : (src.clickup === "error" ? "warn" : "idle"), cu ? "Rizq Creation" : (src.clickup === "error" ? "Unreachable" : "Off")));
  const inboxOn = src.inbox === "connected";
  chips.push(chip("Inbox & Ops", inboxOn ? "on" : "idle", inboxOn ? "Mail connected" : "Not connected"));
  const backup = src.backup === "in_use";
  chips.push(chip("Backup", backup ? "warn" : "idle", backup ? "In use" : "Standby"));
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
  if (r.sample_mode) bits.push(`<div class="banner fresh">Sample mode is on. Fake test data only — turn it off in Settings to see the live pipeline.</div>`);
  if (m.starting_fresh) bits.push(`<div class="banner fresh">Starting fresh. Add creators in ClickUp &gt; Rizq Creation &gt; Creators (and brands, deals, or activity as you go). This view will stay at zero until those lists have tasks — the old workbook is not shown.</div>`);
  if (m.backup_label) bits.push(`<div class="banner backup">${esc(m.backup_label)}</div>`);
  if (m.closed_count) bits.push(`<div class="banner warn">Closed should be empty, but ${m.closed_count} task${m.closed_count === 1 ? " is" : "s are"} in Closed (counted as Lost). Ask Crew Manager to clear them.</div>`);
  if (r.insights && r.insights.spam_warning) bits.push(`<div class="banner warn">Spam warning: 500+ emails sent with 5 or fewer replies.</div>`);
  if (kpisBounceWarn(r)) bits.push(`<div class="banner warn">Bounce rate is ${pct(r.kpis.bounce_rate)} — keep it under ${pct(r.kpis.bounce_rate_max || 0.03)}.</div>`);
  const cap = r.send_capacity || {};
  if (cap.warmup_banner) bits.push(`<div class="banner warmup">${esc(cap.warmup_banner)}</div>`);
  if (cap.warning) bits.push(`<div class="banner warn">Send capacity: ${cap.needed} needed today, ${cap.capacity == null ? "–" : cap.capacity} available — ${esc(cap.warning)}.</div>`);
  $("#banners").innerHTML = bits.join("");
}

function renderKpis() {
  const r = S.report, k = r.kpis, bm = ((r.insights || {}).reply_rates || {}).creator || {};
  const stages = (k.contacts_by_stage || {});
  const stageHtml = STAGES.map((s) => `<span>${esc(s)} <b>${stages[s] || 0}</b></span>`).join("");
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
    `<div class="kpi accent"><div class="l">Contacts by stage</div><div class="v">${k.contacts || 0}</div><div class="s">${k.creators || 0} creators · ${k.brands || 0} brands</div><div class="stagepills">${stageHtml}</div></div>` +
    `<div class="kpi${floorsOn ? "" : " paused"}"><div class="l">Daily input floor${floorsOn ? "" : " · paused"}</div><div class="v">${found}<span class="s"> / ${findTarget}</span></div><div class="s">${floorNote || "New contacts found today"}</div><div class="bar"><i style="width:${foundBar}%"></i></div><div class="v" style="font-size:20px;margin-top:10px">${sent}<span class="s"> / ${sendTarget}</span></div><div class="s">${floorsOn ? (`Emailed today${k.inboxes_over_cap ? ` · ${k.inboxes_over_cap} inbox${k.inboxes_over_cap === 1 ? "" : "es"} over the ${k.inbox_cap}/inbox cap` : ` · cap ${k.inbox_cap} per inbox`}`) : (floorNote || "Paused for warm-up")}</div><div class="bar"><i style="width:${sentBar}%"></i></div></div>` +
    `<div class="kpi"><div class="l">Reply rate</div><div class="v">${pct(rate)}</div><div class="s">${rateNote}</div></div>` +
    bounceCard +
    readyCard +
    `<div class="kpi"><div class="l">Active deals · revenue</div><div class="v">${k.open_deals || 0}</div><div class="s">${money(k.revenue_paid)} paid · ${money(k.revenue_unpaid)} unpaid</div></div>` +
    `<div class="kpi ${overdue ? "alert" : ""}"><div class="l">Overdue follow-ups</div><div class="v">${overdue}</div><div class="s">${k.followups_due_today || 0} due today · ${k.final_due || 0} final emails</div></div>`;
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
    { h: "Last contact", f: (x) => fmtDate(x.last_contact) },
  ];
  const has = (a.replies_waiting.length + a.followups_due.length + a.final_due.length) > 0;
  return `<section class="section" id="queue"><h2>Today’s queue</h2>` +
    (has ? `<div class="grid3">` +
      card("Replies waiting", a.replies_waiting.length, "Oldest first. Red means past the 24-hour reply deadline.",
        table(replyCols, a.replies_waiting, { empty: "No unreplied messages.", rowClass: (x) => x.sla_breached ? "q-sla" : "" }), a.replies_waiting.some((x) => x.sla_breached) ? "r" : "") +
      card("Follow-ups due", a.followups_due.length, "Due today or overdue.", table(fuCols, a.followups_due, { empty: "No follow-ups due." }), a.followups_due.length ? "o" : "") +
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

function sectionPipeline(r) {
  const f = (r.insights && r.insights.funnel) || {};
  const p = r.pipeline;
  const e = (r.meta && r.meta.empty) || {};
  const order = STAGES;
  const cols = (groups, fmt) => `<div class="stagecols">${order.map((s) => { const it = (groups && groups[s]) || []; return `<div class="stagecol"><h4><span class="lab">${s}</span><span class="n">${it.length}</span></h4>${it.slice(0, 8).map((x) => `<div class="it">${fmt(x)}</div>`).join("")}${it.length > 8 ? `<div class="more">+${it.length - 8} more</div>` : (it.length ? "" : `<div class="more">—</div>`)}</div>`; }).join("")}</div>`;
  return `<section class="section" id="pipeline"><h2>Pipeline funnel</h2>
    <div class="grid2">
      ${card("Creators", p.creators_by_stage ? Object.values(p.creators_by_stage).reduce((a, b) => a + b, 0) : 0, "Conversion is the share of the previous step that reached this one.", funnelHtml(f.creator, e.creators) + (p.creator_roster && Object.values(p.creators_by_stage).some(Boolean) ? `<div style="margin-top:16px">${cols(p.creator_roster, (x) => `<b>${esc(x.name)}</b><div class="muted">${esc(x.sub || "")}</div>`)}</div>` : ""))}
      ${card("Brands", p.brands_by_stage ? Object.values(p.brands_by_stage).reduce((a, b) => a + b, 0) : 0, "Same stages as creators. Won replaces the old Deal stage.", funnelHtml(f.brand, e.brands) + (p.brand_pipeline && Object.values(p.brands_by_stage).some(Boolean) ? `<div style="margin-top:16px">${cols(p.brand_pipeline, (x) => `<b>${esc(x.name)}</b><div class="muted">${esc(x.category || "")}${x.contacts ? " · " + x.contacts + " contact(s)" : ""}</div>`)}</div>` : ""))}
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

function sectionDeals(r) {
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
  $("#main").innerHTML = sectionQueue(r) + sectionPipeline(r) + sectionDeals(r) + sectionCalendar(r) + sectionLeaderboard(r) + sectionActivity(r);
  markJump();
}

async function bindSettings() {
  const [st, cfg] = await Promise.all([api("/api/status"), api("/api/config")]);
  S.status = st; S.cfg = cfg;
  const s = st.sources, c = cfg.cadence, src = cfg.sources;
  const conn = (key, extra = "") => { const x = s[key]; return `<div class="conn"><span class="dot ${esc(x.state)}"></span><div class="body"><div class="t">${esc(x.name)} <span class="pill">${esc((x.state || "").replace("_", " "))}</span></div><div class="d">${esc(x.detail)}${x.last_pull ? ` · last pull ${x.last_pull.ok ? "OK" : "failed: " + esc(x.last_pull.error)}` : ""}</div>${extra}</div></div>`; };
  const gm = s.gmail.mailboxes || [];
  const gmailExtra = `<div class="row-actions">${gm.map((m) => `<span class="pill">${esc(m)} <a class="link" href="#" data-rm="${esc(m)}">remove</a></span>`).join(" ")}</div>
    <div class="row-actions"><button class="primary small" id="gmAdd">+ Add mailbox</button><label class="small">Upload credentials.json <input type="file" id="upCreds" accept=".json"></label></div><div id="gmAuth" class="small"></div>`;
  const cuLists = (src.clickup.lists || []).map((l) => `${l.id}:${l.type}`).join(", ");
  const cu = s.clickup || {};
  const cuUsed = (cu.lists || []).map((l) => `${esc(l.folder ? l.folder + "/" : "")}${esc(l.name || l.id)} (${esc(l.type)}${l.task_count != null ? ", " + l.task_count : ""})`).join(", ");
  const cuExtra = `<div class="form" style="margin-top:8px">
        <label>ClickUp API token (saved only in this app's .env on this computer; never shown again)</label>
        <input type="password" id="cuToken" autocomplete="off" placeholder="${cu.token_set ? "Token saved — paste a new one to replace it" : "pk_…"}">
      </div>
      <div class="row-actions"><button class="primary small" id="cuSave">Save token</button><button class="small" id="cuTest">Test ClickUp token</button><span id="cuRes" class="small"></span></div>
      ${cuUsed ? `<div class="small">Using Rizq Creation: ${cuUsed}</div>` : `<div class="small muted">Source of truth: Team Space &gt; Rizq Creation (Creators, Brands, Deals, Activity Log). Older lists are not used.</div>`}`;
  $("#settings").innerHTML = (st.sample_mode ? `<div class="warn">Sample mode is ON. The dashboard shows fake test data. Turn it off below to see the live pipeline.</div>` : "") +
    card("Connections", null, "Press Sync now after changing anything. The workbook is only used if ClickUp cannot be reached.",
      conn("clickup", cuExtra) + conn("crm_xlsx", `<div class="row-actions"><label class="small">Upload a backup workbook (.xlsx) <input type="file" id="upCrm" accept=".xlsx"></label></div>`) +
      conn("gmail", gmailExtra) + conn("gsheet") + conn("csv_import", `<div class="row-actions"><label class="small">Upload mail CSV <input type="file" id="upCsv" accept=".csv"></label></div>`)) +
    card("Follow-up cadence", null, "Gaps are a per-step list in config (Course preset fills them). Total touches = 1 + follow-ups. Saved to config.json.",
      `<div class="form">
        <label>Follow-ups after first email (undecided: 1, or 2–3)</label><input type="number" id="cFu" min="0" max="10" value="${c.followups}">
        <label>Fallback gap between touches (days)</label><input type="number" id="cGap" min="1" max="30" value="${c.gap_days}">
        <label>Skip weekends</label><input type="checkbox" id="cWe" ${c.skip_weekends ? "checked" : ""}>
        <label>Reply SLA (hours)</label><input type="number" id="cSla" min="1" max="240" value="${c.reply_sla_hours}">
      </div>
      <p class="hint">Course (4 touches): Touch 1 (Prospect→Contacted); creator FU1 after 1 business day, brand FU1 after 24h; FU2 = 2 business days after FU1 (prefer Tue/Thu, never weekend); Touch 4 (last) = 2 business days after FU2. No reply after Touch 4 → Lost “no reply”. Any reply stops the sequence → Replied. Replies older than 24h are flagged red.</p>
      <div class="row-actions"><button class="primary" id="saveCad">Save cadence</button><button id="preRizq">Rizq brief preset (1 follow-up, 3 days)</button><button id="preCourse">Course (4 touches)</button><button id="preSpark">Sparkstate preset</button></div>`) +
    card("General", null, "",
      `<div class="form">
        <label>Daily floor — new contacts found</label><input type="number" id="gFind" min="0" value="${cfg.daily_find_target || 50}">
        <label>Daily floor — emails sent</label><input type="number" id="gTarget" min="1" value="${cfg.daily_send_target}">
        <label>Per-inbox send cap (per day)</label><input type="number" id="gCap" min="1" value="${cfg.per_inbox_send_cap || 35}">
        <label>Outreach inboxes (one per line, or comma-separated). Capacity = ready inboxes × cap. Leave blank to use connected mailboxes.</label>
        <textarea id="gInboxes" rows="3">${esc((cfg.outreach_inboxes || []).map((x) => typeof x === "string" ? x : (x.email || "")).join("\n"))}</textarea>
        <label>Inbox warm-up (one per line: email, YYYY-MM-DD). A warming inbox is excluded from send capacity until that date.</label>
        <textarea id="gWarm" rows="3">${esc((cfg.inbox_states || []).map((x) => typeof x === "string" ? x : ((x.email || "") + (x.warming_until ? ", " + x.warming_until : ""))).join("\n"))}</textarea>
        <label>Bounce-rate ceiling (percent)</label><input type="number" id="gBounce" min="0" max="100" step="0.1" value="${((cfg.bounce_rate_max || 0.03) * 100)}">
        <label>Auto-refresh (minutes, 0 = off)</label><input type="number" id="gAuto" min="0" value="${cfg.auto_refresh_minutes}">
        <label>Timezone</label><input type="text" id="gTz" value="${esc(cfg.timezone)}">
        <label>CRM workbook path (backup only)</label><input type="text" id="gCrm" value="${esc(src.crm_xlsx.path)}">
        <label>Gmail lookback (days)</label><input type="number" id="gLook" min="7" value="${src.gmail.lookback_days}">
        <label>CSV import enabled</label><input type="checkbox" id="gCsv" ${src.csv_import.enabled ? "checked" : ""}>
        <label>ClickUp enabled</label><input type="checkbox" id="cuOn" ${src.clickup.enabled ? "checked" : ""}>
        <label>ClickUp lists (leave as the Rizq Creation IDs unless Crew Manager changes them)</label><input type="text" id="cuLists" value="${esc(cuLists)}">
        <label>Google Sheet CRM enabled</label><input type="checkbox" id="gsOn" ${src.gsheet.enabled ? "checked" : ""}>
        <label>Google Sheet mode</label><select id="gsMode"><option value="export_url" ${src.gsheet.mode === "export_url" ? "selected" : ""}>Export / publish URL</option><option value="service_account" ${src.gsheet.mode === "service_account" ? "selected" : ""}>Service account JSON</option></select>
        <label>Sheet export URL</label><input type="text" id="gsUrl" value="${esc(src.gsheet.export_url)}">
        <label>Sheet ID (service account)</label><input type="text" id="gsId" value="${esc(src.gsheet.sheet_id)}">
        <label>Service account JSON path</label><input type="text" id="gsSa" value="${esc(src.gsheet.service_account_json)}">
        <label>Sample data mode</label><input type="checkbox" id="gSample" ${cfg.sample_mode ? "checked" : ""}>
      </div><div class="row-actions"><button class="primary" id="saveGen">Save settings</button></div>`);

  const num = (id) => Number($(id).value);
  const saveCfg = async (patch, msg) => { S.cfg = await api("/api/config", { method: "POST", body: JSON.stringify(patch) }); setupAuto(); toast(msg || "Saved"); };
  $("#saveCad").onclick = async () => { await saveCfg({ cadence: { ...(c || {}), followups: num("#cFu"), gap_days: num("#cGap"), skip_weekends: $("#cWe").checked, reply_sla_hours: num("#cSla") } }, "Cadence saved"); await loadReport(); };
  $("#preRizq").onclick = async () => { await api("/api/cadence/preset/rizq", { method: "POST" }); toast("Rizq brief cadence applied"); await loadReport(); };
  $("#preCourse").onclick = async () => { await api("/api/cadence/preset/course", { method: "POST" }); toast("Course (4 touches) cadence applied"); await loadReport(); };
  $("#preSpark").onclick = async () => { await api("/api/cadence/preset/sparkstate", { method: "POST" }); toast("Sparkstate cadence applied"); await loadReport(); };
  $("#saveGen").onclick = async () => {
    const lists = $("#cuLists").value.split(",").map((x) => x.trim()).filter(Boolean).map((x) => { const [id, type] = x.split(":"); return { id: id.trim(), type: (type || "creator").trim() }; });
    const sampleChanged = $("#gSample").checked !== !!S.cfg.sample_mode;
    const outreach_inboxes = $("#gInboxes").value.split(/[\n,]/).map((x) => x.trim()).filter(Boolean);
    const inbox_states = $("#gWarm").value.split("\n").map((line) => line.trim()).filter(Boolean).map((line) => {
      const [email, until] = line.split(",").map((x) => x.trim());
      return until ? { email, warming_until: until } : { email };
    }).filter((x) => x.email);
    await saveCfg({ daily_send_target: num("#gTarget"), daily_find_target: num("#gFind"), per_inbox_send_cap: num("#gCap"), bounce_rate_max: num("#gBounce") / 100, auto_refresh_minutes: num("#gAuto"), timezone: $("#gTz").value.trim(), sample_mode: $("#gSample").checked, outreach_inboxes, inbox_states,
      sources: { crm_xlsx: { path: $("#gCrm").value.trim(), enabled: true }, gmail: { lookback_days: num("#gLook") }, csv_import: { enabled: $("#gCsv").checked },
        clickup: { enabled: $("#cuOn").checked, auto_discover: false, lists }, gsheet: { enabled: $("#gsOn").checked, mode: $("#gsMode").value, export_url: $("#gsUrl").value.trim(), sheet_id: $("#gsId").value.trim(), service_account_json: $("#gsSa").value.trim() } } });
    if (sampleChanged) await getReport(); else await loadReport();
  };
  document.querySelectorAll("[data-rm]").forEach((a) => a.onclick = async (e) => { e.preventDefault(); if (!confirm("Disconnect " + a.dataset.rm + "? (Removes its local token and cache only.)")) return; await api("/api/gmail/remove", { method: "POST", body: JSON.stringify({ email: a.dataset.rm }) }); bindSettings(); render(); });
  $("#gmAdd").onclick = async () => {
    try {
      const r = await api("/api/gmail/add", { method: "POST" });
      $("#gmAuth").innerHTML = `A Google sign-in tab should open. If not, <a class="link" target="_blank" href="${esc(r.url)}">open it here</a>. Waiting…`;
      const poll = setInterval(async () => {
        const a = await api("/api/gmail/auth-status");
        if (a.state === "done") { clearInterval(poll); toast("Connected " + a.email); await getReport(); bindSettings(); }
        if (a.state === "error") { clearInterval(poll); $("#gmAuth").innerHTML = `<span class="flag">Sign-in failed: ${esc(a.error)}</span>`; }
      }, 2000);
    } catch (e) { $("#gmAuth").innerHTML = `<span class="flag">${esc(e.message)}</span>`; }
  };
  $("#cuSave").onclick = async () => {
    const token = $("#cuToken").value.trim();
    const r = await api("/api/clickup/token", { method: "POST", body: JSON.stringify({ token }) });
    $("#cuToken").value = "";
    $("#cuRes").textContent = r.ok ? "Saved. Signed in as " + r.user : "Failed: " + r.error;
    if (r.ok) { toast("ClickUp token saved on this computer"); await bindSettings(); }
  };
  $("#cuTest").onclick = async () => { const r = await api("/api/clickup/test", { method: "POST" }); $("#cuRes").textContent = r.ok ? "OK, signed in as " + r.user : "Failed: " + r.error; };
  const up = (id, kind) => { $(id).onchange = async (e) => { const f = e.target.files[0]; if (!f) return; const fd = new FormData(); fd.append("file", f);
    const r = await fetch("/api/upload/" + kind, { method: "POST", body: fd }); const j = await r.json(); toast(r.ok ? "Saved " + j.saved : "Upload failed: " + j.detail); if (r.ok) bindSettings(); }; };
  up("#upCrm", "crm"); up("#upCsv", "csv"); up("#upCreds", "credentials");
}

boot().catch((e) => { $("#main").innerHTML = `<div class="warn">Could not load the dashboard: ${esc(e.message)}</div>`; });
