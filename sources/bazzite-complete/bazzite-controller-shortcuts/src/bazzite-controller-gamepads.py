#!/usr/bin/env python3
"""Bazzite Controller Shortcuts: backend DualSense/Xbox via Linux evdev.

Read-only: does not grab input devices or simulate key events.
Uses physical Create/Share/View and shoulder/trigger buttons. Actions fire on
when the configured hold duration is reached (without waiting for release).
"""
from __future__ import annotations
import argparse
import asyncio
import fcntl
import importlib.util
import json
import logging
import os
from pathlib import Path
import struct
import sys
import threading
import time

from steam_hid import schedule_action

LOG=logging.getLogger('bcs-evdev')
EV_KEY=1; EV_ABS=3; EV_SYN=0; SYN_DROPPED=3
BTN_SOUTH=304; BTN_EAST=305; BTN_NORTH=307; BTN_WEST=308
BTN_TL=310; BTN_TR=311; BTN_TL2=312; BTN_TR2=313; BTN_SELECT=314; BTN_START=315
BTN_THUMBL=317; BTN_THUMBR=318  # Physical left/right stick presses (L3/R3)
BTN_UP=544; BTN_DOWN=545; BTN_LEFT=546; BTN_RIGHT=547
ABS_HAT0X=16; ABS_HAT0Y=17
ABS_Z=2; ABS_RZ=5; ABS_GAS=9; ABS_BRAKE=10
EVENT=struct.Struct('llHHi')
KEY_TO_NAME={BTN_SELECT:'MOD',BTN_START:'MENU',BTN_THUMBL:'L3',BTN_THUMBR:'R3',BTN_TL:'L1',BTN_TR:'R1',BTN_TL2:'L2',BTN_TR2:'R2',BTN_SOUTH:'A',BTN_EAST:'B',BTN_WEST:'X',BTN_NORTH:'Y',BTN_UP:'DPAD_UP',BTN_DOWN:'DPAD_DOWN',BTN_LEFT:'DPAD_LEFT',BTN_RIGHT:'DPAD_RIGHT'}
XBOX_KEY_TO_NAME={**KEY_TO_NAME, BTN_NORTH:'X', BTN_WEST:'Y'}

def input_keymap(device):
    # Microsoft's xpad input convention differs from the positional evdev face-button convention.
    # Some third-party/virtual pads advertise an Xbox profile with positional codes,
    # so only swap the known Xbox/XInput driver family.
    name=device.get('name','').lower()
    if device.get('profile')=='xbox' and (device.get('driver')=='xpad' or device.get('vendor')==0x045e or
        any(x in name for x in ('xbox', 'x-box', 'x box', 'xinput'))):
        return XBOX_KEY_TO_NAME
    return KEY_TO_NAME
ABS_TO_NAME={ABS_Z:'L2',ABS_RZ:'R2',ABS_BRAKE:'L2',ABS_GAS:'R2'}
ALLOWED=frozenset(['MOD','MENU','L1','R1','L2','R2','L3','R3','A','B','X','Y','DPAD_UP','DPAD_DOWN','DPAD_LEFT','DPAD_RIGHT'])
DANGEROUS={'target:builtin:DisplayManagerRestart':6.5,'force-quit-game':1.2,'refresh-steam-ui':1.6,
           'restart-steam':2.5,'restart-gamescope':3.0,
           'desktop-mode':2.8,'suspend':2.8,'reboot':3.5,'poweroff':3.5}
DANGEROUS.update({
    'target:builtin:SteamQuitGame':1.2, 'target:builtin:SteamRefresh':1.6,
    'target:builtin:SteamRestart':2.5, 'target:builtin:GamescopeRestart':3.0,
    'target:builtin:PowerOff':3.5, 'target:builtin:PowerReboot':3.5,
    'target:builtin:PowerSuspend':2.8, 'target:builtin:PlasmaDesktop':2.8,
    'target:builtin:SteamGameMode':2.8,
})


def _read_hex(path):
    try: return int(path.read_text().strip(),16)
    except (ValueError,OSError): return 0


