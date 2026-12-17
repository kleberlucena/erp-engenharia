// Guarda o app para abrir sem internet. Ao publicar uma versão nova, troque o número abaixo.
const CACHE='prf2027-v21';
const SHELL=['manifest.json','icon-192.png','icon-512.png'];
self.addEventListener('install',e=>{e.waitUntil(caches.open(CACHE).then(c=>c.addAll(SHELL)));self.skipWaiting()});
self.addEventListener('activate',e=>{e.waitUntil(caches.keys().then(k=>Promise.all(k.filter(x=>x!==CACHE).map(x=>caches.delete(x)))));self.clients.claim()});
// Só o app em si vai para o cache. Login, dados (api) e usuários sempre vêm do servidor.
const NAO=/\/(api|entrar|sair|usuarios|midia|planos|cadastro|termos|pagamento)\//;
self.addEventListener('fetch',e=>{
  const u=new URL(e.request.url);
  if(e.request.method!=='GET'||u.origin!==location.origin||NAO.test(u.pathname))return;
  e.respondWith(fetch(e.request).then(r=>{if(r.ok&&!r.redirected){const c=r.clone();caches.open(CACHE).then(x=>x.put(e.request,c))}return r})
    .catch(()=>caches.match(e.request).then(r=>r||caches.match('./'))));
});
