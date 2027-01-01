#!/usr/bin/env python3
"""Hash-pin for the committed certification (docs/TEST_AUDIT.md, issue #823).

    python3 checks/certify_pin.py            # CI: blob SHAs still match the pin?
    python3 checks/certify_pin.py --write    # after a full re-verification, refresh the pin

The full certification (`python3 cluster/certify_rows.py --check`, about 70-110 s) re-reads
the whole committed ledger and recheck evidence to rebuild docs/certified_rows.json. The
ledger blobs are immutable in the git tree, so re-running it against identical bytes proves
nothing new. Instead, checks/certify_pin.json records the git blob SHA of every input, of the
code that reads them (CODE_PATHS) and of the output, the date the full check last passed, and the verifier command. CI compares only
index blob SHAs (`git ls-files -s`): it reads no rows and downloads no blobs, and runs in
well under a second.

If a pinned blob changes, this check fails. In that same pull request, run the full
certification once by hand, then refresh the pin:

    python3 cluster/certify_rows.py --check
    python3 checks/certify_pin.py --write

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
PIN = os.path.join(HERE, 'certify_pin.json')
VERIFIER = 'cluster/certify_rows.py'
COMMAND = 'python3 cluster/certify_rows.py --check'
# The certification's code, not only its data: the repo files the verifier imports or reads
# and whose change could change its result (cell universe, cap tables, EMPTY rules, which
# ledger files are read).
CODE_PATHS = ('analysis/astra/walk_reviewed.json',
              'cluster/ledger_archive.py',
              'muse-resume/pipeline/committed_ledger.py',
              'muse-resume/pipeline/evidence.py',
              'muse-resume/pipeline/reconcile.py',
              'muse-resume/pipeline/row_origin.py',       # SEARCH_SWITCHES: which origin stamps must agree
              'muse-resume/pipeline/watch_status.py')


def pinned_paths():
    """Every git path whose bytes decide docs/certified_rows.json, plus the output itself."""
    paths = ['muse-resume/pipeline/q_search_results.jsonl',
             'certificates/recert_results.jsonl',
             'docs/certified_rows.json',
             VERIFIER,
             *CODE_PATHS]
    archive = os.path.join(REPO, 'muse-resume', 'pipeline', 'ledger')
    for root, _dirs, names in os.walk(archive):
        for name in sorted(names):
            if name.endswith(('.json.gz', '.json')):
                paths.append(os.path.relpath(os.path.join(root, name), REPO).replace(os.sep, '/'))
    return sorted(paths)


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


def check(pin_path=PIN, runner=git):
    """(ok, problems): every pinned path present, with the pinned blob SHA."""
    with open(pin_path, encoding='utf-8') as f:
        pin = json.load(f)
    want = {e['path']: e['blob_sha'] for e in pin['inputs']}
    got = blob_shas(sorted(want), runner)
    problems = []
    for path in sorted(want):
        if path not in got:
            problems.append('%s: not in the git index (renamed or removed?)' % path)
        elif got[path] != want[path]:
            problems.append('%s: blob %s, pin says %s' % (path, got[path], want[path]))
    return not problems, problems


def write(pin_path=PIN, date=None, runner=git):
    paths = pinned_paths()
    shas = blob_shas(paths, runner)
    missing = [p for p in paths if p not in shas]
    if missing:
        raise RuntimeError('not in the git index: %s' % ', '.join(missing))
    pin = {
        'ledger': 'muse-resume/pipeline/q_search_results.jsonl + muse-resume/pipeline/ledger/**',
        'date_verified': date or datetime.date.today().isoformat(),
        'verifier': {'path': VERIFIER, 'blob_sha': shas[VERIFIER], 'command': COMMAND},
        'inputs': [{'path': p, 'blob_sha': shas[p]} for p in paths],
    }
    with open(pin_path, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(pin, f, indent=1)
        f.write('\n')
    return pin


def main(argv=None, runner=git):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--write', action='store_true',
                    help='refresh the pin from the index (only after the full check passes)')
    ap.add_argument('--pin', default=PIN, help='pin file (default: checks/certify_pin.json)')
    args = ap.parse_args(argv)
    if args.write:
        pin = write(args.pin, runner=runner)
        print('[certify-pin] pinned %d blobs, verified %s by `%s`'
              % (len(pin['inputs']), pin['date_verified'], COMMAND))
        return 0
    ok, problems = check(args.pin, runner)
    if ok:
        print('[certify-pin] ledger blobs match the pin; full certification not re-run')
        return 0
    for p in problems:
        print('[certify-pin] %s' % p)
    print('[certify-pin] a pinned blob changed: run `%s` once, then '
          '`python3 checks/certify_pin.py --write`, in this same pull request' % COMMAND,
          file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(main())
