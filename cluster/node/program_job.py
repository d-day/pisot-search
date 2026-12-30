#!/usr/bin/env python3
"""A program job: run a program from a commit of the repository, and upload what it writes.

run.sh starts this in place of the worker for a job with a "program" (docs/JOBS.md,
"Program jobs"). Everything else is the same as for any test job: the status feed, the
budget guard, the cost ledger, stopping, the grace period. The settings come from the
job, through the environment:

  PISOT_TEST_PROGRAM   JSON list: the program, a path in the commit, then its arguments
  PISOT_TEST_CODE      the commit or branch the program comes from
  PISOT_TEST_WORKDIR   folder in the commit to run it from ('' for the top)
  PISOT_TEST_PIP       pinned packages, "numpy==2.5.5 scipy==1.18.1", installed for this job
  PISOT_TEST_BUNDLE    s3://... of the job's private input, a tar.gz named <sha256>.tgz ('' for none)
  PISOT_TEST_BUNDLE_SHA  the SHA-256 the bytes must have
  PISOT_TEST_UPLOAD    s3://... where the output folder is copied ('' for nowhere)
  PISOT_TEST_ITEMS     a work-list job: the items file (JSON lines) in the work folder of the commit,
                       or "@generated" when a script of the commit makes the items (PISOT_TEST_ITEMS_GEN)
  PISOT_TEST_ITEMS_GEN JSON list: that script of the commit and its arguments; every node runs it
  PISOT_TEST_LEASE_S   a work-list job: seconds a node may hold an item without renewing it

In the arguments, {out} is the job's output folder, {workers} the number of cores to use,
{pylib} the folder the packages went to, {code} the top of the checked-out commit, {bundle}
the folder the private input was unpacked to, {run_dir} the job's run folder (parent of {out},
where run.json and stages.json live), {run_id} the job's run id and {data} the node's data folder.
A work-list job (docs/WORK_LIST_JOBS.md) also has {item}, a file holding the item's payload, and
{item_out}, a folder for that item's output: the program runs once per item, on every node that
takes the job, and cluster/node/work_list_runner.py does the claiming.
The program also finds them as PISOT_OUT, PISOT_WORKERS, PISOT_PYLIB, PISOT_CODE, PISOT_BUNDLE,
PISOT_RUN_DIR, PISOT_RUN_ID and PISOT_DATA.
PISOT_RESUME=1 says the output folder already holds files from an earlier start: a program
that is stopped and started again should skip the work it finds done there.

A work-list job is run by many nodes at once, so each node copies its output to its own folder
(`<upload>/<node>/`), names its log and program.json `<node>.program.log` and
`<node>.program.json`, and fetches nothing from the others; its commit is fixed in the job.
Otherwise the first start fixes the commit, and records it in S3 next to the output: a branch that
moves later does not change a job that has begun, on this node or on one that takes it
over (which first fetches the output so far). This script does the uploads. Cloud keys
are left out of the program's environment (a job can ask for the node's S3 key with
PISOT_TEST_PROGRAM_AWS_KEY=1), but that is not a wall: the program runs as
the node's own user, so it can reach whatever that user can. Only people who can push
to the repository can make a node run a program; a bundle widens that to anyone who can write
the job list and the test-runs folder in the bucket (docs/JOBS.md, "Bundles and Lean projects").

Exit status, read by run.sh and the job loop:
  0   the program finished (exit 0); the output is uploaded
  75  stopped on request: the program was told to stop, then the output was uploaded
      (a work-list job gives its held items back first)
  2   the job cannot run as given (no such program in the commit)
  78  the program ran to its end but did not pass: it exited 3 (a check failed) or 4 (the
      result is incomplete). The output is uploaded. Trying again would change nothing, so
      the job loop leaves the job alone at once; `job.py start <id> --retry` runs it again.
      A work-list job gives 78 when some items failed 3 times and were skipped (`--retry` does
      not reset their failures: see docs/WORK_LIST_JOBS.md).
  1   anything else: the program failed, or the code or packages could not be fetched.
      The job loop tries again and leaves the job alone after 3 failures in a row.
"""
import argparse
import glob
import gzip
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import threading
import time
import zlib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import run_about  # noqa: E402  (cluster/run_about.py: the plain-English description of a run)

COMMIT_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9._/-]{0,99}')
SHA_RE = re.compile(r'[0-9a-f]{40}')
PIP_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,60}==[A-Za-z0-9][A-Za-z0-9.+!_-]{0,30}')
# Never handed to the program: it gets the code and its folders, not the node's accounts.
SECRET_PREFIXES = ('AWS_', 'GOOGLE_', 'CLOUDSDK_', 'OCI_')
SECRET_NAMES = ('PISOT_PULSE_TOKEN', 'PISOT_NTFY_TOPIC', 'PISOT_BARK_KEY', 'PISOT_RELAY_TOKEN')
# The one key a job can ask for (PISOT_TEST_PROGRAM_AWS_KEY=1): the node's own S3 key, which an Oracle or
# Google node holds in node.env as these variables. An AWS node has none (its access is an instance role).
# Oracle, Google and notice secrets stay out in every case.
AWS_KEY_NAMES = ('AWS_ACCESS_KEY_ID', 'AWS_SECRET_ACCESS_KEY', 'AWS_DEFAULT_REGION')
EXIT_UNFINISHED = 78   # the program ran to its end but did not pass; the job loop does not retry it
# Exit statuses of a program that ran to its end without a pass, as the checkers of this
# repository use them (rust/certsearch/suite.py, claims.py). Running it again changes nothing.
UNFINISHED_RC = {3: 'a check failed', 4: 'the result is incomplete'}
MAX_UPLOAD_FILES = 100000
BUNDLE_RE = re.compile(r'[0-9a-f]{64}')
MAX_BUNDLE_BYTES = 500 * 1024 * 1024        # the tar.gz
MAX_UNPACKED_BYTES = 4 * 1024 ** 3          # what it holds
MAX_BUNDLE_FILES = 200000


