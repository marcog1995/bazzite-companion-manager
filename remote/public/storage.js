const DATABASE = 'bcm-remote';
const VERSION = 1;

function connect() {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(DATABASE, VERSION);
    let failed = false;
    const fail = error => { failed = true; clearTimeout(timeout); reject(error); };
    const timeout = setTimeout(() => fail(Error('Local storage did not respond.')), 5000);
    request.onupgradeneeded = ({oldVersion}) => {
      const db = request.result;
      if (oldVersion === 0) {
        db.createObjectStore('pcs', {keyPath:'id'});
        db.createObjectStore('settings');
      }
    };
    request.onblocked = () => fail(Error('Close other BCM Remote windows to finish updating local storage.'));
    request.onerror = () => fail(request.error);
    request.onsuccess = () => {
      clearTimeout(timeout);
      if (failed) { request.result.close(); return; }
      request.result.onversionchange = () => { request.result.close(); database = undefined; };
      resolve(request.result);
    };
  });
}
let database;
function db() { return database ??= connect().catch(error => { database = undefined; throw error; }); }

async function use(store, mode, action) {
  const database = await db();
  return new Promise((resolve, reject) => {
    const transaction = database.transaction(store, mode);
    const target = transaction.objectStore(store);
    let result, failure;
    action(target, value => { result = value; }, error => { failure = error; transaction.abort(); });
    transaction.oncomplete = () => resolve(result);
    transaction.onabort = () => reject(failure || transaction.error || Error('Local storage transaction failed.'));
  });
}

export function pcs() {
  return use('pcs', 'readonly', (store, done) => {
    const request = store.getAll();
    request.onsuccess = () => done(request.result);
  });
}

export function putPC(pc) {
  return use('pcs', 'readwrite', (store, done, abort) => {
    const read = store.get(pc.id);
    read.onsuccess = () => {
      if ((read.result?.serial ?? 0) !== (pc.serial ?? 0) || (pc.serial > 0 && !read.result)) {
        const error = Error('This PC changed in another window. Review the latest data and retry.');
        error.name = 'StalePCError';
        abort(error);
        return;
      }
      const updated = {...pc, serial:(pc.serial ?? 0) + 1};
      if (!read.result) store.add(updated); else store.put(updated);
      done(updated);
    };
  });
}

export async function removePC(id) {
  const database = await db();
  return new Promise((resolve,reject) => {
    const transaction = database.transaction(['pcs','settings'],'readwrite');
    transaction.oncomplete = () => resolve();
    transaction.onabort = () => reject(transaction.error || Error('Could not remove the stored PC.'));
    transaction.objectStore('pcs').delete(id);
    const settings = transaction.objectStore('settings');
    for (const key of ['desktop','desktop-layout','desktop-quality','connection-mode','pointer-sensitivity'])
      settings.delete(key+':'+id);
  });
}
export function getSetting(key) {
  return use('settings', 'readonly', (store, done) => {
    const request = store.get(key);
    request.onsuccess = () => done(request.result);
  });
}
export function putSetting(key, value) { return use('settings', 'readwrite', store => store.put(value, key)); }
