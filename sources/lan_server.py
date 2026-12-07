#!/usr/bin/env python3
"""Optional, authenticated LAN mapping editor independent from the desktop session.

Authenticated Actions Test runs only pre-registered catalog actions (no shell).
LAN HTTP is intended only for trusted networks; do not expose to the Internet.
"""
from __future__ import annotations
import argparse
from http.cookies import SimpleCookie, CookieError
from http.server import ThreadingHTTPServer
import json
import ipaddress
import os
import secrets
import threading
import time
from urllib.parse import urlsplit
import lan_auth
import manager

LOCK=threading.RLock()
MAX_BODY=96*1024
SESSION_LIFETIME=8*60*60
MANAGER_READS = {
    '/api/state','/api/lan/info','/api/screens','/api/screens/detect',
    '/api/screens/audio','/api/controllers','/api/controller/preference','/api/controller/wake',
    '/api/hotkeys','/api/actions','/api/aliases','/api/supported-actions','/api/reference',
    '/api/ssh-commands','/api/actions-test','/api/profile/export',
}
MANAGER_WRITES = {
    '/api/screens/save','/api/screens/preview','/api/screens/apply','/api/screens/status',
    '/api/screens/audio/test','/api/controller/save','/api/controller/preference',
    '/api/controller/defaults','/api/hotkeys/save','/api/hotkeys/defaults','/api/aliases/save',
    '/api/aliases/defaults','/api/profile/import','/api/reference/pdf','/api/diagnose',
    '/api/document',
}


class LimitedServer(ThreadingHTTPServer):
    daemon_threads=True
    block_on_close=False
    request_queue_size=16
    def __init__(self,*args,**kwargs):
        self.slots=threading.BoundedSemaphore(12)
        self.session_lock=threading.RLock()
        self.sessions={}
        self.failures={}
        self.action_gate=threading.BoundedSemaphore(1)
        self.action_last_run={}
        self.last_cleanup=time.monotonic()
        super().__init__(*args,**kwargs)
    def prune_state(self):
        """Expire idle sessions and rate-limit records, including with no new logins."""
        now=time.monotonic()
        if now-self.last_cleanup < 60:
            return
        with self.session_lock:
            self.sessions={k:v for k,v in self.sessions.items() if v[0]>now}
            self.action_last_run={k:v for k,v in self.action_last_run.items()
                                  if k in self.sessions and now-v<60}
            self.failures={ip:[t for t in attempts if now-t<60]
                           for ip,attempts in self.failures.items()
                           if any(now-t<60 for t in attempts)}
            self.last_cleanup=now

    def process_request(self,request,client_address):
        self.prune_state()
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:super().process_request(request,client_address)
        except Exception:
            self.slots.release()
            raise
    def process_request_thread(self,request,client_address):
        try:super().process_request_thread(request,client_address)
        finally:self.slots.release()


