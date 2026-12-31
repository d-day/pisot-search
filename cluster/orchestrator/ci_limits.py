#!/usr/bin/env python3
"""Change the CI run-time lines from the tollbooth page, confirmed by a Bark tap (docs/CI_LIMITS.md).

The page asks the relay (cluster/relay, `/ci-limits/*`), which only holds the request.  This desk,
running inside the orchestrator, polls the relay and does every check itself:

  1. A new request {pr, full} arrives.  The desk makes a random one-time token, keeps only its
     SHA-256 and the two numbers, and sends a Bark notice whose link is  PAGE#confirm=<id>.<token>
     (the token sits after the `#`, so it never reaches a server log).  It then tells the relay the phone
     has been notified, and when the link stops working.
  2. The page, opened from that link, sends the token back.  The desk compares it with the kept hash,
     checks the id and the expiry, and only then writes `status_ci_limits.json` to the status bucket,
     using the numbers it kept itself, never the relay's copy.  The token is spent either way it is right.
  3. A wrong token is told to the relay as a retry (the relay allows 5 tries); nothing is written.

Off unless ORCH_CI_LIMITS=1.  Standard library only.  Never raises out of tick().
"""
import hashlib
import hmac
import json
import os
import secrets
import time
import urllib.error
import urllib.request

MIN_SEC, MAX_SEC = 60, 1800          # the same range as checks/ci_run_time.py LIMIT_RANGE (a test keeps them equal)
TOKEN_TTL_SEC = 600                  # the link works for ten minutes
BARK_GAP_SEC = 20                    # at most one Bark notice every 20 s, whatever the relay says
BARK_TRIES = 3                       # a notice that will not send is given up on after this many tries
OBJECT_NAME = 'status_ci_limits.json'  # the bucket's public-read rule covers status_*.json, so no policy change


def valid_line(v):
    return isinstance(v, int) and not isinstance(v, bool) and MIN_SEC <= v <= MAX_SEC


def sha(token):
    return hashlib.sha256(token.encode('utf-8')).hexdigest()


USER_AGENT = 'pisot-orchestrator'    # Cloudflare answers 403 to Python's default client name, so the relay never saw our polls


def http_json(method, url, token=None, body=None, timeout=15):
    """(status, dict).  A transport error raises OSError; an HTTP error status is returned."""
    data = json.dumps(body).encode('utf-8') if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header('Content-Type', 'application/json')
    req.add_header('User-Agent', USER_AGENT)
    if token:
        req.add_header('Authorization', 'Bearer ' + token)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            status, raw = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, raw = e.code, e.read()
    try:
        return status, json.loads(raw.decode('utf-8') or '{}')
    except ValueError:
        return status, {}


def bark_post(server, key, title, body, url, timeout=15, group='ci-limits', icon=None):
    """One Bark push whose tap opens `url`.  Raises on failure.  Level `timeSensitive` so it shows through focus modes."""
    payload = {'device_key': key, 'title': title, 'body': body, 'url': url, 'level': 'timeSensitive',
               'group': group, 'id': group + '-' + secrets.token_hex(4)}
    if icon:
        payload['icon'] = icon
    req = urllib.request.Request(server.rstrip('/') + '/push', data=json.dumps(payload).encode('utf-8'),
                                 headers={'Content-Type': 'application/json; charset=utf-8', 'User-Agent': USER_AGENT},
                                 method='POST')
    with urllib.request.urlopen(req, timeout=timeout) as r:
        r.read()


class Refused(Exception):
    """apply() was turned down for a reason worth showing on the page."""


