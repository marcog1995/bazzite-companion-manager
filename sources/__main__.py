#!/usr/bin/env python3
"""Portable, stdlib-only launcher. Extract embedded installers into a private user cache."""
import os
from pathlib import Path
import runpy
import sys
import tempfile
import re
import shutil
import time



import bcm_paths
import release_manager


def main():
    if os.geteuid() == 0:
        raise SystemExit('Run Bazzite Companion Manager as a regular desktop user, not root.')
    app=Path(sys.argv[0]).expanduser().resolve()
    if app.name == '__main__.py' and (app.parent/'manager.py').is_file():
        sys.path.insert(0,str(app.parent.parent))
        from build_release import build_pyz,current_version
        with tempfile.TemporaryDirectory(prefix='bcm-source-') as work:
            return launch(build_pyz(current_version(),Path(work)))
    return launch(app)


def launch(app):
    metadata=release_manager.inspect_pyz(app)
    os.environ['BCM_SOURCE_PYZ']=str(app)
    fingerprint=metadata['sha256'][:18]
    cache=bcm_paths.cache_dir()
    if cache.is_symlink():
        raise ValueError('The BCM cache cannot be a symbolic link.')
    cache.mkdir(parents=True, exist_ok=True, mode=0o700)
    cache.chmod(0o700)
    dest=cache/('payload-'+fingerprint)
    marker=dest/'.ready'
    if dest.is_symlink() or marker.is_symlink():
        raise ValueError('The BCM payload cache path is unsafe.')
    if marker.is_file() and marker.read_text(encoding='ascii').strip() != fingerprint:
        raise ValueError('The cached BCM payload does not match this package.')
    if not marker.is_file():
        work=Path(tempfile.mkdtemp(prefix='.unpack-', dir=cache))
        try:
            release_manager.extract_payload(app,work)
            (work/'.ready').write_text(fingerprint+'\n')
            try:
                work.rename(dest)
            except OSError:
                if dest.is_symlink() or marker.is_symlink() or not marker.is_file() or marker.read_text().strip()!=fingerprint:
                    raise
        finally:
            if work.exists():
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
