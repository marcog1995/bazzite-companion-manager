const build = document.querySelector('meta[name="bcm-remote-build"]').content;
const version = document.querySelector('meta[name="bcm-remote-version"]').content;
const workers = globalThis.isSecureContext ? navigator.serviceWorker : undefined;

function accepts(offered) {
  if (!/^\d+\.\d+\.\d+$/.test(offered)) return false;
  const current = version.split('.').map(Number);
  const change = offered.split('.').map(Number).map((part,i) => part-current[i]).find(Boolean);
  return change === undefined || change > 0;
}

export function appUpdates(canReload, offlineReady) {
  let registration, checking, lastCheck = -Infinity, lastIncompatible = -Infinity;
  let incompatible = false;
  let waitingOffered, nextBuild, reloading, queued;

  function changed() {
    if (queued || reloading) return;
    queued = true;
    queueMicrotask(() => {
      queued = false;
      if (!canReload()) {
        waitingOffered = null;
        return;
      }
      if (nextBuild && document.visibilityState === 'visible') {
        reloading = true;
        location.reload();
        return;
      }
      const waiting = registration?.waiting;
      if (waiting && waiting !== waitingOffered && workers.controller) {
        waitingOffered = waiting;
        waiting.postMessage('bcm-update-activate');
      }
    });
  }

  function controllerChanged() {
    const controller = workers.controller;
    if (!controller) return;
    const channel = new MessageChannel();
    const timeout = setTimeout(() => channel.port1.close(), 1500);
    channel.port1.onmessage = ({data}) => {
      clearTimeout(timeout);
      channel.port1.close();
      if (controller !== workers.controller) return;
      const ready = !!data && /^[a-f0-9]{16}$/.test(data.build) && accepts(data.version);
      if (ready) offlineReady();
      if (ready && data.build === build) controller.postMessage('bcm-retire-assets');
      nextBuild = ready && data.build !== build;
      changed();
    };
    controller.postMessage('bcm-update-version', [channel.port2]);
  }

  function check(force = false) {
    changed();
    if (checking || navigator.onLine === false || document.visibilityState === 'hidden') return;
    const now = performance.now();
    if (!force && now - lastCheck < 2000) return;
    if (registration) {
      // pageshow, focus and visibilitychange often describe the same return.
      waitingOffered = null;
      checking = registration.update();
    } else if (!workers && incompatible) {
      checking = fetch(new URL('./index.html?bcm-update=1', location.href), {cache:'no-store', redirect:'error'})
        .then(async response => {
          if (!response.ok) return;
          const shell = new DOMParser().parseFromString(await response.text(), 'text/html');
          const offered = shell.querySelector('meta[name="bcm-remote-build"]')?.content;
          nextBuild = /^[a-f0-9]{16}$/.test(offered) && offered !== build &&
            accepts(shell.querySelector('meta[name="bcm-remote-version"]')?.content);
        });
    } else return;
    lastCheck = now;
    void checking.catch(() => {}).finally(() => { checking = null; changed(); });
  }

  function foreground() {
    if (document.visibilityState === 'visible') check();
  }

  async function start() {
    window.addEventListener('pageshow', foreground);
    window.addEventListener('focus', foreground);
    window.addEventListener('online', () => check(true));
    document.addEventListener('visibilitychange', foreground);
    if (!workers) return;
    workers.addEventListener('controllerchange', controllerChanged);
    workers.addEventListener('message', event => {
      if (event.data === 'bcm-update-ready') event.ports[0]?.postMessage(canReload());
      if (event.data?.type === 'bcm-current-shell') event.ports[0]?.postMessage(event.data.build === build);
    });
    workers.startMessages?.();
    try {
      registration = await workers.register(new URL('remote-worker.js', location.href), {updateViaCache:'none'});
      registration.addEventListener('updatefound', () => {
        registration.installing?.addEventListener('statechange', changed);
      });
      registration.installing?.addEventListener('statechange', changed);
      controllerChanged();
      if (registration.active) check();
      await workers.ready;
      if (workers.controller) controllerChanged();
    } catch { /* The online app works without offline support. */ }
  }

  function backend(endpoint, manager, retry = false) {
    if (endpoint !== location.origin || (!retry && typeof manager !== 'string')) return;
    if (!retry && !accepts(manager)) return;
    incompatible = retry || manager !== version;
    const interval = incompatible ? 30_000 : 60_000;
    if (performance.now() - lastIncompatible < interval) return;
    lastIncompatible = performance.now();
    check(incompatible);
  }

  return {start, changed, backend};
}
