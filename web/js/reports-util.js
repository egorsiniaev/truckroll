// Formatting shared by the reports tabs.
export const NB = " ";
export const fmt = (iso) => (iso ? new Date(iso).toLocaleString([], { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }) : "–");
export const dur = (s) => (s == null ? "–" : s >= 3600 ? `${(s / 3600).toFixed(1)}${NB}h` : s >= 60 ? `${Math.round(s / 60)}${NB}min` : `${s}${NB}s`);

export function dayLabel(iso) {
  const d = new Date(iso), today = new Date();
  const key = (x) => x.toDateString();
  const yesterday = new Date(today); yesterday.setDate(today.getDate() - 1);
  return key(d) === key(today) ? "Today" : key(d) === key(yesterday) ? "Yesterday"
    : d.toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" });
}

export function due(iso) {
  if (!iso) return "–";
  const ms = new Date(iso).getTime() - Date.now();
  const h = Math.abs(ms) / 3.6e6;
  const rel = h >= 48 ? `${Math.round(h / 24)}${NB}days` : h >= 1 ? `${Math.round(h)}${NB}h` : `${Math.max(1, Math.round(h * 60))}${NB}min`;
  return `<span class="deadline ${ms < 0 ? "late" : ""}">${fmt(iso)}</span><small>${ms < 0 ? `${rel} overdue` : `in ${rel}`}</small>`;
}
