#!/usr/bin/env python3
"""Shared phone/controller clipboard bridge.
Accepts clipboard text through SSH stdin OR positional argv (Apple Shortcuts).
Game Mode: direct ydotool typing, no Ctrl+V. KDE Plasma: wl-copy + Ctrl+V.
No clipboard content is logged or stored persistently.
"""
from __future__ import annotations
import argparse
import codecs
from html.parser import HTMLParser
import json
import re
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

SOCKET = "/run/ydotool/socket"
MAX_BYTES = 128 * 1024  # normalized plain-text limit
MAX_RAW_BYTES = 512 * 1024  # rich-text transport limit



class _PlainHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts=[]
        self.hidden=0
    def handle_starttag(self, tag, attrs):
        if tag in ('script','style','svg'):
            self.hidden+=1
        if tag in ('br','p','div','li') and not self.hidden:
            self.parts.append('\n')
    def handle_endtag(self,tag):
        if tag in ('script','style','svg') and self.hidden:
            self.hidden-=1
        if tag in ('p','div','li') and not self.hidden:
            self.parts.append('\n')
    def handle_data(self,data):
        if not self.hidden:self.parts.append(data)


def _rtf_to_text(source):
    """Extract visible text from ordinary Apple/Notes RTF without dependencies.

    Do not interpret font, color, binary image or private RTF destinations.
    """
    if not re.match(r'^\s*\{\\rtf\d+',source):
        return None
    output=[]; stack=[]; ignored=False; skip_after_unicode=0; uc=1; i=0
    destinations={'fonttbl','colortbl','stylesheet','info','pict','object','header','footer',
                  'generator','filetbl','listtable','listoverridetable','rsidtbl','datastore',
                  'themedata','xmlnstbl','revtbl','colorschememapping','expandedcolortbl'}
    replacements={'par':'\n','line':'\n','tab':'\t','emdash':'—','endash':'–',
                  'bullet':'•','lquote':'‘','rquote':'’','ldblquote':'“','rdblquote':'”',
                  'emspace':'\u2003','enspace':'\u2002','~':'\u00a0'}
    hex_buffer=bytearray()
    codepage='cp1252'
    def flush_hex():
        if hex_buffer:
            if not ignored:output.append(bytes(hex_buffer).decode(codepage,errors='replace'))
            hex_buffer.clear()
    while i<len(source):
        c=source[i]
        if c=='{':
            flush_hex();stack.append((ignored,uc));i+=1;continue
        if c=='}':
            flush_hex();ignored,uc=stack.pop() if stack else (False,1);i+=1;continue
        if c!='\\':
            flush_hex()
            if c not in '\r\n' and not ignored:
                if skip_after_unicode:skip_after_unicode-=1
                else:output.append(c)
            i+=1;continue
        i+=1
        if i>=len(source):break
        c=source[i]
        if c in '\\{}':
            flush_hex()
            if not ignored:
                if skip_after_unicode:skip_after_unicode-=1
                else:output.append(c)
            i+=1;continue
        if c=="'" and i+2<len(source):
            value=source[i+1:i+3]
            try:
                by=int(value,16)
            except ValueError:
                flush_hex();i+=1;continue
            if not ignored:
                if skip_after_unicode:skip_after_unicode-=1
                else:hex_buffer.append(by)
            i+=3;continue
        flush_hex()
        if c=='*':
            ignored=True;i+=1;continue
        if not c.isalpha():
            if c=='~' and not ignored:output.append('\u00a0')
            elif c=='_' and not ignored:output.append('‑')
            elif c=='-' and not ignored:output.append('\u00ad')
            i+=1;continue
        start=i
        while i<len(source) and source[i].isalpha():i+=1
        word=source[start:i]
        startnum=i
        if i<len(source) and source[i]=='-':i+=1
        while i<len(source) and source[i].isdigit():i+=1
        try:num=int(source[startnum:i]) if i>startnum else None
        except ValueError:num=None
        if i<len(source) and source[i]==' ':i+=1
        if word in destinations:
            ignored=True
        elif word=='ansicpg' and num in (1250,1251,1252,1253,1254,1257,65001):
            codepage='utf-8' if num==65001 else 'cp'+str(num)
        elif word=='uc' and num is not None:
            uc=max(0,min(num,16))
        elif word=='u' and num is not None:
            if not ignored:output.append(chr(num & 0xffff))
            skip_after_unicode=uc
        elif word=='bin' and num and num>0:
            i+=min(num,len(source)-i)
        elif word in replacements and not ignored:
            output.append(replacements[word])
    flush_hex()
    text=''.join(output)
    if not text.strip():raise RuntimeError('Rich clipboard input contains no readable text')
    return text


