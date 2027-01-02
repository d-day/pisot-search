#!/usr/bin/env python3
"""Start, stop and list jobs for the nodes (docs/JOBS.md).

  job.py list                              jobs and nodes
  job.py start bench-1 --t 9 --what TEXT --learn TEXT --series TEXT
                                           a test job on any node
  job.py start t14 --t 14 --proof --queue s3://<bucket>/queue/t14
  job.py start roots-1 --code runs/roots-1 --program "drive.py {out} {workers}" \
      --pip numpy==2.5.5 --what TEXT --learn TEXT --series TEXT
                                           a program job: a program from a commit, on one node
  job.py start recheck-1 --recheck t14cuts2/out/root --node aws-west2 --budget 2 --what ...
                                           saved certificates on that node, checked again
  job.py start certs-1 --certs /var/lib/pisot/data/certs-t15 --node aws-west2 --what ...
                                           the same with the Rust checker
  job.py start bench-1                     start a stopped job again, where it was
  job.py start bench-1 --priority 5        change its priority
  job.py start big-1 --t 14 --disk-gb 400  say roughly how much disk it needs (short nodes skip it)
  job.py start follow-1 --same-node-as big-1 ...
                                           run on the node that ran big-1 (keeps local data there)
  job.py where big-1                       which node holds big-1's data, and what state that machine is in
  job.py disks oci-flex-1                  report only: a flex node's kept disks, and whether each is safe to delete
  job.py stop bench-1                      nodes save their place and move on
  job.py show bench-1
  job.py wait recheck-1                    progress until it is over, then its results and report
  job.py results recheck-1                 copy what the nodes have sent so far

A job is a test unless you say --proof. A new test job needs --what, --learn and
--series in plain English: the dashboard shows them (cluster/run_about.py). The list's address comes from --jobs,
$PISOT_JOBS or the file ~/.config/pisot/jobs_uri. This starts no machine: use
cluster/ops/start.sh for that.
"""
import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'node'))
sys.path.append(os.path.join(REPO, 'muse-resume', 'pipeline'))
import jobs as J  # noqa: E402
import pin_code  # noqa: E402  (--pin: the commit a job's own code comes from)
import interrupt as INT  # noqa: E402  (interrupt: cut the power to the Spot machine of a pinned test job)
import live_settings as LS  # noqa: E402  (settings changed from the bucket: docs/LIVE_SETTINGS.md)
import pisot_ntfy  # noqa: E402
import switch_guard  # noqa: E402  (no proof job from t = 14 on code that cannot write every search switch)
import wake  # noqa: E402
import old_disks  # noqa: E402  (disks: a report of a flex node's kept disks; deletes nothing)
import run_about  # noqa: E402
import program_job  # noqa: E402  (the node's rules for a bundle)
import cell_feed  # noqa: E402  (CELL-VISIBLE: a program job says whether it visits cells)

REMOVED_WORK_LIST_MSG = (
    "work-list jobs (--items/--items-from/--batch) were removed (#818): "
    "run a single-node program job with 'job.py start <id> --program ... --code ...'"
)

URI_FILE = '~/.config/pisot/jobs_uri'
FRESH_SEC = 900     # nodes report every 5 minutes
NOBODY_ON_SEC = 300  # `wait` gives up when no node that may take the job has been on this long
POWER_OFF_SLACK_SEC = 30   # after an idle node's grace: its last upload and the cloud stop


def awake(r, now):
    """Is the node behind report `r` on and able to take a job now? A report under FRESH_SEC old is not enough:
    an idle node that powers itself off when idle is gone about grace_sec after it ran out of work, while its last
    report stays fresh for 15 minutes. On 2026-12-30 `start` said "nodes that can take it: gcs-cent1" 3.5 minutes
    after that node had powered off, and `intr-g-4` waited for 2 hours (docs/JOBS.md, "A job no node can take").
    Errs towards "off": the cost is a needless --wake auto, which takes a node that is up first."""
    age = now - r.get('ts', 0)
    if age >= FRESH_SEC:
        return False
    if r.get('job') or r.get('state') != 'idle' or not r.get('idle_poweroff'):
        return True
    until = r.get('grace_until')
    if isinstance(until, (int, float)) and not isinstance(until, bool):
        return now < until
    if r.get('grace_stay'):
        return True
    try:
        grace = int(r.get('grace_sec', 45))
    except (TypeError, ValueError):
        grace = 45
    return age <= grace + POWER_OFF_SLACK_SEC


def awake_for(job_nodes, reports, now):
    """The nodes that may take a job limited to `job_nodes` (empty: any) and are on now."""
    return sorted(n for n, r in (reports or {}).items() if (not job_nodes or n in job_nodes) and awake(r, now))


def able_reports(job, reports, scope):
    """Reports from nodes eligible for this attempt, including nodes that are asleep."""
    return {n: r for n, r in reports.items()
            if not J.node_scope_reason(job, n, *scope) and not J.reported_refusal(job, r)}


def require_wake_choice(store, a, job, now, written):
    """A job that no node on now may take waits until someone starts one; nothing does that by itself
    (`wake auto` in the fleet table only means a node may be started). So `start` without --wake refuses such a
    job unless --queue-only says the wait is meant. A job list that cannot be read is not a reason to refuse."""
    if a.wake or getattr(a, 'queue_only', False):
        return
    try:
        reports = store.nodes()
        eligible = able_reports(job, reports, J.job_scope(store, job, reports))
    except J.S3Transient:
        print('note: node reports cannot be read just now, so whether a node is on to take it is not checked')
        return
    if awake_for((), eligible, now):
        return
    job_nodes = job['nodes']
    who = ', '.join(sorted(job_nodes)) if job_nodes else 'any node'
    sys.exit(f'error: no node that may take {a.id} is on ({who}: off, powering off or silent by its last report), '
             'and nothing starts one by itself. Add --wake auto to let the system start one (it shows the cost '
             f'first), or --queue-only to leave it waiting on purpose. Nothing was {written}.')
DEFAULT_TEST_BUDGET_USD = 2
# Settings of a job. Changing them halfway would mix two kinds of work in one run.
FIXED = ('t_min', 't_max', 'proof', 'queue', 'caps_mode', 'sub_timeout', 'shared',
         'kind', 'by', 'searcher', 'verifier', 'survivors', 'per_cell', 'enum_q', 'cells',
         'program', 'code', 'workdir', 'pip', 'bundle', 's3_read', 'items', 'lease_s', 'item_concurrency', 'split_depth', 'list_results', 'items_gen', 'same_node_as', 'certs', 'recheck', 'watch', 'watch_log',
         'workers', 'settings', 'table', 'pin')


def tell(action, job_id, detail='', by=None):
    """A phone notice that the job list changed (docs/NOTIFICATIONS.md, "Changes made from outside the
    node"). The topic is PISOT_NTFY_TOPIC, else the first cluster file that sets one; the Bark key
    likewise (PISOT_BARK_KEY). With neither, nothing is sent. OPS_NOTIFY=0 turns it off.
    A failed send never fails the command."""
    if os.environ.get('OPS_NOTIFY', '1') == '0':
        return
    try:
        # A laptop sender: local detached delete, never orchestrator registration.
        env = dict(os.environ, PISOT_NODE_NAME='jobs', PISOT_BARK_SENDER='laptop')
        env['PISOT_NTFY_TOPIC'] = pisot_ntfy.topic(env) or pisot_ntfy.topic_from_files(wake.W.clusters_dir())
        env['PISOT_BARK_KEY'] = pisot_ntfy.bark_key(env) or pisot_ntfy.bark_key_from_files(wake.W.clusters_dir())
        pisot_ntfy.send_notice(pisot_ntfy.job_action(action, job_id, detail, by or 'job.py'), env=env)
    except Exception as e:
        print(f'note: no phone notice sent: {e}', file=sys.stderr)


def what_it_runs(job):
    """One line for the notice: proof or test, and what it searches or runs."""
    kind = 'proof' if job.get('proof') else 'test'
    if job.get('t_min') is not None:
        t = f"t={job['t_min']}" if job['t_min'] == job.get('t_max') else f"t={job['t_min']}..{job.get('t_max')}"
        return f'{kind} job, {t}'
    return f'{kind} job'


def jobs_uri(arg):
    uri = arg or os.environ.get('PISOT_JOBS', '')
    if not uri:
        try:
            with open(os.path.expanduser(URI_FILE)) as f:
                uri = f.read().strip()
        except OSError:
            pass
    if not uri:
        sys.exit(f'error: where is the job list? Pass --jobs, set PISOT_JOBS, or put it in {URI_FILE}')
    return uri


def ago(ts, now):
    s = max(0, int(now - (ts or 0)))
    return f'{s} s' if s < 120 else f'{s // 60} min' if s < 7200 else f'{s // 3600} h'


def t_range(text):
    lo, _, hi = text.partition('-')
    try:
        return int(lo), int(hi or lo)
    except ValueError:
        raise argparse.ArgumentTypeError('use one line (9) or a range (12-13)')


# Old names of the switches renamed after their codenames (docs/CODENAMES.md): still accepted, with a warning.
ENUM_Q_OLD_NAMES = {
    'ENUM_Q_VB': 'ENUM_Q_ELBOWROOM',
    'ENUM_Q_TAIL': 'ENUM_Q_ELBOWROOM_TAIL',
    'ENUM_Q_TP_MIN_W': 'ENUM_Q_ELBOWROOM_TAIL_MIN_W',
    'ENUM_Q_TOEP_GATE': 'ENUM_Q_ELBOWROOM_TOEP_GATE',
    'ENUM_Q_LAT': 'ENUM_Q_ELBOWROOM_LAT',
    'ENUM_Q_LAT_U': 'ENUM_Q_ELBOWROOM_LAT_U',
    'ENUM_Q_LAT_QUAD': 'ENUM_Q_ELBOWROOM_LAT_QUAD',
    'ENUM_Q_LAT_SLACK': 'ENUM_Q_ELBOWROOM_LAT_SLACK',
    'ENUM_Q_LAT_BUDGET': 'ENUM_Q_ELBOWROOM_LAT_BUDGET',
    'ENUM_Q_TP_FAST': 'ENUM_Q_ELBOWROOM_TAIL_FAST',
    'ENUM_Q_TZ_EXACT': 'ENUM_Q_ELBOWROOM_TZ_EXACT',
    'ENUM_Q_ASTRA': 'ENUM_Q_WEIGHIN',
    'ENUM_Q_ASTRA_BUDGET': 'ENUM_Q_WEIGHIN_BUDGET',
    'ENUM_Q_ASTRA_MIN_N': 'ENUM_Q_WEIGHIN_MIN_N',
    'ENUM_Q_ASTRA_RATIO': 'ENUM_Q_WEIGHIN_RATIO',
    'ENUM_Q_EP_CUT': 'ENUM_Q_BOOKENDS_EP_CUT',
    'ENUM_Q_ENDPOINT_DUAL': 'ENUM_Q_BOOKENDS_DUAL',
    'ENUM_Q_A1B0_ALIVE': 'ENUM_Q_TWINPAIR_ALIVE',
    'ENUM_Q_LEAF_FACTORED': 'ENUM_Q_LASTLOOK_FACTORED',
    'ENUM_Q_LF_EXACT': 'ENUM_Q_LASTLOOK_EXACT',
}


def enum_q(text):
    name, eq, value = text.partition('=')
    if not eq:
        raise argparse.ArgumentTypeError('use ENUM_Q_NAME=value')
    if name in ENUM_Q_OLD_NAMES:
        print(f'warning: {name} is the old name of {ENUM_Q_OLD_NAMES[name]}; both work, the new one is preferred',
              file=sys.stderr)
    return name, value


def setting(text):
    name, eq, value = text.partition('=')
    if not eq:
        raise argparse.ArgumentTypeError('use PISOT_TEST_NAME=value')
    return name, value


def wanted(a):
    """The settings given on the command line."""
    if any(getattr(a, name, None) is not None
           for name in ('items', 'items_from', 'batch', 'lease_min', 'item_concurrency', 'split_depth', 'big_results')):
        raise J.BadJob(REMOVED_WORK_LIST_MSG)
    out = {}
    cells = sorted({c for group in a.cells or [] for part in group for c in part.split(',') if c},
                   key=J.cell_key)
    if cells:
        out['cells'] = cells
        ts = [J.cell_key(c)[1] for c in cells]     # without --t the cells say which lines
        out['t_min'], out['t_max'] = min(ts), max(ts)
    if a.t:
        out['t_min'], out['t_max'] = a.t
    for name in ('queue', 'caps_mode', 'sub_timeout', 'priority', 'kind', 'by',
                 'searcher', 'verifier', 'survivors', 'per_cell', 'note', 'code', 'workdir', 'disk_gb', 'memory_gb',
                 'same_node_as', 'certs', 'recheck', 'watch', 'watch_log', 'workers', 'budget_usd'):
        if getattr(a, name) is not None:
            out[name] = getattr(a, name)
    if a.program is not None:
        try:
            out['program'] = shlex.split(a.program)
        except ValueError as e:
            raise J.BadJob(f'--program: {e}')
        out['shared'] = False
    if a.pip:
        out['pip'] = sorted(set(a.pip))
    if a.bundle:
        out['bundle'] = bundle_sha(a.bundle)
    if a.proof:
        out['proof'] = True
    if a.copy_results:
        out['copy'] = True
    if a.expedite:
        out['expedite'] = True
    if a.table is not None:
        out['table'] = a.table
    if a.snapshot_min is not None:
        out['snapshot_min'] = a.snapshot_min
    if a.settings:
        out['settings'] = dict(a.settings)
    if getattr(a, 's3_read', False):
        out['s3_read'] = True
    if 'PISOT_TEST_PROGRAM_AWS_KEY' in out.get('settings', {}):
        raise J.BadJob('--set PISOT_TEST_PROGRAM_AWS_KEY was removed (#818): use --s3-read instead')
    if a.alone or a.survivors or a.certs or a.recheck:
        out['shared'] = False
    if a.node:
        out['nodes'] = sorted(set(a.node))
    about = {k: getattr(a, k) for k in run_about.LIMITS if getattr(a, k) is not None}
    if about:
        out['about'] = about
    if a.enum_q:
        out['enum_q'] = dict(a.enum_q)
    return out


