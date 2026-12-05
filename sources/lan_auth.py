#!/usr/bin/env python3
"""LAN Web user credentials; password hashes only, no plaintext storage."""
from __future__ import annotations
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import tempfile

PATH = Path.home()/'.config/bazzite-shortcuts-manager/lan-credentials.json'
ROUNDS = 260_000
USERNAME = re.compile(r'[A-Za-z][A-Za-z0-9_-]{2,31}\Z')


def read_credentials():
    if PATH.is_symlink():
        raise ValueError('Credential file must not be a symlink')
    if not PATH.is_file():
        raise ValueError('Set a LAN Web username and password in the desktop Manager first')
    if PATH.stat().st_mode & 0o077:
        raise ValueError('LAN credential file permissions must be 0600')
    data=json.loads(PATH.read_text(encoding='utf-8'))
    if (not isinstance(data,dict) or not isinstance(data.get('username'),str)
        or not USERNAME.fullmatch(data['username'])
        or not isinstance(data.get('salt'),str) or not re.fullmatch(r'[0-9a-fA-F]{32}',data['salt'])
        or not isinstance(data.get('hash'),str) or not re.fullmatch(r'[0-9a-fA-F]{64}',data['hash'])
        or data.get('rounds')!=ROUNDS):
        raise ValueError('Invalid LAN credential configuration')
    return data


def configured():
    try: read_credentials();return True
    except (ValueError, OSError, json.JSONDecodeError): return False


def save_credentials(username,password):
    if not isinstance(username,str) or not USERNAME.fullmatch(username):
        raise ValueError('Username must contain 3–32 letters, numbers, hyphens or underscores')
    if (not isinstance(password,str) or len(password)<4 or len(password)>128
            or any(ord(c)<32 for c in password)):
        raise ValueError('Password must contain 4–128 printable characters')
    root=PATH.parent
    if root.is_symlink():raise ValueError('Credential directory must not be a symlink')
    root.mkdir(parents=True,exist_ok=True)
    if PATH.is_symlink():raise ValueError('Credential file must not be a symlink')
    salt=secrets.token_bytes(16)
    digest=hashlib.pbkdf2_hmac('sha256',password.encode('utf-8'),salt,ROUNDS)
    data={'version':1,'username':username,'salt':salt.hex(),'hash':digest.hex(),'rounds':ROUNDS}
    fd,temp=tempfile.mkstemp(prefix='.lan-auth-',dir=root)
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as f:
            os.fchmod(f.fileno(),0o600)
            json.dump(data,f)
            f.write('\n')
        os.replace(temp,PATH)
    finally:
        if os.path.exists(temp):os.unlink(temp)
    return {'configured':True,'username':username}


def reset_credentials():
    """Remove credentials for this application only; invalidate LAN sessions."""
    if PATH.is_symlink():
        raise ValueError('Credential file must not be a symbolic link')
    if PATH.exists() and not PATH.is_file():
        raise ValueError('Credential path is not a regular file')
    PATH.unlink(missing_ok=True)
    return {'configured':False,'username':''}


def check_credentials(username,password):
    if not isinstance(username,str) or not isinstance(password,str):return False
    if not USERNAME.fullmatch(username) or len(password)>128:return False
    try:data=read_credentials()
    except (ValueError,OSError,json.JSONDecodeError):return False
    if not hmac.compare_digest(username,data['username']):return False
    try:
        expected=bytes.fromhex(data['hash']);salt=bytes.fromhex(data['salt'])
        actual=hashlib.pbkdf2_hmac('sha256',password.encode(),salt,data['rounds'])
        return hmac.compare_digest(actual,expected)
    except (ValueError,TypeError):return False
