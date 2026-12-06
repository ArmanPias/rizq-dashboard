/* Rizq Creation outreach dashboard. Vanilla JS, no build step. */
const S = { report: null, cfg: null, status: null, tab: "action", selected: [], timer: null };
const $ = (s) => document.querySelector(s);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const pct = (r) => (r === null || r === undefined ? "–" : (r * 100).toFixed(1) + "%");
const money = (n) => "$" + Number(n || 0).toLocaleString(undefined, { maximumFractionDigits: 0 });
const fmtDate = (s) => { if (!s) return "–"; const d = new Date(s.length === 10 ? s + "T12:00:00" : s); return d.toLocaleDateString(undefined, { month: "short", day: "numeric" }); };
const TZ = () => (S.report && S.report.timezone) || undefined;
const fmtDT = (s) => s ? new Date(s).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZone: TZ(), timeZoneName: "short" }) : "–";
const hrs = (h) => h == null ? "–" : h < 48 ? Math.round(h) + "h" : Math.round(h / 24) + "d";
const pill = (t) => `<span class="pill ${esc(t)}">${esc(t === "unknown" ? "not in CRM" : t)}</span>`;
const toast = (m, ms = 3500) => { const t = $("#toast"); t.textContent = m; t.classList.remove("hidden"); clearTimeout(t._h); t._h = setTimeout(() => t.classList.add("hidden"), ms); };
const card = (title, count, hint, body, cls = "") => `<div class="card"><h3>${esc(title)}${count !== null ? `<span class="count ${cls}">${count}</span>` : ""}</h3>${hint ? `<p class="hint">${hint}</p>` : ""}${body}</div>`;
const empty = (m) => `<div class="empty">${m}</div>`;

async function api(path, opts = {}) {
  const r = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
  if (!r.ok) { let m = r.statusText; try { m = (await r.json()).detail || m; } catch (e) {} throw new Error(m); }
  return r.json();
}

/* ---------- boot ---------- */
async function boot() {
  const params = new URLSearchParams(location.search);
  S.selected = params.has("mailboxes") ? params.get("mailboxes").split(",").filter(Boolean) : JSON.parse(localStorage.getItem("rizq_mb") || "[]");
  S.tab = (location.hash || "#action").slice(1);
  document.querySelectorAll("#tabs a").forEach((a) => a.onclick = () => { location.hash = a.dataset.tab; });
  window.onhashchange = () => { S.tab = location.hash.slice(1) || "action"; render(); };
  $("#refreshBtn").onclick = getReport;
  $("#mbBtn").onclick = (e) => { e.stopPropagation(); $("#mbMenu").classList.toggle("hidden"); };
  document.addEventListener("click", (e) => { if (!$("#mbsel").contains(e.target)) $("#mbMenu").classList.add("hidden"); });
  S.cfg = await api("/api/config");
  await loadReport();
  setupAuto();
}

async function loadReport() {
  const q = S.selected.length ? "?mailboxes=" + encodeURIComponent(S.selected.join(",")) : "";
  S.report = await api("/api/report" + q);
  S.selected = S.selected.filter((m) => S.report.mailboxes.includes(m));
  render();
}

async function getReport() {
  const b = $("#refreshBtn"); b.disabled = true; b.textContent = "Pulling…";
  try {
    const res = await api("/api/refresh", { method: "POST" });
    const bad = Object.entries(res.sources).filter(([, v]) => !v.ok);
    await loadReport();
    toast(bad.length ? "Refreshed with errors: " + bad.map(([k, v]) => k + ": " + v.error).join("; ") : "Report updated");
  } catch (e) { toast("Refresh failed: " + e.message, 6000); }
  b.disabled = false; b.textContent = "Get Report";
}

function setupAuto() {
  clearInterval(S.timer);
  const m = Number(S.cfg.auto_refresh_minutes || 0);
  if (m > 0) S.timer = setInterval(getReport, m * 60000);
}

/* ---------- header ---------- */
function renderHeader() {
  const r = S.report;
  $("#sampleBadge").classList.toggle("hidden", !r.sample_mode);
  $("#lastRefresh").textContent = r.last_refresh ? "Updated " + fmtDT(r.last_refresh) : "Never refreshed";
  $("#mbBtn").textContent = "Mailboxes: " + (S.selected.length ? S.selected.length + " of " + r.mailboxes.length : "All (" + r.mailboxes.length + ")");
  const menu = $("#mbMenu");
  menu.innerHTML = (r.mailboxes.length ? r.mailboxes.map((m) => `<label><input type="checkbox" value="${esc(m)}" ${S.selected.includes(m) ? "checked" : ""}> ${esc(m)}</label>`).join("")
    : `<div class="muted small" style="padding:8px">No mailboxes yet. Connect Gmail or import a CSV in Settings.</div>`) +
    `<div class="foot"><button class="small" id="mbAll">All</button><button class="small primary" id="mbApply">Apply</button></div>`;
  $("#mbAll").onclick = () => applyMb([]);
  $("#mbApply").onclick = () => applyMb([...menu.querySelectorAll("input:checked")].map((i) => i.value));
  document.querySelectorAll("#tabs a").forEach((a) => a.classList.toggle("active", a.dataset.tab === S.tab));
}
function applyMb(list) { S.selected = list; localStorage.setItem("rizq_mb", JSON.stringify(list)); $("#mbMenu").classList.add("hidden"); loadReport(); }

