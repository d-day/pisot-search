#!/usr/bin/env python3
"""Ask the cloud to stop this machine, right before the node powers itself off.

    python3 cloud_stop.py          # one line on stdout, exit 0 always

Some clouds go on billing a machine whose guest ran `poweroff` until they get a stop from
their own API. Oracle does (docs/ORACLE.md); AWS and Google move the machine to stopped by
themselves. This is the node's own half of the fix, next to the orchestrator's STOP
(`ORCH_STOP_OFF_GUESTS`, docs/ORCHESTRATOR.md).

One setting, no cloud in its name: PISOT_CLOUD_STOP (default 1; 0 turns it off). The node finds
out which cloud it is on, and HANDLERS says what to do there. A cloud with no entry is a no-op
that contacts nobody but the machine's own metadata service. To add a cloud, add one function
and one line to HANDLERS.

It never raises, never waits more than DEADLINE_SEC, and never replaces the poweroff: run.sh
and gcp_budget_guard.py run `sudo poweroff` right after it whatever it printed. Success only
means the machine is going down a few seconds sooner, with its billing ended.

Oracle: with the machine's own identity (an "instance principal": a certificate Oracle puts in
the metadata service), log in to Oracle's auth service for a short token, then send SOFTSTOP for
this instance. Oracle accepts it only if a policy lets the node stop itself, otherwise the call
is refused and the poweroff follows as before. An Oracle preemptible machine cannot be stopped, only deleted: the
cluster file's OCI_PREEMPTIBLE=1 gives the node PISOT_CLOUD_STOP_HOW=delete-keep-disk (or
delete-with-disk), and the request is then a DELETE, which needs its own policy (docs/ORACLE.md).
The signing follows Oracle's published request signing (rsa-sha256 over date, (request-target), host and the body headers). Standard library
plus the `openssl` command; nothing is installed.
"""
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from email.utils import formatdate
from urllib.parse import urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

DEADLINE_SEC = 25     # all of it; run.sh also wraps the call in `timeout`
STEP_SEC = 10         # one network call or one openssl run
IMDS_OCI = 'http://169.254.169.254/opc/v2'
IMDS_HEADERS = {'Authorization': 'Bearer Oracle'}


class Refused(Exception):
    """The cloud answered, and the answer was no."""


def http(method, url, headers=None, body=None, timeout=STEP_SEC):
    """(status, text). Status 0 means the request failed outright."""
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode('utf-8', 'replace')
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode('utf-8', 'replace')[:300]
    except Exception:
        return 0, ''


def openssl(args, data=b''):
    p = subprocess.run(['openssl'] + args, input=data, capture_output=True, timeout=STEP_SEC, check=True)
    return p.stdout


class Signer:
    """Oracle request signing: an Authorization header for one request."""

    def __init__(self, key_id, key_path, names, run=openssl):
        self.key_id, self.key_path, self.names, self.run = key_id, key_path, names, run

    def headers(self, method, url, body=b'', content_type='application/json', now=None):
        u = urlparse(url)
        h = {'date': formatdate(now, usegmt=True), 'host': u.netloc}
        if method.upper() in ('POST', 'PUT', 'PATCH'):
            h['content-length'] = str(len(body))
            h['content-type'] = content_type
            h['x-content-sha256'] = base64.b64encode(hashlib.sha256(body).digest()).decode()
        target = f'{method.lower()} {u.path}' + (f'?{u.query}' if u.query else '')
        lines = [f'(request-target): {target}' if n == '(request-target)' else f'{n}: {h[n]}' for n in self.names]
        sig = base64.b64encode(self.run(['dgst', '-sha256', '-sign', self.key_path], '\n'.join(lines).encode())).decode()
        out = {k: v for k, v in h.items() if k != 'host'}   # the HTTP client adds Host itself
        out['Authorization'] = (f'Signature algorithm="rsa-sha256",headers="{" ".join(self.names)}",'
                                f'keyId="{self.key_id}",signature="{sig}",version="1"')
        return out


def _pem_body(pem):
    return re.sub(r'-----(BEGIN|END) [A-Z ]+-----|\s', '', pem)


def tenancy_of(subject):
    m = re.search(r'opc-(?:tenant|identity):([^,/+\s]+)', subject)
    if not m:
        raise Refused('the certificate has no tenancy')
    return m.group(1)


# PISOT_CLOUD_STOP_HOW -> (method, query, the answer that means yes). Any other value is the plain stop.
OCI_STOP = ('POST', 'action=SOFTSTOP', 200)
OCI_HOW = {'delete-keep-disk': ('DELETE', 'preserveBootVolume=true', 204),
           'delete-with-disk': ('DELETE', 'preserveBootVolume=false', 204)}


