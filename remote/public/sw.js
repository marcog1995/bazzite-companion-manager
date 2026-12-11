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

const release = VERSION.slice(0,VERSION.lastIndexOf('-'));
const floorCache = 'bcm-shell-version:' + scope.pathname;
const floorKey = new URL('.bcm-activated-shell',scope).href;

function compareRelease(a,b) {
  const right = b.split('.').map(Number);
  return a.split('.').map(Number).map((part,i) => part-right[i]).find(Boolean) || 0;
}

async function currentVersionAllowed() {
  const response = await (await caches.open(floorCache)).match(floorKey);
  const installed = response && await response.text();
  return !installed || !/^\d+\.\d+\.\d+$/.test(installed) || compareRelease(release,installed) >= 0;
}

async function completeShell() {
  const cache = await caches.open(cacheName);
  const keys = new Set((await cache.keys()).map(key => key.url));
  if (![...urls].every(url => keys.has(url))) return null;
  const response = await cache.match(index);
  return response?.ok ? response : null;
}

async function openShell() {
  const allowed = await currentVersionAllowed().catch(() => false);
  const cached = allowed && await completeShell().catch(() => null);
  if (cached) return cached;
  if (allowed) repairing ??= (async () => {
    const cache = await caches.open(cacheName);
    const keys = new Set((await cache.keys()).map(key => key.url));
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(),4000);
    try {
      await cache.addAll([...files].filter(file => !keys.has(assetURL(file).href))
        .map(file => new Request(assetRequest(file),{signal:controller.signal})));
    } finally { clearTimeout(timeout); }
    return completeShell(cacheName);
  })().catch(() => null).finally(() => { repairing = null; });
  const repaired = await repairing;
  return repaired || new Response(
    '<!doctype html><html lang="en"><meta name="viewport" content="width=device-width, initial-scale=1">' +
    '<title>BCM Remote</title><h1>BCM Remote</h1><p>The installed app files are unavailable. ' +
    'Connect to your PC and reopen BCM Remote to restore offline access.</p><a href="./">Try again</a></html>',
    {headers:{'Content-Type':'text/html; charset=utf-8','Cache-Control':'no-store'}});
}

async function serveAsset(url, file) {
  const cache = await caches.open(cacheName);
  const current = await cache.match(url.href);
  if (current) return current;
  for (const name of urls.has(url.href) ? [] : await olderCaches()) {
    const response = await (await caches.open(name)).match(url.href);
    if (response) return response;
  }
  if (!urls.has(url.href)) return Response.error();
  const response = await fetch(assetRequest(file));
  if (response.ok) await cache.put(url.href,response.clone()).catch(() => {});
  return response;
}

function ready(client, message = 'bcm-update-ready') {
  return new Promise(resolve => {
    const channel = new MessageChannel();
    const finish = result => { clearTimeout(timer); channel.port1.close(); resolve(result); };
    const timer = setTimeout(() => finish(false), 1200);
    channel.port1.onmessage = event => finish(event.data === true);
    try { client.postMessage(message, [channel.port2]); }
    catch { finish(false); }
  });
}

const appClients = async () => (await self.clients.matchAll({type:'window', includeUncontrolled:true}))
  .filter(client => appPage(new URL(client.url)));

async function activateWhenReady() {
  const clients = await appClients();
  if (!(await Promise.all(clients.map(client => ready(client)))).every(Boolean)) return;
  const checked = new Set(clients.map(client => client.id));
  if ((await appClients()).every(client => checked.has(client.id)) &&
      await currentVersionAllowed() && await completeShell()) await self.skipWaiting();
}

async function retireUnusedAssets() {
  const prior = (await olderCaches()).filter(key => {
    const version = /^([0-9.]+)-[a-f0-9]{16}$/.exec(key.slice(prefix.length))?.[1];
    return version && compareRelease(version,release) <= 0;
  });
  if (!prior.length) return;
  const clients = await appClients();
  if (!(await Promise.all(clients.map(client => ready(client,{type:'bcm-current-shell',build})))).every(Boolean)) return;
  const checked = new Set(clients.map(client => client.id));
  if ((await appClients()).every(client => checked.has(client.id)))
    await Promise.all(prior.map(key => caches.delete(key)));
}

self.addEventListener('install', event => {
  event.waitUntil((async () => {
    if (!await currentVersionAllowed()) throw Error('An older BCM Remote release cannot replace the installed version.');
    const existed = (await caches.keys()).includes(cacheName);
    if (existed && await completeShell()) return;
    const cache = await caches.open(cacheName);
    try {
      await cache.addAll([...files].map(assetRequest));
    } catch (error) {
      if (!existed) await caches.delete(cacheName);
      throw error;
    }
  })());
});

self.addEventListener('activate', event => {
  event.waitUntil((async () => {
    if (!await currentVersionAllowed() || !await completeShell()) return;
    await (await caches.open(floorCache)).put(floorKey,new Response(release));
    // Keep an exact-match asset cache for pages finishing a controlled reload.
    // It is never a navigation shell and cannot set the installed version.
    const older = (await olderCaches()).filter(key => {
      const version = /^([0-9.]+)-[a-f0-9]{16}$/.exec(key.slice(prefix.length))?.[1];
      return !version || compareRelease(version,release) <= 0;
    });
    const [, ...obsolete] = older;
    await Promise.all(obsolete.map(key => caches.delete(key)));
    await self.clients.claim();
  })());
});

self.addEventListener('message', event => {
  if (!event.source || !appPage(new URL(event.source.url))) return;
  if (event.data === 'bcm-update-build') {
    event.waitUntil(completeShell().then(shell => event.ports[0]?.postMessage(shell ? build : '')));
  }
  if (event.data === 'bcm-update-version') {
    event.waitUntil(completeShell().then(shell => {
      event.ports[0]?.postMessage(shell ? {build,version:release} : null);
    }));
  }
  if (event.data === 'bcm-retire-assets') event.waitUntil(retireUnusedAssets());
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
