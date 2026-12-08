"""Publish an explicitly selected private IPv4 address through supported DNS APIs."""
from __future__ import annotations

import ipaddress
import json
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

import remote_access as access


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _request(url, *, method='GET', authorization='', data=None, accept='application/json', timeout=12):
    headers = {'Accept':accept}
    if authorization:
        headers['Authorization'] = authorization
    if data is not None:
        headers['Content-Type'] = 'application/json'
    try:
        request = Request(url, method=method, headers=headers,
                          data=json.dumps(data).encode() if data is not None else None)
        with build_opener(NoRedirect()).open(request,timeout=timeout) as response:
            payload = response.read(1_048_577)
        if len(payload) > 1_048_576:
            raise ValueError('The DNS provider returned an oversized response.')
        return payload
    except HTTPError as error:
        if error.code == 404:
            return None
        if error.code == 429:
            raise ValueError('The DNS provider is limiting requests. Wait before trying again.') from None
        raise ValueError(f'The DNS provider rejected the request (HTTP {error.code}). Check token permissions.') from None
    except (URLError, OSError):
        raise ValueError('The DNS provider could not be reached. Check the connection and retry.') from None


def _json(base, auth, path, *, method='GET', data=None):
    body = _request(base+path,method=method,authorization=auth,data=data)
    if body is None:
        return None
    try:
        return json.loads(body) if body else {}
    except ValueError:
        raise ValueError('The DNS provider returned an invalid response.') from None


def _zone(hostname, get):
    labels = hostname.split('.')
    for index in range(len(labels)-1):
        parent = '.'.join(labels[index:])
        zone = get(parent)
        if zone:
            return parent, zone
    raise ValueError('The DNS token cannot access an authoritative zone for this hostname.')


def public_ipv4_records(hostname):
    """Use public DNS-over-HTTPS to diagnose a mismatch with the local resolver."""
    if not access.setup_hostname(hostname):
        return None
    query = urlencode({'name':hostname,'type':'A'})
    for base in ('https://cloudflare-dns.com/dns-query','https://dns.google/resolve'):
        try:
            data = json.loads(_request(base+'?'+query, accept='application/dns-json',timeout=4) or b'null')
        except ValueError:
            continue
        if not isinstance(data,dict) or data.get('Status') not in (0,3):
            continue
        records = data.get('Answer')
        if records is not None and not isinstance(records,list):
            continue
        answers = set()
        for row in records or ():
            if isinstance(row,dict) and row.get('type') == 1 and isinstance(row.get('data'),str):
                try:
                    answers.add(str(ipaddress.IPv4Address(row['data'])))
                except ValueError:
                    continue
        return answers
    return None


def _one(records):
    if len(records) > 1:
        raise ValueError('The hostname has multiple IPv4 records. Choose a dedicated BCM Remote hostname.')
    return records[0] if records else None


def _reconcile_record(current, address, ownership, *, write, delete):
    """Restore only the exact published record while it still matches BCM's last write."""
    if ownership:
        expected = ownership['applied']
        if current != expected:
            if address is None:
                return None
            raise ValueError('The DNS record was changed outside the Manager.')
        previous = ownership['previous']
        if address is None:
            if previous is None:
                delete(current)
            else:
                write(previous,current)
            return None
    else:
        previous = current
        if address is None:
            return None
    if current and current['address'] == address and not current.get('proxied'):
        return ownership
    desired = {'address':address,**({'proxied':False} if current and 'proxied' in current else {})}
    return {'previous':previous,'applied':write(desired,current)}



def _cloudflare(host, address, token, ownership=None):
    def api(path, **options):
        result = _json('https://api.cloudflare.com/client/v4','Bearer '+token,path,**options)
        if result is None:
            return None
        if not result.get('success'):
            raise ValueError('Cloudflare rejected this DNS record. Check Zone Read and DNS Edit permissions.')
        return result['result']

    _, zone = _zone(host,lambda name:_one(api('/zones?'+urlencode({'name':name,'status':'active'})) or []))
    path = '/zones/'+quote(zone['id'],safe='')+'/dns_records'
    named = api(path+'?'+urlencode({'name':host})) or []
    if any(row['type']=='CNAME' for row in named):
        raise ValueError('This hostname already points to a CNAME. Choose a dedicated BCM Remote hostname.')
    def record(row):
        return {'id':row['id'],'address':row['content'],'proxied':bool(row.get('proxied'))}
    old = _one([row for row in named if row['type']=='A'])
    def write(value,current):
        payload={'type':'A','name':host,'content':value['address'],'proxied':value.get('proxied',False)}
        row = (api(path+'/'+quote(current['id'],safe=''),method='PATCH',data=payload) if current else
               api(path,method='POST',data={**payload,'ttl':120}))
        return record(row)
    return _reconcile_record(record(old) if old else None,address,ownership,write=write,
        delete=lambda current: api(path+'/'+quote(current['id'],safe=''),method='DELETE'))