def bundle_sha(path):
    """The SHA-256 of a bundle file, after checking it is a gzip tar of a size a node will take."""
    import hashlib
    import tarfile
    import zlib
    try:
        size = os.path.getsize(path)
    except OSError as e:
        raise J.BadJob(f'--bundle {path}: {e.strerror or e}')
    if size > J.MAX_BUNDLE_BYTES:
        raise J.BadJob(f'--bundle: {size // 1024 ** 2} MB is over the limit of {J.MAX_BUNDLE_BYTES // 1024 ** 2} MB')
    try:
        with open(path, 'rb') as f:
            if f.read(2) != b'\x1f\x8b' or not tarfile.is_tarfile(path):
                raise J.BadJob('--bundle must be a .tar.gz file')
    except OSError as e:
        raise J.BadJob(f'--bundle {path}: {e.strerror or e}')
    try:        # the node's own rules, so a bundle it would refuse is refused here, before the job exists
        with tarfile.open(path, 'r:gz') as t:
            program_job.scan_bundle(t)
    except program_job.Refused as e:
        raise J.BadJob(f'--bundle: {e}')
    except (tarfile.TarError, EOFError, OSError, zlib.error) as e:
        raise J.BadJob(f'--bundle {path} is not a readable tar.gz: {e}')
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def upload_bundle(store, job, path):
    """Put the bundle where the job's nodes read it, before the job exists, so no node can see a job
    whose input is missing. The copy is by hash, so doing it twice is harmless."""
    aws = shutil.which('aws')
    if not aws:
        raise J.BadJob('the aws command is needed to upload --bundle; it was not found')
    dest = J.program_bundle(store.uri, job['id'], job['bundle'])
    p = subprocess.run([aws, 's3', 'cp', path, dest, '--only-show-errors', '--no-progress'],
                       capture_output=True, text=True, check=False)
    if p.returncode != 0:
        raise J.S3Transient(f'could not upload the bundle: {(p.stderr or p.stdout).strip()[-300:]}')
    print(f'{job["id"]}: bundle uploaded ({job["bundle"][:12]}), private to the job, not in the output folder')


def _default_preset_code(repo_root):
    """Resolve origin/main to a commit SHA for preset program jobs, falling back to 'main'."""
    git = shutil.which('git')
    if git and repo_root and os.path.exists(os.path.join(repo_root, '.git')):
        try:
            p = subprocess.run([git, '-C', repo_root, 'rev-parse', '-q', '--verify', 'origin/main'],
                               capture_output=True, text=True, check=False, timeout=15)
            sha = p.stdout.strip()
            if p.returncode == 0 and re.fullmatch(r'[0-9a-f]{40}', sha):
                return sha
        except (OSError, subprocess.TimeoutExpired):
            pass
    return 'main'


def expand_preset(a, want, repo_root=REPO):
    """Translate --certs, --recheck, or --survivors into a standard program job."""
    chosen = [k for k in ('certs', 'recheck', 'survivors') if getattr(a, k, None)]
    if not chosen:
        return
    if len(chosen) > 1 or getattr(a, 'program', None) is not None:
        raise J.BadJob('one kind of work per job: a program, survivors, certs or recheck')
    preset = chosen[0]
    if preset in ('certs', 'recheck'):
        if a.proof:
            raise J.BadJob(f'a {preset} job is never proof work')
        if a.t:
            raise J.BadJob(f'a {preset} job searches no lines: leave out --t')
        for flag, val in (('cells', a.cells), ('searcher', a.searcher), ('verifier', a.verifier),
                          ('enum_q', a.enum_q), ('queue', a.queue), ('per_cell', a.per_cell)):
            if val:
                raise J.BadJob(f'a {preset} job cannot have {flag}')
        if len(want.get('nodes') or ()) != 1 and not want.get('same_node_as'):
            raise J.BadJob(f'a {preset} job needs exactly one node (--node): what it reads is on that machine')
        if preset == 'certs':
            if not J.CERTS_RE.fullmatch(a.certs) or '..' in a.certs:
                raise J.BadJob(f'bad certs {a.certs!r}: a folder on the node, like /var/lib/pisot/data/certs-t15')
            prog = ['muse-resume/pipeline/certcheck_run.py', '--test-run', '{run_id}',
                    '--run-dir', '{run_dir}', '--certs', a.certs, '--workers', '{workers}']
        else:
            if not J.RECHECK_RE.fullmatch(a.recheck) or '..' in a.recheck:
                raise J.BadJob(f'bad recheck {a.recheck!r}: a folder under recheck_inputs on the node, '
                               'like t14cuts2/out/root')
            prog = ['muse-resume/pipeline/recheck_run.py', '--test-run', '{run_id}',
                    '--run-dir', '{run_dir}', '--dir', '{data}/recheck_inputs/' + a.recheck,
                    '--workers', '{workers}']
        code = want.get('code') or _default_preset_code(repo_root)
        want.pop(preset, None)
    else:
        if a.proof:
            raise J.BadJob('a proof job cannot change survivors; use a test job')
        if a.cells:
            raise J.BadJob('a checker run takes its cells from the survivors file, not from cells')
        if not J.PATH_RE.fullmatch(a.survivors):
            raise J.BadJob(f'bad survivors: {a.survivors!r}')
        prog = ['muse-resume/pipeline/check_run.py', '--test-run', '{run_id}',
                '--run-dir', '{run_dir}', '--survivors', a.survivors, '--workers', '{workers}']
        if a.per_cell:
            prog += ['--per-cell', str(a.per_cell)]
            want.pop('per_cell', None)
        if 't_min' in want:
            prog += ['--t-min', str(want.pop('t_min')), '--t-max', str(want.pop('t_max'))]
        code = want.get('code') or want.pop('verifier', None) or _default_preset_code(repo_root)
        want.pop('survivors', None)
    want.update(
        program=prog,
        code=code,
        workdir='',
        shared=False,
        copy=True,
        kind=want.get('kind') or 'verification',
    )
    if getattr(a, 'cell_feed', None) is None:
        a.cell_feed = 'yes'
    print(f'note: --{preset} is a preset for --program "{shlex.join(prog)}" --code {code[:12]}',
          file=sys.stderr)



def preflight_program(want, repo=REPO, say=print):
    """Check the program and its declared inputs in the same export the worker uses."""
    if not want.get('program') or not want.get('code'):
        return
    git = shutil.which('git')
    if not git or not os.path.exists(os.path.join(repo, '.git')):
        return
    ref = want['code']
    p = subprocess.run([git, '-C', repo, 'rev-parse', '-q', '--verify', f'{ref}^{{commit}}'],
                       capture_output=True, text=True, check=False)
    if p.returncode != 0:
        return  # commit only on remote or synthetic test commit: let remote resolve it
    sha = p.stdout.strip()
    if not re.fullmatch(r'[0-9a-f]{40}', sha):
        return
    wd = (want.get('workdir') or '').strip('/')
    rel = lambda name: f'{wd}/{name}' if wd else name
    prog_rel = rel(want['program'][0])
    chk = subprocess.run([git, '-C', repo, 'cat-file', '-e', f'{sha}:{prog_rel}'],
                         capture_output=True, text=True, check=False)
    if chk.returncode != 0:
        raise J.BadJob(f'local preflight: commit {sha[:12]} has no {prog_rel}')
    manifest = prog_rel + '.inputs.json'
    try:
        declared = subprocess.run([git, '-C', repo, 'show', f'{sha}:{manifest}'], capture_output=True,
                                  timeout=30, check=False)
        inputs = program_job.read_inputs(declared.stdout) if declared.returncode == 0 else {}
        for name in inputs:
            if not commit_has(repo, sha, name):
                raise program_job.Refused(f'commit {sha[:12]} has no declared program input {name}')
        paths = {prog_rel, *inputs}
        if declared.returncode == 0:
            paths.add(manifest)
        with tempfile.TemporaryDirectory(prefix='pisot-program-') as dest:
            program_job.export_files(repo, sha, dest, sorted(paths))
            # Existing programs can name a symlink whose target is in the full export.
            if not os.path.lexists(os.path.join(dest, prog_rel)):
                raise program_job.Refused(f'program export has no file {prog_rel}')
            if declared.returncode == 0:
                program_job.check_inputs(dest, {manifest: '', **inputs})
                say(f'program export preflight: checked {len(inputs)} declared input(s)')
    except (program_job.Failed, program_job.Refused, OSError, subprocess.TimeoutExpired) as e:
        raise J.BadJob(f'local preflight: {e}') from e


REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


nodes_that_take_no_jobs = wake.nodes_that_take_no_jobs      # one list, read by start here and by wake


def commit_has(repo, code, path):
    """True or False: the commit has this file.  None: this clone does not have the commit, so it cannot be told."""
    def git(*args):
        return subprocess.run(['git', '-C', repo, *args], capture_output=True, text=True, check=False, timeout=30)
    try:
        if git('cat-file', '-e', f'{code}^{{commit}}').returncode:
            return None
        return git('cat-file', '-e', f'{code}:{path}').returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return None


def check_files_in_commit(job, repo=None):
    """A program job names its program from --workdir.  A name that is wrong would only
    show on the node as "settings refused", so look in the commit now, when this clone has it."""
    if not job.get('program') or not job.get('code'):
        return
    names = [('the program', job['program'][0])]
    for what, rel in names:
        path = '/'.join(p for p in (job.get('workdir', ''), rel) if p)
        found = commit_has(repo or REPO_ROOT, job['code'], path)
        if found is None:
            print(f'note: commit {job["code"][:12]} is not in this clone, so {what} was not looked for in it '
                  '(git fetch first to check)')
            return
        if not found:
            sys.exit(f'error: commit {job["code"][:12]} has no {path} ({what}; it is named from --workdir '
                     f'{job.get("workdir") or "(the top)"}). Nothing was added.')


def with_copy_default(a, want):
    """A new test job copies its run folder unless --no-copy-results (J.copy_by_default says which jobs)."""
    if a.copy_results and a.no_copy_results:
        sys.exit('error: --copy-results and --no-copy-results together. Nothing was added.')
    if 'copy' not in want and not a.no_copy_results and J.copy_by_default(want):
        want['copy'] = True
    return want


SAME_CODE_CHARS = 7   # commits are compared on this many characters


def code_groups(reports, nodes, now):
    """Which commit each node that reported in the last FRESH_SEC runs: ({commit: [node, ...]}, [node, ...]).
    `nodes` is the job's pinned list, or empty for any node. The second list holds nodes with no `code` field."""
    groups, unknown = {}, []
    for n, r in sorted(reports.items()):
        if now - r.get('ts', 0) >= FRESH_SEC or (nodes and n not in nodes):
            continue
        code = str(r.get('code') or '')[:SAME_CODE_CHARS]
        if code and code != '?':
            groups.setdefault(code, []).append(n)
        else:
            unknown.append(n)
    return groups, unknown


def check_same_code(store, nodes, now):
    """--same-code: stop before the job is written when the nodes that report now run different commits.
    A node on other code has every piece refused at commit (identity differs from roots.json) and does nothing.
    Reads only the node reports; it cannot see a node that is off, so a node woken later is not covered here
    (use `start.sh --expect-commit=main` for that)."""
    try:
        reports = store.nodes()
    except J.S3Transient:
        print('note: --same-code: the node reports could not be read, so the commits were not compared.')
        return
    groups, unknown = code_groups(reports, set(nodes or ()), now)
    if unknown:
        print(f'note: --same-code: {", ".join(unknown)} did not report a commit, so they were not compared.')
    if len(groups) > 1:
        lines = '\n'.join(f'  {c}: {", ".join(ns)}' for c, ns in sorted(groups.items(), key=lambda kv: -len(kv[1])))
        sys.exit('error: --same-code: the nodes that report now run different commits:\n' + lines +
                 '\nA node on other code has every piece refused. Update the odd ones (cluster/ops/update.sh '
                 '<cluster>) or leave them out with --node. Nothing was added.')
    if groups:
        (c, ns), = groups.items()
        print(f'--same-code: {len(ns)} reporting node(s) run {c}.')
    else:
        print('note: --same-code: no node has reported a commit in the last 15 minutes, so none was compared.')


def pin_repo():
    """The clone in which pins are looked up: this one. PISOT_TEST_PIN_REPO names another, for the node tests
    (cluster/node/test_jobs.py), whose nodes run a throwaway repository; it is said each time, never silent."""
    other = os.environ.get('PISOT_TEST_PIN_REPO')
    if other:
        print(f'note: pins are looked up in {other} (PISOT_TEST_PIN_REPO), not in this clone', file=sys.stderr)
        return other
    return REPO_ROOT


def wanted_pin(a):
    """The full commit id for --pin, '' for --pin none, or None when --pin was not given (docs/JOBS.md, "Pinned code")."""
    if a.pin is None:
        return None
    return '' if a.pin == pin_code.NONE else pin_code.pin_for(a.pin, pin_repo())


