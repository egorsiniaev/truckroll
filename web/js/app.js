// Wires the live stream to the scene, header, incident feed and panel.
import { esc, post, renderControls, renderKpi, renderSite, renderSlo, renderStation } from "./panel.js";
import { buildScene, contentBox, screenPos, updateScene } from "./scene.js";

const NB = " ";
const svg = document.getElementById("scene");
const live = document.getElementById("live");
const details = document.getElementById("details");
const controls = document.getElementById("controls");
const feedBox = document.getElementById("feed-box");
let meta = null;
let snapshot = null;
let selected = null;
let builtFor = "";
let holdUntil = 0; // pause panel re-render while the user drags a slider
let activeTab = "details"; // "#controls" in the URL opens the control panel
let expanded = null; // incident id whose timeline is open
let showLog = false;

function selectionFromHash() {
  const m = location.hash.match(/^#(site|station)=(.+)$/);
  return m ? { type: m[1], id: decodeURIComponent(m[2]) } : null;
}
selected = selectionFromHash();
if (location.hash === "#controls") activeTab = "controls";
window.addEventListener("hashchange", () => { selected = selectionFromHash(); render(); });

const ctx = {
  select(sel) {
    selected = sel;
    history.replaceState(null, "", `${location.search}#${sel.type}=${encodeURIComponent(sel.id)}`);
    switchTab("details");
    render();
  },
  hold() { holdUntil = Date.now() + 8000; },
  release() { holdUntil = 0; },
};

function switchTab(tab) {
  activeTab = tab;
  document.querySelectorAll(".tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
  details.hidden = tab !== "details";
  controls.hidden = tab !== "controls";
}
document.querySelectorAll(".tabs button").forEach((b) => { b.onclick = () => { switchTab(b.dataset.tab); render(); }; });

// Pan and zoom: drag the map, wheel or buttons to zoom. A drag never counts as a click.
// Wide screens leave room at the top for the incidents strip; narrow ones show incidents below the map.
// Phones fit the map to its content: small, centred, full width.
const NARROW = matchMedia("(max-width: 1100px)");
const PHONE = matchMedia("(max-width: 700px)");
function homeView() {
  if (PHONE.matches) {
    const b = contentBox(svg);
    if (b) {
      // Weather text arrives after the build, so leave room for it on the right.
      const pad = 12, right = 70;
      const v = { x: b.x - pad, y: b.y - pad, w: b.w + 2 * pad + right, h: b.h + 2 * pad };
      svg.style.aspectRatio = `${v.w} / ${v.h}`;
      return v;
    }
  }
  svg.style.aspectRatio = "";
  return NARROW.matches ? { x: -800, y: -520, w: 1600, h: 1000 } : { x: -800, y: -700, w: 1600, h: 1180 };
}
let vb = homeView();
const applyView = () => { svg.setAttribute("viewBox", `${vb.x} ${vb.y} ${vb.w} ${vb.h}`); renderCallouts(); };
applyView();
const unitsPerPx = () => Math.max(vb.w / svg.clientWidth, vb.h / svg.clientHeight);
let drag = null;
let suppressClick = false;
// Pinch: two fingers on the map zoom around their midpoint.
const touches = new Map();
let pinch = null;
const svgPoint = (x, y) => new DOMPoint(x, y).matrixTransform(svg.getScreenCTM().inverse());
svg.addEventListener("pointerdown", (e) => {
  if (e.pointerType === "touch") touches.set(e.pointerId, { x: e.clientX, y: e.clientY });
  if (touches.size === 2) {
    const [a, b] = [...touches.values()];
    stopEasing();
    pinch = { d: Math.hypot(a.x - b.x, a.y - b.y), vb: { ...vb }, mid: svgPoint((a.x + b.x) / 2, (a.y + b.y) / 2) };
    drag = null;
    suppressClick = true;
    return;
  }
  stopEasing();
  drag = { x: e.clientX, y: e.clientY, vb: { ...vb }, moved: false };
});
window.addEventListener("pointermove", (e) => {
  if (pinch && touches.has(e.pointerId)) {
    touches.set(e.pointerId, { x: e.clientX, y: e.clientY });
    const [a, b] = [...touches.values()];
    const d = Math.hypot(a.x - b.x, a.y - b.y);
    if (d < 10) return;
    vb = { ...pinch.vb };
    zoom(pinch.d / d, pinch.mid.x, pinch.mid.y, true);
    return;
  }
  if (!drag) return;
  const dx = e.clientX - drag.x;
  const dy = e.clientY - drag.y;
  if (!drag.moved && Math.hypot(dx, dy) < 4) return;
  drag.moved = true;
  svg.classList.add("dragging");
  const k = unitsPerPx();
  vb = { ...vb, x: drag.vb.x - dx * k, y: drag.vb.y - dy * k };
  applyView();
});
NARROW.addEventListener("change", () => { vb = homeView(); applyView(); });
PHONE.addEventListener("change", () => { placeLegend(); vb = homeView(); applyView(); });
// A vertical swipe on a phone scrolls the page: the browser cancels the pointer, so drop the drag.
const endTouch = (e) => { touches.delete(e.pointerId); if (touches.size < 2) pinch = null; };
window.addEventListener("pointercancel", (e) => { endTouch(e); drag = null; svg.classList.remove("dragging"); });
window.addEventListener("pointerup", (e) => {
  endTouch(e);
  if (drag?.moved) suppressClick = true;
  drag = null;
  svg.classList.remove("dragging");
});
svg.addEventListener("click", (e) => { if (suppressClick) { e.stopPropagation(); e.preventDefault(); suppressClick = false; } }, true);
// A click on empty map clears the selection.
svg.addEventListener("click", (e) => {
  if (e.target.closest(".site, .station, .label-card")) return;
  if (!selected) return;
  selected = null;
  history.replaceState(null, "", location.search || location.pathname);
  render();
});
// Clicking a KPI chip explains it.
document.querySelectorAll(".kpi").forEach((k) => {
  k.classList.add("clickable");
  k.onclick = () => { selected = { type: "kpi", id: k.dataset.kpi }; switchTab("details"); render(); };
});
// Smooth zoom: wheel, buttons and reset set a goal and the view eases toward it; drag and pinch follow directly.
const REDUCED_MOTION = matchMedia("(prefers-reduced-motion: reduce)");
const EASE_MS = 50;  // time constant: about 3x this to settle
let goal = null;
let easing = 0;
function stepView(t, last) {
  if (!goal) { easing = 0; return; }
  const k = 1 - Math.exp(-(t - last) / EASE_MS);
  vb = { x: vb.x + (goal.x - vb.x) * k, y: vb.y + (goal.y - vb.y) * k, w: vb.w + (goal.w - vb.w) * k, h: vb.h + (goal.h - vb.h) * k };
  if (Math.abs(vb.w - goal.w) < 0.5 && Math.abs(vb.x - goal.x) < 0.5 && Math.abs(vb.y - goal.y) < 0.5) { vb = goal; goal = null; }
  applyView();
  easing = requestAnimationFrame((now) => stepView(now, t));
}
function moveTo(target, immediate = false) {
  if (immediate || REDUCED_MOTION.matches) { goal = null; cancelAnimationFrame(easing); easing = 0; vb = target; applyView(); return; }
  goal = target;
  if (!easing) easing = requestAnimationFrame((t) => stepView(t, t - 16));
}
function stopEasing() { goal = null; cancelAnimationFrame(easing); easing = 0; }
function zoom(factor, cx, cy, immediate = false) {
  const base = immediate ? vb : goal ?? vb;  // repeated clicks and wheel ticks add up
  const w = Math.min(4000, Math.max(400, base.w * factor));
  const h = w * (base.h / base.w);
  const px = cx ?? base.x + base.w / 2;
  const py = cy ?? base.y + base.h / 2;
  moveTo({ x: px - (px - base.x) * (w / base.w), y: py - (py - base.y) * (h / base.h), w, h }, immediate);
}
svg.addEventListener("wheel", (e) => {
  e.preventDefault();
  const pt = new DOMPoint(e.clientX, e.clientY).matrixTransform(svg.getScreenCTM().inverse());
  // Proportional to the scroll: trackpads send many small deltas, mouse wheels a few big ones.
  const px = e.deltaY * (e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? 400 : 1);
  zoom(Math.min(1.4, Math.max(0.7, Math.exp(px * 0.002))), pt.x, pt.y);
}, { passive: false });
document.getElementById("zoom-in").onclick = () => zoom(1 / 1.35);
document.getElementById("zoom-out").onclick = () => zoom(1.35);
document.getElementById("zoom-home").onclick = () => moveTo(homeView());

// Incidents panel: collapsed state survives reloads. On phones it's a bottom sheet, collapsed by default.
const feedKey = () => (PHONE.matches ? "feedCollapsedPhone" : "feedCollapsed");
const feedDefault = () => (PHONE.matches ? "1" : "0");
feedBox.classList.toggle("collapsed", (localStorage.getItem(feedKey()) ?? feedDefault()) === "1");
function placeLegend() {
  feedBox.classList.toggle("collapsed", (localStorage.getItem(feedKey()) ?? feedDefault()) === "1");
}
placeLegend();
// Keep the page's last content clear of the bottom sheet.
new ResizeObserver(() => {
  document.body.style.paddingBottom = PHONE.matches ? `${feedBox.offsetHeight + 8}px` : "";
}).observe(feedBox);
document.getElementById("feed-toggle").onclick = () => {
  const collapsed = feedBox.classList.toggle("collapsed");
  localStorage.setItem(feedKey(), collapsed ? "1" : "0");
  document.getElementById("feed-toggle").setAttribute("aria-expanded", String(!collapsed));
};
document.getElementById("log-toggle").onclick = (e) => {
  showLog = !showLog;
  e.target.textContent = showLog ? "Hide raw log" : "Show raw log";
  document.getElementById("log").hidden = !showLog;
  renderFeed();
};

function setKpi(name, ratio, text, alarm = false) {
  const k = document.querySelector(`.kpi[data-kpi="${name}"]`);
  const len = 2 * Math.PI * 18;
  const r = Math.max(0, Math.min(1, ratio ?? 0));
  k.querySelector(".value").style.strokeDasharray = `${(r * len).toFixed(1)} ${len.toFixed(1)}`;
  k.querySelector("b").textContent = text;
  k.classList.toggle("alarm", alarm);
}

const PHASE_LABEL = { morning: "Morning", day: "Day", evening: "Evening", night: "Night" };
const forcedPhase = new URLSearchParams(location.search).get("phase"); // preview a phase: ?phase=night

function renderHeader() {
  const k = snapshot.kpis;
  const capTotal = snapshot.sites.reduce((a, s) => a + s.cap_w, 0);
  const up = k.uptime_today;
  setKpi("availability", up, up == null ? "–" : `${(up * 100).toFixed(up < 0.995 ? 1 : 2)}%`, (up ?? 1) < 0.97);
  setKpi("charging", k.connectors_total ? k.charging / k.connectors_total : 0, `${k.charging}/${k.connectors_total}`);
  setKpi("queue", Math.min(1, (k.queue ?? 0) / 10), `${k.queue ?? 0}`, (k.queue ?? 0) >= 5);
  const load = capTotal ? k.power_w / capTotal : 0;
  setKpi("power", load, `${(k.power_w / 1000).toFixed(0)}${NB}kW`);
  document.querySelector('.kpi[data-kpi="power"]').dataset.load = load >= 0.7 ? "high" : load >= 0.3 ? "mid" : "low";
  const money = snapshot.economics?.fleet;
  if (money) setKpi("margin", money.revenue_eur ? Math.max(0, money.margin_eur / money.revenue_eur) : 0, `€${money.margin_eur.toFixed(0)}`, money.margin_eur < 0);
  const p = snapshot.prices || {};
  setKpi("price", p.available ? p.rank : 0, p.available ? `€${p.now_eur_mwh.toFixed(0)}/MWh` : "–", !!p.expensive);
  const open = (snapshot.incidents || []).filter((i) => i.status === "open").length;
  const asks = snapshot.decisions?.pending?.length ?? 0;
  setKpi("incidents", Math.min(1, open / 5), asks ? `${open} · ${asks} ask${asks > 1 ? "" : "s"} you` : `${open}`, open > 0 || asks > 0);

  const d = snapshot.daylight;
  if (d) {
    const phase = forcedPhase || d.phase;
    document.body.className = `phase-${phase}`;
    const sun = phase === "night" || phase === "morning" ? (d.sunrise ? `sunrise ${d.sunrise}` : "") : (d.sunset ? `sunset ${d.sunset}` : "");
    document.getElementById("clock").innerHTML = `${esc(d.date)}, ${esc(d.local_time)} Amsterdam <span class="phase-pill">${PHASE_LABEL[phase] ?? phase}${sun ? ` · ${esc(sun)}` : ""}</span>`;
  }
  const errs = Object.keys(snapshot.upstream_errors || {});
  if (outdated) {
    live.className = "live err reload";
    live.textContent = "new version: click to reload";
    live.onclick = () => location.reload();
  } else {
    live.className = `live ${errs.length ? "err" : "ok"}`;
    live.textContent = errs.length ? `degraded: ${errs.join(", ")}` : "live";
  }
  renderScenario(snapshot);
  if (snapshot.grafana_url) document.getElementById("grafana").href = snapshot.grafana_url;
}

const fmtTime = (iso) => new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
function renderScenario(snapshot) {
  const box = document.getElementById("scenario");
  const run = snapshot.scenario?.running;
  const auto = snapshot.autopilot;
  box.classList.toggle("on", !!run);
  if (!run) {
    const next = !auto?.enabled ? "random scenarios are off"
      : auto.next_in_s != null ? `next random one in${NB}~${dur(Math.round(auto.next_in_s))}` : "random scenarios are on";
    box.innerHTML = `<span class="label">Scenario</span> <span class="muted">none running · ${next}</span>`;
    return;
  }
  const pct = Math.min(100, Math.round((100 * run.elapsed_s) / run.duration_s));
  const where = (run.stations?.length ? run.stations : run.sites ?? []).join(", ");
  const step = run.steps_done?.at(-1);
  box.innerHTML = `<div class="row"><span class="label">Scenario</span><b>${run.icon ?? ""} ${esc(run.title)}</b>
      <small>${dur(Math.round(run.elapsed_s))} of${NB}${dur(run.duration_s)}</small></div>
    <div class="bar"><i style="width:${pct}%"></i></div>
    ${where ? `<p class="muted">${esc(where)}${step ? ` · ${esc(step)}` : ""}</p>` : ""}`;
}

const ACTOR = { system: "", "auto-rule": "auto rule", operator: "operator", scenario: "scenario", agent: "AI agent", technician: "technician" };
const STEP = { detected: "What", response: "Response", update: "Update", recovered: "Recovered", triage: "Agent", decision: "Asks" };

function questionHtml(d, compact = false) {
  const def = d.default === "approve" ? "yes" : "no";
  return `<div class="q-text"><b>${esc(d.question)}</b>${compact ? "" : ` <span class="muted">${esc(d.why)}</span>`}</div>
    <div class="q-actions"><button class="mini primary" data-dec="${esc(d.id)}" data-choice="approve">Approve</button>
    <button class="mini" data-dec="${esc(d.id)}" data-choice="reject">Reject</button>
    <span class="q-clock" title="No answer means ${def}">${d.seconds_left}${NB}s → ${def}</span></div>`;
}

function wireDecisionButtons(root) {
  root.querySelectorAll("[data-dec]").forEach((b) => {
    b.onclick = (e) => { e.stopPropagation(); post(`/api/decisions/${b.dataset.dec}`, { choice: b.dataset.choice }, b); };
  });
}

const MAX_FILING_REMINDERS = 2; // the rest are one click away on the reports page

function renderQuestions() {
  if (userBusy(feedBox)) return;
  const pending = snapshot.decisions?.pending ?? [];
  const list = document.getElementById("questions");
  const due = snapshot.filings_due ?? [];
  const filing = (f) => `<li class="question filing"><a href="/reports.html?filing=${encodeURIComponent(f.id)}">
    <b>${esc(f.regime)} ${esc(f.stage.replace(/ \(.*\)/, "").toLowerCase())} ${f.left_h < 0 ? `overdue by${NB}${Math.round(-f.left_h)}${NB}h` : `due in${NB}${f.left_h < 1 ? "<1" : Math.round(f.left_h)}${NB}h`}</b>
    <span>${esc(f.title)}: prepare and&nbsp;file it →</span></a></li>`;
  list.innerHTML = (pending.length || due.length ? `<li class="q-head">Waiting for you</li>` : "")
    + due.slice(0, MAX_FILING_REMINDERS).map(filing).join("")
    + (due.length > MAX_FILING_REMINDERS ? `<li class="question filing more"><a href="/reports.html">+${due.length - MAX_FILING_REMINDERS} more filings due →</a></li>` : "")
    + pending.map((d) => `<li class="question">${questionHtml(d)}</li>`).join("");
  wireDecisionButtons(list);
}

function renderCallouts() {
  const box = document.getElementById("callouts");
  if (!box || !snapshot) return;
  const stage = box.parentElement.getBoundingClientRect();
  const pending = (snapshot.decisions?.pending ?? []).slice(0, 4);
  box.innerHTML = pending.map((d) => {
    const station = d.stations?.length === 1 ? d.stations[0] : null;
    const pos = station ? screenPos(svg, "station", station) : screenPos(svg, "site", d.site === "ALL" ? snapshot.sites[0]?.code : d.site);
    if (!pos) return "";
    return `<div class="callout" style="left:${(pos.x - stage.left).toFixed(0)}px;top:${(pos.y - stage.top).toFixed(0)}px">${questionHtml(d, true)}</div>`;
  }).join("");
  wireDecisionButtons(box);
}

const clockIn = (s) => new Date(Date.now() + s * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
const dur = (s) => (s == null ? "–" : s >= 3600 ? `${Math.floor(s / 3600)}${NB}h ${Math.round((s % 3600) / 60)}${NB}min` : s >= 60 ? `${Math.round(s / 60)}${NB}min` : `${s}${NB}s`);

const hm = (iso) => new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
const billing = (i) => !i.billing ? "" : i.billing.released ? ` · billing released ${hm(i.billing.released)}`
  : ` · billing on hold since ${hm(i.billing.held_since)}`;

function incidentAge(i) {
  if (i.status === "recovered") return `fixed in ${dur(i.ttr_s)}${billing(i)}`;
  // The ETA's basis goes in a tooltip: it's the long part and rarely what you scan for.
  const eta = i.eta?.in_s != null ? ` · <span title="${esc(i.eta.basis)}">fix ~${clockIn(i.eta.in_s)}</span>` : i.eta ? ` · ${esc(i.eta.basis)}` : "";
  return `${i.status === "monitoring" ? "watching · " : ""}${dur(i.age_s)} open${eta}${billing(i)}`;
}

function metricsLine(i) {
  const m = i.metrics || {};
  const ack = m.tta_s == null ? "nobody (defaults)" : dur(m.tta_s);
  const res = m.ttr_s == null ? (i.status === "recovered" ? "–" : "still open") : dur(m.ttr_s);
  return `<li class="metrics-line"><b>Times</b><span>detect ${dur(m.ttd_s)} · acknowledge ${ack} · mitigate ${dur(m.ttm_s)} · resolve ${res}${m.field_visit ? " · with a field visit" : ""}</span></li>`;
}

function renderFeed() {
  if (userBusy(feedBox)) return;
  const incidents = snapshot.incidents || [];
  const open = incidents.filter((i) => i.status === "open");
  const watching = incidents.filter((i) => i.status === "monitoring");
  const parts = [open.length && `${open.length} open`, watching.length && `${watching.length} monitoring`].filter(Boolean);
  document.getElementById("feed-summary").textContent = parts.length ? parts.join(", ") : incidents.length ? "all recovered" : "";
  const list = document.getElementById("incidents");
  if (!incidents.length) {
    list.innerHTML = `<li class="muted">No incidents yet. Random scenarios start one every 5 to&nbsp;10&nbsp;minutes.</li>`;
  } else {
    // One line per incident: what, the chain of steps, how long. Click a line for the full timeline.
    list.innerHTML = incidents.slice(0, 12).map((i) => {
      const chain = i.timeline.map((t) => `<span class="step ${t.type}">${esc(t.short ?? t.type)}</span>`).join('<span class="arrow">→</span>');
      const steps = expanded === i.id ? `<ol class="steps">${metricsLine(i)}${i.timeline.map((t) => `<li class="${t.type}" title="${esc(t.text)}">
          <time>${fmtTime(t.time)}</time><b>${STEP[t.type] ?? t.type}</b><span>${esc(t.text)}</span><em>${ACTOR[t.actor] ?? ""}</em></li>`).join("")}</ol>` : "";
      return `<li class="inc-row ${i.severity} ${i.status} ${expanded === i.id ? "open expanded" : ""}" data-inc="${esc(i.id)}">
        <div class="line"><i class="sev"></i><time class="opened">${new Date(i.opened).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</time><span class="what"><b class="title">${esc(i.title)}</b><span class="chain">${chain}</span></span><small>${incidentAge(i)}</small></div>${steps}</li>`;
    }).join("");
    list.querySelectorAll("[data-inc] > .line").forEach((line) => {
      line.onclick = () => {
        const inc = incidents.find((x) => x.id === line.parentElement.dataset.inc);
        expanded = expanded === inc.id ? null : inc.id;
        if (inc.stations.length === 1) ctx.select({ type: "station", id: inc.stations[0] });
        else ctx.select({ type: "site", id: inc.site });
        // The list is short (filing reminders sit above it): bring the opened timeline into view. Not smooth: the next
        // redraw would cut a smooth scroll short.
        if (expanded) requestAnimationFrame(() => list.querySelector(".inc-row.expanded")?.scrollIntoView({ block: "start" }));
      };
    });
  }
  if (showLog) {
    document.getElementById("log").innerHTML = (snapshot.events || []).slice(0, 40).map((e) =>
      `<li><time>${fmtTime(e.time)}</time><span><b>${esc(e.station || e.site || "")}</b> ${esc(e.text)}</span></li>`).join("");
  }
}

// Redrawing would drop a text selection or close an open dropdown: wait until the user is done.
function userBusy(el) {
  const a = document.activeElement;
  if (a && el.contains(a) && /^(SELECT|INPUT|TEXTAREA)$/.test(a.tagName)) return true;
  const sel = getSelection();
  return !!(sel && !sel.isCollapsed && sel.rangeCount && el.contains(sel.anchorNode));
}
const controlsBusy = () => userBusy(controls);
// A redraw rebuilds dropdowns at their first option; put back what the user picked.
function keepChoices(el, draw) {
  const picked = [...el.querySelectorAll("select[id]")].map((s) => [s.id, s.value]);
  draw();
  for (const [id, value] of picked) {
    const s = el.querySelector(`#${CSS.escape(id)}`);
    if (s && [...s.options].some((o) => o.value === value)) s.value = value;
  }
}

function renderPanel() {
  if (Date.now() < holdUntil) return;
  if (activeTab === "controls") { if (!controlsBusy()) keepChoices(controls, () => renderControls(controls, snapshot, meta)); return; }
  if (userBusy(details)) return;
  keepChoices(details, renderDetails);
}

function renderDetails() {
  if (!selected) { renderSlo(details, snapshot); return; }
  if (selected.type === "kpi") { renderKpi(details, selected.id, snapshot); return; }
  if (selected.type === "site") {
    const site = snapshot.sites.find((s) => s.code === selected.id);
    if (site) renderSite(details, site, snapshot, ctx);
  } else {
    const st = snapshot.stations.find((s) => s.id === selected.id);
    const site = st && meta.sites.find((s) => s.code === st.site);
    if (st) renderStation(details, st, site, meta, snapshot, ctx);
  }
}

function render() {
  if (!snapshot) return;
  const key = snapshot.stations.map((s) => s.id).join(",");
  if (key && key !== builtFor) {
    buildScene(svg, meta.sites, snapshot.stations, ctx.select);
    builtFor = key;
    vb = homeView();
    applyView();
  }
  updateScene(snapshot, selected);
  renderHeader();
  renderQuestions();
  renderFeed();
  renderCallouts();
  renderPanel();
}

// "While you were away": a handover when the operator comes back after more than 5 minutes.
const AWAY_MS = 5 * 60 * 1000;
function markVisit() { localStorage.setItem("lastVisit", new Date().toISOString()); }
setInterval(() => { if (document.visibilityState === "visible") markVisit(); }, 60_000);
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "hidden") markVisit(); });

