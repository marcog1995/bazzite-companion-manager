"""Private, device-scoped file staging for the existing BCM Remote service."""
from contextlib import contextmanager, closing
from pathlib import Path
import ctypes
import errno
import fcntl
from functools import lru_cache
import hashlib
import logging
import os
import re
import sqlite3
import stat
import subprocess
import time
import uuid

import bcm_paths
import remote_access as access

SCOPE = 'file-transfer'
MAX_FILE = 8 * 1024**3
MAX_SPOOL = 32 * 1024**3
RESERVE = 256 * 1024**2
RETENTION = 7 * 86400
RETENTION_DAYS = (3600, 86400, 3 * 86400, RETENTION, 30 * 86400)
PENDING_STATES = "state IN ('ready','transferring','publishing')"
EXPIRY = f"COALESCE(expires, created + {RETENTION})"
ROW_FIELDS = "id,device,direction,name,size,created,updated,state,published,bytes,delivered,downloadBytes"
STALE = 3600
CHUNK = 256 * 1024
ID = re.compile(r'[a-f0-9]{32}')
DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
LOG = logging.getLogger(__name__)


class TransferError(ValueError):
    """An error safe to display without exposing local paths."""


def identifier(value):
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise TransferError('Invalid transfer identifier.')
    return value


def filename(value):
    if (not isinstance(value, str) or not value.strip() or value in {'.', '..'} or
            value.startswith('.bcm-part-') or any(
                char in '/\\' or ord(char) < 32 or ord(char) == 127 for char in value)):
        raise TransferError('Choose a file with a valid name.')
    try:
        if len(value.encode('utf-8')) > 255:
            raise TransferError('The file name exceeds 255 UTF-8 bytes.')
    except UnicodeError:
        raise TransferError('The file name is not valid Unicode.') from None
    return value


@contextmanager
def directory(path):
    if not path.is_absolute() or '..' in path.parts:
        raise TransferError('Choose an absolute receive folder.')
    fd = os.open('/', DIRECTORY)
    try:
        for part in path.parts[1:]:
            next_fd = os.open(part, DIRECTORY, dir_fd=fd)
            os.close(fd)
            fd = next_fd
        yield fd
    finally:
        os.close(fd)


@lru_cache(maxsize=1)
def default_folder():
    try:
        output = subprocess.run(['xdg-user-dir', 'DOWNLOAD'], capture_output=True,
                                text=True, timeout=2, check=True).stdout.strip()
        downloads = Path(output)
    except (OSError, subprocess.SubprocessError):
        downloads = Path()
    if not downloads.is_absolute() or downloads == Path.home():
        downloads = Path.home() / 'Downloads'
    return downloads.resolve() / 'BCM'


def authorized(device):
    return SCOPE in access.devices().get(device, {}).get('scopes', ())


