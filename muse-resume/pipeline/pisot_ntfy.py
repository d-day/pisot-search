#!/usr/bin/env python3
"""Push notices to the operator's phone through ntfy.sh and/or Bark, and the wording of each.

Every node sender goes through here, so they agree on the topic, the title and
the layout. The ntfy topic comes from PISOT_NTFY_TOPIC (NTFY_TOPIC is accepted
for older scripts); the Bark device key comes from PISOT_BARK_KEY, with
PISOT_BARK_SERVER for a self-hosted server (default https://api.day.app).
There are no defaults for either secret: each channel sends only when its
secret is set, and with neither set, nothing is sent. Bark is the simple
channel: headline plus the first detail line, with an icon instead of the
emoji line. ntfy is the detailed channel: the full notice, unchanged.
Both can be on together, and either works alone (docs/NOTIFICATIONS.md,
"Bark"). Bark notices below high priority are deleted after
PISOT_BARK_TTL_SEC seconds (default 10, 0 keeps everything); errors and
critical notices (high and urgent) stay. ntfy keeps everything.
A node sender (PISOT_BARK_SENDER=node, set by run.sh and update.sh) never
deletes its own notice: a detached child would die with the service cgroup
or the poweroff, before the TTL. Instead it registers the notice id in the
status bucket under queue/bark/ and the orchestrator deletes it, but only
after verifying what the notice claimed (the node is down, the node checked
in healthy, or the TTL passed). A notice that lingers is therefore an
unverified claim, which is the point. A laptop or orchestrator sender keeps
the old local detached delete child, which survives there.

Layout. The title is just <node>. The body starts with the emoji on its own
line, then the headline in capitals on its own line, then the details. In the
details a blank line separates rows that start with a number from rows that don't. The emoji
is not sent as an ntfy tag, which would glue it onto the title.

Phones show notices in a proportional font, so nothing is lined up with
spaces. Every detail line is left-aligned with the value first and its meaning
after it ("$14.25 will stop here"). Dollar amounts in one block are zero-padded
to the same width ($09.81 above $14.25) so they line up anyway. <node> is
PISOT_NODE_NAME (the cluster name, which includes the region) or the hostname.

Only figures that can be trusted go in. Spend is an estimate from the hourly
price and is labelled "(est.)"; projections from old estimates are left out.

  python3 pisot_ntfy.py KIND key=value ...   send one notice (used by run.sh)
  python3 pisot_ntfy.py --examples           print every notice with sample values
  python3 pisot_ntfy.py --truth-table        print the docs/NOTIFICATIONS.md truth table
  python3 pisot_ntfy.py --bark-delete ID [SEC]  delete one Bark notice (internal)
docs/NOTIFICATIONS.md shows the examples.
"""
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import uuid

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, '..', '..', 'cluster'))
try:
    import live_settings    # settings changed from the bucket (docs/LIVE_SETTINGS.md)
except ImportError:         # this file is also run away from a full checkout
    live_settings = None
from collections import namedtuple

PRIORITIES = ('min', 'low', 'default', 'high', 'urgent')

# Bark: interruption level per priority, and one icon per tag (docs/icons/,
# served by GitHub Pages). Tapping a Bark notice opens the dashboard.
BARK_LEVELS = {'urgent': 'critical', 'high': 'timeSensitive',
               'low': 'passive', 'min': 'passive', 'default': 'active'}
BARK_ICON_BASE = 'https://d-day.github.io/pisot-search/icons'
DASHBOARD_URL = 'https://d-day.github.io/pisot-search/dashboard.html'

# The emoji for each tag used here.
EMOJI = {'rocket': '\U0001F680', 'heavy_dollar_sign': '\U0001F4B2', 'money_with_wings': '\U0001F4B8',
         'hourglass': '\u231B', 'pause_button': '\u23F8\uFE0F', 'zzz': '\U0001F4A4',
         'white_check_mark': '\u2705', 'tada': '\U0001F389', 'warning': '\u26A0\uFE0F',
         'floppy_disk': '\U0001F4BE', 'arrows_counterclockwise': '\U0001F504',
         'rotating_light': '\U0001F6A8', 'x': '\u274C', 'arrow_forward': '\u25B6\uFE0F',
         'stop_button': '\u23F9\uFE0F', 'package': '\U0001F4E6', 'wastebasket': '\U0001F5D1\uFE0F',
         'repeat': '\U0001F501', 'clipboard': '\U0001F4CB'}


# ---- sending ----------------------------------------------------------------

def topic(env=None):
    env = os.environ if env is None else env
    return (env.get('PISOT_NTFY_TOPIC') or env.get('NTFY_TOPIC') or '').strip()


def bark_key(env=None):
    env = os.environ if env is None else env
    return (env.get('PISOT_BARK_KEY') or '').strip()


def bark_server(env=None):
    env = os.environ if env is None else env
    return (env.get('PISOT_BARK_SERVER') or 'https://api.day.app').strip().rstrip('/')


BARK_KEPT_PRIORITIES = ('high', 'urgent')   # errors and critical: never auto-delete


def bark_ttl(env=None):
    """Seconds before a non-error Bark notice is deleted.
    PISOT_BARK_TTL_SEC overrides, and so does a live setting from the bucket (docs/LIVE_SETTINGS.md); 0 (or negative)
    disables auto-delete."""
    env = os.environ if env is None else env
    try:
        live = live_settings.get('PISOT_BARK_TTL_SEC', env=env) if live_settings else None
        return max(0.0, float(live if live is not None else env.get('PISOT_BARK_TTL_SEC', 10)))
    except (TypeError, ValueError):
        return 10.0