function marginParts(p) {
  if (!p || p.sales_eur == null) return "";
  const e = (v) => `€${Math.round(Math.abs(v ?? 0)).toLocaleString()}`;
  return `<ul class="ho-parts">
    <li><span>Charging sales</span><span>${e(p.sales_eur)}</span></li>
    <li><span>Grid energy</span><span>−${e(p.energy_eur)}</span></li>
    <li><span>Technician visits (${p.visits}${NB}×${NB}€150)</span><span>−${e(p.visits_eur)}</span></li>
    <li class="muted"><span>Sales lost to${NB}incidents and${NB}queues, not in${NB}the${NB}margin</span><span>${e(p.lost_eur)}</span></li></ul>`;
}

async function showHandover() {
  const last = localStorage.getItem("lastVisit");
  markVisit();
  if (!last || Date.now() - new Date(last).getTime() < AWAY_MS || new URLSearchParams(location.search).has("static")) return;
  const res = await fetch(`/api/summary?since=${encodeURIComponent(last)}`).catch(() => null);
  if (!res?.ok) return;
  const { facts: f, ai } = await res.json();
  const box = document.getElementById("handover");
  const since = new Date(f.since).toLocaleString([], { weekday: "short", hour: "2-digit", minute: "2-digit" });
  const words = (k) => esc(String(k).replaceAll("_", " ").replaceAll("-", " "));
  const chips = (o) => Object.entries(o).sort((a, b) => b[1] - a[1])
    .map(([k, v]) => `<span class="ho-chip">${words(k)} <b>${v}</b></span>`).join("");
  const margin = f.margin_today_eur;
  const marginText = margin == null ? "–" : `${margin < 0 ? "−" : ""}€${Math.abs(margin).toFixed(0)}`;
  const tile = (value, label, cls = "", extra = "") =>
    `<div class="ho-tile ${cls}"><b>${value}</b><span>${label}</span>${extra}</div>`;
  const section = (title, body) => `<section class="ho-sec"><h4>${title}</h4>${body}</section>`;
  box.innerHTML = `<div class="handover-card" role="dialog" aria-labelledby="ho-title">
    <header class="ho-head">
      <div><h3 id="ho-title">While you were away</h3><p class="muted">since ${esc(since)}</p></div>
      <button class="act primary" id="handover-close">Got it</button>
    </header>
    ${ai?.length ? `<div class="ho-ai"><span class="ho-badge">AI summary</span>
      <ul>${ai.map((b) => `<li>${esc(b)}</li>`).join("")}</ul></div>` : ""}
    <div class="ho-tiles">
      ${tile(f.incidents_opened, "incidents opened")}
      ${tile(f.incidents_resolved, "resolved", "ok")}
      ${tile(f.decisions_by_default, `decisions went to${NB}the${NB}default${f.decisions_by_you ? ` · ${f.decisions_by_you} answered by${NB}a${NB}person` : ""}`, f.decisions_by_default && !f.decisions_by_you ? "warn" : "")}
      ${tile(marginText, "margin today", margin < 0 ? "bad" : "ok", marginParts(f.margin_parts))}
      ${Object.keys(f.opened_by_kind).length ? `<div class="ho-chips ho-kinds">${chips(f.opened_by_kind)}</div>` : ""}
    </div>
    ${f.waiting_for_you.length ? section("Waiting for you", `<ul class="ho-list">${f.waiting_for_you.map((q) => `<li>${esc(q)}</li>`).join("")}</ul>`) : ""}
    ${f.still_open.length ? section("Still open", `<ul class="ho-list">${f.still_open.map((i) =>
      `<li><span>${esc(i.title)}</span><span class="ho-eta">${esc(i.eta ?? i.status)}</span></li>`).join("")}</ul>`) : ""}
    ${f.slos_missed.length ? section("Service levels missed today", `<div class="ho-chips">${f.slos_missed.map((x) => `<span class="ho-chip bad">${esc(x)}</span>`).join("")}</div>`) : ""}
    ${section("Scenarios run", `<div class="ho-chips">${chips(f.scenarios_run) || '<span class="muted">none</span>'}</div>
      <p class="ho-foot">Technicians out now: ${f.technicians_out}. Facts come from the incident log; the AI only words the summary.</p>`)}
  </div>`;
  box.hidden = false;
  document.getElementById("handover-close").onclick = () => { box.hidden = true; };
}

let pageVersion = null;
let outdated = false;

async function start() {
  meta = await (await fetch("/api/meta")).json();
  snapshot = await (await fetch("/api/state")).json();
  switchTab(activeTab);
  render();
  showHandover();
  // ?static renders one snapshot without the live stream (used for screenshots).
  if (new URLSearchParams(location.search).has("static")) return;
  const es = new EventSource("/api/stream");
  es.onmessage = (msg) => {
    snapshot = JSON.parse(msg.data);
    // A deploy changed the page files: this tab runs old code until it reloads.
    if (snapshot.web_version) {
      pageVersion ??= snapshot.web_version;
      outdated = snapshot.web_version !== pageVersion;
    }
    render();
  };
  es.onerror = () => { live.className = "live err"; live.textContent = "reconnecting…"; };
}

start().catch((err) => { live.className = "live err"; live.textContent = `failed: ${err.message}`; });
