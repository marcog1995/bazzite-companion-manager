"""Game Mode literal text translation using real XKB layouts and a Wayland fixture."""
from array import array
import ctypes as c
from pathlib import Path
import socket
import struct
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

TOOLKIT = Path(__file__).resolve().parents[1]/'sources/bcm-components/bcm-toolkit/bin'
sys.path.insert(0,str(TOOLKIT))
try:
    import clipboard_bridge as bridge
    import gamescope_keyboard as keyboard
finally:
    sys.path.remove(str(TOOLKIT))


class Rules(c.Structure):
    _fields_ = [(name,c.c_char_p) for name in ('rules','model','layout','variant','options')]


def keymap(layout):
    xkb = c.CDLL('libxkbcommon.so.0')
    libc = c.CDLL(None)
    xkb.xkb_context_new.argtypes = [c.c_uint]
    xkb.xkb_context_new.restype = c.c_void_p
    xkb.xkb_keymap_new_from_names.argtypes = [c.c_void_p,c.POINTER(Rules),c.c_uint]
    xkb.xkb_keymap_new_from_names.restype = c.c_void_p
    xkb.xkb_keymap_get_as_string.argtypes = [c.c_void_p,c.c_uint]
    xkb.xkb_keymap_get_as_string.restype = c.c_void_p
    xkb.xkb_keymap_unref.argtypes = [c.c_void_p]
    xkb.xkb_context_unref.argtypes = [c.c_void_p]
    libc.free.argtypes = [c.c_void_p]
    context = xkb.xkb_context_new(0)
    rules = Rules(layout=layout.encode())
    mapping = xkb.xkb_keymap_new_from_names(context,c.byref(rules),0)
    assert mapping, layout
    data = xkb.xkb_keymap_get_as_string(mapping,1)
    try:
        return c.string_at(data)+b'\0'
    finally:
        libc.free(data)
        xkb.xkb_keymap_unref(mapping)
        xkb.xkb_context_unref(context)


class GamescopeKeyboardTests(unittest.TestCase):
    def test_literal_symbols_follow_italian_and_us_layouts(self):
        us = keyboard.layout_chords(keymap('us'))
        italian = keyboard.layout_chords(keymap('it'))
        self.assertEqual(us['?'],(42,53))
        self.assertEqual(italian['?'],(42,12))
        self.assertEqual(us['-'],(12,))
        self.assertEqual(italian['-'],(53,))
        self.assertIn(100,italian['€'])
        for text,chords in [('abc ABC 0123456789 ?!.,:;-_+=*/ @#%&()[]{}<>',us),
                            ('abc ABC 0123456789 ?!.,:;-_+=*/ @#€%&()[]{}<> àèéìòù',italian)]:
            pressed = []
            for event in keyboard.text_events(text,chords):
                key,direction = map(int,event.split(':'))
                if direction:
                    self.assertNotIn(key,pressed)
                    pressed.append(key)
                else:
                    self.assertEqual(pressed.pop(),key)
            self.assertFalse(pressed)
        self.assertEqual(keyboard.text_events('??',italian),['42:1','12:1','12:0','42:0']*2)

    def test_ambiguous_group_and_unsupported_unicode_are_rejected(self):
        with self.assertRaises(keyboard.TextUnavailable):
            keyboard.text_events('?',keyboard.layout_chords(keymap('us,it')))
        with self.assertRaises(keyboard.TextUnavailable):
            keyboard.text_events('😀',keyboard.layout_chords(keymap('it')))

    def test_game_text_and_edit_keys_use_the_layout_while_kde_keeps_utf8(self):
        text = '?!Ààèéìòù €'.encode()
        # The portable launcher loads toolkit scripts from their shared bin directory.
        with patch.dict(sys.modules,{'gamescope_keyboard':keyboard}), \
                patch.object(bridge,'mode',return_value='game'), \
                patch.object(keyboard,'seat_keymap',return_value=keymap('it')), \
                patch.object(bridge,'ydo') as keys:
            bridge.insert_live_edits([(2,b'??\t','Enter'),(0,b'','Delete')])
            self.assertEqual(keys.call_args.args,
                ('key','--key-delay','0','14:1','14:0','14:1','14:0',
                 '42:1','12:1','12:0','42:0','42:1','12:1','12:0','42:0',
                 '15:1','15:0','28:1','28:0','111:1','111:0'))
            keys.reset_mock()
            with self.assertRaises(keyboard.TextUnavailable):
                bridge.insert_live_edits([(2,'😀'.encode(),None)])
            keys.assert_not_called()
        with patch.object(bridge,'mode',return_value='plasma'), \
                patch.object(bridge,'write_plasma_clipboard') as copy, \
                patch.object(bridge,'ydo') as keys:
            bridge.insert_live_edits([(0,text,None)])
            copy.assert_called_once_with(text)
            keys.assert_called_once_with('key','29:1','47:1','47:0','29:0')

    def test_wayland_keymap_is_read_from_the_seat_descriptor(self):
        data = keymap('it')
        server,client = socket.socketpair()
        with server,client,tempfile.TemporaryFile() as mapfile:
            mapfile.write(data)
            mapfile.flush()

            def peer():
                server.recv(64)
                server.sendall(keyboard.message(2,0,struct.pack('=II',10,8)+b'wl_seat\0'+struct.pack('=I',1)))
                server.recv(64)
                server.sendall(keyboard.message(3,0,struct.pack('=I',2)))
                server.recv(64)
                server.sendmsg([keyboard.message(4,0,struct.pack('=II',1,len(data)))],
                               [(socket.SOL_SOCKET,socket.SCM_RIGHTS,array('i',[mapfile.fileno()]))])

            worker = threading.Thread(target=peer,daemon=True)
            worker.start()
            self.assertEqual(keyboard.read_keymap(client),data)
            worker.join(timeout=1)
            self.assertFalse(worker.is_alive())
