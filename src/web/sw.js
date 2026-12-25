// Only explains what to do when the home screen icon is opened before the server runs.
const page = `<!doctype html><meta name="viewport" content="width=device-width">
<title>ani-gui</title><style>body{font:18px/1.5 system-ui;background:#16243f;color:#f5f8ff;
display:grid;place-content:center;min-height:90vh;padding:24px;text-align:center}
a{color:#ffdc3d}</style><h2>ani-gui isn't running</h2>
<p>Start it from your Termux shortcut, or open Termux and type <b>ani-gui</b>.</p>
<p><a href="/">Try again</a></p>`;
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));
self.addEventListener("fetch", (e) => {
  if (e.request.mode !== "navigate") return;
  e.respondWith(fetch(e.request).catch(() =>
    new Response(page, { headers: { "Content-Type": "text/html; charset=utf-8" } })));
});
