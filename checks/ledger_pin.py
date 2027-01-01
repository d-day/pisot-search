#!/usr/bin/env python3
"""Hash-pins for the two full ledger checks CI used to re-run on every push.

    python3 checks/ledger_pin.py [survivors|compact]            # CI: blob SHAs match the pins?
    python3 checks/ledger_pin.py survivors --write              # after the full check passes
    python3 checks/ledger_pin.py compact --write

Two full checks re-read the whole committed ledger on every run:

- `python3 checks/check_survivors.py` (via `make check-survivors`, ~25-45 s) re-verifies
  every saved survivor of every row and archived cell;
- `python3 cluster/ledger_archive.py summarize --check` (in
  analysis/test_ledger_compact.py) decompresses every archived cell to confirm its
  `<cell>.compact.json` summary still matches it.

The ledger blobs are immutable in the git tree, so re-running either against identical
bytes proves nothing new. Instead, checks/survivor_pin.json and checks/compact_pin.json
record the git blob SHA of every input (data files and the code that reads them), the date
the full check last passed, and the verifier command — the same pattern as
checks/certify_pin.py (#823). CI compares only index blob SHAs (`git ls-files -s`): it
reads no rows and downloads no blobs, and runs in well under a second. The full scripts
are unchanged and remain the way a pin is refreshed.

If a pinned blob changes, the check fails. In that same pull request, run the full check
once by hand, then refresh the pin:

    python3 checks/check_survivors.py
    python3 checks/ledger_pin.py survivors --write

    python3 cluster/ledger_archive.py summarize --check
    python3 checks/ledger_pin.py compact --write

Standard library only; `git` does the blob lookups.
"""
import argparse
import datetime
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
MAIN_LEDGER = 'muse-resume/pipeline/q_search_results.jsonl'
ARCHIVE_DIR = os.path.join(REPO, 'muse-resume', 'pipeline', 'ledger')
REFERENCE_LIST = 'muse-resume/pipeline/ledger/reference_only.json'
SELF = 'checks/ledger_pin.py'

# Each pin: the pin file, the verifier script and command that must pass before the pin is
# refreshed, the code whose bytes decide the full check's result, and the data files it reads.
CONFIGS = {
    'survivors': {
        'pin': 'survivor_pin.json',
        'verifier': 'checks/check_survivors.py',
        'command': 'python3 checks/check_survivors.py',
        'code': ('checks/check_survivors.py', 'checks/gitdiff.py',
                 'muse-resume/pipeline/evidence.py', SELF),
        'data': lambda: [MAIN_LEDGER] + _archive_files('.json.gz'),
    },
    'compact': {
        'pin': 'compact_pin.json',
        'verifier': 'cluster/ledger_archive.py',
        'command': 'python3 cluster/ledger_archive.py summarize --check',
        'code': ('cluster/ledger_archive.py', 'muse-resume/pipeline/committed_ledger.py',
                 'muse-resume/pipeline/watch_status.py', SELF),
        'data': lambda: _archive_files('.json.gz') + _archive_files('.compact.json')
        + ([REFERENCE_LIST] if os.path.exists(os.path.join(REPO, REFERENCE_LIST)) else []),
    },
}


def _archive_files(suffix):
    """Repo-relative paths of the archived cell files (or summaries) with this suffix.

    Mirrors committed_ledger.list_files(archive, suffix, reference=True): every folder
    starting with `t`, every file with the suffix that is not a dotfile. A folder that
    cannot be read raises, so a pin can never silently cover fewer files than the full
    check reads."""
    out = []
    try:
        folders = os.listdir(ARCHIVE_DIR)
    except FileNotFoundError:
        return out
    for d in sorted(folders):
        if not d.startswith('t'):
            continue
        full = os.path.join(ARCHIVE_DIR, d)
        if not os.path.isdir(full):
            continue
        for n in sorted(os.listdir(full)):
            if n.endswith(suffix) and not n.startswith('.'):
                out.append('muse-resume/pipeline/ledger/%s/%s' % (d, n))
    return sorted(out)


