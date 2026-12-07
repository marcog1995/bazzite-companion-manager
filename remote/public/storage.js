const DATABASE = 'bsm-remote';
const VERSION = 3;

function connect() {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(DATABASE, VERSION);
    request.onupgradeneeded = ({oldVersion}) => {
      const db = request.result;
      if (oldVersion < 1) {
        db.createObjectStore('pcs', {keyPath:'id'});
        db.createObjectStore('settings');
      }
      if (oldVersion > 0) {
        const cursor = request.transaction.objectStore('pcs').openCursor();
        cursor.onsuccess = () => {
          const row = cursor.result;
          if (!row) return;
          const {mac, wake, ...legacy} = row.value;
          const pc = {autoSync:true, favorites:[], scopes:[], ...legacy, serial:legacy.serial ?? 0};
          pc.favorites = pc.favorites.filter(item => !['wake','wake-on-lan','wol'].includes(item?.id));
          row.update(pc);
          row.continue();
        };
      }
    };
    request.onblocked = () => reject(Error('Close other BSM Remote windows to finish updating local storage.'));
    request.onerror = () => reject(request.error);
    request.onsuccess = () => {
      request.result.onversionchange = () => request.result.close();
      resolve(request.result);
    };
  });
}
let database;
function db() { return database ??= connect(); }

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

export function removePC(id) { return use('pcs', 'readwrite', store => store.delete(id)); }
export function getSetting(key) {
  return use('settings', 'readonly', (store, done) => {
    const request = store.get(key);
    request.onsuccess = () => done(request.result);
  });
}
export function putSetting(key, value) { return use('settings', 'readwrite', store => store.put(value, key)); }