def check_proof_pin(pin):
    """A proof job runs only on origin/main as this clone last fetched it: merged, reviewed code, the same code
    an updated node would have run. --pin none (the node's own code) is for test jobs, which run in speculative mode."""
    if not pin:
        sys.exit(f'error: a proof job must be pinned: --pin {pin_code.NONE} (the node\'s own code) is only for test jobs, '
                 'which run in speculative mode. Leave out --pin. Nothing was added.')
    main = pin_code.full_commit(pin_code.DEFAULT, pin_repo())
    if pin != main:
        sys.exit(f'error: a proof job runs only on origin/{pin_code.DEFAULT} ({str(main)[:12]} here), not {pin[:12]}: '
                 'other code would change how the proof is searched (PROOF-PATH). Leave out --pin, or run '
                 '"git fetch origin" if main has moved. Nothing was added.')


def check_proof_switches(job, pin, done='added'):
    """Refuse a proof job that reaches t = switch_guard.STAMPED_FROM_T on a pin whose code cannot write every search
    switch that cluster/certify_rows.py requires: its rows would be refused at certification, after the search.
    `job` holds t_max and cells. Test jobs and lower t pass untouched (muse-resume/pipeline/switch_guard.py)."""
    if not switch_guard.needs_switches(True, job.get('t_max'), job.get('cells')):
        return
    need, why = switch_guard.switches_needed(pin_repo(), REPO_ROOT)
    if need is None:
        sys.exit(f'error: cannot tell which search switches the certifier requires ({why}), so this proof job '
                 f'cannot be checked. Nothing was {done}.')
    msg = switch_guard.refusal_for_pin(pin_repo(), pin, need, job.get('t_max'), job.get('cells'))
    if msg:
        sys.exit(f'error: {msg} Nothing was {done}.')


def default_pin():
    """The pin of a new test job started without --pin: origin's main as this clone last fetched it, so an update
    of the nodes cannot change the job's code halfway (docs/JOBS.md, "Pinned code")."""
    sha = pin_code.pin_for(pin_code.DEFAULT, pin_repo(), say=lambda *_: None)
    print(f'pinned by default to origin/{pin_code.DEFAULT} {sha[:12]} '
          f'(--pin <commit> for other code, --pin {pin_code.NONE} for the node\'s own code)')
    return sha


def pinned_note(job):
    return f', pinned to code {job["pin"][:12]}' if job['pin'] else ''


def start(store, a, now):
    want = wanted(a)
    pin = wanted_pin(a)
    if pin is not None:         # '' too: --pin none on a pinned job is a change, and a pin is fixed
        want['pin'] = pin
    if a.expedite:                  # a job that may heat the second table is also a one-off: start the fastest node
        a.prefer = wake.FASTEST
    bad = sorted(set(want.get('nodes') or ()) & nodes_that_take_no_jobs())
    if bad:
        sys.exit(f'error: --node {", ".join(bad)}: that machine runs the orchestrator and takes no jobs '
                 '(or its cluster file says PISOT_TAKES_JOBS=no). Nothing was added.')
    if a.same_code:
        check_same_code(store, want.get('nodes'), now)
    # nothing is written; with --wake the job is, and only the start is dry. --pick-only writes nothing at all.
    dry = (a.dry_run and not a.wake) or a.pick_only
    if want.get('watch') or want.get('watch_log'):
        sys.exit("error: --watch-unit / --watch-log were removed (#818): "
                 "start all work inside the harness with 'job.py start <id> --program ... --code ...'. Nothing was added.")
    old = store.get(a.id)
    if old is None:
        if 't_min' not in want and not any(k in want for k in ('program', 'certs', 'recheck', 'survivors')):
            sys.exit(f'error: no job {a.id} yet; to add it, say what to search: --t 9, --t 12-13 or --cells B13.1.7, '
                     'which program to run: --program and --code, or what to check: --survivors, --certs or --recheck')
        expand_preset(a, want, REPO_ROOT)
        if 'pin' not in want:       # every new job is pinned (docs/JOBS.md, "Pinned code")
            try:
                want['pin'] = default_pin()
            except J.BadJob as e:
                sys.exit(f'error: {e}. A new job is pinned to origin/{pin_code.DEFAULT} unless --pin says '
                         f'otherwise; run "git fetch origin", or name the code with --pin.')
        if want.get('proof'):
            check_proof_pin(want['pin'])
            check_proof_switches(want, want['pin'])
        if want.get('pin'):         # a branch name moves; the pin must not, so the rest of the job's code is by full id too
            for name in ('searcher', 'verifier', 'code'):
                if want.get(name):
                    want[name] = pin_code.commit_for(f'--{name}', want[name], pin_repo())
        preflight_program(want)
        try:
            cell_feed.apply(a, want, REPO_ROOT)
        except J.BadJob as e:
            sys.exit(f'error: {e}. Nothing was added.')
        with_copy_default(a, want)
        if not want.get('proof') and 'budget_usd' not in want:
            want['budget_usd'] = DEFAULT_TEST_BUDGET_USD
        if want.get('same_node_as'):
            ref_id = want['same_node_as']
            if store.get(ref_id) is None:
                sys.exit(f'error: no job {ref_id} in the job list')
            ref_nodes = store.job_nodes(ref_id)
            if ref_nodes:
                if 'nodes' in want:
                    overlap = sorted(set(want['nodes']) & set(ref_nodes))
                    if not overlap:
                        sys.exit(f'error: --node {", ".join(want["nodes"])} does not match where '
                                 f'{ref_id} ran ({", ".join(ref_nodes)})')
                    want['nodes'] = overlap
                else:
                    want['nodes'] = ref_nodes
            elif a.certs or a.recheck:
                sys.exit(f'error: {ref_id} has not run on any node yet, so its files are not on a machine yet')
        job = J.check(dict(want, id=a.id, created_ts=now, started_ts=now, about={}))
        check_files_in_commit(job)
        if not job['proof']:
            others = [(k, j['about']) for k, j in store.jobs()[0].items() if j['about']]
            job['about'] = run_about.check(want.get('about', {}), others + run_about.noted(a.id))
        kind = 'PROOF' if job['proof'] else 'test'
        if dry:
            print(f'{a.id}: dry run, nothing written; it would be added as a {kind} job' + pinned_note(job))
        else:
            require_wake_choice(store, a, job, now, 'added')
            if job['bundle']:
                upload_bundle(store, job, a.bundle)
            if not store.add(job):
                sys.exit(f'error: could not add {a.id}: S3 refused the write, or the id was just taken'
                         + (f'. The bundle stays at {J.program_bundle(store.uri, a.id, job["bundle"])}' if job['bundle'] else ''))
            print(f'{a.id}: added as a {kind} job' + pinned_note(job))
    else:
        clash = [k for k in FIXED if k in want and want[k] != old[k]]
        if clash:
            sys.exit(f'error: {a.id} exists with other settings ({", ".join(clash)}). '
                     'Use a new id, or leave those out to start it again as it is.')
        if old['state'] == 'done':
            sys.exit(f'error: {a.id} is done. To run the same work again, use a new id.')
        if old['proof'] and (old['state'] != 'on' or a.retry):   # not turned on again on a pin that cannot write every switch
            check_proof_switches(old, old['pin'], done='changed')
        extra = {k: v for k, v in want.items() if k not in FIXED}
        if 'about' in extra:        # one answer can be corrected on its own
            extra['about'] = run_about.check(dict(old['about'], **extra['about']))
        # It is on after this. A node refuses an undescribed test job that is on, so say so now,
        # not after the command has said "on" and a machine may have been woken for it.
        J.require_description(dict(old, **extra, state='on'))

        def edit(j):
            if j['state'] == 'done':
                return None
            again = ({} if j['state'] == 'on' and not a.retry
                     else {'state': 'on', 'started_ts': max(now, j['started_ts'] + 1)})
            return dict(j, **extra, **again)
        if dry:
            job = edit(old)
            print(f'{a.id}: dry run, nothing written; it would be {job["state"]}, priority {job["priority"]}')
        else:
            require_wake_choice(store, a, edit(old) or old, now, 'changed')
            job = store.change(a.id, edit)
            print(f'{a.id}: {job["state"]}, priority {job["priority"]}')
    if job['budget_usd'] and job['state'] == 'on':
        print(f'each node may spend up to ${job["budget_usd"]:g} on it from this start')
    if job['proof'] and job['state'] == 'on':
        try:
            all_jobs = store.jobs()[0]
            has_post = any(
                j['state'] == 'done' and not j['proof'] and (
                    str(j.get('kind') or '').startswith('post-') or str(j.get('id') or '').startswith('post-')
                ) for j in all_jobs.values()
            )
            if not has_post:
                print('note: no completed self-test job (kind/id post-*) found in the job list; '
                      'nodes will hold this proof job until a self-test job finishes (or post_passed exists).')
        except J.S3Transient:
            pass
    reports = None
    try:
        reports = store.nodes()
        scope = J.job_scope(store, job, reports)
    except J.S3Transient:
        return job, None
    short_nodes = {n for n, _, _ in J.disk_fit(job, reports, now, FRESH_SEC)[0]}
    mem_short, mem_unknown = J.memory_fit(job, reports, now, FRESH_SEC)
    short_nodes |= {n for n, _, _ in mem_short} | set(mem_unknown)
    up = [n for n in awake_for((), able_reports(job, reports, scope), now) if n not in short_nodes]
    if up:
        print(f'nodes that can take it: {", ".join(sorted(up))}')
    elif not a.wake:
        print(f'no node that can take it is on now; check placement with job.py wake {job["id"]} --wake auto --dry-run')
    for line in disk_notes(job, reports, now) + memory_notes(job, reports, now):
        print(line)
    if a.pick_only:
        for line in table_notes(store, job, reports, now):
            print(line)
    return job, reports


def table_notes(store, job, reports, now, pool=None):
    """Lines for --pick-only about the DynamoDB piece table of a job that sets `table` (docs/PIECE_QUEUE.md,
    "The table pool"): the one a node would take now, or which run it would wait behind. Reads only.
    `pool` is for tests; otherwise it is built from the real tables (read-only describe_table calls)."""
    if not job['table']:
        return []
    try:
        if pool is None:
            import boto3
            import table_pool
            import table_pool_io
            tables = table_pool.known_tables(os.environ)
            clients = {}

            def client_for(region):
                if region not in clients:
                    clients[region] = boto3.client('dynamodb', region_name=region)
                return clients[region]
            pool = table_pool_io.Pool(store, tables, lambda: table_pool_io.describe_state(tables, client_for),
                                      wall=lambda: now)
        name, why, behind = pool.preview(job, store.jobs()[0], reports)
    except Exception as e:      # a preview must never stop the pick
        return [f'note: the piece table was not previewed: {e!r}'[:200]]
    if name is not None:
        return [f'piece table: a node would take {name} now ({why})']
    who = f'waits behind {", ".join(behind)}' if behind else 'waits'
    return [f'piece table: {who} ({why}); it starts when a table is free']


def memory_notes(job, reports, now):
    """Lines about whether the nodes that report have the memory the job states (--memory-gb)."""
    if not job.get('memory_gb'):
        return []
    short, unknown = J.memory_fit(job, reports, now, FRESH_SEC)
    out = [f'warning: {n} has {have:g} GB of memory and {job["id"]} needs {need} GB; it will skip the job '
           '(docs/JOBS.md, "Memory")' for n, have, need in short]
    if unknown:
        out.append(f'note: {", ".join(unknown)} did not report their memory (older code), so they will not take '
                   f'{job["id"]}, which needs {job["memory_gb"]} GB')
    return out


def disk_notes(job, reports, now):
    """Lines about whether the nodes that report have room for the job."""
    if not job['disk_gb']:
        return []
    short, unknown = J.disk_fit(job, reports, now, FRESH_SEC)
    out = [f'warning: {n} has {free:g} GB free and {job["id"]} needs about {need} GB '
           f'({job["disk_gb"]} GB estimated, plus {round((J.DISK_HEADROOM - 1) * 100)}% room). '
           'It will skip the job until it has room (or --disk-gb is lowered; docs/JOBS.md, "Disk size").'
           for n, free, need in short]
    if unknown:
        out.append(f'note: {", ".join(unknown)} did not report free disk space (older code), so the estimate '
                   'was not checked against them')
    return out


def wake_for(store, a, job=None, reports=None, prefetch=None):
    job = store.get(a.id) if job is None else job
    if job is None or job['state'] != 'on':
        sys.exit(f'error: {a.id} is not a job that is on, so no node would take it')
    J.require_description(job)      # every node would refuse it: do not start a paid machine for that
    wake.run(job, store, a.wake, dry_run=a.dry_run, yes=a.yes, reports=reports, prefetch=prefetch,
             require_placement=not getattr(a, 'queue_only', False),
             prefer=a.prefer)


