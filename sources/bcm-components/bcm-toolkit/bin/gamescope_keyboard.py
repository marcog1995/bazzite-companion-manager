"""Translate literal text against the keymap published by the Game Mode seat."""
from array import array
import ctypes as c
import os
from pathlib import Path
import socket
import struct
import time

MAX_KEYMAP = 1024 * 1024


class TextUnavailable(RuntimeError):
    """The full text cannot be translated safely on the active seat."""


def message(object_id, opcode, payload):
    """Encode a core Wayland request in native byte order."""
    return struct.pack('=II',object_id,((8+len(payload))<<16)|opcode) + payload


def read_keymap(connection):
    # The only objects bound here are the registry, one seat and its keyboard.
    # Release all received descriptors even for a rejected or truncated reply.
    fds = []
    data = bytearray()
    until = time.monotonic()+1
    connection.sendall(message(1,1,struct.pack('=I',2)))  # get_registry
    seat = None
    try:
        for _ in range(512):
            if len(data) < 8 or len(data) < struct.unpack_from('=II',data)[1] >> 16:
                remaining = until-time.monotonic()
                if remaining <= 0:
                    break
                connection.settimeout(remaining)
                part,ancillary,flags,_ = connection.recvmsg(65536,socket.CMSG_SPACE(16),socket.MSG_CMSG_CLOEXEC)
                for level,kind,value in ancillary:
                    if level == socket.SOL_SOCKET and kind == socket.SCM_RIGHTS:
                        received = array('i')
                        received.frombytes(value[:len(value)//received.itemsize*received.itemsize])
                        fds.extend(received)
                if not part or flags & socket.MSG_CTRUNC:
                    break
                data.extend(part)
                continue
            obj,header = struct.unpack_from('=II',data)
            size,opcode = header >> 16,header & 0xffff
            if size < 8 or size % 4:
                break
            payload = bytes(data[8:size])
            del data[:size]
            if obj == 1 and opcode == 0:
                break
            if obj == 2 and opcode == 0 and not seat and len(payload) >= 20:
                name,length = struct.unpack_from('=II',payload)
                if payload[8:8+length] != b'wl_seat\0':
                    continue
                seat = 3
                bind = struct.pack('=II',name,8) + b'wl_seat\0' + struct.pack('=II',1,seat)
                connection.sendall(message(2,0,bind))
            elif obj == seat and opcode == 0 and len(payload) == 4:
                (capabilities,) = struct.unpack('=I',payload)
                if capabilities & 2:
                    connection.sendall(message(seat,1,struct.pack('=I',4)))
            elif obj == 4 and opcode == 0 and len(payload) == 8 and fds:
                fmt,length = struct.unpack('=II',payload)
                if fmt != 1 or not 1 <= length <= MAX_KEYMAP:
                    break
                keymap = os.pread(fds[0],length,0)
                if len(keymap) == length and keymap.endswith(b'\0'):
                    return keymap
                break
    finally:
        for fd in fds:
            os.close(fd)
    raise TextUnavailable('The Gamescope keyboard layout is unavailable.')


def seat_keymap():
    runtime = Path(f'/run/user/{os.getuid()}')
    # Standard Gamescope socket names are allocated from the free slots.
    # An ambiguous seat is safer to reject than to read a nested game's map.
    candidates = [path for path in runtime.glob('gamescope-*')
                  if path.name.removeprefix('gamescope-').isdecimal() and path.is_socket()]
    if len(candidates) != 1:
        raise TextUnavailable('The active Gamescope keyboard socket could not be identified.')
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as connection:
        connection.settimeout(1)
        try:
            connection.connect(str(candidates[0]))
            pid,uid,_ = struct.unpack('=3i',connection.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
            if uid == os.getuid() and Path(f'/proc/{pid}/comm').read_text().strip() == 'gamescope':
                return read_keymap(connection)
        except OSError as error:
            raise TextUnavailable('The Gamescope keyboard layout is unavailable.') from error
    raise TextUnavailable('The Gamescope keyboard layout is unavailable.')


def layout_chords(keymap):
    """Resolve actual Shift and level-three keys without changing seat state."""
    library = c.CDLL('libxkbcommon.so.0')
    pointer,u32 = c.c_void_p,c.c_uint32

    def function(name,result,*args):
        method = getattr(library,'xkb_'+name)
        method.argtypes = args
        method.restype = result
        return method

    context_new = function('context_new',pointer,u32)
    context_unref = function('context_unref',None,pointer)
    keymap_new = function('keymap_new_from_string',pointer,pointer,c.c_char_p,u32,u32)
    keymap_unref = function('keymap_unref',None,pointer)
    layout_count = function('keymap_num_layouts',u32,pointer)
    state_new = function('state_new',pointer,pointer)
    state_unref = function('state_unref',None,pointer)
    update_mask = function('state_update_mask',u32,pointer,u32,u32,u32,u32,u32,u32)
    update_key = function('state_update_key',u32,pointer,u32,u32)
    symbol = function('state_key_get_utf32',u32,pointer,u32)

    context = context_new(0)
    if not context:
        raise TextUnavailable('The Gamescope keyboard layout could not be opened.')
    try:
        mapping = keymap_new(context,keymap,1,0)
        if not mapping:
            raise TextUnavailable('The Gamescope keyboard layout could not be read.')
        try:
            # Standard alphanumeric and ISO keys only. Evaluate the same chord
            # in every layout group. The seat does not advertise an unfocused
            # client's current group, so ambiguous chords are omitted.
            candidates = {}
            for group in range(layout_count(mapping)):
                group_chords = {}
                for modifiers in ((),(42,),(100,),(42,100)):
                    state = state_new(mapping)
                    if not state:
                        raise TextUnavailable('The Gamescope keyboard state could not be read.')
                    try:
                        update_mask(state,0,0,0,0,0,group)
                        for modifier in modifiers:
                            update_key(state,modifier+8,1)
                        for code in (*range(2,14),*range(16,28),*range(30,42),*range(43,54),57,86):
                            value = symbol(state,code+8)
                            if value >= 32 and value != 127:
                                group_chords[(*modifiers,code)] = chr(value)
                    finally:
                        state_unref(state)
                candidates = group_chords if group == 0 else {
                    chord:char for chord,char in candidates.items() if group_chords.get(chord) == char}
            chars = {}
            for chord,char in candidates.items():
                chars.setdefault(char,chord)
            return {**chars,'\t':(15,),'\n':(28,)}
        finally:
            keymap_unref(mapping)
    finally:
        context_unref(context)


def text_events(text,chords):
    try:
        planned = [chords[char] for char in text]
    except KeyError:
        raise TextUnavailable('Some characters are unavailable on the active Gamescope keyboard layout.') from None
    return [event for chord in planned for event in (
        *(f'{key}:1' for key in chord),*(f'{key}:0' for key in reversed(chord)))]
