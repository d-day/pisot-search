"""Shared by the rs_*.py drivers: one call of the certsearch binary per job.
The binary is $CERTSEARCH, or the file `certsearch` next to this script.

The binary runs in its own process group and is killed with its driver: on SIGTERM or SIGINT of the
driver process (what `pkill -f drive2.py` sends), and on Linux also when the driver dies of SIGKILL or
is killed by the OOM killer. Without that, a time-boxed `close.sh` (retired in #494) left binaries running that go on
writing result files after the partial files have been cleaned up."""
import hashlib, json, os, signal, subprocess, sys
BIN = os.environ.get('CERTSEARCH') or os.path.join(os.path.dirname(os.path.abspath(__file__)), 'certsearch')
_LIVE = set()          # pids of the binaries this process started; each leads its own process group


def _die_with_parent():
    """In the child, before exec (Linux): SIGKILL it if its parent dies, whatever the cause."""
    try:
        import ctypes
        ctypes.CDLL(None, use_errno=True).prctl(1, int(signal.SIGKILL))      # PR_SET_PDEATHSIG
    except Exception:
        pass


def kill_children(*_):
    for pid in list(_LIVE):
        try:
            os.killpg(pid, signal.SIGKILL)
        except OSError:
            pass
    _LIVE.clear()


def _on_signal(signum, frame):
    kill_children()
    signal.signal(signum, signal.SIG_DFL)
    os.kill(os.getpid(), signum)


if os.name == 'posix':
    for _s in (signal.SIGTERM, signal.SIGINT):
        try:
            signal.signal(_s, _on_signal)
        except ValueError:       # imported from a thread other than the main one
            pass


def call(args):
    """runs the binary; returns (last line of stdout parsed as JSON or None, error text or None)"""
    posix = os.name == 'posix'
    try:
        p = subprocess.Popen([BIN] + [str(x) for x in args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                             start_new_session=posix, preexec_fn=_die_with_parent if posix else None)
    except OSError as ex:
        return None, 'certsearch not started: %r' % (ex,)
    _LIVE.add(p.pid)
    try:
        stdout, stderr = p.communicate()
    finally:
        if p.poll() is None:                       # the driver is being torn down: take the whole group with it
            kill_children()
        _LIVE.discard(p.pid)
    out = None
    lines = [l for l in stdout.splitlines() if l.strip()]
    if lines:
        try:
            out = json.loads(lines[-1])
        except ValueError:
            out = None
    if p.returncode != 0 or out is None:
        return out, ('certsearch exit %s: %s' % (p.returncode, stderr.strip()[-300:]))[:400]
    return out, None


def gl(groups):
    return ','.join(groups) or '-'


def save(resfile, res):
    json.dump(res, open(resfile + '.tmp', 'w'))
    os.replace(resfile + '.tmp', resfile)


def drop_partial(path):
    """Remove the certificate file of a job whose binary died: its last line can be cut off, which would make the
    exact checker fail on the whole group. The job's result record says it decided nothing."""
    for f in (path, path + '.tmp'):
        try:
            os.remove(f)
        except OSError:
            pass


def describe():
    """One log line saying which engine ran: the binary, its sha256, and every CERTSEARCH_* / T14CUTS_* setting
    in the environment (a switch that is not listed has its default)."""
    try:
        with open(BIN, 'rb') as f:
            sha = hashlib.sha256(f.read()).hexdigest()
    except OSError:
        sha = 'binary not found'
    env = ' '.join('%s=%s' % kv for kv in sorted(os.environ.items()) if kv[0].startswith(('CERTSEARCH_', 'T14CUTS_')))
    return 'engine: rust certsearch %s sha256 %s; settings: %s' % (BIN, sha, env or 'none set')