def where_rows(store, job_id, reports, states=None):
    """[{node, ...}] for every node that holds data of `job_id`, best-known facts first. The notes the nodes wrote
    (`record_data`) say most; the owner claim, the node reports and a job's own --node fill in for jobs that ran
    before those notes existed. states: {node: state} from the fleet feed, or None when it could not be read."""
    rows = {n: dict(r, source='note') for n, r in (store.data_of(job_id) if hasattr(store, 'data_of') else {}).items()}
    for node, r in sorted(reports.items()):
        grew = (r.get('disk_job_growth_gb') or {}).get(job_id)
        if job_id in (r.get('ran_jobs') or ()) or grew is not None or r.get('job') == job_id:
            row = rows.setdefault(node, {'source': 'report'})
            if grew is not None:
                row['gb'] = max(row.get('gb') or 0, grew)
    owner = store.owner(job_id)
    if owner:
        rows.setdefault(owner, {'source': 'owner claim'})['owner'] = True
    if not rows:
        spec = store.get(job_id)
        if spec and len(spec['nodes']) == 1:
            rows[spec['nodes'][0]] = {'source': 'the job names it (--node)'}
    for node, row in rows.items():
        row['node'] = node
        row['fleet_state'] = None if states is None else states.get(node, 'not in the fleet list')
    return [rows[n] for n in sorted(rows)]


def where_text(job_id, rows, now):
    if not rows:
        return (f'{job_id}: no record of where it ran. It may be older than the records, or never have started. '
                'If you know the machine, name it with --node.')
    out = [f'{job_id}: its data is on {", ".join(r["node"] for r in rows)}']
    for r in rows:
        bits = [f'{r["node"]}:']
        if r.get('gb') is not None:
            bits.append(f'about {r["gb"]:g} GB')
        if r.get('dir'):
            bits.append(f'in {r["dir"]} under its data folder' + ('' if r.get('exists', True) else ' (gone)'))
        if r.get('last_ts'):
            bits.append(f'{r.get("state", "seen")} {time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(r["last_ts"]))}')
        if r.get('owner'):
            bits.append('owner of the job')
        bits.append(f'[{r["source"]}]')
        out.append('  ' + ' '.join(bits))
        state = r.get('fleet_state')
        if state is None:
            out.append('    machine state: could not be read just now')
        elif state in ('stopped', 'terminated', 'not in the fleet list'):
            out.append(f'    machine state: {state}' + (
                ' (its disk stays; `--wake auto` on a follow-up with --same-node-as starts it)' if state == 'stopped'
                else ' (the data may be in a teardown archive)'))
        else:
            out.append(f'    machine state: {state}')
    out.append(f'To run something on this data: job.py start <new-id> ... --same-node-as {job_id} --wake auto')
    return '\n'.join(out)


def fleet_states(now):
    """{node: state} from the public fleet feed, or None if it cannot be read (no credentials needed)."""
    try:
        rows, _ = wake.fleet_from_status(wake.fleet_status_url(), now=now)
    except Exception:
        return None
    return {r['node']: r['state'] for r in rows} if rows else None


def config_objects(store, a):
    """The name of the settings object a `config` command works on: this node's, or the fleet's. A node name no node
    has reported under is refused (a typo would write an object nobody reads); --force allows it, for a node not yet started."""
    if not a.node:
        return LS.FLEET
    known = sorted(store.nodes())
    if a.node not in known and not a.force:
        sys.exit(f'error: no node called {a.node} has reported. Known: {", ".join(known) or "none"}. '
                 'Add --force for a node that has not reported yet.')
    return LS.node_object(a.node)


def config_settings(raw_pairs):
    """{name: value} from NAME=VALUE words, or exit with every problem named. Nothing is written when one is wrong."""
    out, bad = {}, []
    for word in raw_pairs:
        name, eq, text = word.partition('=')
        if not eq:
            bad.append(f'{word}: write it as NAME=VALUE')
            continue
        ok, got = LS.parse_value(name, text)
        if ok:
            out[name] = got
        else:
            bad.append(f'{name}: {got}')
    if bad:
        allowed = '; '.join(f'{n} {LS.describe(n)}' for n in sorted(LS.SCHEMA))
        sys.exit('error: nothing was written.\n  ' + '\n  '.join(bad) + f'\nSettings that can be changed this way: {allowed}')
    return out


def config_write(store, obj, change, now, by=None, note=''):
    """Read the object, apply change(settings) -> settings, and write it back only if nobody else changed it meanwhile.
    Returns (before, after) as {name: value}. An empty result is written as an empty `settings` object, with the same
    ETag condition: a delete cannot be made conditional, and S3Queue._delete hides its errors."""
    for _ in range(5):
        doc, etag = store.live_read(obj)
        before = dict((doc or {}).get('settings') or {}) if isinstance(doc, dict) else {}
        after = change(dict(before))
        if after == before:
            return before, after
        new = {'v': LS.VERSION, 'settings': after, 'ts': now, 'by': by or '', 'note': note or ''}
        cond = {'if_match': etag} if etag else {'if_none_match': True}
        if store.live_write(obj, new, **cond):
            return before, after
        time.sleep(0.2)
    sys.exit(f'error: {obj} could not be changed: someone else keeps changing it, or S3 refused the write')


def config_rows(store, reports):
    """[(node, what it should apply, what its last report says it applies, which of those its last job started with,
    when it reported)] for `config show`. A report without `live` (or, for the job-start settings, without `live_job`)
    comes from code too old for it: that part is None."""
    fleet, _ = store.live_read(LS.FLEET)
    rows = []
    for node in sorted(reports):
        mine, _ = store.live_read(LS.node_object(node))
        want, _src, _err = LS.merge(fleet, mine)
        rep = reports[node]
        rows.append((node, want, rep.get('live') if 'live' in rep else None,
                     rep.get('live_job') if 'live_job' in rep else None, rep.get('ts')))
    return fleet, rows


def config(store, a, now):
    if a.action == 'show':
        reports = store.nodes()
        fleet, rows = config_rows(store, reports)
        values, _, errors = LS.merge(fleet, None)
        out = {'fleet': values, 'errors': errors,
               'nodes': {n: {'should': w, 'applies': got, 'job_started_with': job_got,
                             'report_age_sec': None if ts is None else now - int(ts)}
                         for n, w, got, job_got, ts in rows}}
        if a.json:
            print(json.dumps(out, indent=1))
            return 0
        print('fleet: ' + (', '.join(f'{k}={v}' for k, v in values.items()) or '(nothing set; nodes use their own settings)'))
        for name, why in errors.items():
            print(f'  refused {name}: {why}')
        for n, want, got, job_got, ts in rows:
            at_start = {k: v for k, v in want.items() if k in LS.AT_JOB_START}
            later = sorted(k for k, v in at_start.items() if str((job_got or {}).get(k)) != str(v))
            if got is None:
                state = 'old code (no live settings yet)'
            elif at_start and job_got is None:
                state = 'old code (no job-start settings yet)'
            elif got == want and later:
                state = ('applied, but ' if len(later) < len(want) else 'read; ') + ', '.join(later) + ' used from the next job'
            elif got == want and not want and job_got:
                state = 'nothing set (the last job started with ' + ', '.join(f'{k}={v}' for k, v in sorted(job_got.items())) + ')'
            elif got == want:
                state = 'applied' if want else 'nothing set'
            else:
                state = 'waiting (a node reads every ' + str(LS.LIVE_SEC) + ' s)'
            age = '' if ts is None else f', report {now - int(ts)} s old'
            print(f'  {n:<14} should {", ".join(f"{k}={v}" for k, v in want.items()) or "-":<36} {state}{age}')
        return 0
    obj = config_objects(store, a)
    who = f'node {a.node}' if a.node else 'every node'
    if a.action == 'set':
        new = config_settings(a.words)
        fleet_wide = sorted(k for k in new if k in LS.NODE_ONLY) if not a.node else []
        if fleet_wide:
            sys.exit(f'error: nothing was written. {", ".join(fleet_wide)} is for one node (nodes have 2 to 32 cores): add --node NAME')
        if LS.BUDGET in new and not a.node and not getattr(a, 'every_node', False):
            sys.exit(f'error: nothing was written. {LS.BUDGET} is a dollar cap: add --node NAME, '
                     'or --every-node to give every node this cap')
        before, after = config_write(store, obj, lambda cur: dict(cur, **new), now, by=a.by, note=a.note)
        if before == after:
            print(f'{obj}: already set that way; nothing written')
            return 0
        changes = [f'{k} {before[k]} -> {after[k]}' if k in before else f'{k} = {after[k]}' for k in sorted(new) if before.get(k) != after[k]]
        tell('config', obj, f'{who}: ' + ', '.join(changes), by=a.by)
        print(f'{obj}: ' + ', '.join(changes))
        print(f'{who} reads it within about {LS.LIVE_SEC} s while it runs; a stopped node picks it up when it starts. job.py config show says who has it.')
        later = sorted(k for k in new if k in LS.AT_JOB_START)
        if later:
            print(f'{", ".join(later)}: used when the next job starts; a job already running keeps what it started with.')
        return 0
    if a.action == 'clear':
        names = list(a.words)
        if not names and not a.all:
            sys.exit('error: name the settings to clear, or use --all')
        unknown = [n for n in names if n not in LS.SCHEMA]
        if unknown:
            sys.exit(f'error: nothing was changed. Not live settings: {", ".join(unknown)}')
        before, after = config_write(store, obj, lambda cur: {} if a.all else {k: v for k, v in cur.items() if k not in names},
                                     now, by=a.by, note=a.note)
        if before == after:
            print(f'{obj}: nothing to clear')
            return 0
        gone = sorted(set(before) - set(after))
        tell('config', obj, f'{who}: cleared ' + ', '.join(gone), by=a.by)
        print(f'{obj}: cleared {", ".join(gone)}. {who} goes back to its own value.')
        return 0
    return 2


def stop(store, a):
    before = store.get(a.id)
    if before is None:
        sys.exit(f'error: no job {a.id}, or it cannot be read')
    job = store.change(a.id, lambda j: dict(j, state='stopped') if j['state'] == 'on' else None)
    if before.get('state') == 'on' and job.get('state') == 'stopped':
        tell('stop', a.id, what_it_runs(job))
    print(f'{a.id}: {job["state"]}' + ('. Nodes on it save their place within a minute or so; '
                                      f'"start {a.id}" goes on from there' if job['state'] == 'stopped' else ''))


def interrupt_record_path(jid):
    """Where the record of an interruption is kept: next to the job's results folder, not inside it."""
    return os.path.join(runs_dir(), f'{jid}-interrupt.json')


def save_interrupt_record(rec):
    path = interrupt_record_path(rec['job'])
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(rec, f, indent=1, sort_keys=True)
    os.replace(tmp, path)


def load_interrupt_record(jid, how):
    """The saved record for this job and mode, or None when there is none, it is unreadable or it is for another mode."""
    try:
        with open(interrupt_record_path(jid), encoding='utf-8') as f:
            rec = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(rec, dict) or rec.get('job') != jid or rec.get('how') != how or not rec.get('node') \
            or not isinstance(rec.get('at'), (int, float)):
        return None
    return rec


def finished_interrupt_record(jid):
    """The saved record of a cut of this job that really happened (not one only planned), or None. A second cut
    would overwrite it, and one that fails to come back would then make a good first test impossible to check."""
    try:
        with open(interrupt_record_path(jid), encoding='utf-8') as f:
            rec = json.load(f)
    except (OSError, ValueError):
        return None
    return rec if isinstance(rec, dict) and not rec.get('planned') else None


def interrupt_cluster_name(p):
    """The cluster file that drives the node. A file may be shared or have its own name, but on a computer whose files are
    named after the nodes (`gcs-cent1.env`) only the node's own name exists: use it then. Never invent a copy."""
    d = wake.W.clusters_dir()
    if os.path.exists(os.path.join(d, p['cluster'] + '.env')) or not os.path.exists(os.path.join(d, p['node'] + '.env')):
        return p['cluster']
    return p['node']


def interrupt_cmd(store, a, now):
    """`interrupt`: preview (default), do it (--yes), or check the results afterwards (--check)."""
    job = store.get(a.id)
    if job is None:
        sys.exit(f'error: no job {a.id}, or it cannot be read')
    if a.baseline and not a.check:
        print('--baseline is used only with --check', file=sys.stderr)
        return 2
    if a.check:
        return interrupt_check(store, job, a.how, a.baseline)
    try:
        p = INT.plan(job, a.how, store.nodes(), now, FRESH_SEC, J.work_of, J.copies_results)
    except INT.Refused as e:
        print(f'{a.id}: will not interrupt:\n  ' + '\n  '.join(e.reasons), file=sys.stderr)
        return 2
    p = dict(p, cluster=interrupt_cluster_name(p))
    if not a.yes:
        print(INT.preview(p))
        return 0
    if finished_interrupt_record(a.id):
        print(f'{a.id}: nothing was done: this job was already interrupted once '
              f'({interrupt_record_path(a.id)}). One cut per job; start a new job for another test.', file=sys.stderr)
        return 2
    try:
        done = INT.execute(p, wake.W.ops, wake.W.s3_read, wake.start_node, save=save_interrupt_record)
    except INT.Refused as e:
        print(f'{a.id}: nothing was done:\n  ' + '\n  '.join(e.reasons), file=sys.stderr)
        return 2
    print(f'{a.id}: interrupted {p["node"]} ({a.how}); back after {done["seconds"]} s. '
          f'When the job ends: job.py interrupt {a.id} --how {a.how} --check')
    return 0


def answer_check(folders):
    """Run analysis/check_test_run.py on the run folders: (return code, output, summary, note lines)."""
    checker = os.path.join(REPO_ROOT, 'analysis', 'check_test_run.py')
    r = subprocess.run([sys.executable, checker] + [x for d in folders for x in ('--run-dir', d)],
                       capture_output=True, text=True, check=False)
    try:
        summary, _ = json.JSONDecoder().raw_decode(r.stdout[r.stdout.index('{'):])
    except ValueError:
        summary = {}
    notes = [x for x in r.stdout.splitlines() if x.startswith('note:')]
    return r.returncode, (r.stdout + r.stderr).strip(), summary, notes


