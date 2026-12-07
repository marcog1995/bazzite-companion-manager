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
        raise ValueError('The hostname has multiple IPv4 records. Choose a dedicated BSM Remote hostname.')
    return records[0] if records else None


def _cloudflare(host, address, token):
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
        raise ValueError('This hostname already points to a CNAME. Choose a dedicated BSM Remote hostname.')
    old = _one([row for row in named if row['type']=='A'])
    if old and old['content']==address and not old.get('proxied'):
        return
    record={'type':'A','name':host,'content':address,'proxied':False}
    if old:
        api(path+'/'+quote(old['id'],safe=''),method='PATCH',data=record)
    else:
        api(path,method='POST',data={**record,'ttl':120})


def _desec(host, address, token):
    def api(path, **options):
        return _json('https://desec.io/api/v1','Token '+token,path,**options)

    zone, domain = _zone(host,lambda name:api('/domains/'+quote(name,safe='')+'/'))
    subname = host.removesuffix('.'+zone) if zone != host else ''
    base = '/domains/'+quote(zone,safe='')+'/rrsets/'
    existing = api(base+quote(subname,safe='')+'/A/') if subname else api(base+'@/A/')
    if existing is not None and _one(existing['records']) == address:
        return
    minimum = domain.get('minimum_ttl',60)
    if type(minimum) is not int or minimum < 0:
        raise ValueError('deSEC returned an invalid minimum TTL.')
    # The bulk PATCH endpoint creates or updates this one RRset.
    api(base,method='PATCH',data=[{'subname':subname,'type':'A','ttl':existing['ttl'] if existing else max(60,minimum),
                                 'records':[address]}])


def _digitalocean(host, address, token):
    def api(path, **options):
        return _json('https://api.digitalocean.com/v2','Bearer '+token,path,**options)

    zone, _ = _zone(host,lambda name:api('/domains/'+quote(name,safe='')))
    relative = host.removesuffix('.'+zone) if zone != host else '@'
    base = '/domains/'+quote(zone,safe='')+'/records'
    named = api(base+'?'+urlencode({'name':host}))['domain_records']
    if any(row['type']=='CNAME' for row in named):
        raise ValueError('This hostname already points to a CNAME. Choose a dedicated BSM Remote hostname.')
    old = _one([row for row in named if row['type']=='A'])
    if old and old['data']==address:
        return
    if old:
        api(base+'/'+str(int(old['id'])),method='PUT',data={'data':address})
    else:
        api(base,method='POST',data={'name':relative,'type':'A','data':address,'ttl':600})


def publish(provider, hostname, address, token):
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
    submit(hostname,address,token)