def bark_log_path(env=None):
    """Where delete and registration failures are logged: PISOT_BARK_LOG, else
    bark.log in the node's data folder (PISOT_DATA). '' means stderr only,
    which on a node is the journal or the caller's log file."""
    env = os.environ if env is None else env
    path = (env.get('PISOT_BARK_LOG') or '').strip()
    if path:
        return path
    data = (env.get('PISOT_DATA') or '').strip()
    return os.path.join(data, 'bark.log') if data else ''


def bark_log(msg, env=None):
    """One failure line, to stderr and to the log file when there is one.
    Never to DEVNULL: a delete that silently did not happen is exactly the
    failure this design exists to make visible."""
    print(f'[bark] {msg}', file=sys.stderr, flush=True)
    path = bark_log_path(env)
    if path:
        try:
            with open(path, 'a', encoding='utf-8') as f:
                f.write(f'{time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())} [bark] {msg}\n')
        except OSError:
            pass


def bark_verify_rule(text, body, priority='default'):
    """What must be true before this Bark notice may be deleted:
    'kept' (high/urgent: never), 'off' (the node is confirmed down),
    'healthy' (the node checked in fresh after starting), else 'ttl'
    (the TTL simply passed)."""
    if priority in BARK_KEPT_PRIORITIES:
        return 'kept'
    headline = (text or '').strip().lower()
    first = next((ln.strip().lower() for ln in (body or '').split('\n') if ln.strip()), '')
    if headline == 'powered off' or first == 'powering off now':
        return 'off'
    if headline == 'started':
        return 'healthy'
    return 'ttl'


def _s3_bucket(uri):
    uri = (uri or '').strip()
    if uri.startswith('s3://'):
        return uri[len('s3://'):].split('/', 1)[0]
    return ''


def bark_registry_uri(env, node, bark_id):
    """Where a node registers one Bark notice for the orchestrator to delete:
    queue/bark/<node>/<id>.json in the status bucket. queue/ is the prefix
    node identities may already write (run.sh's up marker lives there for the
    same reason). PISOT_BARK_REGISTRY_URI overrides the base. '' when no
    bucket is known from the node's own settings."""
    env = os.environ if env is None else env
    base = (env.get('PISOT_BARK_REGISTRY_URI') or '').strip().rstrip('/')
    if not base:
        bucket = ''
        for name in ('PISOT_STATUS_S3_URI', 'PISOT_JOBS', 'PISOT_S3_QUEUE', 'PISOT_TEST_QUEUE'):
            bucket = _s3_bucket(env.get(name))
            if bucket:
                break
        if not bucket:
            return ''
        base = f's3://{bucket}/queue/bark'
    safe_node = re.sub(r'[^A-Za-z0-9._-]', '-', node or 'node')
    safe_id = re.sub(r'[^A-Za-z0-9._-]', '-', bark_id or '')
    return f'{base}/{safe_node}/{safe_id}.json' if safe_id else ''


def register_bark_delete(record, env=None, runner=None):
    """Write one registration record to the status bucket, synchronously:
    the node may power off seconds later, so this cannot be a detached
    child either. The aws CLI is how run.sh already writes its markers.
    True when the orchestrator can find it; failures are logged, and the
    notice then lingers on the phone as an unverified claim."""
    env = os.environ if env is None else env
    uri = bark_registry_uri(env, record.get('node', ''), record.get('bark_id', ''))
    if not uri:
        bark_log(f"cannot register delete for {record.get('event')!r}: no status bucket "
                 'in PISOT_STATUS_S3_URI/PISOT_JOBS/PISOT_S3_QUEUE; the notice will linger', env)
        return False
    payload = json.dumps(record, sort_keys=True).encode('utf-8')
    try:
        run = runner or subprocess.run
        r = run(['aws', 's3', 'cp', '-', uri, '--content-type', 'application/json',
                 '--only-show-errors'], input=payload, capture_output=True, timeout=10)
        if r.returncode:
            err = (r.stderr or b'').decode('utf-8', 'replace').strip().splitlines()
            bark_log(f"registering delete at {uri} failed: {err[-1] if err else r.returncode}; "
                     'the notice will linger', env)
            return False
        return True
    except Exception as e:
        bark_log(f'registering delete at {uri} failed: {e}; the notice will linger', env)
        return False


def schedule_bark_delete(notice_id, ttl, env=None):
    """Delete one Bark notice after ttl seconds, from a detached child
    process running this file's --bark-delete mode, so the deletion
    survives the sending process exiting. Laptop and orchestrator senders
    only: on a node this child dies with the service cgroup or the
    poweroff, so node senders register with the orchestrator instead
    (register_bark_delete). Best-effort: never raises, never blocks the
    caller. The key travels in the child's environment, never on its
    command line. The child's stderr is the log file or this process's
    stderr (the journal), never DEVNULL."""
    try:
        child_env = dict(os.environ)
        if env:
            child_env.update({k: str(v) for k, v in env.items()})
        log_file = None
        path = bark_log_path(child_env)
        if path:
            try:
                log_file = open(path, 'a', encoding='utf-8')
            except OSError:
                log_file = None
        subprocess.Popen(
            [sys.executable, os.path.abspath(__file__), '--bark-delete',
             notice_id, str(ttl)],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=log_file or sys.stderr, start_new_session=True, env=child_env)
        if log_file:
            log_file.close()
        return True
    except Exception as e:
        bark_log(f'could not schedule delete: {e}', env)
        return False


def bark_delete(notice_id, ttl=0, env=None, opener=None):
    """Sleep ttl, then POST {device_key, id, delete: 1}. Best-effort."""
    if ttl > 0:
        time.sleep(ttl)
    key = bark_key(env)
    if not key or not notice_id:
        return False
    payload = {'device_key': key, 'id': notice_id, 'delete': 1}
    req = urllib.request.Request(
        bark_server(env) + '/push', data=json.dumps(payload).encode('utf-8'),
        headers={'Content-Type': 'application/json; charset=utf-8'}, method='POST')
    try:
        (opener or urllib.request.urlopen)(req, timeout=15).read()
        return True
    except Exception as e:
        bark_log(f'delete failed for notice {notice_id}: {e}', env)
        return False


