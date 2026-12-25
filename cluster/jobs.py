#!/usr/bin/env python3
"""The shared job list: what a job is, and where jobs are kept in S3.

A job says what to search and whether it counts toward the proof, or which program
to run (a program job, never proof work: cluster/node/program_job.py). Nodes with
PISOT_JOBS set take jobs from the list (cluster/node/job_loop.py); people add and
stop them with cluster/ops/job.py. See docs/JOBS.md.

Layout under PISOT_JOBS, e.g. s3://<bucket>/queue/jobs:
  spec/<job id>.json      the job and its state: on, stopped or done
  claims/<job id>.json    the one node that owns a job with "shared": false
  nodes/<node>.json       what each node was doing when it last wrote
A test job's cells are in <parent of PISOT_JOBS>/test-runs/<job id>, never in a
proof queue. A proof job names its proof queue itself.
"""
import json
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run_about  # noqa: E402
import s3_queue  # noqa: E402
from s3_queue import S3Transient, S3WorkQueue  # noqa: E402

STATES = ('on', 'stopped', 'done')
CAPS = ('none', 'claimed', 'certified', 'weaker', 'large')
ID_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,63}')
LABEL_RE = re.compile(r'[A-Za-z0-9._-]{1,24}')
COMMIT_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9._/-]{0,99}')
QUEUE_RE = re.compile(r's3://[A-Za-z0-9.-]+(/[A-Za-z0-9._-]+)+')
PATH_RE = re.compile(r'[A-Za-z0-9_][A-Za-z0-9._-]*(/[A-Za-z0-9_][A-Za-z0-9._-]*)*')
ENUM_Q_RE = re.compile(r'ENUM_Q_[A-Z0-9_]{1,40}')
CELL_RE = re.compile(r'([AB])([1-9][0-9]?)\.([01])\.([1-9][0-9]?)')
MAX_CELLS = 400
T_LIMIT = 20
PIP_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,60}==[A-Za-z0-9][A-Za-z0-9.+!_-]{0,30}')
MAX_ARGS = 64
DISK_MAX_GB = 100000
DISK_HEADROOM = 1.2     # a node should have this times the job's estimate free (docs/JOBS.md, "Disk size")

# Everything a job may contain, with the value used when it is left out.
DEFAULTS = {
    'v': 1, 'id': None, 'state': 'on', 'proof': False, 't_min': None, 't_max': None,
    'caps_mode': 'certified', 'sub_timeout': 120, 'priority': 0, 'nodes': [],
    'shared': True, 'queue': '', 'kind': '', 'by': '', 'searcher': '', 'verifier': '',
    'survivors': '', 'per_cell': 0,
    'cells': [],     # only these cells of t_min..t_max, as "B13.1.7"; empty for all of them
    'enum_q': {}, 'created_ts': 0, 'started_ts': 0, 'note': '',
    'about': {},     # what, learn, series: run_about.py
    # A program job: the program (a path in the commit) and its arguments, the commit
    # or branch it comes from, the folder to run it in and pinned packages.
    'program': [], 'code': '', 'workdir': '', 'pip': [],
    # Rough GB of disk the job adds on a node (its output, checkpoints and scratch files),
    # not counting the system and the code. 0 means nobody said.
    'disk_gb': 0,
}


class BadJob(ValueError):
    pass


def cell_key(text):
    """("B", 13, 1, 7) for "B13.1.7": case, t, delta, L. BadJob if it is not a cell."""
    m = CELL_RE.fullmatch(text) if isinstance(text, str) else None
    if not m or not 2 <= int(m.group(4)) <= 60:
        raise BadJob(f'{text!r} is not a cell: write CASE T.DELTA.L, like B13.1.7 '
                     '(case B, t=13, delta 1, L=7; L is 2 to 60)')
    return m.group(1), int(m.group(2)), int(m.group(3)), int(m.group(4))


def _int(job, name, lo, hi):
    v = job[name]
    if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
        raise BadJob(f'{name} must be a whole number from {lo} to {hi}, not {v!r}')