def run_cells(folders):
    """The cells the run folders cover, from their run.json files; None if one cannot be read."""
    cells = set()
    for d in folders:
        try:
            with open(os.path.join(d, 'run.json'), encoding='utf-8') as f:
                cells |= {tuple(c) for c in json.load(f)['cells']}
        except (OSError, ValueError, KeyError, TypeError):
            return None
    return cells


def baseline_notes(store, base_id, job, folders):
    """The checker's notes on a clean run of the same cells on the same pin: (notes, None), or (None, why not).
    Notes that a run with no cut also prints cannot have been caused by the cut."""
    base = store.get(base_id)
    if base is None:
        return None, f'no job {base_id}, or it cannot be read'
    if base['id'] == job['id']:
        return None, 'it is the interrupted job itself'
    if base.get('state') == 'on':
        return None, f'{base_id} is still on'
    if base.get('proof') or base.get('program') or J.work_of(base) != 'search':
        return None, f'{base_id} is not a search test job'
    if (base.get('pin') or '') != (job.get('pin') or '') or not base.get('pin'):
        return None, (f'{base_id} ran on another pin ({str(base.get("pin") or "none")[:8]}), not this job\'s '
                      f'({str(job.get("pin") or "none")[:8]})')
    if finished_interrupt_record(base_id):
        return None, f'{base_id} was interrupted itself ({interrupt_record_path(base_id)})'
    base_folders = collect(store, base)
    if not base_folders:
        return None, f'no node has copied anything for {base_id}'
    mine, theirs = run_cells(folders), run_cells(base_folders)
    if mine is None or theirs is None:
        return None, 'the cells of one of the runs cannot be read from run.json'
    if mine != theirs:
        return None, f'{base_id} covers other cells ({len(theirs)}, this job {len(mine)})'
    rc, _, _, notes = answer_check(base_folders)
    if rc != 0:
        return None, f'check_test_run.py fails on {base_id} itself'
    return notes, None


def interrupt_check(store, job, how, baseline=None):
    """After the job ended: copy the results and check the interruption really happened, the restarted node ran
    the pinned code, and the answers match the committed ledger for the cells that have a row there.
    baseline: a clean job of the same cells on the same pin; checker notes it shares do not block the check."""
    if job.get('state') == 'on':
        print(f'{job["id"]}: the job is still on; check it after it ends', file=sys.stderr)
        return 2
    cut = load_interrupt_record(job['id'], how)
    if cut is None:
        print(f'{job["id"]}: there is no record of an `{how}` interruption of this job on this computer '
              f'({interrupt_record_path(job["id"])}), so nothing can be checked: a plain restart of the worker would look the same',
              file=sys.stderr)
        return 2
    if cut.get('planned'):
        print(f'{job["id"]}: the record was only planned: the cloud command did not finish, or its result was not saved; '
              'look at the machine with job.py fleet --live. Nothing can be checked.', file=sys.stderr)
        return 2
    if cut.get('pin') != (job.get('pin') or ''):
        print(f'{job["id"]}: the record was made for another pin ({str(cut.get("pin"))[:8]}), not this job\'s '
              f'({str(job.get("pin") or "none")[:8]}); nothing can be checked', file=sys.stderr)
        return 2
    if 'new_boot' not in cut:
        print(f'{job["id"]}: the record shows the machine was cut but never seen back on a new boot; '
              'the run is not a finished interruption test', file=sys.stderr)
    folders = collect(store, job)
    if not folders:
        print(f'{job["id"]}: no node has copied anything, so nothing can be checked')
        return 1
    ok = 'new_boot' in cut
    if not any(os.path.basename(os.path.normpath(d)) == cut['node'] for d in folders):
        ok = False
        print(f'FAIL  no run folder from {cut["node"]}, the node that was interrupted')
    for d in folders:
        print(f'\n{d}')
        for name, good, detail in INT.check_folder(d, job.get('pin') or '', cut):
            ok = ok and good
            print(f'  {"PASS" if good else "FAIL"}  {name}: {detail}')
    rc, output, summary, notes = answer_check(folders)
    compared, skipped = summary.get('compared_with_ledger'), summary.get('not_compared') or []
    print(f'\ncheck_test_run.py: {"PASS" if rc == 0 else "FAIL"}; cells compared with the ledger: '
          f'{compared if compared is not None else "unknown"}; finished but not compared (no ledger row): {len(skipped)}')
    for x in notes:
        print(x)
    if rc != 0:
        ok = False
        print(output[-1500:])
    elif notes and baseline:
        known, why = baseline_notes(store, baseline, job, folders)
        if known is None:
            ok = False
            print(f'NOT CONFIRMED: the notes above could not be compared with {baseline}: {why}.')
        elif sorted(known) == sorted(notes):
            print(f'PASS  the {len(notes)} notes above are the same as on the clean run {baseline} '
                  '(same pin, same cells, no cut), so the cut did not cause them')
        else:
            ok = False
            print(f'NOT CONFIRMED: the notes differ from the clean run {baseline}:')
            for x in sorted(set(notes) - set(known)):
                print(f'  only here:     {x}')
            for x in sorted(set(known) - set(notes)):
                print(f'  only in {baseline}: {x}')
    elif notes:
        ok = False
        print('NOT CONFIRMED: the checker left the notes above (for example survivors the ledger lists that this run '
              'does not), so the answers are not fully confirmed. Look at them before trusting this run, '
              'or compare them with a clean run of the same cells on the same pin (--baseline <job>).')
    elif not compared:
        ok = False
        print('NOT CHECKED: no cell was compared with the ledger, so the answers are not confirmed. '
              'Use cells that the ledger has rows for.')
    if how == INT.ABRUPT:
        rows, why = [], None
        for d in folders:
            found, why_here = INT.lease_check(d, cut)
            rows += found
            why = why or why_here
        for name, good, detail in rows:
            ok = ok and good
            print(f'{"PASS" if good else "FAIL"}  {name}' + (f': {detail}' if detail else ''))
        if not rows:
            print(f'NOT CHECKED: that a cell was taken back only after its old lease ran out: {why or "no folder from the interrupted node"}.')
    print(f'{job["id"]}: ' + ('every check here passed' if ok else 'a check FAILED or could not be made'))
    return 0 if ok else 1


# ---- following a job, and its results ----------------------------------------
def runs_dir():
    return os.environ.get('TEST_RUNS_DIR') or os.path.expanduser('~/pisot-test-runs')


def is_check_job(job):
    """True for certificate checks and rechecks (both historical v: 1 fields and program presets)."""
    if job.get('certs') or job.get('recheck'):
        return True
    prog = job.get('program') or []
    return bool(prog) and os.path.basename(prog[0]) in ('certcheck_run.py', 'recheck_run.py')


def collect(store, job):
    """Copy what the nodes sent for the job into <runs_dir>/<id>/. Returns the run folders,
    one per node (or [dest] for a program job without copy=True), [] if there is nothing."""
    jid = job['id']
    if job['proof']:
        raise J.BadJob(f'{jid} is a proof job: its results are in the proof queue')
    node_results = not job['program'] or bool(job.get('copy'))
    if not job['program'] and not J.copies_results(job):
        raise J.BadJob(f'{jid} does not copy its results: they are on the nodes that ran it'
                       + ('' if job['state'] == 'done' else
                          f'. "start {jid} --copy-results" makes the nodes copy them from now on'))
    dest = os.path.join(runs_dir(), jid)
    src = J.results_of(store.uri, jid) if node_results else J.test_queue(store.uri, jid)
    aws = shutil.which('aws')
    if not aws:
        raise J.BadJob('the aws command is needed to copy results; it was not found')
    os.makedirs(dest, exist_ok=True)
    for d, _, files in os.walk(dest):       # never judge by a verdict left from an earlier copy
        for name in {'recheck_result.json', 'stages.json'} & set(files) if node_results else ():
            os.remove(os.path.join(d, name))
    # --exact-timestamps: without it a newer file of the same size is not fetched again.
    p = subprocess.run([aws, 's3', 'sync', src, dest, '--exact-timestamps', '--only-show-errors', '--no-progress'],
                       capture_output=True, text=True, check=False)
    if p.returncode != 0:
        raise J.S3Transient(f'could not copy {src}: {(p.stderr or p.stdout).strip()[-300:]}')
    if not node_results:
        return [dest] if os.listdir(dest) else []
    return sorted(e.path for e in os.scandir(dest) if e.is_dir() and os.listdir(e.path))


def passed(folder):
    """True or False when the run gave a verdict (a recheck, a certificate check), else None."""
    for name, read in (('recheck_result.json', lambda d: bool(d.get('passed'))),
                       ('stages.json', lambda d: {'passed': True, 'FAILED': False}.get(d.get('result')))):
        try:
            with open(os.path.join(folder, name)) as f:
                return read(json.load(f))
        except (OSError, ValueError, AttributeError):
            pass
    return None


def missing_nodes(store, job, folders):
    """The nodes that ran the job but have no run folder in the copy. A node uploads its run folder a few
    seconds after the job is marked done, so a copy made at once can miss it. [] for a program job (one folder,
    not one per node) and when the list of nodes cannot be read: not knowing is not a warning."""
    if job['program'] and not job.get('copy'):
        return []
    finder = getattr(store, 'job_nodes', None)          # a stand-in store in a test may not have it
    if finder is None:
        return []
    try:
        ran = finder(job['id'])
    except J.S3Transient:
        return []
    have = {os.path.basename(d) for d in folders}
    return [n for n in ran if n not in have]


def show_results(store, job):
    """Copy the results and print the reports. Returns False if a check did not pass, or if
    the job is a check and its verdict is not here: no answer is never a pass. Also False when a node
    that ran the job has no folder in the copy yet (it may still be uploading: copy again)."""
    folders = collect(store, job)
    check = is_check_job(job)
    if not folders:
        print(f'{job["id"]}: no node has copied anything' + (', so there is no verdict' if check else ''))
        return not check
    for d in folders:
        try:
            with open(os.path.join(d, 'report.md')) as f:
                print('\n' + f.read())
        except OSError:
            pass
    print(f'{job["id"]}: results copied to {", ".join(folders)}')
    missing = missing_nodes(store, job, folders)
    for n in missing:
        print(f'{job["id"]}: {n} ran this job but nothing from it is here yet; it may still be uploading, '
              f'so run "results {job["id"]}" again in 30 s')
    if J.work_of(job) == 'search':
        print('Check them: python3 analysis/check_test_run.py ' + ' '.join(f'--run-dir {d}' for d in folders))
    verdicts = {d: passed(d) for d in folders}
    for d, v in verdicts.items():
        if v is False:
            print(f'{job["id"]}: the check DID NOT PASS or did not finish; see {os.path.join(d, "report.md")}')
        elif v is None and check:
            print(f'{job["id"]}: there is NO VERDICT in {d}: the check was stopped, or its files are not all here')
    return not missing and all(v is True or (v is None and not check) for v in verdicts.values())


def who_gave_up(store, job, nodes, now, scope=None):
    """({node: why}, over). The nodes that will not try the job again, also those that have
    powered off since, and whether that is every node that could take it."""
    owner, affinity = J.job_scope(store, job, nodes) if scope is None else scope
    may = {n: r for n, r in nodes.items() if not J.node_scope_reason(job, n, owner, affinity)}
    gave_up = {n: why for n, r in may.items() if (why := J.reported_refusal(job, r))}
    restricted = {owner} if owner else set(job['nodes'] or affinity or ())
    if not restricted:
        restricted = {n for n, r in may.items() if now - r.get('ts', 0) < FRESH_SEC}
    return gave_up, bool(restricted) and restricted <= gave_up.keys()


def wait(store, a, sleep=time.sleep, clock=time.time):
    """Print progress until the job is over. Returns 0 if it finished and no check failed."""
    last, seen, nobody_since = None, False, None
    while True:
        stranded = False
        try:
            job, nodes = store.get(a.id), store.nodes()
            scope = J.job_scope(store, job, nodes) if job else (None, None)
        except J.S3Transient as e:
            job = nodes = None
            line = f'the job list cannot be read just now ({e})'
        if nodes is not None and job is None:
            if not seen:
                sys.exit(f'error: no job {a.id}, or it cannot be read')
            nodes, line = None, 'the job cannot be read just now'      # one failed read is not an answer
        if nodes is not None:
            seen, now = True, clock()
            eligible = able_reports(job, nodes, scope)
            fresh = {n: r for n, r in nodes.items() if now - r.get('ts', 0) < FRESH_SEC
                     and not J.node_scope_reason(job, n, *scope)}
            gave_up, nobody_left = who_gave_up(store, job, nodes, now, scope=scope)
            on = []
            short = []
            for n, r in sorted(fresh.items()):
                if J.reported_running(job, r):
                    p = r.get('progress')
                    on.append(n + (f' {p[0]}/{p[1]}' if p and p[1] else ''))
                elif (r.get('skipped_disk') or {}).get(a.id):
                    short.append(f'{n}: {r["skipped_disk"][a.id]}')
            idle_msg = 'no node is working on it' + (f' (too little disk on {"; ".join(short)})' if short else '')
            nobody_on = job['state'] == 'on' and not on and not nobody_left and not awake_for((), eligible, now)
            nobody_since = (nobody_since or now) if nobody_on else None
            if nobody_on:
                idle_msg = ('no node that may take it is on, and nothing starts one by itself '
                            f'(job.py wake {a.id} --wake auto)')
            line = f'{job["state"]}: ' + (', '.join(on) or idle_msg)
            # A node reports its next step only after it has copied its results.
            over = (job['state'] != 'on' and not on) or (nobody_left and not on)
            stranded = nobody_since is not None and now - nobody_since >= NOBODY_ON_SEC
            over = over or stranded
        if line != last:
            print(f'{time.strftime("%H:%M:%S")} {a.id}: {line}', flush=True)
            last = line
        if nodes is not None and over:
            break
        sleep(a.poll)
    if job['state'] == 'on' and stranded:
        print(f'{a.id}: no node that may take it has been on for {NOBODY_ON_SEC // 60} min; stopped waiting. '
              f'It is still on: job.py wake {a.id} --wake auto starts a node for it (it shows the cost first)')
        return 1
    for n, why in sorted(gave_up.items()):
        print(f'{a.id}: given up by {n}: {why}')
    for n in sorted(n for n, r in nodes.items() if a.id in (r.get('not_copied') or [])):
        print(f'{a.id}: {n} could not copy its run folder to S3; it is still on that node')
    ok = True
    if job['program'] or J.copies_results(job):
        ok = show_results(store, job)
    if job['state'] != 'done':
        print(f'{a.id}: it ended before it was complete')
        return 1
    print(f'{a.id}: complete')
    return 0 if ok else 1