def bark_icon(tags):
    """Icon URL for the first known tag, or '' (Bark then shows its own icon)."""
    for t in (tags or '').split(','):
        if t in EMOJI:
            return f'{BARK_ICON_BASE}/{t}.png'
    return ''


BARK_BODY_MAX = 80


def bark_group(text, tags='', node='', priority='default'):
    """Bark group, two kinds of stack. State and lifecycle notices (below
    high: starting, started, job started, budget, job done, powered off)
    group by node lifecycle, 'node:<node>', so one node's whole story is
    one stack. Faults and findings (high and urgent) group by event,
    'event:<event>', so the same fault from many nodes is one stack and a
    fault never hides inside a lifecycle stack. The event is a slug of the
    headline, not the icon tag: several faults share the warning icon and
    must not stack together."""
    if priority in BARK_KEPT_PRIORITIES:
        event = re.sub(r'[^a-z0-9]+', '-', (text or '').lower()).strip('-')
        if not event:
            event = next((t.strip() for t in (tags or '').split(',') if t.strip()), 'notice')
        return f'event:{event}'
    return f'node:{node or "unknown"}'


def bark_body(body, text=''):
    """The simple Bark body: the first detail line only, capped. The full
    details stay on ntfy, the detailed channel."""
    for line in (body or '').split('\n'):
        line = line.strip()
        if line:
            return line if len(line) <= BARK_BODY_MAX else line[:BARK_BODY_MAX - 1] + '…'
    return text


def build_bark_request(key, server, title, text, body, priority='default', tags='', notice_id=None):
    """Bark API v2: POST {server}/push with a JSON body. The headline becomes
    the subtitle, the icon replaces the emoji line, the body is the
    first detail line only, and notices group by node lifecycle or by
    event (bark_group): Bark is the glanceable channel, ntfy the record.
    The title is the node name, which is also the lifecycle group."""
    payload = {'device_key': key, 'title': title, 'subtitle': text.upper(),
               'body': bark_body(body, text),
               'group': bark_group(text, tags, node=title, priority=priority),
               'level': BARK_LEVELS.get(priority, 'active'), 'url': DASHBOARD_URL,
               'id': notice_id or uuid.uuid4().hex}
    icon = bark_icon(tags)
    if icon:
        payload['icon'] = icon
    return urllib.request.Request(
        server + '/push', data=json.dumps(payload).encode('utf-8'),
        headers={'Content-Type': 'application/json; charset=utf-8'}, method='POST')


def topic_from_files(folder):
    """The topic in the first cluster file (*.env) of `folder` that sets one. The laptop tools
    (job.py) have no node.env, so they read it where ops/lib.sh does."""
    import glob
    for path in sorted(glob.glob(os.path.join(folder or '', '*.env'))):
        try:
            with open(path, encoding='utf-8') as f:
                m = re.search(r'(?m)^\s*(?:export\s+)?PISOT_NTFY_TOPIC=["\']?([^\s"\'#]+)', f.read())
        except OSError:
            continue
        if m:
            return m.group(1)
    return ''


def _from_files(folder, name):
    import glob
    for path in sorted(glob.glob(os.path.join(folder or '', '*.env'))):
        try:
            with open(path, encoding='utf-8') as f:
                m = re.search(r'(?m)^\s*(?:export\s+)?' + name + r'=["\']?([^\s"\'#]+)', f.read())
        except OSError:
            continue
        if m:
            return m.group(1)
    return ''


def bark_key_from_files(folder):
    """The Bark key in the first cluster file (*.env) of `folder` that sets one,
    like topic_from_files for the laptop tools."""
    return _from_files(folder, 'PISOT_BARK_KEY')


def node_name(env=None):
    env = os.environ if env is None else env
    return (env.get('PISOT_NODE_NAME') or '').strip() or socket.gethostname()


def _starts_with_number(line):
    """"30 s ...", "$14.25 ...", "~8.2h ..." do; a commit hash such as 14c0979 does not."""
    return bool(re.match(r'[$~]?\d', line)) and not re.match(r'[0-9a-f]{7,40} ', line)


def space_out(body):
    """A blank line wherever rows that start with a number meet rows that do not."""
    out = []
    for line in body.split('\n'):
        if line and out and out[-1] and _starts_with_number(line) != _starts_with_number(out[-1]):
            out.append('')
        out.append(line)
    return '\n'.join(out)


def layout(text, body, tags=''):
    """The message as the phone shows it: emoji, HEADLINE, details."""
    icons = ' '.join(EMOJI[t] for t in tags.split(',') if t in EMOJI)
    return '\n'.join(x for x in (icons, text.upper(), space_out(body)) if x)


def build_request(topic_, title, body, priority='default'):
    # HTTP headers are latin-1; keep titles ASCII so a stray symbol cannot
    # make the whole send fail. The body is UTF-8 and may hold anything.
    headers = {'Title': title.encode('ascii', 'replace').decode('ascii'),
               'Priority': priority if priority in PRIORITIES else 'default'}
    return urllib.request.Request(
        'https://ntfy.sh/' + urllib.parse.quote(topic_, safe=''),
        data=body.encode('utf-8'), headers=headers, method='POST')


