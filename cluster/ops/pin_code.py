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

NONE = 'none'               # --pin none: no pin, the node's own code (the default until pins are on by default)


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


def pin_for(ref, repo, say=print):
    """The full id to store as `pin`, from what --pin was given. BadJob when this clone cannot find the commit, or no
    origin branch known here contains it (a node fetches from origin, so it could not get it)."""
    sha = full_commit(ref, repo)
    if sha is None:
        raise J.BadJob(f'--pin {ref}: this clone has no such commit or branch, so it cannot be turned into the full '
                       'commit id a node needs. Check the spelling, or run "git fetch origin" first. Nothing was added')
    if not on_origin(sha, repo):
        raise J.BadJob(f'--pin {sha[:12]}: no origin branch known here contains this commit, so a node could not fetch '
                       'it. Push its branch, or run "git fetch origin" if it was pushed from elsewhere. Nothing was added')
    if sha != ref:
        say(f'resolved --pin {ref} -> {sha}')
    return sha
