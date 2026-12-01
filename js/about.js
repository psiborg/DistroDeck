// App identity + the About dialog and header menu.
// APP.version must match backend/distrodeck/__init__.py (checked by tests/test_new_distros.py).
import { $, el } from "./util.js";

export const APP = {
  name: "DistroDeck",
  version: "1.2.0",
  tagline: "OS release tracker",
  description: "Tracks the latest releases of Linux distributions, BSDs, other operating systems, Raspberry Pi images and boot tools, " +
    "with direct ISO/IMG links, every desktop edition, mirrors and checksums.",
  repo: "https://github.com/psiborg/DistroDeck",
  license: { name: "Apache License 2.0", url: "https://www.apache.org/licenses/LICENSE-2.0" },
  author: "psiborg",
};

// ------------------------------------------------------------------ About dialog

export function openAbout(data, mode) {
  const dlg = $("#about");
  $("#about-version", dlg).textContent = `v${APP.version}`;
  const rows = [
    ["Version", `${APP.version} (dashboard)` + (data?.generator ? ` · ${data.generator.replace("DistroDeck ", "")}` : "")],
    ["Tracking", data ? `${data.distros.length} entries in ${data.groups.length} groups` : "no data yet"],
    ["Last check", data?.generated_at ? new Date(data.generated_at).toLocaleString() : "never"],
    ["Mode", mode === "server" ? "Live (backend/server.py)" : "Static (data/distros.json)"],
  ];
  $("#about-facts", dlg).replaceChildren(...rows.flatMap(([k, v]) => [el("dt", { text: k }), el("dd", { text: v })]));
  dlg.showModal();
  $(".about-close", dlg).focus();
}

function bindAbout() {
  const dlg = $("#about");
  $("#about-desc", dlg).textContent = APP.description;
  const repo = $("#about-repo", dlg);
  repo.href = APP.repo;
  repo.textContent = APP.repo.replace(/^https:\/\//, "");
  const lic = $("#about-license", dlg);
  lic.href = APP.license.url;
  lic.textContent = APP.license.name;
  $("#about-copy", dlg).textContent = `© ${new Date().getFullYear()} ${APP.author}. Distribution names and logos belong to their projects.`;
  $(".about-close", dlg).addEventListener("click", () => dlg.close());
  // click on the backdrop (outside the panel) closes; Escape is handled natively by <dialog>
  dlg.addEventListener("click", (e) => { if (e.target === dlg) dlg.close(); });
}

// ------------------------------------------------------------------ header menu

function bindMenu(onAbout) {
  const btn = $("#menuBtn");
  const menu = $("#menu");
  const items = () => [...menu.querySelectorAll('[role="menuitem"]')];

  const close = (refocus = false) => {
    if (menu.hidden) return;
    menu.hidden = true;
    btn.setAttribute("aria-expanded", "false");
    if (refocus) btn.focus();
  };
  const open = (focusLast = false) => {
    menu.hidden = false;
    btn.setAttribute("aria-expanded", "true");
    (focusLast ? items().at(-1) : items()[0])?.focus();
  };

  btn.addEventListener("click", () => (menu.hidden ? open() : close()));
  btn.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown") { e.preventDefault(); open(); }
    if (e.key === "ArrowUp") { e.preventDefault(); open(true); }
  });
  menu.addEventListener("keydown", (e) => {
    const list = items();
    const i = list.indexOf(document.activeElement);
    if (e.key === "ArrowDown") { e.preventDefault(); list[(i + 1) % list.length].focus(); }
    if (e.key === "ArrowUp") { e.preventDefault(); list[(i - 1 + list.length) % list.length].focus(); }
    if (e.key === "Home") { e.preventDefault(); list[0].focus(); }
    if (e.key === "End") { e.preventDefault(); list.at(-1).focus(); }
    if (e.key === "Escape") { e.preventDefault(); close(true); }
    if (e.key === "Tab") close();
  });
  document.addEventListener("click", (e) => {
    if (!menu.hidden && !menu.contains(e.target) && !btn.contains(e.target)) close();
  });

  $("#menu-about").addEventListener("click", () => { close(); onAbout(); });
  $("#menu-github").href = APP.repo;
  $("#menu-issues").href = `${APP.repo}/issues`;
  menu.querySelectorAll("a[role=menuitem]").forEach((a) => a.addEventListener("click", () => close()));
}

export function initAbout(getState) {
  bindAbout();
  const show = () => openAbout(...getState());
  bindMenu(show);
  $("#brand").addEventListener("click", show);
  document.title = `${APP.name} · ${APP.tagline}`;
}
