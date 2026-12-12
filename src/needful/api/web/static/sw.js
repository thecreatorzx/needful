// Offline fallback only: when a page load fails, show a "laptop unreachable" page. It caches no app data and
// no journal, timeline or week page (those stay on the laptop). Served at /sw.js so its scope is the whole app.
const V = 'needful-shell-v1';
const OFFLINE = '/static/offline.html';

self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(V).then((c) => c.addAll([OFFLINE, '/static/app.css'])).then(() => self.skipWaiting()));
});
self.addEventListener('activate', (e) => {
  e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== V).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});
self.addEventListener('fetch', (e) => {
  const r = e.request;
  if (r.mode !== 'navigate' || r.method !== 'GET') return;  // only page loads; forms and data are never touched
  e.respondWith(new Promise((resolve) => {
    const t = setTimeout(() => caches.match(OFFLINE).then(resolve), 10000);  // an asleep laptop can hang rather than fail
    fetch(r).then((res) => { clearTimeout(t); resolve(res); },
                  () => { clearTimeout(t); caches.match(OFFLINE).then(resolve); });
  }));
});
