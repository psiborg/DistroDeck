// DistroDeck service worker: network-first for everything (fresh code after an update),
// falling back to the cache when offline.
const VERSION = "distrodeck-v3";
const SHELL = [
  "./", "index.html", "manifest.json", "css/app.css",
  "js/app.js", "js/about.js", "js/data.js", "js/render.js", "js/util.js",
  "icons/icon.svg", "icons/icon-192.png", "icons/icon-512.png",
];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(VERSION).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys()
    .then((keys) => Promise.all(keys.filter((k) => k !== VERSION).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== location.origin) return;

  // Live API calls are never cached except the data snapshot, for offline viewing.
  if (url.pathname.endsWith("/api/status")) return;
  const isData = url.pathname.endsWith("/api/distros") || url.pathname.endsWith("/data/distros.json");

  e.respondWith(fetch(e.request, isData ? {} : { cache: "no-cache" }).then((res) => {
    if (res.ok) { const copy = res.clone(); caches.open(VERSION).then((c) => c.put(e.request, copy)); }
    return res;
  }).catch(() => caches.match(e.request)));
});
