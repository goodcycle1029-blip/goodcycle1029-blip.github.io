/* AI 비서 3인 중계창 서비스워커
   · 안드로이드 공유 메뉴(Web Share Target): POST /relay/share 로 들어온 글·링크·사진을 받아
     중계창 화면(/relay/index.html?shared=1)으로 보낸다(303).
   · 화면·아이콘은 네트워크 우선, 실패할 때만 저장본. version.json 은 항상 네트워크. */
var CACHE = 'ai-relay-v1-20261222b';
var SHARE_CACHE = 'ai-relay-share-v1';
var CORE = ['./', './index.html', './manifest.json', './icon-relay-192.png', './icon-relay-512.png'];

self.addEventListener('install', function (e) {
  e.waitUntil(
    caches.open(CACHE).then(function (c) {
      return Promise.all(CORE.map(function (u) {
        return c.add(new Request(u, { cache: 'reload' })).catch(function () {});
      }));
    }).then(function () { return self.skipWaiting(); })
  );
});

self.addEventListener('activate', function (e) {
  e.waitUntil(
    caches.keys().then(function (keys) {
      return Promise.all(keys.filter(function (k) {
        return k.indexOf('ai-relay-v1-') === 0 && k !== CACHE;   /* 공유 캐시(ai-relay-share-v1)는 지우지 않음 */
      }).map(function (k) { return caches.delete(k); }));
    }).then(function () { return self.clients.claim(); })
  );
});

function sharePath() {
  return new URL('./share', self.registration.scope).pathname.replace(/\/+$/, '');
}

self.addEventListener('fetch', function (e) {
  var req = e.request;
  var url;
  try { url = new URL(req.url); } catch (err) { return; }
  if (req.method === 'POST' && url.origin === self.location.origin &&
      url.pathname.replace(/\/+$/, '') === sharePath()) {
    e.respondWith(handleShare(req));
    return;
  }
  if (req.method !== 'GET') return;
  if (url.origin !== self.location.origin) return;
  if (url.pathname.indexOf('/version.json') >= 0) return;   /* 버전 확인은 항상 네트워크 */

  e.respondWith(
    fetch(req, { cache: 'no-cache' }).then(function (res) {
      if (res && res.ok) {
        var copy = res.clone();
        caches.open(CACHE).then(function (c) { c.put(req, copy); }).catch(function () {});
      }
      return res;
    }).catch(function () {
      return caches.match(req).then(function (hit) {
        if (hit) return hit;
        if (req.mode === 'navigate') return caches.match('./index.html');
        return new Response('', { status: 504 });
      });
    })
  );
});

function b64(u8) {
  var s = '', chunk = 0x8000;
  for (var i = 0; i < u8.length; i += chunk) {
    s += String.fromCharCode.apply(null, u8.subarray(i, i + chunk));
  }
  return btoa(s);
}

async function handleShare(req) {
  try {
    var form = await req.formData();
    var title = String(form.get('title') || '');
    var text = String(form.get('text') || '');
    var url = String(form.get('url') || '');
    var files = [];
    var fl = form.getAll('files') || [];
    for (var i = 0; i < fl.length; i++) {
      var f = fl[i];
      if (f && typeof f === 'object' && typeof f.arrayBuffer === 'function') {
        if (f.size > 12 * 1024 * 1024) continue;
        var buf = new Uint8Array(await f.arrayBuffer());
        files.push({
          name: f.name || ('file' + (i + 1)),
          type: f.type || 'application/octet-stream',
          size: buf.length,
          b64: b64(buf)
        });
      }
    }
    var payload = { at: Date.now(), title: title, text: text, url: url, files: files };
    var c = await caches.open(SHARE_CACHE);
    var key = new URL('./_pending_share', self.registration.scope).href;
    await c.put(key, new Response(JSON.stringify(payload), { headers: { 'Content-Type': 'application/json' } }));
  } catch (err) {}
  var target = new URL('./index.html?shared=1', self.registration.scope).href;
  return Response.redirect(target, 303);
}
