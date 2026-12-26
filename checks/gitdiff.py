"""Shared git helpers for the repository checks (stdlib only)."""
import os
import subprocess

ZERO = '0' * 40


def git(*args, check=True):
    p = subprocess.run(['git', *args], capture_output=True, text=True, errors='replace')
    if check and p.returncode != 0:
        raise RuntimeError(f'git {" ".join(args)} failed: {p.stderr.strip()}')
    return p.stdout


def resolve_base(base):
    """Return a commit to diff against.

    `base` may be a ref, a SHA, empty or all zeros (a push that created a branch).
    Default: the merge base with origin/main, else HEAD~1, else None (no diff).
    """
    for cand in ([base] if base and base != ZERO else []) + ['origin/main']:
        if git('rev-parse', '--verify', '--quiet', cand + '^{commit}', check=False).strip():
            mb = git('merge-base', cand, 'HEAD', check=False).strip()
            return mb or cand
    if git('rev-parse', '--verify', '--quiet', 'HEAD~1', check=False).strip():
        return 'HEAD~1'
    return None


def changed_files(base, filt='AM'):
    if base is None:
        return []
    out = git('diff', '--name-only', f'--diff-filter={filt}', base, 'HEAD')
    return [f for f in out.splitlines() if f]


def added_lines(base):
    """Yield (path, line_no, text) for every line added since base (text files only)."""
    if base is None:
        return
    out = git('diff', '-U0', '--no-color', '--no-ext-diff', base, 'HEAD')
    path, line = None, 0
    for raw in out.split('\n'):        # not splitlines(): it also splits on form feed and other control characters
        if raw.startswith('+++ '):
            p = raw[4:]
            path = None if p == '/dev/null' else p[2:] if p.startswith('b/') else p
        elif raw.startswith('@@'):
            # @@ -a,b +c,d @@
            plus = raw.split('+', 1)[1].split(' ', 1)[0]
            line = int(plus.split(',')[0])
        elif raw.startswith('+') and path is not None:
            yield path, line, raw[1:]
            line += 1


def show(rev, path):
    """File content at rev, or None if it does not exist there."""
    p = subprocess.run(['git', 'show', f'{rev}:{path}'], capture_output=True, text=True)
    return p.stdout if p.returncode == 0 else None


def in_actions():
    return os.environ.get('GITHUB_ACTIONS') == 'true'


def annotate(level, path, line, msg):
    """Print a finding; inside GitHub Actions also as an inline annotation."""
    if in_actions():
        loc = f'file={path}' + (f',line={line}' if line else '')
        print(f'::{level} {loc}::{msg}')
    print(f'{level.upper()}: {path}' + (f':{line}' if line else '') + f': {msg}')