class Refused(Exception):
    """The job cannot run as given; starting again would not help."""


class Failed(Exception):
    """This start failed; a later one may work."""


def log(msg):
    print(f'[program] {msg}', flush=True)


def git(src, *args, timeout=120):
    return subprocess.run(['git', '-C', src, *args], capture_output=True, text=True,
                          timeout=timeout, check=False)


def resolve(src, ref, pinned):
    """The full sha to run. A sha pinned by an earlier start wins over the ref."""
    want = pinned or ref
    if not COMMIT_RE.fullmatch(want) or want.startswith('-'):
        raise Refused(f'bad commit name {want!r}')
    if SHA_RE.fullmatch(want):
        p = git(src, 'rev-parse', '-q', '--verify', f'{want}^{{commit}}')
        if p.returncode == 0:
            return p.stdout.strip()
    # A branch can have moved since this checkout was made, so a name is always fetched.
    p = git(src, 'fetch', '--quiet', '--depth=1', 'origin', want, timeout=180)
    if p.returncode != 0:
        raise Failed(f'could not fetch {want}: {p.stderr.strip()[:300]}')
    p = git(src, 'rev-parse', 'FETCH_HEAD')
    if p.returncode != 0 or not SHA_RE.fullmatch(p.stdout.strip()):
        raise Failed(f'could not read the fetched commit for {want}')
    return p.stdout.strip()


def check_out(src, sha, dest):
    """The commit's files in dest, once per sha."""
    mark = os.path.join(dest, '.pisot_sha')
    try:
        with open(mark) as f:
            if f.read().strip() == sha:
                return
    except OSError:
        pass
    shutil.rmtree(dest, ignore_errors=True)
    os.makedirs(dest)
    arch = subprocess.Popen(['git', '-C', src, 'archive', sha], stdout=subprocess.PIPE)
    tar = subprocess.run(['tar', '-x', '-C', dest], stdin=arch.stdout, capture_output=True, check=False)
    arch.stdout.close()
    if arch.wait() != 0 or tar.returncode != 0:
        raise Failed(f'could not check out {sha}: {tar.stderr.decode(errors="replace")[:300]}')
    with open(mark, 'w') as f:
        f.write(sha + '\n')


def install(pip, dest, python=sys.executable):
    """Pinned packages into dest, once per list. --no-deps: the job names every package."""
    want = ' '.join(sorted(pip))
    mark = os.path.join(dest, '.pisot_pip')
    try:
        with open(mark) as f:
            if f.read().strip() == want:
                return
    except OSError:
        pass
    bad = [p for p in pip if not PIP_RE.fullmatch(p)]
    if bad:
        raise Refused(f'packages must be pinned as name==version: {", ".join(bad)}')
    shutil.rmtree(dest, ignore_errors=True)
    os.makedirs(dest)
    p = subprocess.run([python, '-m', 'pip', 'install', '--quiet', '--disable-pip-version-check',
                        '--no-deps', '--only-binary=:all:', '--break-system-packages', '--target', dest,
                        *pip], capture_output=True, text=True, timeout=1200, check=False)
    if p.returncode != 0:
        raise Failed(f'pip could not install {want}: {(p.stderr or p.stdout).strip()[-400:]}')
    with open(mark, 'w') as f:
        f.write(want + '\n')


GENERATED = '@generated'        # PISOT_TEST_ITEMS when a script makes the items (cluster/jobs.py)
GENERATE_TIMEOUT_S = 600
GENERATE_MAX_BYTES = 16 * 1024 * 1024


def scan_bundle(t):
    """The members of an open tar.gz that may be unpacked, or Refused. Only plain files (not the old
    sparse kind, whose declared size can be false) and folders, with paths inside the target folder,
    within the limits. It stops at the first member over a limit, so a hostile archive is not read to
    the end first. Also used by `job.py start`, so a bad bundle is refused before the job exists."""
    members, total = [], 0
    for m in t:
        parts = m.name.split('/')
        if os.path.isabs(m.name) or '..' in parts:
            raise Refused(f'the bundle holds {m.name!r}, a path outside its folder')
        if m.type not in (tarfile.REGTYPE, tarfile.AREGTYPE, tarfile.DIRTYPE) or m.issparse():
            raise Refused(f'the bundle holds {m.name!r}: only plain files and folders are allowed')
        total += max(m.size, 0)
        m.mode &= 0o777         # no set-id bits
        members.append(m)
        if len(members) > MAX_BUNDLE_FILES or total > MAX_UNPACKED_BYTES:
            raise Refused(f'the bundle is too big to unpack (limits: {MAX_BUNDLE_FILES} files, '
                          f'{MAX_UNPACKED_BYTES // 1024 ** 3} GB)')
    return members


