#!/usr/bin/env python3
"""Build the BSM Remote site embedded in the Manager release."""
from base64 import b64encode
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parent
PUBLIC = ROOT / 'public'
VERSION = json.loads((ROOT.parent / 'sources/release.json').read_text())['version']
ICON = ROOT.parent / 'assets/bsm-icon.png'


def icon(size, *, apple=False):
    background = ['-background','#191548','-alpha','remove','-alpha','off'] if apple else []
    return subprocess.check_output(['magick', str(ICON), '-strip', '-resize', f'{size}x{size}', *background, 'PNG:-'])


def site_files(version=VERSION):
    files = {}
    for path in sorted(PUBLIC.rglob('*')):
        if path.is_file():
            if path.is_symlink():
                raise ValueError('The PWA bundle must contain regular files')
            files[path.relative_to(PUBLIC).as_posix()] = path.read_bytes()
    files['guide.txt'] = (ROOT.parent / 'documentation/bsm_remote.md').read_bytes()
    for name, size in (('icon-192.png',192), ('icon-512.png',512),
                       ('apple-touch-icon.png',180), ('favicon.png',32)):
        files['icons/' + name] = icon(size, apple=name == 'apple-touch-icon.png')
    icon_version = sha256(b''.join(data for name,data in files.items() if name.startswith('icons/'))).hexdigest()[:16].encode('ascii')
    for name in ('index.html','manifest.webmanifest','sw.js'):
        files[name] = files[name].replace(b'__ICON_VERSION__',icon_version)
    for name in ('ui.js','sw.js'):
        files[name] = files[name].replace(b'__REMOTE_VERSION__', version.encode('ascii'))
    digest = sha256()
    for name, data in files.items():
        digest.update(name.encode() + b'\0')
        digest.update(data)
    build_id = digest.hexdigest()[:16]
    integrity = {name: 'sha256-' + b64encode(sha256(data).digest()).decode()
                 for name, data in files.items() if name != 'sw.js'}
    files['sw.js'] = files['sw.js'].replace(b'__BUILD_ID__', build_id.encode()).replace(
        b'/* build integrity */ {}', json.dumps(integrity, separators=(',',':')).encode())
    files['LICENSE'] = (ROOT / 'LICENSE').read_bytes()
    return files


def build():
    """Stage a site for local development and browser tests."""
    target = ROOT / 'dist/site'
    files = site_files()
    if target.exists():
        shutil.rmtree(target)
    for name, data in files.items():
        path = target / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    print(target.relative_to(ROOT))


if __name__ == '__main__':
    build()
