/* =========================================================================
   굿사이클 현장주문(B2B) 전용 서비스워커
   -------------------------------------------------------------------------
   · 범위를 ./b2b-order.html 로 좁혀 쇼핑몰(sw.js)·본사 화면 캐시와 섞이지 않습니다.
   · 화면은 네트워크를 먼저 확인해 새 버전을 받고, 인터넷이 끊기면 저장본을 씁니다.
   · 다른 캐시는 건드리지 않습니다(쇼핑몰 오프라인 저장본 보존).
   ========================================================================= */
var CACHE = 'gcu-b2b-order-v40';
var CORE = [
  './b2b-order.html',
  './b2b-manifest.json',
  './icon-market-192.png',
  './icon-market-512.png'
];

self.addEventListener('install', function (event) {
  event.waitUntil(
    caches.open(CACHE).then(function (cache) {
      return Promise.all(CORE.map(function (url) {
        return cache.add(new Request(url, { cache: 'reload' })).catch(function () {});
      }));
    }).then(function () { return self.skipWaiting(); })
  );
});

self.addEventListener('activate', function (event) {
  event.waitUntil(
    caches.keys().then(function (keys) {
      return Promise.all(keys.map(function (k) {
        return (k === CACHE || k.indexOf('gcu-b2b-order-') !== 0) ? null : caches.delete(k);
      }));
    }).then(function () { return self.clients.claim(); })
  );
});

self.addEventListener('fetch', function (event) {
  var req = event.request;
  if (req.method !== 'GET') return;

  var url;
  try { url = new URL(req.url); } catch (e) { return; }
  if (url.origin !== self.location.origin) return;

  event.respondWith(
    fetch(req, { cache: 'no-store' }).then(function (res) {
      if (res && res.ok) {
        var copy = res.clone();
        caches.open(CACHE).then(function (c) { c.put(req, copy); }).catch(function () {});
      }
      return res;
    }).catch(function () {
      return caches.match(req).then(function (hit) {
        if (hit) return hit;
        if (req.mode === 'navigate') return caches.match('./b2b-order.html');
        return new Response('', { status: 504 });
      });
    })
  );
});