def check(raw):
    """The job with defaults filled in, or BadJob. Both the command that writes a
    job and the node that reads it call this, so a hand-edited or damaged object
    cannot start anything the command would have refused."""
    if not isinstance(raw, dict):
        raise BadJob('a job must be a JSON object')
    extra = sorted(set(raw) - set(DEFAULTS))
    if extra:
        raise BadJob(f'unknown field(s): {", ".join(extra)}')
    job = dict(DEFAULTS, **raw)
    if job['v'] != 1:
        raise BadJob(f'job format {job["v"]!r} is not known here')
    if not isinstance(job['id'], str) or not ID_RE.fullmatch(job['id']):
        raise BadJob(f'id {job["id"]!r}: use 1-64 letters, digits, . _ or -, '
                     'starting with a letter or digit')
    if job['state'] not in STATES:
        raise BadJob(f'state must be one of {", ".join(STATES)}')
    for name in ('proof', 'shared'):
        if not isinstance(job[name], bool):
            raise BadJob(f'{name} must be true or false')
    if job['program']:
        _check_program(job)
    else:
        for name in ('code', 'workdir', 'pip'):
            if job[name]:
                raise BadJob(f'{name} belongs to a program job: give the program too')
        _int(job, 't_min', 1, T_LIMIT)
        _int(job, 't_max', job['t_min'], T_LIMIT)
    _int(job, 'sub_timeout', 1, 86400)
    _int(job, 'priority', -100, 100)
    _int(job, 'per_cell', 0, 10 ** 6)
    _int(job, 'disk_gb', 0, DISK_MAX_GB)
    _int(job, 'created_ts', 0, 2 ** 40)
    _int(job, 'started_ts', 0, 2 ** 40)
    if job['caps_mode'] not in CAPS:
        raise BadJob(f'caps_mode must be one of {", ".join(CAPS)}')
    if not isinstance(job['nodes'], list) or \
            not all(isinstance(n, str) and ID_RE.fullmatch(n) for n in job['nodes']):
        raise BadJob('nodes must be a list of node names')
    for name, rx in (('kind', LABEL_RE), ('by', LABEL_RE),
                     ('searcher', COMMIT_RE), ('verifier', COMMIT_RE),
                     ('survivors', PATH_RE)):
        if not isinstance(job[name], str) or (job[name] and not rx.fullmatch(job[name])):
            raise BadJob(f'bad {name}: {job[name]!r}')
    if not isinstance(job['note'], str) or len(job['note']) > 200:
        raise BadJob('note must be text of at most 200 characters')
    if job['about']:
        bad = run_about.problems(job['about'])
        if bad:
            raise BadJob('about: ' + '; '.join(bad))
    if not isinstance(job['enum_q'], dict) or not all(
            ENUM_Q_RE.fullmatch(str(k)) and isinstance(v, str)
            and re.fullmatch(r'[A-Za-z0-9._-]{0,40}', v) for k, v in job['enum_q'].items()):
        raise BadJob('enum_q must map ENUM_Q_... names to short plain values')

    cells = job['cells']
    if not isinstance(cells, list) or len(cells) > MAX_CELLS:
        raise BadJob(f'cells must be a list of at most {MAX_CELLS} cells')
    keys = [cell_key(c) for c in cells]
    if len(set(keys)) != len(keys):
        raise BadJob('cells names a cell twice')
    outside = [c for c, k in zip(cells, keys) if not job['t_min'] <= k[1] <= job['t_max']]
    if outside:
        raise BadJob(f'cells outside t {job["t_min"]}-{job["t_max"]}: {", ".join(outside)}')
    if cells and job['caps_mode'] not in ('certified', 'claimed'):
        raise BadJob('a job with cells needs caps_mode certified or claimed: the other '
                     'modes ignore the list and would search every cell')
    if cells and job['survivors']:
        raise BadJob('a checker run takes its cells from the survivors file, not from cells')

    # What keeps test work out of the proof, whatever the rest of the job says.
    if job['proof']:
        if not isinstance(job['queue'], str) or not QUEUE_RE.fullmatch(job['queue']):
            raise BadJob('a proof job needs its proof queue: s3://<bucket>/queue/<name>')
        if 'test-runs' in job['queue'].split('/'):
            raise BadJob('a proof job cannot use a test queue: its done marks would '
                         'make the proof skip cells')
        for name, want in (('caps_mode', 'certified'), ('searcher', ''), ('verifier', ''),
                           ('enum_q', {}), ('survivors', ''), ('shared', True)):
            if job[name] != want:
                raise BadJob(f'a proof job cannot change {name}; use a test job')
    elif job['queue']:
        raise BadJob('a test job has its own queue; only a proof job names one')
    if job['survivors'] and job['shared']:
        raise BadJob('a checker run is done by one node: it needs "shared": false')
    return job


