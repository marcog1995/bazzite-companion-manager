#!/usr/bin/env python3
"""User service runner for the unified BSM Remote listener (HTTP and HTTPS).

All remote access uses pairing links/codes and per-device Bearer tokens.
Instant LAN (HTTP) is intended only for trusted private networks; do not expose to the Internet.
"""
from __future__ import annotations
import argparse
from http.server import ThreadingHTTPServer
import os
import signal
import threading


class LimitedServer(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False
    request_queue_size = 16

    def __init__(self, *args, **kwargs):
        self.slots = threading.BoundedSemaphore(12)
        self.session_lock = threading.RLock()
        self.action_gate = threading.BoundedSemaphore(1)
        super().__init__(*args, **kwargs)

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


def main():
    ap = argparse.ArgumentParser()
    # Keep optional legacy flags so upgrades from older unit files never fail on restart.
    ap.add_argument('--bind', default='')
    ap.add_argument('--port', type=int, default=0)
    ap.parse_args()
    if os.geteuid() == 0:
        raise SystemExit('Do not run the BSM Remote service as root')
    import remote_server
    stop = threading.Event()

    def handle_signal(*_args):
        stop.set()

    signal.signal(signal.SIGTERM, handle_signal)
    signal.signal(signal.SIGINT, handle_signal)
    remote = None
    try:
        while not stop.is_set():
            try:
                remote = remote_server.start()
            except (ValueError, TypeError, OSError, KeyError):
                raise SystemExit('BSM Remote could not start. Check its transport, certificate, bind address and port.')
            if not remote:
                raise SystemExit('Enable BSM Remote (Instant LAN HTTP or HTTPS) in the Manager')
            mode = remote.config.get('transport', 'https').upper()
            print(f"BSM Remote listening on {remote.config['endpoint']} ({mode})", flush=True)
            while remote.listen_thread.is_alive() and not stop.is_set():
                stop.wait(0.5)
            rebind = getattr(remote, 'rebind_requested', False)
            remote.shutdown()
            remote.server_close()
            remote = None
            if not rebind or stop.is_set():
                break
    except KeyboardInterrupt:
        pass
    finally:
        if remote:
            remote.shutdown()
            remote.server_close()


if __name__ == '__main__':
    main()
