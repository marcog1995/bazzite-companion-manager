const VERSION = '__REMOTE_VERSION__-__BUILD_ID__';
const build = '__BUILD_ID__';
const scope = new URL(self.registration.scope);
const prefix = 'bcm-remote:' + scope.pathname + ':';
const cacheName = prefix + VERSION;
const integrity = /* build integrity */ {};
const assetURL = file => new URL(file + (file.startsWith('icons/') ? '?v=__ICON_VERSION__' :
  /\.(css|js)$/.test(file) ? '?b=' + build : ''), scope);
const urls = new Set(Object.keys(integrity).map(file => assetURL(file).href));
const files = new Set(Object.keys(integrity));
const index = new URL('index.html', scope).href;
let checking;
let repairing;

function appPage(url) {
  return url.origin === scope.origin && (url.pathname === scope.pathname ||
    url.pathname === new URL(index).pathname);
}

function assetRequest(file) {
  return new Request(assetURL(file), {
    cache:'reload', redirect:'error', credentials:'omit', integrity:integrity[file],
  });
}

async function olderCaches() {
  return (await caches.keys()).filter(key => key.startsWith(prefix) && key !== cacheName).reverse();
}

async function completeShell(name) {
  const cache = await caches.open(name);
  const keys = new Set((await cache.keys()).map(key => key.url));
  if (name === cacheName) {
    if (![...urls].every(url => keys.has(url))) return null;
  } else {
    const previousBuild = name.split('-').at(-1);
    if (!/^[a-f0-9]{16}$/.test(previousBuild)) return null;
    const paths = new Set([...keys].map(key => {
      const url = new URL(key);
      if (url.origin !== scope.origin || !url.pathname.startsWith(scope.pathname)) return '';
      const file = url.pathname.slice(scope.pathname.length);
      if (/\.(css|js)$/.test(file) && url.search !== '?b='+previousBuild) return '';
      return file;
    }));
    if (![...files].every(file => paths.has(file))) return null;
  }
  const response = await cache.match(index);
  return response?.ok ? {response,build:name.split('-').at(-1)} : null;
}

async function savedShell() {
  for (const name of [cacheName,...await olderCaches()]) {
    const shell = await completeShell(name);
    if (shell) return shell;
  }
  return null;
}

async function openShell() {
  const cached = await savedShell().catch(() => null);
  if (cached) return cached.response;
  repairing ??= (async () => {
    const cache = await caches.open(cacheName);
    const keys = new Set((await cache.keys()).map(key => key.url));
    await cache.addAll([...files].filter(file => !keys.has(assetURL(file).href)).map(assetRequest));
    return completeShell(cacheName);
  })().catch(() => null).finally(() => { repairing = null; });
  const repaired = await repairing;
  return repaired?.response || new Response(
    '<!doctype html><html lang="en"><meta name="viewport" content="width=device-width, initial-scale=1">' +
    '<title>BCM Remote</title><h1>BCM Remote</h1><p>The saved app files are incomplete. ' +
    'Connect to your PC and reopen BCM Remote to restore offline access.</p><a href="./">Try again</a></html>',
    {headers:{'Content-Type':'text/html; charset=utf-8','Cache-Control':'no-store'}});
}

async function serveAsset(url, file) {
  const cache = await caches.open(cacheName);
  const current = await cache.match(url.href);
  if (current) return current;
  for (const name of await olderCaches()) {
    const response = await (await caches.open(name)).match(url.href);
    if (response) return response;
  }
  if (!urls.has(url.href)) return Response.error();
  const response = await fetch(assetRequest(file));
  if (response.ok) await cache.put(url.href,response.clone()).catch(() => {});
  return response;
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
      await cache.addAll([...files].map(assetRequest));
    } catch (error) {
      await caches.delete(cacheName);
      throw error;
    }
  })());
});

self.addEventListener('activate', event => {
  event.waitUntil((async () => {
    let retained = false;
    for (const key of await olderCaches()) {
      if (!retained && await completeShell(key)) { retained = true; continue; }
      await caches.delete(key);
    }
    await self.clients.claim();
  })());
});

self.addEventListener('message', event => {
  if (!event.source || !appPage(new URL(event.source.url))) return;
  if (event.data === 'bcm-update-build') {
    event.waitUntil(savedShell().then(shell => event.ports[0]?.postMessage(shell?.build || '')));
  }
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
  if (req.mode === 'navigate' && appPage(url)) {
    event.respondWith(openShell());
    return;
  }
  if (url.origin !== scope.origin || !url.pathname.startsWith(scope.pathname)) return;
  const file = url.pathname.slice(scope.pathname.length);
  if (files.has(file) && (urls.has(url.href) ||
      (/\.(css|js)$/.test(file) && /^\?b=[a-f0-9]{16}$/.test(url.search)) ||
      (file.startsWith('icons/') && /^\?v=[a-f0-9]{16}$/.test(url.search))))
    event.respondWith(serveAsset(url,file));
});
