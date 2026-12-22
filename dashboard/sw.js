// Versioned cache + network-first for HTML: a safety fix to the
// dashboard must reach installed PWAs (old cache-first v0 never did).
// Cycle 3 Lane B: successful navigations refresh the cached copy so
// offline fallback is real (v2 cached only manifest.json, so offline
// navigate resolved undefined); offline with no copy returns an
// explicit MOCK/no-robot page, never a stale control surface claiming
// to be live. Non-GET / cross-origin requests are never intercepted.
//
// WS6: cache ALLOWLIST only (index.html, manifest.json) and only
// successful (r.ok, non-redirected) responses. The v3 worker
// cache-firsted ANY same-origin GET forever within its version:
// wired to a future bodyd server that would persist /api/state,
// pose/alert history or camera frames in Cache Storage on a
// shared browser, and serve them stale as if live. Everything
// else now goes to the network untouched and is never stored.
// Lane C: exact scope-relative paths only. v4 matched the last
// path segment, so any same-origin /anything/index.html (or a
// navigation to /anything/) could poison the offline dashboard
// copy. Query strings never match (no ?v= cache variants).
const C='patrol-os-v5';
const SCOPE=new URL(self.registration.scope).pathname;
function assetName(u){
  if(u.search)return null;
  if(u.pathname===SCOPE+'index.html')return 'index.html';
  if(u.pathname===SCOPE+'manifest.json')return 'manifest.json';
  return null;}
function isRoot(u){
  return !u.search&&(u.pathname===SCOPE
    ||u.pathname===SCOPE+'index.html');}
self.addEventListener('install',e=>{self.skipWaiting();
  e.waitUntil(caches.open(C).then(c=>c.addAll(['manifest.json'])))});
self.addEventListener('activate',e=>e.waitUntil(
  caches.keys().then(ks=>Promise.all(ks.filter(k=>k!==C).map(k=>caches.delete(k))))
  .then(()=>self.clients.claim())));
self.addEventListener('fetch',e=>{
  const u=new URL(e.request.url);
  if(e.request.method!=='GET'||u.origin!==self.location.origin)return;
  if(e.request.mode==='navigate'||assetName(u)==='index.html'){
    // Only the dashboard root/index may refresh the offline copy;
    // a navigation elsewhere in scope must not poison it.
    const isIndex=isRoot(u);
    e.respondWith(fetch(e.request).then(r=>{
      if(isIndex&&r.ok&&!r.redirected){
        const copy=r.clone();
        caches.open(C).then(c=>c.put('index.html',copy));
      }
      return r;
    }).catch(()=>caches.match('index.html').then(r=>r||new Response(
      '<!doctype html><title>XYQEN Patrol OS</title>'
      +'<body style="background:#000;color:#ffb300;font-family:system-ui">'
      +'<h1>Offline — MOCK dashboard unavailable, no robot connected, '
      +'nothing was sent.</h1>',
      {headers:{'Content-Type':'text/html'}}))));
  }else if(assetName(u)){
    e.respondWith(caches.match(assetName(u)).then(r=>r||fetch(e.request)
      .then(resp=>{
        if(resp.ok&&!resp.redirected){
          const copy=resp.clone();
          caches.open(C).then(c=>c.put(assetName(u),copy));
        }
        return resp;})));
  }
  // Non-allowlisted same-origin GET: not intercepted, never cached.
});