function renderKpis() {
  const k = S.report.kpis, show = S.tab !== "settings";
  $("#kpis").classList.toggle("hidden", !show);
  if (!show) return;
  const tiles = [
    ["Replies waiting", k.replies_waiting, k.sla_breached ? "alert" : "accent", k.sla_breached ? `${k.sla_breached} past SLA` : ""],
    ["Follow-ups due today", k.followups_due_today, "", ""],
    ["Overdue follow-ups", k.followups_overdue, k.followups_overdue ? "alert" : "", ""],
    ["Sent today / target", `${k.sent_today} / ${k.daily_target}`, "accent", `${k.sent_7d} in last 7 days`],
    ["Creator reply rate", pct(k.creator_reply_rate), "", ""],
    ["Brand reply rate", pct(k.brand_reply_rate), "", ""],
    ["Open deals", k.open_deals, "", ""],
    ["Agency revenue unpaid", money(k.revenue_unpaid), "accent", money(k.revenue_paid) + " paid"],
  ];
  $("#kpis").innerHTML = tiles.map(([l, v, c, s]) => `<div class="kpi ${c}"><div class="l">${l}</div><div class="v">${esc(v)}</div>${s ? `<div class="small muted">${esc(s)}</div>` : ""}</div>`).join("");
}

function render() {
  if (!S.report) return;
  renderHeader(); renderKpis();
  const filt = S.selected.length && !["leaderboards", "pipeline", "settings"].includes(S.tab)
    ? `<div class="note">Filtered to ${S.selected.map(esc).join(", ")}. Leaderboards always show every mailbox.</div>` : "";
  const fn = { action: tabAction, insights: tabInsights, calendar: tabCalendar, leaderboards: tabLeaderboards, today: tabToday, pipeline: tabPipeline, settings: tabSettings }[S.tab] || tabAction;
  try { $("#main").innerHTML = filt + fn(S.report); }
  catch (e) { console.error(e); $("#main").innerHTML = `<div class="warn">This tab failed to render: ${esc(e.message)}</div>`; }
  if (S.tab === "settings") bindSettings();
}

/* ---------- tables ---------- */
function table(cols, rows, opts = {}) {
  if (!rows.length) return empty(opts.empty || "Nothing here.");
  const head = cols.map((c) => `<th class="${c.num ? "num" : ""}">${esc(c.h)}</th>`).join("");
  const body = rows.map((r) => `<tr>${cols.map((c) => `<td class="${c.num ? "num" : ""}">${c.f ? c.f(r) : esc(r[c.k] ?? "–")}</td>`).join("")}</tr>`).join("");
  return `<div style="overflow-x:auto"><table><thead><tr>${head}</tr></thead><tbody>${body}${opts.total || ""}</tbody></table></div>`;
}
const C = {
  name: { h: "Contact", f: (r) => `<b>${esc(r.name)}</b>${r.company && r.company !== r.name ? `<div class="small muted">${esc(r.company)}</div>` : ""}` },
  type: { h: "Type", f: (r) => pill(r.type) },
  stage: { h: "Stage", k: "stage" },
  email: { h: "Email", f: (r) => r.email ? esc(r.email) : `<span class="muted">no email</span>` },
  mailbox: { h: "Mailbox", f: (r) => esc(r.owner_mailbox || "–") },
  step: { h: "Next step", f: (r) => esc(r.next_step || "–") },
  due: { h: "Due", f: (r) => `${fmtDate(r.next_due)} ${r.due_status === "overdue" ? '<span class="pill red">overdue</span>' : r.due_status === "today" ? '<span class="pill o">today</span>' : ""}` },
  touches: { h: "Touches", num: true, f: (r) => `${r.touches}/${r.total_touches}` },
  last: { h: "Last contact", f: (r) => fmtDate(r.last_contact) },
  subj: { h: "Last subject", f: (r) => `<span class="small">${esc(r.last_subject || "–")}</span>` },
};