def iso_utc(ts):
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(ts))


def status_notes(job, jobs, reports, data, now, scope=(None, None)):
    """For `job.py show`: where the job has run and since when (the node's own note, not the job's creation
    time), what a node reports about it now, and for a waiting job what each node it may use is busy with
    and which waiting jobs come before it. The queue part is a guide: the nodes decide.
    jobs: {id: job}; reports: node reports; data: {node: note} from store.data_of."""
    out = {}
    ran = {}
    for node, r in sorted(data.items()):
        row = {'first_started': iso_utc(r['first_ts']) if r.get('first_ts') else None,
               'last_noted': iso_utc(r['last_ts']) if r.get('last_ts') else None, 'state': r.get('state')}
        if r.get('outcome'):
            row['outcome'] = r['outcome']
        ran[node] = {k: v for k, v in row.items() if v}
    if ran:
        out['ran_on'] = ran
    fresh = {n: r for n, r in reports.items() if now - r.get('ts', 0) < FRESH_SEC}
    working = {n: {k: r[k] for k in ('progress', 'snapshots', 'code') if r.get(k) is not None}
               for n, r in sorted(fresh.items()) if J.reported_running(job, r)}
    refusals = {n: why for n, r in sorted(reports.items())
                if not J.node_scope_reason(job, n, *scope) and (why := J.reported_refusal(job, r))}
    if refusals:
        out['given_up'] = refusals
    if working:
        out['running_on'] = working
    elif job['state'] == 'on':
        nodes = able_reports(job, fresh, scope)
        taken = {r.get('job') for r in fresh.values()}
        ahead = sorted((j for j in jobs.values()
                        if j['id'] != job['id'] and j['state'] == 'on' and J.order(j) < J.order(job)
                        and j['id'] not in taken
                        and (not j['nodes'] or not job['nodes'] or set(j['nodes']) & set(job['nodes']))),
                       key=J.order)
        _, terminal = who_gave_up(None, job, reports, now, scope)
        if terminal:
            out['blocked'] = {n: J.refusal_status(why) for n, why in refusals.items()}
        else:
            out['waiting'] = {'nodes': {n: fresh[n].get('job') or fresh[n].get('state', '?') for n in nodes},
                              'waiting_jobs_ahead': [j['id'] for j in ahead]}
    return out


def disk_text(job, nodes):
    """' disk: about 400 GB, measured 310 GB on aws-east1' for the list, or ''."""
    grew = J.disk_growth(job['id'], nodes)
    if not job['disk_gb'] and not grew:
        return ''
    return ' disk: ' + (f'about {job["disk_gb"]} GB' if job['disk_gb'] else 'no estimate') \
        + (f', grew {grew[0]:g} GB on {grew[1]}' if grew else '')


def listing(jobs, bad, nodes, now, everything=False):
    out = []
    rows = [j for j in sorted(jobs.values(), key=J.order) if everything or j['state'] != 'done']
    for state in ('on', 'stopped', 'done'):
        for j in (j for j in rows if j['state'] == state):
            t = J.work_of(j) if j['t_min'] is None else \
                f't={j["t_min"]}' + (f'-{j["t_max"]}' if j['t_max'] != j['t_min'] else '')
            on = sorted(n for n, r in nodes.items() if J.reported_running(j, r) and now - r.get('ts', 0) < FRESH_SEC)
            gave_up = sorted(n for n, r in nodes.items() if J.reported_refusal(j, r))
            out.append(f'{state:<8} {"PROOF" if j["proof"] else "test":<6} {j["id"]:<28} {t:<9} '
                       f'priority {j["priority"]:<4}'
                       + (f' {len(j["cells"])} cell(s) only' if j['cells'] else '')
                       + (f' on {", ".join(on)}' if on else ' waiting' if state == 'on' else '')
                       + (f' only for {", ".join(j["nodes"])}' if j['nodes'] else '')
                       + (f' same node as {j["same_node_as"]}' if j.get('same_node_as') else '')
                       + (f' GIVEN UP by {", ".join(gave_up)}' if gave_up else '')
                       + (f' at most ${j["budget_usd"]:g} a node' if j['budget_usd'] else '')
                       + disk_text(j, nodes))
    out += [f'refused  {name}: {why}' for name, why in sorted(bad.items())]
    hidden = sum(j['state'] == 'done' for j in jobs.values())
    if not out:
        out.append('no jobs')
    if hidden and not everything:
        out.append(f'({hidden} done; --all shows them)')
    out += ['', 'nodes']
    for name, r in sorted(nodes.items()):
        age = now - r.get('ts', 0)
        doing = r.get('job') or r.get('state', '?')
        out.append(f'  {name:<16} ' + (doing if age < FRESH_SEC else f'silent (last: {doing})')
                   + f', {ago(r.get("ts"), now)} ago'
                   + (f', disk {r["disk_free_gb"]:g} of {r["disk_total_gb"]:g} GB free'
                      if r.get('disk_free_gb') is not None and r.get('disk_total_gb') is not None else '')
                   + (f', code {r["code"]}' if r.get('code') else ''))
        out += [f'    gave up {j}: {why}' for j, why in sorted((r.get('given_up') or {}).items())]
        out += [f'    skipped {j}: too little disk ({why})'
                for j, why in sorted((r.get('skipped_disk') or {}).items())]
        out += [f'    cannot read job {j}: {why}' for j, why in sorted((r.get('refused') or {}).items()) if j not in bad]
        out += [f'    could not copy the results of {j} to S3; they are on the node'
                for j in sorted(r.get('not_copied') or [])]
    if not nodes:
        out.append('  none has reported yet')
    return '\n'.join(out)


