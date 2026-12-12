// Keeps the app opening with no connection. Network first (so a new version is picked up at once), the saved copy when offline.
// The sync calls (/v1/*) and everything that is not a plain GET are never touched or stored here.
const V = "needful-phone-v5";
const SHELL = ["/", "/app.js", "/sync.js", "/outbox.js", "/log.js", "/views.js", "/do.js", "/store.js", "/lib/crypto.js", "/lib/feed.js", "/app.css", "/manifest.webmanifest", "/icon-192.png"];
self.addEventListener("install", (e) => e.waitUntil(caches.open(V).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting())));
self.addEventListener("activate", (e) => e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== V).map((k) => caches.delete(k)))).then(() => self.clients.claim())));
self.addEventListener("fetch", (e) => {
  const r = e.request, u = new URL(r.url);
  if (r.method !== "GET" || u.origin !== location.origin || u.pathname.startsWith("/v1/")) return;
  e.respondWith(fetch(r).then((res) => { if (res.ok) { const copy = res.clone(); caches.open(V).then((c) => c.put(r, copy)); } return res; })
    .catch(() => caches.match(r).then((m) => m || caches.match("/"))));
});