def send(text, body, priority='default', tags='', env=None, opener=None, to=None,
         bark_scheduler=None, bark_registrar=None):
    """Send a notice titled '<node>' to every configured channel: ntfy when a
    topic is set, Bark when PISOT_BARK_KEY is set. True if any channel sent.
    Never raises, and one channel failing never blocks the other.
    `to` overrides the ntfy topic from the environment (an empty string turns
    ntfy off for this notice; Bark still follows the environment).
    Below high priority, the Bark notice is deleted after the TTL: a node
    sender (PISOT_BARK_SENDER=node) registers it for the orchestrator to
    delete after verification, and never relies on a local child; any other
    sender schedules the local detached delete child."""
    t = topic(env) if to is None else to.strip()
    key = bark_key(env)
    if not t and not key:
        return False
    title = node_name(env)
    requests = []
    if t:
        requests.append(('ntfy', build_request(t, title, layout(text, body, tags), priority)))
    bark_id = uuid.uuid4().hex if key else None
    if key:
        requests.append(('bark', build_bark_request(
            key, bark_server(env), title, text, body, priority, tags,
            notice_id=bark_id)))
    sent = False
    for channel, req in requests:
        try:
            (opener or urllib.request.urlopen)(req, timeout=15).read()
            sent = True
            if channel == 'bark':
                # Errors and critical notices stay; everything else is
                # deleted after the TTL, by the orchestrator for a node
                # sender (registered, verified first) and by a local
                # detached child for anyone else. Both are skipped when a
                # test opener is injected, unless the matching hook is
                # injected too.
                ttl = bark_ttl(env)
                if priority not in BARK_KEPT_PRIORITIES and ttl > 0:
                    sender = ((os.environ if env is None else env).get('PISOT_BARK_SENDER') or '').strip()
                    if sender == 'node':
                        if opener is None or bark_registrar is not None:
                            record = {'v': 1, 'bark_id': bark_id, 'node': title,
                                      'event': text,
                                      'group': bark_group(text, tags, node=title, priority=priority),
                                      'priority': priority, 'sent_at': int(time.time()),
                                      'ttl': ttl, 'verify': bark_verify_rule(text, body, priority)}
                            (bark_registrar or register_bark_delete)(record, env)
                    elif opener is None or bark_scheduler is not None:
                        (bark_scheduler or schedule_bark_delete)(bark_id, ttl, env)
        except Exception as e:  # a failed notice must never stop the caller
            print(f'[{channel}] send failed: {e}', file=sys.stderr, flush=True)
    return sent


Notice = namedtuple('Notice', 'text body priority tags')


def send_notice(n, **kw):
    return send(n.text, n.body, n.priority, n.tags, **kw)


# ---- layout helpers -----------------------------------------------------------

def usd(rows):
    """[(amount, meaning)] -> lines whose $ amounts share one width: $09.81, $14.25.
    Rows whose amount is None are dropped."""
    rows = [(float(a), m) for a, m in rows if a is not None]
    if not rows:
        return []
    w = max(len(f'{a:.2f}') for a, _ in rows)
    return [f'${a:0{w}.2f} {m}' for a, m in rows]


def body(*parts):
    """Lines from strings and lists. None is dropped; '' is a blank line.
    Repeated, leading and trailing blank lines are removed."""
    out = []
    for p in parts:
        for line in (p if isinstance(p, (list, tuple)) else [p]):
            if line is None or (line == '' and (not out or out[-1] == '')):
                continue
            out.append(str(line))
    while out and out[-1] == '':
        out.pop()
    return '\n'.join(out)


def task_label(key):
    """('B', 13, 1, 4) -> 'B13 d1 L4'; anything else unchanged."""
    if isinstance(key, (list, tuple)) and len(key) == 4:
        c, t, d, l = key
        return f'{c}{t} d{d} L{l}'
    return str(key)


def _num(v, cast=float):
    if v is None or v == '':
        return None
    try:
        return cast(v)
    except (TypeError, ValueError):
        return None


def _plural(n, word):
    if n == 1:
        return f'{n} {word}'
    return f'{n} {word}' + ('es' if word.endswith(('s', 'sh', 'ch', 'x')) else 's')


# ---- the notices ----------------------------------------------------------------
# Each returns a Notice; send_notice() lays it out and titles it with the node.

def started(commit, mode, tmin, tmax, workers, machine='', rate=None, spent=None, budget=None,
            bench=''):
    """Once per boot and configuration. `bench` is startup_bench.py's output."""
    speed = None
    m = re.search(r'Bench \((\d+) cores, ([\d.]+)s\): ([\d.]+)M nodes/s', bench or '')
    if m:
        speed = f'{m.group(3)}M nodes/s speed test ({m.group(1)} cores, {m.group(2)} s)'
    elif bench:
        speed = 'speed test failed'
    rate = _num(rate)
    return Notice('started', body(
        f'{commit} code version', f'{mode} mode', f't={tmin}..{tmax} search range',
        f'{workers} workers', f'{machine} machine' if machine else None,
        f'${rate:.2f}/h configured price' if rate else None,
        '', usd([(_num(spent), 'spent so far (est.)'), (_num(budget), 'total budget')]),
        '', speed), 'default', 'rocket')


def budget_warning(level, spent, cap, budget, rate):
    """Once per level (50%, 80%) per budget value. Figures are the guard's own."""
    spent, cap, budget, rate = (float(x) for x in (spent, cap, budget, rate))
    hours = (cap - spent) / rate if rate > 0 else None
    return Notice(f'{round(float(level) * 100)}% budget alert', body(
        usd([(spent, 'spent so far (est.)'), (cap, 'will stop here'), (budget, 'total budget')]),
        '', f'~{hours:.1f}h until it stops, at ${rate:.2f}/h (cautious)' if hours is not None else None),
        'default', 'heavy_dollar_sign')


def budget_cap(spent, cap, budget):
    return Notice('budget cap', body(
        'powering off now',
        usd([(float(spent), 'spent so far (est.)'), (float(cap), 'stop point'),
             (float(budget), 'total budget')]),
        '', 'progress is saved', 'no 30-minute wait at the cap'), 'high', 'money_with_wings')


