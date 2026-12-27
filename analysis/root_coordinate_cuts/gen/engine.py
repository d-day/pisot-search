"""engine.py - which program does the certificate search: the Rust `certsearch` (the default) or the Python search.

The one place that reads T14CUTS_ENGINE.  The ops scripts and redo_errors.py ask it; nothing else decides.

    python3 engine.py check               print the engine line; exit 1 if the engine cannot be used
    python3 engine.py run NAME args...    check, then run the driver NAME (drive2.py, fallback.py, push.py,
                                          drive_l2.py or leafdrive.py) of the engine, with these arguments

T14CUTS_ENGINE is `rust` (default, also when unset or empty) or `python`; anything else is refused.
The drivers of the two engines take the same arguments and write the same files (rust/certsearch/README.md).

FAILS CLOSED.  If the engine named cannot be used, nothing runs: not the other engine either.  For rust that
means: no driver folder, a driver missing, no binary, a binary that is not executable, a binary whose sha256 is not
the pinned one, or a binary whose `selftest` fails.  There is no fallback to Python, because a run that
silently changed engine would not be the run that was asked for.

What this does not decide: whether an exclusion is right.  That is certify2.py (recheck.py), after the search, for
either engine.

Where the Rust files are: T14CUTS_RS_DIR, else ~/t14port/drivers (an old by-hand copy; a suite run sets T14CUTS_RS_DIR itself),
else rust/certsearch/drivers of this checkout.  The binary is $CERTSEARCH, else `certsearch` in that folder.
A pin is REQUIRED: T14CUTS_RS_SHA256, or a file `certsearch.sha256` next to the binary that is used
(the sha256 of that binary; a suite run sets T14CUTS_RS_SHA256 itself).  The binary must match it, and a pin that is not 64 hex digits
(an empty file, a word) is refused.  For development only, T14CUTS_RS_ALLOW_UNPINNED=1 runs a binary without a pin
and the engine line says so.  The pin is checked when a step starts; a binary replaced while a step runs is not
noticed until the next step."""
import hashlib
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ENGINES = ('rust', 'python')
DEFAULT = 'rust'
DRIVERS = ('drive2', 'fallback', 'push', 'drive_l2', 'leafdrive')


class EngineError(Exception):
    pass


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def rust_dir(env):
    given = env.get('T14CUTS_RS_DIR')
    if given:
        return given
    for d in (os.path.expanduser('~/t14port/drivers'), os.path.join(HERE, '..', '..', '..', 'rust', 'certsearch', 'drivers')):
        if os.path.isfile(os.path.join(d, 'rs_drive2.py')):
            return d
    return os.path.expanduser('~/t14port/drivers')


class Engine:
    def __init__(self, name, driver_dir, binary=None, sha=None, pinned=False):
        self.name, self.driver_dir, self.binary, self.sha, self.pinned = name, driver_dir, binary, sha, pinned

    def line(self):
        if self.name == 'python':
            return 'engine: python (gen/ drivers; T14CUTS_ENGINE=python was asked for)'
        return 'engine: rust certsearch %s sha256 %s (%s)' % (
            self.binary, self.sha, 'pinned' if self.pinned else 'NOT PINNED, allowed by T14CUTS_RS_ALLOW_UNPINNED=1')

    def driver(self, name):
        name = name[:-3] if name.endswith('.py') else name
        if name not in DRIVERS:
            raise EngineError('%r is not a driver of the certificate search (%s)' % (name, ', '.join(DRIVERS)))
        path = os.path.join(self.driver_dir, ('rs_' if self.name == 'rust' else '') + name + '.py')
        if not os.path.isfile(path):
            raise EngineError('the %s driver %s is missing' % (self.name, path))
        return path

    def environ(self, env):
        out = dict(env)
        if self.name == 'rust':
            out['CERTSEARCH'] = self.binary      # rsbin.py reads it
        return out


