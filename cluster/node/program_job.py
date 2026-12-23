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
  PISOT_TEST_UPLOAD    s3://... where the output folder is copied ('' for nowhere)

In the arguments, {out} is the job's output folder, {workers} the number of cores to use,
{pylib} the folder the packages went to and {code} the top of the checked-out commit.
The program also finds them as PISOT_OUT, PISOT_WORKERS, PISOT_PYLIB and PISOT_CODE.
PISOT_RESUME=1 says the output folder already holds files from an earlier start: a program
that is stopped and started again should skip the work it finds done there.

The first start fixes the commit: a branch that moves later does not change a job that
has begun. Cloud keys are not passed to the program; this script does the uploads.

Exit status, read by run.sh and the job loop:
  0   the program finished (exit 0); the output is uploaded
  75  stopped on request: the program was told to stop, then the output was uploaded
  2   the job cannot run as given (no such program in the commit)
  1   anything else: the program failed, or the code or packages could not be fetched.
      The job loop tries again and leaves the job alone after 3 failures in a row.
"""
import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time

COMMIT_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9._/-]{0,99}')
SHA_RE = re.compile(r'[0-9a-f]{40}')
PIP_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,60}==[A-Za-z0-9][A-Za-z0-9.+!_-]{0,30}')
# Never handed to the program: it gets the code and its folders, not the node's accounts.
SECRET_PREFIXES = ('AWS_', 'GOOGLE_', 'CLOUDSDK_', 'OCI_')
SECRET_NAMES = ('PISOT_PULSE_TOKEN', 'PISOT_NTFY_TOPIC', 'PISOT_RELAY_TOKEN')
MAX_UPLOAD_FILES = 20000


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


def install(pip, dest):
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
    p = subprocess.run([sys.executable, '-m', 'pip', 'install', '--quiet', '--disable-pip-version-check',
                        '--no-deps', '--only-binary=:all:', '--break-system-packages', '--target', dest,
                        *pip], capture_output=True, text=True, timeout=1200, check=False)
    if p.returncode != 0:
        raise Failed(f'pip could not install {want}: {(p.stderr or p.stdout).strip()[-400:]}')
    with open(mark, 'w') as f:
        f.write(want + '\n')


def inside(root, path):
    root, path = os.path.realpath(root), os.path.realpath(path)
    return path == root or path.startswith(root + os.sep)


class Uploader:
    """Copies files that are new or changed since the last copy, one by one."""

    def __init__(self, aws, out, uri, state_path):
        self.aws, self.out, self.uri, self.state_path = aws, out, uri.rstrip('/'), state_path
        try:
            with open(state_path) as f:
                self.sent = json.load(f)
        except (OSError, ValueError):
            self.sent = {}

    def cp(self, path, key):
        p = subprocess.run([self.aws, 's3', 'cp', path, key, '--only-show-errors'],
                           capture_output=True, text=True, timeout=300, check=False)
        return p.returncode == 0

    def run(self, extra=()):
        """Returns how many files could not be copied."""
        if not self.uri:
            return 0
        failed, seen = 0, 0
        for root, dirs, files in os.walk(self.out):
            dirs.sort()
            for name in sorted(files):
                seen += 1
                if seen > MAX_UPLOAD_FILES:
                    log(f'more than {MAX_UPLOAD_FILES} output files: the rest stay on the node')
                    break
                path = os.path.join(root, name)
                rel = os.path.relpath(path, self.out).replace(os.sep, '/')
                try:
                    st = os.stat(path)
                except OSError:
                    continue
                sig = [st.st_size, st.st_mtime_ns]
                if self.sent.get(rel) == sig:
                    continue
                if self.cp(path, f'{self.uri}/{rel}'):
                    self.sent[rel] = sig
                else:
                    failed += 1
        top = self.uri.rsplit('/', 1)[0]
        for path in extra:
            if os.path.exists(path) and not self.cp(path, f'{top}/{os.path.basename(path)}'):
                failed += 1
        try:
            with open(self.state_path + '.tmp', 'w') as f:
                json.dump(self.sent, f)
            os.replace(self.state_path + '.tmp', self.state_path)
        except OSError:
            pass
        return failed


def program_env(env, values):
    out = {k: v for k, v in env.items()
           if not k.startswith(SECRET_PREFIXES) and k not in SECRET_NAMES}
    out.update(values)
    if values.get('PISOT_PYLIB'):
        out['PYTHONPATH'] = values['PISOT_PYLIB'] + (os.pathsep + env['PYTHONPATH'] if env.get('PYTHONPATH') else '')
    return out


class Run:
    def __init__(self, a, env):
        self.a, self.env = a, env
        self.stop = None
        self.child = None

    def on_signal(self, signum, frame=None):
        if self.stop is None:
            self.stop = signum
            log(f'asked to stop ({signal.Signals(signum).name})')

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
            sha = resolve(a.src, ref, info.get('sha'))
            if info.get('sha') and info['sha'] != sha:
                raise Failed('the pinned commit could not be fetched')
            info.update(ref=ref, sha=sha, program=program, workdir=workdir, pip=pip)
            check_out(a.src, sha, code)
            cwd = os.path.join(code, workdir)
            exe = os.path.join(cwd, program[0])
            if not (os.path.isdir(cwd) and inside(code, cwd)):
                raise Refused(f'commit {sha[:12]} has no folder {workdir!r}')
            if not (os.path.isfile(exe) and inside(code, exe)):
                raise Refused(f'commit {sha[:12]} has no {os.path.join(workdir, program[0])}')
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
        values = {'PISOT_OUT': out, 'PISOT_WORKERS': str(a.workers), 'PISOT_CODE': code,
                  'PISOT_PYLIB': pylib if pip else '', 'PISOT_RESUME': '1' if resume else '0',
                  'PISOT_JOB_ID': self.env.get('PISOT_JOB_ID', '')}
        subst = {'{out}': out, '{workers}': str(a.workers), '{pylib}': pylib, '{code}': code}

        def fill(arg):
            for k, v in subst.items():
                arg = arg.replace(k, v)
            return arg
        argv = ([sys.executable] if program[0].endswith('.py') else ['bash']) + [exe] + [fill(x) for x in program[1:]]
        info.setdefault('first_start', int(time.time()))
        info['starts'] = info.get('starts', 0) + 1
        self.save(info_path, info)
        up = Uploader(a.aws, out, upload, os.path.join(run_dir, 'uploaded.json'))
        logf = os.path.join(run_dir, 'program.log')
        log(f'running {" ".join(program)} from {ref} ({sha[:12]})'
            + (f' in {workdir}' if workdir else '') + (', resuming' if resume else ''))
        with open(logf, 'a') as lf:
            lf.write(f'--- start {info["starts"]} at {time.strftime("%Y-%m-%d %H:%M:%S")} UTC, {sha}\n')
            lf.flush()
            self.child = subprocess.Popen(argv, cwd=cwd, env=program_env(self.env, values), stdout=lf,
                                          stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                          start_new_session=True)
        rc, last_sync = None, time.monotonic()
        while rc is None:
            if self.stop is not None:
                rc = self.halt()
                break
            rc = self.child.poll()
            if rc is None:
                if time.monotonic() - last_sync >= a.sync_sec:
                    up.run([logf, info_path])
                    last_sync = time.monotonic()
                time.sleep(a.tick)
        info.update(last_end=int(time.time()), last_rc=rc)
        self.save(info_path, info)
        failed = up.run([logf, info_path])
        if failed:
            log(f'{failed} file(s) could not be uploaded; they are in {run_dir} on this node')
        if self.stop is not None:
            log('stopped; the output so far is kept and uploaded')
            return 75
        if rc == 0:
            log('the program finished')
            return 0
        log(f'the program failed with status {rc}; the end of {logf}:')
        try:
            with open(logf, errors='replace') as f:
                for line in f.readlines()[-15:]:
                    log('  ' + line.rstrip())
        except OSError:
            pass
        return 1

    def halt(self):
        """Tell the program to stop, wait for it, then make sure it is gone."""
        patient = self.stop == signal.SIGUSR1
        wait = float(self.env.get('PISOT_PATIENT_DRAIN_SECONDS' if patient else 'PISOT_DRAIN_SECONDS')
                     or (180 if patient else 30))
        try:
            os.killpg(self.child.pid, signal.SIGTERM)
        except OSError:
            pass
        try:
            return self.child.wait(timeout=wait)
        except subprocess.TimeoutExpired:
            log(f'the program did not stop within {wait:.0f} s; killing it')
            try:
                os.killpg(self.child.pid, signal.SIGKILL)
            except OSError:
                pass
            return self.child.wait()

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
