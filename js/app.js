// DistroDeck — dashboard controller.
import { $, $$, el, ago, store, toast } from "./util.js";
import { api } from "./data.js";
import { renderCard } from "./render.js";
import { initAbout } from "./about.js";

const ARCH_OF = { "Raspberry Pi": "arm64" };
const DAY = 86400000;

const state = {
  data: null,
  q: store.get("q", ""),
  group: store.get("group", "all"),
  show: store.get("show", "all"),
  sort: store.get("sort", "list"),
  status: null,                     // meter filter (session only)
  seen: store.get("seen", {}),      // id -> version last acknowledged by this viewer
};

// ------------------------------------------------------------------ filtering

const haystack = (d) =>
  [d.name, d.description, d.group, d.version, d.note, ...(d.downloads || []).flatMap((x) => [x.label, x.file])]
    .filter(Boolean).join(" ").toLowerCase();

const isNew = (d) => !!d.version && Object.keys(state.seen).length > 0 && state.seen[d.id] !== d.version;

function visible(list) {
  const q = state.q.trim().toLowerCase();
  let out = list.filter((d) =>
    (state.group === "all" || d.group === state.group) &&
    (!state.status || d.status === state.status) &&
    (!q || q.split(/\s+/).every((w) => haystack(d).includes(w))));
  if (state.show === "new") out = out.filter(isNew);
  if (state.show === "changed") out = out.filter((d) => d.changed_at && Date.now() - new Date(d.changed_at) < 30 * DAY);
  if (state.show === "attention") {
    out = out.filter((d) => d.status === "error" || d.status === "manual" || d.fail_streak > 0 || d.degraded_from);
  }

  const by = {
    name: (a, b) => a.name.localeCompare(b.name),
    released: (a, b) => (b.released || "").localeCompare(a.released || ""),
    changed: (a, b) => (b.changed_at || "").localeCompare(a.changed_at || ""),
  }[state.sort];
  return by ? [...out].sort(by) : out;
}

// ------------------------------------------------------------------ rendering

function renderGroups() {
  const groups = state.data?.groups || [];
  const counts = Object.fromEntries(groups.map((g) => [g, 0]));
  (state.data?.distros || []).forEach((d) => (counts[d.group] = (counts[d.group] || 0) + 1));
  const box = $("#groups");
  box.replaceChildren(...["all", ...groups].map((g) =>
    el("button", { role: "tab", "aria-selected": String(state.group === g), "data-group": g },
      g === "all" ? "All" : g, el("small", { text: g === "all" ? state.data?.distros.length : counts[g] }))));
}

function renderMeters() {
  const s = state.data?.summary || {};
  $$(".meter").forEach((m) => {
    $("b", m).textContent = s[m.dataset.status] ?? 0;
    m.classList.toggle("on", state.status === m.dataset.status);
  });
  const g = $("#generated");
  g.textContent = state.data ? ago(state.data.generated_at) : "—";
  g.title = state.data?.generated_at || "";
  g.dateTime = state.data?.generated_at || "";
}

function render() {
  const board = $("#board");
  const empty = $("#empty");
  board.setAttribute("aria-busy", "false");
  $$(".group", board).forEach((n) => n.remove());
  renderMeters();
  if (!state.data) return;

  const names = Object.fromEntries(state.data.distros.map((d) => [d.id, d.name]));
  const ctx = {
    server: api.mode === "server", isNew, nameOf: (id) => names[id] || id,
    recheck: recheckOne,
  };
  const list = visible(state.data.distros);
  const order = state.sort === "list" ? state.data.groups : [null];

  for (const g of order) {
    const items = g ? list.filter((d) => d.group === g) : list;
    if (!items.length) continue;
    const arch = g ? ARCH_OF[g] || "x86_64" : null;
    board.append(el("section", { class: "group" },
      el("h2", {}, g || "Results", el("small", { text: `${items.length}` }),
        arch ? el("span", { class: `arch ${arch}`, text: arch === "x86_64" ? "x86-64" : arch }) : null),
      el("div", { class: "grid" }, items.map((d) => renderCard(d, ctx)))));
  }
  empty.hidden = list.length > 0;
  if (!list.length) empty.textContent = "Nothing matches these filters.";
}