def identify(name, vendor, product=None, driver=None):
    """Recognize model families, not one user's event device or serial number.

    Linux input names are driver-provided and may vary by USB/Bluetooth route.
    Sony's generic Wireless Controller label is insufficient to identify PS5.
    """
    low=name.lower()
    if vendor==0x054c and ('dualsense' in low or
                          (product in {0x0ce6, 0x0df2} and 'controller' in low)):
        return 'dualsense'
    if vendor==0x054c and (product in {0x05c4,0x09cc,0x0ba0} or 'dualshock 4' in low or 'dualshock4' in low):
        return 'dualshock4'
    if driver=='xpad' or any(s in low for s in ('xbox','x-box','x box','xinput controller')):
        return 'xbox'
    if vendor==0x045e and any(s in low for s in ('gamepad','controller')):
        return 'xbox'
    return None


def _ioctl_key(fd, keymap=KEY_TO_NAME):
    # Include BTN_DPAD_* key codes (544-547). 64 bytes would only cover 0-511
    # and raise IndexError when enumerating the D-pad, crashing the reader.
    size=max(96,(max(KEY_TO_NAME)+8)//8)
    try:
        raw=bytearray(size)
        fcntl.ioctl(fd, (2<<30)|(size<<16)|(ord('E')<<8)|0x18, raw, True)
        return {name for code,name in keymap.items() if raw[code//8] & (1<<(code%8))}
    except OSError:
        return None


def _ioctl_abs(fd,axis):
    # EVIOCGABS(axis): struct input_absinfo {value,min,max,fuzz,flat,resolution}
    try:
        raw=fcntl.ioctl(fd, (2<<30)|(24<<16)|(ord('E')<<8)|(0x40+axis), bytes(24))
        val,mn,mx,*_=struct.unpack('iiiiii',raw)
        if mx<=mn:return None
        return val,mn,mx
    except OSError:
        return None


def devices():
    out=[]
    for p in sorted(Path('/sys/class/input').glob('event*')):
        input_device=p/'device'
        try: name=(input_device/'name').read_text().strip()
        except OSError: continue
        vendor=_read_hex(input_device/'id/vendor'); product=_read_hex(input_device/'id/product')
        try: driver=Path(os.readlink(input_device/'device/driver')).name
        except OSError: driver=None
        kind=identify(name,vendor,product,driver)
        if not kind:continue
        node='/dev/input/'+p.name
        error=''
        try:
            fd=os.open(node,os.O_RDONLY|os.O_NONBLOCK|os.O_CLOEXEC)
            readable=True
            # Check input capabilities; ignore sensors, touchpads and audio nodes.
            bits=_ioctl_supported_keys(fd)
            # When available, require SELECT, TL and TR gamepad controls.
            gamepad=(bits is None or {BTN_SELECT,BTN_TL,BTN_TR}<=bits)
            os.close(fd)
        except OSError as exc:
            readable=False;gamepad=True;error=str(exc)
        out.append(dict(node=node,name=name,profile=kind,vendor=vendor,product=product,driver=driver,
                        readable=readable,gamepad=gamepad,error=error))
    return out


def is_steam_input_virtual_xbox(device):
    """Steam Input's virtual Xbox pad: Valve 28de:11ff, not physical Xbox hardware."""
    return (device.get('profile') == 'xbox'
            and device.get('vendor') == 0x28de
            and device.get('product') == 0x11ff)


def _ioctl_supported_keys(fd):
    try:
        raw=bytearray(96)
        # EVIOCGBIT(EV_KEY, 96): _IOC_READ ('E',0x20+1,96)
        fcntl.ioctl(fd,(2<<30)|(96<<16)|(ord('E')<<8)|0x21,raw,True)
        return {c for c in (BTN_SELECT,BTN_TL,BTN_TR) if raw[c//8]&(1<<(c%8))}
    except OSError:
        return None


def load_config(path):
    cfg=json.loads(Path(path).read_text(encoding='utf-8'))
    if not isinstance(cfg,dict) or not isinstance(cfg.get('actions'),dict) or not isinstance(cfg.get('profiles'),dict):
        raise ValueError('JSON must contain actions and profiles')
    actions=cfg['actions']
    for name,cmd in actions.items():
        if not isinstance(cmd,list) or not cmd or not isinstance(cmd[0],str) or not cmd[0].startswith('/'):
            raise ValueError(f'Invalid action command: {name}')
        if not all(isinstance(x,str) and x for x in cmd):raise ValueError('Invalid action command')
    result={}
    for profile in ('dualsense','dualshock4','xbox'):
        bs=cfg['profiles'].get(profile)
        if not isinstance(bs,list):raise ValueError('Missing profile: '+profile)
        used=set(); lst=[]
        for b in bs:
            if not b.get('enabled',True): continue
            names=frozenset(b.get('buttons',[]))
            if len(names) not in (2,3) or not names<=ALLOWED :
                raise ValueError(f'{profile}: choose two or three supported buttons')
            action=b.get('action'); ms=b.get('hold_ms'); cool=b.get('cooldown_ms',1000)
            if action not in actions or not isinstance(ms,int) or not 100<=ms<=15000 or not isinstance(cool,int) or not 0<=cool<=60000:
                raise ValueError(f'{profile}: invalid binding {action}')
            if ms < max(DANGEROUS.get(action,0)*1000, 1800 if isinstance(action,str) and action.startswith(('screen:', 'target:profile:', 'target:hdr:')) else 0, 2800 if action in ('session-plasma','session-game') else 0):
                raise ValueError(f'{profile}: hold too short for {action}')
            if names in used:raise ValueError(f'{profile}: duplicate button combination')
            used.add(names)
            lst.append(dict(name=b.get('name',action),buttons=names,action=action,hold=ms/1000,cooldown=cool/1000))
        result[profile]=lst
    return actions,result


class HoldEngine:
    """Fire each exact chord at its hold threshold, once per full press.

    A changing or released chord cannot fire a second action before every
    button is released. Longer holds on the same combination are rejected by
    configuration validation, so no ambiguous timing-dependent double action.
    """
    def __init__(self,bindings,callback,clock=time.monotonic):
        self.bindings=bindings;self.callback=callback;self.clock=clock
        self.held=frozenset();self.candidate=None;self.start=None
        self.blocked=False;self.last={}

    def update(self,new,*,reset=False):
        now=self.clock();new=frozenset(new)&ALLOWED
        if reset:
            self.held=new;self.candidate=None;self.start=None;self.blocked=bool(new)
            return
        if new==self.held:
            self.tick();return
        previous=self.held;self.held=new
        if not new:
            self.candidate=None;self.start=None;self.blocked=False
            return
        if self.blocked:return
        # Releasing a button or changing an already completed chord cannot
        # start a new shortcut until the full combination has been released.
        if self.candidate is not None and not new.issuperset(previous):
            self.blocked=True;self.candidate=None;self.start=None;return
        if any(b['buttons']==new for b in self.bindings):
            self.candidate=new;self.start=now
        else:
            self.candidate=None;self.start=None
        self.tick()

    def tick(self):
        if self.blocked or self.candidate is None or self.start is None:return
        if self.held != self.candidate:return
        now=self.clock();elapsed=now-self.start
        # A two-button chord that is contained in a three-button chord has
        # a minimum 650 ms decision window for the third button to arrive.
        # This never reduces the configured hold, especially for power actions.
        shared_pair = len(self.candidate)==2 and any(
            self.candidate < b['buttons'] for b in self.bindings)
        ready=[b for b in self.bindings if b['buttons']==self.candidate and
               elapsed>=max(b['hold'],0.65 if shared_pair else 0.0)]
        if not ready:return
        b=max(ready,key=lambda item:item['hold'])
        key=(b['action'],b['buttons'])
        self.blocked=True  # Never fire on release or while continuously held.
        if now-self.last.get(key,-float('inf'))>=b['cooldown']:
            self.last[key]=now
            self.callback(b['action'],b['name'],elapsed)

    def cancel(self):
        self.update(self.held,reset=True)

# Keep the old class identifier for integrations importing the reader.
ReleaseEngine=HoldEngine


class InputNode:
    def __init__(self,loop,device,bindings,callback,verbose=False):
        self.loop=loop;self.device=device;self.fd=os.open(device['node'],os.O_RDONLY|os.O_NONBLOCK|os.O_CLOEXEC)
        self.engine=HoldEngine(bindings,callback)
        self.keymap=input_keymap(device)
        self.keys=set();self.axes={};self.abs_ranges={};self.buffer=bytearray();self.verbose=verbose
        for axis in (*ABS_TO_NAME, ABS_HAT0X, ABS_HAT0Y):
            info=_ioctl_abs(self.fd,axis)
            if info:
                val,mn,mx=info
                self.abs_ranges[axis]=(mn,mx)
                self.axes[axis]=self._axis_active(axis,val,False)
        snapshot=_ioctl_key(self.fd,self.keymap)
        if snapshot is not None:self.keys=snapshot
        self.engine.update(self._held(),reset=True) # no activation on service startup
        loop.add_reader(self.fd,self._read)
    def _axis_active(self,axis,value,was):
        if axis in (ABS_HAT0X,ABS_HAT0Y):return (1 if value>0 else -1 if value<0 else 0)
        limits=self.abs_ranges.get(axis)
        if not limits:return value > 0
        mn,mx=limits
        ratio=max(0.0,min(1.0,(value-mn)/(mx-mn)))
        return ratio>=(0.45 if was else 0.70)
    def _held(self):
        return self.keys | {ABS_TO_NAME[k] for k,val in self.axes.items() if k in ABS_TO_NAME and val} | {
            ('DPAD_LEFT' if k==ABS_HAT0X and val<0 else 'DPAD_RIGHT' if k==ABS_HAT0X else 'DPAD_UP' if val<0 else 'DPAD_DOWN')
            for k,val in self.axes.items() if k in (ABS_HAT0X,ABS_HAT0Y) and val}

    def _read(self):
        try:
            while True:
                data=os.read(self.fd,EVENT.size*64)
                if not data:raise OSError('device closed')
                self.buffer.extend(data)
                while len(self.buffer)>=EVENT.size:
                    t=EVENT.unpack_from(self.buffer)
                    del self.buffer[:EVENT.size]
                    typ,code,val=t[2],t[3],t[4]
                    if typ==EV_KEY and code in KEY_TO_NAME and val in (0,1):
                        label=self.keymap[code]
                        if val:self.keys.add(label)
                        else:self.keys.discard(label)
                        self.engine.update(self._held())
                        if self.verbose:print(f"{self.device['profile']} {self.device['node']}: {self._held()}",flush=True)
                    elif typ==EV_ABS and code in (*ABS_TO_NAME, ABS_HAT0X, ABS_HAT0Y):
                        old=self.axes.get(code,False)
                        cur=self._axis_active(code,val,old)
                        if cur!=old:
                            self.axes[code]=cur;self.engine.update(self._held())
                            if self.verbose:print(f"{self.device['profile']} {self.device['node']}: {self._held()}",flush=True)
                    elif typ==EV_SYN and code==SYN_DROPPED:
                        self.engine.cancel()
        except BlockingIOError:
            pass
        except OSError:
            self.close()
    def resync(self):
        # Evdev events report transitions, not periodic button state.
        # EVIOCGKEY safely detects missed releases without grabbing devices.
        snapshot=_ioctl_key(self.fd,self.keymap)
        if snapshot is not None:
            self.keys=snapshot
            self.engine.update(self._held())
    def close(self):
        fd,self.fd=self.fd,None
        if fd is None:return
        self.engine.cancel()
        try:self.loop.remove_reader(fd)
        except (OSError,ValueError):pass
        try:os.close(fd)
        except OSError:pass


async def run(args):
    actions,configs=load_config(args.config)
    loop=asyncio.get_running_loop(); opened={}; tasks=set(); lock=asyncio.Lock()
    if args.run:
        start_wake_switch()
    # BCS_SHARED_ACTION_DEDUP_V1
    # Physical controllers and Steam Input virtual controllers may mirror one press.
    # Apply one cooldown PER ACTION across ALL nodes, including in monitor mode.
    last_action_trigger = {}
    def callback(action,name,elapsed):
        now = time.monotonic()
        if now - last_action_trigger.get(action, float('-inf')) < 1.2:
            if args.monitor is not None or args.preview is not None:
                print(f'IGNORED duplicate: {name} ({action})', flush=True)
            return
        last_action_trigger[action] = now
        if args.preview is not None or args.monitor is not None:
            print(f'DRY RUN {name}: {action} (held {elapsed:.2f}s; NO ACTION EXECUTED)',flush=True)
            return
        schedule_action(tasks,action,name,actions,lock)
    def scan():
        found=devices()
        # A Steam Controller can be seen twice: its physical Valve HID
        # input and the 28de:11ff Xbox gamepad generated by Steam Input.
        # When our Steam HID reader can read the physical controller, skip
        # only that exact virtual model in ALL modes to prevent double actions.
        # Without Steam HID access, keep the virtual pad as a fallback.
        try:
            from steam_hid import device_info
            steam_present=any(x['readable'] for x in device_info())
        except (OSError,ImportError):steam_present=False
        desired={x['node']:x for x in found if x['gamepad'] and x['readable']
                 and not (steam_present and is_steam_input_virtual_xbox(x))}
        for p,node in list(opened.items()):
            if p not in desired or node.fd is None:
                node.close();del opened[p];LOG.info('Disconnected %s',p)
        for p,info in desired.items():
            if p not in opened:
                try:
                    opened[p]=InputNode(loop,info,configs[info['profile']],callback,args.monitor is not None)
                    LOG.info('Controller %s: %s (%s)',info['profile'],p,info['name'])
                except OSError as exc:
                    LOG.warning('Cannot read %s: %s',p,exc)
        return found
    try:
        found=scan()
        if not found:LOG.warning('No physical DualSense/Xbox controller found; waiting for input')
        elif not opened:LOG.warning('Controllers detected but not readable: check /dev/input/event* permissions')
        if args.monitor is not None:print(f'MONITOR {args.monitor}s: no actions executed',flush=True)
        if args.preview is not None:print(f'SAFE TEST {args.preview}s: no actions executed',flush=True)
        deadline=loop.time()+ (args.monitor or args.preview) if (args.monitor or args.preview) else None
        next_scan=loop.time()+2
        next_resync=0
        while deadline is None or loop.time()<deadline:
            delay=.08 if any(node.fd is not None for node in opened.values()) else next_scan-loop.time()
            if deadline is not None:delay=min(delay,deadline-loop.time())
            await asyncio.sleep(max(0,delay))
            now=loop.time()
            if now>=next_scan:
                scan();next_scan=now+2
            if now>=next_resync:
                for node in list(opened.values()):
                    if node.fd is not None:node.resync()
                next_resync=now+0.5
            for node in list(opened.values()):
                node.engine.tick()
        if deadline is not None:print('TEST COMPLETE',flush=True)
    finally:
        for node in list(opened.values()):node.close()
        if tasks:await asyncio.gather(*tasks,return_exceptions=True)


def start_wake_switch():
    home = Path.home()
    path = home/'.local/share/bazzite-shortcuts-manager/backend/wake_on_controller.py'
    def monitor():
        try:
            spec = importlib.util.spec_from_file_location('bsm_controller_wake', path)
            module = importlib.util.module_from_spec(spec)
            sys.modules[spec.name] = module
            spec.loader.exec_module(module)
            module.run_wake_switch(home, LOG)
        except Exception as error:
            LOG.warning('Controller wake session monitor unavailable: %s', error)
    threading.Thread(target=monitor, name='controller-wake-monitor', daemon=True).start()


def self_test():
    assert identify('Sony Interactive Entertainment DualSense Wireless Controller',0x054c)=='dualsense'
    assert identify('Xbox Wireless Controller',0x045e)=='xbox'
    assert identify('Sony Interactive Entertainment Wireless Controller',0x054c,0x09cc)=='dualshock4'
    assert identify('Steam Deck Virtual Gamepad',0x28de) is None
    assert identify('GameSir Nova Lite',0x3537,0x1040,driver='xpad')=='xbox'
    assert identify('GameSir Nova Lite',0x3537,0x1040) is None
    xpad_keys=input_keymap(dict(profile='xbox',name='GameSir Nova Lite',vendor=0x3537,driver='xpad'))
    assert (xpad_keys[BTN_NORTH],xpad_keys[BTN_WEST])==('X','Y')
    assert input_keymap(dict(profile='xbox',name='Xbox Wireless Controller',vendor=0x045e))[BTN_NORTH]=='X'
    assert input_keymap(dict(profile='xbox',name='Xbox Wireless Controller',vendor=0x045e))[BTN_WEST]=='Y'
    assert input_keymap(dict(profile='dualsense',name='DualSense',vendor=0x054c))[BTN_NORTH]=='Y'
    t=[0.];f=[]
    bindings=[{'name':'audio','action':'target:builtin:AudioCycle','buttons':frozenset(['MOD','L1']),'hold':.18,'cooldown':1.2},
              {'name':'reboot','action':'target:builtin:PowerReboot','buttons':frozenset(['MOD','L2','R2']),'hold':3.5,'cooldown':0}]
    engine=HoldEngine(bindings,lambda a,n,dt:f.append(a),clock=lambda:t[0])
    engine.update({'MOD'}); engine.update({'MOD','L1'});t[0]+=.179;engine.tick();assert f==[]
    t[0]+=.002;engine.tick();assert f==['target:builtin:AudioCycle']
    engine.tick();engine.update({'MOD'});engine.update(set());assert len(f)==1
    engine.update({'MOD','L2'});engine.update({'MOD','L2','R2'});t[0]+=3.51;engine.tick()
    assert f[-1]=='target:builtin:PowerReboot'
    engine.update(set());assert len(f)==2
    engine.update({'MOD','L1'});t[0]+=.22;engine.tick();assert len(f)==3
    engine.update(set())
    engine.update({'MOD','L1'});t[0]+=.01;engine.update(set());assert len(f)==3
    print('SELF-TEST OK: Xbox face buttons, hold threshold, release lockout, cooldown')


def main():
    ap=argparse.ArgumentParser(description='Bazzite Controller Shortcuts DualSense/Xbox (evdev)')
    opts=ap.add_mutually_exclusive_group(required=True)
    for arg in ('run','devices','check','self-test'):opts.add_argument('--'+arg,action='store_true')
    opts.add_argument('--monitor',type=int,metavar='SECONDI')
    opts.add_argument('--preview',type=int,metavar='SECONDI')
    ap.add_argument('--summary',action='store_true',help='show only counts with --check')
    ap.add_argument('--config',type=Path,default=Path.home()/'.config/bazzite-shortcuts-manager/controllers/generic.json')
    args=ap.parse_args()
    logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s')
    try:
        if args.devices:
            all_devices=devices()
            if not all_devices:print('No DualSense or Xbox event devices identified. Check USB/Bluetooth connection and Linux driver.')
            for d in all_devices:print(f"{d['profile']:9} {d['node']:20} {d['name']} "+('OK' if d['readable'] and d['gamepad'] else 'NOT AVAILABLE: '+(d['error'] or 'gamepad buttons not found on this event node')))
        elif args.check:
            _,p=load_config(args.config)
            print('CONFIG OK: '+', '.join(f'{k}={len(v)} shortcuts' for k,v in p.items()))
            if not args.summary:
                for k,v in p.items():
                    for b in v:print(f"{k}: {'+'.join(sorted(b['buttons']))} ({b['hold']}s) -> {b['action']}")
        elif args.self_test:self_test()
        else:
            n=args.monitor or args.preview
            if n is not None and not 1<=n<=3600:ap.error('Duration must be 1..3600 seconds')
            asyncio.run(run(args))
    except (ValueError,OSError,json.JSONDecodeError) as exc:
        print('ERROR: ',exc,file=sys.stderr);sys.exit(1)

if __name__=='__main__':main()
