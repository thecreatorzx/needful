// Keeps the app opening with no connection. Network first (so a new version is picked up at once), the saved copy when offline.
// The sync calls (/v1/*) and everything that is not a plain GET are never touched or stored here.
const V = "needful-phone-v91";
const SHELL = [
  "/",
  "/app.js",
  "/sync.js",
  "/outbox.js",
  "/log.js",
  "/views.js",
  "/more.js",
  "/do.js",
  "/setup.js",
  "/version.js",
  "/store.js",
  "/lib/crypto.js",
  "/lib/feed.js",
  "/lib/pager.js",
  "/lib/swipenav.js",
  "/themes/web.svg",
  "/themes/spidey-bust.svg",
  "/themes/spidey-eyes.svg",
  "/learnfeed.js",
  "/lib/media.js",
  "/lib/rate.js",
  "/lib/stream.js",
  "/media.css",
  "/lib/predict.js",
  "/lib/suggestbar.js",
  "/help.js",
  "/app.css",
  "/theme.js",
  "/fonts/nunito-latin-400-normal.woff2",
  "/fonts/nunito-latin-600-normal.woff2",
  "/fonts/nunito-latin-700-normal.woff2",
  "/fonts/nunito-latin-800-normal.woff2",
  "/manifest.webmanifest",
  "/mark-180.png",
  "/mark-192.png",
  "/mark-512.png",
  "/mark-maskable-192.png",
  "/mark-maskable-512.png",
];
self.addEventListener("install", (e) =>
  e.waitUntil(
    caches
      .open(V)
      .then((c) => c.addAll(SHELL))
      .then(() => self.skipWaiting()),
  ),
);
self.addEventListener("activate", (e) =>
  e.waitUntil(
    caches
      .keys()
      .then((ks) => Promise.all(ks.filter((k) => k !== V).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()),
  ),
);
self.addEventListener("fetch", (e) => {
  const r = e.request,
    u = new URL(r.url);
  if (r.method !== "GET" || u.origin !== location.origin || u.pathname.startsWith("/v1/")) return;
  e.respondWith(
    fetch(r)
      .then((res) => {
        if (res.ok) {
          const copy = res.clone();
          caches.open(V).then((c) => c.put(r, copy));
        }
        return res;
      })
      .catch(() => caches.match(r).then((m) => m || caches.match("/"))),
  );
});