/* ---------- Action Items ---------- */
function tabAction(r) {
  const a = r.action_items, sla = r.cadence.reply_sla_hours;
  const waiting = table([C.name, C.type, C.stage, { h: "Waiting", f: (x) => `<span class="${x.sla_breached ? "flag" : ""}">${hrs(x.awaiting_hours)}${x.sla_breached ? " ⚑ past " + sla + "h SLA" : ""}</span>` }, { h: "Received", f: (x) => fmtDT(x.last_received) }, C.mailbox, C.subj], a.replies_waiting, { empty: "No replies waiting on us. 🎉" });
  const fu = table([C.name, C.type, C.stage, C.step, C.due, C.touches, C.mailbox, C.email], a.followups_due, { empty: "No follow-ups due today." });
  const fin = table([C.name, C.type, C.step, C.due, C.touches, C.mailbox, C.email], a.final_due, { empty: "No final emails due." });
  const done = table([C.name, C.type, C.touches, C.last, C.mailbox], a.sequence_done.slice(0, 100), { empty: "None." });
  const miss = table([C.name, C.type, { h: "CRM stage", k: "crm_stage" }, C.touches, C.email], a.missing_date.slice(0, 100), { empty: "None." });
  const up = table([C.name, C.type, C.step, C.due, C.touches, C.mailbox], a.upcoming.slice(0, 25), { empty: "Nothing scheduled." });
  return card("Replies waiting on us", a.replies_waiting.length, `Oldest first. Red flag = no reply from us within ${sla}h.`, waiting, a.replies_waiting.some((x) => x.sla_breached) ? "r" : "o") +
    `<div class="grid2">` + card("Follow-ups due or overdue", a.followups_due.length, `${r.cadence.followups} follow-up(s), ${r.cadence.gap_days} ${r.cadence.skip_weekends ? "business " : ""}days apart.`, fu, "o") +
    card("Final / goodbye emails due", a.final_due.length, "Last touch in the sequence. After this, mark Lost if no reply.", fin) + `</div>` +
    card("Coming up next", a.upcoming.length, "Next scheduled touches.", up) +
    `<div class="grid2">` + card("Sequence finished, no reply", a.sequence_done.length, "All touches sent. Consider moving to Lost.", done) +
    card("Contacted but no date on file", a.missing_date.length, "Stage says Contacted, but there is no email, log row or manual date to time the next follow-up. Log the last email in the Outreach Log.", miss) + `</div>`;
}

