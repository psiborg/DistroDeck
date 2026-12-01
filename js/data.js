// Data access. Two modes:
//  • server  – running under backend/server.py: live data + on-demand refresh via /api
//  • static  – plain hosting (e.g. GitHub Pages): reads data/distros.json written by the backend

export const api = {
  mode: "static",

  async detect() {
    try {
      const r = await fetch("api/status", { cache: "no-store" });
      if (r.ok && (await r.json()).server) this.mode = "server";
    } catch { /* static hosting */ }
    return this.mode;
  },

  async load() {
    const url = this.mode === "server" ? "api/distros" : "data/distros.json";
    const r = await fetch(url, { cache: "no-store" });
    if (r.status === 404) return null;
    if (!r.ok) throw new Error(`${url}: HTTP ${r.status}`);
    return r.json();
  },

  async status() {
    const r = await fetch("api/status", { cache: "no-store" });
    return r.json();
  },

  async refresh(ids) {
    const r = await fetch("api/refresh", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(ids ? { ids } : {}),
    });
    return r.json();
  },
};
