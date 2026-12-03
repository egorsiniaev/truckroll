// Overview tab: what needs attention across filings, daily reports and incidents.
import { esc } from "./panel.js";
import { dayLabel, due, fmt } from "./reports-util.js";

const DAY_MS = 864e5;
const SOON_H = 72;
const MAX_ROWS = 8;
const RECENT_DAYS = 7;

const reportable = (r) => r.applicability.nis2.applies || r.applicability.cra.applies;
const regimeBadges = (d) => [d.nis2 === "reportable" && "NIS2", d.cra === "reportable" && "CRA"].filter(Boolean)
  .map((x) => `<span class="badge nis2">${x}</span>`).join("") || '<span class="badge ok">nothing to&nbsp;report</span>';

function tile(label, value, sub, href, tone = "") {
  return `<a class="ov-tile ${tone}" href="${href}"><span class="ov-label">${label}</span><b>${value}</b><small>${sub}</small></a>`;
}

// The next unsent stage of each pack, soonest deadline first.
function nextStages(packs) {
  return packs.flatMap((p) => {
    const s = p.stages.find((x) => x.status !== "sent" && x.deadline);
    return s ? [{ pack: p, stage: s, ms: new Date(s.deadline).getTime() - Date.now() }] : [];
  }).sort((a, b) => a.ms - b.ms);
}

function attention(next) {
  const rows = next.filter((x) => x.ms < SOON_H * 3.6e6).slice(0, MAX_ROWS);
  if (!rows.length) return `<p class="muted">Nothing due in&nbsp;the&nbsp;next ${SOON_H}${" "}h.</p>`;
  return `<table class="due"><tr><th>Regime</th><th>Filing</th><th>Stage</th><th>Due</th></tr>
    ${rows.map(({ pack: p, stage: s }) => `<tr><td><span class="badge nis2">${p.regime.toUpperCase()}</span></td>
      <td><a href="#filings/${encodeURIComponent(p.id)}"><b>${esc(p.title)}</b></a>${p.held ? ' <span class="badge draft">kept overdue</span>' : ""}</td>
      <td>${esc(s.title.replace(/ \(.*\)/, ""))}</td><td>${due(s.deadline)}</td></tr>`).join("")}</table>`;
}

function autoCard(auto, packs) {
  if (!auto) return `<p class="muted">The auto-filer has not run yet. It runs every day at&nbsp;09:00.</p>`;
  const held = packs.find((p) => p.id === auto.held);
  return `<p>Last run ${esc(dayLabel(`${auto.day}T12:00:00`).toLowerCase())} at&nbsp;09:00: filed <b>${auto.filed}</b> stage${auto.filed === 1 ? "" : "s"}.</p>
    ${held ? `<p>Kept overdue on&nbsp;purpose: <span class="badge nis2">${held.regime.toUpperCase()}</span>
      <a href="#filings/${encodeURIComponent(held.id)}">${esc(held.title)}</a>.</p>` : "<p class=\"muted\">Nothing held back.</p>"}
    <p class="muted">Every morning it files what is&nbsp;due before the&nbsp;next run and&nbsp;keeps one NIS2 or&nbsp;CRA pack overdue, picked at&nbsp;random.</p>`;
}

function daysCard(days) {
  return `<ol class="ov-list">${days.slice(0, RECENT_DAYS).map((d) => `<li><a href="#daily/${encodeURIComponent(d.day)}">
    <b>${esc(dayLabel(`${d.day}T12:00:00`))}${d.preliminary ? " (so&nbsp;far)" : ""}</b><span>${regimeBadges(d)}</span></a></li>`).join("")
    || '<li class="muted">No daily reports yet.</li>'}</ol>`;
}

function incidentsCard(rows) {
  const shown = rows.filter(reportable).slice(0, MAX_ROWS);
  return `<ol class="ov-list">${shown.map((r) => {
    const pm = r.approved?.postmortem ? '<span class="badge ok">approved</span>'
      : r.has_report ? '<span class="badge draft">draft</span>' : '<span class="badge none">no post-mortem</span>';
    return `<li><a href="#incidents/${encodeURIComponent(r.id)}"><b>${esc(r.title)}</b><span>${pm}<small>${esc(fmt(r.opened))}</small></span></a></li>`;
  }).join("") || '<li class="muted">No reportable incidents.</li>'}</ol>`;
}

export function renderOverview(el, { packs, auto, days, rows }) {
  const next = nextStages(packs);
  const late = next.filter((x) => x.ms < 0);
  const soon = next.filter((x) => x.ms >= 0 && x.ms < DAY_MS);
  const today = days[0];
  const open = rows.filter((r) => r.status !== "recovered");
  const week = rows.filter((r) => reportable(r) && Date.now() - new Date(r.opened).getTime() < 7 * DAY_MS);
  const toApprove = rows.filter((r) => r.has_report && !r.approved?.postmortem);
  const noDraft = rows.filter((r) => reportable(r) && !r.has_report);
  el.innerHTML = `
    <div class="ov-tiles">
      ${tile("Overdue filings", late.length, late.length ? esc(late[0].pack.title) : "all on&nbsp;time", "#filings", late.length ? "bad" : "ok")}
      ${tile("Due in&nbsp;24&nbsp;h", soon.length, soon.length ? `next in&nbsp;${Math.max(1, Math.round(soon[0].ms / 3.6e6))}&nbsp;h` : "nothing", "#filings", soon.length ? "warn" : "")}
      ${tile("Today", today ? regimeBadges(today) : "–", today ? (today.preliminary ? "so&nbsp;far, final at&nbsp;23:55" : "final") : "no report yet",
        today ? `#daily/${encodeURIComponent(today.day)}` : "#daily")}
      ${tile("Open incidents", open.length, `${week.length} reportable in&nbsp;7&nbsp;days`, "#incidents", open.length ? "warn" : "")}
      ${tile("Post-mortems to&nbsp;approve", toApprove.length, `${noDraft.length} reportable without a&nbsp;draft`, "#incidents", toApprove.length ? "warn" : "")}
    </div>
    <div class="ov-grid">
      <section class="ov-card ov-wide"><h4>Needs attention</h4>${attention(next)}</section>
      <section class="ov-card"><h4>Auto-filer</h4>${autoCard(auto, packs)}</section>
      <section class="ov-card"><h4>Daily reports</h4>${daysCard(days)}</section>
      <section class="ov-card ov-wide"><h4>Reportable incidents</h4>${incidentsCard(rows)}</section>
    </div>`;
}