/* ---------- Insights ---------- */
function funnelHtml(steps) {
  const max = Math.max(1, steps[0].count);
  return `<div class="funnel">` + steps.map((s, i) => `<div class="row"><div class="lab">${esc(s.step)}</div><div class="bar" style="width:${Math.max(4, (s.count / max) * 75)}%">${s.count}</div><div class="pct">${i ? pct(steps[i - 1].count ? s.count / steps[i - 1].count : null) : ""}</div></div>`).join("") + `</div>`;
}
function benchHtml(rb) {
  const scale = Math.max(0.15, (rb.rate || 0) * 1.2, rb.benchmark.great * 1.3);
  const x = (v) => Math.min(100, (v / scale) * 100);
  return `<div class="big">${pct(rb.rate)}</div><div class="small muted">${rb.replied} replied of ${rb.contacted} contacted · ${rb.emails_sent} emails sent in selected mailboxes</div>
  <div class="bench"><div class="zone" style="left:${x(rb.benchmark.low)}%;width:${x(rb.benchmark.great) - x(rb.benchmark.low)}%"></div><div class="zone great" style="left:${x(rb.benchmark.great)}%;width:${100 - x(rb.benchmark.great)}%"></div>
  ${rb.rate != null ? `<div class="mark" style="left:${x(rb.rate)}%"></div>` : ""}
  <span class="tick" style="left:${x(rb.benchmark.low)}%">${pct(rb.benchmark.low)}</span><span class="tick" style="left:${x(rb.benchmark.high)}%">${pct(rb.benchmark.high)}</span><span class="tick" style="left:${x(rb.benchmark.great)}%">${pct(rb.benchmark.great)}</span></div>
  <div><span class="pill ${/Great/.test(rb.verdict) ? "green" : /Below/.test(rb.verdict) ? "red" : ""}">${esc(rb.verdict)}</span></div>`;
}
function tabInsights(r) {
  const i = r.insights, p = i.projection, d = i.daily;
  const maxv = Math.max(d.target, ...d.series.map((s) => s.sent), 1);
  const bars = `<div class="bars">${d.series.map((s) => `<div class="b ${s.date === r.today ? "today" : ""} ${s.weekend ? "we" : ""}"><span class="n">${s.sent || ""}</span><div class="fill" style="height:${(s.sent / maxv) * 100}%"></div>${s.target ? `<div class="t" style="bottom:${(s.target / maxv) * 100}%"></div>` : ""}</div>`).join("")}</div>
    <div class="blabels">${d.series.map((s) => `<span>${new Date(s.date + "T12:00").toLocaleDateString(undefined, { weekday: "narrow" })}<br>${s.date.slice(8)}</span>`).join("")}</div>`;
  const queue = table([{ h: "#", f: (x) => `<span class="muted">${x._n + 1}</span>` }, C.name, C.type, { h: "Send", f: (x) => esc(x.next_step) }, { h: "Why", f: (x) => esc(x.queue_reason) }, C.email, C.mailbox], i.queue.map((x, n) => ({ ...x, _n: n })), { empty: "Queue is empty: no prospects or due follow-ups." });
  return (i.spam_warning ? `<div class="warn">⚠ Possible deliverability problem: ${i.emails_sent_total} emails sent but only ${i.replied_contacts} replies. Check spam placement, domain warm-up and SPF/DKIM/DMARC before sending more.</div>` : "") +
    `<div class="grid2">` + card("Creator funnel", null, "Each step counts contacts who reached at least that stage. % = conversion from the step above.", funnelHtml(i.funnel.creator)) +
    card("Brand funnel", null, "Brand contacts (people at brands).", funnelHtml(i.funnel.brand)) + `</div>` +
    `<div class="grid2">` + card("Creator reply rate", null, "Benchmark: 3–5% is normal for creators, up to 10% with good follow-ups.", benchHtml(i.reply_rates.creator)) +
    card("Brand reply rate", null, "Brands reply less than creators. 1–3% is normal for cold brand email.", benchHtml(i.reply_rates.brand)) + `</div>` +
    `<div class="grid2">` + card("Daily send target vs actual", null, `Target ${d.target}/day (dashed line). Today: <b>${d.sent_today}</b> sent, ${d.remaining} to go.`, bars) +
    card("Weekly projection", null, `Based on the last 7 days of sending and the ${esc(p.rate_basis)} reply rate (${pct(p.reply_rate_used)}).`,
      `<table><tbody>
      <tr><td>Send pace (per business day)</td><td class="num"><b>${p.pace_per_day}</b></td></tr>
      <tr><td>Sent in last 7 days</td><td class="num">${p.sent_last_7d}</td></tr>
      <tr><td>Projected emails next week at this pace</td><td class="num"><b>${p.projected_sends_next_week}</b></td></tr>
      <tr><td>Projected new replies at this pace</td><td class="num"><b>${p.projected_new_replies}</b></td></tr>
      <tr><td>Follow-ups already scheduled next 7 days</td><td class="num">${p.scheduled_followups_next_7d}</td></tr>
      <tr><td>Overdue follow-ups to clear</td><td class="num">${p.overdue_followups}</td></tr>
      <tr><td>At target (${d.target}/day × 5 = ${p.target_week}/week)</td><td class="num">≈ ${p.target_week_replies} replies</td></tr>
      </tbody></table>`) + `</div>` +
    card("Batch send queue: who to email next", i.queue_total, `Due follow-ups first, then new prospects (gate passed and highest research score first). Showing ${i.queue.length}. ${i.prospects_without_email ? i.prospects_without_email + " prospects have no email yet." : ""}`, queue, "o");
}

/* ---------- Cadence calendar ---------- */
function tabCalendar(r) {
  const c = r.calendar;
  if (!c.rows.length) return empty("No touches in the last or next 14 days for the selected mailboxes.");
  const short = (l) => l === "Email 1" ? "E1" : l.startsWith("Final") ? "F" : l === "Reply" ? "R" : l === "Our reply" ? "Re" : l.replace(/Follow-up (\d+).*/, "$1");
  const head = `<tr><th class="name">Contact</th>${c.days.map((d) => `<th class="${d.weekend ? "we" : ""} ${d.today ? "td" : ""}">${new Date(d.date + "T12:00").toLocaleDateString(undefined, { weekday: "narrow" })}<br>${d.date.slice(5).replace("-", "/")}</th>`).join("")}</tr>`;
  const rows = c.rows.map((row) => `<tr><td class="name"><b>${esc(row.name)}</b> ${pill(row.type)}<div class="small muted">${esc(row.stage)} · ${row.touches}/${row.total} touches${row.next_due ? " · next " + fmtDate(row.next_due) : ""}</div></td>${c.days.map((d) => {
    const ev = row.events[d.date] || [];
    return `<td class="${d.weekend ? "we" : ""} ${d.today ? "td" : ""}">${ev.map((e) => `<span class="ev ${e.kind}" title="${esc(e.label)} (${e.kind})">${esc(short(e.label))}</span>`).join("")}</td>`;
  }).join("")}</tr>`).join("");
  return `<div class="legend"><span><span class="ev sent">E1</span> sent (step)</span><span><span class="ev received">R</span> reply received</span><span><span class="ev sent">Re</span> our reply</span><span><span class="ev planned">1</span> planned</span><span><span class="ev due">1</span> due today</span><span><span class="ev overdue">1</span> overdue</span><span>F = final email · gray = weekend · orange column = today</span></div>
  <div class="cal"><table><thead>${head}</thead><tbody>${rows}</tbody></table></div>${c.total_rows > c.rows.length ? `<p class="small muted">Showing ${c.rows.length} of ${c.total_rows}.</p>` : ""}`;
}