def _check_program(job):
    """A program job runs code from a commit of the repository, so only people who can
    push to it can make nodes run code. It is always a test, done by one node."""
    prog = job['program']
    if not isinstance(prog, list) or not 1 <= len(prog) <= MAX_ARGS or not all(
            isinstance(x, str) and 0 < len(x) <= 300 and not any(ord(c) < 32 or ord(c) == 127 for c in x)
            for x in prog):
        raise BadJob(f'program must be a list of 1 to {MAX_ARGS} short plain-text words: '
                     'the program, then its arguments')
    if not PATH_RE.fullmatch(prog[0]) or not prog[0].endswith(('.py', '.sh')):
        raise BadJob(f'program {prog[0]!r}: a .py or .sh file, as a path in the commit '
                     '(from the work folder, no leading / and no ..)')
    if not isinstance(job['code'], str) or not COMMIT_RE.fullmatch(job['code']):
        raise BadJob('a program job needs --code: the commit or branch its program comes from')
    if not isinstance(job['workdir'], str) or (job['workdir'] and not PATH_RE.fullmatch(job['workdir'])):
        raise BadJob(f'bad workdir: {job["workdir"]!r}')
    pip = job['pip']
    if not isinstance(pip, list) or len(pip) > 40 or not all(isinstance(p, str) and PIP_RE.fullmatch(p) for p in pip):
        raise BadJob('pip must list at most 40 packages, each pinned as name==version')
    if job['t_min'] is not None or job['t_max'] is not None:
        raise BadJob('a program job searches no lines: leave out --t')
    if job['proof']:
        raise BadJob('a program job is never proof work')
    if job['shared']:
        raise BadJob('a program job is done by one node: it needs "shared": false')
    for name, empty in (('cells', []), ('survivors', ''), ('searcher', ''), ('verifier', ''),
                        ('enum_q', {}), ('queue', '')):
        if job[name] != empty:
            raise BadJob(f'a program job cannot have {name}')


# Fields newer than some nodes' code. Left out of a job that does not use them, so a
# node that has not updated yet still reads every other job, and then updates.
NEWER_FIELDS = ('program', 'code', 'workdir', 'pip', 'disk_gb')


def stored(job):
    """The job as written to S3: newer fields only when they are used."""
    return {k: v for k, v in job.items() if not (k in NEWER_FIELDS and v == DEFAULTS[k])}


def disk_fit(job, nodes, now, fresh=900):
    """Which nodes that could take `job` have less free disk than its estimate needs.

    nodes is the store's node reports. Returns (short, unknown): short lists
    (node, free GB, needed GB); unknown the nodes that reported lately but did not say how big their
    disk is (they run older code). Both are empty when the job gives no estimate. It only informs:
    nothing is refused by it."""
    short, unknown = [], []
    if not job.get('disk_gb'):
        return short, unknown
    need = job['disk_gb'] * DISK_HEADROOM
    for name, r in sorted(nodes.items()):
        if now - r.get('ts', 0) >= fresh or (job['nodes'] and name not in job['nodes']):
            continue
        total, free = r.get('disk_total_gb'), r.get('disk_free_gb')
        if total is None or free is None:
            unknown.append(name)
        elif free < need:
            short.append((name, free, int(need + 0.999)))
    return short, unknown


def disk_growth(job_id, nodes):
    """The most the disk grew while this job ran, as the nodes' reports say: (GB, node) or None."""
    best = None
    for name, r in sorted(nodes.items()):
        gb = (r.get('disk_job_growth_gb') or {}).get(job_id)
        if isinstance(gb, (int, float)) and (best is None or gb > best[0]):
            best = (gb, name)
    return best


def test_queue(jobs_uri, job_id):
    return f'{jobs_uri.rstrip("/").rsplit("/", 1)[0]}/test-runs/{job_id}'


def program_output(jobs_uri, job_id):
    """Where a program job's output folder is copied."""
    return f'{test_queue(jobs_uri, job_id)}/out'


def queue_of(jobs_uri, job):
    """The queue holding the job's cells, or '' for a job one node does alone."""
    if job['proof']:
        return job['queue']
    return test_queue(jobs_uri, job['id']) if job['shared'] else ''


# node.env settings that a job replaces. Dropped first, so nothing left over from
# an earlier use of the node reaches the job.
REPLACED = ('PISOT_MODE', 'PISOT_RUN_MODE', 'PISOT_SPECULATIVE_RUN_ID', 'PISOT_T_MIN', 'PISOT_T_MAX',
            'PISOT_CAPS_MODE', 'PISOT_SUB_TIMEOUT', 'PISOT_SHARD', 'PISOT_HOLD', 'PISOT_JOBS',
            'PISOT_ONLY_CELLS')