@contextmanager
def maintenance_gate(*, exclusive=False):
    """Keep cleanup from racing a user-owned staging operation."""
    path = bcm_paths.runtime_dir() / 'file-transfers.lock'
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(fd, (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB)
        except BlockingIOError:
            raise TransferError('Finish or cancel active file transfers before continuing.') from None
        yield
    finally:
        os.close(fd)


def publish_name(fd, part, name):
    """Use an atomic no-replace operation on local filesystems."""
    try:
        os.link(part, name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
        return
    except OSError as error:
        if error.errno not in (errno.EPERM, errno.EOPNOTSUPP, errno.ENOSYS):
            raise
    # Some removable media filesystems support no-replace rename but no
    # hard links. Both operations preserve existing names atomically.
    rename = getattr(ctypes.CDLL(None,use_errno=True),'renameat2',None)
    if rename is None:
        raise TransferError('This receive folder cannot publish files without overwriting existing names.')
    rename.argtypes = [ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint]
    rename.restype = ctypes.c_int
    if rename(fd,os.fsencode(part),fd,os.fsencode(name),1) != 0:
        code = ctypes.get_errno()
        if code in (errno.EINVAL,errno.EOPNOTSUPP,errno.ENOSYS):
            raise TransferError('This receive folder cannot publish files without overwriting existing names.')
        raise OSError(code,os.strerror(code))


def matches_published(fd, name, size, digest):
    try:
        handle = os.open(name,os.O_NOFOLLOW | os.O_NONBLOCK | os.O_RDONLY,dir_fd=fd)
    except OSError:
        return False
    with os.fdopen(handle,'rb') as stream:
        info = os.fstat(stream.fileno())
        return (stat.S_ISREG(info.st_mode) and info.st_size == size and
                hashlib.file_digest(stream,'sha256').hexdigest() == digest)


class Transfers:
    def __init__(self, base=None):
        self.base = Path(base) if base is not None else access.ROOT
        self.root = self.base / 'file-transfers'
        self.settings = self.root / 'settings.json'

    @contextmanager
    def database(self, write=False):
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = self.root.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise TransferError('BCM transfer storage must be a private directory.')
        try:
            with closing(sqlite3.connect(self.root / 'queue.sqlite', timeout=4)) as db, db:
                db.row_factory = sqlite3.Row
                db.execute('''CREATE TABLE IF NOT EXISTS transfers (
                    id TEXT PRIMARY KEY, device TEXT NOT NULL, direction TEXT NOT NULL,
                    name TEXT NOT NULL, size INTEGER NOT NULL, created INTEGER NOT NULL,
                    updated INTEGER NOT NULL, state TEXT NOT NULL, digest TEXT,
                    folder TEXT, published TEXT, bytes INTEGER NOT NULL DEFAULT 0, delivered INTEGER, expires INTEGER, downloadBytes INTEGER
                )''')
                if db.execute('PRAGMA user_version').fetchone()[0] < 2:
                    with db:
                        db.execute('BEGIN IMMEDIATE')
                        columns = {row['name'] for row in db.execute('PRAGMA table_info(transfers)')}
                        if 'expires' not in columns:
                            db.execute('ALTER TABLE transfers ADD COLUMN expires INTEGER')
                        if 'downloadBytes' not in columns:
                            db.execute('ALTER TABLE transfers ADD COLUMN downloadBytes INTEGER')
                        db.execute('PRAGMA user_version=2')
                if write:
                    db.execute('BEGIN IMMEDIATE')
                yield db
        except sqlite3.Error:
            raise TransferError('The private file transfer queue is unavailable. Try again shortly.') from None

    def notify(self, *, progress=False):
        try:
            marker = 'file-transfer-progress.json' if progress else 'file-transfer-changes.json'
            access.write(self.base / marker, {'stamp': time.time_ns()})
        except (OSError, ValueError):
            LOG.warning('Could not send file transfer change notification.')

    def folder(self):
        configured = access.read(self.settings, {}).get('folder')
        return Path(configured) if configured else default_folder()

    @contextmanager
    def receive_directory(self, path=None):
        path = self.folder() if path is None else path
        managed = (self.base.resolve(), bcm_paths.config_dir().resolve(),
                   bcm_paths.data_dir().resolve(), bcm_paths.cache_dir().resolve())
        if any(path.is_relative_to(root) for root in managed):
            raise TransferError('Choose a receive folder outside BCM application storage.')
        try:
            if not access.read(self.settings, {}).get('folder') and path == default_folder():
                path.parent.mkdir(parents=True, exist_ok=True)
                with directory(path.parent) as parent:
                    try:
                        os.mkdir(path.name, 0o700, dir_fd=parent)
                    except FileExistsError:
                        pass
            with directory(path) as fd:
                if not os.access('.', os.W_OK | os.X_OK, dir_fd=fd, effective_ids=True):
                    raise PermissionError
                yield fd
        except (FileNotFoundError, NotADirectoryError, PermissionError):
            raise TransferError('The selected receive folder is unavailable or not writable.') from None

    def set_folder(self, path):
        target = Path(path).resolve(strict=True)
        with self.receive_directory(target), self.database(write=True):
            access.write(self.settings, {**access.read(self.settings, {}), 'folder': str(target)})
        self.notify()

    def retention(self):
        value = access.read(self.settings, {}).get('retention')
        return value if value in RETENTION_DAYS else RETENTION

    def set_retention(self, value):
        if type(value) is not int or value not in RETENTION_DAYS:
            raise TransferError('Select a supported retention period.')
        with self.database(write=True):
            access.write(self.settings, {**access.read(self.settings, {}), 'retention': value})
        self.notify()

    def clear_activity(self):
        with self.database(write=True):
            access.write(self.settings, {**access.read(self.settings, {}), 'activitySince': time.time()})
        self.notify()

    def activity(self):
        if not self.root.exists():
            return {'recent': [], 'pending': [], 'stagedBytes': 0}
        with self.database() as db:
            since = access.read(self.settings, {}).get('activitySince', 0)
            recent = db.execute(f'SELECT {ROW_FIELDS} FROM transfers WHERE updated>? ORDER BY updated DESC,id LIMIT 3',
                                (since,)).fetchall()
            pending = db.execute(f'SELECT {ROW_FIELDS} FROM transfers WHERE {PENDING_STATES} ORDER BY created,id').fetchall()
        staged = sum(row['size'] if row['state'] == 'ready' else row['bytes']
                     for row in pending if row['direction'] == 'sent')
        def activity_row(row):
            result = dict(row)
            if result['downloadBytes'] is not None and time.time()-result['updated'] < 20:
                result['state'] = 'downloading'
            return result
        return {'recent': [activity_row(row) for row in recent], 'pending': [activity_row(row) for row in pending],
                'stagedBytes': staged}

    def clear_staged(self):
        if not self.root.exists():
            return
        with maintenance_gate(exclusive=True), self.database(write=True) as db:
            rows = db.execute("SELECT id FROM transfers WHERE direction='sent' AND state='ready'").fetchall()
            for row in rows:
                (self.root/identifier(row['id'])).unlink(missing_ok=True)
                db.execute("UPDATE transfers SET state='cancelled', updated=? WHERE id=?", (time.time(),row['id']))
        self.notify()

    def verify_space(self, fd, size):
        space = os.fstatvfs(fd)
        if space.f_bavail * space.f_frsize < size + RESERVE:
            raise TransferError('There is not enough free disk space for this file.')

    def reserve(self, key, device, direction, name, size, folder=None):
        identifier(key)
        filename(name)
        if type(size) is not int or not 0 <= size <= MAX_FILE:
            raise TransferError('Each file must be at most 8 GiB.')
        now = int(time.time())
        with self.database(write=True) as db:
            existing = db.execute('SELECT * FROM transfers WHERE id=?', (key,)).fetchone()
            if existing is not None:
                if (existing['device'], existing['direction'], existing['name'], existing['size']) != (device, direction, name, size):
                    raise PermissionError
                if existing['state'] in ('completed', 'publishing'):
                    return dict(existing)
                if existing['state'] not in ('failed', 'cancelled'):
                    raise TransferError('This transfer is already in progress.')
            count, total = db.execute(
                "SELECT COUNT(*), COALESCE(SUM(size),0) FROM transfers WHERE state IN ('transferring','ready','publishing')"
            ).fetchone()
            if count >= 128 or total + size > MAX_SPOOL:
                raise TransferError('The file transfer queue is full.')
            db.execute('''INSERT OR REPLACE INTO transfers
                (id,device,direction,name,size,created,updated,state,folder,expires)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'transferring', ?, ?)''',
                (key, device, direction, name, size, now, time.time(), folder,
                 now + self.retention() if direction == 'sent' else None))
        return None

    def heartbeat(self, key, device, verify, size, fd):
        verify()
        self.verify_space(fd, 0)
        with self.database(write=True) as db:
            cursor = db.execute("UPDATE transfers SET updated=?, bytes=? WHERE id=? AND device=? AND state='transferring'",
                                (time.time(), size, key, device))
            if cursor.rowcount != 1:
                raise TransferError('The transfer was cancelled.')
        self.notify(progress=True)

    def copy(self, source, destination, size, check):
        remaining = size
        sha = hashlib.sha256()
        check(0)
        last = time.monotonic()
        while remaining:
            content = source.read(min(remaining, CHUNK))
            if not content:
                raise TransferError('The connection ended before this file was complete.')
            destination.write(content)
            sha.update(content)
            remaining -= len(content)
            now = time.monotonic()
            if now - last >= 1:
                check(size - remaining)
                last = now
        destination.flush()
        os.fsync(destination.fileno())
        check(size)
        return sha.hexdigest()

    def state(self, key, old, new, digest=None):
        with self.database(write=True) as db:
            cursor = db.execute('UPDATE transfers SET state=?, updated=?, digest=COALESCE(?,digest) WHERE id=? AND state=?',
                                (new, time.time(), digest, key, old))
        return cursor.rowcount == 1

    def receive(self, key, device, name, size, source, verify):
        identifier(key)
        filename(name)
        path = self.folder()
        prior = self.reserve(key, device, 'received', name, size, str(path))
        if prior and prior['state'] == 'completed':
            if prior['folder']:
                self.clear_part(key, Path(prior['folder']))
            return {'state': 'completed', 'name': prior['published']}
        if prior:
            path = Path(prior['folder'])
        part = '.bcm-part-' + key
        try:
            with self.receive_directory(path) as fd:
                if not prior:
                    try:
                        self.verify_space(fd, size)
                        handle = os.open(part, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600, dir_fd=fd)
                        with os.fdopen(handle, 'wb') as destination:
                            digest = self.copy(source, destination, size, lambda transferred: self.heartbeat(key, device, verify, transferred, destination.fileno()))
                        if not self.state(key, 'transferring', 'publishing', digest):
                            raise TransferError('The transfer was cancelled.')
                    except BaseException:
                        if 'handle' in locals():
                            try:
                                os.unlink(part, dir_fd=fd)
                            except FileNotFoundError:
                                pass
                        raise
                verify()
                published = self.publish(fd, part, key, name)
                self.clear_part(key, path, fd=fd)
        except (OSError, ValueError):
            if self.state(key, 'transferring', 'failed'):
                self.notify()
            raise
        self.notify()
        return {'state': 'completed', 'name': published}

    def publish(self, fd, part, key, name):
        # Record the candidate before linking. On a retry a matching inode
        # proves which name was published, even after an interrupted response.
        with self.database(write=True) as db:
            row = db.execute('SELECT state,published,size,digest FROM transfers WHERE id=?', (key,)).fetchone()
            if row['state'] == 'completed':
                return row['published']
            if row['state'] != 'publishing':
                raise TransferError('The transfer was cancelled.')
            previous = row['published']
        stem, extension = os.path.splitext(name)
        for index in range(10_000):
            suffix = f' ({index})' if index else ''
            limit = 255 - len((suffix + extension).encode())
            if limit < 1:
                stem, extension, limit = name, '', 255 - len(suffix)
            candidate = previous or (stem.encode()[:limit].decode('utf-8', 'ignore') + suffix + extension)
            with self.database(write=True) as db:
                row = db.execute('SELECT state,published,size,digest FROM transfers WHERE id=?', (key,)).fetchone()
                if row['state'] == 'completed':
                    return row['published']
                db.execute('UPDATE transfers SET published=? WHERE id=?', (candidate, key))
            with self.database(write=True) as db:
                row = db.execute('SELECT state,published,size,digest FROM transfers WHERE id=?', (key,)).fetchone()
                if row['state'] == 'completed':
                    return row['published']
                if row['state'] != 'publishing' or row['published'] != candidate:
                    raise TransferError('This file is being finalized.')
                try:
                    source = os.stat(part, dir_fd=fd, follow_symlinks=False)
                except FileNotFoundError:
                    # An interrupted no-replace rename may already have published
                    # the complete file under the recorded candidate.
                    if previous != candidate or not matches_published(fd,candidate,row['size'],row['digest']):
                        raise TransferError('The incomplete file is unavailable.') from None
                else:
                    if not stat.S_ISREG(source.st_mode):
                        raise TransferError('The incomplete file is unavailable.')
                    try:
                        publish_name(fd,part,candidate)
                    except FileExistsError:
                        existing = os.stat(candidate, dir_fd=fd, follow_symlinks=False)
                        if (source.st_dev, source.st_ino) != (existing.st_dev, existing.st_ino):
                            previous = None
                            continue
                os.fsync(fd)
                db.execute("UPDATE transfers SET state='completed', updated=? WHERE id=?",
                           (time.time(), key))
                return candidate
        raise TransferError('Too many files have this name. Choose a different name.')

    def clear_part(self, key, path, *, fd=None):
        def unlink(directory_fd):
            try:
                os.unlink('.bcm-part-' + key, dir_fd=directory_fd)
                os.fsync(directory_fd)
            except FileNotFoundError:
                pass

        if fd is None:
            with directory(path) as directory_fd:
                unlink(directory_fd)
        else:
            unlink(fd)
        with self.database(write=True) as db:
            db.execute('UPDATE transfers SET folder=NULL WHERE id=?', (key,))


    def enqueue(self, key, device, path):
        identifier(key)
        identifier(device)
        if not authorized(device):
            raise PermissionError
        path = Path(path)
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as source:
            before = os.fstat(source.fileno())
            if not stat.S_ISREG(before.st_mode):
                raise TransferError('Choose a regular file.')
            part = self.root / (key + '.part')
            self.reserve(key, device, 'sent', path.name, before.st_size)
            self.notify()
            try:
                with part.open('xb') as destination:
                    self.verify_space(destination.fileno(), before.st_size)
                    def verify():
                        if not authorized(device):
                            raise PermissionError
                    digest = self.copy(source, destination, before.st_size, lambda transferred: self.heartbeat(key, device, verify, transferred, destination.fileno()))
                    after = os.fstat(source.fileno())
                    if (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (after.st_size, after.st_mtime_ns, after.st_ctime_ns):
                        raise TransferError('The source file changed. Select it again.')
                os.replace(part, self.root / key)
                with directory(self.root.resolve()) as fd:
                    os.fsync(fd)
                if not self.state(key, 'transferring', 'ready', digest):
                    raise TransferError('The transfer was cancelled.')
            except BaseException:
                self.state(key, 'transferring', 'failed')
                part.unlink(missing_ok=True)
                (self.root / key).unlink(missing_ok=True)
                self.notify()
                raise
        self.notify()
        return key

    def rows(self, device=None):
        if not self.root.exists():
            return []
        with self.database() as db:
            fields = ROW_FIELDS
            if device is None:
                query = f'SELECT {fields} FROM transfers ORDER BY created DESC LIMIT 300'
                return [dict(row) for row in db.execute(query)]
            return [dict(row) for row in db.execute(f"""SELECT {fields} FROM transfers WHERE device=?
                        AND direction='sent' AND state='ready' AND {EXPIRY}>? ORDER BY created DESC""",
                        (device, time.time()))]

    def count(self, device):
        return sum(not row['delivered'] for row in self.rows(device))

    def remove(self, key, *, device=None):
        identifier(key)
        with self.database(write=True) as db:
            row = db.execute('SELECT * FROM transfers WHERE id=?', (key,)).fetchone()
            if row is None or (device is not None and (row['device'] != device or row['direction'] != 'sent')):
                raise PermissionError
            if row['state'] not in ('ready', 'transferring'):
                return
            state = 'declined' if device is not None else 'cancelled'
            db.execute('UPDATE transfers SET state=?, updated=? WHERE id=?', (state, time.time(), key))
            if row['direction'] == 'sent' and row['state'] == 'ready':
                (self.root / key).unlink(missing_ok=True)
        self.notify()

    def check_download(self, key, device):
        with self.database() as db:
            if not db.execute("SELECT 1 FROM transfers WHERE id=? AND device=? AND state='ready'",
                              (key, device)).fetchone():
                raise PermissionError

    def download_progress(self, key, device, transferred):
        with self.database(write=True) as db:
            changed = db.execute("""UPDATE transfers SET downloadBytes=?, updated=?
                                    WHERE id=? AND device=? AND state='ready'""",
                                 (transferred,time.time(),key,device)).rowcount
        if changed:
            self.notify(progress=True)


    def delivered(self, key, device):
        with self.database(write=True) as db:
            updated = db.execute("UPDATE transfers SET delivered=?, updated=?, downloadBytes=NULL WHERE id=? AND device=? AND state='ready'",
                                 (time.time(), time.time(), key, device)).rowcount
        if updated:
            self.notify()

    @contextmanager
    def download(self, key, device, *, exclusive=False):
        identifier(key)
        with self.database(write=True) as db:
            row = db.execute('SELECT * FROM transfers WHERE id=? AND device=?', (key, device)).fetchone()
            if not row or row['state'] != 'ready' or (row['expires'] or row['created'] + RETENTION) <= time.time():
                raise PermissionError
            fd = os.open(self.root / key, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            try:
                fcntl.flock(fd,(fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB)
            except OSError:
                os.close(fd)
                raise
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size != row['size']:
                raise TransferError('The staged file is incomplete.')
            yield stream, dict(row)

    def cleanup(self, *, discard=False):
        if not self.root.exists():
            return
        now = time.time()
        devices = access.devices()
        changed = False
        blocked = False
        with self.database(write=True) as db:
            for row in db.execute('SELECT * FROM transfers').fetchall():
                key = row['id']
                stale = row['updated'] < now - STALE
                expired = (row['expires'] or row['created'] + RETENTION) <= now
                revoked = SCOPE not in devices.get(row['device'], {}).get('scopes', ())
                state = row['state']
                orphan_part = row['folder'] and state in ('failed','cancelled','completed') and (stale or discard)
                if ((state == 'ready' and (expired or revoked or discard)) or
                        (state in ('transferring', 'publishing') and (stale or discard)) or orphan_part):
                    if row['direction'] == 'sent':
                        if state == 'ready' and expired and not (revoked or discard):
                            try:
                                with (self.root/key).open('rb') as staged:
                                    fcntl.flock(staged,fcntl.LOCK_EX | fcntl.LOCK_NB)
                            except BlockingIOError:
                                continue
                            except FileNotFoundError:
                                pass
                        for name in (key, key + '.part'):
                            (self.root / name).unlink(missing_ok=True)
                    elif row['folder']:
                        try:
                            with directory(Path(row['folder'])) as fd:
                                os.unlink('.bcm-part-' + key, dir_fd=fd)
                        except FileNotFoundError:
                            # An unplugged volume can return before the next cleanup.
                            if not Path(row['folder']).is_dir():
                                blocked = True
                                continue
                        except OSError:
                            blocked = True
                            continue
                    final = state if orphan_part else 'cancelled' if revoked or discard else 'expired' if expired else 'failed'
                    db.execute('UPDATE transfers SET state=?, updated=?, folder=NULL WHERE id=?', (final, now, key))
                    changed = True
                elif state not in ('ready', 'transferring', 'publishing') and row['updated'] < now - RETENTION:
                    db.execute('DELETE FROM transfers WHERE id=?', (key,))
        if changed:
            self.notify()
        if discard and blocked:
            raise TransferError('Reconnect the receive folder to remove unfinished BCM transfers.')
