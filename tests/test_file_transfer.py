"""File Transfer invariants exercised against isolated local storage."""
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
import errno
import hashlib
import os
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'sources'))
import file_transfer as files


class FileTransferTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(Path,'home',return_value=self.home))
        self.store = files.Transfers(self.home/'config')
        self.enterContext(patch.object(files.access,'ROOT',self.store.base))
        self.inbox = self.home/'receive'
        self.inbox.mkdir()
        self.store.set_folder(self.inbox)
        self.phone, self.tablet = 'a'*32, 'b'*32
        self.devices = {self.phone:{'scopes':[files.SCOPE]}, self.tablet:{'scopes':[files.SCOPE]}}
        self.enterContext(patch.object(files.access,'devices',side_effect=lambda: self.devices))

    def receive(self, key, name, data=b'example'):
        return self.store.receive(key, self.phone, name, len(data), BytesIO(data), lambda: None)

    def test_receive_zero_unicode_duplicate_and_idempotent_response(self):
        name = 'Récépissé ✉'
        self.assertEqual(self.receive('1'*32, name, b'')['name'], name)
        self.assertEqual((self.inbox/name).read_bytes(), b'')
        self.assertEqual(self.receive('2'*32, name)['name'], name+' (1)')
        self.assertEqual(self.receive('2'*32, name)['name'], name+' (1)')
        self.assertEqual(sorted(path.name for path in self.inbox.iterdir()), [name, name+' (1)'])

    def test_same_name_concurrent_uploads_preserve_each_file(self):
        def receive(index):
            return self.receive(f'{index:032x}', 'Document.pdf', bytes([index]))['name']
        with ThreadPoolExecutor(max_workers=3) as pool:
            names = list(pool.map(receive, range(1,4)))
        self.assertEqual(set(names), {'Document.pdf','Document (1).pdf','Document (2).pdf'})
        self.assertEqual({(self.inbox/name).read_bytes() for name in names}, {b'\1',b'\2',b'\3'})

    def test_names_and_replaced_destination_cannot_redirect_a_write(self):
        for name in ('../outside', '/absolute', 'folder\\entry', '.bcm-part-fake', '\x00bad'):
            with self.subTest(name=name), self.assertRaises(files.TransferError):
                self.receive('1'*32, name)
        outside = self.home/'different disk'
        outside.mkdir()
        target = self.inbox/'Document'
        target.symlink_to(outside/'unrelated')
        self.assertEqual(self.receive('2'*32,'Document')['name'], 'Document (1)')
        self.assertFalse((outside/'unrelated').exists())
        self.inbox.rename(self.home/'offline')
        self.inbox.symlink_to(outside, target_is_directory=True)
        with self.assertRaises(files.TransferError):
            self.receive('3'*32, 'unavailable')
        self.assertEqual(list(outside.iterdir()), [])
        self.inbox.unlink()
        with self.assertRaises(files.TransferError):
            self.receive('3'*32, 'unavailable')
        self.assertFalse(self.inbox.exists())

    def test_insufficient_space_and_interruption_leave_no_partial_file(self):
        with patch.object(self.store,'verify_space',side_effect=files.TransferError('space')):
            with self.assertRaisesRegex(files.TransferError,'space'):
                self.receive('1'*32,'large')
        with self.assertRaisesRegex(files.TransferError,'before this file was complete'):
            self.store.receive('1'*32,self.phone,'large',7,BytesIO(b'x'),lambda: None)
        self.assertEqual(list(self.inbox.iterdir()), [])
        self.assertEqual(self.receive('1'*32,'large')['state'],'completed')

    def test_private_queue_survives_restart_and_source_change(self):
        source = self.home/'invoices.txt'
        content = bytes(range(256)) * 32768
        source.write_bytes(content)
        key = self.store.enqueue('1'*32,self.phone,source)
        self.assertEqual(source.read_bytes(),content)
        source.unlink()
        restarted = files.Transfers(self.store.base)
        self.assertEqual(restarted.rows(self.tablet), [])
        with self.assertRaises(PermissionError), restarted.download(key,self.tablet):
            self.fail('Other device gained access')
        with restarted.download(key,self.phone) as (stream, row):
            self.assertEqual(hashlib.file_digest(stream,'sha256').hexdigest(),row['digest'])
            self.assertEqual(row['digest'],hashlib.sha256(content).hexdigest())
        self.assertEqual(restarted.count(self.phone),1)
        restarted.delivered(key,self.phone)
        self.assertEqual(restarted.count(self.phone),0)
        self.assertTrue(restarted.rows(self.phone)[0]['delivered'])
        with restarted.download(key,self.phone) as (stream,_):
            self.assertEqual(stream.read(4),content[:4])
        self.assertEqual(self.store.root.stat().st_mode & 0o777, 0o700)

    def test_decline_cancel_expiry_and_revocation_remove_staged_files(self):
        source = self.home/'original'
        source.write_bytes(b'original')
        keys = [self.store.enqueue(str(n)*32,self.phone,source) for n in range(1,5)]
        with self.assertRaises(PermissionError):
            self.store.remove(keys[0],device=self.tablet)
        self.store.remove(keys[0],device=self.phone)
        self.store.remove(keys[1])
        with self.store.database(write=True) as db:
            db.execute('UPDATE transfers SET expires=? WHERE id=?',(int(time.time()) - 1,keys[2]))
        self.store.cleanup()
        self.devices.pop(self.phone)
        self.store.cleanup()
        rows = {row['id']:row['state'] for row in self.store.rows()}
        self.assertEqual([rows[key] for key in keys],['declined','cancelled','expired','cancelled'])
        self.assertFalse(any((self.store.root/key).exists() for key in keys))
        self.assertEqual(source.read_bytes(),b'original')

    def test_crash_retries_the_published_inode_without_creating_a_second_copy(self):
        key = '1'*32
        self.store.reserve(key,self.phone,'received','receipt',1,str(self.inbox))
        part = self.inbox/('.bcm-part-'+key)
        part.write_bytes(b'x')
        self.store.state(key,'transferring','publishing',hashlib.sha256(b'x').hexdigest())
        with self.store.database(write=True) as db:
            db.execute('UPDATE transfers SET published=? WHERE id=?',('receipt',key))
        os.link(part,self.inbox/'receipt')
        self.assertEqual(self.receive(key,'receipt',b'x')['name'],'receipt')
        self.assertEqual([path.name for path in self.inbox.iterdir()],['receipt'])

    def test_cleanup_removes_only_tracked_part_and_staged_files(self):
        self.receive('1'*32,'received',b'r')
        source = self.home/'original'
        source.write_bytes(b's')
        self.store.enqueue('2'*32,self.phone,source)
        self.store.reserve('3'*32,self.phone,'received','pending',4,str(self.inbox))
        incomplete = self.inbox/('.bcm-part-'+'3'*32)
        incomplete.write_bytes(b'x')
        (self.inbox/'personal').write_bytes(b'p')
        self.store.cleanup(discard=True)
        self.assertFalse(incomplete.exists())
        self.assertFalse((self.store.root/('2'*32)).exists())
        self.assertEqual((self.inbox/'received').read_bytes(),b'r')
        self.assertEqual((self.inbox/'personal').read_bytes(),b'p')
        self.assertEqual(source.read_bytes(),b's')

    def test_receive_uses_no_replace_rename_on_a_filesystem_without_links(self):
        (self.inbox/'name').write_bytes(b'existing')
        with patch.object(files.os,'link',side_effect=OSError(errno.EOPNOTSUPP,'no links')):
            reply = self.receive('1'*32,'name',b'new file')
        self.assertEqual(reply['name'],'name (1)')
        self.assertEqual((self.inbox/'name').read_bytes(),b'existing')
        self.assertEqual((self.inbox/reply['name']).read_bytes(),b'new file')

    def test_expiry_keeps_a_download_that_already_started(self):
        source = self.home/'source'
        source.write_bytes(b'pending')
        key = self.store.enqueue('1'*32,self.phone,source)
        with self.store.download(key,self.phone) as (stream,_):
            with self.store.database(write=True) as db:
                db.execute('UPDATE transfers SET expires=? WHERE id=?',(int(time.time()) - 1,key))
            self.store.cleanup()
            self.assertTrue((self.store.root/key).exists())
            self.assertEqual(stream.read(),b'pending')
        self.store.cleanup()
        self.assertFalse((self.store.root/key).exists())

    def test_retention_and_history_reset_leave_pending_offers_and_originals(self):
        source = self.home/'source.txt'
        source.write_bytes(b'original')
        self.store.set_retention(3600)
        first = self.store.enqueue('1'*32,self.phone,source)
        self.store.set_retention(30*86400)
        for index in range(2,6):
            self.store.enqueue(str(index)*32,self.phone,source)
        restarted = files.Transfers(self.store.base)
        self.assertEqual(restarted.retention(),30*86400)
        self.assertEqual(len(restarted.activity()['recent']),3)
        self.assertEqual(len(restarted.activity()['pending']),5)
        with restarted.database() as db:
            row = db.execute('SELECT created,expires FROM transfers WHERE id=?',(first,)).fetchone()
        self.assertEqual(row['expires']-row['created'],3600)
        restarted.clear_activity()
        self.assertEqual(restarted.activity()['recent'],[])
        self.assertEqual(len(restarted.activity()['pending']),5)
        self.receive('6'*32,'new.txt')
        self.assertEqual([row['name'] for row in restarted.activity()['recent']],['new.txt'])
        with patch.object(files.bcm_paths,'runtime_dir',return_value=self.home):
            with files.maintenance_gate(), self.assertRaises(files.TransferError):
                restarted.clear_staged()
            restarted.clear_staged()
        self.assertEqual(restarted.activity()['pending'],[])
        self.assertEqual((self.inbox/'new.txt').read_bytes(),b'example')
        self.assertEqual(source.read_bytes(),b'original')
