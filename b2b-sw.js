/* Catalog-only safety release: never fall back to earlier B2B order cache. */
const CACHE='gcu-b2b-order-v49';
const PAGE='./b2b-order.html';
const MARK='content="catalog-only-v41"';
const MIN_CATALOG_REVISION=49;
const REV=/<meta\s+name="gcu-catalog-revision"\s+content="detail-v(\d+)"\s*\/?>/;
const FALLBACK=()=>new Response('<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>굿사이클 상품 안내</title><p>상품 정보 갱신 중입니다. 인터넷 연결 후 다시 열어 주세요. 주문과 결제는 중단되어 있습니다.</p></html>',{status:503,headers:{"Content-Type":"text/html;charset=utf-8","Cache-Control":"no-store"}});
const safe=async res=>{
 if(!res||!res.ok)return false;
 const body=await res.clone().text(),match=body.match(REV),n=match?Number(match[1]):NaN;
 return body.includes(MARK)&&Number.isSafeInteger(n)&&n>=MIN_CATALOG_REVISION;
};
self.addEventListener('install',event=>event.waitUntil((async()=>{
 const c=await caches.open(CACHE);
 try{const r=await fetch(PAGE+"?v=49",{cache:'reload'});if(await safe(r))await c.put(PAGE,r)}catch{}
 await self.skipWaiting();
})()));
self.addEventListener('activate',event=>event.waitUntil((async()=>{
 for(const k of await caches.keys())if(k!==CACHE&&k.startsWith('gcu-b2b-order-'))await caches.delete(k);
 await self.clients.claim();
})()));
self.addEventListener('fetch',event=>{
 const req=event.request;if(req.method!=='GET')return;
 const u=new URL(req.url);if(u.origin!==self.location.origin)return;
 if(req.mode==='navigate'||u.pathname.endsWith('/b2b-order.html')){
  event.respondWith((async()=>{
   const c=await caches.open(CACHE);
   try{const r=await fetch(req,{cache:'no-store'});if(await safe(r)){await c.put(PAGE,r.clone());return r}}catch{}
   const hit=await c.match(PAGE);return hit&&await safe(hit)?hit:FALLBACK();
  })());
 }
});