/* ---------- Leaderboards ---------- */
function tabLeaderboards(r) {
  const lb = r.leaderboards, t = lb.totals;
  const cards = `<div class="lbcards">${[["Sent (all time)", lb.cards.sent, `${lb.cards.sent_7d} in last 7 days`], ["Sent last 7 days", lb.cards.sent_7d, ""], ["Need reply", lb.cards.need_reply, `${t.sla_breached} past SLA`], ["Follow-ups due", lb.cards.followups_due, "today or overdue"]].map(([l, v, s]) => `<div class="kpi accent"><div class="l">${l}</div><div class="v">${v}</div><div class="small muted">${s}</div></div>`).join("")}</div>`;
  const cols = [
    { h: "Rank", f: (x) => x.rank ? `<span class="rank ${x.rank === 1 ? "r1" : ""}">${x.rank}</span>` : "" },
    { h: "Mailbox", f: (x) => `<b>${esc(x.mailbox)}</b>` },
    { h: "Sent today", k: "sent_today", num: true }, { h: "Sent 7d", k: "sent_7d", num: true }, { h: "Sent total", k: "sent_total", num: true },
    { h: "Received", k: "received_total", num: true }, { h: "Contacts emailed", k: "contacts_emailed", num: true },
    { h: "Replied", k: "replied_contacts", num: true }, { h: "Reply rate", num: true, f: (x) => pct(x.reply_rate) },
    { h: "Need reply", num: true, f: (x) => x.need_reply ? `<b>${x.need_reply}</b>` : "0" }, { h: "Past SLA", num: true, f: (x) => x.sla_breached ? `<span class="flag">${x.sla_breached}</span>` : "0" },
    { h: "Follow-ups due", k: "followups_due", num: true },
  ];
  const total = `<tr class="total"><td></td><td>Team total</td>${["sent_today", "sent_7d", "sent_total", "received_total", "contacts_emailed", "replied_contacts"].map((k) => `<td class="num">${t[k]}</td>`).join("")}<td class="num">${pct(t.reply_rate)}</td>${["need_reply", "sla_breached", "followups_due"].map((k) => `<td class="num">${t[k]}</td>`).join("")}</tr>`;
  return `<div class="note">Leaderboards always include <b>every connected mailbox</b>, whatever the selector says. Need reply and follow-ups are credited to the mailbox that sent or received the contact's latest email.</div>` + cards +
    card("Mailbox ranking", lb.rows.filter((x) => x.rank).length, "Ranked by emails sent in the last 7 days, then all-time sends, then reply rate.", table(cols, lb.rows, { total, empty: "No mailboxes yet. Connect Gmail or import a CSV in Settings." }));
}

/* ---------- Today's log ---------- */
function tabToday(r) {
  const rows = r.todays_log, sent = rows.filter((x) => x.direction === "sent").length;
  return card(`Today's log · ${fmtDate(r.today)}`, rows.length, `${sent} sent · ${rows.length - sent} received`, table([
    { h: "Time", f: (x) => esc(x.time || "logged") }, { h: "", f: (x) => x.direction === "sent" ? '<span class="pill creator">SENT</span>' : '<span class="pill green">RECEIVED</span>' },
    { h: "Contact", f: (x) => `<b>${esc(x.contact)}</b>` }, { h: "Type", f: (x) => pill(x.type) }, { h: "Stage", k: "stage" },
    { h: "Mailbox", k: "mailbox" }, { h: "Subject", k: "subject" }, { h: "Source", k: "source" }], rows, { empty: "Nothing sent or received today yet." }));
}

