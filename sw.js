// 쭈갑이 물때 오프라인 지원: 앱 화면은 인터넷이 되면 새로 받고, 안 되면 저장해 둔 것으로 연다
const CACHE = 'jjugap-5bb9c385';
const CORE = ['./', './index.html', './manifest.webmanifest', './icon-192.png', './icon-512.png', './icon-180.png', './icon-mask-512.png', './sc-save.png', './sc-map.png', './badge-96.png', './data/basemap.json', './data/spots.json', './data/ports.json', './data/water.json'];
const FIXED = ['/data/basemap.json', '/data/spots.json', '/data/ports.json', '/data/coast.json', '/data/water.json'];   // 앱과 함께 바뀌는 고정 자료 (바다 지도, 이 자리 계산 자료)
// 새 버전을 받을 때는 브라우저가 묵혀 둔 사본(깃허브는 10분)을 건너뛰고 서버에서 바로 받는다
// (안 그러면 방금 바뀐 출항지 목록 같은 고정 자료가 옛것으로 저장돼 다음 버전까지 남는다)
self.addEventListener('install', e => { e.waitUntil(caches.open(CACHE).then(c => c.addAll(CORE.map(u => new Request(u, { cache: 'reload' })))).then(() => self.skipWaiting())); });
self.addEventListener('message', e => { if (e.data && e.data.ask === 'ver' && e.ports && e.ports[0]) e.ports[0].postMessage(CACHE); });   // 화면이 새로 열기가 필요한지 알 수 있게
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== CACHE && k.startsWith('jjugap-')).map(k => caches.delete(k)))).then(() => self.clients.claim()));
});
// 알림줄 바로가기를 누르면: 열려 있는 앱 화면으로 가서 지도(또는 포인트 저장)를, 없으면 새로 연다
self.addEventListener('notificationclick', e => {
  const act = e.action || (e.notification.data && e.notification.data.act) || 'map'; e.notification.close();
  e.waitUntil(self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(cs => {
    const c = cs.find(x => x.url.startsWith(self.registration.scope));
    if (c) { c.postMessage({ jjugap: act }); return c.focus(); }
    return self.clients.openWindow('./?act=' + act);
  }));
});
self.addEventListener('fetch', e => {
  const req = e.request; if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.origin === location.origin && url.pathname.includes('/app/')) return;   // 안드로이드 앱 파일은 저장해 두지 않는다 (늘 새것을 받게)
  if (url.origin === location.origin && url.pathname.includes('/data/depth/')) return;   // 수심 조각은 앱이 따로(지워지지 않는 칸에) 저장한다
  const fixed = url.origin === location.origin && FIXED.find(f => url.pathname.endsWith(f));
  if (fixed) {
    // 해안선·이 자리 계산 자료는 앱을 새로 받을 때만 바뀌니 저장해 둔 것을 먼저 (바다 위에서 인터넷이 없어도 보이게)
    const key = '.' + fixed;
    e.respondWith(caches.match(key).then(hit => hit || fetch(req.url, { cache: 'no-cache' }).then(r => { if (r.ok) { const cp = r.clone(); caches.open(CACHE).then(c => c.put(key, cp)); } return r; })));
    return;
  }
  if (url.origin === location.origin && url.pathname.includes('/data/')) {
    // 바다 날씨 자료는 늘 새로 받고, 인터넷이 안 되거나 6초 넘게 걸리면(바다 위 약한 신호) 저장해 둔 것으로
    const net = fetch(req).then(r => { if (r.ok) { const cp = r.clone(); caches.open(CACHE).then(c => c.put(url.pathname, cp)); } return r; });
    e.respondWith(new Promise(res => {
      let done = false; const fin = r => { if (!done && r) { done = true; res(r); } };
      const t = setTimeout(() => caches.match(url.pathname).then(fin), 6000);
      net.then(r => { clearTimeout(t); fin(r); }).catch(() => { clearTimeout(t); caches.match(url.pathname).then(hit => { if (hit) fin(hit); else if (!done) { done = true; res(Response.error()); } }); });
    }));
    return;
  }
  if (req.mode === 'navigate') {
    // 브라우저가 묵혀 둔 옛 화면(최대 10분)을 쓰지 않도록 늘 서버에 새것인지 물어본다
    e.respondWith(fetch(req.url, { cache: 'no-cache', credentials: 'same-origin' }).then(r => (r.redirected ? fetch(req) : r))
      .then(r => { if (r.ok) { const cp = r.clone(); caches.open(CACHE).then(c => c.put('./index.html', cp)); } return r; })
      .catch(() => caches.match('./index.html')));
    return;
  }
  if (url.origin === location.origin || url.host.endsWith('fonts.googleapis.com') || url.host.endsWith('fonts.gstatic.com')) {
    e.respondWith(caches.match(req).then(hit => {
      const net = fetch(req).then(r => { if (r.ok || r.type === 'opaque') { const cp = r.clone(); caches.open(CACHE).then(c => c.put(req, cp)); } return r; }).catch(() => hit);
      return hit || net;
    }));
  }
});