def unpack(tgz, dest):
    """The files of a tar.gz in dest. A damaged or unsafe archive is Refused (starting again would change
    nothing); a fault of this machine, such as a full disk, is Failed, so the job loop tries again."""
    try:
        with tarfile.open(tgz, 'r:gz') as t:
            members = scan_bundle(t)
            kw = {'filter': 'data'} if hasattr(tarfile, 'data_filter') else {}
            t.extractall(dest, members=members, **kw)
    except Refused:
        raise
    except (tarfile.TarError, EOFError, zlib.error, gzip.BadGzipFile) as e:     # BadGzipFile is an OSError too
        raise Refused(f'the bundle is not a readable tar.gz: {e}')
    except OSError as e:
        raise Failed(f'could not unpack the bundle on this machine: {e}')


def fetch_bundle(aws, uri, sha, run_dir):
    """The job's private input, unpacked to run_dir/bundle once per hash. Fetched with the node's own
    access, which the program never gets. A hash that does not match is refused: the bytes are not the
    ones the job named. A fetch that fails is tried again later. Returns the folder."""
    dest = os.path.join(run_dir, 'bundle')
    mark = os.path.join(dest, '.pisot_bundle')
    try:
        with open(mark) as f:
            if f.read().strip() == sha:
                return dest
    except OSError:
        pass
    if not BUNDLE_RE.fullmatch(sha) or not uri.endswith(f'/in/{sha}.tgz'):
        raise Refused('the bundle address does not match its hash')
    tgz = os.path.join(run_dir, 'bundle.tgz')
    for old in glob.glob(tgz + '*'):        # the half of a download that was killed
        try:
            os.remove(old)
        except OSError:
            pass
    ok, err = aws_run(aws, 's3', 'cp', uri, tgz, '--only-show-errors', '--no-progress', timeout=1800)
    if not ok:
        raise Failed(f'could not fetch the bundle: {err}')
    try:
        if os.path.getsize(tgz) > MAX_BUNDLE_BYTES:
            raise Refused(f'the bundle is more than {MAX_BUNDLE_BYTES // 1024 ** 2} MB')
        h = hashlib.sha256()
        with open(tgz, 'rb') as f:
            for chunk in iter(lambda: f.read(1 << 20), b''):
                h.update(chunk)
        if h.hexdigest() != sha:
            raise Refused('the bundle does not match its SHA-256: it was changed or not fully uploaded')
        shutil.rmtree(dest, ignore_errors=True)
        os.makedirs(dest)
        unpack(tgz, dest)
        with open(mark, 'w') as f:
            f.write(sha + '\n')
    finally:
        for old in glob.glob(tgz + '*'):
            try:
                os.remove(old)
            except OSError:
                pass
    return dest


def inside(root, path):
    root, path = os.path.realpath(root), os.path.realpath(path)
    return path == root or path.startswith(root + os.sep)