def resolve(env=None, selftest=True):
    """The engine asked for, after the checks above, or EngineError.  Never the other one."""
    env = os.environ if env is None else env
    name = env.get('T14CUTS_ENGINE') or DEFAULT
    if name not in ENGINES:
        raise EngineError('T14CUTS_ENGINE must be rust or python, not %r' % name)
    if name == 'python':
        eng = Engine('python', HERE)
        for n in DRIVERS:
            eng.driver(n)
        return eng
    d = rust_dir(env)
    if not os.path.isdir(d):
        raise EngineError('T14CUTS_ENGINE=rust (the default) but there is no driver folder %s '
                          '(a suite run sets it itself, see rust/certsearch/README.md "Build and run"; T14CUTS_ENGINE=python asks for the Python search)' % d)
    eng = Engine('rust', d)
    for n in DRIVERS:
        eng.driver(n)
    binary = os.path.abspath(env.get('CERTSEARCH') or os.path.join(d, 'certsearch'))
    if not os.path.isfile(binary):
        raise EngineError('T14CUTS_ENGINE=rust but there is no binary %s' % binary)
    if not os.access(binary, os.X_OK):
        raise EngineError('the binary %s is not executable' % binary)
    eng.binary, eng.sha = binary, sha256(binary)
    want, source = (env.get('T14CUTS_RS_SHA256') or '').strip().lower(), 'T14CUTS_RS_SHA256'
    if not want and os.path.isfile(binary + '.sha256'):
        source = binary + '.sha256'
        with open(source) as f:
            want = (f.read().split() or ['(empty)'])[0].lower()
    if want:
        if not re.fullmatch('[0-9a-f]{64}', want):
            raise EngineError('the pin in %s is not a sha256 (64 hex digits): %r' % (source, want[:70]))
        if want != eng.sha:
            raise EngineError('the binary %s has sha256 %s, not the pinned %s (from %s)' % (binary, eng.sha, want, source))
        eng.pinned = True
    elif env.get('T14CUTS_RS_ALLOW_UNPINNED') != '1':
        raise EngineError('no pin for the binary %s: set T14CUTS_RS_SHA256 or put its sha256 in %s.sha256; '
                          'T14CUTS_RS_ALLOW_UNPINNED=1 runs it unpinned, for development'
                          % (binary, binary))
    if selftest:
        try:
            p = subprocess.run([binary, 'selftest'], capture_output=True, text=True, timeout=120)
        except (OSError, subprocess.TimeoutExpired) as ex:
            raise EngineError('the binary %s did not run its selftest: %r' % (binary, ex))
        if p.returncode != 0 or 'linear program: ok' not in p.stdout:
            raise EngineError('the selftest of %s failed (exit %d): %s' % (binary, p.returncode, (p.stdout + p.stderr).strip()[-200:]))
    return eng


def import_driver(name, env=None):
    """For code that calls a driver's job() in-process (redo_errors.py): the module of the engine, after resolve()."""
    eng = resolve(env)
    os.environ.update({k: v for k, v in eng.environ(os.environ).items() if k == 'CERTSEARCH'})
    if eng.name == 'rust':
        sys.path.insert(0, eng.driver_dir)       # the Python drivers are importable from gen/ (the caller's folder) as before
    mod = __import__(('rs_' if eng.name == 'rust' else '') + name)
    return eng, mod


def main(argv):
    if not argv or argv[0] not in ('check', 'run') or (argv[0] == 'run' and len(argv) < 2):
        print(__doc__)
        return 2
    try:
        eng = resolve()
        path = eng.driver(argv[1]) if argv[0] == 'run' else None
    except EngineError as ex:
        print('ERROR: %s' % ex, file=sys.stderr, flush=True)
        return 1
    print(eng.line(), flush=True)
    if argv[0] == 'check':
        return 0
    os.execve(sys.executable, [sys.executable, path] + argv[2:], eng.environ(os.environ))


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
