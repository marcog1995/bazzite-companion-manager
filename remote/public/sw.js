const VERSION = '__REMOTE_VERSION__-__BUILD_ID__';
const scope = new URL(self.registration.scope);
const prefix = 'bcm-remote:' + scope.pathname + ':';
const cacheName = prefix + VERSION;
const assets = [
  'index.html', 'styles.css', 'app.js', 'model.js', 'storage.js', 'ui.js', 'pdf.js', 'scanner.js', 'qr-worker.js',
  'display-layout.js', 'desktop-viewer.js', 'desktop-keyboard.js', 'desktop-audio.js',
  'vendor/jsQR-1.4.0.js', 'vendor/jsQR-LICENSE.txt',
  'guide.txt', 'manifest.webmanifest', 'icons/icon-192.png', 'icons/icon-512.png', 'icons/apple-touch-icon.png', 'icons/favicon.png',
];
const assetURL = file => new URL(file + (file.startsWith('icons/') ? '?v=__ICON_VERSION__' : ''), scope);
const urls = new Set(assets.map(file => assetURL(file).href));
const index = new URL('index.html', scope).href;
const integrity = /* build integrity */ {};

self.addEventListener('install', event => {
  event.waitUntil(caches.open(cacheName).then(cache =>
    cache.addAll(assets.map(file => new Request(assetURL(file), {
      cache:'reload', redirect:'error', credentials:'omit', integrity:integrity[file] || '',
    })))));

});
self.addEventListener('activate', event => {
  event.waitUntil((async () => {
    await Promise.all((await caches.keys()).filter(key => key.startsWith(prefix) && key !== cacheName).map(key => caches.delete(key)));
    await self.clients.claim();
  })());
});
self.addEventListener('message', event => {
  if (event.data === 'apply-update') event.waitUntil(self.skipWaiting());
});
self.addEventListener('fetch', event => {
  const req = event.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  const appNavigation = req.mode === 'navigate' && url.origin === scope.origin && !url.search &&
    (url.pathname === scope.pathname || url.href === index);
  if (appNavigation || urls.has(url.href)) {
    event.respondWith(caches.open(cacheName).then(async cache =>
      await cache.match(appNavigation ? index : url.href) || fetch(req)));
  }
});