def aws_run(aws, *args, timeout=300):
    """(ok, error text) for one aws call. Never raises: a slow or missing aws is a failed copy."""
    try:
        p = subprocess.run([aws, *args], capture_output=True, text=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        return False, f'aws {args[1]} took more than {timeout} s'
    except OSError as e:
        return False, f'cannot run aws: {e}'
    return p.returncode == 0, (p.stderr or p.stdout).strip()[-300:]


def aws_code(aws, *args, timeout=300):
    """(exit status, error text) for one aws call; the status is None if aws could not run or took too long."""
    try:
        p = subprocess.run([aws, *args], capture_output=True, text=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        return None, f'aws {args[1]} took more than {timeout} s'
    except OSError as e:
        return None, f'cannot run aws: {e}'
    return p.returncode, (p.stderr or p.stdout).strip()[-300:]


class Uploader:
    """Copies the output folder to S3 with `aws s3 sync`, in the background while the
    program runs, so a long copy of the output does not hold up a stop request (the log
    is copied in the foreground, at most 2 minutes)."""

    def __init__(self, aws, out, uri, err_path, node=''):
        self.aws, self.out, self.uri, self.err_path = aws, out, uri.rstrip('/'), err_path
        self.top = self.uri.rsplit('/', 1)[0]
        # A work-list job is run by many nodes: each copies to its own folder, and its log and
        # program.json carry its name, so one node's older files never replace another's.
        self.node = node
        self.dest = f'{self.uri}/{node}' if node and self.uri else self.uri
        self.proc = None
        self.warned = False
        self._lock = threading.Lock()

    def _too_many(self):
        n = sum(len(files) for _, _, files in os.walk(self.out))
        if n > MAX_UPLOAD_FILES:
            if not self.warned:
                log(f'{n} output files, more than {MAX_UPLOAD_FILES}: the output folder is no longer '
                    'copied; it stays on the node')
                self.warned = True
            return True
        return False

    def _sync_cmd(self):
        return [self.aws, 's3', 'sync', self.out, self.dest, '--only-show-errors', '--no-progress']

    def kick(self):
        """Start a copy unless one is still running."""
        with self._lock:
            if not self.uri or (self.proc is not None and self.proc.poll() is None):
                return
            if self._too_many():
                return
            try:
                with open(self.err_path, 'a') as err:
                    self.proc = subprocess.Popen(self._sync_cmd(), stdout=subprocess.DEVNULL, stderr=err,
                                                 stdin=subprocess.DEVNULL)
            except OSError as e:
                log(f'cannot run aws: {e}')
                self.proc = None

    def put(self, path):
        """One file next to the output folder (the log, program.json). True if copied."""
        if not self.uri or not os.path.exists(path):
            return True
        name = os.path.basename(path)
        ok, err = aws_run(self.aws, 's3', 'cp', path, f'{self.top}/{self.node + "." if self.node else ""}{name}',
                          '--only-show-errors', timeout=120)
        if not ok:
            log(f'could not copy {name}: {err}')
        return ok

    def _stop_sync_unlocked(self):
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        self.proc = None

    def stop_sync(self):
        """End the background copy, if one runs.  An older copy of a file must not land after a newer one."""
        with self._lock:
            self._stop_sync_unlocked()

    def put_dir(self, path, name, timeout=120):
        """One folder of the output (an item's) to its place under this node's folder in S3, at once.
        True if copied, False if not (try again), 'skipped' if aws copied what it could but left files out
        (a broken link, a pipe, an unreadable file: it exits with status 2).  The background copy is ended first,
        and `cp` is used, not `sync`: sync skips a file of the same size that S3 holds a newer copy of, which
        is what an older background copy leaves behind."""
        if not self.uri:
            return True
        with self._lock:
            self._stop_sync_unlocked()
            rc, err = aws_code(self.aws, 's3', 'cp', '--recursive', path, f'{self.dest}/{name}', '--only-show-errors',
                               '--no-progress', timeout=timeout)
        if rc == 0:
            return True
        log(f'could not copy {name}: {err}')
        return 'skipped' if rc == 2 else False

    def finish(self, extra=(), timeout=3600):
        """Wait for a running copy, then copy everything once more. Returns the number of
        copies that failed."""
        if not self.uri:
            return 0
        if self.proc is not None and self.proc.poll() is None:
            try:
                self.proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        self.proc = None
        failed = 0
        if not self._too_many():
            ok, err = aws_run(*self._sync_cmd(), timeout=timeout)
            if not ok:
                log(f'could not copy the output folder: {err}')
                failed += 1
        failed += sum(not self.put(p) for p in extra)
        return failed

    def read_earlier(self, info_path):
        """The program.json in S3 from the last start on any node, {} if there is none.
        Raises Failed if S3 cannot be read, since a guess could run another commit, or
        older output, into the same place."""
        if not self.uri:
            return {}
        ok, err = aws_run(self.aws, 's3', 'cp', f'{self.top}/program.json', info_path + '.s3',
                          '--only-show-errors', timeout=120)
        if not ok:
            if re.search(r'\b404\b|Not Found|does not exist|NoSuchKey', err):
                return {}
            raise Failed(f'cannot read the earlier program.json: {err}')
        try:
            with open(info_path + '.s3') as f:
                info = json.load(f)
        except (OSError, ValueError) as e:
            raise Failed(f'the earlier program.json cannot be read: {e}')
        finally:
            try:
                os.remove(info_path + '.s3')
            except OSError:
                pass
        return info if isinstance(info, dict) else {}

    def fetch_output(self):
        """The output in S3 into the output folder: files that are new or newer there."""
        ok, err = aws_run(self.aws, 's3', 'sync', self.uri, self.out, '--only-show-errors', '--no-progress',
                          timeout=3600)
        if not ok:
            raise Failed(f'cannot fetch the earlier output: {err}')


def program_env(env, values):
    keep_aws = env.get('PISOT_TEST_PROGRAM_AWS_KEY') == '1'
    out = {k: v for k, v in env.items()
           if (not k.startswith(SECRET_PREFIXES) or (keep_aws and k in AWS_KEY_NAMES))
           and k not in SECRET_NAMES}
    out.update(values)
    if values.get('PISOT_PYLIB'):
        out['PYTHONPATH'] = values['PISOT_PYLIB'] + (os.pathsep + env['PYTHONPATH'] if env.get('PYTHONPATH') else '')
    return out


class Run:
    def __init__(self, a, env):
        self.a, self.env = a, env
        self.stop = None
        self.child = None
        self.children = set()
        self._children_lock = threading.Lock()

    def on_signal(self, signum, frame=None):
        if self.stop is None:
            self.stop = signum
            log(f'asked to stop ({signal.Signals(signum).name})')

    def list_settings(self):
        """(items file, lease seconds, item concurrency) of a work-list job, ('', 0, 1) otherwise."""
        items = self.env.get('PISOT_TEST_ITEMS', '')
        try:
            lease = int(self.env.get('PISOT_TEST_LEASE_S') or 900)
        except ValueError:
            raise Refused('PISOT_TEST_LEASE_S is not a number')
        try:
            conc = int(self.env.get('PISOT_TEST_ITEM_CONCURRENCY') or 1)
        except ValueError:
            raise Refused('PISOT_TEST_ITEM_CONCURRENCY is not a number')
        if not 1 <= conc <= 64:
            raise Refused(f'PISOT_TEST_ITEM_CONCURRENCY must be 1 to 64, not {conc}')
        return items, lease, conc

    def split_settings(self):
        """(split depth, large results in S3) of a work-list job: (0, False) unless the job asks."""
        try:
            depth = int(self.env.get('PISOT_TEST_ITEM_SPLIT_DEPTH') or 0)
        except ValueError:
            raise Refused('PISOT_TEST_ITEM_SPLIT_DEPTH is not a number')
        if not 0 <= depth <= 4:
            raise Refused(f'PISOT_TEST_ITEM_SPLIT_DEPTH must be 0 to 4, not {depth}')
        big = self.env.get('PISOT_TEST_LIST_RESULTS', '')
        if big not in ('', 's3'):
            raise Refused(f'PISOT_TEST_LIST_RESULTS must be empty or s3, not {big!r}')
        return depth, big == 's3'

    def settings(self):
        e = self.env
        try:
            program = json.loads(e.get('PISOT_TEST_PROGRAM') or '[]')
        except ValueError:
            raise Refused('PISOT_TEST_PROGRAM is not JSON')
        if not (isinstance(program, list) and program and all(isinstance(x, str) for x in program)):
            raise Refused('PISOT_TEST_PROGRAM must be a list: the program, then its arguments')
        if not program[0].endswith(('.py', '.sh')):
            raise Refused('the program must be a .py or .sh file in the commit')
        return program, e.get('PISOT_TEST_CODE', ''), e.get('PISOT_TEST_WORKDIR', ''), \
            (e.get('PISOT_TEST_PIP') or '').split(), e.get('PISOT_TEST_UPLOAD', '')

    def main(self):
        for s in (signal.SIGTERM, signal.SIGINT, signal.SIGUSR1):
            signal.signal(s, self.on_signal)
        a = self.a
        run_dir = os.path.abspath(a.run_dir)
        # Nothing starts, and nothing is made on disk, without the plain-English description the
        # dashboard shows (the search runners ask the same: cluster/run_about.py, refusal).
        why = run_about.refusal(os.path.join(run_dir, 'run.json'),
                                self.env.get('PISOT_TEST_RUN_ID') or os.path.basename(run_dir), self.env)
        if why:
            log(f'refused: {why}')
            return 2
        code, out, pylib = (os.path.join(run_dir, n) for n in ('code', 'out', 'pylib'))
        os.makedirs(out, exist_ok=True)
        info_path = os.path.join(run_dir, 'program.json')
        try:
            with open(info_path) as f:
                info = json.load(f)
        except (OSError, ValueError):
            info = {}
        try:
            program, ref, workdir, pip, upload = self.settings()
            items_rel, lease_s, concurrency = self.list_settings()
            me = self.env.get('PISOT_NODE_NAME', '')
            up = Uploader(a.aws, out, upload, os.path.join(run_dir, 'upload.err'),
                          node=re.sub(r'[^A-Za-z0-9._-]', '-', me or 'node') if items_rel else '')
            # S3 says where the job was last run. If that was another node, or a later
            # start than this node knows of, its commit is kept and its output fetched
            # first, so this node never uploads older files over newer ones.
            # A work-list job has no such hand-over: it is run by every node at once, from a commit
            # id fixed in the job, and each node keeps its own folder in S3.
            earlier = {} if items_rel else up.read_earlier(info_path)
            if earlier.get('sha') and (not info.get('sha') or earlier.get('node') != me
                                       or earlier.get('starts', 0) > info.get('starts', 0)):
                if info.get('sha') and info['sha'] != earlier['sha']:
                    raise Failed(f'this node ran commit {info["sha"][:12]}, S3 says {earlier["sha"][:12]}')
                up.fetch_output()
                info = earlier
                log(f'last run on {earlier.get("node") or "another node"}: '
                    f'commit {earlier["sha"][:12]}, its output fetched')
            sha = resolve(a.src, ref, info.get('sha'))
            if info.get('sha') and info['sha'] != sha:
                raise Failed('the pinned commit could not be fetched')
            info.update(ref=ref, sha=sha, program=program, workdir=workdir, pip=pip,
                        node=self.env.get('PISOT_NODE_NAME', ''))
            check_out(a.src, sha, code)
            cwd = os.path.join(code, workdir)
            exe = os.path.join(cwd, program[0])
            if not (os.path.isdir(cwd) and inside(code, cwd)):
                raise Refused(f'commit {sha[:12]} has no folder {workdir!r}')
            if not (os.path.isfile(exe) and inside(code, exe)):
                raise Refused(f'commit {sha[:12]} has no {os.path.join(workdir, program[0])}')
            bundle = ''
            if self.env.get('PISOT_TEST_BUNDLE_SHA'):
                bundle = fetch_bundle(a.aws, self.env.get('PISOT_TEST_BUNDLE', ''),
                                      self.env['PISOT_TEST_BUNDLE_SHA'], run_dir)
            elif any('{bundle}' in x for x in program):
                raise Refused('the program uses {bundle}, but the job has no bundle')
            info.update(bundle=self.env.get('PISOT_TEST_BUNDLE_SHA', ''))
            if pip:
                install(pip, pylib)
        except Refused as e:
            log(f'refused: {e}')
            return 2
        except (Failed, subprocess.TimeoutExpired, OSError) as e:
            log(f'could not prepare: {e}')
            return 1
        if self.stop is not None:
            return 75

        resume = any(files for _, _, files in os.walk(out))
        item_workers = max(1, int(a.workers) // concurrency) if items_rel else a.workers
        run_id = (self.env.get('PISOT_SPECULATIVE_RUN_ID') or self.env.get('PISOT_TEST_RUN_ID')
                  or os.path.basename(run_dir))
        data_dir = self.env.get('PISOT_DATA') or os.path.dirname(os.path.dirname(run_dir))
        values = {'PISOT_OUT': out, 'PISOT_WORKERS': str(item_workers), 'PISOT_CODE': code,
                  'PISOT_PYLIB': pylib if pip else '', 'PISOT_BUNDLE': bundle, 'PISOT_RESUME': '1' if resume else '0',
                  'PISOT_JOB_ID': self.env.get('PISOT_JOB_ID', ''),
                  'PISOT_RUN_DIR': run_dir, 'PISOT_RUN_ID': run_id, 'PISOT_DATA': data_dir}
        subst = {'{out}': out, '{workers}': str(item_workers), '{pylib}': pylib, '{code}': code,
                 '{bundle}': bundle, '{run_dir}': run_dir, '{run_id}': run_id, '{data}': data_dir}

        def fill(arg):
            for k, v in subst.items():
                arg = arg.replace(k, v)
            return arg
        argv = ([sys.executable] if program[0].endswith('.py') else ['bash']) + [exe] + [fill(x) for x in program[1:]]
        info.setdefault('first_start', int(time.time()))
        info['starts'] = info.get('starts', 0) + 1
        self.save(info_path, info)
        # The commit is fixed in S3 before the program starts, so a node that takes the
        # job over later runs the same commit, even if the branch has moved.
        if not up.put(info_path):
            log('could not record the commit in S3; not starting')
            return 1
        self.write_run_file(run_dir, sha, program, shared=bool(items_rel))
        logf = os.path.join(run_dir, 'program.log')
        if items_rel:
            return self.run_list(up, info, info_path, logf, run_dir, out, cwd, code, items_rel, lease_s,
                                 argv, values, subst, sha, concurrency=concurrency)
        log(f'running {" ".join(program)} from {ref} ({sha[:12]})'
            + (f' in {workdir}' if workdir else '') + (', resuming' if resume else ''))
        with open(logf, 'a') as lf:
            lf.write(f'--- start {info["starts"]} at {time.strftime("%Y-%m-%d %H:%M:%S")} UTC, {sha}\n')
            lf.flush()
            self.child = subprocess.Popen(argv, cwd=cwd, env=program_env(self.env, values), stdout=lf,
                                          stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                          start_new_session=True)
        rc = None
        try:
            last_sync = time.monotonic()
            while rc is None:
                if self.stop is not None:
                    rc = self.halt()
                    break
                rc = self.child.poll()
                if rc is None:
                    if time.monotonic() - last_sync >= a.sync_sec:
                        up.kick()
                        up.put(logf)
                        last_sync = time.monotonic()
                    time.sleep(a.tick)
        finally:
            # Whatever happened here, nothing the program started is left running: a
            # second copy started by the job loop would write into the same folder.
            self.clear_group()
        info.update(last_end=int(time.time()), last_rc=rc)
        self.save(info_path, info)
        failed = up.finish([logf, info_path])
        if failed:
            log(f'{failed} file(s) could not be uploaded; they are in {run_dir} on this node')
        if self.stop is not None:
            log('stopped; the output so far is kept and uploaded')
            return 75
        if rc == 0:
            log('the program finished')
            return 0
        if rc in UNFINISHED_RC:
            log(f'the program ended with status {rc} ({UNFINISHED_RC[rc]}); the output is kept and uploaded, '
                f'and the job is not tried again by itself')
            return EXIT_UNFINISHED
        log(f'the program failed with status {rc}; the end of {logf}:')
        try:
            with open(logf, errors='replace') as f:
                for line in f.readlines()[-15:]:
                    log('  ' + line.rstrip())
        except OSError:
            pass
        return 1

    def run_list(self, up, info, info_path, logf, run_dir, out, cwd, code, items_rel, lease_s,
                 argv, values, subst, sha, concurrency=1):
        """A work-list job: write the list (the same every time, so every node may), then claim
        and run items until the list is settled, or until asked to stop.  Same exit statuses as
        a single program: 0 every item has a result, 78 some were skipped after repeated failures,
        75 stopped, 1 failed."""
        # Only a work-list job loads this (and, with it, the table client): an ordinary program job does not.
        import work_list_runner as WLR
        wl = WLR.wl
        job_id = self.env.get('PISOT_JOB_ID', '')
        node = self.env.get('PISOT_NODE_NAME', '') or 'node'
        path = os.path.join(cwd, items_rel)
        try:
            if items_rel == GENERATED:
                path = self.generate_items(WLR, cwd, code, run_dir, sha)
            elif not (os.path.isfile(path) and inside(code, path)):
                raise WLR.Refused(f'commit {sha[:12]} has no items file {os.path.join(info.get("workdir", ""), items_rel)}')
            items = WLR.parse_items(path)
            splits, big_results = self.split_settings()
            if big_results and not up.uri:
                raise WLR.Refused('large results go to S3, but this job copies its output nowhere (no upload location)')
            work = WLR.make_list(job_id, node, lease_s, self.env, splits=splits,
                                 results_uri=f'{up.top}/list_results' if big_results else '')
            # add_items repeats safely: an identical list is not written twice, a different one is refused
            self.retry_short(lambda: work.add_items(items), 'writing the list', WLR.S3Transient, wl.retryable,
                             show=lambda e: WLR.clean(repr(e)))
        except (WLR.Refused, Refused) as e:
            log(f'refused: {e}')
            return 2
        except (wl.ItemConflict, wl.ListComplete, wl.PayloadTooLarge) as e:
            log(f'refused: this list differs from the one already in the table, or an item is too big: {e}')
            return 2
        except (WLR.Failed, WLR.S3Transient, wl.ClockSkew, ImportError, OSError, ValueError) as e:
            if self.stop is not None:
                log('stopped while the list was being written')
                return 75
            log(f'could not set up the list: {WLR.clean(repr(e))}'[:300])
            return 1
        last_sync = [time.monotonic()]
        kick_lock = threading.Lock()
        log_lock = threading.Lock()
        per_item_workers = max(1, int(self.a.workers) // concurrency)

        def kick():
            with kick_lock:
                if time.monotonic() - last_sync[0] >= self.a.sync_sec:
                    up.kick()
                    up.put(logf)
                    last_sync[0] = time.monotonic()

        def spawn(item_file, item_out, item_id, attempt):
            sub = dict(subst, **{'{item}': item_file, '{item_out}': item_out})

            def fill(arg):
                for k, v in sub.items():
                    arg = arg.replace(k, v)
                return arg
            args = argv[:2] + [fill(x) for x in argv[2:]]
            env = dict(values, PISOT_ITEM_ID=item_id, PISOT_ITEM_ATTEMPT=str(attempt), PISOT_ITEM_OUT=item_out)
            if splits:          # how many more times this item may be split: 0 means it must finish whole
                env['PISOT_ITEM_SPLIT_LEFT'] = str(runner.split_left(item_id))
            with log_lock, open(logf, 'a') as lf:
                lf.write(f'--- item {item_id} attempt {attempt} at {time.strftime("%Y-%m-%d %H:%M:%S")} UTC\n')
                lf.flush()
                child = subprocess.Popen(args, cwd=cwd, env=program_env(self.env, env), stdout=lf,
                                         stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                         start_new_session=True)
            with self._children_lock:
                self.children.add(child)
            return child

        def kill(child):
            try:
                self.halt(child)
                self.clear_group(child)
            finally:
                with self._children_lock:
                    self.children.discard(child)

        runner = WLR.ListRunner(work, out, run_dir, spawn, kill, lambda: self.stop is not None, log=log,
                                program={'sha': sha, 'program': info.get('program')}, kick=kick,
                                save=up.put_dir, concurrency=concurrency)
        how = ('one at a time' if concurrency == 1
               else f'{concurrency} at a time ({per_item_workers} workers/item)')
        log(f'work list {job_id}: {len(items)} items, {how}, lease {lease_s} s')
        try:
            status = runner.run()
        finally:
            self.clear_group()
        summary = {'list': job_id, 'status': status, 'items': len(items), 'done_here': runner.done_here,
                   'failed_here': runner.failed_here, 'skipped': runner.skipped, 'fatal': runner.fatal}
        if concurrency > 1:
            summary['item_concurrency'] = concurrency
        if splits:
            summary['split_depth'] = splits
            summary['split_here'] = runner.split_here
        if big_results:
            summary['large_results'] = 's3'
        try:
            counts = work.counts()
            summary['counts'] = counts
        except Exception:                                   # noqa: BLE001  (best effort: a report only)
            pass
        self.save(os.path.join(out, 'work_list_summary.json'), summary)
        if status in ('done', 'incomplete'):
            try:
                every = sorted(work.items())          # the listed items and, after splits, their children
            except Exception as e:                    # noqa: BLE001  (best effort: a report only)
                every = sorted(items)
                log(f'winning_results.jsonl lists only the listed items, not any children: {e!r}'[:200])
            self.write_winning_results(work, every, os.path.join(out, 'winning_results.jsonl'))
        info.update(last_end=int(time.time()), last_rc=status)
        self.save(info_path, info)
        failed = up.finish([logf, info_path])
        if failed:
            log(f'{failed} file(s) could not be uploaded; they are in {run_dir} on this node')
        if status == 'stopped':
            log('stopped; held items were given back, the output so far is uploaded')
            return 75
        if status == 'failed':
            log(f'the work list stopped on this node: {runner.fatal}')
            return 1
        if status == 'incomplete':
            log(f'INCOMPLETE: {len(runner.skipped)} item(s) failed {WLR.FAIL_CAP} times and were skipped: '
                + ', '.join(runner.skipped[:20]))
            return EXIT_UNFINISHED
        log('every item has a result')
        return 0

    def retry_short(self, fn, what, error, retryable, minutes=5.0, show=repr):
        """fn(), asked again for a few minutes when the table does not answer."""
        t0 = time.monotonic()
        while True:
            try:
                return fn()
            except error as e:
                if not retryable(e) or time.monotonic() - t0 > minutes * 60 or self.stop is not None:
                    raise
                log(f'{what}: the table did not answer ({show(e)}); asking again')
                time.sleep(5)

    def halt(self, child=None):
        """Tell the program to stop, wait for it, then make sure it is gone."""
        target = self.child if child is None else child
        if target is None:
            return 0
        patient = self.stop == signal.SIGUSR1
        wait = float(self.env.get('PISOT_PATIENT_DRAIN_SECONDS' if patient else 'PISOT_DRAIN_SECONDS')
                     or (180 if patient else 30))
        try:
            os.killpg(target.pid, signal.SIGTERM)
        except OSError:
            pass
        try:
            return target.wait(timeout=wait)
        except subprocess.TimeoutExpired:
            log(f'the program did not stop within {wait:.0f} s; killing it')
            try:
                os.killpg(target.pid, signal.SIGKILL)
            except OSError:
                pass
            return target.wait()

    def clear_group(self, child=None):
        """End anything left in the program's process group (children of a program that
        exited, or the program itself if this script failed), then reap the program."""
        if child is not None:
            targets = [child]
        else:
            with self._children_lock:
                targets = list(self.children)
            if self.child is not None and self.child not in targets:
                targets.append(self.child)
        for target in targets:
            for sig, pause in ((signal.SIGTERM, 2.0), (signal.SIGKILL, 0)):
                try:
                    os.killpg(target.pid, sig)
                except OSError:
                    break                   # the group is empty
                time.sleep(pause)
            if target.poll() is None:
                try:
                    target.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    pass

    def generate_items(self, WLR, cwd, code, run_dir, sha):
        """The items file of a job whose list a script of the commit makes (PISOT_TEST_ITEMS_GEN: the script,
        then its arguments).  Every node runs the same script on the same commit, so every node writes the same
        list; add_items refuses a node whose list differs.  Returns the path of the file it wrote."""
        try:
            gen = json.loads(self.env.get('PISOT_TEST_ITEMS_GEN') or '[]')
        except ValueError:
            raise WLR.Refused('PISOT_TEST_ITEMS_GEN is not JSON')
        if not (isinstance(gen, list) and gen and all(isinstance(x, str) for x in gen) and gen[0].endswith('.py')):
            raise WLR.Refused('PISOT_TEST_ITEMS_GEN must be a list: a .py script of the commit, then its arguments')
        script = os.path.join(cwd, gen[0])
        if not (os.path.isfile(script) and inside(code, script)):
            raise WLR.Refused(f'commit {sha[:12]} has no script {gen[0]} to make the items')
        try:
            p = subprocess.run([sys.executable, script, *gen[1:]], cwd=cwd, stdin=subprocess.DEVNULL,
                               env=program_env(self.env, {'PISOT_CODE': code}), capture_output=True, text=True,
                               timeout=GENERATE_TIMEOUT_S, check=False)
        except subprocess.TimeoutExpired:
            raise WLR.Failed(f'the script that makes the items did not end in {GENERATE_TIMEOUT_S} s')
        if p.returncode != 0:
            raise WLR.Refused(f'the script that makes the items ended with status {p.returncode}: '
                              + WLR.clean((p.stderr or p.stdout).strip()[-300:]))
        if len(p.stdout) > GENERATE_MAX_BYTES:
            raise WLR.Refused(f'the script that makes the items printed {len(p.stdout)} bytes (limit {GENERATE_MAX_BYTES})')
        path = os.path.join(run_dir, 'items.generated.jsonl')
        with open(path, 'w', encoding='utf-8') as f:
            f.write(p.stdout)
        log(f'items made by {gen[0]}: {p.stdout.count(chr(10))} lines')
        return path

    def write_winning_results(self, work, item_ids, path):
        """Export one canonical winning result per item from the table into S3 output, so
        operators without a DynamoDB client can read which attempt stood. Best effort."""
        lines = []
        try:
            for item_id in item_ids:
                rec = work.read_result(item_id)
                if isinstance(rec, dict):
                    row = dict(rec)
                    row.setdefault('id', item_id)
                    lines.append(json.dumps(row, sort_keys=True))
            tmp = path + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                if lines:
                    f.write('\n'.join(lines) + '\n')
            os.replace(tmp, path)
        except Exception as e:                              # noqa: BLE001  (best effort: a report only)
            log(f'could not export winning_results.jsonl: {e!r}'[:200])

    def write_run_file(self, run_dir, sha, program, shared=False):
        """run.json, which the status feed reads for the dashboard's box: what kind of run this is, who
        started it, the commit and the plain-English description (PISOT_TEST_ABOUT). A program job has no
        cells, so the list is empty. A restart keeps the first start time. Never fails the job."""
        path = os.path.join(run_dir, 'run.json')
        run_id = (self.env.get('PISOT_SPECULATIVE_RUN_ID') or self.env.get('PISOT_TEST_RUN_ID')
                  or os.path.basename(run_dir))
        info = {'v': 1, 'run_id': run_id, 'work': 'program', 'shared': bool(shared), 'cells': [], 't_min': 1, 't_max': 0,
                'git_sha': sha, 'program': ' '.join(program), 'started_ts': int(time.time())}
        for key, name in (('kind', 'PISOT_TEST_KIND'), ('by', 'PISOT_TEST_BY')):
            v = self.env.get(name, '').strip()
            if re.fullmatch(r'[A-Za-z0-9._-]{1,24}', v):
                info[key] = v
        about = run_about.decode(self.env.get(run_about.ENV))
        if about:
            info['about'] = about
        try:
            with open(path) as f:
                old = json.load(f)
            if old.get('run_id') == run_id and old.get('started_ts'):
                info['started_ts'] = int(old['started_ts'])
        except (OSError, ValueError, TypeError, AttributeError):
            pass
        self.save(path, info)

    @staticmethod
    def save(path, obj):
        try:
            with open(path + '.tmp', 'w') as f:
                json.dump(obj, f, indent=1)
            os.replace(path + '.tmp', path)
        except OSError:
            pass


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--run-dir', required=True, help='the job folder: code/, out/, pylib/, program.log')
    ap.add_argument('--src', required=True, help='the node checkout, to fetch and export the commit from')
    ap.add_argument('--workers', type=int, default=os.cpu_count() or 1)
    ap.add_argument('--sync-sec', type=float, default=float(os.environ.get('PISOT_PROGRAM_SYNC_SEC') or 300))
    ap.add_argument('--tick', type=float, default=1.0)
    ap.add_argument('--aws', default='aws')
    a = ap.parse_args(argv)
    return Run(a, dict(os.environ)).main()


if __name__ == '__main__':
    sys.exit(main())