def child_env(env, node, job_id):
    out = {k: v for k, v in env.items() if k not in REPLACED and not k.startswith('PISOT_TEST_')}
    # The node name is always set: without it run.sh would read node.env again and
    # undo everything below.
    out.update(PISOT_NODE_NAME=node, PISOT_JOBS='', PISOT_POST='off', PISOT_JOB_ID=job_id,
               PISOT_POWEROFF_WHEN_DONE='0', PISOT_POWEROFF_WHEN_IDLE='0')
    return out


def job_env(env, node, jobs_uri, job):
    """The environment in which run.sh does this job and then exits."""
    out = child_env(env, node, job['id'])
    for k in [k for k in out if k.startswith('ENUM_Q_')]:
        del out[k]              # every node must search a job the same way
    if job['program']:
        out.update(PISOT_MODE='speculative', PISOT_SPECULATIVE_RUN_ID=job['id'], PISOT_TEST_SHARED='0',
                   PISOT_TEST_QUEUE='', PISOT_TEST_KIND=job['kind'] or 'program', PISOT_TEST_BY=job['by'],
                   PISOT_TEST_PROGRAM=json.dumps(job['program']), PISOT_TEST_CODE=job['code'],
                   PISOT_TEST_WORKDIR=job['workdir'], PISOT_TEST_PIP=' '.join(job['pip']),
                   PISOT_TEST_UPLOAD=program_output(jobs_uri, job['id']),
                   PISOT_T_MIN='1', PISOT_T_MAX='0', PISOT_STARTUP_BENCH='0')
        if job['about']:
            out[run_about.ENV] = run_about.encode(job['about'])
        return out
    out.update(PISOT_T_MIN=str(job['t_min']), PISOT_T_MAX=str(job['t_max']),
               PISOT_CAPS_MODE=job['caps_mode'], PISOT_SUB_TIMEOUT=str(job['sub_timeout']),
               PISOT_STARTUP_BENCH='0',
               # Other jobs may be waiting: do not sit an hour on cells other nodes hold.
               PISOT_HELD_WAIT_SEC='60')
    if job['nodes']:            # for PISOT_CLAIM_ORDER (claim_order.py)
        out['PISOT_CLAIM_NODES'] = ','.join(job['nodes'])
    if job['proof']:
        out.update(PISOT_MODE='proof', PISOT_S3_QUEUE=job['queue'])
        if job['cells']:
            # A filter on what this node claims; the queue's other cells are not touched.
            # (A test job instead gives its worker a list that excludes them.)
            out['PISOT_ONLY_CELLS'] = ','.join(job['cells'])
        return out
    out.update(PISOT_MODE='speculative', PISOT_SPECULATIVE_RUN_ID=job['id'],
               PISOT_TEST_SHARED='1' if job['shared'] else '0',
               PISOT_TEST_QUEUE=queue_of(jobs_uri, job),
               PISOT_TEST_KIND=job['kind'], PISOT_TEST_BY=job['by'],
               PISOT_TEST_SEARCHER=job['searcher'], PISOT_TEST_VERIFIER=job['verifier'],
               PISOT_TEST_SURVIVORS=job['survivors'], PISOT_TEST_PER_CELL=str(job['per_cell']),
               PISOT_TEST_CELLS=','.join(job['cells']))
    if job['about']:
        out[run_about.ENV] = run_about.encode(job['about'])
    out.update(job['enum_q'])
    return out


def order(job):
    """Highest priority first, then oldest."""
    return (-job['priority'], job['created_ts'], job['id'])