def stop_oci(fetch=http, run=openssl, now=time.time, deadline=None, how=None):
    """Stop (or, for a preemptible machine, delete) this instance as itself. Returns 'ok'; raises Refused
    or anything else."""
    method, query, yes = OCI_HOW.get(os.environ.get('PISOT_CLOUD_STOP_HOW', '') if how is None else how, OCI_STOP)
    deadline = deadline or now() + DEADLINE_SEC

    def imds(path):
        if now() > deadline:
            raise Refused('out of time')
        st, body = fetch('GET', f'{IMDS_OCI}/{path}', IMDS_HEADERS)
        if st != 200 or not body.strip():
            raise Refused(f'metadata {path}: {st}')
        return body.strip()

    instance = imds('instance/id')
    region = imds('instance/canonicalRegionName')
    try:
        domain = json.loads(imds('instance/regionInfo')).get('realmDomainComponent') or 'oraclecloud.com'
    except (Refused, ValueError):
        domain = 'oraclecloud.com'
    leaf, leaf_key, inter = (imds(f'identity/{n}.pem') for n in ('cert', 'key', 'intermediate'))

    with tempfile.TemporaryDirectory(prefix='cloud_stop_') as d:
        os.chmod(d, 0o700)

        def put(name, text):
            path = os.path.join(d, name)
            with open(path, 'w') as f:
                f.write(text)
            return path

        leaf_cert, leaf_key_path = put('leaf.pem', leaf + '\n'), put('leaf_key.pem', leaf_key + '\n')
        subject = run(['x509', '-in', leaf_cert, '-noout', '-subject', '-nameopt', 'RFC2253']).decode()
        fp = run(['x509', '-in', leaf_cert, '-noout', '-fingerprint', '-sha1']).decode().split('=', 1)[1].strip().upper()
        tenancy = tenancy_of(subject)
        session_key = put('session_key.pem', run(['genpkey', '-algorithm', 'RSA', '-pkeyopt', 'rsa_keygen_bits:2048']).decode())
        session_pub = run(['pkey', '-in', session_key, '-pubout']).decode()

        # 1. A short token for the session key, signed with the machine's certificate.
        auth_url = f'https://auth.{region}.{domain}/v1/x509'
        payload = json.dumps({'certificate': _pem_body(leaf), 'publicKey': _pem_body(session_pub),
                              'intermediateCertificates': [_pem_body(inter)]}).encode()
        names = ['date', '(request-target)', 'content-length', 'content-type', 'x-content-sha256']
        hdr = Signer(f'{tenancy}/fed-x509/{fp}', leaf_key_path, names, run).headers('POST', auth_url, payload, now=now())
        hdr['Content-Type'] = 'application/json'
        st, body = fetch('POST', auth_url, hdr, payload)
        if st != 200:
            raise Refused(f'login refused: {st}')
        token = json.loads(body).get('token')
        if not token:
            raise Refused('login gave no token')

        # 2. The stop or delete of this instance, signed with the session key.
        url = f'https://iaas.{region}.{domain}/20160918/instances/{instance}?{query}'
        names = ['date', '(request-target)', 'host']
        if method == 'POST':
            names += ['content-length', 'content-type', 'x-content-sha256']
        hdr = Signer(f'ST${token}', session_key, names, run).headers(method, url, b'', now=now())
        if method == 'POST':
            hdr['Content-Type'] = 'application/json'
        st, body = fetch(method, url, hdr, b'' if method == 'POST' else None)
        if st != yes:
            raise Refused(f'{"stop" if method == "POST" else "delete"} refused: {st}')
    return 'ok'


# What to do on each cloud. A cloud that is not here is a no-op (AWS and Google need nothing).
HANDLERS = {'oci': stop_oci}


def detect():
    import node_watch
    return node_watch.Cloud().kind


def decide(env, detect=detect, handlers=None):
    """('off' | 'noop' | handler name, why). Contacts nothing but the metadata service."""
    if env.get('PISOT_CLOUD_STOP', '1') != '1':
        return 'off', 'PISOT_CLOUD_STOP is not 1'
    kind = detect()
    if kind in (handlers if handlers is not None else HANDLERS):
        return kind, ''
    return 'noop', f'cloud={kind or "none"} needs no stop'


def main(env=None, detect=detect, handlers=None):
    env = os.environ if env is None else env
    handlers = HANDLERS if handlers is None else handlers
    try:
        what, why = decide(env, detect, handlers)
        if what in ('off', 'noop'):
            print(f'cloud_stop: {what}: {why}', flush=True)
            return 0
        t0 = time.time()
        try:
            res = handlers[what]()
            print(f'cloud_stop: {what}: {res} in {time.time() - t0:.1f}s', flush=True)
        except Refused as e:
            print(f'cloud_stop: {what}: refused ({e}); the poweroff follows', flush=True)
    except Exception as e:   # anything: the poweroff must still follow
        print(f'cloud_stop: failed ({type(e).__name__}: {str(e)[:120]}); the poweroff follows', flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