/* ---------- Pipeline & deals ---------- */
function stageCols(groups, fmt) {
  const order = ["Prospect", "Contacted", "In conversation", "Negotiating", "Deal", "Lost"];
  return `<div class="stagecols">${order.map((s) => { const it = groups[s] || []; return `<div class="stagecol"><h4><span>${s}</span><span>${it.length}</span></h4>${it.slice(0, 8).map((x) => `<div class="it">${fmt(x)}</div>`).join("")}${it.length > 8 ? `<div class="more">+${it.length - 8} more</div>` : ""}</div>`; }).join("")}</div>`;
}
function tabPipeline(r) {
  const p = r.pipeline;
  const money4 = `<div class="grid3" style="grid-template-columns:repeat(4,1fr)">${[["Open deal value (brand total)", money(p.open_deal_value)], ["Total deal value (excl. Lost)", money(p.total_deal_value)], ["Agency revenue paid", money(p.revenue_paid)], ["Deadlines in next 14 days", p.upcoming_deadlines.filter((d) => d.days_left >= 0 && d.days_left <= 14).length]].map(([l, v]) => `<div class="kpi accent"><div class="l">${l}</div><div class="v">${v}</div></div>`).join("")}</div><br>`;
  const deals = table([{ h: "Brand", f: (d) => `<b>${esc(d.brand)}</b>` }, { h: "Creators", k: "creators" }, { h: "Stage", k: "stage" },
    { h: "Creator price", num: true, f: (d) => money(d.creator_price) }, { h: `Agency cut (${Math.round(p.agency_cut * 100)}%)`, num: true, f: (d) => money(d.cut) }, { h: "Brand total", num: true, f: (d) => money(d.brand_total) },
    { h: "Deadline", f: (d) => d.deadline ? `${fmtDate(d.deadline)} ${d.open && d.days_left < 0 ? '<span class="pill red">overdue</span>' : d.open && d.days_left <= 7 ? `<span class="pill o">${d.days_left}d</span>` : ""}` : "–" },
    { h: "Delivered", k: "delivered" }, { h: "Payment", f: (d) => d.paid ? '<span class="pill green">Paid</span>' : esc(d.payment || "Unpaid") }], p.deals, { empty: "No deals yet. They appear here when rows are added to the Deals tab." });
  const dl = table([{ h: "Brand", k: "brand" }, { h: "Creators", k: "creators" }, { h: "Deadline", f: (d) => fmtDate(d.deadline) }, { h: "Days left", num: true, f: (d) => d.days_left < 0 ? `<span class="flag">${d.days_left}</span>` : d.days_left }, { h: "Stage", k: "stage" }], p.upcoming_deadlines, { empty: "No open deal deadlines." });
  const subs = Object.entries(p.creators_by_sub);
  return money4 + card("Creator roster by stage", Object.values(p.creators_by_stage).reduce((a, b) => a + b, 0), "", stageCols(p.creator_roster, (x) => `<b>${esc(x.name)}</b><div class="muted">${esc(x.sub || "")}</div>`)) +
    card("Brand pipeline by stage", Object.values(p.brands_by_stage).reduce((a, b) => a + b, 0), "One card per brand, at its most advanced stage.", stageCols(p.brand_pipeline, (x) => `<b>${esc(x.name)}</b><div class="muted">${esc(x.category || "")}${x.contacts ? " · " + x.contacts + " contact(s)" : ""}</div>`)) +
    `<div class="grid2">` + card("Upcoming deal deadlines", p.upcoming_deadlines.length, "", dl) + card("Creators by sub-niche", subs.length, "", table([{ h: "Sub-niche", k: 0 }, { h: "Creators", k: 1, num: true }], subs)) + `</div>` +
    card("Deals", p.deals.length, `Total value (excl. Lost): ${money(p.total_deal_value)}`, deals);
}