def normalize_received_text(raw):
    """Accept clipboard *text*, not serialized binary clipboard objects."""
    if len(raw)>MAX_RAW_BYTES:
        raise RuntimeError('Clipboard input exceeds 512 KiB. Copy text or a link (not a shared attachment), then run the SSH shortcut with Input set to Clipboard.')
    if raw.startswith(b'bplist00'):
        raise RuntimeError('Clipboard is not text. Copy text or a link and run the SSH shortcut again.')
    if raw.startswith((codecs.BOM_UTF16_LE,codecs.BOM_UTF16_BE)):
        try: text=raw.decode('utf-16')
        except UnicodeDecodeError as e:raise RuntimeError('Invalid UTF-16 clipboard text') from e
    elif b'\x00' in raw:
        # Only decode unmarked UTF-16 if its alternating zero-byte pattern is unambiguous.
        probe=raw[:min(len(raw),512)]
        even=probe[0::2];odd=probe[1::2]
        if len(probe)>=6 and ((sum(x==0 for x in odd) >= len(odd)*0.70 and sum(x==0 for x in even)<len(even)*0.15) or
                              (sum(x==0 for x in even)>=len(even)*0.70 and sum(x==0 for x in odd)<len(odd)*0.15)):
            codec='utf-16-le' if sum(x==0 for x in odd)>sum(x==0 for x in even) else 'utf-16-be'
            try:text=raw.decode(codec)
            except UnicodeDecodeError as e:raise RuntimeError('Invalid UTF-16 clipboard text') from e
        else:
            raise RuntimeError('Clipboard includes binary NUL bytes. Convert it to Text in Apple Shortcuts before sending.')
    else:
        try:text=raw.decode('utf-8-sig')
        except UnicodeDecodeError as e:
            raise RuntimeError('Clipboard is not UTF-8 text. Copy text or a link and try again.') from e
    if '\x00' in text:
        raise RuntimeError('Clipboard contains NUL characters; send plain text instead.')
    rtf=_rtf_to_text(text)
    if rtf is not None:
        text=rtf
    elif re.match(r'^\s*(?:<!doctype\s+html|<html\b)',text,re.I):
        parser=_PlainHTML()
        parser.feed(text)
        text=''.join(parser.parts).strip()
    data=text.encode('utf-8')
    if len(data)>MAX_BYTES:
        raise RuntimeError('Plain text exceeds 128 KiB. Select a shorter passage.')
    return data

def run(args, *, env=None, input=None, timeout=6):
    return subprocess.run(args, env=env, input=input, capture_output=True, timeout=timeout)


def gamescope_active():
    systemctl=shutil.which('systemctl')
    if systemctl:
        try:
            r=run([systemctl,'--user','list-units','--type=service',
                   '--state=active','--no-legend','--plain'],timeout=3)
            if r.returncode==0:
                for line in r.stdout.decode(errors='replace').splitlines():
                    name=line.split()[0] if line.split() else ''
                    if name.startswith(('gamescope-session-plus@','gamescope-session@')) and name.endswith('.service'):
                        return True
        except (subprocess.TimeoutExpired,OSError):pass
    try:
        for p in Path('/proc').iterdir():
            if not p.name.isdecimal():continue
            try:
                if int((p/'status').read_text().split('Uid:',1)[1].split()[0])!=os.getuid():continue
                cmdline=(p/'cmdline').read_bytes()[:4096]
                if b'gamescope-session-plus' in cmdline or b'gamescope-session@' in cmdline:
                    return True
            except (OSError,IndexError,ValueError):continue
    except OSError:pass
    return False


def active_plasma():
    try:
        for p in Path('/proc').iterdir():
            if p.name.isdecimal():
                try:
                    if p.joinpath('comm').read_text().strip() not in ('kwin_wayland','kwin_x11'):
                        continue
                    if int(p.joinpath('status').read_text().split('Uid:',1)[1].split()[0]) == os.getuid():
                        return True
                except (OSError, ValueError, IndexError):
                    pass
    except OSError:
        pass
    return False