def _span(secs):
    """A wait in the notices: `30m`, `45s`, `1m 30s`."""
    secs = int(secs)
    if secs >= 60 and secs % 60 == 0:
        return f'{secs // 60}m'
    return f'{secs}s' if secs < 60 else f'{secs // 60}m {secs % 60}s'


def _wait_name(secs):
    """The same wait in a sentence: `30-minute`, `45-second`, `1m 30s`."""
    secs = int(secs)
    if secs >= 60 and secs % 60 == 0:
        return f'{secs // 60}-minute'
    return f'{secs}-second' if secs < 60 else _span(secs)


def countdown(headline, secs, off_at, stay_file, detail='', cost=None, rate=None, spent=None,
              budget=None, capped=False, priority='default', tags='hourglass'):
    """Out of work: the node powers off after `secs` seconds unless kept up."""
    secs = int(secs)
    cost_line = None
    if cost is None and secs > 0:
        cost_line = f'{_wait_name(secs)} wait: cost unknown'
    wait = f'for the {_wait_name(secs)} wait' + (f' at ${float(rate):.2f}/h' if rate else '')
    return Notice(headline or 'powering off', body(
        detail or None,
        [f'{_span(secs)} until power-off', f'{off_at} power-off time'] if secs > 0 else 'powering off now',
        'cut short by the budget cap' if capped else None,
        '', usd([(cost if secs > 0 else None, wait), (spent, 'spent so far (est.)'),
                 (budget, 'total budget')]), cost_line,
        '', f'touch {stay_file} keeps it up', 'sudo poweroff powers off now'),
        priority, tags)


def staying_up(headline, stay_file, grace_sec, detail='', cap=None, priority='low',
               tags='pause_button'):
    return Notice('staying up', body(
        headline or None, detail or None, 'stay_up file found',
        usd([(cap, 'the budget guard still stops it here')]) or 'no budget guard: power off by hand',
        '', f'rm {stay_file} starts a {_wait_name(grace_sec)} countdown'), priority, tags)


def powered_off(reason, spent=None, budget=None, headline='powered off', priority='default',
                tags='zzz'):
    # run.sh passes "<why>, off now" as the headline when there is no grace period.
    headline, off_now, _ = headline.partition(', off now')
    return Notice(headline, body(
        'powering off now' if off_now else None, reason, '', usd([(_num(spent), 'spent so far (est.)'), (_num(budget), 'total budget')]),
        '', 'compute billing stops'), priority, tags)


def job_done(detail, fleet=False, test=False):
    """Job finished with power-off turned off (PISOT_POWEROFF_WHEN_DONE=0)."""
    fleet, test = (str(v).lower() in ('1', 'true', 'yes') for v in (fleet, test))
    return Notice('FLEET DONE' if fleet else 'test run done' if test else 'job done',
                  body(detail, 'staying up: power-off is turned off'),
                  'high' if fleet else 'default', 'tada' if fleet else 'white_check_mark')


def worker_crashed(rc, recent, log):
    return Notice('worker crashed', body(
        f'{rc} exit status', f'{_plural(int(recent), "crash")} in the last 15 min',
        '30 s until systemd restarts it', f'{log} has the details'), 'high', 'warning')


def self_test_failed(kind, why):
    """The power-on self-test (PISOT_POST) failed on a held node, which stays up."""
    return Notice('self-test failed', body(
        f'{kind} self-test at power-on', why, 'staying up: the node is on hold'), 'high', 'warning')


def idle_backstop(minutes):
    return Notice('idle backstop', body(
        f'{minutes} min with no worker', 'the normal power-off did not happen',
        'powering off now'), 'high', 'warning')


def spot_interruption(cloud, action='stop', when=''):
    when = f'{when[11:16]} UTC' if len(when) >= 16 else 'now'
    if cloud == 'aws':
        verb = {'stop': 'stops', 'terminate': 'terminates', 'hibernate': 'hibernates'}.get(action, action)
        back = ('AWS restarts it when capacity returns' if action in ('stop', 'hibernate')
                else 'it will not come back')
        lines = [f'{when} AWS {verb} it', 'progress is saved', back]
    else:
        lines = [f'{when} GCP preempts it', 'progress is saved',
                 'cluster/ops/start.sh restarts it']
    return Notice('spot interruption', body(lines), 'high', 'warning')


def disk_nearly_full(free, total, path):
    free, total = float(free), float(total)
    return Notice('disk nearly full', body(
        f'{free / 2**30:.1f} GB free ({100 * free / total:.0f}%)', f'{path} folder',
        'the worker may fail soon'), 'high', 'floppy_disk')


def code_updated(old, new, subject=''):
    return Notice('code updated', body(
        f'{new} new version', f'{old} old version', subject[:80] if subject else None),
        'default', 'arrows_counterclockwise')


HELD_REASONS = {
    'version': 'tasks in flight, and the checkpoint format changes',
    'edited': 'tracked files were edited on the node',
    'checkout': 'git checkout refused',
    'stray': 'a search started outside the service is running',
}


def update_held(old, new, reason, inflight=None):
    why = HELD_REASONS.get(reason, reason)
    inflight = _num(inflight, int)
    if reason == 'version' and inflight is not None:
        why = f'{inflight} {why}'
    return Notice('update held', body(
        f'{new} not applied', f'{old} still running', '', why,
        'drain the node, then restart it' if reason == 'version' else None),
        'default', 'pause_button')


def update_failed(old, new, log):
    return Notice('update failed', body(
        f'{new} failed to build', f'{old} still running (rolled back)', f'{log} has the details'),
        'high', 'x')


def task_quarantined(task, reason=''):
    first = str(reason).strip().splitlines()[-1][:120] if str(reason).strip() else None
    return Notice('task quarantined', body(
        f'{task_label(task)} task', 'set aside; other tasks continue', '', first),
        'high', 'warning')


def pisot_found(count):
    count = int(count)
    return Notice('valid Pisot found', body(
        f'{_plural(count, "valid Pisot result")} on this node',
        'q_search_results.jsonl has the details'), 'urgent', 'rotating_light')


