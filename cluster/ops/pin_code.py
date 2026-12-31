"""The commit a pinned job runs on (docs/JOBS.md, "Pinned code"): turn what `job.py start --pin` was given into the
full 40-digit id a node needs, and refuse a commit no node could fetch.

Everything here reads the local git repository; nothing uses the network. So it sees the origin branches as of the
last fetch or push of this clone, and it cannot prove that a branch is still on the server.
"""
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import jobs as J  # noqa: E402

FLOOR = 'cluster/node/job_code.sh'     # a commit that has it knows test jobs; cluster/node/job_code.sh refuses the rest
NONE = 'none'               # --pin none: no pin, the node's own code; only when asked for
DEFAULT = 'main'            # a new test job without --pin runs on origin's main, as this clone last fetched it


def git(*args, repo):
    """(exit status, output) of one git command; status None when git could not be run."""
    try:
        p = subprocess.run(['git', '-C', repo, *args], capture_output=True, text=True, encoding='utf-8',
                           errors='replace', timeout=30, check=False)
    except (OSError, subprocess.SubprocessError):
        return None, ''
    return p.returncode, p.stdout.strip()


def full_commit(ref, repo):
    """The 40-digit id of a commit, short id, tag or branch, or None. For a branch name origin's copy goes first:
    that is the one a node would fetch, and a local branch of the same name can be older or not pushed."""
    if not J.COMMIT_RE.fullmatch(str(ref or '')):
        return None
    for name in (f'refs/remotes/origin/{ref}', str(ref)):
        rc, out = git('rev-parse', '--quiet', '--verify', f'{name}^{{commit}}', repo=repo)
        if rc == 0 and J.PIN_RE.fullmatch(out):
            return out
    return None


def on_origin(sha, repo):
    """True when an origin branch, as of the last fetch or push here, contains the commit."""
    rc, out = git('for-each-ref', '--count=1', '--contains', sha, '--format=%(refname)', 'refs/remotes/origin',
                  repo=repo)
    return rc == 0 and bool(out)


def commit_for(flag, ref, repo, say=print):
    """The full id to store for a commit that a node will fetch: --pin, or with a pin also --searcher, --verifier and
    --code. BadJob when this clone cannot find the commit, or no origin branch known here contains it (a node fetches
    from origin, so it could not get it)."""
    if ref in ('HEAD', 'origin/HEAD'):
        raise J.BadJob(f'{flag} {ref}: name a commit or a branch; HEAD would mean origin\'s default branch here, not '
                       'your checkout. Nothing was added')
    sha = full_commit(ref, repo)
    if sha is None:
        raise J.BadJob(f'{flag} {ref}: this clone has no such commit or branch, so it cannot be turned into the full '
                       'commit id a node needs. Check the spelling, or run "git fetch origin" first. Nothing was added')
    if not on_origin(sha, repo):
        raise J.BadJob(f'{flag} {sha[:12]}: no origin branch known here contains this commit, so a node could not fetch '
                       'it. Push its branch, or run "git fetch origin" if it was pushed from elsewhere. Nothing was added')
    if sha != ref:
        say(f'resolved {flag} {ref} -> {sha}')
    return sha


def pin_for(ref, repo, say=print):
    """The full id to store as `pin`. As commit_for, and the commit must have cluster/node/job_code.sh: code from before
    test jobs ignores PISOT_MODE and would do the job as proof work. The node checks the same before it runs anything."""
    sha = commit_for('--pin', ref, repo, say)
    rc, _ = git('cat-file', '-e', f'{sha}:{FLOOR}', repo=repo)
    if rc != 0:
        raise J.BadJob(f'--pin {sha[:12]}: this commit has no {FLOOR}, so it is older than the first code a job can be '
                       'pinned to. Code that old does not know test jobs and could do the job as proof work. '
                       'Nothing was added')
    return sha