def mode():
    # A compositor from the previous desktop can still be exiting during a
    # session switch. Ask logind which desktop is active if both are present.
    plasma = active_plasma()
    if gamescope_active():
        if not plasma:
            return 'game'
        try:
            session = run(['loginctl','show-user',str(os.getuid()),'-p','Display','--value'],timeout=1)
            if session.returncode == 0 and session.stdout.strip():
                status = run(['loginctl','show-session',session.stdout.decode().strip(),
                              '-p','Desktop','-p','Active','-p','Remote'],timeout=1)
                fields = dict(line.split(b'=',1) for line in status.stdout.splitlines() if b'=' in line)
                if (status.returncode == 0 and fields.get(b'Active') == b'yes' and fields.get(b'Remote') == b'no'
                        and fields.get(b'Desktop',b'').lower() in (b'gamescope',b'steam',b'steam gamescope')):
                    return 'game'
        except (OSError,subprocess.TimeoutExpired):
            pass
    if plasma:
        return 'plasma'
    return 'plasma' if plasma_wayland() else 'game'


def session_environment():
    env = os.environ.copy()
    systemctl = shutil.which('systemctl')
    if systemctl:
        try:
            r=run([systemctl,'--user','show-environment'], timeout=2)
            for line in r.stdout.decode(errors='replace').splitlines():
                key, _, value = line.partition('=')
                if key in {'DISPLAY', 'WAYLAND_DISPLAY', 'XAUTHORITY', 'XDG_RUNTIME_DIR', 'DBUS_SESSION_BUS_ADDRESS'}:
                    env[key] = value
        except (OSError, subprocess.TimeoutExpired):
            pass
    runtime = f'/run/user/{os.getuid()}'
    env.setdefault('XDG_RUNTIME_DIR', runtime)
    env.setdefault('DBUS_SESSION_BUS_ADDRESS', f'unix:path={runtime}/bus')
    return env


def plasma_wayland(env=None):
    env = session_environment() if env is None else env
    rt = Path(env['XDG_RUNTIME_DIR'])
    candidates = [env.get('WAYLAND_DISPLAY',''), os.environ.get('WAYLAND_DISPLAY','')]
    candidates.extend(p.name for p in sorted(rt.glob('wayland-*')) if p.is_socket())
    for name in dict.fromkeys(candidates):
        if not name or 'gamescope' in name:
            continue
        path=Path(name) if name.startswith('/') else rt / name
        if path.is_socket() and (name.startswith('/') or name.startswith('wayland-')):
            return name
    return None


def ydo(*args, input=None):
    binary=shutil.which('ydotool')
    if not binary:
        raise RuntimeError('ydotool is not installed')
    env=os.environ.copy()
    env['YDOTOOL_SOCKET']=SOCKET
    # Try direct ydotool access first, then fall back to group permissions.
    # Retry using the ydotool group for existing phone shortcuts.
    result=run([binary,*args],input=input,env=env,timeout=12)
    if result.returncode == 0:
        return
    if shutil.which('sg'):
        # Send clipboard data through stdin, never via the process command line.
        import shlex
        command='YDOTOOL_SOCKET='+shlex.quote(SOCKET)+' exec '+ \
            ' '.join(shlex.quote(x) for x in [binary,*args])
        retry=run(['sg','ydotool','-c', command],input=input,timeout=12)
        if retry.returncode == 0:
            return
        result=retry
    raise RuntimeError('ydotool failed: '+result.stderr.decode(errors='replace')[-220:])


def get_pc_clipboard():
    session = mode()
    env = session_environment()
    attempts = []
    wl = shutil.which('wl-paste')
    if wl and session == 'plasma':
        disp = plasma_wayland(env)
        if disp:
            attempts.append(([wl, '--no-newline', '--type', 'text'], {**env, 'WAYLAND_DISPLAY': disp}, 'Wayland'))
    xclip = shutil.which('xclip')
    if xclip:
        displays = [env.get('DISPLAY'), ':0', ':1'] if session == 'game' else [env.get('DISPLAY') or ':0']
        for display in filter(None, dict.fromkeys(displays)):
            attempts.append(([xclip, '-selection', 'clipboard', '-out', '-target', 'UTF8_STRING'],
                             {**env, 'DISPLAY': display}, 'X11 ' + display))
    empty_source = ''
    for cmd,env,where in attempts:
        try:
            r=run(cmd,env=env,timeout=2)
            if r.returncode == 0:
                if len(r.stdout) > MAX_BYTES:
                    raise RuntimeError('Clipboard text is too long')
                return r.stdout,where
            if b'No selection' in r.stderr or b'target UTF8_STRING not available' in r.stderr:
                empty_source = where
                if where == 'Wayland':
                    return b'', where
        except (OSError,subprocess.TimeoutExpired):
            continue
    if empty_source:
        return b'', empty_source
    raise RuntimeError('PC clipboard cannot be read from this session; '+
                       'there is no text to type. Copy some text in the active session first.')