def pisot_found_test(count, run):
    """The same find inside a test run: worth a look, but the proof did not move."""
    return Notice('test run: valid Pisot', body(
        f'{_plural(int(count), "valid Pisot result")} in test run {run}',
        'a test run counts toward nothing',
        f'speculative/{run}/results.jsonl has the details'), 'high', 'warning')


def pisot_found_recheck(task, q, solutions=()):
    sols = list(solutions or [])
    lines = [f'{task_label(task)} task', f'{q} Q value']
    for s in sols[:2]:
        if isinstance(s, dict):
            lines.append(f"{s.get('P_desc')} polynomial"[:160])
            if s.get('beta') is not None:
                lines.append(f"{float(s['beta']):.9f} beta")
    if len(sols) > 2:
        lines.append(f'{len(sols) - 2} more solution(s)')
    lines += ['', 'found by the recheck (recertify.py)']
    return Notice('Pisot found', body(lines), 'urgent', 'rotating_light')


NODE_ACTIONS = {
    'start': ('node starting', 'default', 'arrow_forward', 'the machine is being powered on'),
    'stop': ('node stopping', 'default', 'stop_button', 'the machine is being powered off'),
    'deploy': ('node created', 'default', 'package', 'a new machine was launched'),
    'delete': ('node deleted', 'high', 'wastebasket', 'the machine and its disk are gone'),
    'restart': ('node service restarting', 'default', 'repeat', 'the machine stays on'),
}


def node_action(action, by, detail=''):
    """A script or the orchestrator changed a node from outside (ops/lib.sh sends it)."""
    if action not in NODE_ACTIONS:
        raise ValueError(f'unknown node action {action!r}: {", ".join(NODE_ACTIONS)}')
    text, priority, tag, what = NODE_ACTIONS[action]
    return Notice(text, body(what, f'{by} asked for it', detail or None), priority, tag)


JOB_ACTIONS = {
    'config': ('settings changed', 'gear'),
    'start': ('job started', 'clipboard'),
    'stop': ('job stopped', 'stop_button'),
    'release': ('job released', 'clipboard'),
}


def job_action(action, job, detail='', by=''):
    """The job list changed (cluster/ops/job.py sends it). Nodes pick the change up on their own."""
    if action not in JOB_ACTIONS:
        raise ValueError(f'unknown job action {action!r}: {", ".join(JOB_ACTIONS)}')
    text, tag = JOB_ACTIONS[action]
    return Notice(text, body(f'{job} settings' if action == 'config' else f'{job} job', detail or None, f'{by} asked for it' if by else None),
                  'default', tag)


KINDS = {f.__name__: f for f in (
    started, budget_warning, budget_cap, countdown, staying_up, powered_off, job_done,
    worker_crashed, idle_backstop, spot_interruption, disk_nearly_full, code_updated,
    update_held, update_failed, task_quarantined, pisot_found, pisot_found_test,
    pisot_found_recheck, self_test_failed, node_action, job_action)}


def spent_so_far(data_dir, now=None):
    """Spend estimate for a node's data folder: the budget guard's figure while
    it is fresh (the one its cap uses), else the status feed's cost file."""
    now = time.time() if now is None else now
    try:
        with open(os.path.join(data_dir, 'budget_est.json')) as f:
            est = json.load(f)
        if now - float(est['ts']) <= 300:
            return round(float(est['est_usd']), 2)
    except (OSError, ValueError, KeyError, TypeError):
        pass
    try:
        with open(os.path.join(data_dir, 'cost_state.json')) as f:
            return round(float(json.load(f).get('cum_usd') or 0), 2)
    except (OSError, ValueError, TypeError):
        return None


# ---- examples ---------------------------------------------------------------------