def parser():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--jobs', help='address of the job list, s3://<bucket>/queue/jobs')
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('list', help='jobs and nodes')
    p.add_argument('--all', action='store_true', help='finished jobs too')
    p = sub.add_parser('fleet', help='read-only status, cores, CPU, disk, price and budget of every configured node')
    p.add_argument('--json', action='store_true', help='emit structured JSON')
    p.add_argument('--live', action='store_true', help='bypass cached status_fleet.json and query clouds directly')
    p = sub.add_parser('status', help='fast combined view of fleet nodes and queued jobs (~0.7 s, no credentials)')
    p.add_argument('--json', action='store_true', help='emit structured JSON')
    p.add_argument('--all', action='store_true', help='include recent done jobs')
    p.add_argument('--live', action='store_true', help='bypass cached HTTPS feeds and query live sources')
    p = sub.add_parser('start', help='add a job, start it again, or change its priority')
    p.add_argument('id')
    p.add_argument('--t', type=t_range, help='what to search: 9 or 12-13')
    p.add_argument('--cells', nargs='+', action='append', metavar='CELL',
                   help='only these cells: B13.1.7 is case B, t=13, delta 1, L=7. '
                        'Without --t the lines come from the cells')
    p.add_argument('--proof', action='store_true', help='counts toward the proof (needs --queue)')
    p.add_argument('--queue', help='the proof queue of a proof job')
    p.add_argument('--priority', type=int, help='higher goes first and interrupts lower (default 0)')
    p.add_argument('--node', action='append', help='only this node may take it (repeat for more)')
    p.add_argument('--alone', action='store_true', help='one node does all of it, for benchmarks')
    p.add_argument('--caps-mode', choices=J.CAPS, help='default certified; none adds the excluded cells')
    p.add_argument('--sub-timeout', type=int, help='seconds before a piece is split (default 120)')
    p.add_argument('--kind', help='dashboard label: smoke, benchmark, verification, eta')
    p.add_argument('--by', help='who started it, for the dashboard')
    p.add_argument('--what', help='a new test: what is going on and why, in plain English')
    p.add_argument('--learn', help='a new test: what we will know afterwards')
    p.add_argument('--series', help='a new test: the larger set of tests it belongs to, or that it stands alone')
    p.add_argument('--pin', metavar='COMMIT|none',
                   help='a new test job: run it from its own checkout of this commit (a commit, short id or branch '
                        'of origin; stored in full), so an update of the nodes cannot change its code. '
                        'Left out: origin/main as this clone last fetched it. none: the node\'s own code, test jobs '
                        'only. A proof job runs only on origin/main (docs/JOBS.md, "Pinned code")')
    p.add_argument('--searcher', help='enum_q.c of this commit')
    p.add_argument('--verifier', help='pisot_solver.py of this commit')
    p.add_argument('--survivors', help='checker run: give the survivors in this file (path in the repository) '
                   'to the verifier, no search; implies --alone. A .csv.gz is read as survivors.csv.gz (docs/TEST_RUNS.md)')
    p.add_argument('--per-cell', type=int, help='checker run: at most this many survivors per cell')
    p.add_argument('--enum-q', type=enum_q, action='append', metavar='ENUM_Q_NAME=VALUE',
                   help='searcher switch, test jobs only')
    p.add_argument('--program', help='a program job: the program (a .py or .sh path in the commit, from '
                   '--workdir) and its arguments, in one quoted string. {out}, {workers}, {pylib} and '
                   '{code} are filled in on the node')
    p.add_argument('--cell-feed', choices=cell_feed.CHOICES,
                   help='a program job must say whether it visits cells (CELL-VISIBLE in AGENTS.md): yes if the '
                   'program writes the dashboard cell feed (stages.json); no if it visits no cells, with '
                   '--cell-feed-reason')
    p.add_argument('--cell-feed-reason', metavar='SENTENCE',
                   help='with --cell-feed no: why the program visits no cells, in one plain sentence; '
                   'it is shown with the job')
    p.add_argument('--items', metavar='FILE.jsonl',
                   help='removed (#818): work-list jobs were removed; use --program and --code')
    p.add_argument('--items-from', metavar='SCRIPT.py ARGS',
                   help='removed (#818): work-list jobs were removed; use --program and --code')
    p.add_argument('--batch', type=int, metavar='N',
                   help='removed (#818): work-list jobs were removed; use --program and --code')
    p.add_argument('--lease-min', type=int, metavar='MIN',
                   help='removed (#818): work-list jobs were removed')
    p.add_argument('--item-concurrency', type=int, metavar='N',
                   help='removed (#818): work-list jobs were removed')
    p.add_argument('--split-depth', type=int, metavar='N',
                   help='removed (#818): work-list jobs were removed')
    p.add_argument('--big-results', choices=['s3'],
                   help='removed (#818): work-list jobs were removed')
    p.add_argument('--code', help='a program job: the commit or branch the program comes from')
    p.add_argument('--workdir', help='a program job: the folder in the commit to run it from')
    p.add_argument('--pip', nargs='+', metavar='NAME==VERSION',
                   help='a program job: packages to install for it, every one pinned (no others are pulled in)')
    p.add_argument('--s3-read', action='store_true',
                   help="give a program job the node's own S3 read access (replaces --set PISOT_TEST_PROGRAM_AWS_KEY=1)")
    p.add_argument('--bundle', metavar='FILE.tar.gz',
                   help='a program job: private input, a tar.gz uploaded for this job only and unpacked on the node '
                        'as {bundle} (for code that must not be in this public repository)')
    p.add_argument('--disk-gb', type=int, metavar='GB',
                   help='roughly how many GB of disk the job adds on a node (output, checkpoints, scratch). '
                        'Nodes with less free space (plus 20% room) skip it; can be corrected later')
    p.add_argument('--memory-gb', type=int, metavar='GB',
                   help='the least memory (GB) a node must have to take the job. Nodes with less, or that do not '
                        'report their memory, skip it; `--wake auto` asks a flex node for at least this much. '
                        'Can be corrected later (docs/JOBS.md, "Memory")')
    p.add_argument('--same-node-as', metavar='JOB_ID',
                   help='run on the node that ran JOB_ID, so large local data does not have to be transferred')
    p.add_argument('--certs', metavar='DIR', help='check a folder of certificates on the node (absolute or ~/...) '
                   'with the Rust checker; needs --node')
    p.add_argument('--recheck', metavar='FOLDER', help='check saved certificates again with the exact checker: '
                   'a folder under $DATA/recheck_inputs on the node; needs --node')
    p.add_argument('--watch-unit', dest='watch', metavar='PATTERN',
                   help='REMOVED (#818): start work inside the harness with --program and --code')
    p.add_argument('--watch-log', metavar='PATH',
                   help='REMOVED (#818): start work inside the harness with --program and --code')
    p.add_argument('--workers', type=int, help='how many cores to use (default: the node\'s own setting)')
    p.add_argument('--set', dest='settings', type=setting, action='append', metavar='PISOT_TEST_NAME=VALUE',
                   help='a test setting (docs/JOBS.md lists them)')
    p.add_argument('--budget', dest='budget_usd', type=float, metavar='USD',
                   help='stop a node\'s work on the job once it has spent this much on it; '
                        'the node goes on to other jobs')
    p.add_argument('--copy-results', action='store_true', help='each node copies its run folder to S3 when the job '
                   'ends or stops, for "wait" and "results" (the default for a new search or checker test job; '
                   'always on for --certs, --recheck and --watch-unit)')
    p.add_argument('--no-copy-results', action='store_true', help='keep the run folder on the node only (the default '
                   'for proof jobs, program jobs and jobs with --disk-gb or --big-results)')
    p.add_argument('--snapshot-min', type=int, metavar='MIN', help='with --copy-results: also copy the run folder to '
                   'S3 every MIN minutes while the job runs, so "results" shows partial output (default: only at the end)')
    p.add_argument('--note', help='free text, 200 characters')
    p.add_argument('--wake', type=wake.count_arg, metavar='N|auto',
                   help='then start nodes for it (docs/JOBS.md): N nodes, or auto to let the system pick the node '
                        '(one that is up already, else the cheapest that fits) without asking which')
    p.add_argument('--yes', action='store_true', help='with --wake: do not ask before starting')
    p.add_argument('--prefer', type=wake.count_prefer, default=wake.CHEAPEST, metavar='cheapest|fastest',
                   help='with --wake: which stopped node to start first. cheapest (the default) for ordinary work; '
                        'fastest (most cores) for a clearly one-off test, where waiting costs more than the dollars. '
                        'A node that is up already is still used first')
    p.add_argument('--expedite', action='store_true',
                   help='for a job that uses the DynamoDB piece queue: do not wait for the hot table; it may heat the '
                        'second table, which costs one more lowering. It also means --prefer fastest. Stored in the job')
    p.add_argument('--table', metavar='auto|NAME',
                   help='which DynamoDB piece table the job uses: auto (the table pool picks), or a table name. '
                        'Left out, the node\'s own setting applies, as before. Cannot be changed once the job exists')
    p.add_argument('--pick-only', action='store_true',
                   help='write nothing and start nothing: check the job and say which node the system would '
                        'pick for it (like --wake auto --dry-run, but the job is not queued)')
    p.add_argument('--queue-only', action='store_true',
                   help='add or start the job without --wake even when no node that may take it is on, so it '
                        'waits until a node is started; without this, start refuses such a job (docs/JOBS.md)')
    p.add_argument('--dry-run', action='store_true',
                   help='check the job and say what would happen, and write nothing; with --wake the job is '
                        'still written, and only the start of nodes is a dry run')
    p.add_argument('--retry', action='store_true', help='let nodes that gave up on it try again')
    p.add_argument('--same-code', action='store_true',
                   help='refuse to queue the job when the nodes that report now run different commits (a node on '
                        'other code has every piece refused); off by default')
    p = sub.add_parser('wake', help='start nodes for a job that is queued')
    p.add_argument('id')
    p.add_argument('--wake', type=wake.count_arg, default=1, metavar='N|auto',
                   help='how many nodes (default 1), or auto: the system picks the node')
    p.add_argument('--yes', action='store_true')
    p.add_argument('--prefer', type=wake.count_prefer, default=wake.CHEAPEST, metavar='cheapest|fastest',
                   help='which stopped node to start first (see start --prefer); default cheapest')
    p.add_argument('--dry-run', action='store_true')
    p = sub.add_parser('where', help='which node holds the data of a job (so a follow-up can run there)')
    p.add_argument('id')
    p.add_argument('--json', action='store_true', help='emit structured JSON')
    p = sub.add_parser('disks', help="report only: a flex node's kept disks, and whether each is safe to delete "
                                     '(never deletes anything)')
    p.add_argument('cluster', help='the flex Oracle cluster, e.g. oci-flex-1')
    p = sub.add_parser('interrupt', help='cut the power to the Spot machine of a pinned test job and bring it back '
                                         '(docs/JOBS.md, "Interrupting a machine"); Google Cloud only')
    p.add_argument('id')
    p.add_argument('--how', choices=INT.HOWS, required=True,
                   help='notice: a shutdown request, as before a reclaim; abrupt: a power cut')
    p.add_argument('--yes', action='store_true', help='do it; without this, only print what would happen')
    p.add_argument('--check', action='store_true',
                   help='after the job ended: copy its results and check the cut, the pinned code and the answers (needs the saved record on this computer)')
    p.add_argument('--baseline', metavar='JOB',
                   help='with --check: a finished job of the same cells on the same pin, with no cut; '
                        'checker notes that it prints too do not block the check')
    p = sub.add_parser('stop', help='nodes save their place and move on')
    p.add_argument('id')
    p = sub.add_parser('show', help='everything about one job')
    p.add_argument('id')
    p = sub.add_parser('wait', help='progress until the job is over, then its results and report')
    p.add_argument('id')
    p.add_argument('--poll', type=float, default=5, metavar='SEC', help='how often to look (default 5; nodes read the job list every 5 s)')
    p = sub.add_parser('results', help='copy the results the nodes have sent so far, and print the reports')
    p.add_argument('id')
    p = sub.add_parser('release', help='let another node take an --alone job (its progress stays behind)')
    p.add_argument('id')
    p = sub.add_parser('config', help='change a few node settings from the bucket, with no node touched (docs/LIVE_SETTINGS.md)')
    p.add_argument('action', choices=('show', 'set', 'clear'))
    p.add_argument('words', nargs='*', metavar='NAME[=VALUE]', help='set: NAME=VALUE; clear: NAME')
    p.add_argument('--node', help='only this node (its file wins over the fleet\'s); default: every node')
    p.add_argument('--all', action='store_true', help='clear: everything in this file')
    p.add_argument('--every-node', action='store_true', help='set: allow PISOT_BUDGET_USD without --node (every node gets that cap)')
    p.add_argument('--force', action='store_true', help='--node: allow a name that has not reported yet')
    p.add_argument('--note', default='', help='set or clear: why, kept in the file')
    p.add_argument('--by', help='who asked, for the notice')
    p.add_argument('--json', action='store_true', help='show: structured JSON')
    # Intent-named recipes: thin front-ends over standard `job.py start` (no new job types).
    p = sub.add_parser('measure-cut', help='try a candidate cut on reference cells (default $2 budget)')
    p.add_argument('id')
    p.add_argument('--searcher', required=True, help='enum_q.c of this commit')
    p.add_argument('--verifier', help='pisot_solver.py of this commit')
    p.add_argument('--enum-q', action='append', metavar='ENUM_Q_NAME=VALUE')
    p.add_argument('--profile', choices=('default', 'b1', 'b1-heavy'), default='default')
    p.add_argument('--cells', nargs='+', action='append', metavar='CELL')
    p.add_argument('--alone', action='store_true')
    p.add_argument('--budget', type=float, default=2.0, metavar='USD')
    p.add_argument('--pick-only', action='store_true')
    p.add_argument('--queue-only', action='store_true')
    p.add_argument('--wake', type=wake.count_arg, metavar='N|auto')
    p.add_argument('--yes', action='store_true')
    p.add_argument('--dry-run', action='store_true')
    p.add_argument('--by')
    p.add_argument('--priority', type=int, default=0)
    p.add_argument('--what', required=True)
    p.add_argument('--learn', required=True)
    p.add_argument('--series', required=True)
    p = sub.add_parser('check-parity', help='check a searcher against the ledger on t=9 or named cells (default $1 budget)')
    p.add_argument('id')
    p.add_argument('--searcher', required=True, help='enum_q.c of this commit')
    p.add_argument('--verifier', help='pisot_solver.py of this commit')
    p.add_argument('--t', type=t_range, default=(9, 9), help='line or range (default 9)')
    p.add_argument('--cells', nargs='+', action='append', metavar='CELL')
    p.add_argument('--enum-q', action='append', metavar='ENUM_Q_NAME=VALUE')
    p.add_argument('--alone', action='store_true')
    p.add_argument('--budget', type=float, default=1.0, metavar='USD')
    p.add_argument('--pick-only', action='store_true')
    p.add_argument('--queue-only', action='store_true')
    p.add_argument('--wake', type=wake.count_arg, metavar='N|auto')
    p.add_argument('--yes', action='store_true')
    p.add_argument('--dry-run', action='store_true')
    p.add_argument('--by')
    p.add_argument('--priority', type=int, default=0)
    p.add_argument('--what', required=True)
    p.add_argument('--learn', required=True)
    p.add_argument('--series', required=True)
    p = sub.add_parser('estimate-cost', help='estimate runtime/cost on an open row t=14..17 (default $2 budget)')
    p.add_argument('id')
    p.add_argument('--t', type=t_range, required=True, help='target row (14..17)')
    p.add_argument('--cells', nargs='+', action='append', metavar='CELL')
    p.add_argument('--budget', type=float, default=2.0, metavar='USD')
    p.add_argument('--pick-only', action='store_true')
    p.add_argument('--queue-only', action='store_true')
    p.add_argument('--wake', type=wake.count_arg, metavar='N|auto')
    p.add_argument('--yes', action='store_true')
    p.add_argument('--dry-run', action='store_true')
    p.add_argument('--by')
    p.add_argument('--priority', type=int, default=0)
    p.add_argument('--what', required=True)
    p.add_argument('--learn', required=True)
    p.add_argument('--series', required=True)
    return ap


def resolve_fleet(a, now, pre_fleet=None):
    """Fast-first fleet resolution: fresh status_fleet.json -> live clouds -> status_orchestrator.json -> stale."""
    stale_rows, stale_meta = [], None
    if not a.live:
        rows, meta = pre_fleet if pre_fleet is not None else wake.fleet_from_status(wake.fleet_status_url(), now=now)
        if rows and not meta['stale']:
            return rows, meta
        if rows and meta['stale']:
            stale_rows, stale_meta = rows, meta
            print(f"note: status_fleet.json is stale ({meta['check_age_sec']} s old); falling back to live check",
                  file=sys.stderr)
    reports, uri, store = {}, '', None
    try:
        uri = jobs_uri(a.jobs)
        store = J.JobStore(uri, cache_dir=J.default_cache_dir())
        reports = store.nodes()
    except (SystemExit, J.BadJob, J.S3Transient, RuntimeError):
        pass
    rows = wake.fleet_snapshot(reports=reports, store=store)
    if rows:
        return rows, {'source': 'live', 'stale': False, 'age_sec': 0, 'check_age_sec': 0,
                      'includes_local': any(r.get('provider') == 'local' for r in rows)}
    if stale_rows:
        return stale_rows, stale_meta
    orch_uri = wake.orchestrator_status_uri(uri) or f'{wake.public_status_base()}/status_orchestrator.json'
    rows = wake.orchestrator_fleet(orch_uri, reports=reports, now=now)
    if rows:
        age = rows[0].get('feed_age_sec')
        return rows, {'source': 'orchestrator', 'stale': bool(age is not None and age > wake.STATUS_STALE_SEC),
                      'age_sec': age, 'check_age_sec': age, 'includes_local': False}
    return [], {'source': 'none', 'stale': False, 'age_sec': None, 'check_age_sec': None, 'includes_local': False}


BEHIND_REFRESH_SEC = 3600   # `git fetch` for the behind-main check at most this often


def behind_main_note(repo=REPO, now=None, env=None, run=subprocess.run):
    """One warning line when this checkout is behind origin/main, else ''.

    Agents read node state, instructions (AGENTS.md) and these very tools from the checkout they stand in.
    A checkout behind main can be missing a rule or a command (a 36-commit-old one once hid FLEET-STATUS).
    It uses the last fetch, and runs `git fetch origin main` itself when its own stamp is over an hour old,
    so nobody has to. It says nothing when it cannot tell (not a git checkout, no origin/main, no network).
    PISOT_NO_BEHIND_CHECK=1 turns it off (the tests do).
    """
    env = os.environ if env is None else env
    if env.get('PISOT_NO_BEHIND_CHECK'):
        return ''
    now = time.time() if now is None else now

    def git(*args, timeout=5):
        try:
            r = run(['git', '-C', repo, *args], capture_output=True, text=True, timeout=timeout)
        except (OSError, subprocess.SubprocessError):
            return None
        return r.stdout.strip() if r.returncode == 0 else None

    stamp = git('rev-parse', '--git-path', 'pisot_behind_check')
    if stamp is None:
        return ''
    stamp = stamp if os.path.isabs(stamp) else os.path.join(repo, stamp)
    try:
        last = os.path.getmtime(stamp)
    except OSError:
        last = 0
    if now - last > BEHIND_REFRESH_SEC:
        git('fetch', '--quiet', 'origin', 'main', timeout=20)
        try:                                   # stamped after a failure too, so offline runs do not wait every time
            with open(stamp, 'w') as f:
                f.write(str(int(now)))
        except OSError:
            pass
    behind = git('rev-list', '--count', 'HEAD..origin/main')
    if not behind or not behind.isdigit() or int(behind) == 0:
        return ''
    n = int(behind)
    return (f"WARNING: this checkout is {n} commit{'s' if n != 1 else ''} behind origin/main, so its AGENTS.md and "
            "tools may be out of date. Run 'git fetch', then read 'git show origin/main:AGENTS.md' "
            "before you propose or run anything.")