def write_plasma_clipboard(data):
    wl=shutil.which('wl-copy')
    env=session_environment()
    disp=plasma_wayland(env)
    if not wl or not disp:
        raise RuntimeError('Plasma requires wl-copy and a valid Wayland socket')
    env['WAYLAND_DISPLAY']=disp
    with tempfile.TemporaryFile() as file:
        file.write(data); file.seek(0)
        # The wl-copy process retains clipboard data after this function returns.
        copy = subprocess.Popen([wl,'--type','text/plain'],stdin=file,stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL,env=env,start_new_session=True)
    try:
        result = copy.wait(timeout=3)
    except subprocess.TimeoutExpired:
        copy.kill()
        copy.wait()
        raise RuntimeError('Plasma did not accept the clipboard selection') from None
    if result:
        raise RuntimeError('Could not write the Plasma clipboard')


def insert_text(data):
    if b'\0' in data or len(data) > MAX_BYTES:
        raise RuntimeError('Only plain text up to 128 KiB without NUL bytes is supported')
    if not data:
        raise RuntimeError('Empty text: no keys will be sent')
    if mode() == 'game':
        # Game Mode requires direct text injection with ydotool, not Ctrl+V.
        ydo('type','--file','-',input=data)
        print('GAME MODE: text typed with ydotool (without Ctrl+V)')
    else:
        write_plasma_clipboard(data)
        ydo('key','29:1','47:1','47:0','29:0')
        print('PLASMA: wl-copy and Ctrl+V via ydotool')


def live_edits(raw):
    """Validate a small ordered batch before issuing any remote keystrokes."""
    data = json.loads(raw)
    if not isinstance(data,list) or not 1 <= len(data) <= 32:
        raise ValueError('Invalid remote keyboard batch')
    edits = []
    size = 0
    for item in data:
        if not isinstance(item,dict) or set(item) - {'erase','text','key'}:
            raise ValueError('Invalid remote keyboard edit')
        erase, text, key = item.get('erase',0), item.get('text',''), item.get('key')
        if type(erase) is not int or not 0 <= erase <= 256:
            raise ValueError('Invalid remote keyboard deletion count')
        if not isinstance(text,str) or '\x00' in text or key not in (None,'Enter','Delete'):
            raise ValueError('Invalid remote keyboard input')
        encoded = text.encode('utf-8')
        size += len(encoded)
        if size > 32768 or not (erase or text or key):
            raise ValueError('Invalid remote keyboard batch size')
        edits.append((erase,encoded,key))
    return edits


def insert_live_edits(edits):
    if mode() == 'game':
        from gamescope_keyboard import TextUnavailable, layout_chords, seat_keymap, text_events
        # Plan every character before deleting any existing text.
        chords = layout_chords(seat_keymap()) if any(data for _,data,_ in edits) else {}
        events = []
        for erase,data,key in edits:
            events.extend(['14:1','14:0']*erase)
            events.extend(text_events(data.decode('utf-8'),chords))
            if key:
                code = '28' if key == 'Enter' else '111'
                events.extend((code+':1',code+':0'))
        if mode() != 'game':
            raise TextUnavailable('The active graphical session changed during text entry.')
        ydo('key','--key-delay','0',*events)
        return
    for erase,data,key in edits:
        keys = ['14:1','14:0']*erase
        if keys:
            ydo('key',*keys)
        if data:
            insert_text(data)
        if key:
            code = '28' if key == 'Enter' else '111'
            ydo('key',code+':1',code+':0')


def copy_selected():
    # Ctrl+C depends on whether the focused application supports copying.
    ydo('key','29:1','46:1','46:0','29:0')
    print('Ctrl+C sent to focused application ('+mode()+'); behavior depends on the application')