class Desk:
    """One pending request at a time.  All outside things are injected, so the tests touch no network.
    A subclass changes what is asked for: NAME, LINK, `fields`, `notice`, `short` and `apply` (ddb_lower.py)."""

    NAME = 'ci-limits'                   # the relay's path, and the log prefix
    LINK = 'confirm'                     # PAGE#<LINK>=<id>.<token>

    def fields(self, req):
        """The checked values of a request, or None when they are not acceptable."""
        pr, full = req.get('pr'), req.get('full')
        return {'pr': pr, 'full': full} if valid_line(pr) and valid_line(full) else None

    def notice(self, p):
        return 'CI limits', ('Set the CI lines to %d s (pull request) and %d s (main)? Tap to confirm. '
                             'Valid 10 minutes.' % (p['pr'], p['full']))

    def short(self, p):
        return '%d / %d s' % (p['pr'], p['full'])

    def apply(self, p, now):
        self.write(json.dumps({'pr': p['pr'], 'full': p['full'], 'set_at': int(now)}, indent=1))

    def __init__(self, relay_url, relay_token, page_url, write, bark, state_path,
                 clock=time.time, rand=secrets.token_urlsafe, http=http_json, log=print):
        self.relay = relay_url.rstrip('/') + '/%s/' % self.NAME
        self.rtoken, self.page_url = relay_token, page_url
        self.write, self.bark, self.state_path = write, bark, state_path
        self.clock, self.rand, self.http, self.log = clock, rand, http, log
        self.pending = None          # {id, hash, exp} and the checked fields
        self.last_bark = 0.0
        self.bark_fails = {}         # request id -> failed sends
        self.counts = {'requests': 0, 'notified': 0, 'applied': 0, 'wrong_token': 0, 'expired': 0,
                       'bark_failed': 0, 'write_failed': 0}
        self._load()

    # -- state kept across a restart (a link already sent must still work) --
    def _load(self):
        try:
            with open(self.state_path, encoding='utf-8') as f:
                p = json.load(f)
            if isinstance(p, dict) and p.get('id') and p.get('hash'):
                self.pending = p
        except (OSError, ValueError):
            pass

    def _save(self):
        try:
            os.makedirs(os.path.dirname(self.state_path) or '.', exist_ok=True)
            tmp = self.state_path + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(self.pending, f)
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.state_path)
        except OSError as e:
            self.log(self.NAME + ': could not save state: %s' % e)

    def _drop(self):
        self.pending = None
        try:
            os.unlink(self.state_path)
        except OSError:
            pass

    def _call(self, method, op, body=None):
        return self.http(method, self.relay + op, self.rtoken, body)

    # -- the two things the relay can hand us --
    def _new(self, req, now):
        rid, want = req.get('id'), self.fields(req)
        if not isinstance(rid, str) or want is None:
            self.log(self.NAME + ': ignored a request with bad fields')
            return
        if self.pending and self.pending['id'] == rid:           # notified, but the relay missed the answer
            self._call('POST', 'notified', {'id': rid, 'exp': int(self.pending['exp'] * 1000)})
            return
        if self.bark_fails.get(rid, 0) >= BARK_TRIES or now - self.last_bark < BARK_GAP_SEC:
            return
        self.counts['requests'] += 1
        token = self.rand(24)
        exp = now + TOKEN_TTL_SEC
        pending = {**want, 'id': rid, 'hash': sha(token), 'exp': exp}
        title, body = self.notice(want)
        try:
            self.bark(title, body, '%s#%s=%s.%s' % (self.page_url, self.LINK, rid, token))
        except Exception as e:
            self.bark_fails[rid] = self.bark_fails.get(rid, 0) + 1
            self.counts['bark_failed'] += 1
            self.last_bark = now
            self.log(self.NAME + ': Bark send failed (%d of %d): %s' % (self.bark_fails[rid], BARK_TRIES, e))
            return
        self.last_bark = now
        self.pending = pending
        self._save()
        self._call('POST', 'notified', {'id': rid, 'exp': int(exp * 1000)})
        self.counts['notified'] += 1
        self.log(self.NAME + ': asked for %s, phone notified' % self.short(want))

    def _confirm(self, req, now):
        rid, token = req.get('id'), req.get('token')
        p = self.pending

        def answer(ok, retry=False, **why):
            self._call('POST', 'result', {'id': rid, 'ok': ok, 'retry': retry, **why})

        if not p or p['id'] != rid or not isinstance(token, str):
            answer(False)
            return
        if now > p['exp']:
            self.counts['expired'] += 1
            self._drop()
            answer(False)
            return
        if not hmac.compare_digest(sha(token), p['hash']):
            self.counts['wrong_token'] += 1
            self.log(self.NAME + ': wrong token')
            answer(False, retry=True)
            return
        try:
            self.apply(p, now)
        except Refused as e:                                     # a reason the person should read
            self.counts['write_failed'] += 1
            self.log(self.NAME + ': refused: %s' % e)
            answer(False, retry=True, error=str(e))
            return
        except Exception as e:                                   # the token was right: let the page try again
            self.counts['write_failed'] += 1
            self.log(self.NAME + ': write failed: %s' % e)
            answer(False, retry=True)
            return
        self._drop()                                             # one use
        self.counts['applied'] += 1
        self.log(self.NAME + ': applied %s' % self.short(p))
        answer(True)

    def tick(self):
        """One poll of the relay.  Returns the state it saw ('' when idle).  Never raises."""
        now = self.clock()
        try:
            status, req = self._call('GET', 'poll')
            if status != 200 or not isinstance(req, dict):
                return ''
            state = req.get('state', '')
            if state == 'new':
                self._new(req, now)
            elif state == 'confirming':
                self._confirm(req, now)
            return state
        except Exception as e:
            self.log(self.NAME + ': poll failed: %r' % e)
            return ''
