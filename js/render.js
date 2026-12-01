// Card rendering.
import { $, el, bytes, ago, shortDate, copyText, toast } from "./util.js";

const MAX_ROWS = 6;
const STATUS_TEXT = {
  ok: "Version + direct download",
  partial: "Partial data",
  manual: "Download page only",
  error: "Last check failed",
};
const KIND_TEXT = { iso: "ISO", img: "IMG", archive: "ZIP", installer: "APP", page: "PAGE", exe: "EXE", vm: "VM" };

const copyIcon = () => {
  const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  s.setAttribute("viewBox", "0 0 24 24");
  s.innerHTML = '<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h10"/>';
  return s;
};

function hashChip(sum) {
  const algo = sum.algo.toUpperCase();
  const b = el("button", {
    class: "chip hash", type: "button", text: algo,
    title: `${algo}: ${sum.value}\nfrom ${sum.source}\nClick to copy`,
    "aria-label": `Copy ${algo} checksum`,
  });
  b.addEventListener("click", async () =>
    toast((await copyText(sum.value)) ? `${algo} copied · verify after download` : "Copy failed"));
  return b;
}

function mirrorList(d) {
  const host = (u) => { try { return new URL(u).hostname; } catch { return u; } };
  const rows = [{ url: d.url, host: host(d.url), primary: true }, ...d.mirrors];
  const ul = el("ul", { class: "mirror-list", hidden: true });
  for (const m of rows) {
    const copy = el("button", { class: "icon copy", type: "button", title: "Copy link", "aria-label": `Copy ${m.host} link` }, copyIcon());
    copy.addEventListener("click", async () => toast((await copyText(m.url)) ? "Link copied" : "Copy failed"));
    ul.append(el("li", {},
      el("a", { href: m.url, target: "_blank", rel: "noopener", title: m.url, text: m.host }),
      m.primary ? el("span", { class: "chip", text: "primary" }) : el("span"),
      copy));
  }
  return ul;
}

function downloadRow(d) {
  const chips = [];
  if (d.arch) chips.push(el("span", { class: `chip ${d.arch}`, text: d.arch === "x86_64" ? "x86-64" : d.arch }));
  else chips.push(el("span"));
  const mirrors = d.mirrors || [];
  const list = mirrors.length ? mirrorList(d) : null;
  let toggle = null;
  if (list) {
    toggle = el("button", {
      class: "mirrors-toggle", type: "button", "aria-expanded": "false",
      text: `+${mirrors.length} mirror${mirrors.length > 1 ? "s" : ""}`,
      title: "Same file on other servers",
    });
    toggle.addEventListener("click", () => {
      const open = list.hidden;
      list.hidden = !open;
      toggle.setAttribute("aria-expanded", String(open));
    });
  }
  const sub = d.file && d.kind !== "page"
    ? el("small", {}, d.label === d.file ? null : el("span", { class: "fn", text: d.file }), toggle)
    : null;
  return el("li", {},
    el("div", { class: "lbl" },
      el("a", { href: d.url, target: "_blank", rel: "noopener", title: d.url, text: d.label }),
      sub),
    ...chips,
    el("span", { class: "chip", text: KIND_TEXT[d.kind] || d.kind }),
    d.checksum ? hashChip(d.checksum) : el("span"),   // keep the column even without a hash
    el("span", { class: "size", text: bytes(d.size) || "" }),
    list,
  );
}

function addCopy(li, url) {
  const b = el("button", { class: "icon copy", title: "Copy link", "aria-label": "Copy link" }, copyIcon());
  b.addEventListener("click", async () => toast((await copyText(url)) ? "Link copied" : "Copy failed"));
  const list = li.querySelector(":scope > .mirror-list");
  li.insertBefore(b, list); // the mirror list spans the full row below
}

export function renderCard(d, ctx) {
  const node = $("#tpl-card").content.firstElementChild.cloneNode(true);
  node.dataset.id = d.id;
  node.classList.toggle("stale", !!d.stale);

  const led = $(".led", node);
  led.classList.add(d.status);
  led.title = STATUS_TEXT[d.status] || d.status;
  $("h3", node).textContent = d.name;
  if (d.description) {
    const p = $(".desc", node);
    p.hidden = false;
    p.textContent = d.description;
    p.title = d.description;
  }
  if (d.parent) {
    const p = $(".parent", node);
    p.hidden = false;
    p.textContent = `add-on for ${ctx.nameOf(d.parent)}`;
  }

  const ver = $(".ver", node);
  if (d.version) ver.textContent = d.version;
  else { ver.textContent = "version unknown"; ver.classList.add("none"); }

  if (d.previous_version && d.changed_at) {
    const c = $(".changed", node);
    c.hidden = false;
    c.textContent = `▲ from ${d.previous_version} · ${ago(d.changed_at)}`;
  }
  if (ctx.isNew(d)) $(".badge.new", node).hidden = false;

  const health = $(".health", node);
  if (d.fail_streak > 0) {
    health.hidden = false;
    health.classList.add("fail");
    health.textContent = d.fail_streak > 1
      ? `✕ Failing ${d.fail_streak} checks in a row · since ${shortDate(d.failing_since)}`
      : "✕ Last check failed";
    health.title = d.error || "";
  } else if (d.degraded_from) {
    health.hidden = false;
    health.classList.add("degraded");
    health.textContent = `▼ Was ${d.degraded_from.toUpperCase()} until ${shortDate(d.degraded_since)}. The site may have changed`;
  }

  const meta = $(".meta", node);
  const add = (k, v, title) => v && meta.append(el("div", { title }, el("dt", { text: k }), el("dd", { text: v })));
  add("released", shortDate(d.released));
  add("checked", ago(d.checked_at), d.checked_at);
  if (d.stale) add("last ok", ago(d.last_ok_at), d.last_ok_at);

  const list = $(".dls", node);
  const rows = d.downloads || [];
  rows.forEach((dl, i) => {
    const li = downloadRow(dl);
    addCopy(li, dl.url);
    if (i >= MAX_ROWS) li.hidden = true;
    list.append(li);
  });
  if (rows.length > MAX_ROWS) {
    const more = $(".more", node);
    more.hidden = false;
    more.textContent = `+ ${rows.length - MAX_ROWS} more`;
    more.addEventListener("click", () => {
      const open = more.dataset.open === "1";
      [...list.children].forEach((li, i) => { if (i >= MAX_ROWS) li.hidden = open; });
      more.dataset.open = open ? "0" : "1";
      more.textContent = open ? `+ ${rows.length - MAX_ROWS} more` : "− show fewer";
    });
  }

  if (d.note) { const n = $(".note", node); n.hidden = false; n.textContent = d.note; }
  if (d.error) {
    const e = $(".err", node);
    e.hidden = false;
    $("summary", e).textContent = d.stale ? "Check failed — showing last good data" : "Check failed";
    $("pre", e).textContent = d.error;
  } else if (d.status !== "ok" && d.diagnostics?.length) {
    const e = $(".err", node);
    e.hidden = false;
    e.classList.add("diag");
    $("summary", e).textContent = "Why no direct download?";
    $("pre", e).textContent = d.diagnostics.join("\n");
  }

  const home = $(".home", node);
  home.href = d.homepage;
  const src = $(".src", node);
  src.textContent = d.source ? `via ${d.source}` : "";
  src.title = d.source || "";

  if (ctx.server) {
    const b = $(".recheck", node);
    b.hidden = false;
    b.addEventListener("click", () => ctx.recheck(d.id, b));
  }
  return node;
}