STAY = '/var/lib/pisot/data/stay_up'
EXAMPLES = [
    ('1. started', started('a09135f', 'proof', 12, 13, 32, 'c7i.8xlarge', 0.40, 9.80, 15,
                           'Bench (32 cores, 2.8s): 6.51M nodes/s (0.20M/vCPU)')),
    ('2. valid Pisot in a result', pisot_found(1)),
    ('2. valid Pisot on recheck', pisot_found_recheck(
        ('B', 13, 1, 4), 17, [{'P_desc': [1, 2, -1, 0, 3, 1], 'beta': 2.618033988}])),
    ('2. valid Pisot in a test run', pisot_found_test(1, 'smoke-1')),
    ('3. job done, powering off', countdown('job done', 1800, '14:35 UTC', STAY, 't=12..13 finished',
                                            0.20, 0.40, 9.29, 15)),
    ('3. whole fleet finished', countdown('FLEET DONE', 1800, '14:35 UTC', STAY,
                                          '263 cells finished (t=12..13)', 0.20, 0.40, 9.29, 15,
                                          priority='high', tags='tada')),
    ('3. job done, power-off turned off', job_done('t=12..13 finished')),
    ('3. test run done, power-off turned off', job_done('smoke-1: t=9..9 finished', test=True)),
    ('4. budget 50% / 80%', budget_warning(0.5, 9.81, 14.25, 15, 0.54)),
    ('4. budget cap', budget_cap(14.26, 14.25, 15)),
    ('4. worker crashed', worker_crashed(9, 2, '/var/lib/pisot/data/worker.log')),
    ('4. crash loop', countdown('crash loop', 1800, '14:35 UTC', STAY, '9 crashes in the last 15 min',
                                0.20, 0.40, 9.29, 15, priority='high', tags='warning')),
    ('4. self-test failed', countdown('self-test failed', 1800, '14:35 UTC', STAY,
                                      'the search exited with status 1', 0.20, 0.40, 9.29, 15,
                                      priority='high', tags='warning')),
    ('4. self-test failed on a held node', self_test_failed('fast', 'the search exited with status 1')),
    ('4. task quarantined', task_quarantined(('A', 13, 1, 8),
                                             'Traceback ...\nTimeoutExpired: enum_q timed out after 120 s')),
    ('4. idle backstop', idle_backstop(40)),
    ('4. spot interruption (AWS)', spot_interruption('aws', 'stop', '2026-12-22T14:35:00Z')),
    ('4. spot interruption (GCP)', spot_interruption('gcp')),
    ('4. disk nearly full', disk_nearly_full(5 * 2**30, 100 * 2**30, '/var/lib/pisot/data')),
    ('5. idle, others still working', countdown('idle', 1800, '14:35 UTC', STAY,
                                                '3 cells still held by other nodes', 0.20, 0.40,
                                                9.29, 15, tags='zzz')),
    ('grace: cut short by the cap', countdown('job done', 720, '14:17 UTC', STAY, 't=12..13 finished',
                                              0.08, 0.40, 13.95, 15, capped=True)),
    ('grace: staying up', staying_up(None, STAY, 1800, cap=14.25)),
    ('powered off', powered_off('grace period over', 9.49, 15)),
    ('powered off (machine shut down)', powered_off('machine shut down', 9.49, 15)),
    ('code updated', code_updated('14c0979', 'a09135f', 'Merge pull request #85 from d-day/feat/dashboard-speed')),
    ('update held', update_held('14c0979', 'a09135f', 'version', 3)),
    ('update failed', update_failed('14c0979', 'a09135f', '/tmp/pisot-build.log')),
    ('node started from outside', node_action('start', 'start.sh')),
    ('node stopped from outside', node_action('stop', 'stop.sh')),
    ('node created', node_action('deploy', 'deploy.sh')),
    ('node deleted', node_action('delete', 'teardown.sh')),
    ('node service restarted', node_action('restart', 'release.sh', 'the hold was lifted')),
    ('job started', job_action('start', 'bench-1', 'test job, t=9', 'job.py')),
    ('job stopped', job_action('stop', 'bench-1', by='job.py')),
    ('job released', job_action('release', 'bench-1', by='job.py')),
]


def render(n, node='aws-east2'):
    return f'{node}   [{n.priority}]\n{layout(n.text, n.body, n.tags)}'


# ---- the truth table --------------------------------------------------------------
# One row per notice kind, for docs/NOTIFICATIONS.md. Priority, level, group,
# icon and the Bark body come from the example Notice itself, so they cannot
# drift from the code; the test checks the docs hold this exact table and
# that every example has a row. `where` is who sends it: a node sender's
# notices are deleted by the orchestrator after verification, a laptop
# sender's by its own detached child. `lingering` is what it means when the
# notice is still on the phone long after it should have gone: for a
# verified delete, the claim was never confirmed.
CATALOG_INFO = {
    '1. started': ('node', 'booted, once per configuration',
                   'no healthy check-in'),
    '2. valid Pisot in a result': ('node', 'watch_status saw a new valid Pisot',
                                   'kept on purpose: dismiss by hand'),
    '2. valid Pisot on recheck': ('node', 'recertify.py verified a Pisot',
                                  'kept on purpose: dismiss by hand'),
    '2. valid Pisot in a test run': ('node', 'valid Pisot in test run',
                                     'kept on purpose: dismiss by hand'),
    '3. job done, powering off': ('node', 'out of work, grace countdown started',
                                  'orchestrator or registry unreachable'),
    '3. whole fleet finished': ('node', 'first node claims fleet finished',
                                'kept on purpose: dismiss by hand'),
    '3. job done, power-off turned off': ('node', 'job finished, node stays up',
                                          'orchestrator or registry unreachable'),
    '3. test run done, power-off turned off': ('node', 'test run finished, node stays up',
                                               'orchestrator or registry unreachable'),
    '4. budget 50% / 80%': ('node', 'spend crossed 50%/80%, once each',
                            'orchestrator or registry unreachable'),
    '4. budget cap': ('node', 'spend reached 95%, powering off',
                      'kept on purpose: dismiss by hand'),
    '4. worker crashed': ('node', 'worker crashed, max every 30 min',
                          'kept on purpose: dismiss by hand'),
    '4. crash loop': ('node', '9 crashes in 15 min',
                      'kept on purpose: dismiss by hand'),
    '4. self-test failed': ('node', 'power-on self-test failed',
                            'kept on purpose: dismiss by hand'),
    '4. self-test failed on a held node': ('node', 'power-on self-test failed, node held up',
                                           'kept on purpose: dismiss by hand'),
    '4. task quarantined': ('node', 'task errored thrice, set aside',
                            'kept on purpose: dismiss by hand'),
    '4. idle backstop': ('node', 'no worker past grace + 10 min',
                         'kept on purpose: dismiss by hand'),
    '4. spot interruption (AWS)': ('node', 'AWS metadata warned of a spot stop',
                                   'kept on purpose: dismiss by hand'),
    '4. spot interruption (GCP)': ('node', 'GCP metadata warned of preemption',
                                   'kept on purpose: dismiss by hand'),
    '4. disk nearly full': ('node', 'free disk under warn percentage',
                            'kept on purpose: dismiss by hand'),
    '5. idle, others still working': ('node', 'others hold remaining cells',
                                      'orchestrator or registry unreachable'),
    'grace: cut short by the cap': ('node', 'countdown shortened by cap',
                                    'orchestrator or registry unreachable'),
    'grace: staying up': ('node', 'stay_up file paused the countdown',
                          'orchestrator or registry unreachable'),
    'powered off': ('node', 'grace period over, powering off now',
                    'not confirmed down, maybe billing'),
    'powered off (machine shut down)': ('node', 'the machine itself is shutting down',
                                        'not confirmed down, maybe billing'),
    'code updated': ('node', 'update.sh applied new code at start',
                     'orchestrator or registry unreachable'),
    'update held': ('node', 'update held, once per commit',
                    'orchestrator or registry unreachable'),
    'update failed': ('node', 'update.sh build failed and rolled back',
                      'kept on purpose: dismiss by hand'),
    'node started from outside': ('laptop', 'powered on from outside',
                                  'sender/delete child died'),
    'node stopped from outside': ('laptop', 'ops script powered a node off',
                                  'sender/delete child died'),
    'node created': ('laptop', 'deploy.sh launched a machine',
                     'sender/delete child died'),
    'node deleted': ('laptop', 'machine and disk deleted',
                     'kept on purpose: dismiss by hand'),
    'node service restarted': ('laptop', 'node service restarted from outside',
                                'sender/delete child died'),
    'job started': ('laptop', 'job.py started or restarted a job',
                    'sender/delete child died'),
    'job stopped': ('laptop', 'job.py stopped a job',
                    'sender/delete child died'),
    'job released': ('laptop', 'job.py released a job',
                     'sender/delete child died'),
}