function renderNoData() {
  const empty = $("#empty");
  empty.hidden = false;
  empty.replaceChildren(
    el("p", { text: "No data yet. Run the Python backend to check every distro:" }),
    el("pre", { text: api.mode === "server"
      ? "Press “Check now” above."
      : "python backend/fetch_distros.py        # writes data/distros.json\npython backend/server.py               # or serve with live refresh" }));
  $("#board").setAttribute("aria-busy", "false");
}

// ------------------------------------------------------------------ data + refresh

async function reload() {
  try {
    state.data = await api.load();
  } catch (e) {
    state.data = null;
    toast(`Could not load data: ${e.message}`);
  }
  if (!state.data) return renderNoData();
  // First ever visit: treat everything as seen so the NEW badge means "new since last visit".
  if (!Object.keys(state.seen).length) markAllSeen(false);
  renderGroups();
  render();
}

function markAllSeen(announce = true) {
  state.seen = Object.fromEntries((state.data?.distros || []).map((d) => [d.id, d.version]));
  store.set("seen", state.seen);
  if (announce) { render(); toast("All entries marked as seen"); }
}

let polling = null;
function watchProgress() {
  const btn = $("#refresh");
  const prog = $("#progress");
  btn.disabled = true;
  btn.classList.add("busy");
  prog.hidden = false;
  clearInterval(polling);
  polling = setInterval(async () => {
    let s;
    try { s = await api.status(); } catch { return; }
    $("i", prog).style.width = s.total ? `${(100 * s.done) / s.total}%` : "0";
    $("small", prog).textContent = `${s.done}/${s.total} ${s.current?.at(-1) || ""}`;
    if (!s.running) {
      clearInterval(polling);
      btn.disabled = false;
      btn.classList.remove("busy");
      prog.hidden = true;
      $$(".recheck.busy").forEach((b) => b.classList.remove("busy"));
      await reload();
      toast(s.last_error ? `Refresh failed: ${s.last_error}` : "Check complete");
    }
  }, 1200);
}

async function refreshAll() {
  const r = await api.refresh();
  if (!r.started && !r.running) return toast("Could not start refresh");
  watchProgress();
}

async function recheckOne(id, btn) {
  btn.classList.add("busy");
  const r = await api.refresh([id]);
  if (!r.started) { btn.classList.remove("busy"); return toast("A check is already running"); }
  watchProgress();
}

// ------------------------------------------------------------------ wiring

function bind() {
  const q = $("#q");
  q.value = state.q;
  q.addEventListener("input", () => { state.q = q.value; store.set("q", state.q); render(); });
  document.addEventListener("keydown", (e) => {
    if (e.key === "/" && document.activeElement !== q) { e.preventDefault(); q.focus(); }
    if (e.key === "Escape" && document.activeElement === q) { q.value = ""; q.dispatchEvent(new Event("input")); }
  });

  $("#groups").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-group]");
    if (!b) return;
    state.group = b.dataset.group;
    store.set("group", state.group);
    renderGroups(); render();
  });

  for (const id of ["show", "sort"]) {
    const s = $("#" + id);
    s.value = state[id];
    s.addEventListener("change", () => { state[id] = s.value; store.set(id, s.value); render(); });
  }

  $("#meters").addEventListener("click", (e) => {
    const m = e.target.closest(".meter");
    if (!m) return;
    state.status = state.status === m.dataset.status ? null : m.dataset.status;
    render();
  });

  $("#markSeen").addEventListener("click", () => markAllSeen());
  $("#refresh").addEventListener("click", refreshAll);
  setInterval(renderMeters, 60000); // keep "x min ago" fresh
}

async function main() {
  bind();
  initAbout(() => [state.data, api.mode]);
  const mode = await api.detect();
  $("#mode").textContent = mode === "server"
    ? "Live mode · backend/server.py"
    : "Static mode · data/distros.json";
  if (mode === "server") {
    $("#refresh").hidden = false;
    const s = await api.status().catch(() => null);
    if (s?.running) watchProgress();
  }
  await reload();
  if ("serviceWorker" in navigator && location.protocol !== "file:") {
    navigator.serviceWorker.register("sw.js").catch(() => {});
  }
}

main();
