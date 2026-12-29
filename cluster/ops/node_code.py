"""Which commit a job runs on, and whether a node has that code (docs/JOBS.md, "The code a job runs on").

Used by job.py when a job is made and by wake.py when a node is chosen. Everything here reads the local git
repository; nothing uses the network (job.py fetches origin/main once before it asks). What it cannot tell it
says: a node whose commit this clone does not have is "unknown", never a pass.
"""
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
# The clone whose commits and origin/* branches are read: this one, or PISOT_CODE_REPO (the tests' throw-away one).
REPO = os.environ.get('PISOT_CODE_REPO') or os.path.dirname(os.path.dirname(HERE))
import jobs as J  # noqa: E402

NO_NEED = 'none'            # --needs-code none: any node code will do
MAIN = 'refs/remotes/origin/main'
SEARCH_CODE = 'muse-resume/pipeline/q_search.py'    # holds ENUM_Q_VERSION, where cluster/node/update.sh reads it
FRESH_SEC = 900             # a report older than this says nothing about the code a running node has now


def git(*args, repo=None):
    """(exit status, output) of one git command; status None when git could not be run."""
    try:
        p = subprocess.run(['git', '-C', repo or REPO, *args], capture_output=True, text=True, encoding='utf-8',
                           errors='replace', timeout=30, check=False)
    except (OSError, subprocess.SubprocessError):
        return None, ''
    return p.returncode, p.stdout.strip()


def full_commit(ref, repo=None):
    """The 40-digit id of a commit, short id, tag or branch, or None. For a branch name origin's copy goes first:
    that is the one a node would fetch, and a local branch of the same name can be older or not pushed."""
    if not J.COMMIT_RE.fullmatch(str(ref or '')):
        return None
    for name in (f'refs/remotes/origin/{ref}', str(ref)):
        rc, out = git('rev-parse', '--quiet', '--verify', f'{name}^{{commit}}', repo=repo)
        if rc == 0 and re.fullmatch(r'[0-9a-f]{40}', out):
            return out
    return None


def expand(flag, ref, repo=None, say=print):
    """The full id for --searcher, --verifier, --code or --needs-code. BadJob when this clone cannot find it."""
    sha = full_commit(ref, repo)
    if sha is None:
        raise J.BadJob(f'{flag} {ref}: this clone has no such commit or branch, so it cannot be turned into the full '
                       'commit id a node needs. Check the spelling, or run "git fetch origin" first. Nothing was added')
    if sha != ref:
        say(f'resolved {flag} {ref} -> {sha}')
    return sha


def require_on_origin(flag, sha, repo=None):
    """BadJob unless a branch of origin contains the commit, as far as this clone knows.

    It reads the origin/* branches of the last fetch or push. So it catches a commit that was never pushed. It does
    not prove that the branch still exists on the server today, and it refuses a commit whose branch was pushed from
    another clone and not fetched here yet."""
    rc, out = git('for-each-ref', '--count=1', '--contains', sha, '--format=%(refname)', 'refs/remotes/origin',
                  repo=repo)
    if rc != 0 or not out:
        raise J.BadJob(f'{flag} {sha[:12]}: no origin branch known here contains this commit, so a node could not fetch '
                       'it. Push its branch, or run "git fetch origin" if it was pushed from elsewhere. Nothing was added')


def needed(arg, repo=None, say=print):
    """{'needs_code', 'needs_code_ts'} for a new job. arg: what --needs-code said, or None for the tip of origin/main."""
    if arg == NO_NEED:
        say('needs code: none, so the code of the nodes is not checked')
        return {'needs_code': '', 'needs_code_ts': 0}
    if arg is None:
        sha, what = full_commit(MAIN, repo), 'the tip of origin/main'
        if sha is None:
            say('WARNING: this clone has no origin/main, so the job names no needed code and NO node is checked for old '
                'code. Give --needs-code COMMIT to check them')
            return {'needs_code': '', 'needs_code_ts': 0}
    else:
        sha, what = expand('--needs-code', arg, repo, say), '--needs-code'
        require_on_origin('--needs-code', sha, repo)
    rc, ts = git('show', '-s', '--format=%ct', sha, repo=repo)
    say(f'needs code: {sha[:12]} ({what}) or later')
    return {'needs_code': sha, 'needs_code_ts': int(ts) if rc == 0 and ts.isdigit() else 0}


def relation(needs, have, repo=None):
    """How the commit a node reported stands to the one a job needs:
    'ok' (the same or later), 'older', 'apart' (another branch, without the needed commit), 'missing' (it reported
    none) or 'unknown' (this clone cannot tell)."""
    have = str(have or '').strip()
    if not have or have == '?':
        return 'missing'
    sha = full_commit(have, repo)
    if sha is None:
        return 'unknown'
    rc, _ = git('merge-base', '--is-ancestor', needs, sha, repo=repo)
    if rc == 0:
        return 'ok'
    if rc != 1 or git('rev-parse', '--is-shallow-repository', repo=repo)[1] != 'false':
        return 'unknown'            # a commit or part of the history is not here: "not an ancestor" proves nothing
    return 'older' if git('merge-base', '--is-ancestor', sha, needs, repo=repo)[0] == 0 else 'apart'


def search_version(commit, repo=None):
    """ENUM_Q_VERSION at a commit, or None. The updater on the node compares the same line."""
    rc, text = git('show', f'{commit}:{SEARCH_CODE}', repo=repo)
    m = re.search(r'^ENUM_Q_VERSION *= *(\d+)', text, re.M) if rc == 0 else None
    return int(m.group(1)) if m else None


def verdict(job, report, running, name='<node>', age=None, repo=None):
    """('ok' | 'skip' | 'warn', words) for one node and the code the job needs.

    running: the machine is on now. It is skipped when its last report names code without the needed commit. A
    machine that is off normally updates itself when it boots, so it is only warned about; so is a running one whose
    last report is old (age, in seconds)."""
    needs = (job or {}).get('needs_code')
    if not needs:
        return 'ok', ''
    have = str((report or {}).get('code') or '')
    rel, want = relation(needs, have, repo), needs[:7]
    if rel == 'ok':
        return 'ok', ''
    if rel == 'missing':
        return 'warn', f'WARNING: its last report names no code, so it was not checked against the needed {want}'
    if rel == 'unknown':
        return 'warn', (f'WARNING: it last ran {have[:7]}, which this clone cannot compare with the needed {want} '
                        '(git fetch origin may help)')
    how = f'older than the needed {want}' if rel == 'older' else f'which does not contain the needed {want}'
    held = str((report or {}).get('update_held') or '')
    held = f'; its update is held: {held}' if held else ''
    if running and (age is None or age <= FRESH_SEC):
        return 'skip', f'runs {have[:7]}, {how}{held}'
    if running:
        return 'warn', f'WARNING: it ran {have[:7]}, {how}, at its last report {age // 60} min ago{held}'
    text = (f'WARNING: it last ran {have[:7]}, {how}{held}. It normally updates itself at boot; whether it will '
            'cannot be known from here')
    old, new = search_version(have, repo), search_version(needs, repo)
    if old is None or new is None:
        text += '. ENUM_Q_VERSION could not be compared'
    elif old != new:
        text += (f'. ENUM_Q_VERSION differs ({old} -> {new}), so in-flight checkpoints may HOLD that update: once it is '
                 f'up, "cluster/ops/update.sh {name} --check" (read-only) tells')
    return 'warn', text