class JobStore:
    """The job list in S3. Changes are conditional on what was read, so two
    writers cannot undo each other."""

    def __init__(self, uri, client=None):
        if not QUEUE_RE.fullmatch(uri.rstrip('/')):
            raise BadJob(f'PISOT_JOBS must look like s3://<bucket>/queue/jobs, not {uri!r}')
        self.uri = uri.rstrip('/')
        self.q = S3WorkQueue(self.uri, client=client)
        self._cache = {}     # job id -> (etag, job or BadJob)

    def _list(self, sub):
        """{name: etag}. Raises S3Transient when S3 cannot be read: an outage must
        never look like an empty list, which would stop every running job."""
        prefix, out, token = f'{self.q.prefix}/{sub}/', {}, None
        while True:
            try:
                if self.q.s3 is not None:
                    kw = {'ContinuationToken': token} if token else {}
                    r = self.q.s3.list_objects_v2(Bucket=self.q.bucket, Prefix=prefix, **kw)
                else:
                    cmd = [self.q.aws, 's3api', 'list-objects-v2', '--bucket', self.q.bucket,
                           '--prefix', prefix, '--output', 'json']
                    p = subprocess.run(cmd + (['--continuation-token', token] if token else []),
                                       capture_output=True, text=True, timeout=30, check=False)
                    if p.returncode != 0:
                        raise S3Transient((p.stderr or '').strip()[:200] or 'list failed')
                    r = json.loads(p.stdout) if p.stdout.strip() else {}
            except S3Transient:
                raise
            except Exception as e:
                raise S3Transient(f'list {sub}: {e!r}'[:200]) from e
            for o in r.get('Contents') or []:
                name = o['Key'][len(prefix):]
                if name.endswith('.json') and '/' not in name:
                    out[name[:-5]] = o.get('ETag')
            token = r.get('NextContinuationToken') if r.get('IsTruncated') else None
            if not token:
                return out

    def _key(self, sub, name):
        return f'{self.q.prefix}/{sub}/{name}.json'

    def _read(self, sub, name):
        return self.q._get_json_with_etag(self._key(sub, name))

    def _write(self, sub, name, obj, **cond):
        if sub == 'spec':
            obj = stored(obj)
        return self.q._put(self._key(sub, name), json.dumps(obj, indent=1).encode(), **cond)

    def jobs(self):
        """({id: job}, {id: why it was refused}). Reads only what changed. A job that
        cannot be read just now is reported as last seen."""
        good, bad = {}, {}
        for name, tag in self._list('spec').items():
            old = self._cache.get(name)
            if old is None or tag is None or old[0] != tag:
                raw, _ = self._read('spec', name)
                if raw is not None:
                    try:
                        job = check(raw)
                        if job['id'] != name:
                            raise BadJob(f'the file is named {name}, the job {job["id"]}')
                    except BadJob as e:
                        job = e
                    old = self._cache[name] = (tag, job)
            if old is None:
                bad[name] = 'could not be read'
            elif isinstance(old[1], BadJob):
                bad[name] = str(old[1])
            else:
                good[name] = old[1]
        return good, bad

    def get(self, job_id):
        raw, _ = self._read('spec', job_id)
        return None if raw is None else check(raw)

    def add(self, job):
        """Create the job. False if the id is taken (or S3 refused the write)."""
        return self._write('spec', job['id'], check(job), if_none_match=True)

    def change(self, job_id, edit, tries=5):
        """edit(job) -> changed job, or None for no change. Returns the job as it is
        afterwards; raises S3Transient if it cannot be read or written."""
        for _ in range(tries):
            raw, etag = self._read('spec', job_id)
            if raw is not None and etag:
                new = edit(check(raw))
                if new is None:
                    return check(raw)
                if self._write('spec', job_id, check(new), if_match=etag):
                    return check(new)
            time.sleep(0.2)
        raise S3Transient(f'job {job_id} could not be read or changed')

    def finish(self, job_id, started_ts):
        """Mark done, unless someone stopped or restarted the job meanwhile."""
        return self.change(job_id, lambda j: dict(j, state='done')
                           if j['state'] == 'on' and j['started_ts'] == started_ts else None)

    # A job with "shared": false keeps its progress on one node, so the first node to
    # take it keeps it, also when it is stopped and started again.
    def owner(self, job_id):
        raw, _ = self._read('claims', job_id)
        return raw.get('node') if isinstance(raw, dict) else None

    def claim(self, job_id, node):
        if self._write('claims', job_id, {'node': node, 'ts': int(time.time())}, if_none_match=True):
            return True
        return self.owner(job_id) == node

    def release(self, job_id):
        self.q._delete(self._key('claims', job_id))

    def report(self, node, info):
        return self._write('nodes', node, dict(info, node=node, ts=int(time.time())))

    def nodes(self):
        out = {}
        for name in self._list('nodes'):
            raw, _ = self._read('nodes', name)
            if isinstance(raw, dict):
                out[name] = raw
        return out


def queue_state(queue_uri, lease_ttl=1800, client=None, now=None):
    """(finished cells, is a claimed cell free to take?) for a job whose remaining
    cells were all held by other nodes. Freed cells have a lease that was released
    (ts 0) or has run out."""
    q = S3WorkQueue(queue_uri, lease_ttl=lease_ttl, client=client)
    now = time.time() if now is None else now
    done = q.list_done()
    for name in q._list_keys('claims'):
        if name in done:
            continue
        lease = q._get_json(q._k('claims', name))
        if lease and now - float(lease.get('ts', 0) or 0) > lease_ttl:
            return len(done), True
    return len(done), False


__all__ = ['BadJob', 'JobStore', 'S3Transient', 'cell_key', 'check', 'child_env', 'job_env', 'order',
           'program_output', 'queue_of', 'queue_state', 's3_queue', 'test_queue']