def pinned_paths(name):
    """Every git path whose bytes the named full check reads."""
    cfg = CONFIGS[name]
    return sorted(set(cfg['code']) | set(cfg['data']()))


def pin_path(name):
    return os.path.join(HERE, CONFIGS[name]['pin'])


def git(args):
    p = subprocess.run(['git'] + list(args), cwd=REPO, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError('git %s failed: %s' % (' '.join(args[:2]), p.stderr.strip()[:300]))
    return p.stdout


def blob_shas(paths, runner=git):
    """Path -> git blob SHA, from the index only (`git ls-files -s` reads no file bytes)."""
    out = runner(['ls-files', '-s', '--'] + list(paths))
    shas = {}
    for line in out.splitlines():
        meta, _, path = line.partition('\t')
        parts = meta.split()
        if len(parts) >= 2 and path:
            shas[path] = parts[1]
    return shas


def check(name, path=None, runner=git):
    """(ok, problems): the pinned set is exactly the file set the full check would read,
    and every pinned blob still has the pinned SHA."""
    with open(path or pin_path(name), encoding='utf-8') as f:
        pin = json.load(f)
    want = {e['path']: e['blob_sha'] for e in pin['inputs']}
    problems = []
    now = set(pinned_paths(name))
    for p in sorted(now - set(want)):
        problems.append('%s: not in the pin (a new ledger file? run the full check, then --write)' % p)
    for p in sorted(set(want) - now):
        problems.append('%s: in the pin but no longer read (removed or renamed?)' % p)
    got = blob_shas(sorted(want), runner)
    for p in sorted(want):
        if p not in got:
            problems.append('%s: not in the git index (renamed or removed?)' % p)
        elif got[p] != want[p]:
            problems.append('%s: blob %s, pin says %s' % (p, got[p], want[p]))
    return not problems, problems


def write(name, path=None, date=None, runner=git):
    paths = pinned_paths(name)
    shas = blob_shas(paths, runner)
    missing = [p for p in paths if p not in shas]
    if missing:
        raise RuntimeError('not in the git index (stage the files first): %s' % ', '.join(missing))
    pin = {
        'pin_for': name,
        'date_verified': date or datetime.date.today().isoformat(),
        'verifier': {'path': CONFIGS[name]['verifier'], 'blob_sha': shas[CONFIGS[name]['verifier']],
                     'command': CONFIGS[name]['command']},
        'inputs': [{'path': p, 'blob_sha': shas[p]} for p in paths],
    }
    with open(path or pin_path(name), 'w', encoding='utf-8', newline='\n') as f:
        json.dump(pin, f, indent=1)
        f.write('\n')
    return pin


def main(argv=None, runner=git):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('names', nargs='*', choices=sorted(CONFIGS),
                    help='which pin (default: check both)')
    ap.add_argument('--write', action='store_true',
                    help='refresh the pin from the index (only after the full check passes); needs one name')
    args = ap.parse_args(argv)
    if args.write:
        if len(args.names) != 1:
            ap.error('--write needs exactly one pin name')
        name = args.names[0]
        pin = write(name, runner=runner)
        print('[ledger-pin] pinned %d blobs for %s, verified %s by `%s`'
              % (len(pin['inputs']), name, pin['date_verified'], CONFIGS[name]['command']))
        return 0
    ok = True
    for name in args.names or sorted(CONFIGS):
        good, problems = check(name, runner=runner)
        if good:
            print('[ledger-pin] %s blobs match the pin; full check not re-run' % name)
            continue
        ok = False
        for p in problems:
            print('[ledger-pin] %s: %s' % (name, p))
        print('[ledger-pin] a pinned blob for %s changed: run `%s` once, then '
              '`python3 checks/ledger_pin.py %s --write`, in this same pull request'
              % (name, CONFIGS[name]['command'], name), file=sys.stderr)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
