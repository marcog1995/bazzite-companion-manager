#!/usr/bin/env python3
"""Portable, stdlib-only launcher. Extract embedded installers into a private user cache."""
import argparse
import hashlib
import os
from pathlib import Path
import runpy
import sys
import tempfile
import re
import shutil
import time



import release_manager


def main():
    if os.geteuid() == 0:
        raise SystemExit('Run Bazzite Shortcuts Manager as a regular desktop user, not root.')
    app=Path(sys.argv[0]).expanduser().resolve()
    if app.name == '__main__.py' and (app.parent/'manager.py').is_file():
        candidates=sorted(app.parent.parent.glob('bazzite-shortcuts-manager-*.pyz'))
        if candidates:
            os.environ['BSM_SOURCE_PYZ']=str(candidates[-1])
        runpy.run_path(str(app.parent/'manager.py'),run_name='__main__')
        return
    release_manager.inspect_pyz(app)
    os.environ['BSM_SOURCE_PYZ']=str(app)
    fingerprint=hashlib.sha256(app.read_bytes()).hexdigest()[:18]
    cache=Path.home()/'.cache'/'bazzite-shortcuts-manager'
    cache.mkdir(parents=True, exist_ok=True, mode=0o700)
    cache.chmod(0o700)
    dest=cache/('payload-'+fingerprint)
    marker=dest/'.ready'
    if not marker.exists():
        work=Path(tempfile.mkdtemp(prefix='.unpack-', dir=cache))
        try:
            release_manager.extract_payload(app,work)
            (work/'.ready').write_text(fingerprint+'\n')
            if not dest.exists():work.rename(dest)
            else:
                import shutil
                shutil.rmtree(work)
        finally:
            if work.exists():
                import shutil
                shutil.rmtree(work)
    # Retain recent payloads for parallel sessions and rollback. Clean only
    # old private unpack directories (not settings, downloaded ZIPs or staging).
    try:
        now=time.time()
        previous=sorted((p for p in cache.iterdir()
                         if p.is_dir() and not p.is_symlink()
                         and re.fullmatch(r'payload-[0-9a-f]{18}',p.name)
                         and (p/'.ready').is_file() and not (p/'.ready').is_symlink()),
                        key=lambda p:(p/'.ready').stat().st_mtime,reverse=True)
        keep=set(previous[:4])|{dest}
        for old in previous:
            if old not in keep and now-(old/'.ready').stat().st_mtime>7*86400:
                shutil.rmtree(old)
    except OSError:
        pass  # Cache maintenance never prevents launching the Manager.
    # Use the system Python, without pip or application installation.
    runpy.run_path(str(dest/'manager.py'),run_name='__main__')


if __name__=='__main__':main()
