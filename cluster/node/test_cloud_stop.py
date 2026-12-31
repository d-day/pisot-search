"""Tests for cloud_stop.py: the node's own request to the cloud to end billing before it powers off.

No cloud is contacted. The Oracle metadata service, auth service and compute service are fakes; the
signatures are real (the `openssl` command) and are checked here with openssl against the public keys.

Run: python3 -m unittest cluster.node.test_cloud_stop -v
"""
import base64
import hashlib
import json
import os
import re
import ssl
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import cloud_stop  # noqa: E402
import node_watch  # noqa: E402

TENANCY = 'ocid1.tenancy.oc1..aaaatenant'
INSTANCE = 'ocid1.instance.oc1.iad.aaaainstance'
IMDS = 'http://169.254.169.254/opc/v2'
AUTH_URL = 'https://auth.us-ashburn-1.oraclecloud.com/v1/x509'
STOP_URL = f'https://iaas.us-ashburn-1.oraclecloud.com/20160918/instances/{INSTANCE}?action=SOFTSTOP'


def ossl(*args, data=b''):
    return subprocess.run(['openssl'] + list(args), input=data, capture_output=True, check=True).stdout


def make_identity(d):
    """A self-signed certificate shaped like the one Oracle gives an instance, and its key."""
    cert, key = os.path.join(d, 'c.pem'), os.path.join(d, 'k.pem')
    ossl('req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1', '-keyout', key, '-out', cert,
         '-subj', f'/CN={INSTANCE}/OU=opc-certtype:instance/OU=opc-tenant:{TENANCY}/OU=opc-instance:{INSTANCE}')
    return cert, key


class FakeOracle:
    """Answers the metadata, auth and compute calls and records every request."""

    def __init__(self, cert_pem, key_pem, auth=(200, None), stop=(200, '{}'), imds_missing=()):
        self.cert, self.key = cert_pem, key_pem
        self.auth, self.stop, self.missing = auth, stop, set(imds_missing)
        self.calls = []

    def __call__(self, method, url, headers=None, body=None, timeout=None):
        self.calls.append((method, url, headers or {}, body))
        if url.startswith(IMDS + '/'):
            path = url[len(IMDS) + 1:]
            if path in self.missing:
                return 404, ''
            return 200, {'instance/id': INSTANCE, 'instance/canonicalRegionName': 'us-ashburn-1',
                         'instance/regionInfo': json.dumps({'realmDomainComponent': 'oraclecloud.com'}),
                         'identity/cert.pem': self.cert, 'identity/key.pem': self.key,
                         'identity/intermediate.pem': self.cert}[path]
        if url == AUTH_URL:
            st, body = self.auth
            return st, body if body is not None else json.dumps({'token': 'tok123'})
        if url == STOP_URL:
            return self.stop
        return 0, ''


def signing_string(names, method, url, h):
    path = url.split('.com', 1)[1]
    host = url.split('//', 1)[1].split('/', 1)[0]
    vals = dict((k.lower(), v) for k, v in h.items())
    vals['host'] = host
    return '\n'.join(f'(request-target): {method.lower()} {path}' if n == '(request-target)' else f'{n}: {vals[n]}'
                     for n in names).encode()


def check_signature(test, d, pub_pem, method, url, h):
    """The Authorization header's signature is a valid rsa-sha256 signature, by pub_pem, of what it says it signs."""
    m = re.fullmatch(r'Signature algorithm="rsa-sha256",headers="([^"]+)",keyId="([^"]+)",signature="([^"]+)",version="1"',
                     h['Authorization'])
    test.assertIsNotNone(m, h['Authorization'])
    names = m.group(1).split()
    pub, sig = os.path.join(d, 'p.pem'), os.path.join(d, 's.bin')
    with open(pub, 'w') as f:
        f.write(pub_pem)
    with open(sig, 'wb') as f:
        f.write(base64.b64decode(m.group(3)))
    out = subprocess.run(['openssl', 'dgst', '-sha256', '-verify', pub, '-signature', sig],
                         input=signing_string(names, method, url, h), capture_output=True)
    test.assertEqual(out.returncode, 0, out.stdout + out.stderr)
    return names, m.group(2)