class Handler(manager.Handler):
    server_version='BSM-LAN/'+manager.APP_VERSION
    timeout=10
    def log_message(self,fmt,*args):
        pass  # No credentials, session IDs or submitted mapping data in logs.
    def headers_common(self):
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('X-Frame-Options','DENY')
    def send_json(self,code,value,cookie=None):
        raw=json.dumps(value,ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header('Content-Type','application/json; charset=utf-8')
        self.send_header('Content-Length',str(len(raw)))
        if cookie:self.send_header('Set-Cookie',cookie)
        self.headers_common();self.end_headers();self.wfile.write(raw)
    def check_origin(self):
        origin=self.headers.get('Origin','')
        host=self.headers.get('Host','')
        return bool(host) and (not origin or origin=='http://'+host)
    def host_allowed(self):
        hosts=self.headers.get_all('Host') or []
        if len(hosts) != 1:
            return False
        ip, port = self.connection.getsockname()[:2]
        try:
            address=ipaddress.IPv4Address(ip)
            client=ipaddress.IPv4Address(self.client_address[0])
        except ValueError:
            return False
        if not address.is_private or not client.is_private:
            return False
        return hosts[0] == f'{address}:{port}' or (port == 80 and hosts[0] == str(address))
    def _authorized(self):
        return self.headers.get('X-Bazzite-Token') == 'lan' and self.authorized()
    def session_id(self):
        # Support both browser cookies and Bearer/header tokens for native mobile apps.
        header_token=self.headers.get('X-BSM-Session','').strip()
        if not header_token:
            auth=self.headers.get('Authorization','').strip()
            if auth.lower().startswith('bearer '):
                header_token=auth[7:].strip()
        if header_token and len(header_token)<=128:
            return header_token
        raw=self.headers.get('Cookie','')
        if len(raw)>4096:return ''
        try:
            cookies=SimpleCookie();cookies.load(raw)
            return cookies['bsm_session'].value if 'bsm_session' in cookies else ''
        except (CookieError,KeyError):return ''
    def authorized(self):
        key=self.session_id()
        if not key:return False
        with self.server.session_lock:
            session=self.server.sessions.get(key)
            if not session:return False
            expiry, auth_stamp=session
            current=credential_stamp()
            if expiry<time.monotonic() or auth_stamp!=current:
                self.server.sessions.pop(key,None)
                return False
        return True
    def content(self):
        if self.headers.get('Content-Type','').split(';')[0]!='application/json':
            raise ValueError('JSON required')
        try:length=int(self.headers.get('Content-Length','0'))
        except ValueError:raise ValueError('Invalid body size')
        if length<2 or length>MAX_BODY:raise ValueError('Invalid body size')
        data=json.loads(self.rfile.read(length))
        if not isinstance(data,dict):raise ValueError('JSON object required')
        return data
    def do_GET(self):
        path=urlsplit(self.path).path
        if not self.host_allowed():
            return self.send_json(403,{'error':'Open the LAN address shown in the desktop Manager.'})
        if path in ('/icon.png','/favicon.png'):
            return self.send_icon(path)
        if path=='/':
            document = 'ui.html' if self.authorized() else 'mobile.html'
            data=manager.render_web_page(document).replace('__SESSION_TOKEN__','lan').encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type','text/html; charset=utf-8')
            self.send_header('Content-Length',str(len(data)))
            self.send_header('Content-Security-Policy',"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
            self.headers_common();self.end_headers();self.wfile.write(data);return
        if not path.startswith('/api/'):return self.send_json(404,{'error':'Not found'})
        if not self.authorized():return self.send_json(401,{'error':'Sign in required'})
        if path in MANAGER_READS and self.headers.get('X-Bazzite-Token') == 'lan':
            return super().do_GET()
        try:
            with LOCK:
                if path=='/api/overview':
                    data={'version':manager.APP_VERSION,
                          'app_id':manager.release_manager.APP_ID,
                          'controllers':manager.controller_order(),
                          'preferred_controller':manager.preferred_controller(),
                          'profiles':list(manager.get_screens()['doc']['profiles']),
                          'keyboard_count':len(manager.get_hotkeys()['bindings']),
                          'components':manager.installed_components(),
                          'controllers_installed':manager.installed_universal(),
                          'session':(manager.script_check([str(manager.BIN/'session-switch'),'status'],4)['output'].strip()
                                     if (manager.BIN/'session-switch').is_file() else 'Not installed')}
                elif path=='/api/aliases':data=manager.get_aliases()
                elif path=='/api/hotkeys':data=manager.get_hotkeys()
                elif path=='/api/screens':data=manager.get_screens()['doc']
                elif path=='/api/ssh-commands':data=manager.ssh_command_catalog()
                elif path=='/api/actions-test':data=manager.actions_test_catalog()
                elif path=='/api/reference':data=manager.shortcut_reference()
                elif path in ['/api/controllers/'+x for x in ('steam','dualsense','dualshock4','xbox')]:
                    data=manager.get_controller(path.rsplit('/',1)[1])
                else:return self.send_json(404,{'error':'Not found'})
            return self.send_json(200,data)
        except (ValueError,TypeError,OSError,KeyError) as e:
            return self.send_json(400,{'error':str(e)})
    def do_POST(self):
        path=urlsplit(self.path).path
        if not self.host_allowed() or not self.check_origin():
            return self.send_json(403,{'error':'Request denied'})
        if self.headers.get('X-Bazzite-Token') == 'lan' and path in MANAGER_WRITES:
            if not self._authorized():
                return self.send_json(401,{'error':'Sign in required'})
            if self.headers.get('Origin') != 'http://' + self.headers['Host']:
                return self.send_json(403,{'error':'Cross-origin writes denied'})
            return super().do_POST()
        if path not in ['/api/login','/api/logout','/api/hotkeys','/api/reference/pdf',
                        '/api/controller/preference',
                        '/api/actions-test/preview','/api/actions-test/run'] + ['/api/controllers/'+x for x in ('steam','dualsense','dualshock4','xbox')]:
            return self.send_json(404,{'error':'Not found'})
        if not self.check_origin():return self.send_json(403,{'error':'Cross-origin writes denied'})
        if path=='/api/login':
            try:data=self.content()
            except (ValueError,json.JSONDecodeError):return self.send_json(400,{'error':'Invalid login request'})
            ip=self.client_address[0]
            now=time.monotonic()
            with self.server.session_lock:
                attempts=[t for t in self.server.failures.get(ip,[]) if now-t<60]
                if len(attempts)>=5:return self.send_json(429,{'error':'Too many login attempts. Try again later.'})
                if ip not in self.server.failures and len(self.server.failures)>=256:
                    self.server.failures.pop(next(iter(self.server.failures)))
                self.server.failures[ip]=attempts+[now]
            username=data.get('username');password=data.get('password')
            stamp=credential_stamp()
            if (stamp is None or not lan_auth.check_credentials(username,password)
                    or stamp!=credential_stamp()):
                return self.send_json(401,{'error':'Invalid username or password'})
            cookie=secrets.token_urlsafe(32)
            with self.server.session_lock:
                self.server.failures.pop(ip,None)
                self.server.sessions={k:v for k,v in self.server.sessions.items() if v[0]>now}
                if len(self.server.sessions)>=128:
                    self.server.sessions.pop(next(iter(self.server.sessions)))
                self.server.sessions[cookie]=(now+SESSION_LIFETIME,stamp)
            return self.send_json(200,{'authenticated':True,'token':cookie,'expiresIn':SESSION_LIFETIME,'version':manager.APP_VERSION},
                'bsm_session='+cookie+'; HttpOnly; SameSite=Strict; Path=/; Max-Age='+str(SESSION_LIFETIME))
        if not self.authorized():return self.send_json(401,{'error':'Sign in required'})
        if path=='/api/logout':
            if self.headers.get('X-Bazzite-Token') == 'lan' and self.headers.get('Origin') != 'http://' + self.headers['Host']:
                return self.send_json(403,{'error':'Cross-origin sign-out denied'})
            with self.server.session_lock:self.server.sessions.pop(self.session_id(),None)
            return self.send_json(200,{'authenticated':False},
                'bsm_session=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0')
        # Require an explicit custom header for state-changing requests to
        # prevent cross-origin form posts, in addition to origin verification.
        if self.headers.get('X-BSM-Request')!='1':
            return self.send_json(403,{'error':'Missing request marker'})
        try:
            data=self.content()
            if path=='/api/actions-test/preview':
                return self.send_json(200,manager.preview_test_action(data['action'],data.get('text','')))
            if path=='/api/actions-test/run':
                # Explicitly authorize the exact Actions Test menu, never raw
                # shell/SSH strings. One in-flight run prevents resource spikes.
                if not self.server.action_gate.acquire(blocking=False):
                    return self.send_json(429,{'error':'Another command is running. Try again shortly.'})
                try:
                    item,_,_,_=manager.resolve_test_action(data['action'],data.get('text',''))
                    cooldown=0.35 if item.get('component') in ('audio','clipboard') else 2.0
                    now=time.monotonic()
                    with self.server.session_lock:
                        sid=self.session_id()
                        if now-self.server.action_last_run.get(sid,0)<cooldown:
                            return self.send_json(429,{'error':'Please wait briefly between commands.'})
                        self.server.action_last_run[sid]=now
                    result=manager.run_test_action(data['action'],data.get('text',''),
                                                  data.get('confirmed'),data.get('confirmation'))
                    return self.send_json(200,result)
                finally:self.server.action_gate.release()
            with LOCK:
                if path=='/api/hotkeys':
                    result=manager.save_hotkeys(data['hotkeys'])
                elif path=='/api/controller/preference':
                    result=manager.set_preferred_controller(data.get('which'))
                elif path=='/api/reference/pdf':
                    import base64
                    selected=manager.select_reference_sections(manager.shortcut_reference(),data.get('sections'))
                    filename='bazzite-shortcuts-'+'-'.join(x['id'] for x in selected['sections'])+'.pdf'
                    result={'filename':filename,
                            'base64':base64.b64encode(manager.reference_pdf(selected)).decode('ascii')}
                else:
                    kind=path.rsplit('/',1)[1]
                    sync = data.get('sync',manager.controller_sync_preference()) is True
                    with manager.controller_config_lock():
                        result=(manager.save_controller_synchronized(kind,data['bindings'])
                                if sync else manager.save_controller(kind,data['bindings']))
                        manager.save_controller_sync_preference(sync)
            return self.send_json(200,result)
        except (ValueError,TypeError,OSError,KeyError,json.JSONDecodeError) as e:
            return self.send_json(400,{'error':str(e)})
        except Exception:
            return self.send_json(500,{'error':'Internal server error'})


def credential_stamp():
    try:
        st=lan_auth.PATH.stat()
    except OSError:
        return None
    return st.st_dev,st.st_ino,st.st_ctime_ns


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--bind',default='0.0.0.0')
    ap.add_argument('--port',type=int,default=8765)
    args=ap.parse_args()
    if os.geteuid()==0:raise SystemExit('Do not run LAN service as root')
    # BSM Remote can reuse the user unit without enabling the legacy HTTP listener.
    import remote_access
    import remote_server
    try:
        config = remote_access.settings()
    except (ValueError, OSError):
        config = {}
    legacy = manager.release_manager.lan_http_allowed() and not config.get('remoteOnly') and lan_auth.configured()
    server = None
    if legacy:
        try:
            server = LimitedServer((args.bind, args.port), Handler)
        except OSError:
            print('LAN Web could not bind its HTTP port.', flush=True)
    remote = None
    try:
        try:
            remote = remote_server.start()
        except (ValueError, TypeError, OSError, KeyError):
            print('BSM Remote HTTPS could not start. Check its certificate, bind address and port.', flush=True)
        if server:
            print(f'BSM LAN manager listening on {args.bind}:{args.port} (login required)', flush=True)
            server.serve_forever()
        elif remote:
            remote.listen_thread.join()
        else:
            raise SystemExit('Configure LAN Web credentials or enable BSM Remote HTTPS in the Manager')
    except KeyboardInterrupt:
        pass
    finally:
        if remote:
            remote.shutdown()
            remote.server_close()
        if server:
            server.server_close()

if __name__=='__main__':main()