def _desec(host, address, token, ownership=None):
    def api(path, **options):
        return _json('https://desec.io/api/v1','Token '+token,path,**options)

    zone, domain = _zone(host,lambda name:api('/domains/'+quote(name,safe='')+'/'))
    subname = host.removesuffix('.'+zone) if zone != host else ''
    base = '/domains/'+quote(zone,safe='')+'/rrsets/'
    path = base+(quote(subname,safe='') if subname else '@')+'/A/'
    existing = api(path)
    old = {'address':_one(existing['records']),'ttl':existing['ttl']} if existing else None
    minimum = domain.get('minimum_ttl',60)
    if type(minimum) is not int or minimum < 0:
        raise ValueError('deSEC returned an invalid minimum TTL.')
    def write(value,current):
        ttl = value.get('ttl',current['ttl'] if current else max(60,minimum))
        api(base,method='PATCH',data=[{'subname':subname,'type':'A','ttl':ttl,'records':[value['address']]}])
        return {'address':value['address'],'ttl':ttl}
    return _reconcile_record(old,address,ownership,write=write,delete=lambda _current:api(path,method='DELETE'))


def _digitalocean(host, address, token, ownership=None):
    def api(path, **options):
        return _json('https://api.digitalocean.com/v2','Bearer '+token,path,**options)

    zone, _ = _zone(host,lambda name:api('/domains/'+quote(name,safe='')))
    relative = host.removesuffix('.'+zone) if zone != host else '@'
    base = '/domains/'+quote(zone,safe='')+'/records'
    named = api(base+'?'+urlencode({'name':host}))['domain_records']
    if any(row['type']=='CNAME' for row in named):
        raise ValueError('This hostname already points to a CNAME. Choose a dedicated BCM Remote hostname.')
    def record(row):
        return {'id':int(row['id']),'address':row['data']}
    old = _one([row for row in named if row['type']=='A'])
    def write(value,current):
        if current:
            response = api(base+'/'+str(current['id']),method='PUT',data={'data':value['address']})
        else:
            response = api(base,method='POST',data={'name':relative,'type':'A','data':value['address'],'ttl':600})
        return record(response['domain_record'])
    return _reconcile_record(record(old) if old else None,address,ownership,write=write,
        delete=lambda current:api(base+'/'+str(current['id']),method='DELETE'))


def publish(provider, hostname, address, token, ownership=None):
    if not access.private_ipv4(address) or not access.setup_hostname(hostname):
        raise ValueError('Choose a valid hostname and a private LAN IPv4 address.')
    if provider == 'duckdns':
        label = hostname.removesuffix('.duckdns.org')
        if not hostname.endswith('.duckdns.org') or '.' in label:
            raise ValueError('Choose a DuckDNS subdomain.')
        query = urlencode({'domains':label,'token':token,'ip':address})
        result = _request('https://www.duckdns.org/update?'+query)
        if not result or result.strip() != b'OK':
            raise ValueError('DuckDNS rejected the IPv4 update. Check that the token owns this subdomain.')
        return
    submit = {'cloudflare':_cloudflare,'desec':_desec,'digitalocean':_digitalocean}.get(provider)
    if not submit:
        raise ValueError('Choose a supported DNS provider.')
    return submit(hostname,address,token,ownership)

def restore(provider, hostname, token, ownership):
    submit = {'cloudflare':_cloudflare,'desec':_desec,'digitalocean':_digitalocean}.get(provider)
    applied = ownership.get('applied')
    if not submit or not access.setup_hostname(hostname) or not isinstance(applied,dict) or not access.private_ipv4(applied.get('address')):
        raise ValueError('The Manager DNS ownership record could not be verified.')
    submit(hostname,None,token,ownership)