/* ---------- Settings ---------- */
function tabSettings() {
  return `<div id="settings"><div class="empty">Loading settings…</div></div>`;
}
async function bindSettings() {
  const [st, cfg] = await Promise.all([api("/api/status"), api("/api/config")]);
  S.status = st; S.cfg = cfg;
  const s = st.sources, c = cfg.cadence, src = cfg.sources;
  const conn = (key, extra = "") => { const x = s[key]; return `<div class="conn"><span class="dot ${esc(x.state)}"></span><div class="body"><div class="t">${esc(x.name)} <span class="pill">${esc(x.state.replace("_", " "))}</span></div><div class="d">${esc(x.detail)}${x.last_pull ? ` · last pull ${x.last_pull.ok ? "OK" : "failed: " + esc(x.last_pull.error)}` : ""}</div>${extra}</div></div>`; };
  const gm = s.gmail.mailboxes || [];
  const gmailExtra = `<div class="row-actions">${gm.map((m) => `<span class="pill">${esc(m)} <a class="link" href="#" data-rm="${esc(m)}">remove</a></span>`).join(" ")}</div>
    <div class="row-actions"><button class="primary small" id="gmAdd">+ Add mailbox</button><label class="small">Upload credentials.json <input type="file" id="upCreds" accept=".json"></label></div><div id="gmAuth" class="small"></div>`;
  const cuLists = (src.clickup.lists || []).map((l) => `${l.id}:${l.type}`).join(", ");
  const cu = s.clickup || {};
  const cuUsed = (cu.lists || []).map((l) => `${esc(l.folder ? l.folder + "/" : "")}${esc(l.name || l.id)} (${esc(l.type)}${l.task_count != null ? ", " + l.task_count : ""})`).join(", ");
  const cuOther = (cu.other_lists || []).map((l) => `${esc(l.space ? l.space + "/" : "")}${esc(l.name || l.id)}`).join("; ");
  const cuExtra = `<div class="form" style="margin-top:8px">
        <label>ClickUp API token (saved only in this app's .env on this computer; never shown again)</label>
        <input type="password" id="cuToken" autocomplete="off" placeholder="${cu.token_set ? "Token saved — paste a new one to replace it" : "pk_…"}">
      </div>
      <div class="row-actions"><button class="primary small" id="cuSave">Save token</button><button class="small" id="cuTest">Test ClickUp token</button><span id="cuRes" class="small"></span></div>
      ${cuUsed ? `<div class="small">Using: ${cuUsed}</div>` : ""}
      ${cuOther ? `<div class="small muted">Also found, not used (the app prefers the Rizq Creation folder): ${cuOther}</div>` : ""}`;
  $("#settings").innerHTML = (st.sample_mode ? `<div class="warn">Sample mode is ON. The dashboard shows fake test data from sample/. Turn it off below to see the real CRM.</div>` : "") +
    `<div class="grid2"><div>` +
    card("Connections", null, "Each data source is a separate adapter. Press Get Report after changing anything.",
      conn("crm_xlsx", `<div class="row-actions"><label class="small">Upload a new CRM workbook (.xlsx) <input type="file" id="upCrm" accept=".xlsx"></label></div>`) +
      conn("gmail", gmailExtra) + conn("clickup", cuExtra) +
      conn("gsheet") + conn("csv_import", `<div class="row-actions"><label class="small">Upload mail CSV <input type="file" id="upCsv" accept=".csv"></label></div>`)) +
    card("JSON API", null, "For scheduled refresh routines and other tools.", `<p class="small"><code>GET /api/report</code> full metrics (<code>?mailboxes=a@x.com,b@y.com</code> to filter) · <code>GET /api/summary</code> KPIs only · <code>POST /api/refresh</code> pull all sources · <code>GET /api/status</code> connections · <a class="link" href="/api/docs" target="_blank">API docs</a></p>`) +
    `</div><div>` +
    card("Follow-up cadence", null, "Saved to config.json. Drives follow-up due dates, the calendar and SLA flags.",
      `<div class="form">
        <label>Follow-ups after first email</label><input type="number" id="cFu" min="0" max="10" value="${c.followups}">
        <label>Gap between touches (days)</label><input type="number" id="cGap" min="1" max="30" value="${c.gap_days}">
        <label>Skip weekends</label><input type="checkbox" id="cWe" ${c.skip_weekends ? "checked" : ""}>
        <label>Reply SLA (hours)</label><input type="number" id="cSla" min="1" max="240" value="${c.reply_sla_hours}">
      </div><div class="row-actions"><button class="primary" id="saveCad">Save cadence</button><button id="preRizq">Rizq brief preset (1 follow-up, 3 days)</button><button id="preSpark">Sparkstate preset (4 follow-ups, 2 business days, 24h)</button></div>`) +
    card("General", null, "",
      `<div class="form">
        <label>Daily send target</label><input type="number" id="gTarget" min="1" value="${cfg.daily_send_target}">
        <label>Auto-refresh (minutes, 0 = off)</label><input type="number" id="gAuto" min="0" value="${cfg.auto_refresh_minutes}">
        <label>Timezone</label><input type="text" id="gTz" value="${esc(cfg.timezone)}">
        <label>CRM workbook path</label><input type="text" id="gCrm" value="${esc(src.crm_xlsx.path)}">
        <label>Gmail lookback (days)</label><input type="number" id="gLook" min="7" value="${src.gmail.lookback_days}">
        <label>CSV import enabled</label><input type="checkbox" id="gCsv" ${src.csv_import.enabled ? "checked" : ""}>
        <label>ClickUp enabled</label><input type="checkbox" id="cuOn" ${src.clickup.enabled ? "checked" : ""}>
        <label>Auto-discover ClickUp lists</label><input type="checkbox" id="cuAuto" ${src.clickup.auto_discover !== false ? "checked" : ""}>
        <label>ClickUp lists (optional override: id:creator / id:brand / id:deal, comma-separated)</label><input type="text" id="cuLists" value="${esc(cuLists)}" placeholder="Leave blank to auto-discover">
        <label>Google Sheet CRM enabled</label><input type="checkbox" id="gsOn" ${src.gsheet.enabled ? "checked" : ""}>
        <label>Google Sheet mode</label><select id="gsMode"><option value="export_url" ${src.gsheet.mode === "export_url" ? "selected" : ""}>Export / publish URL</option><option value="service_account" ${src.gsheet.mode === "service_account" ? "selected" : ""}>Service account JSON</option></select>
        <label>Sheet export URL</label><input type="text" id="gsUrl" value="${esc(src.gsheet.export_url)}" placeholder="https://docs.google.com/spreadsheets/d/ID/export?format=xlsx">
        <label>Sheet ID (service account)</label><input type="text" id="gsId" value="${esc(src.gsheet.sheet_id)}">
        <label>Service account JSON path</label><input type="text" id="gsSa" value="${esc(src.gsheet.service_account_json)}">
        <label>Sample data mode</label><input type="checkbox" id="gSample" ${cfg.sample_mode ? "checked" : ""}>
      </div><div class="row-actions"><button class="primary" id="saveGen">Save settings</button></div>`) +
    `</div></div>`;

  const num = (id) => Number($(id).value);
  const saveCfg = async (patch, msg) => { S.cfg = await api("/api/config", { method: "POST", body: JSON.stringify(patch) }); setupAuto(); toast(msg || "Saved"); };
  $("#saveCad").onclick = async () => { await saveCfg({ cadence: { followups: num("#cFu"), gap_days: num("#cGap"), skip_weekends: $("#cWe").checked, reply_sla_hours: num("#cSla") } }, "Cadence saved"); await loadReport(); };
  $("#preRizq").onclick = async () => { await api("/api/cadence/preset/rizq", { method: "POST" }); toast("Rizq brief cadence applied"); await loadReport(); };
  $("#preSpark").onclick = async () => { await api("/api/cadence/preset/sparkstate", { method: "POST" }); toast("Sparkstate cadence applied"); await loadReport(); };
  $("#saveGen").onclick = async () => {
    const lists = $("#cuLists").value.split(",").map((x) => x.trim()).filter(Boolean).map((x) => { const [id, type] = x.split(":"); return { id: id.trim(), type: (type || "creator").trim() }; });
    const sampleChanged = $("#gSample").checked !== !!S.cfg.sample_mode;
    await saveCfg({ daily_send_target: num("#gTarget"), auto_refresh_minutes: num("#gAuto"), timezone: $("#gTz").value.trim(), sample_mode: $("#gSample").checked,
      sources: { crm_xlsx: { path: $("#gCrm").value.trim(), enabled: true }, gmail: { lookback_days: num("#gLook") }, csv_import: { enabled: $("#gCsv").checked },
        clickup: { enabled: $("#cuOn").checked, auto_discover: $("#cuAuto").checked, lists }, gsheet: { enabled: $("#gsOn").checked, mode: $("#gsMode").value, export_url: $("#gsUrl").value.trim(), sheet_id: $("#gsId").value.trim(), service_account_json: $("#gsSa").value.trim() } } });
    if (sampleChanged) await getReport(); else await loadReport();
  };
  document.querySelectorAll("[data-rm]").forEach((a) => a.onclick = async (e) => { e.preventDefault(); if (!confirm("Disconnect " + a.dataset.rm + "? (Removes its local token and cache only.)")) return; await api("/api/gmail/remove", { method: "POST", body: JSON.stringify({ email: a.dataset.rm }) }); render(); });
  $("#gmAdd").onclick = async () => {
    try {
      const r = await api("/api/gmail/add", { method: "POST" });
      $("#gmAuth").innerHTML = `A Google sign-in tab should open. If not, <a class="link" target="_blank" href="${esc(r.url)}">open it here</a>. Waiting…`;
      const poll = setInterval(async () => {
        const a = await api("/api/gmail/auth-status");
        if (a.state === "done") { clearInterval(poll); toast("Connected " + a.email); await getReport(); render(); }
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
    const r = await fetch("/api/upload/" + kind, { method: "POST", body: fd }); const j = await r.json(); toast(r.ok ? "Saved " + j.saved : "Upload failed: " + j.detail); if (r.ok) render(); }; };
  up("#upCrm", "crm"); up("#upCsv", "csv"); up("#upCreds", "credentials");
}

boot().catch((e) => { $("#main").innerHTML = `<div class="warn">Could not load the dashboard: ${esc(e.message)}</div>`; });
