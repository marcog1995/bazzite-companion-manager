"""Validated input events and a bounded ydotool session for BCM Remote Input."""
from __future__ import annotations

import json
import os
from pathlib import Path
import secrets
import select
import shutil
import subprocess
import sys

SCOPE = 'remote-input'
SOCKET = Path('/run/ydotool/socket')
MAX_EVENT_BYTES = 2048
MAX_POINTER_DELTA = 180
MAX_SCROLL_DELTA = 5
IDLE_TIMEOUT = 45
PONG_TIMEOUT = 12
AUTHORIZATION_INTERVAL = 10.0

# Linux input key codes. uinput delivers physical key events and the active
# compositor applies the keyboard layout configured on the PC.
KEYS = {
    'ESC':1, '1':2, '2':3, '3':4, '4':5, '5':6, '6':7, '7':8, '8':9, '9':10, '0':11,
    'MINUS':12, 'EQUAL':13, 'BACKSPACE':14, 'TAB':15,
    'Q':16, 'W':17, 'E':18, 'R':19, 'T':20, 'Y':21, 'U':22, 'I':23, 'O':24, 'P':25,
    'LEFTBRACE':26, 'RIGHTBRACE':27, 'ENTER':28, 'LEFTCTRL':29,
    'A':30, 'S':31, 'D':32, 'F':33, 'G':34, 'H':35, 'J':36, 'K':37, 'L':38,
    'SEMICOLON':39, 'APOSTROPHE':40, 'GRAVE':41, 'LEFTSHIFT':42, 'BACKSLASH':43,
    'Z':44, 'X':45, 'C':46, 'V':47, 'B':48, 'N':49, 'M':50, 'COMMA':51, 'DOT':52,
    'SLASH':53, 'RIGHTSHIFT':54, 'KPASTERISK':55, 'LEFTALT':56, 'SPACE':57,
    'CAPSLOCK':58, **{f'F{i}':58+i for i in range(1,11)},
    'NUMLOCK':69, 'SCROLLLOCK':70,
    'KP7':71, 'KP8':72, 'KP9':73, 'KPMINUS':74, 'KP4':75, 'KP5':76, 'KP6':77,
    'KPPLUS':78, 'KP1':79, 'KP2':80, 'KP3':81, 'KP0':82, 'KPDOT':83,
    'F11':87, 'F12':88, 'KPSLASH':98, 'SYSRQ':99, 'RIGHTCTRL':97, 'KPENTER':96, 'RIGHTALT':100,
    'HOME':102, 'UP':103, 'PAGEUP':104, 'LEFT':105, 'RIGHT':106, 'END':107,
    'DOWN':108, 'PAGEDOWN':109, 'INSERT':110, 'DELETE':111, 'MUTE':113,
    'VOLUMEDOWN':114, 'VOLUMEUP':115, 'PAUSE':119, 'MENU':139,
    'NEXT':163, 'PLAYPAUSE':164, 'PREVIOUS':165, 'STOP':166,
    'LEFTMETA':125, 'RIGHTMETA':126,
}
BUTTONS = {'left':'0xC0', 'right':'0xC1', 'middle':'0xC2'}


def _integer(value, low, high):
    return type(value) is int and low <= value <= high


def event_arguments(event):
    """Return fixed ydotool arguments for a strictly validated event."""
    if not isinstance(event, dict) or not isinstance(event.get('type'), str):
        raise ValueError('Invalid input event.')
    kind = event['type']
    if kind == 'move' and set(event) == {'type','dx','dy'}:
        if not _integer(event['dx'],-MAX_POINTER_DELTA,MAX_POINTER_DELTA) or not _integer(
                event['dy'],-MAX_POINTER_DELTA,MAX_POINTER_DELTA) or (event['dx'] == event['dy'] == 0):
            raise ValueError('Invalid pointer movement.')
        return ['mousemove','-x',str(event['dx']),'-y',str(event['dy'])]
    if kind == 'scroll' and set(event) == {'type','delta'}:
        if not _integer(event['delta'],-MAX_SCROLL_DELTA,MAX_SCROLL_DELTA) or event['delta'] == 0:
            raise ValueError('Invalid scroll movement.')
        return ['mousemove','--wheel','-x','0','-y',str(event['delta'])]
    if kind == 'click' and set(event) == {'type','button'} and event['button'] in BUTTONS:
        return ['click',BUTTONS[event['button']]]
    if kind == 'key' and set(event) == {'type','keys'}:
        keys = event['keys']
        if (not isinstance(keys,list) or not 1 <= len(keys) <= 5 or
                any(not isinstance(key,str) or key not in KEYS for key in keys) or
                len(keys) != len(set(keys))):
            raise ValueError('Invalid key combination.')
        codes = [KEYS[key] for key in keys]
        return ['key',*(f'{code}:1' for code in codes),*(f'{code}:0' for code in reversed(codes))]
    if kind == 'text' and set(event) == {'type','erase','text'}:
        text, erase = event['text'], event['erase']
        if (not isinstance(text,str) or len(text.encode('utf-8')) > 1800 or
                not _integer(erase,0,40) or any(ord(char) < 32 and char not in '\t\n' for char in text) or
                '\x7f' in text):
            raise ValueError('Invalid text input.')
        return ['__text__',str(erase),text]
    if kind == 'keepalive' and set(event) == {'type'}:
        return None
    if kind == 'release' and set(event) == {'type'}:
        return None
    raise ValueError('Unsupported input event.')


