/* Rizq Creation · Command Center Frontend */
(() => {
  const state = {
    report: null,
    status: null,
    tab: "overview",
    calMode: "week0",
    creatorFilters: { q: "", vertical: "", subNiche: "", tier: "", country: "", tracked: "", sort: "avg_views" },
    brandFilters: { q: "", group: "", signal: "", readiness: "", priority: "", sort: "rank" },
    drawer: null,
    busyTrack: {},
    quotes: {},
  };

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  function esc(v) {
    if (v === null || v === undefined || v === "") return "";
    return String(v)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function valOrDash(v) {
    return (v === null || v === undefined || v === "") ? "–" : esc(v);
  }

  function fmtNum(n) {
    if (n === null || n === undefined || Number.isNaN(Number(n))) return "–";
    const x = Number(n);
    if (x >= 1_000_000) return (x / 1_000_000).toFixed(1).replace(/\.0$/, "") + "M";
    if (x >= 1_000) return (x / 1_000).toFixed(1).replace(/\.0$/, "") + "K";
    return x.toLocaleString();
  }

  function fmtPct(r, digits = 1) {
    if (r === null || r === undefined || Number.isNaN(Number(r))) return "–";
    return Number(r).toFixed(digits) + "%";
  }


  function fmtUsd(n) {
    if (n === null || n === undefined || n === "" || Number.isNaN(Number(n))) return "–";
    return "$" + Math.round(Number(n)).toLocaleString();
  }

  function parseAvgViewsNum(raw) {
    if (raw === null || raw === undefined || raw === "") return null;
    if (typeof raw === "number") return raw;
    const s = String(raw).trim().toUpperCase().replace(/,/g, "");
    const m = s.match(/^([0-9.]+)\s*([KM])?$/);
    if (!m) return null;
    let v = parseFloat(m[1]);
    if (m[2] === "K") v *= 1000;
    if (m[2] === "M") v *= 1000000;
    return Math.round(v);
  }

  function engagementTier(pct) {
    if (pct === null || pct === undefined || Number.isNaN(Number(pct))) {
      return { label: "No data", cls: "" };
    }
    const p = Number(pct);
    if (p >= 5.0) return { label: "Elite", cls: "pill-green" };
    if (p >= 3.5) return { label: "Strong", cls: "pill-green" };
    if (p >= 2.0) return { label: "Solid", cls: "pill-blue" };
    return { label: "Below Avg", cls: "pill-amber" };
  }

  function resolveBenchmarkPricing(c, p) {
    const hasSheet = Boolean(p && (p.creator_price_est || p.brand_quote_est || p.avg_views_course));
    if (hasSheet) {
      return {
        avg_views: p.avg_views_course || c.avg_views || "–",
        creator_est: p.creator_price_est || "–",
        brand_est: p.brand_quote_est || "–",
        notes: p.notes || "",
        autoFallback: false,
      };
    }
    // Live $0 fallback when sheet AW-AZ is blank (25 newest creators): $10-$20 CPM creator, $20-$30 CPM brand
    const baseViews = parseAvgViewsNum(c.engaged_avg_views) || parseAvgViewsNum(c.avg_views);
    if (baseViews && baseViews > 0) {
      const round50 = (x) => Math.max(150, Math.round(x / 50) * 50);
      const cLo = round50((baseViews / 1000) * 10);
      const cHi = round50((baseViews / 1000) * 20);
      const bLo = round50((baseViews / 1000) * 20);
      const bHi = round50((baseViews / 1000) * 30);
      return {
        avg_views: baseViews.toLocaleString(),
        creator_est: `${fmtUsd(cLo)}–${fmtUsd(cHi)}`,
        brand_est: `${fmtUsd(bLo)}–${fmtUsd(bHi)}`,
        notes: "Auto-calculated on the fly from channel Avg Views ($10–$20 CPM creator range / $20–$30 CPM brand pitch) because Creator Tracker columns AW–AZ are blank for this row. Read-only — never written to Google Sheets.",
        autoFallback: true,
      };
    }
    return { avg_views: "–", creator_est: "–", brand_est: "–", notes: "", autoFallback: false };
  }

  function svgInteractiveRssChart(series, benchmarkViews, avgRecentViews) {
    if (!series || series.length < 2) return "";
    const W = 440, H = 132, padL = 8, padR = 8, padT = 16, padB = 22;
    const vals = series.map(v => Number(v.views || 0));
    const refVal = benchmarkViews || avgRecentViews || 0;
    const maxV = Math.max(...vals, refVal, 1);
    const minV = Math.min(...vals, refVal > 0 ? refVal : Infinity, 0);
    const span = Math.max(maxV - minV, 1);
    const stepX = (W - padL - padR) / Math.max(vals.length - 1, 1);
    const yOf = (val) => padT + (1 - (val - minV) / span) * (H - padT - padB);

    const pts = series.map((v, i) => ({
      x: +(padL + i * stepX).toFixed(1),
      y: +yOf(Number(v.views || 0)).toFixed(1),
      v,
    }));

    const linePts = pts.map(p => `${p.x},${p.y}`).join(" ");
    const areaPts = `${pts[0].x},${H - padB} ${linePts} ${pts[pts.length - 1].x},${H - padB}`;
    const refY = refVal > 0 ? +yOf(refVal).toFixed(1) : null;
    const refLabel = benchmarkViews ? `Benchmark ${fmtNum(benchmarkViews)}` : `RSS Avg ${fmtNum(avgRecentViews)}`;
    const baseForPct = refVal > 0 ? refVal : (avgRecentViews || 1);

    const firstDate = (series[0].published || "").slice(5, 10);
    const lastDate = (series[series.length - 1].published || "").slice(5, 10);

    return `
      <div class="rss-chart-wrap" id="rss-chart-wrap">
        <svg viewBox="0 0 ${W} ${H}" class="rss-chart-svg" role="img" aria-label="Recent upload views trend">
          <defs>
            <linearGradient id="rssGrad" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stop-color="#f16b20" stop-opacity="0.32" />
              <stop offset="100%" stop-color="#f16b20" stop-opacity="0.02" />
            </linearGradient>
          </defs>
          ${refY !== null ? `
            <line x1="${padL}" y1="${refY}" x2="${W - padR}" y2="${refY}" stroke="rgba(255,255,255,0.28)" stroke-dasharray="4 4" stroke-width="1" />
            <text x="${W - padR}" y="${Math.max(11, refY - 4)}" text-anchor="end" fill="#9ca3af" font-size="9.5" font-weight="600">${esc(refLabel)}</text>
          ` : ""}
          <polygon points="${areaPts}" fill="url(#rssGrad)" />
          <polyline fill="none" stroke="#f16b20" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" points="${linePts}" />
          ${pts.map((p, idx) => {
            const diffPct = Math.round(((Number(p.v.views || 0) - baseForPct) / baseForPct) * 100);
            const dotColor = Number(p.v.views || 0) >= baseForPct ? "#22c55e" : "#f16b20";
            return `
              <g class="rss-point-group"
                 data-rss-idx="${idx}"
                 data-title="${esc(p.v.title || "Upload")}"
                 data-date="${esc(p.v.published || "")}"
                 data-views="${esc(fmtNum(p.v.views))}"
                 data-views-exact="${esc(Number(p.v.views || 0).toLocaleString())}"
                 data-likes="${p.v.likes !== null && p.v.likes !== undefined ? esc(Number(p.v.likes).toLocaleString()) : ""}"
                 data-pct="${diffPct >= 0 ? "+" + diffPct : diffPct}%">
                <rect x="${Math.max(0, p.x - stepX / 2)}" y="0" width="${Math.max(18, stepX)}" height="${H - padB}" fill="transparent" style="cursor:pointer" />
                <circle cx="${p.x}" cy="${p.y}" r="3.6" fill="${dotColor}" stroke="#0b0f17" stroke-width="1.5" class="rss-dot" />
              </g>
            `;
          }).join("")}
          <text x="${padL}" y="${H - 5}" fill="#6b7280" font-size="9.5">${esc(firstDate || "Oldest")}</text>
          <text x="${W / 2}" y="${H - 5}" text-anchor="middle" fill="#6b7280" font-size="9.5">Hover any upload for details (${series.length} videos)</text>
          <text x="${W - padR}" y="${H - 5}" text-anchor="end" fill="#6b7280" font-size="9.5">${esc(lastDate || "Newest")}</text>
        </svg>
        <div class="rss-tooltip hidden" id="rss-tooltip"></div>
      </div>
    `;
  }

  function fmtRate(r) {
    if (r === null || r === undefined) return "–";
    return (Number(r) * 100).toFixed(1) + "%";
  }

  function toast(msg) {
    const el = $("#toast");
    el.textContent = msg;
    el.classList.remove("hidden");
    clearTimeout(toast._t);
    toast._t = setTimeout(() => el.classList.add("hidden"), 3200);
  }

  function svgRing(pct, color = "#f16b20", size = 62, centerLabel = null) {
    const safe = Math.max(0, Math.min(100, Number(pct) || 0));
    const r = 24;
    const c = 2 * Math.PI * r;
    const offset = c * (1 - safe / 100);
    return `
      <svg class="ring-svg" viewBox="0 0 60 60" width="${size}" height="${size}" aria-hidden="true">
        <circle cx="30" cy="30" r="${r}" fill="none" stroke="rgba(255,255,255,0.08)" stroke-width="6" />
        <circle cx="30" cy="30" r="${r}" fill="none" stroke="${color}" stroke-width="6"
          stroke-linecap="round" stroke-dasharray="${c.toFixed(1)}" stroke-dashoffset="${offset.toFixed(1)}"
          transform="rotate(-90 30 30)" />
        <text x="30" y="34" text-anchor="middle" fill="#f3f6fc" font-size="11" font-weight="800">${centerLabel !== null ? esc(centerLabel) : Math.round(safe) + "%"}</text>
      </svg>`;
  }

  function svgSparkline(values, color = "#f16b20", height = 74, width = 340) {
    const pts = (values || []).map(Number).filter(n => !Number.isNaN(n));
    if (pts.length < 2) {
      return `<div class="empty-box" style="padding:16px">Not enough data points yet for a trend line.</div>`;
    }
    const min = Math.min(...pts);
    const max = Math.max(...pts);
    const span = max - min || 1;
    const padX = 8, padY = 10;
    const innerW = width - padX * 2;
    const innerH = height - padY * 2;
    const coords = pts.map((v, i) => {
      const x = padX + (i / (pts.length - 1)) * innerW;
      const y = padY + innerH - ((v - min) / span) * innerH;
      return [x, y];
    });
    const lineD = coords.map((p, i) => `${i === 0 ? "M" : "L"}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(" ");
    const areaD = `${lineD} L${coords[coords.length - 1][0].toFixed(1)},${(height - padY).toFixed(1)} L${coords[0][0].toFixed(1)},${(height - padY).toFixed(1)} Z`;
    const gradId = "g" + Math.random().toString(36).slice(2, 8);
    const dots = coords.map(p => `<circle cx="${p[0].toFixed(1)}" cy="${p[1].toFixed(1)}" r="2.6" fill="${color}" />`).join("");
    return `
      <svg viewBox="0 0 ${width} ${height}" width="100%" height="${height}" preserveAspectRatio="none">
        <defs>
          <linearGradient id="${gradId}" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="${color}" stop-opacity="0.32" />
            <stop offset="100%" stop-color="${color}" stop-opacity="0.01" />
          </linearGradient>
        </defs>
        <path d="${areaD}" fill="url(#${gradId})" />
        <path d="${lineD}" fill="none" stroke="${color}" stroke-width="2.4" stroke-linejoin="round" stroke-linecap="round" />
        ${dots}
      </svg>`;
  }

  function signalPill(sig) {
    if (!sig) return `<span class="pill">–</span>`;
    const s = sig.toLowerCase();
    if (s === "strong") return `<span class="pill pill-green">● Strong</span>`;
    if (s === "medium") return `<span class="pill pill-amber">● Medium</span>`;
    if (s === "weak") return `<span class="pill">● Weak</span>`;
    return `<span class="pill">${esc(sig)}</span>`;
  }

  function readinessPill(r) {
    if (!r) return `<span class="pill">–</span>`;
    if (r === "Verified P1") return `<span class="pill pill-green">✓ Verified P1</span>`;
    if (r === "Verified P2/P3") return `<span class="pill pill-sky">✓ Verified P2/P3</span>`;
    if (r === "Unverified rep") return `<span class="pill pill-amber">Unverified rep</span>`;
    return `<span class="pill">No rep</span>`;
  }

  function priorityPill(p) {
    if (!p || p === "Untagged") return `<span class="pill">–</span>`;
    if (p === "P1") return `<span class="pill pill-orange">P1</span>`;
    if (p === "P2") return `<span class="pill pill-sky">P2</span>`;
    if (p === "P3") return `<span class="pill pill-purple">P3</span>`;
    if (p === "Avoid") return `<span class="pill pill-red">Avoid</span>`;
    return `<span class="pill">${esc(p)}</span>`;
  }

  function truthPill(t) {
    if (!t) return `<span class="pill">Untagged</span>`;
    const low = t.toLowerCase();
    if (low.includes("conflict") || low.includes("stale") || low.includes("left")) {
      return `<span class="pill pill-red">${esc(t)}</span>`;
    }
    if (low.includes("cross") || low.includes("verified") || low.includes("confirm")) {
      return `<span class="pill pill-green">${esc(t)}</span>`;
    }
    return `<span class="pill pill-amber">${esc(t)}</span>`;
  }

  async function loadAll() {
    const [repRes, stRes, qRes] = await Promise.all([
      fetch("/api/report"),
      fetch("/api/status"),
      fetch("/api/creators/quotes").catch(() => null),
    ]);
    state.report = await repRes.json();
    state.status = await stRes.json();
    if (qRes && qRes.ok) {
      const qData = await qRes.json();
      state.quotes = qData.quotes || {};
    }
    updateHeader();
    renderTab();
    if (state.drawer) renderDrawer();
  }

  function updateHeader() {
    const r = state.report;
    if (!r) return;
    const creators = r.creators_catalog || [];
    const brands = r.brands_catalog || [];
    const calTot = (r.weekly_calendar && r.weekly_calendar.totals) || {};
    $("#tab-count-creators").textContent = creators.length;
    $("#tab-count-brands").textContent = brands.length;
    const dueCnt = (calTot.due_today || 0) + (calTot.overdue || 0);
    $("#tab-count-calendar").textContent = dueCnt;

    const sh = r.sheets || {};
    const asOf = sh.as_of ? sh.as_of.replace("T", " ").slice(0, 16) : (r.today || "–");
    const snap = sh.snapshot;
    $("#freshness-pill").innerHTML = snap
      ? `<span class="dot-snap"></span> Sheet Snapshot · ${esc(asOf)}`
      : `<span class="dot-ok"></span> Live Sheets · ${esc(asOf)}`;
  }

  function renderOverview() {
    const r = state.report;
    const creators = r.creators_catalog || [];
    const brands = r.brands_catalog || [];
    const rings = r.overview_rings || {};
    const xlinks = r.cross_link_stats || {};
    const verticals = r.vertical_breakdown || [];
    const kpis = r.kpis || {};
    const action = r.action_items || {};
    const followupsDue = action.followups_due || [];
    const repliesWaiting = action.replies_waiting || [];
    const inboxToday = r.inbox_today || [];
    const hyg = r.hygiene || {};
    const brandGroups = (r.brand_book && r.brand_book.brands_by_group) || {};

    const openDeals = (r.pipeline && r.pipeline.open_deals) || 0;
    const overdueCount = followupsDue.filter(x => x.due_status === "overdue").length;
    const todayDueCount = followupsDue.filter(x => x.due_status === "today").length;

    const topViews = creators
      .filter(c => c.avg_views_num)
      .sort((a, b) => (a.avg_views_num || 0) - (b.avg_views_num || 0))
      .slice(-16);

    const maxVC = Math.max(1, ...verticals.map(v => v.creators));
    const maxVB = Math.max(1, ...verticals.map(v => v.brands));
    const groupEntries = Object.entries(brandGroups).slice(0, 8);
    const maxBG = Math.max(1, ...groupEntries.map(x => x[1]));

    return `
      <div class="section-gap">
        <section class="hero-card">
          <div>
            <div class="hero-eyebrow">Rizq Creation · Daily Operations · ${esc(r.today || "Today")}</div>
            <h1 class="hero-title">Command Center Overview</h1>
            <p class="hero-desc">
              Tracking <strong>${creators.length}</strong> creators and <strong>${brands.length}</strong> sponsor brands across Skilled Trades, DIY &amp; Automotive, with <strong>${rings.verified_brands || 0}</strong> brands rep-ready and <strong>${xlinks.total_matched_links || 0}</strong> live Creator ↔ Brand cross-links.
            </p>
          </div>
          <div class="hero-pills">
            <div class="hero-stat-pill">
              <div class="val" style="color:var(--orange-bright)">${openDeals}</div>
              <div class="lbl">Active Deals</div>
            </div>
            <div class="hero-stat-pill">
              <div class="val" style="color:var(--amber)">${todayDueCount}</div>
              <div class="lbl">Follow-Ups Today</div>
            </div>
            <div class="hero-stat-pill">
              <div class="val" style="color:${overdueCount ? "var(--red)" : "var(--green)"}">${overdueCount}</div>
              <div class="lbl">Overdue</div>
            </div>
            <div class="hero-stat-pill">
              <div class="val" style="color:var(--sky)">${rings.tracked_creators || 0}</div>
              <div class="lbl">RSS Tracked ($0)</div>
            </div>
          </div>
        </section>

        <section class="grid-6">
          <div class="kpi-card">
            <div class="kpi-label">Roster Creators</div>
            <div class="kpi-value">${creators.length}</div>
            <div class="kpi-meta">${creators.filter(c => c.pricing && c.pricing.has_estimate).length} w/ est. pricing</div>
          </div>
          <div class="kpi-card">
            <div class="kpi-label">Brand Pipeline</div>
            <div class="kpi-value">${brands.length}</div>
            <div class="kpi-meta">${(r.brand_book && r.brand_book.totals && r.brand_book.totals.contacts) || 0} contacts mapped</div>
          </div>
          <div class="kpi-card">
            <div class="kpi-label">Verified Reps</div>
            <div class="kpi-value" style="color:var(--green)">${rings.verified_brands || 0}</div>
            <div class="kpi-meta">${fmtPct(rings.rep_readiness_pct)} of brand book</div>
          </div>
          <div class="kpi-card">
            <div class="kpi-label">Strong Spend Signal</div>
            <div class="kpi-value" style="color:var(--orange-bright)">${rings.strong_signal_brands || 0}</div>
            <div class="kpi-meta">Documented in BFC</div>
          </div>
          <div class="kpi-card">
            <div class="kpi-label">Creator ↔ Brand Links</div>
            <div class="kpi-value" style="color:var(--sky)">${xlinks.total_matched_links || 0}</div>
            <div class="kpi-meta">${xlinks.creators_with_linked_brands || 0} creators · ${xlinks.brands_with_linked_creators || 0} brands</div>
          </div>
          <div class="kpi-card">
            <div class="kpi-label">Sent Today</div>
            <div class="kpi-value">${kpis.sent_today || 0}</div>
            <div class="kpi-meta">Replies waiting: ${repliesWaiting.length}</div>
          </div>
        </section>

        <section class="rings-grid">
          <div class="ring-card">
            ${svgRing(Math.min(100, (rings.avg_engagement_pct || 0) * 10), "#f16b20", 62, rings.avg_engagement_pct !== null && rings.avg_engagement_pct !== undefined ? rings.avg_engagement_pct + "%" : "–")}
            <div class="ring-info">
              <div class="ring-title">Avg Engagement</div>
              <div class="ring-big">${rings.avg_engagement_pct !== null && rings.avg_engagement_pct !== undefined ? rings.avg_engagement_pct + "%" : "–"}</div>
              <div class="ring-sub">Across roster creators</div>
            </div>
          </div>
          <div class="ring-card">
            ${svgRing(rings.rep_readiness_pct || 0, "#22c55e")}
            <div class="ring-info">
              <div class="ring-title">Rep Readiness</div>
              <div class="ring-big">${fmtPct(rings.rep_readiness_pct)}</div>
              <div class="ring-sub">${rings.verified_brands || 0} / ${brands.length} verified</div>
            </div>
          </div>
          <div class="ring-card">
            ${svgRing(rings.pricing_coverage_pct || 0, "#f59e0b")}
            <div class="ring-info">
              <div class="ring-title">Est. Pricing Coverage</div>
              <div class="ring-big">${fmtPct(rings.pricing_coverage_pct)}</div>
              <div class="ring-sub">Benchmark estimates</div>
            </div>
          </div>
          <div class="ring-card">
            ${svgRing(rings.email_coverage_pct || 0, "#38bdf8")}
            <div class="ring-info">
              <div class="ring-title">Creator Email Coverage</div>
              <div class="ring-big">${fmtPct(rings.email_coverage_pct)}</div>
              <div class="ring-sub">Ready for outreach</div>
            </div>
          </div>
        </section>

        <section class="grid-2">
          <div class="card">
            <div class="card-head">
              <div>
                <h3 class="card-title">Today's Follow-Up Queue &amp; Inbox Capacity</h3>
                <div class="card-sub">Driven by Google Sheets follow-up dates &amp; daily 35/inbox cap</div>
              </div>
              <button class="btn btn-sm btn-ghost" data-jump-tab="calendar">Open Calendar →</button>
            </div>
            ${inboxToday.length ? `
              <div class="bar-list" style="margin-bottom:14px">
                ${inboxToday.map(ib => {
                  const cap = ib.cap || 35;
                  const pct = Math.min(100, Math.round(((ib.sent_today || 0) / cap) * 100));
                  return `
                    <div class="bar-row">
                      <div class="bar-row-head">
                        <span class="bar-name">${esc(ib.inbox)} ${ib.warming ? '<span class="pill pill-amber">Warming</span>' : '<span class="pill pill-green">Ready</span>'}</span>
                        <span class="bar-num">${ib.sent_today || 0} / ${cap} sends today</span>
                      </div>
                      <div class="bar-track"><div class="bar-fill ${ib.over_cap ? "red" : "green"}" style="width:${pct}%"></div></div>
                    </div>`;
                }).join("")}
              </div>
            ` : ""}
            ${followupsDue.length ? `
              <div class="rep-list">
                ${followupsDue.slice(0, 5).map(f => `
                  <div class="rep-card">
                    <div class="rep-head">
                      <span class="rep-name">${esc(f.name)} ${f.company ? `<span style="color:var(--text-muted);font-weight:500">· ${esc(f.company)}</span>` : ""}</span>
                      <span class="pill ${f.due_status === "overdue" ? "pill-red" : "pill-amber"}">${esc(f.due_status === "overdue" ? "Overdue" : "Due Today")}</span>
                    </div>
                    <div class="rep-meta">
                      <span>Inbox: ${valOrDash(f.inbox)}</span>
                      <span>Touch #${f.touch_num ?? "–"}</span>
                      <span>Due: ${valOrDash(f.next_due)}</span>
                    </div>
                  </div>
                `).join("")}
              </div>
            ` : `<div class="empty-box">No follow-ups due or overdue today. Ready to launch new outreach batches!</div>`}
          </div>

          <div class="card">
            <div class="card-head">
              <div>
                <h3 class="card-title">Top Roster Reach Curve (Avg Views)</h3>
                <div class="card-sub">Top 16 creators by average video views · Click any creator in Roster to inspect</div>
              </div>
              <span class="pill pill-orange">${topViews.length ? "Peak: " + fmtNum(topViews[topViews.length - 1].avg_views_num) : "–"}</span>
            </div>
            <div class="spark-box">
              ${svgSparkline(topViews.map(c => c.avg_views_num), "#f16b20", 110, 520)}
              <div style="display:flex;justify-content:space-between;font-size:11px;color:var(--text-muted);margin-top:8px">
                <span>${topViews[0] ? esc(topViews[0].name) + " (" + fmtNum(topViews[0].avg_views_num) + ")" : "–"}</span>
                <span>${topViews.length ? esc(topViews[topViews.length - 1].name) + " (" + fmtNum(topViews[topViews.length - 1].avg_views_num) + ")" : "–"}</span>
              </div>
            </div>
          </div>
        </section>

        <section class="grid-2">
          <div class="card">
            <div class="card-head">
              <div>
                <h3 class="card-title">Influencers by Rizq Vertical (6 Trades)</h3>
                <div class="card-sub">Skilled Trades · DIY · Automotive roster breakdown</div>
              </div>
              <button class="btn btn-sm btn-ghost" data-jump-tab="creators">Browse Roster →</button>
            </div>
            <div class="bar-list">
              ${verticals.map(v => `
                <div class="bar-row">
                  <div class="bar-row-head">
                    <span class="bar-name">${esc(v.vertical)}</span>
                    <span class="bar-num">${v.creators} creators</span>
                  </div>
                  <div class="bar-track"><div class="bar-fill" style="width:${Math.max(2, Math.round((v.creators / maxVC) * 100))}%"></div></div>
                </div>
              `).join("")}
            </div>
          </div>

          <div class="card">
            <div class="card-head">
              <div>
                <h3 class="card-title">Brands by Trade Fit &amp; Category Group</h3>
                <div class="card-sub">One Brand, Every Trade cross-sell coverage across ${brands.length} brands</div>
              </div>
              <button class="btn btn-sm btn-ghost" data-jump-tab="brands">Browse Brands →</button>
            </div>
            <div class="bar-list">
              ${verticals.filter(v => v.vertical !== "Other").map(v => `
                <div class="bar-row">
                  <div class="bar-row-head">
                    <span class="bar-name">${esc(v.vertical)}</span>
                    <span class="bar-num">${v.brands} fitting brands</span>
                  </div>
                  <div class="bar-track"><div class="bar-fill sky" style="width:${Math.max(4, Math.round((v.brands / maxVB) * 100))}%"></div></div>
                </div>
              `).join("")}
            </div>
            ${groupEntries.length ? `
              <div style="margin-top:16px;padding-top:14px;border-top:1px solid var(--border)">
                <div style="font-size:11px;font-weight:700;text-transform:uppercase;color:var(--text-muted);margin-bottom:8px">Top Brand Category Groups</div>
                <div class="bar-list">
                  ${groupEntries.slice(0, 5).map(([g, cnt]) => `
                    <div class="bar-row">
                      <div class="bar-row-head">
                        <span class="bar-name">${esc(g)}</span>
                        <span class="bar-num">${cnt}</span>
                      </div>
                      <div class="bar-track"><div class="bar-fill purple" style="width:${Math.max(4, Math.round((cnt / maxBG) * 100))}%"></div></div>
                    </div>
                  `).join("")}
                </div>
              </div>
            ` : ""}
          </div>
        </section>

        <section class="grid-2">
          <div class="card">
            <div class="card-head">
              <div>
                <h3 class="card-title">Data Hygiene · Creators</h3>
                <div class="card-sub">Read-only quality checks from Creator Tracker</div>
              </div>
            </div>
            <div class="bar-list">
              ${(hyg.creators || []).map(h => `
                <div class="bar-row-head">
                  <span class="bar-name" style="font-weight:500">${esc(h.check)}</span>
                  <span class="pill ${h.status === "OK" ? "pill-green" : (h.status === "Info" ? "pill-sky" : "pill-amber")}">${h.count} · ${esc(h.status)}</span>
                </div>
              `).join("")}
            </div>
          </div>

          <div class="card">
            <div class="card-head">
              <div>
                <h3 class="card-title">Data Hygiene · Brands &amp; Contacts</h3>
                <div class="card-sub">Read-only quality checks from Brand Contacts Dashboard</div>
              </div>
            </div>
            <div class="bar-list">
              ${(hyg.brands || []).map(h => `
                <div class="bar-row-head">
                  <span class="bar-name" style="font-weight:500">${esc(h.check)}</span>
                  <span class="pill ${h.status === "OK" ? "pill-green" : (h.status === "Info" ? "pill-sky" : "pill-amber")}">${h.count} · ${esc(h.status)}</span>
                </div>
              `).join("")}
            </div>
          </div>
        </section>
      </div>
    `;
  }

  function getFilteredCreators() {
    const f = state.creatorFilters;
    const q = f.q.trim().toLowerCase();
    let list = (state.report.creators_catalog || []).filter(c => {
      if (f.vertical && c.vertical !== f.vertical) return false;
      if (f.subNiche && (c.sub_niche || "") !== f.subNiche) return false;
      if (f.tier && (c.tier || "") !== f.tier) return false;
      if (f.country && (c.country || "") !== f.country) return false;
      if (f.tracked === "on" && !c.tracked) return false;
      if (f.tracked === "off" && c.tracked) return false;
      if (q) {
        const hay = [c.name, c.handle, c.niche, c.sub_niche, c.bio_niche, c.promoted_brands_raw, c.email, c.country].join(" ").toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
    const sort = f.sort;
    list.sort((a, b) => {
      if (sort === "avg_views") return (b.avg_views_num || -1) - (a.avg_views_num || -1);
      if (sort === "subscribers") return (b.subscribers_num || -1) - (a.subscribers_num || -1);
      if (sort === "engagement") return (b.engagement_pct || -1) - (a.engagement_pct || -1);
      if (sort === "linked") return (b.linked_brands || []).filter(x => x.brand_id).length - (a.linked_brands || []).filter(x => x.brand_id).length;
      return (a.name || "").localeCompare(b.name || "");
    });
    return list;
  }

  function renderCreators() {
    const all = state.report.creators_catalog || [];
    const f = state.creatorFilters;
    const verticals = [...new Set(all.map(c => c.vertical).filter(Boolean))].sort();
    const subNiches = [...new Set(all.map(c => c.sub_niche).filter(Boolean))].sort();
    const tiers = [...new Set(all.map(c => c.tier).filter(Boolean))].sort();
    const countries = [...new Set(all.map(c => c.country).filter(Boolean))].sort();
    const rows = getFilteredCreators();

    return `
      <div class="section-gap">
        <div class="filter-bar">
          <input id="cr-search" class="input" type="search" placeholder="Search creator, handle, niche, promoted brand, email…" value="${esc(f.q)}" />
          <select id="cr-vertical" class="select">
            <option value="">All Verticals</option>
            ${verticals.map(v => `<option value="${esc(v)}" ${f.vertical === v ? "selected" : ""}>${esc(v)}</option>`).join("")}
          </select>
          <select id="cr-subniche" class="select">
            <option value="">All Sub-Niches</option>
            ${subNiches.map(v => `<option value="${esc(v)}" ${f.subNiche === v ? "selected" : ""}>${esc(v)}</option>`).join("")}
          </select>
          <select id="cr-tier" class="select">
            <option value="">All Tiers</option>
            ${tiers.map(v => `<option value="${esc(v)}" ${f.tier === v ? "selected" : ""}>${esc(v)}</option>`).join("")}
          </select>
          <select id="cr-country" class="select">
            <option value="">All Countries</option>
            ${countries.map(v => `<option value="${esc(v)}" ${f.country === v ? "selected" : ""}>${esc(v)}</option>`).join("")}
          </select>
          <select id="cr-tracked" class="select">
            <option value="">Track: All</option>
            <option value="on" ${f.tracked === "on" ? "selected" : ""}>Tracked ON</option>
            <option value="off" ${f.tracked === "off" ? "selected" : ""}>Not Tracked</option>
          </select>
          <select id="cr-sort" class="select">
            <option value="avg_views" ${f.sort === "avg_views" ? "selected" : ""}>Sort: Avg Views</option>
            <option value="subscribers" ${f.sort === "subscribers" ? "selected" : ""}>Sort: Subscribers</option>
            <option value="engagement" ${f.sort === "engagement" ? "selected" : ""}>Sort: Engagement</option>
            <option value="linked" ${f.sort === "linked" ? "selected" : ""}>Sort: Linked Brands</option>
            <option value="name" ${f.sort === "name" ? "selected" : ""}>Sort: Name A–Z</option>
          </select>
          <span class="filter-meta">Showing <strong>${rows.length}</strong> of ${all.length}</span>
        </div>

        <div class="table-wrap">
          <div class="table-scroll">
            <table class="data-table">
              <thead>
                <tr>
                  <th>Creator</th>
                  <th>Vertical / Niche</th>
                  <th class="num">Subscribers</th>
                  <th class="num">Avg Views</th>
                  <th class="num">Engagement</th>
                  <th>Est. Integration Price</th>
                  <th>Linked Brands</th>
                  <th>RSS Track ($0)</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                ${rows.length ? rows.map(c => {
                  const matchedBrands = (c.linked_brands || []).filter(b => b.brand_id).length;
                  const totalBrands = (c.linked_brands || []).length;
                  const estPrice = c.pricing && c.pricing.creator_price_est;
                  const estQuote = c.pricing && c.pricing.brand_quote_est;
                  return `
                    <tr class="clickable-row" data-open-creator="${esc(c.id)}">
                      <td>
                        <div class="cell-primary">${esc(c.name)}</div>
                        <div class="cell-sub">${valOrDash(c.handle || c.country)} ${c.tier ? "· " + esc(c.tier) : ""}</div>
                      </td>
                      <td>
                        <span class="pill pill-orange">${esc(c.vertical)}</span>
                        <div class="cell-sub">${valOrDash(c.sub_niche || c.niche)}</div>
                      </td>
                      <td class="num">${valOrDash(c.subscribers)}</td>
                      <td class="num" style="color:var(--text);font-weight:700">${valOrDash(c.avg_views)}</td>
                      <td class="num">${valOrDash(c.engagement)}</td>
                      <td>
                        ${estPrice || estQuote ? `
                          <div style="font-weight:650;color:#fde68a">${valOrDash(estPrice)}</div>
                          <div class="cell-sub">Est. Brand: ${valOrDash(estQuote)}</div>
                        ` : "–"}
                      </td>
                      <td>
                        ${matchedBrands ? `<span class="pill pill-sky">${matchedBrands} matched</span>` : (totalBrands ? `<span class="pill">${totalBrands} tagged</span>` : "–")}
                      </td>
                      <td>
                        <button class="track-toggle ${c.tracked ? "on" : ""}" data-toggle-track="${esc(c.id)}" onclick="event.stopPropagation()">
                          <span class="track-dot"></span> ${c.tracked ? "ON" : "OFF"}
                        </button>
                      </td>
                      <td><span class="pill">${valOrDash(c.status)}</span></td>
                    </tr>`;
                }).join("") : `<tr><td colspan="9"><div class="empty-box">No creators match your filters.</div></td></tr>`}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    `;
  }

  function getFilteredBrands() {
    const f = state.brandFilters;
    const q = f.q.trim().toLowerCase();
    const rankNum = s => {
      const m = String(s || "").match(/\d+/);
      return m ? parseInt(m[0], 10) : 9999;
    };
    let list = (state.report.brands_catalog || []).filter(b => {
      if (f.group && (b.category_group || "") !== f.group) return false;
      if (f.signal === "none" && b.spending_signal) return false;
      if (f.signal && f.signal !== "none" && (b.spending_signal || "") !== f.signal) return false;
      if (f.readiness && b.rep_readiness !== f.readiness) return false;
      if (f.priority && b.priority !== f.priority) return false;
      if (q) {
        const repStr = (b.reps || []).map(x => `${x.name || ""} ${x.email || ""}`).join(" ");
        const hay = [b.name, b.website, b.category, b.category_group, b.products, b.creators_fit, b.best_contact, repStr].join(" ").toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
    const sort = f.sort;
    list.sort((a, b) => {
      if (sort === "rank") return rankNum(a.outreach_rank) - rankNum(b.outreach_rank) || (a.name || "").localeCompare(b.name || "");
      if (sort === "linked") return (b.linked_creators || []).length - (a.linked_creators || []).length || (a.name || "").localeCompare(b.name || "");
      if (sort === "reps") return (b.reps || []).length - (a.reps || []).length || (a.name || "").localeCompare(b.name || "");
      return (a.name || "").localeCompare(b.name || "");
    });
    return list;
  }

  function renderBrands() {
    const all = state.report.brands_catalog || [];
    const f = state.brandFilters;
    const groups = [...new Set(all.map(b => b.category_group).filter(Boolean))].sort();
    const rows = getFilteredBrands();

    return `
      <div class="section-gap">
        <div class="filter-bar">
          <input id="br-search" class="input" type="search" placeholder="Search brand, website, product, fit, or rep name/email…" value="${esc(f.q)}" />
          <select id="br-group" class="select">
            <option value="">All Category Groups</option>
            ${groups.map(v => `<option value="${esc(v)}" ${f.group === v ? "selected" : ""}>${esc(v)}</option>`).join("")}
          </select>
          <select id="br-signal" class="select">
            <option value="">Spending Signal: All</option>
            <option value="Strong" ${f.signal === "Strong" ? "selected" : ""}>Strong</option>
            <option value="Medium" ${f.signal === "Medium" ? "selected" : ""}>Medium</option>
            <option value="Weak" ${f.signal === "Weak" ? "selected" : ""}>Weak</option>
            <option value="none" ${f.signal === "none" ? "selected" : ""}>Unspecified (–)</option>
          </select>
          <select id="br-readiness" class="select">
            <option value="">Rep Readiness: All</option>
            <option value="Verified P1" ${f.readiness === "Verified P1" ? "selected" : ""}>Verified P1</option>
            <option value="Verified P2/P3" ${f.readiness === "Verified P2/P3" ? "selected" : ""}>Verified P2/P3</option>
            <option value="Unverified rep" ${f.readiness === "Unverified rep" ? "selected" : ""}>Unverified rep</option>
            <option value="No rep" ${f.readiness === "No rep" ? "selected" : ""}>No rep</option>
          </select>
          <select id="br-priority" class="select">
            <option value="">Priority: All</option>
            <option value="P1" ${f.priority === "P1" ? "selected" : ""}>P1</option>
            <option value="P2" ${f.priority === "P2" ? "selected" : ""}>P2</option>
            <option value="P3" ${f.priority === "P3" ? "selected" : ""}>P3</option>
          </select>
          <select id="br-sort" class="select">
            <option value="rank" ${f.sort === "rank" ? "selected" : ""}>Sort: Outreach Rank</option>
            <option value="linked" ${f.sort === "linked" ? "selected" : ""}>Sort: Linked Creators</option>
            <option value="reps" ${f.sort === "reps" ? "selected" : ""}>Sort: Most Reps</option>
            <option value="name" ${f.sort === "name" ? "selected" : ""}>Sort: Name A–Z</option>
          </select>
          <span class="filter-meta">Showing <strong>${rows.length}</strong> of ${all.length}</span>
        </div>

        <div class="table-wrap">
          <div class="table-scroll">
            <table class="data-table">
              <thead>
                <tr>
                  <th>Brand</th>
                  <th>Category Group</th>
                  <th>Spending Signal</th>
                  <th>Rep Readiness</th>
                  <th>Best Contact</th>
                  <th>Linked Creators</th>
                  <th>Rank</th>
                </tr>
              </thead>
              <tbody>
                ${rows.length ? rows.slice(0, 200).map(b => {
                  const lc = (b.linked_creators || []).length;
                  const repN = (b.reps || []).length;
                  return `
                    <tr class="clickable-row" data-open-brand="${esc(b.id)}">
                      <td>
                        <div class="cell-primary">${esc(b.name)}</div>
                        <div class="cell-sub">${valOrDash(b.website)}</div>
                      </td>
                      <td>
                        <div>${valOrDash(b.category_group)}</div>
                        <div class="cell-sub">${valOrDash(b.category)}</div>
                      </td>
                      <td>${signalPill(b.spending_signal)}</td>
                      <td>
                        ${readinessPill(b.rep_readiness)}
                        <div class="cell-sub">${repN} rep${repN === 1 ? "" : "s"} in Contacts</div>
                      </td>
                      <td>
                        <div style="color:var(--text);font-weight:550">${valOrDash(b.best_contact)}</div>
                        <div class="cell-sub">${valOrDash(b.best_contact_title)}</div>
                      </td>
                      <td>${lc ? `<span class="pill pill-orange">${lc} roster creator${lc === 1 ? "" : "s"}</span>` : "–"}</td>
                      <td><span class="pill">${valOrDash(b.outreach_rank)}</span></td>
                    </tr>`;
                }).join("") : `<tr><td colspan="7"><div class="empty-box">No brands match your filters.</div></td></tr>`}
              </tbody>
            </table>
          </div>
          ${rows.length > 200 ? `<div style="padding:10px 14px;font-size:12px;color:var(--text-muted);border-top:1px solid var(--border)">Showing first 200 of ${rows.length} matching brands. Narrow your search or filter to see more.</div>` : ""}
        </div>
      </div>
    `;
  }

  function renderCalendar() {
    const wc = state.report.weekly_calendar || { days: [], totals: {}, overdue_queue: [] };
    const t = wc.totals || {};
    const days = (wc.days || []).filter(d => {
      if (state.calMode === "week0") return d.week_index === 0;
      if (state.calMode === "week1") return d.week_index === 1;
      return true;
    });
    const overdue = wc.overdue_queue || [];

    return `
      <div class="section-gap">
        <section class="grid-4">
          <div class="kpi-card">
            <div class="kpi-label">Emailed This Week</div>
            <div class="kpi-value" style="color:var(--green)">${t.emailed_this_week || 0}</div>
            <div class="kpi-meta">From Sheet Outreach Logs</div>
          </div>
          <div class="kpi-card">
            <div class="kpi-label">Due Today</div>
            <div class="kpi-value" style="color:var(--amber)">${t.due_today || 0}</div>
            <div class="kpi-meta">Scheduled for ${esc(wc.today || "today")}</div>
          </div>
          <div class="kpi-card">
            <div class="kpi-label">Overdue Follow-Ups</div>
            <div class="kpi-value" style="color:${t.overdue ? "var(--red)" : "var(--green)"}">${t.overdue || 0}</div>
            <div class="kpi-meta">Requires action</div>
          </div>
          <div class="kpi-card">
            <div class="kpi-label">Upcoming (14 Days)</div>
            <div class="kpi-value" style="color:var(--sky)">${t.upcoming_14d || 0}</div>
            <div class="kpi-meta">Next Follow-up Date set</div>
          </div>
        </section>

        <div class="card">
          <div class="card-head">
            <div>
              <h3 class="card-title">Weekly Outreach &amp; Follow-Up Calendar</h3>
              <div class="card-sub">Color-coded by Emailed (green), Due Today (amber), Overdue (red), Upcoming (sky)</div>
            </div>
            <div style="display:flex;gap:6px">
              <button class="btn btn-sm ${state.calMode === "week0" ? "btn-primary" : "btn-ghost"}" data-cal-mode="week0">This Week</button>
              <button class="btn btn-sm ${state.calMode === "week1" ? "btn-primary" : "btn-ghost"}" data-cal-mode="week1">Next Week</button>
              <button class="btn btn-sm ${state.calMode === "both" ? "btn-primary" : "btn-ghost"}" data-cal-mode="both">2-Week View</button>
            </div>
          </div>

          <div class="cal-grid">
            ${days.map(d => {
              const items = [
                ...(d.overdue || []).map(x => ({ ...x, _cls: "overdue", _tag: "Overdue" })),
                ...(d.due || []).map(x => ({ ...x, _cls: "due", _tag: "Due" })),
                ...(d.emailed || []).map(x => ({ ...x, _cls: "emailed", _tag: "Sent" })),
                ...(d.upcoming || []).map(x => ({ ...x, _cls: "upcoming", _tag: "Next" })),
              ];
              return `
                <div class="cal-day ${d.is_today ? "today" : ""} ${d.is_weekend ? "weekend" : ""}">
                  <div class="cal-day-head">
                    <span class="cal-weekday">${esc(d.weekday)} ${esc(d.month)}</span>
                    <span class="cal-date-num">${d.day_num}</span>
                  </div>
                  ${items.length ? items.slice(0, 6).map(it => `
                    <div class="cal-item ${it._cls}">
                      <strong>${esc(it._tag)}:</strong> ${esc(it.name)}
                      ${it.inbox ? `<div style="font-size:10.5px;color:var(--text-muted)">${esc(it.inbox.split("@")[0])}@</div>` : ""}
                    </div>
                  `).join("") : `<div class="cal-empty">No logs or follow-ups</div>`}
                  ${items.length > 6 ? `<div style="font-size:11px;color:var(--text-muted)">+${items.length - 6} more</div>` : ""}
                </div>`;
            }).join("")}
          </div>
        </div>

        <div class="card">
          <div class="card-head">
            <div>
              <h3 class="card-title">Overdue Follow-Up Action Queue</h3>
              <div class="card-sub">Contacts past their Next Follow-up Date in Google Sheets</div>
            </div>
            <span class="pill ${overdue.length ? "pill-red" : "pill-green"}">${overdue.length} overdue</span>
          </div>
          ${overdue.length ? `
            <div class="table-scroll">
              <table class="data-table">
                <thead>
                  <tr><th>Name</th><th>Type</th><th>Inbox</th><th>Touch #</th><th>Due Date</th><th>Status</th></tr>
                </thead>
                <tbody>
                  ${overdue.map(x => `
                    <tr>
                      <td class="cell-primary">${esc(x.name)} ${x.company ? `<span class="cell-sub">(${esc(x.company)})</span>` : ""}</td>
                      <td><span class="pill">${esc(x.kind)}</span></td>
                      <td>${valOrDash(x.inbox)}</td>
                      <td>${x.touch ?? "–"}</td>
                      <td style="color:var(--red);font-weight:600">${valOrDash(x.due_date)}</td>
                      <td><span class="pill pill-amber">${valOrDash(x.status)}</span></td>
                    </tr>
                  `).join("")}
                </tbody>
              </table>
            </div>
          ` : `<div class="empty-box">Zero overdue follow-ups. Once Outreach Specialist logs sends and follow-up dates, due items appear here automatically.</div>`}
        </div>
      </div>
    `;
  }

  function renderOutreachLab() {
    const lp = state.report.log_performance || {
      overall: { sends: 0, replies: 0, positive: 0, bounces: 0, reply_rate: null, positive_reply_rate: null, bounce_rate: null },
      by_cta: [],
      by_subject: [],
      inbox_split: [
        { inbox: "arman@rizqcreation.us", sends: 0, share_pct: 0, replies: 0, positive: 0, bounces: 0, reply_rate: null },
        { inbox: "pias@rizqcreation.us", sends: 0, share_pct: 0, replies: 0, positive: 0, bounces: 0, reply_rate: null },
      ],
      followup_trends: [],
      cta_min_sends: 100,
    };
    const ov = lp.overall || {};
    const minSends = lp.cta_min_sends || 100;

    const ctaMap = {};
    for (const c of (lp.by_cta || [])) ctaMap[c.cta] = c;
    const ctaCards = ["A", "B", ...(ctaMap["C"] ? ["C"] : [])].map(code => {
      return ctaMap[code] || { cta: code, sends: 0, replies: 0, positive: 0, bounces: 0, reply_rate: null, positive_reply_rate: null, bounce_rate: null, too_early: true };
    });
    const ctaDesc = {
      A: 'Conditional "If we..." framing (arman@)',
      B: "January open-slots framing (pias@)",
      C: "Brand-for-next-video angle (challenger variant)",
    };

    const split = lp.inbox_split || [];
    const trends = lp.followup_trends || [];
    const subjects = lp.by_subject || [];

    return `
      <div class="section-gap">
        <section class="hero-card">
          <div>
            <div class="hero-eyebrow">Outreach Lab · Controlled A/B Testing</div>
            <h2 class="hero-title" style="font-size:20px">CTA Variant A vs. B &amp; Deliverability Analytics</h2>
            <p class="hero-desc">
              Only <strong>Initial</strong> and <strong>Follow-up</strong> rows count as sends against the 35/inbox cap. Replies and bounces are auto-attributed to the prior send's Touch # and CTA variant. A winner is only called after <strong>${minSends}+ sends</strong> per variant.
            </p>
          </div>
          <div class="hero-pills">
            <div class="hero-stat-pill">
              <div class="val">${ov.sends || 0}</div>
              <div class="lbl">Logged Sends</div>
            </div>
            <div class="hero-stat-pill">
              <div class="val" style="color:var(--green)">${fmtRate(ov.reply_rate)}</div>
              <div class="lbl">Reply Rate</div>
            </div>
            <div class="hero-stat-pill">
              <div class="val" style="color:var(--orange-bright)">${fmtRate(ov.positive_reply_rate)}</div>
              <div class="lbl">Positive Rate</div>
            </div>
            <div class="hero-stat-pill">
              <div class="val" style="color:var(--sky)">${fmtRate(ov.bounce_rate)}</div>
              <div class="lbl">Bounce Rate</div>
            </div>
          </div>
        </section>

        <section class="grid-2">
          ${ctaCards.map(c => {
            const prog = Math.min(100, Math.round(((c.sends || 0) / minSends) * 100));
            return `
              <div class="card">
                <div class="card-head">
                  <div>
                    <h3 class="card-title">CTA Variant ${esc(c.cta)}</h3>
                    <div class="card-sub">${esc(ctaDesc[c.cta] || "Tracked CTA variant")}</div>
                  </div>
                  ${c.too_early
                    ? `<span class="pill pill-amber">Too early (&lt;${minSends} sends)</span>`
                    : `<span class="pill pill-green">Statistically Ready</span>`}
                </div>
                <div class="grid-4" style="margin-bottom:14px">
                  <div class="pricing-cell"><div class="plbl">Sends</div><div class="pval" style="color:var(--text)">${c.sends || 0}</div></div>
                  <div class="pricing-cell"><div class="plbl">Reply Rate</div><div class="pval" style="color:var(--green)">${fmtRate(c.reply_rate)}</div></div>
                  <div class="pricing-cell"><div class="plbl">Positive</div><div class="pval" style="color:var(--orange-bright)">${fmtRate(c.positive_reply_rate)}</div></div>
                  <div class="pricing-cell"><div class="plbl">Bounce</div><div class="pval" style="color:var(--sky)">${fmtRate(c.bounce_rate)}</div></div>
                </div>
                <div class="bar-row">
                  <div class="bar-row-head">
                    <span class="bar-name" style="font-size:12px;color:var(--text-soft)">Sample progress toward ${minSends} sends</span>
                    <span class="bar-num">${c.sends || 0} / ${minSends} (${prog}%)</span>
                  </div>
                  <div class="bar-track"><div class="bar-fill" style="width:${Math.max(2, prog)}%"></div></div>
                </div>
              </div>`;
          }).join("")}
        </section>

        <section class="grid-2">
          <div class="card">
            <div class="card-head">
              <div>
                <h3 class="card-title">Inbox Split · arman@ vs. pias@</h3>
                <div class="card-sub">Volume balance, reply rates &amp; bounce health by sending inbox</div>
              </div>
            </div>
            <div class="table-scroll">
              <table class="data-table">
                <thead>
                  <tr><th>Inbox</th><th class="num">Sends</th><th class="num">Share</th><th class="num">Reply Rate</th><th class="num">Positive</th><th class="num">Bounce</th></tr>
                </thead>
                <tbody>
                  ${split.map(ib => `
                    <tr>
                      <td class="cell-primary">${esc(ib.inbox)}</td>
                      <td class="num">${ib.sends || 0}</td>
                      <td class="num">${fmtPct(ib.share_pct)}</td>
                      <td class="num" style="color:var(--green)">${fmtRate(ib.reply_rate)}</td>
                      <td class="num" style="color:var(--orange-bright)">${fmtRate(ib.positive_reply_rate)}</td>
                      <td class="num">${fmtRate(ib.bounce_rate)}</td>
                    </tr>
                  `).join("")}
                </tbody>
              </table>
            </div>
          </div>

          <div class="card">
            <div class="card-head">
              <div>
                <h3 class="card-title">Follow-Up Touch Trends</h3>
                <div class="card-sub">Reply attribution by Touch # (Initial vs FU1, FU2, FU3+)</div>
              </div>
            </div>
            ${trends.length ? `
              <div class="table-scroll">
                <table class="data-table">
                  <thead>
                    <tr><th>Touch</th><th class="num">Sends</th><th class="num">Replies</th><th class="num">Reply Rate</th><th class="num">Cum. Replies</th></tr>
                  </thead>
                  <tbody>
                    ${trends.map(tr => `
                      <tr>
                        <td class="cell-primary">${esc(tr.label)}</td>
                        <td class="num">${tr.sends}</td>
                        <td class="num">${tr.replies}</td>
                        <td class="num" style="color:var(--green)">${fmtRate(tr.reply_rate)}</td>
                        <td class="num">${tr.cumulative_replies}</td>
                      </tr>
                    `).join("")}
                  </tbody>
                </table>
              </div>
            ` : `<div class="empty-box">No follow-up sends logged in Outreach Log yet. As sends &amp; replies are logged, touch trends populate automatically.</div>`}
          </div>
        </section>

        <section class="card">
          <div class="card-head">
            <div>
              <h3 class="card-title">Subject Line Performance</h3>
              <div class="card-sub">Top logged subject lines ranked by volume &amp; reply rate</div>
            </div>
          </div>
          ${subjects.length ? `
            <div class="table-scroll">
              <table class="data-table">
                <thead>
                  <tr><th>Subject Line</th><th class="num">Sends</th><th class="num">Replies</th><th class="num">Reply Rate</th><th class="num">Positive</th><th class="num">Bounce</th></tr>
                </thead>
                <tbody>
                  ${subjects.map(s => `
                    <tr>
                      <td class="cell-primary">${esc(s.subject)}</td>
                      <td class="num">${s.sends}</td>
                      <td class="num">${s.replies}</td>
                      <td class="num" style="color:var(--green)">${fmtRate(s.reply_rate)}</td>
                      <td class="num" style="color:var(--orange-bright)">${fmtRate(s.positive_reply_rate)}</td>
                      <td class="num">${fmtRate(s.bounce_rate)}</td>
                    </tr>
                  `).join("")}
                </tbody>
              </table>
            </div>
          ` : `<div class="empty-box">No subject lines logged yet. Every send added to the Outreach Log tab will appear here with reply &amp; bounce rates.</div>`}
        </section>
      </div>
    `;
  }

  function openDrawer(type, id) {
    state.drawer = { type, id };
    $("#drawer-backdrop").classList.remove("hidden");
    $("#profile-drawer").classList.remove("hidden");
    renderDrawer();
  }

  function closeDrawer() {
    state.drawer = null;
    $("#drawer-backdrop").classList.add("hidden");
    $("#profile-drawer").classList.add("hidden");
  }

  function renderDrawer() {
    if (!state.drawer || !state.report) return;
    const { type, id } = state.drawer;
    if (type === "creator") {
      const c = (state.report.creators_catalog || []).find(x => x.id === id);
      if (!c) return closeDrawer();
      $("#drawer-content").innerHTML = renderCreatorDrawerHtml(c);
    } else {
      const b = (state.report.brands_catalog || []).find(x => x.id === id);
      if (!b) return closeDrawer();
      $("#drawer-content").innerHTML = renderBrandDrawerHtml(b);
    }
    bindDrawerEvents();
  }

  function renderCreatorDrawerHtml(c) {
    const p = c.pricing || {};
    const snap = c.rss_snapshot;
    const linked = c.linked_brands || [];
    const busy = !!state.busyTrack[c.id];

    return `
      <div class="drawer-top">
        <div>
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:6px">
            <span class="pill pill-orange">${esc(c.vertical)}</span>
            ${c.tier ? `<span class="pill pill-sky">${esc(c.tier)}</span>` : ""}
            <span class="pill">${valOrDash(c.status)}</span>
            ${c.country ? `<span class="pill">${esc(c.country)}</span>` : ""}
          </div>
          <h2 class="drawer-title">${esc(c.name)}</h2>
          <div style="display:flex;gap:12px;flex-wrap:wrap;font-size:12.5px">
            ${c.channel_url ? `<a href="${esc(c.channel_url)}" target="_blank" rel="noopener" style="color:var(--sky);text-decoration:none">YouTube Channel ↗</a>` : ""}
            ${c.instagram ? `<span style="color:var(--text-soft)">IG: ${esc(c.instagram)}</span>` : ""}
            ${c.facebook ? `<span style="color:var(--text-soft)">FB: ${esc(c.facebook)}</span>` : ""}
            ${c.media_kit ? `<span style="color:var(--text-soft)">Media Kit: ${esc(c.media_kit)}</span>` : ""}
          </div>
        </div>
        <button class="btn btn-icon" id="btn-close-drawer" aria-label="Close">✕</button>
      </div>

      <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;background:rgba(255,255,255,0.03);border:1px solid var(--border);border-radius:11px;padding:11px 14px">
        <div style="display:flex;align-items:center;gap:10px">
          <button class="track-toggle ${c.tracked ? "on" : ""}" id="drawer-track-toggle" data-id="${esc(c.id)}" ${busy ? "disabled" : ""}>
            <span class="track-dot"></span> Track Creator ($0 RSS): ${c.tracked ? "ON" : "OFF"}
          </button>
          <span style="font-size:11.5px;color:var(--text-muted)">${c.rss_last_refreshed ? "Updated " + esc(c.rss_last_refreshed.slice(0, 10)) : "Free public YouTube RSS"}</span>
        </div>
        <button class="btn btn-sm btn-ghost" id="drawer-refresh-rss" data-id="${esc(c.id)}" ${busy || !c.channel_id ? "disabled" : ""}>
          ${busy ? "Refreshing…" : "Refresh RSS Now"}
        </button>
      </div>

      <div class="grid-3">
        <div class="kpi-card" style="padding:12px 14px">
          <div class="kpi-label">Subscribers</div>
          <div class="kpi-value" style="font-size:20px">${valOrDash(c.subscribers)}</div>
          <div class="kpi-meta">Lifetime: ${valOrDash(c.lifetime_views)}</div>
        </div>
        <div class="kpi-card" style="padding:12px 14px">
          <div class="kpi-label">Avg Views</div>
          <div class="kpi-value" style="font-size:20px;color:var(--orange-bright)">${valOrDash(c.avg_views)}</div>
          <div class="kpi-meta">Engaged: ${valOrDash(c.engaged_avg_views)}</div>
        </div>
        <div class="kpi-card" style="padding:12px 14px">
          <div class="kpi-label">Engagement</div>
          <div class="kpi-value" style="font-size:20px;color:var(--green)">${valOrDash(c.engagement)}</div>
          <div class="kpi-meta">Trend: ${valOrDash(c.trend)}</div>
        </div>
      </div>

      ${(() => {
        const engTier = engagementTier(c.engagement_pct);
        const benchViewsNum = parseAvgViewsNum(p.avg_views_course) || parseAvgViewsNum(c.avg_views);
        const rssAvg = snap && snap.avg_recent_views ? Number(snap.avg_recent_views) : null;
        const momentumPct = (rssAvg && benchViewsNum) ? Math.round(((rssAvg - benchViewsNum) / benchViewsNum) * 100) : null;
        const bestVid = snap && snap.best_recent_video ? snap.best_recent_video : null;
        const bp = resolveBenchmarkPricing(c, p);
        const q = state.quotes[c.id] || {};
        const actualQ = q.actual_creator_quote;
        const brandQ = q.brand_quote;
        const finalQ = q.final_locked_quote;
        const isLocked = Boolean(q.locked);
        const sellPrice = (finalQ !== null && finalQ !== undefined) ? finalQ : brandQ;
        const spreadDollars = (actualQ !== null && actualQ !== undefined && sellPrice !== null && sellPrice !== undefined) ? (sellPrice - actualQ) : null;
        const spreadPct = (spreadDollars !== null && sellPrice > 0) ? Math.round((spreadDollars / sellPrice) * 100) : null;
        const quoteBadge = isLocked
          ? `<span class="pill pill-green">FINAL QUOTE LOCKED ✓</span>`
          : ((actualQ != null || brandQ != null || finalQ != null)
            ? `<span class="pill pill-blue">ACTIVE QUOTE</span>`
            : (bp.autoFallback
              ? `<span class="pill pill-amber">AUTO-ESTIMATED · SHEET BLANK</span>`
              : `<span class="pill pill-amber">ESTIMATED · NOT A QUOTED RATE</span>`));

        return `
      <div class="drawer-section">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:10px">
          <div>
            <h4 style="margin:0">${snap && snap.view_series && snap.view_series.length >= 2 ? "Recent Upload Views Trend ($0 YouTube RSS)" : "Views Benchmark &amp; Engagement"}</h4>
            <div style="font-size:11px;color:var(--text-muted);margin-top:2px">
              ${snap && snap.view_series && snap.view_series.length >= 2
                ? "Comparing newest half of recent RSS uploads vs. prior half · dashed line = channel benchmark"
                : "Turn on $0 YouTube RSS above to plot live upload views, cadence &amp; momentum"}
            </div>
          </div>
          ${snap && snap.views_trend_pct !== null && snap.views_trend_pct !== undefined
            ? `<span class="pill ${snap.views_trend_pct >= 0 ? "pill-green" : "pill-red"}" title="Newest uploads avg vs. prior uploads avg from $0 YouTube RSS">${snap.views_trend_pct >= 0 ? "+" : ""}${snap.views_trend_pct}% recent vs. prior</span>`
            : ""}
        </div>

        ${snap && snap.view_series && snap.view_series.length >= 2 ? `
          <div class="rss-kpi-strip">
            <div class="rss-kpi">
              <div class="rk-lbl">Recent RSS Avg</div>
              <div class="rk-val">${fmtNum(rssAvg)}</div>
            </div>
            <div class="rss-kpi">
              <div class="rk-lbl">Best Recent Video</div>
              <div class="rk-val" style="color:var(--green)">${bestVid ? fmtNum(bestVid.views) : "–"}</div>
            </div>
            <div class="rss-kpi">
              <div class="rk-lbl">Upload Cadence</div>
              <div class="rk-val">${snap.upload_pace_days ? snap.upload_pace_days + "d" : "–"}</div>
            </div>
            <div class="rss-kpi">
              <div class="rk-lbl">vs. Channel Avg</div>
              <div class="rk-val" style="color:${momentumPct === null ? "var(--text)" : (momentumPct >= 0 ? "var(--green)" : "#f87171")}">
                ${momentumPct !== null ? (momentumPct >= 0 ? "+" : "") + momentumPct + "%" : "–"}
              </div>
            </div>
          </div>
        ` : ""}

        <div style="display:grid;grid-template-columns:1fr auto;gap:14px;align-items:center">
          <div class="spark-box" style="padding:10px 12px">
            ${snap && snap.view_series && snap.view_series.length >= 2
              ? svgInteractiveRssChart(snap.view_series, benchViewsNum, rssAvg)
              : `<div class="bar-list">
                  <div class="bar-row-head"><span class="bar-name">Avg Views</span><span class="bar-num">${valOrDash(c.avg_views)}</span></div>
                  <div class="bar-row-head"><span class="bar-name">Engaged Avg Views</span><span class="bar-num">${valOrDash(c.engaged_avg_views)}</span></div>
                  <div class="bar-row-head"><span class="bar-name">Benchmark Est. Avg Views</span><span class="bar-num">${valOrDash(bp.avg_views)}</span></div>
                  <div class="bar-row-head"><span class="bar-name">Stability / Pace</span><span class="bar-num">${valOrDash(c.stability)} · ${valOrDash(c.upload_pace)}</span></div>
                </div>`}
          </div>
          <div style="text-align:center;min-width:86px">
            ${svgRing(Math.min(100, (c.engagement_pct || 0) * 10), "#f16b20", 72, c.engagement_pct !== null && c.engagement_pct !== undefined ? c.engagement_pct.toFixed(1) + "%" : "–")}
            <div style="font-size:11px;color:var(--text-muted);margin-top:4px">Eng. ${valOrDash(c.engagement)}</div>
            <div style="margin-top:4px"><span class="pill ${engTier.cls}" style="font-size:10px;padding:2px 7px">${esc(engTier.label)}</span></div>
          </div>
        </div>
      </div>

      <div class="pricing-box">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap">
          <div>
            <strong style="font-size:13.5px;color:#fde68a">Deal Pricing &amp; Quote Pipeline</strong>
            <div class="internal-only" style="font-size:11px;color:var(--text-muted);margin-top:2px">Saved locally on your Mac · never written to Google Sheets</div>
          </div>
          ${quoteBadge}
        </div>

        <div class="quote-stages-grid">
          <div class="quote-stage-card">
            <div class="qs-step">STAGE 1 · IMA BENCHMARK EST.</div>
            <div class="qs-main">${valOrDash(bp.brand_est)}</div>
            <div class="qs-sub">Views basis: ${valOrDash(bp.avg_views)}</div>
            <div class="qs-sub internal-only">Creator Est: <strong>${valOrDash(bp.creator_est)}</strong></div>
          </div>

          <div class="quote-stage-card internal-only">
            <div class="qs-step">STAGE 2 · ACTUAL CREATOR QUOTE</div>
            <div class="qs-input-row">
              <span class="qs-dollar">$</span>
              <input type="number" min="0" step="50" id="q-actual" class="qs-input" placeholder="e.g. 1200" value="${actualQ != null ? esc(actualQ) : ""}" />
            </div>
            <div class="qs-sub">What creator quoted us</div>
          </div>

          <div class="quote-stage-card">
            <div class="qs-step">STAGE 3 · BRAND QUOTE</div>
            <div class="qs-input-row internal-only">
              <span class="qs-dollar">$</span>
              <input type="number" min="0" step="50" id="q-brand" class="qs-input" placeholder="e.g. 1800" value="${brandQ != null ? esc(brandQ) : ""}" />
            </div>
            <div class="qs-brand-only-val">${brandQ != null ? fmtUsd(brandQ) : valOrDash(bp.brand_est)}</div>
            <div class="qs-sub internal-only" id="q-margin-line">
              ${spreadDollars !== null
                ? `Spread: <strong style="color:${spreadDollars >= 0 ? "var(--green)" : "#f87171"}">${spreadDollars >= 0 ? "+" : ""}${fmtUsd(spreadDollars)} (${spreadPct}%)</strong>`
                : "Agency pitch to brand"}
            </div>
          </div>

          <div class="quote-stage-card ${isLocked ? "locked-card" : ""}">
            <div class="qs-step">STAGE 4 · FINAL LOCKED QUOTE</div>
            <div class="qs-input-row internal-only">
              <span class="qs-dollar">$</span>
              <input type="number" min="0" step="50" id="q-final" class="qs-input" placeholder="e.g. 1650" value="${finalQ != null ? esc(finalQ) : ""}" />
            </div>
            <div class="qs-brand-only-val">${finalQ != null ? fmtUsd(finalQ) : (brandQ != null ? fmtUsd(brandQ) : "TBD")}</div>
            <div class="qs-sub">${isLocked ? "Locked agreement ✓" : "Final agreed deal price"}</div>
          </div>
        </div>

        <div class="quote-actions internal-only">
          <input type="text" id="q-notes" class="qs-notes-input" placeholder="Deal note (e.g. 60s mid-roll + pinned link)…" value="${esc(q.notes || "")}" />
          <label class="qs-lock-toggle">
            <input type="checkbox" id="q-locked" ${isLocked ? "checked" : ""} />
            <span>Lock Deal</span>
          </label>
          <button class="btn btn-sm btn-primary" id="btn-save-quote" data-id="${esc(c.id)}">Save Quote</button>
        </div>

        ${bp.notes ? `<details class="internal-details internal-only"><summary>Estimation methodology</summary><div class="pricing-note">${esc(bp.notes)}</div></details>` : ""}
      </div>
        `;
      })()}

      <div class="drawer-section">
        <h4>Promoted &amp; Linked Brands (${linked.length}) — Click matched brands to jump</h4>
        ${linked.length ? `
          <div class="badge-cloud">
            ${linked.map(b => b.brand_id
              ? `<button class="link-badge" data-jump-brand="${esc(b.brand_id)}">${esc(b.name)}${b.spending_signal ? " · " + esc(b.spending_signal) : ""} →</button>`
              : `<span class="link-badge unlinked">${esc(b.name)}</span>`
            ).join("")}
          </div>
        ` : `<div style="color:var(--text-muted);font-size:12.5px">No promoted brands recorded yet.</div>`}
      </div>

      ${snap ? `
        <div class="drawer-section">
          <h4>YouTube RSS Tracker Snapshot (${snap.video_count || 0} recent uploads)</h4>
          <div class="kv-grid" style="margin-bottom:10px">
            <div class="kv-item"><div class="k">Recent Avg Views</div><div class="v">${fmtNum(snap.avg_recent_views)}</div></div>
            <div class="kv-item"><div class="k">Upload Pace</div><div class="v">${snap.upload_pace_days ? "Every " + snap.upload_pace_days + " days" : "–"}</div></div>
            <div class="kv-item"><div class="k">Latest Upload</div><div class="v">${valOrDash(snap.latest_upload)}</div></div>
            <div class="kv-item"><div class="k">Detected Sponsor Domains</div><div class="v">${snap.sponsor_domains && snap.sponsor_domains.length ? esc(snap.sponsor_domains.join(", ")) : "–"}</div></div>
          </div>
          ${(snap.videos || []).slice(0, 6).map(v => {
            const pctVsAvg = (snap.avg_recent_views && typeof v.views === "number")
              ? Math.round(((v.views - snap.avg_recent_views) / snap.avg_recent_views) * 100)
              : null;
            return `
            <div style="padding:8px 0;border-top:1px solid rgba(255,255,255,0.06);display:flex;justify-content:space-between;align-items:center;gap:10px;font-size:12.5px">
              <div style="min-width:0">
                <a href="${esc(v.link)}" target="_blank" rel="noopener" style="color:var(--text);font-weight:600;text-decoration:none">${esc(v.title)} ↗</a>
                <div style="font-size:11px;color:var(--text-muted);margin-top:2px">
                  ${esc((v.published || "").slice(0, 10))}${v.likes != null ? " · " + fmtNum(v.likes) + " likes" : ""}${v.sponsor_mentions && v.sponsor_mentions.length ? " · <span style='color:#fde68a'>Sponsor cue</span>" : ""}
                </div>
              </div>
              <div style="text-align:right;white-space:nowrap">
                <div style="font-weight:700;color:var(--orange-bright)">${fmtNum(v.views)} views</div>
                ${pctVsAvg !== null ? `<div style="font-size:10.5px;color:${pctVsAvg >= 0 ? "var(--green)" : "#f87171"}">${pctVsAvg >= 0 ? "+" : ""}${pctVsAvg}% vs avg</div>` : ""}
              </div>
            </div>
            `;
          }).join("")}
        </div>
      ` : ""}

      <div class="drawer-section">
        <h4>Complete Creator Profile (Creator Tracker)</h4>
        <div class="kv-grid">
          <div class="kv-item"><div class="k">Email</div><div class="v">${valOrDash(c.email)}</div></div>
          <div class="kv-item"><div class="k">Video / Alt Emails</div><div class="v">${valOrDash([c.video_email, c.alt_emails].filter(Boolean).join(" · "))}</div></div>
          <div class="kv-item"><div class="k">YouTube Channel ID</div><div class="v">${valOrDash(c.channel_id)}</div></div>
          <div class="kv-item"><div class="k">Niche / Sub-Niche</div><div class="v">${valOrDash([c.niche, c.sub_niche].filter(Boolean).join(" · "))}</div></div>
          <div class="kv-item"><div class="k">Bio Niche &amp; Tags</div><div class="v">${valOrDash([c.bio_niche, c.bio_niche_tags].filter(Boolean).join(" — "))}</div></div>
          <div class="kv-item"><div class="k">Promo Categories</div><div class="v">${valOrDash(c.promo_categories)}</div></div>
          <div class="kv-item"><div class="k">Country / Top Audience</div><div class="v">${valOrDash([c.country, c.top_audience_countries].filter(Boolean).join(" · "))}</div></div>
          <div class="kv-item"><div class="k">Upload Pace / Days Since</div><div class="v">${valOrDash(c.upload_pace)} · ${c.days_since_upload !== null && c.days_since_upload !== undefined ? c.days_since_upload + "d ago" : "–"}</div></div>
          <div class="kv-item"><div class="k">Avg Duration</div><div class="v">${valOrDash(c.avg_duration)}</div></div>
          <div class="kv-item"><div class="k">Managed / Decision Maker</div><div class="v">${valOrDash([c.managed, c.decision_maker].filter(Boolean).join(" · "))}</div></div>
          <div class="kv-item"><div class="k">Outreach Inbox / Touch #</div><div class="v">${valOrDash(c.inbox)} · Touch ${c.touch_num ?? "–"}</div></div>
          <div class="kv-item"><div class="k">Last Email / Next Follow-Up</div><div class="v">${valOrDash(c.last_email_date)} / ${valOrDash(c.next_followup_date)}</div></div>
          <div class="kv-item"><div class="k">Priority / Qual. Score</div><div class="v">${valOrDash(c.priority)} · ${c.score ?? "–"}</div></div>
          <div class="kv-item"><div class="k">Truth Status / Date Added</div><div class="v">${valOrDash(c.truth)} · ${valOrDash(c.date_added)}</div></div>
        </div>
        ${c.channel_bio ? `<div style="margin-top:12px;padding-top:10px;border-top:1px solid var(--border)"><div class="k" style="font-size:11px;color:var(--text-muted);text-transform:uppercase">Channel Bio</div><div style="font-size:12.5px;color:var(--text-soft);margin-top:4px">${esc(c.channel_bio)}</div></div>` : ""}
        ${c.notes ? `<div style="margin-top:10px"><div class="k" style="font-size:11px;color:var(--text-muted);text-transform:uppercase">Notes / Last Reply</div><div style="font-size:12.5px;color:var(--text-soft);margin-top:4px">${esc(c.notes)}</div></div>` : ""}
      </div>
    `;
  }

  function renderBrandDrawerHtml(b) {
    const reps = b.reps || [];
    const linked = b.linked_creators || [];
    const evs = b.evidence || [];

    return `
      <div class="drawer-top">
        <div>
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:6px">
            ${priorityPill(b.priority)}
            ${signalPill(b.spending_signal)}
            ${readinessPill(b.rep_readiness)}
            ${b.outreach_rank ? `<span class="pill">Rank: ${esc(b.outreach_rank)}</span>` : ""}
          </div>
          <h2 class="drawer-title">${esc(b.name)}</h2>
          <div style="display:flex;gap:12px;flex-wrap:wrap;font-size:12.5px">
            ${b.website_url ? `<a href="${esc(b.website_url)}" target="_blank" rel="noopener" style="color:var(--sky);text-decoration:none">${esc(b.website)} ↗</a>` : `<span style="color:var(--text-muted)">Website: –</span>`}
            ${b.category_group ? `<span style="color:var(--text-soft)">· ${esc(b.category_group)}</span>` : ""}
          </div>
        </div>
        <button class="btn btn-icon" id="btn-close-drawer" aria-label="Close">✕</button>
      </div>

      <div class="drawer-section">
        <h4>Linked Roster Creators (${linked.length}) — Click to open Creator Profile</h4>
        ${linked.length ? `
          <div class="badge-cloud">
            ${linked.map(cr => `
              <button class="link-badge" data-jump-creator="${esc(cr.creator_id)}">
                ${esc(cr.name)}${cr.avg_views ? " · " + esc(cr.avg_views) + " avg" : ""} →
              </button>
            `).join("")}
          </div>
        ` : `<div style="color:var(--text-muted);font-size:12.5px">No roster creators linked yet.</div>`}
      </div>

      <div class="drawer-section">
        <h4>Brand Overview &amp; Trade Fit</h4>
        <div class="kv-grid">
          <div class="kv-item"><div class="k">Category</div><div class="v">${valOrDash(b.category)}</div></div>
          <div class="kv-item"><div class="k">Category Group</div><div class="v">${valOrDash(b.category_group)}</div></div>
          <div class="kv-item"><div class="k">Products</div><div class="v">${valOrDash(b.products)}</div></div>
          <div class="kv-item"><div class="k">Creators Fit</div><div class="v">${valOrDash(b.creators_fit)}</div></div>
          <div class="kv-item"><div class="k">Universal Sponsor</div><div class="v">${valOrDash(b.universal)}</div></div>
          <div class="kv-item"><div class="k">Public / Marketing Inbox</div><div class="v">${valOrDash(b.public_email_route)}</div></div>
        </div>
        ${b.why_qualified ? `<div style="margin-top:12px;padding-top:10px;border-top:1px solid var(--border)"><div class="k" style="font-size:11px;color:var(--text-muted);text-transform:uppercase">Why Qualified</div><div style="font-size:12.5px;color:var(--text-soft);margin-top:4px">${esc(b.why_qualified)}</div></div>` : ""}
      </div>

      <div class="drawer-section">
        <h4>Verified &amp; Mapped Reps (${reps.length} in Contacts)</h4>
        ${reps.length ? `
          <div class="rep-list">
            ${reps.map(rep => `
              <div class="rep-card">
                <div class="rep-head">
                  <div>
                    <span class="rep-name">${valOrDash(rep.name)}</span>
                    <div class="rep-title">${valOrDash(rep.title)}</div>
                  </div>
                  <div style="display:flex;gap:6px;flex-wrap:wrap">
                    ${priorityPill(rep.priority)}
                    ${truthPill(rep.truth)}
                  </div>
                </div>
                <div class="rep-meta">
                  <span>Email: <strong style="color:var(--text)">${valOrDash(rep.email)}</strong></span>
                  ${rep.linkedin && rep.linkedin.startsWith("http") ? `<a href="${esc(rep.linkedin)}" target="_blank" rel="noopener">LinkedIn ↗</a>` : ""}
                  ${rep.source && rep.source.startsWith("http") ? `<a href="${esc(rep.source)}" target="_blank" rel="noopener">Source ↗</a>` : ""}
                  <span>Outreach: ${valOrDash(rep.outreach_status)}${rep.outreach_inbox ? " (" + esc(rep.outreach_inbox) + ")" : ""}</span>
                </div>
                ${rep.route ? `<details class="internal-details internal-only"><summary>Notes</summary><div class="rep-note-body">${esc(rep.route)}</div></details>` : ""}
              </div>
            `).join("")}
          </div>
        ` : `<div class="empty-box">No individual reps mapped in Contacts yet.</div>`}
      </div>

      ${evs.length ? `
        <div class="drawer-section">
          <h4>Sponsorship Evidence (Brands from Creators · ${evs.length})</h4>
          <div class="rep-list">
            ${evs.map(e => `
              <div class="rep-card">
                <div class="rep-head">
                  <span class="rep-name">${valOrDash(e.creator)}</span>
                  ${signalPill(e.spending_signal)}
                </div>
                <div class="rep-meta">
                  ${e.video_link ? `<a href="${esc(e.video_link)}" target="_blank" rel="noopener">${esc(e.video_title || "Watch Video")} ↗</a>` : `<span>${valOrDash(e.video_title)}</span>`}
                  <span>${valOrDash(e.evidence_type)}</span>
                  ${e.repeat_count ? `<span>Repeat ×${e.repeat_count}</span>` : ""}
                </div>
              </div>
            `).join("")}
          </div>
        </div>
      ` : ""}
    `;
  }

  async function toggleTrack(creatorId, forceState = null, doRefresh = false) {
    const c = (state.report.creators_catalog || []).find(x => x.id === creatorId);
    if (!c) return;
    const nextState = forceState !== null ? forceState : !c.tracked;
    state.busyTrack[creatorId] = true;
    if (state.drawer && state.drawer.id === creatorId) renderDrawer();
    try {
      const res = await fetch(`/api/creators/${encodeURIComponent(creatorId)}/track`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ tracked: nextState, channel_id: c.channel_id, name: c.name, refresh: doRefresh }),
      });
      const data = await res.json();
      if (data.ok) {
        c.tracked = nextState;
        if (data.entry && data.entry.snapshot) {
          c.rss_snapshot = data.entry.snapshot;
          c.rss_last_refreshed = data.entry.last_refreshed_at;
        }
        toast(nextState ? `Tracking ${c.name} ON ($0 YouTube RSS)` : `Tracking ${c.name} OFF`);
      }
    } catch (e) {
      toast("Failed to update tracking state");
    } finally {
      state.busyTrack[creatorId] = false;
      renderTab();
      if (state.drawer && state.drawer.id === creatorId) renderDrawer();
    }
  }

  async function refreshSingleRss(creatorId) {
    const c = (state.report.creators_catalog || []).find(x => x.id === creatorId);
    if (!c) return;
    state.busyTrack[creatorId] = true;
    renderDrawer();
    try {
      const res = await fetch("/api/creators/track/refresh", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ creator_id: creatorId, channel_id: c.channel_id, name: c.name }),
      });
      const data = await res.json();
      if (data.entry && data.entry.snapshot) {
        c.rss_snapshot = data.entry.snapshot;
        c.rss_last_refreshed = data.entry.last_refreshed_at;
        toast(`Refreshed ${c.name} (${data.entry.snapshot.video_count} videos via $0 RSS)`);
      } else {
        toast(data.entry && data.entry.error ? `RSS error: ${data.entry.error}` : "Could not refresh RSS");
      }
    } catch (e) {
      toast("RSS refresh request failed");
    } finally {
      state.busyTrack[creatorId] = false;
      renderDrawer();
    }
  }

  function bindDrawerEvents() {
    const closeBtn = $("#btn-close-drawer");
    if (closeBtn) closeBtn.onclick = closeDrawer;

    const trBtn = $("#drawer-track-toggle");
    if (trBtn) trBtn.onclick = () => toggleTrack(trBtn.dataset.id, null, false);

    const rfBtn = $("#drawer-refresh-rss");
    if (rfBtn) rfBtn.onclick = () => refreshSingleRss(rfBtn.dataset.id);

    $$("[data-jump-brand]", $("#profile-drawer")).forEach(el => {
      el.onclick = () => openDrawer("brand", el.dataset.jumpBrand);
    });
    $$("[data-jump-creator]", $("#profile-drawer")).forEach(el => {
      el.onclick = () => openDrawer("creator", el.dataset.jumpCreator);
    });

    // Interactive $0 RSS chart hover tooltip
    const chartWrap = $("#rss-chart-wrap");
    const tip = $("#rss-tooltip");
    if (chartWrap && tip) {
      $$(".rss-point-group", chartWrap).forEach(g => {
        g.addEventListener("mouseenter", () => {
          const likesStr = g.dataset.likes ? ` · ${g.dataset.likes} likes` : "";
          tip.innerHTML = `<div class="rt-title">${esc(g.dataset.title)}</div><div class="rt-meta">${esc(g.dataset.date)} · <strong>${esc(g.dataset.viewsExact)} views</strong> (${esc(g.dataset.pct)} vs avg)${likesStr}</div>`;
          tip.classList.remove("hidden");
        });
        g.addEventListener("mouseleave", () => tip.classList.add("hidden"));
      });
    }

    // Live margin preview + Save local 4-stage quote
    const saveQuoteBtn = $("#btn-save-quote");
    const qActualEl = $("#q-actual");
    const qBrandEl = $("#q-brand");
    const qFinalEl = $("#q-final");
    const qMarginLine = $("#q-margin-line");
    const updateLiveMargin = () => {
      if (!qMarginLine) return;
      const a = parseFloat(qActualEl && qActualEl.value);
      const b = parseFloat(qBrandEl && qBrandEl.value);
      const f = parseFloat(qFinalEl && qFinalEl.value);
      const sell = !Number.isNaN(f) ? f : b;
      if (!Number.isNaN(a) && !Number.isNaN(sell) && sell > 0) {
        const diff = sell - a;
        const pct = Math.round((diff / sell) * 100);
        qMarginLine.innerHTML = `Spread: <strong style="color:${diff >= 0 ? "var(--green)" : "#f87171"}">${diff >= 0 ? "+" : ""}${fmtUsd(diff)} (${pct}%)</strong>`;
      } else {
        qMarginLine.textContent = "Agency pitch to brand";
      }
    };
    [qActualEl, qBrandEl, qFinalEl].forEach(el => { if (el) el.addEventListener("input", updateLiveMargin); });

    if (saveQuoteBtn) {
      saveQuoteBtn.onclick = async () => {
        const cid = saveQuoteBtn.dataset.id;
        saveQuoteBtn.disabled = true;
        saveQuoteBtn.textContent = "Saving…";
        try {
          const payload = {
            actual_creator_quote: qActualEl ? qActualEl.value : null,
            brand_quote: qBrandEl ? qBrandEl.value : null,
            final_locked_quote: qFinalEl ? qFinalEl.value : null,
            locked: Boolean($("#q-locked") && $("#q-locked").checked),
            notes: $("#q-notes") ? $("#q-notes").value : "",
          };
          const res = await fetch(`/api/creators/${encodeURIComponent(cid)}/quote`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload),
          });
          const data = await res.json();
          if (data.ok && data.quote) {
            state.quotes[cid] = data.quote;
            toast("Deal quote saved locally (data-cache/)");
            renderDrawer();
          } else {
            toast("Could not save quote");
          }
        } catch (e) {
          toast("Quote save failed");
        }
      };
    }
  }

  function renderTab() {
    if (!state.report) return;
    $$(".tab-btn").forEach(btn => {
      const active = btn.dataset.tab === state.tab;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", String(active));
    });
    const main = $("#main-content");
    if (state.tab === "overview") main.innerHTML = renderOverview();
    else if (state.tab === "creators") main.innerHTML = renderCreators();
    else if (state.tab === "brands") main.innerHTML = renderBrands();
    else if (state.tab === "calendar") main.innerHTML = renderCalendar();
    else if (state.tab === "outreach") main.innerHTML = renderOutreachLab();
    bindTabEvents();
  }

  function bindTabEvents() {
    const main = $("#main-content");
    $$("[data-jump-tab]", main).forEach(el => {
      el.onclick = () => { state.tab = el.dataset.jumpTab; renderTab(); };
    });
    $$("[data-open-creator]", main).forEach(el => {
      el.onclick = () => openDrawer("creator", el.dataset.openCreator);
    });
    $$("[data-open-brand]", main).forEach(el => {
      el.onclick = () => openDrawer("brand", el.dataset.openBrand);
    });
    $$("[data-toggle-track]", main).forEach(el => {
      el.onclick = ev => { ev.stopPropagation(); toggleTrack(el.dataset.toggleTrack); };
    });
    $$("[data-cal-mode]", main).forEach(el => {
      el.onclick = () => { state.calMode = el.dataset.calMode; renderTab(); };
    });

    const bindInput = (id, obj, key) => {
      const el = $(id, main);
      if (!el) return;
      el.oninput = () => {
        obj[key] = el.value;
        const pos = el.selectionStart;
        renderTab();
        const again = $(id, main);
        if (again && el.tagName === "INPUT") {
          again.focus();
          if (pos !== null) again.setSelectionRange(pos, pos);
        }
      };
      if (el.tagName === "SELECT") {
        el.onchange = () => { obj[key] = el.value; renderTab(); };
      }
    };
    bindInput("#cr-search", state.creatorFilters, "q");
    bindInput("#cr-vertical", state.creatorFilters, "vertical");
    bindInput("#cr-subniche", state.creatorFilters, "subNiche");
    bindInput("#cr-tier", state.creatorFilters, "tier");
    bindInput("#cr-country", state.creatorFilters, "country");
    bindInput("#cr-tracked", state.creatorFilters, "tracked");
    bindInput("#cr-sort", state.creatorFilters, "sort");

    bindInput("#br-search", state.brandFilters, "q");
    bindInput("#br-group", state.brandFilters, "group");
    bindInput("#br-signal", state.brandFilters, "signal");
    bindInput("#br-readiness", state.brandFilters, "readiness");
    bindInput("#br-priority", state.brandFilters, "priority");
    bindInput("#br-sort", state.brandFilters, "sort");
  }

  function renderSettingsModal() {
    const st = state.status || {};
    const srcs = st.sources || {};
    $("#settings-body").innerHTML = `
      <div class="rep-list">
        ${Object.entries(srcs).map(([k, v]) => `
          <div class="rep-card">
            <div class="rep-head">
              <span class="rep-name">${esc(v.name || k)}</span>
              <span class="pill ${v.state === "connected" ? "pill-green" : "pill-amber"}">${esc(v.state || "–")}</span>
            </div>
            <div style="font-size:12px;color:var(--text-soft)">${esc(v.detail || "–")}</div>
          </div>
        `).join("")}
      </div>
      <div style="margin-top:14px;font-size:12px;color:var(--text-muted)">
        Read-only Google Sheets mode · Zero writes to Creator Tracker or Brand Contacts Dashboard.
      </div>
    `;
  }

  $$(".tab-btn").forEach(btn => {
    btn.onclick = () => {
      state.tab = btn.dataset.tab;
      renderTab();
    };
  });

  $("#drawer-backdrop").onclick = closeDrawer;
  document.addEventListener("keydown", e => {
    if (e.key === "Escape") {
      closeDrawer();
      $("#settings-modal").classList.add("hidden");
    }
  });

  $("#btn-sync").onclick = async () => {
    const btn = $("#btn-sync");
    btn.disabled = true;
    btn.textContent = "Syncing…";
    try {
      await fetch("/api/refresh?force=true", { method: "POST" });
      await loadAll();
      toast("Command Center refreshed from cache/sheets");
    } catch (e) {
      toast("Sync failed");
    } finally {
      btn.disabled = false;
      btn.textContent = "Sync Sheets";
    }
  };

  $("#btn-refresh-rss").onclick = async () => {
    const btn = $("#btn-refresh-rss");
    btn.disabled = true;
    try {
      const res = await fetch("/api/creators/track/refresh", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ stale_only: false }),
      });
      const data = await res.json();
      await loadAll();
      toast(`RSS refresh complete: ${(data.refreshed || []).length} updated ($0 cost)`);
    } catch (e) {
      toast("RSS refresh failed");
    } finally {
      btn.disabled = false;
    }
  };

  $("#btn-settings").onclick = () => {
    renderSettingsModal();
    $("#settings-modal").classList.remove("hidden");
  };
  $("#btn-close-settings").onclick = () => $("#settings-modal").classList.add("hidden");
  $("#settings-modal").onclick = e => { if (e.target.id === "settings-modal") $("#settings-modal").classList.add("hidden"); };

  loadAll().catch(err => {
    $("#main-content").innerHTML = `<div class="empty-box">Failed to load dashboard data: ${esc(err.message)}</div>`;
  });
})();


// Brand Screenshot Mode toggle (hides internal margin & audit notes for clean brand-facing screenshots)
(function initBrandScreenshotMode() {
  const btn = document.getElementById("btn-brand-mode");
  if (!btn) return;
  const apply = (on) => {
    document.body.classList.toggle("brand-screenshot-mode", on);
    btn.classList.toggle("active-brand-mode", on);
    btn.setAttribute("aria-pressed", on ? "true" : "false");
    btn.textContent = on ? "Brand View: ON" : "Brand View";
  };
  btn.addEventListener("click", () => {
    apply(!document.body.classList.contains("brand-screenshot-mode"));
  });
})();
