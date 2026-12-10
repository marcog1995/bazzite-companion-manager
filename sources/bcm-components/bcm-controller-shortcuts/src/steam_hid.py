#!/usr/bin/env python3
"""Steam Controller HID shortcut reader.
Reads supported controllers dynamically by standard USB vendor/product IDs.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import signal
import re
import sys
import time
from pathlib import Path
from typing import Callable

LOG = logging.getLogger("controller-shortcuts")

# Supported Steam Controller (Triton): known Valve HID vendor/product IDs.
VALVE_VENDOR = 0x28DE
TRITON_PRODUCTS = {0x1302, 0x1303, 0x1304, 0x1305}
STATE_REPORT_IDS = {0x42, 0x45, 0x47}
DISCONNECT_REPORT_ID = 0x79

# Buttons: 32-bit little-endian mask at HID report offsets 2..5.
# Protocol reference: SDL Steam Triton HID report layout.
# 6 = physical Menu/Start, 14 = physical View/Back. LT/RT represent
# fully pressed digital trigger clicks, not analog trigger travel.
BUTTON_BITS = {
    "A": 0, "B": 1, "X": 2, "Y": 3,
    "QAM": 4, "R3": 5, "MENU": 6, "R4": 7,
    "R5": 8, "RB": 9, "DPAD_DOWN": 10, "DPAD_RIGHT": 11,
    "DPAD_LEFT": 12, "DPAD_UP": 13, "VIEW": 14, "L3": 15,
    "STEAM": 16, "L4": 17, "L5": 18, "LB": 19,
    "R_STICK_TOUCH": 20, "R_PAD_TOUCH": 21, "R_PAD_CLICK": 22,
    "RT": 23, "L_STICK_TOUCH": 24,
    "L_PAD_TOUCH": 25, "L_PAD_CLICK": 26, "LT": 27,
    "R_GRIP_TOUCH": 28, "L_GRIP_TOUCH": 29,
}

# Friendly names accepted in JSON button combinations.
ALIASES = {"...": "QAM", "•••": "QAM", "BACK": "VIEW", "SELECT": "VIEW"}
DEFAULT_CONFIG = Path.home() / ".config/bazzite-companion-manager/controllers/steam.json"
ALLOWED_SHORTCUT_BUTTONS = frozenset({"QAM", "L4", "L5", "R4", "R5", "A", "B", "X", "Y", "VIEW", "MENU", "LB", "RB", "LT", "RT", "L3", "R3", "DPAD_UP", "DPAD_DOWN", "DPAD_LEFT", "DPAD_RIGHT"})


def normal_button(name: str) -> str:
    value = str(name).strip().upper().replace("-", "_").replace(" ", "_")
    return ALIASES.get(value, value)


def decode_report(data: bytes):
    """Return held buttons or None for unrelated HID reports.

    Passive reads only; no feature reports, vendor ioctls or writes.
    """
    if len(data) >= 6 and data[0] in STATE_REPORT_IDS:
        mask = int.from_bytes(data[2:6], "little")
        return frozenset(name for name, bit in BUTTON_BITS.items() if mask & (1 << bit))
    if len(data) >= 2 and data[0] == DISCONNECT_REPORT_ID and data[1] == 1:
        return frozenset()
    return None


def device_info():
    """List compatible HID raw devices by model VID/PID and verify access."""
    out = []
    for path in sorted(Path("/sys/class/hidraw").glob("hidraw*")):
        try:
            uevent = (path / "device/uevent").read_text(errors="replace")
        except OSError:
            continue
        m = re.search(r"^HID_ID=[0-9a-fA-F]+:([0-9a-fA-F]+):([0-9a-fA-F]+)$", uevent, re.M)
        if not m:
            continue
        vendor, product = (int(m.group(1), 16), int(m.group(2), 16))
        if vendor != VALVE_VENDOR or product not in TRITON_PRODUCTS:
            continue
        node = "/dev/" + path.name
        error = ""
        try:
            fd = os.open(node, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
            os.close(fd)
        except OSError as exc:
            error = f"{exc.strerror} (errno {exc.errno})"
        out.append({"node": node, "product": product, "readable": not error, "error": error})
    return out


def load_config(path: Path):
    with path.open(encoding="utf-8") as f:
        cfg = json.load(f)
    if not isinstance(cfg, dict) or not isinstance(cfg.get("actions"), dict):
        raise ValueError("JSON must contain an 'actions' object")
    if not isinstance(cfg.get("bindings"), list):
        raise ValueError("JSON must contain a 'bindings' array")
    actions = cfg["actions"]
    for key, command in actions.items():
        if (not isinstance(key, str) or not key or not isinstance(command, list)
                or not command or not all(isinstance(a, str) and a for a in command)):
            raise ValueError(f"Invalid action command for action: {key!r}")
    bindings = []
    occupied = set()
    for i, bind in enumerate(cfg["bindings"], start=1):
        if not isinstance(bind, dict):
            raise ValueError(f"Invalid binding {i}")
        if not bind.get("enabled", True):
            continue
        buttons = bind.get("buttons")
        if not isinstance(buttons, list) or len(buttons) not in (2, 3):
            raise ValueError(f"Binding {i}: requires 2 or 3 buttons")
        names = frozenset(normal_button(n) for n in buttons)
        if len(names) != len(buttons) or names - ALLOWED_SHORTCUT_BUTTONS:
            raise ValueError(f"Binding {i}: use supported buttons only; duplicates forbidden {buttons!r}")
        action = bind.get("action")
        if action not in actions:
            raise ValueError(f"Binding {i}: unknown action {action!r}")
        if names in occupied:
            raise ValueError(f"Binding {i}: duplicate combination")
        occupied.add(names)
        cooldown = bind.get("cooldown_ms", 900)
        hold = bind.get("hold_ms", 0)
        if not isinstance(cooldown, int) or not 0 <= cooldown <= 60000:
            raise ValueError(f"Binding {i}: cooldown_ms must be between 0 and 60000")
        if not isinstance(hold, int) or not 0 <= hold <= 20000:
            raise ValueError(f"Binding {i}: hold_ms must be between 0 and 20000")
        # Minimum hold time for destructive actions, even if JSON was edited.
        dangerous = {"force-quit-game": 1200, "refresh-steam-ui": 1600,
                     "restart-steam": 2500, "restart-gamescope": 3000,
                     "poweroff": 3500, "reboot": 3500, "suspend": 2800,
                     "desktop-mode": 2800, "session-plasma": 2800, "session-game": 2800, "target:builtin:DisplayManagerRestart": 6500}
        if isinstance(action,str) and action.startswith("screen:") and hold < 1800:
            raise ValueError("Display changes require a hold of at least 1.8 seconds")
        dangerous.update({
            'target:builtin:SteamQuitGame': 1200,
            'target:builtin:SteamRefresh': 1600,
            'target:builtin:SteamRestart': 2500,
            'target:builtin:GamescopeRestart': 3000,
            'target:builtin:PowerOff': 3500,
            'target:builtin:PowerReboot': 3500,
            'target:builtin:PowerSuspend': 2800,
            'target:builtin:PlasmaDesktop': 2800,
            'target:builtin:SteamGameMode': 2800,
        })
        if isinstance(action,str) and action.startswith(('target:profile:', 'target:hdr:')) and hold < 1800:
            raise ValueError('Display actions require at least 1800 ms hold')
        if action in dangerous and hold < dangerous[action]:
            raise ValueError(f'Binding {i}: {action} requires hold_ms >= {dangerous[action]}')
        bindings.append({"name": bind.get("name", "+".join(sorted(names))),
                         "buttons": names, "action": action,
                         "cooldown": cooldown / 1000.0, "hold": hold / 1000.0})
    # Pair/triple overlaps are allowed. The runtime protects the pair with a
    # brief grace period so a third button can promote the chord. Exact
    # duplicate combinations remain forbidden.
    bindings.sort(key=lambda b: len(b["buttons"]), reverse=True)
    return actions, bindings


class ShortcutEngine:
    """Hold-to-activate exact special-button chords with subchord protection.

    Other game buttons do not block detection. Once a triple chord has
    triggered, releasing it never fires one of its pairs. All special
    buttons must be released before the next shortcut can activate.
    """

    def __init__(self, bindings, on_action: Callable[[str, str], None],
                 clock=time.monotonic, release_grace=0.20):
        self.bindings = bindings
        self.on_action = on_action
        self.clock = clock
        self.release_grace = release_grace
        self.hot_buttons = frozenset().union(*(b["buttons"] for b in bindings)) if bindings else frozenset()
        self.held = frozenset()
        self.active = None
        self.started = 0.0
        self.mismatch_since = None
        self.fired = False
        self.last_fired = {}
        self.locked_until_release = False
        self.release_since = None
        self.sequence_start = None  # BCS_SEQUENTIAL_BUTTON_ENTRY_V1

    def on_buttons(self, held):
        # Record the beginning of a button sequence; key order is irrelevant.
        previous = self.held & self.hot_buttons
        current = frozenset(held) & self.hot_buttons
        if current and not previous:
            self.sequence_start = self.clock()
        elif not current:
            self.sequence_start = None
        # A real release lasting long enough unlocks the next shortcut, even
        # if no periodic tick happened while the buttons were up.
        if current and not previous and self.release_since is not None:
            if self.clock() - self.release_since >= 0.18:
                self.locked_until_release = False
                self.fired = False
                self.active = None
                self.mismatch_since = None
            self.release_since = None
        self.held = frozenset(held)
        self.tick()

    def tick(self):
        now = self.clock()
        projected = self.held & self.hot_buttons
        if not projected:
            self.sequence_start = None
            if self.release_since is None:
                self.release_since = now
            if (self.fired or self.locked_until_release) and now - self.release_since < 0.18:
                self.locked_until_release = True
                return
            self.active = None
            self.mismatch_since = None
            self.fired = False
            self.locked_until_release = False
            return
        if self.locked_until_release:
            return
        match = next((i for i, b in enumerate(self.bindings)
                      if b["buttons"] == projected), None)
        # BCS_STEAM_TRIPLE_PROMOTION_V1
        if match is not None and self.active is not None:
            next_buttons = self.bindings[match]["buttons"]
            prior_buttons = self.bindings[self.active]["buttons"]
            if len(next_buttons) == 3 and prior_buttons < next_buttons:
                if self.fired:
                    self.locked_until_release = True
                    self.active = None
                    self.mismatch_since = None
                    return
                # Third button immediately promotes pair to triple.
                self.active = match
                self.started = now
                self.fired = False
                self.mismatch_since = None
        if match == self.active:
            self.mismatch_since = None
        elif self.active is not None:
            if self.mismatch_since is None:
                self.mismatch_since = now
            if now - self.mismatch_since >= self.release_grace:
                old_binding = self.bindings[self.active]
                # Releasing a triple must not trigger one of its pairs.
                # A completed action requires a full button release.
                if self.fired or len(old_binding["buttons"]) == 3:
                    self.locked_until_release = True
                    self.active = None
                    self.mismatch_since = None
                    return
                self.active = match
                self.started = now
                self.fired = False
                self.mismatch_since = None
        else:
            self.active = match
            self.started = now
            self.fired = False
            self.mismatch_since = None

        if self.active is not None and not self.fired and self.mismatch_since is None:
            b = self.bindings[self.active]
            # Let the user hold the first button, then tap the second.
            # Only non-destructive actions gain this short-tap allowance.
            # Do not fast-trigger a pair which is part of a configured triple.
            has_superset = any(b["buttons"] < other["buttons"]
                               for other in self.bindings)
            quick_sequence = (
                b["action"] in (
                    "audio:cycle-output", "copy", "paste",
                    "target:builtin:AudioCycle",
                    "target:builtin:ClipboardCopy",
                    "target:builtin:ClipboardPaste",
                )
                and not has_superset
                and self.sequence_start is not None
                and self.started - self.sequence_start >= 0.45
                and now - self.started >= 0.06
            )
            # A pair shared with a triple cannot fire before the user has
            # had a short opportunity to press the third button. Keep the
            # configured hold time unchanged; do not override safety holds.
            effective_hold = max(b["hold"], 0.65) if has_superset else b["hold"]
            if now - self.started >= effective_hold or quick_sequence:
                self.fired = True
                if now - self.last_fired.get(self.active, -float("inf")) >= b["cooldown"]:
                    self.last_fired[self.active] = now
                    self.on_action(b["action"], str(b["name"]))

class HidReader:
    def __init__(self, loop, on_change: Callable[[frozenset[str]], None]):
        self.loop = loop
        self.on_change = on_change
        self.nodes = {}  # fd -> node
        self.held = {}   # fd -> frozenset[str]
        self.fresh_at = {}  # fd -> last complete HID report
        self.combined = frozenset()
        self.reports = 0
        self.transitions = 0
        self.other_reports = 0
        self.last_report_at = 0.0

    def scan(self):
        listed = device_info()
        wanted = {d["node"] for d in listed if d["readable"]}
        for fd, node in list(self.nodes.items()):
            if node not in wanted:
                self.drop(fd)
        current = set(self.nodes.values())
        for node in sorted(wanted - current):
            try:
                fd = os.open(node, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
                try:
                    self.loop.add_reader(fd, self._read, fd)
                except (OSError, ValueError):
                    os.close(fd)
                    raise
                self.nodes[fd] = node
                self.held[fd] = frozenset()
                self.fresh_at[fd] = self.loop.time()
                LOG.info("Controller HID available: %s", node)
            except (OSError, ValueError) as exc:
                LOG.warning("Unable to open %s: %s", node, exc)
        self._publish()
        return listed

    def drop(self, fd):
        node = self.nodes.pop(fd, None)
        self.held.pop(fd, None)
        self.fresh_at.pop(fd, None)
        try:
            self.loop.remove_reader(fd)
        except (OSError, ValueError):
            pass
        try:
            os.close(fd)
        except OSError:
            pass
        if node:
            LOG.info("Controller HID disconnected: %s", node)
        self._publish()

    def close(self):
        for fd in list(self.nodes):
            self.drop(fd)

    def _read(self, fd):
        # Never grab devices, write to them or send feature reports.
        while fd in self.nodes:
            try:
                data = os.read(fd, 64)
            except BlockingIOError:
                return
            except OSError:
                self.drop(fd)
                return
            if not data:
                self.drop(fd)
                return
            held = decode_report(data)
            if held is None:
                self.other_reports += 1
                continue
            self.reports += 1
            self.last_report_at = self.loop.time()
            self.fresh_at[fd] = self.last_report_at
            if held != self.held.get(fd):
                self.held[fd] = held
                self.transitions += 1
                self._publish()

    def expire_stale(self):
        # Avoid stale button state from a disconnected HID device.
        # A held state expires unless new device reports arrive within 0.75s.
        now = self.loop.time()
        stale = [fd for fd, last in self.fresh_at.items()
                 if self.held.get(fd) and now - last > 0.75]
        for fd in stale:
            self.held[fd] = frozenset()
        if stale:
            self._publish()

    def _publish(self):
        combined = frozenset().union(*self.held.values()) if self.held else frozenset()
        if combined != self.combined:
            self.combined = combined
            self.on_change(combined)


async def action_output(proc):
    """Drain the pipe while retaining only the tail used in the journal."""
    tail=b''
    while chunk:=await proc.stdout.read(16384):
        tail=(tail+chunk)[-4096:]
    await proc.wait()
    return tail


def schedule_action(tasks, action, name, actions, lock):
    if len(tasks)>=16:
        LOG.warning("Controller action queue is full; ignoring %s",action)
        return
    task=asyncio.create_task(execute_action(action,name,actions,lock))
    tasks.add(task)
    task.add_done_callback(tasks.discard)


async def execute_action(action, name, actions, lock):
    async with lock:
        backend = Path.home()/'.local/share/bazzite-companion-manager/backend'
        if (backend/'component_state.py').is_file():
            if str(backend) not in sys.path:
                sys.path.insert(0,str(backend))
            import component_state
            try:
                if not component_state.enabled('controller-input'):
                    return
            except (OSError,ValueError):
                return
        command = [part.replace("{HOME}", str(Path.home())) for part in actions[action]]
        if not os.path.isabs(command[0]):
            LOG.error("Action %s requires an absolute executable path", action)
            return
        env = os.environ.copy()
        uid = os.getuid()
        runtime = f"/run/user/{uid}"
        env.update(HOME=str(Path.home()), XDG_RUNTIME_DIR=runtime,
                   DBUS_SESSION_BUS_ADDRESS=f"unix:path={runtime}/bus",
                   PULSE_SERVER=f"unix:{runtime}/pulse/native")
        LOG.info("Running %s (%s)", action, name)
        try:
            proc = await asyncio.create_subprocess_exec(
                *command, env=env, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                start_new_session=True)
            try:
                output = await asyncio.wait_for(action_output(proc), timeout=45)
            except asyncio.TimeoutError:
                try:
                    os.killpg(proc.pid,signal.SIGKILL)
                except ProcessLookupError:
                    pass
                await asyncio.wait_for(action_output(proc),timeout=3)
                LOG.error("Action timed out: %s", action)
                return
            if proc.returncode:
                LOG.error("Action %s failed (exit %s): %s", action, proc.returncode,
                          output.decode(errors="replace")[-1000:].strip())
            else:
                output_text = output.decode(errors="replace")[-500:].strip()
                LOG.info("Action %s completed%s", action,
                         (": " + output_text) if output_text else "")
        except Exception as exc:
            LOG.error("Error running action %s: %s", action, exc)


async def run(args):
    if args.run or args.preview is not None:
        actions, bindings = load_config(args.config)
        LOG.info("Active shortcuts: %s", len(bindings))
        if not bindings:
            LOG.warning("No enabled shortcuts found in configuration")
    else:
        actions, bindings = {}, []
    loop = asyncio.get_running_loop()
    lock = asyncio.Lock()
    running_tasks = set()

    def action_callback(action, name):
        if args.preview is not None:
            print(f"DRY RUN: {name} -> {action} (NO ACTION EXECUTED)", flush=True)
            return
        schedule_action(running_tasks,action,name,actions,lock)

    engine = ShortcutEngine(bindings, action_callback, release_grace=0.20)
    monitor_changes = 0

    def on_change(held):
        nonlocal monitor_changes
        if args.monitor is not None or args.preview is not None:
            monitor_changes += 1
            visible = sorted(b for b in held if BUTTON_BITS[b] < 20)
            print("STEAM BUTTONS:", " + ".join(visible) if visible else "(released)", flush=True)
        if args.monitor is None:
            engine.on_buttons(held)

    reader = HidReader(loop, on_change)
    scanned = reader.scan()
    if not scanned:
        LOG.warning("No Valve Triton controller found. Retrying periodically.")
    elif not reader.nodes:
        LOG.warning("No readable Triton controller device for the current user")
    try:
        if args.monitor is not None:
            print(f"MONITOR {args.monitor} seconds: try the button combinations."
                  " No commands will be executed.", flush=True)
            deadline = loop.time() + args.monitor
            while loop.time() < deadline:
                await asyncio.sleep(min(3, max(0, deadline - loop.time())))
                reader.scan()
            print(f"FINISHED: {reader.reports} HID state reports, "
                  f"{reader.transitions} transitions, "
                  f"{reader.other_reports} other reports, "
                  f"{monitor_changes} combination changes.", flush=True)
            if reader.reports == 0:
                print("No state reports received. Do not enable the service yet: "
                      "include this result when troubleshooting.", flush=True)
        else:
            if args.preview is not None:
                print(f"SAFE TEST {args.preview} seconds: press and hold the combinations."
                      " No mapped actions will be executed.", flush=True)
            preview_deadline = loop.time() + args.preview if args.preview is not None else None
            last_scan = loop.time()
            while preview_deadline is None or loop.time() < preview_deadline:
                delay = 0.05 if reader.nodes else last_scan + 3 - loop.time()
                if preview_deadline is not None:
                    delay = min(delay, preview_deadline - loop.time())
                await asyncio.sleep(max(0, delay))
                now = loop.time()
                reader.expire_stale()
                # Ignore buttons held by a device that stopped reporting.
                if reader.last_report_at and now - reader.last_report_at > 0.8:
                    engine.on_buttons(frozenset())
                engine.tick()
                if now - last_scan >= 3.0:
                    reader.scan()
                    last_scan = now
            if args.preview is not None:
                print("TEST COMPLETE: no actions executed", flush=True)
    finally:
        reader.close()
        if running_tasks:
            await asyncio.gather(*running_tasks, return_exceptions=True)


def self_test():
    def packet(mask, report=0x42):
        return bytes((report, 0x11)) + mask.to_bytes(4, "little") + bytes(58)
    for report in STATE_REPORT_IDS:
        assert decode_report(packet((1 << 4) | (1 << 7), report)) >= {"QAM", "R4"}
    assert decode_report(bytes([0x79, 1])) == frozenset()
    assert decode_report(bytes([0x43, 0])) is None
    clock = [100.0]
    fired = []
    binding = [{"name": "audio", "buttons": frozenset({"L4", "R4"}),
                "action": "audio:cycle-output", "cooldown": 0.9, "hold": 0.1}]
    engine = ShortcutEngine(binding, lambda action, _name: fired.append(action),
                            clock=lambda: clock[0])
    engine.on_buttons({"L4", "R4"})
    clock[0] += 0.12
    engine.tick()
    assert fired == ["audio:cycle-output"], fired
    clock[0] += 2
    engine.tick()
    assert fired == ["audio:cycle-output"], fired
    engine.on_buttons(set())
    clock[0] += 0.2
    engine.tick()
    engine.on_buttons({"R4", "L4"})
    clock[0] += 0.15
    engine.tick()
    assert fired == ["audio:cycle-output", "audio:cycle-output"], fired
    print("SELF-TEST OK: HID, combo L4+R4, hold, repeat protection")


def main():
    parser = argparse.ArgumentParser(description="Steam Controller shortcuts for Bazzite")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--run", action="store_true", help="start the shortcut listener")
    group.add_argument("--monitor", type=int, metavar="SECONDS", help="monitor buttons without executing actions")
    group.add_argument("--preview", type=int, metavar="SECONDS", help="preview recognized actions without executing them")
    group.add_argument("--devices", action="store_true", help="list supported Steam Controller HID devices")
    group.add_argument("--check", action="store_true", help="validate the shortcut configuration")
    group.add_argument("--self-test", action="store_true", help="run a software self-test without hardware")
    parser.add_argument("--summary", action="store_true", help="show only counts with --check")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if args.devices:
        devices = device_info()
        if not devices:
            print("No supported Steam Controller HID device found")
        for d in devices:
            print(f"{d['node']} PID={d['product']:04x} "
                  + ("ACCESSIBLE" if d["readable"] else "INACCESSIBLE: " + d["error"]))
    elif args.check:
        actions, bindings = load_config(args.config)
        print(f"CONFIG OK: {len(actions)} actions, {len(bindings)} active combinations")
        if not args.summary:
            for b in bindings:
                print(" + ".join(sorted(b["buttons"])), "->", b["action"],
                      f"(hold {b.get('hold',0):.2f}s)")
    elif args.self_test:
        self_test()
    else:
        if (args.monitor is not None and not (1 <= args.monitor <= 3600)) or (args.preview is not None and not (1 <= args.preview <= 3600)):
            parser.error("Duration must be between 1 and 3600 seconds")
        try:
            asyncio.run(run(args))
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print("ERROR:", exc, file=sys.stderr)
        sys.exit(1)