def phone_text_from_argv(parts):
    """Treat a Shortcuts SSH-argument input as literal text, never as shell syntax.

    A single argument preserves spaces/newlines exactly. Some SSH clients split
    into multiple words; joining these with spaces is a compatibility fallback.
    """
    return normalize_received_text(' '.join(parts).encode('utf-8'))


def main():
    # Phone apps can pass clipboard text as argv, including text that begins
    # with '-' and would be mistaken for a command-line option by argparse.
    # An explicit '--' sentinel treats even '--copy' as literal phone text.
    argv=sys.argv[1:]
    if argv and argv[0]=='--':
        insert_text(phone_text_from_argv(argv[1:]))
        return
    if argv and argv[0] not in ('--paste','--copy','--probe','--read','--write','--plain','--live-edits','--text','--help','-h'):
        insert_text(phone_text_from_argv(argv))
        return
    ap=argparse.ArgumentParser(description='Clipboard bridge: phone text as arguments or stdin; local copy/paste')
    group=ap.add_mutually_exclusive_group()
    group.add_argument('--paste',action='store_true',help='read and paste the PC clipboard')
    group.add_argument('--copy',action='store_true',help='send Ctrl+C to the PC focus')
    group.add_argument('--probe',action='store_true',help='check prerequisites without showing text or typing')
    group.add_argument('--read',action='store_true',help='print PC clipboard text to SSH stdout')
    group.add_argument('--write',action='store_true',help='write plain UTF-8 stdin to the Plasma clipboard')
    group.add_argument('--plain',action='store_true',help='use plain UTF-8 stdin as entered')
    group.add_argument('--live-edits',action='store_true',help='apply an ordered batch of UTF-8 keyboard edits from stdin')
    group.add_argument('--text',metavar='TEXT',help='one explicitly passed text argument (do not interpolate untrusted shell input)')
    args=ap.parse_args(argv)
    if args.probe:
        print('Mode:',mode(),'| ydotool:',bool(shutil.which('ydotool')),'| wl-copy:',bool(shutil.which('wl-copy')))
        try:
            data,source=get_pc_clipboard()
            print('PC clipboard: text available from',source,'- bytes:',len(data),'(contents hidden)')
        except RuntimeError as exc:
            print('PC clipboard:',exc)
    elif args.read:
        data,_=get_pc_clipboard()
        sys.stdout.buffer.write(data)
        sys.stdout.buffer.flush()
    elif args.copy:
        copy_selected()
    elif args.paste:
        data,source=get_pc_clipboard()
        if not data:
            raise RuntimeError('The PC clipboard has no text to paste')
        print('Clipboard source:',source,'(contents hidden)')
        insert_text(normalize_received_text(data))
    elif args.text is not None:
        insert_text(phone_text_from_argv([args.text]))
    elif args.plain or args.write:
        data=sys.stdin.buffer.read(MAX_BYTES+1)
        try:
            data.decode('utf-8')
        except UnicodeDecodeError as exc:
            raise RuntimeError('Input is not valid UTF-8') from exc
        if args.write:
            if b'\0' in data or len(data)>MAX_BYTES:
                raise RuntimeError('Only plain text up to 128 KiB without NUL bytes is supported')
            if mode() != 'plasma':
                raise RuntimeError('Writing the PC clipboard is available in Plasma.')
            write_plasma_clipboard(data)
        else:
            insert_text(data)
    elif args.live_edits:
        try:
            edits = live_edits(sys.stdin.buffer.read(MAX_RAW_BYTES+1))
        except (ValueError,TypeError) as exc:
            raise RuntimeError('Invalid remote keyboard edits') from exc
        from gamescope_keyboard import TextUnavailable
        try:
            insert_live_edits(edits)
        except TextUnavailable as error:
            print(error,file=sys.stderr)
            raise SystemExit(3) from None
    else:
        # Compatible with Android/Termux pipe and iOS SSH "to stdin".
        insert_text(normalize_received_text(sys.stdin.buffer.read(MAX_RAW_BYTES+1)))

if __name__=='__main__':
    try: main()
    except (RuntimeError,OSError,subprocess.TimeoutExpired) as exc:
        print('Clipboard operation failed:',exc,file=sys.stderr)
        raise SystemExit(1)