def socket_available():
    return bool(shutil.which('ydotool') and SOCKET.is_socket() and os.access(SOCKET,os.W_OK))


def available(bin_directory):
    helper = Path(bin_directory)/'remote-input'
    return helper.is_file() and not helper.is_symlink() and socket_available()


class TextUnavailable(RuntimeError):
    """The current keyboard layout cannot type the requested text."""


class InputWorker:
    """One transient user service per connected remote input client."""
    def __init__(self, bin_directory):
        helper = Path(bin_directory)/'remote-input'
        if not available(bin_directory):
            raise RuntimeError('Remote Input needs its installed helper, ydotool and the active input socket.')
        self.unit = 'bcm-remote-input-' + secrets.token_hex(8)
        self.process = subprocess.Popen(
            ['systemd-run','--user','--pipe','--wait','--collect','--quiet',
             '--unit='+self.unit,'--property=RuntimeMaxSec=24h','--property=KillMode=control-group',
             '--',str(helper),'--session'], stdin=subprocess.PIPE,stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,bufsize=0)
        try:
            ready = self._readline(5)
            if json.loads(ready) != {'ready':True}:
                raise RuntimeError('The Remote Input worker could not start.')
        except (OSError,ValueError,TypeError,RuntimeError,subprocess.SubprocessError):
            self.close()
            raise RuntimeError('The Remote Input worker could not start.') from None

    def _readline(self, timeout):
        if not self.process.stdout or not select.select([self.process.stdout],[],[],timeout)[0]:
            raise RuntimeError('The Remote Input worker stopped responding.')
        line = self.process.stdout.readline(MAX_EVENT_BYTES+1)
        if not line.endswith(b'\n') or len(line) > MAX_EVENT_BYTES:
            raise RuntimeError('The Remote Input worker returned an invalid response.')
        return line

    def send(self, event):
        event_arguments(event)
        payload = json.dumps(event,separators=(',',':'),allow_nan=False,ensure_ascii=False).encode('utf-8')+b'\n'
        if len(payload) > MAX_EVENT_BYTES or not self.process.stdin:
            raise RuntimeError('Remote Input event is too large.')
        try:
            self.process.stdin.write(payload)
            self.process.stdin.flush()
            response = json.loads(self._readline(5 if event['type'] == 'text' else 2))
        except (OSError,ValueError,TypeError,RuntimeError,subprocess.SubprocessError):
            raise RuntimeError('The PC could not apply the input event.') from None
        if response == {'textUnavailable':True}:
            raise TextUnavailable
        if response != {'ok':True}:
            raise RuntimeError('The PC could not apply the input event.')

    def close(self):
        process = getattr(self,'process',None)
        if process is None:
            return
        try:
            if process.stdin and not process.stdin.closed:
                process.stdin.close()
            process.wait(timeout=2)
        except (OSError,subprocess.SubprocessError):
            try:
                subprocess.run(['systemctl','--user','stop',self.unit],stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=4,check=False)
            except (OSError,subprocess.SubprocessError):
                pass
            try:
                process.terminate()
                process.wait(timeout=1)
            except (OSError,subprocess.SubprocessError):
                try:
                    process.kill()
                    process.wait(timeout=1)
                except (OSError,subprocess.SubprocessError):
                    pass
        for stream in (process.stdin,process.stdout):
            try:
                if stream:
                    stream.close()
            except OSError:
                pass


def _run_session():
    """Serve one bounded JSON-lines session on stdin/stdout; never accept a command line."""
    if not socket_available():
        return 2
    executable = shutil.which('ydotool')
    env = dict(os.environ)
    env['YDOTOOL_SOCKET'] = str(SOCKET)
    print(json.dumps({'ready':True},separators=(',',':')),flush=True)
    for raw in sys.stdin.buffer:
        try:
            if not raw.endswith(b'\n') or len(raw) > MAX_EVENT_BYTES:
                raise ValueError
            event = json.loads(raw.decode('utf-8'),parse_constant=lambda _value: (_ for _ in ()).throw(ValueError()))
            argv = event_arguments(event)
            if argv is not None:
                if argv[0] == '__text__':
                    # Reuse the desktop keyboard's committed UTF-8 input path.
                    # Text travels over stdin, never in the process arguments.
                    helper = Path.home()/'.local/share/bazzite-companion-manager/bin/clipboard-ssh'
                    if helper.is_symlink() or not helper.is_file():
                        raise ValueError('Native text input is not installed.')
                    command = [str(helper),'--live-edits']
                    data = json.dumps([{'erase':int(argv[1]),'text':argv[2]}],
                                      ensure_ascii=False).encode('utf-8')
                else:
                    command = [executable,*argv]
                    data = b''
                result = subprocess.run(command,input=data,stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL,env=env,timeout=4,check=False)
                if argv[0] == '__text__' and result.returncode == 3:
                    print('{"textUnavailable":true}',flush=True)
                    continue
                if result.returncode:
                    raise OSError
            print('{"ok":true}',flush=True)
        except (ValueError,TypeError,UnicodeDecodeError,OSError,subprocess.SubprocessError,RecursionError):
            print('{"ok":false}',flush=True)
    return 0


if __name__ == '__main__':
    if sys.argv[1:] != ['--session']:
        raise SystemExit(2)
    raise SystemExit(_run_session())