def fleet_header(meta):
    """The first line of `job.py fleet`: where the node list came from and how old it is."""
    src = meta.get('source') or 'none'
    age = meta.get('check_age_sec')
    how = {'live': 'live cloud query through the cluster files, this machine only',
           'orchestrator': 'orchestrator feed',
           'status_fleet': 'orchestrator feed (status_fleet.json)'}.get(src, src)
    when = 'just now' if src == 'live' else (f'checked {age} s ago' if age is not None else 'age unknown')
    stale = ' - STALE, do not trust it' if meta.get('stale') else ''
    return f'== Fleet (source: {how}; {when}){stale}'


def format_jobs_summary(doc, meta, everything=False):
    counts = doc.get('counts') or {}
    age = meta.get('age_sec')
    head = (f"== Jobs (source: status_jobs.json, updated {age} s ago; "
            f"{counts.get('on', 0)} on, {counts.get('stopped', 0)} stopped, {counts.get('done', 0)} done)")
    out = [head]
    if meta.get('stale'):
        out.append(f"WARNING: STALE JOBS DATA (updated {age} s ago; threshold {wake.STATUS_STALE_SEC} s) "
                   "— run 'job.py list --all' for live S3.")
    shown = 0
    for j in doc.get('jobs') or []:
        st = j.get('state', 'on')
        if st == 'done' and not everything:
            continue
        shown += 1
        kind = 'PROOF' if j.get('proof') else 'test'
        t_min, t_max = j.get('t_min'), j.get('t_max')
        what = (f"t={t_min}" if t_min == t_max else f"t={t_min}-{t_max}") if t_min is not None else (j.get('work') or '-')
        active = j.get('active_nodes') or []
        where = f"on {','.join(active)}" if active else ('waiting' if st == 'on' else st)
        extra = []
        if j.get('nodes'):
            extra.append(f"only for {','.join(j['nodes'])}")
        if j.get('same_node_as'):
            extra.append(f"same node as {j['same_node_as']}")
        if j.get('given_up_nodes'):
            extra.append(f"GIVEN UP by {','.join(j['given_up_nodes'])}")
        if j.get('refusal_status'):
            extra.append(', '.join(f'{n}: {status}' for n, status in j['refusal_status'].items()))
        if j.get('budget_usd'):
            extra.append(f"at most ${j['budget_usd']:.2f}")
        if j.get('disk_gb'):
            extra.append(f"disk: {j['disk_gb']}G")
        if j.get('memory_gb'):
            extra.append(f"memory: {j['memory_gb']}G")
        tail = ('  ' + '  '.join(extra)) if extra else ''
        out.append(f"{st:<8} {kind:<6} {j.get('id', ''):<28} {what:<9} priority {j.get('priority', 0):<4} {where}{tail}")
    if not shown:
        out.append('(no open jobs)')
    if not everything and counts.get('done'):
        out.append(f"({counts['done']} done; --all shows recent {doc.get('done_limit', 20)}, job.py list --all shows all)")
    return '\n'.join(out)


def _flatten_cells(cells_arg):
    if not cells_arg:
        return []
    return [c.strip() for group in cells_arg for part in group for c in part.split(',') if c.strip()]


def _intent_common(a, kind, default_by):
    argv = (['--jobs', a.jobs] if a.jobs else []) + [
        'start', a.id, '--kind', kind, '--by', a.by or default_by,
        '--priority', str(a.priority), '--budget', str(a.budget),
        '--what', a.what, '--learn', a.learn, '--series', a.series,
    ]
    if getattr(a, 'searcher', None):
        argv += ['--searcher', a.searcher]
    if getattr(a, 'verifier', None):
        argv += ['--verifier', a.verifier]
    if getattr(a, 'alone', False):
        argv += ['--alone']
    for kv in getattr(a, 'enum_q', None) or []:
        argv += ['--enum-q', kv]
    if a.pick_only:
        argv += ['--pick-only']
    if getattr(a, 'queue_only', False):
        argv += ['--queue-only']
    if a.wake is not None:
        argv += ['--wake', str(a.wake)]
    if a.yes:
        argv += ['--yes']
    if a.dry_run:
        argv += ['--dry-run']
    return argv


def _intent_argv(a):
    """Build a standard `job.py start` argv and print the pre-launch cost quote for an intent recipe."""
    ops_dir = os.path.dirname(os.path.abspath(__file__))
    if ops_dir not in sys.path:
        sys.path.insert(0, ops_dir)
    import evaluate
    if a.cmd == 'measure-cut':
        cells = evaluate.resolve_cells(a.profile, a.cells, evaluate.REFERENCE)
        print(evaluate.format_quote(evaluate.quote_cost(cells)))
        return _intent_common(a, 'verification', 'measure-cut') + ['--cells', ','.join(cells)]
    if a.cmd == 'check-parity':
        cells = _flatten_cells(a.cells)
        if cells:
            print(evaluate.format_quote(evaluate.quote_cost(cells)))
            return _intent_common(a, 'verification', 'check-parity') + ['--cells', ','.join(cells)]
        lo, hi = a.t
        rows = evaluate.ledger_rows()
        t_cells = [evaluate.cell_of(k) for k in sorted(rows) if lo <= k[1] <= hi]
        print(evaluate.format_quote(evaluate.quote_cost(t_cells, rows=rows)))
        t_arg = str(lo) if lo == hi else f'{lo}-{hi}'
        return _intent_common(a, 'verification', 'check-parity') + ['--t', t_arg]
    # estimate-cost
    lo, hi = a.t
    cells = _flatten_cells(a.cells)
    if cells:
        print(evaluate.format_quote(evaluate.quote_cost(cells)))
        extra = ['--cells', ','.join(cells)]
    else:
        rows = evaluate.ledger_rows()
        t_cells = [evaluate.cell_of(k) for k in sorted(rows) if lo <= k[1] <= hi]
        if t_cells:
            print(evaluate.format_quote(evaluate.quote_cost(t_cells, rows=rows)))
        else:
            print(f'cost quote: no prior ledger timing for t={lo}' + (f'..{hi}' if hi != lo else ''))
        t_arg = str(lo) if lo == hi else f'{lo}-{hi}'
        extra = ['--t', t_arg]
    return _intent_common(a, 'eta', 'estimate-cost') + ['--sub-timeout', '120'] + extra


def main(argv=None):
    a = parser().parse_args(argv)
    if a.cmd in ('measure-cut', 'check-parity', 'estimate-cost'):
        return main(_intent_argv(a))
    if a.cmd == 'start' and any(
        getattr(a, name, None) is not None
        for name in ('items', 'items_from', 'batch', 'lease_min', 'item_concurrency', 'split_depth', 'big_results')
    ):
        sys.exit(f'error: {REMOVED_WORK_LIST_MSG}')
    now = int(time.time())
    if a.cmd == 'start' and a.pick_only:      # the pick is made as for --wake auto; nothing is written or started
        a.dry_run, a.wake = True, a.wake or wake.AUTO
    # --wake: the cloud reads that do not depend on the job (cluster files, machine state, parked markers,
    # status feeds) run in the background while the job list is read and the job written. Nothing is
    # decided or started from them until the job is in the list. PISOT_WAKE_PARALLEL=0 turns this off.
    prefetch = None
    # (Only for `start`: `wake` has no job write to overlap, and --watch-unit with --wake is refused before any start.)
    if (a.cmd == 'start' and a.wake and not a.watch
            and os.environ.get('PISOT_WAKE_PARALLEL', '1') != '0'):
        prefetch = wake.Prefetch()
    try:
        if a.cmd == 'fleet':
            rows, meta = resolve_fleet(a, now)
            note = behind_main_note()
            if a.json:         # stdout stays valid JSON: the header and the warning go to stderr
                for line in (note, fleet_header(meta)):
                    if line:
                        print(line, file=sys.stderr)
                print(json.dumps(rows, indent=1))
            else:
                print('\n'.join(filter(None, (note, fleet_header(meta), wake.format_fleet(rows)))))
            return 0 if rows else 1
        if a.cmd == 'status':
            from concurrent.futures import ThreadPoolExecutor
            pre_fleet, pre_jobs = None, (None, {'source': 'none', 'stale': False, 'age_sec': None})
            if not a.live:
                with ThreadPoolExecutor(max_workers=2) as ex:
                    ff = ex.submit(wake.fleet_from_status, wake.fleet_status_url(), wake.http_read, now)
                    fj = ex.submit(wake.jobs_from_status, wake.jobs_status_url(), wake.http_read, now)
                    pre_fleet, pre_jobs = ff.result(), fj.result()
            fleet_rows, fleet_meta = resolve_fleet(a, now, pre_fleet=pre_fleet)
            jobs_doc, jobs_meta = pre_jobs
            note = behind_main_note()
            if note:
                print(note, file=sys.stderr if a.json else sys.stdout)
            if a.json:
                print(json.dumps({
                    'fleet': {
                        'source': fleet_meta['source'], 'stale': fleet_meta['stale'],
                        'age_sec': fleet_meta['check_age_sec'], 'includes_local': fleet_meta['includes_local'],
                        'nodes': fleet_rows,
                    },
                    'jobs': {
                        'source': jobs_meta['source'], 'stale': jobs_meta['stale'],
                        'age_sec': jobs_meta['age_sec'],
                        'counts': (jobs_doc or {}).get('counts'),
                        'jobs': (jobs_doc or {}).get('jobs') if jobs_doc else None,
                    },
                }, indent=1))
            else:
                owner = fleet_meta.get('owner') or '-'
                print(f"== Fleet (source: {fleet_meta['source']}, owner: {owner}, checked {fleet_meta.get('check_age_sec')} s ago)")
                print(wake.format_fleet(fleet_rows) if fleet_rows else '(fleet unavailable)')
                print()
                if jobs_doc is not None:
                    print(format_jobs_summary(jobs_doc, jobs_meta, everything=a.all))
                else:
                    print('== Jobs (unavailable — run job.py list --all with AWS credentials)')
                print('\nnext: job.py fleet --live (fresh cloud query) | job.py start <id> --help | job.py list --all')
            ok_f, ok_j = bool(fleet_rows), jobs_doc is not None
            return 0 if (ok_f and ok_j) else (2 if (ok_f or ok_j) else 1)
        store = J.JobStore(jobs_uri(a.jobs), cache_dir=J.default_cache_dir())
        if a.cmd == 'list':
            good, bad = store.jobs()
            print(listing(good, bad, store.nodes(), now, a.all))
        elif a.cmd == 'start':
            job, reports = start(store, a, now)
            # No notice when nothing was written: --dry-run alone, and --pick-only (main() sets dry_run and
            # wake for it, so the first test alone would let it through).
            if job.get('state') == 'on' and not (a.dry_run and not a.wake) and not a.pick_only:
                tell('start', a.id, what_it_runs(job), by=a.by)
            if a.wake:
                if prefetch and not a.pick_only:
                    print(f'wake: job is in the list {time.time() - prefetch.began:.1f} s after the cloud reads began')
                wake_for(store, a, job=job, reports=reports, prefetch=prefetch)
        elif a.cmd == 'wake':
            wake_for(store, a)
        elif a.cmd == 'disks':
            return old_disks.report(a.cluster, store, wake.W.ops)
        elif a.cmd == 'where':
            rows = where_rows(store, a.id, store.nodes(), fleet_states(now))
            print(json.dumps(rows, indent=1) if a.json else where_text(a.id, rows, now))
            return 0 if rows else 1
        elif a.cmd == 'config':
            return config(store, a, now)
        elif a.cmd == 'interrupt':
            return interrupt_cmd(store, a, now)
        elif a.cmd == 'stop':
            stop(store, a)
        elif a.cmd == 'wait':
            return wait(store, a)
        elif a.cmd == 'results':
            job = store.get(a.id)
            if job is None:
                sys.exit(f'error: no job {a.id}, or it cannot be read')
            return 0 if show_results(store, job) else 1
        elif a.cmd == 'show':
            job = store.get(a.id)
            if job is None:
                sys.exit(f'error: no job {a.id}, or it cannot be read')
            extra = {'output': J.program_output(store.uri, a.id)} if job['program'] else \
                {'cells_kept': J.queue_of(store.uri, job) or 'on its node'}
            if J.copies_results(job):
                extra['results'] = J.results_of(store.uri, a.id)
            try:
                good, _bad = store.jobs()
                reports = store.nodes()
                scope = J.job_scope(store, job, reports)
                extra['status'] = status_notes(job, good, reports, store.data_of(a.id), now, scope)
            except (J.S3Transient, AttributeError) as e:        # the rest of `show` does not need them
                extra['status'] = {'not_read': str(e)[:200]}
            print(json.dumps(dict(job, owner=None if job['shared'] else store.owner(a.id), **extra), indent=2))
        elif a.cmd == 'release':
            job = store.get(a.id)
            if job is None or job['shared'] or job['state'] == 'on':
                sys.exit(f'error: {a.id} must be an --alone job that is stopped first')
            active = [n for n, r in store.nodes().items()
                      if r.get('job') == a.id and now - r.get('ts', 0) < FRESH_SEC]
            if active:
                print(f'warning: {a.id} last reported running/draining on {", ".join(sorted(active))}; '
                      f'releasing claim anyway because the job is stopped', file=sys.stderr)
            store.release(a.id)
            print(f'{a.id}: any node may take it now, starting from zero')
            tell('release', a.id, what_it_runs(job))
    except wake.NoPlacement as e:
        print(f'placement unavailable: {e}', file=sys.stderr)
        return 2
    except (J.BadJob, run_about.BadAbout, J.S3Transient, RuntimeError) as e:
        sys.exit(f'error: {e}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