class OracleStop(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name
        self.cert, self.key = make_identity(self.d)
        with open(self.cert) as f, open(self.key) as g:
            self.cert_pem, self.key_pem = f.read(), g.read()
        self.pub = ossl('x509', '-in', self.cert, '-pubkey', '-noout').decode()

    def tearDown(self):
        self.tmp.cleanup()

    def test_logs_in_with_the_machine_certificate_then_sends_softstop(self):
        fake = FakeOracle(self.cert_pem, self.key_pem)
        self.assertEqual(cloud_stop.stop_oci(fetch=fake), 'ok')
        posts = [c for c in fake.calls if c[0] == 'POST']
        self.assertEqual([c[1] for c in posts], [AUTH_URL, STOP_URL])

        # 1. the login: signed by the certificate's key, key id tenancy/fed-x509/<SHA1 fingerprint>
        _, _, h, body = posts[0]
        names, key_id = check_signature(self, self.d, self.pub, 'POST', AUTH_URL, h)
        der = ssl.PEM_cert_to_DER_cert(self.cert_pem)
        fp = ':'.join(f'{b:02X}' for b in hashlib.sha1(der).digest())
        self.assertEqual(key_id, f'{TENANCY}/fed-x509/{fp}')
        self.assertEqual(names, ['date', '(request-target)', 'content-length', 'content-type', 'x-content-sha256'])
        self.assertEqual(h['x-content-sha256'], base64.b64encode(hashlib.sha256(body).digest()).decode())
        self.assertEqual(h['content-length'], str(len(body)))
        payload = json.loads(body)
        self.assertEqual(sorted(payload), ['certificate', 'intermediateCertificates', 'publicKey'])
        self.assertNotIn('BEGIN', body.decode())
        self.assertNotIn('\n', payload['publicKey'])

        # 2. the stop: signed by the session key whose public half went in the login, key id ST$<token>
        _, _, h2, body2 = posts[1]
        session_pub = '-----BEGIN PUBLIC KEY-----\n' + payload['publicKey'] + '\n-----END PUBLIC KEY-----\n'
        names2, key_id2 = check_signature(self, self.d, session_pub, 'POST', STOP_URL, h2)
        self.assertEqual(key_id2, 'ST$tok123')
        self.assertEqual(names2, ['date', '(request-target)', 'host', 'content-length', 'content-type', 'x-content-sha256'])
        self.assertEqual(body2, b'')
        self.assertEqual(h2['content-length'], '0')
        self.assertEqual(h2['x-content-sha256'], base64.b64encode(hashlib.sha256(b'').digest()).decode())

    def test_a_preemptible_machine_is_deleted_not_stopped(self):
        for how, keep in (('delete-keep-disk', 'true'), ('delete-with-disk', 'false')):
            with self.subTest(how):
                url = STOP_URL.replace('action=SOFTSTOP', f'preserveBootVolume={keep}')
                fake = FakeOracle(self.cert_pem, self.key_pem)
                calls = []

                def fetch(method, u, headers=None, body=None, fake=fake):
                    calls.append((method, u, headers, body))
                    return (204, '') if u == url else fake(method, u, headers, body)
                self.assertEqual(cloud_stop.stop_oci(fetch=fetch, how=how), 'ok')
                method, u, h, body = calls[-1]
                self.assertEqual((method, u, body), ('DELETE', url, None))
                login = json.loads(next(c for c in calls if c[1] == AUTH_URL)[3])
                pub = '-----BEGIN PUBLIC KEY-----\n' + login['publicKey'] + '\n-----END PUBLIC KEY-----\n'
                names, _ = check_signature(self, self.d, pub, 'DELETE', url, h)
                self.assertEqual(names, ['date', '(request-target)', 'host'])
                self.assertFalse(any('SOFTSTOP' in c[1] for c in calls))

    def test_an_unknown_way_of_stopping_is_the_plain_stop(self):
        fake = FakeOracle(self.cert_pem, self.key_pem)
        self.assertEqual(cloud_stop.stop_oci(fetch=fake, how='delete'), 'ok')
        self.assertEqual([c[1] for c in fake.calls if c[0] != 'GET'], [AUTH_URL, STOP_URL])

    def test_the_private_key_is_not_left_on_disk(self):
        seen = []
        real = tempfile.TemporaryDirectory

        class Spy(real):
            def __init__(self, *a, **k):
                super().__init__(*a, **k)
                seen.append(self.name)
        cloud_stop.tempfile.TemporaryDirectory = Spy
        try:
            cloud_stop.stop_oci(fetch=FakeOracle(self.cert_pem, self.key_pem))
        finally:
            cloud_stop.tempfile.TemporaryDirectory = real
        self.assertEqual(len(seen), 1)
        self.assertFalse(os.path.exists(seen[0]))

    def test_a_refusal_is_raised_not_swallowed_here(self):
        for what, fake in {
            'login refused': FakeOracle(self.cert_pem, self.key_pem, auth=(401, 'no')),
            'login without a token': FakeOracle(self.cert_pem, self.key_pem, auth=(200, '{}')),
            'stop refused (no policy)': FakeOracle(self.cert_pem, self.key_pem, stop=(404, 'NotAuthorizedOrNotFound')),
            'no identity certificate': FakeOracle(self.cert_pem, self.key_pem, imds_missing=['identity/cert.pem']),
        }.items():
            with self.subTest(what), self.assertRaises(cloud_stop.Refused):
                cloud_stop.stop_oci(fetch=fake)

    def test_stops_waiting_after_the_deadline(self):
        t = iter(range(0, 1000, 20))
        with self.assertRaises(cloud_stop.Refused):
            cloud_stop.stop_oci(fetch=FakeOracle(self.cert_pem, self.key_pem), now=lambda: next(t))

    def test_the_tenancy_is_read_from_the_certificate(self):
        self.assertEqual(cloud_stop.tenancy_of(f'CN=x,OU=opc-instance:i,OU=opc-tenant:{TENANCY}'), TENANCY)
        with self.assertRaises(cloud_stop.Refused):
            cloud_stop.tenancy_of('CN=nobody')

    def test_main_never_fails_whatever_happens(self):
        def refuses():
            raise cloud_stop.Refused('stop refused: 404')

        def crashes():
            raise RuntimeError('boom')
        for h, word in ((refuses, 'refused'), (crashes, 'failed'), (lambda: 'ok', 'ok')):
            with self.subTest(word):
                self.assertEqual(cloud_stop.main({}, detect=lambda: 'oci', handlers={'oci': h}), 0)


class PerCloud(unittest.TestCase):
    """The setting is cloud-neutral: a cloud without a handler is a no-op."""

    def boom(self):
        raise AssertionError('a handler ran')

    def test_aws_gcp_and_unknown_clouds_do_nothing(self):
        for kind in ('aws', 'gcp', None, 'somewhere-else'):
            with self.subTest(kind):
                what, why = cloud_stop.decide({}, detect=lambda k=kind: k, handlers={'oci': self.boom})
                self.assertEqual(what, 'noop')
                self.assertEqual(cloud_stop.main({}, detect=lambda k=kind: k, handlers={'oci': self.boom}), 0)

    def test_the_real_table_has_only_oracle_today(self):
        self.assertEqual(sorted(cloud_stop.HANDLERS), ['oci'])

    def test_default_is_on_and_zero_turns_it_off(self):
        self.assertEqual(cloud_stop.decide({}, detect=lambda: 'oci', handlers={'oci': self.boom})[0], 'oci')
        self.assertEqual(cloud_stop.decide({'PISOT_CLOUD_STOP': '1'}, detect=lambda: 'oci', handlers={'oci': self.boom})[0], 'oci')
        self.assertEqual(cloud_stop.decide({'PISOT_CLOUD_STOP': '0'}, detect=lambda: 'oci', handlers={'oci': self.boom})[0], 'off')
        self.assertEqual(cloud_stop.main({'PISOT_CLOUD_STOP': '0'}, detect=lambda: 'oci', handlers={'oci': self.boom}), 0)

    def test_detection_tells_oracle_from_the_other_clouds(self):
        def meta(routes):
            def fetch(method, url, headers=None):
                return routes.get(url, (404, ''))
            return fetch
        self.assertEqual(node_watch.Cloud(meta({f'{node_watch.OCI}/instance/id': (200, 'ocid1.instance')})).kind, 'oci')
        self.assertEqual(node_watch.Cloud(meta({f'{node_watch.AWS}/latest/api/token': (200, 'tok')})).kind, 'aws')
        self.assertEqual(node_watch.Cloud(meta({f'{node_watch.GCP}/instance/id': (200, '1')})).kind, 'gcp')
        self.assertIsNone(node_watch.Cloud(meta({})).kind)

    def test_an_oracle_machine_never_gets_an_interruption_notice(self):
        c = node_watch.Cloud(lambda m, u, h=None: (200, 'x') if u.endswith('/opc/v2/instance/id') else (404, ''))
        self.assertEqual(c.kind, 'oci')
        self.assertIsNone(c.interruption())


if __name__ == '__main__':
    unittest.main()