# Notices that are not in the catalog above: the orchestrator's own alerts,
# the periodic status snapshot (off), and the boot signal (not a phone notice).
EXTRA_TRUTH_ROWS = [
    ('orchestrator alert', 'orchestrator fault or warning',
     'high/timeSensitive', 'event:orchestrator-alert', 'warning', 'the alert detail',
     'kept', 'none', 'kept on purpose: dismiss by hand'),
    ('status snapshot', 'never sent: periodic snapshots are off',
     '-', '-', '-', '-', 'never sent', 'none', 'old sidecar running, restart service'),
    ('boot up signal', 'booted, for start.sh, ntfy only',
     'min/passive', '-', '-', 'up node, boot id, time, commit',
     'never sent to Bark', 'none', 'not a phone notice'),
]


def _truth_cell(s):
    return str(s).replace('|', '\\|').replace('\n', ' ')


def truth_table_rows():
    """(notice, trigger, priority/level, group, icon, Bark body, delete rule,
    verifier, lingering meaning) for every notice kind."""
    rows = []
    for label, n in EXAMPLES:
        where, trigger, lingering = CATALOG_INFO[label]
        rule = bark_verify_rule(n.text, n.body, n.priority)
        if rule == 'kept':
            delete, verifier = 'kept', 'none'
        elif where == 'node' and rule == 'off':
            delete = 'orchestrator-verified'
            verifier = 'orchestrator: provider/feed silence'
        elif where == 'node' and rule == 'healthy':
            delete = 'orchestrator-verified'
            verifier = 'orchestrator: fresh status feed'
        elif label == '3. job done, powering off':
            # The grace-0 variant says "powering off now" instead of counting
            # down, and that claim is verified like powered off.
            delete = 'orchestrator 10 s / verified'
            verifier = 'orchestrator: clock/provider/feed'
        elif where == 'node':
            delete, verifier = 'orchestrator after 10 s', 'orchestrator: the clock'
        else:
            delete, verifier = 'sender after 10 s', 'sender: the clock'
        rows.append((label, trigger, f'{n.priority}/{BARK_LEVELS.get(n.priority, "active")}',
                     bark_group(n.text, n.tags,
                                node='jobs' if label.startswith('job ') else 'aws-east2',
                                priority=n.priority),
                     n.tags.split(',')[0],
                     bark_body(n.body, n.text), delete, verifier, lingering))
    return rows + EXTRA_TRUTH_ROWS


def render_truth_table():
    head = ('Notice', 'Trigger', 'Priority/level', 'Group', 'Icon', 'Bark body',
            'Delete', 'Verifier', 'Lingering')
    lines = ['| ' + ' | '.join(head) + ' |',
             '|' + '|'.join('---' for _ in head) + '|']
    for row in truth_table_rows():
        lines.append('| ' + ' | '.join(_truth_cell(c) for c in row) + ' |')
    return '\n'.join(lines)


def _old_form(argv):
    """--title T [--priority P] [--tags G] BODY: how run.sh and update.sh called this
    before the catalog. A node's old update.sh still does, once, right after it
    checks out this version; sending its text as is keeps that notice."""
    import argparse
    ap = argparse.ArgumentParser(prog='pisot_ntfy.py')
    ap.add_argument('--title', required=True)
    ap.add_argument('--priority', default='default')
    ap.add_argument('--tags', default='')
    ap.add_argument('body', nargs='?', default='')
    a = ap.parse_args(argv)
    send(a.title, a.body, a.priority, a.tags)
    return 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ['--title']:
        return _old_form(argv)
    if argv[:1] == ['--bark-delete'] and len(argv) >= 2:
        try:
            ttl = float(argv[2]) if len(argv) > 2 else 0
        except ValueError:
            ttl = 0
        bark_delete(argv[1], ttl)
        return 0
    if argv[:1] == ['--examples']:
        for label, n in EXAMPLES:
            print(f'--- {label}\n{render(n)}\n')
        return 0
    if argv[:1] == ['--truth-table']:
        print(render_truth_table())
        return 0
    if not argv or argv[0] not in KINDS:
        print(f'usage: pisot_ntfy.py KIND key=value ... | --examples\nkinds: {", ".join(KINDS)}',
              file=sys.stderr)
        return 2
    kw = dict(a.split('=', 1) for a in argv[1:] if '=' in a)
    if 'data' in kw:   # a node's data folder: fill in the spend estimate
        kw['spent'] = spent_so_far(kw.pop('data'))
    try:
        n = KINDS[argv[0]](**kw)
    except (TypeError, ValueError) as e:
        print(f'[ntfy] bad arguments for {argv[0]}: {e}', file=sys.stderr)
        return 2
    send_notice(n)
    return 0


if __name__ == '__main__':
    sys.exit(main())
