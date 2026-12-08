const VERSION = '__REMOTE_VERSION__-__BUILD_ID__';
const build = '__BUILD_ID__';
const scope = new URL(self.registration.scope);
const prefix = 'bcm-remote:' + scope.pathname + ':';
const cacheName = prefix + VERSION;
const integrity = /* build integrity */ {};
const assetURL = file => new URL(file + (file.startsWith('icons/') ? '?v=__ICON_VERSION__' :
  /\.(css|js)$/.test(file) ? '?b=' + build : ''), scope);
const urls = new Set(Object.keys(integrity).map(file => assetURL(file).href));
const index = new URL('index.html', scope).href;
let checking;

function appPage(url) {
  return url.origin === scope.origin && (url.pathname === scope.pathname ||
    url.pathname === new URL(index).pathname);
}

function ready(client) {
  return new Promise(resolve => {
    const channel = new MessageChannel();
    const finish = result => { clearTimeout(timer); channel.port1.close(); resolve(result); };
    const timer = setTimeout(() => finish(false), 1200);
    channel.port1.onmessage = event => finish(event.data === true);
    try { client.postMessage('bcm-update-ready', [channel.port2]); }
    catch { finish(false); }
  });
}

async function activateWhenReady() {
  const appClients = async () => (await self.clients.matchAll({type:'window', includeUncontrolled:true}))
    .filter(client => appPage(new URL(client.url)));
  const clients = await appClients();
  if (!(await Promise.all(clients.map(ready))).every(Boolean)) return;
  const checked = new Set(clients.map(client => client.id));
  if ((await appClients()).every(client => checked.has(client.id))) await self.skipWaiting();
}

self.addEventListener('install', event => {
  event.waitUntil((async () => {
    const cache = await caches.open(cacheName);
    try {
      await cache.addAll(Object.entries(integrity).map(([file, hash]) => new Request(assetURL(file), {
        cache:'reload', redirect:'error', credentials:'omit', integrity:hash,
      })));
    } catch (error) {
      await caches.delete(cacheName);
      throw error;
    }
  })());
});

self.addEventListener('activate', event => {
  event.waitUntil((async () => {
    await Promise.all((await caches.keys()).filter(key => key.startsWith(prefix) && key !== cacheName)
      .map(key => caches.delete(key)));
    await self.clients.claim();
  })());
});

self.addEventListener('message', event => {
  if (!event.source || !appPage(new URL(event.source.url))) return;
  if (event.data === 'bcm-update-build') event.ports[0]?.postMessage(build);
  if (event.data === 'bcm-update-activate') {
    // Recheck once if a second tab becomes ready while a round is in progress.
    if (checking) {
      checking.again = true;
      event.waitUntil(checking.promise);
      return;
    }
    const round = {};
    checking = round;
    round.promise = (async () => {
      do {
        round.again = false;
        await activateWhenReady();
      } while (round.again);
    })().finally(() => { checking = null; });
    event.waitUntil(round.promise);
  }
});

self.addEventListener('fetch', event => {
  const req = event.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  const target = req.mode === 'navigate' && appPage(url) ? index : urls.has(url.href) ? url.href : null;
  if (target) {
    event.respondWith(caches.open(cacheName).then(async cache => await cache.match(target) || fetch(req)));
  }
});
