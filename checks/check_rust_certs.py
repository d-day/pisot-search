#!/usr/bin/env python3
"""The Rust certificate checkers must accept a real set of certificates and reject broken copies of it.

    python3 checks/check_rust_certs.py CHECKER [CHECKER ...]

The set is analysis/root_coordinate_cuts/certs/sample_t14_L8.tgz (one whole cell, t = 14, L = 8).
A checker that accepts a broken copy would break the proof without anything else failing.
A rejection is exit code 1; a crash or a usage error does not count as one.
"""
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile

SAMPLE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      'analysis', 'root_coordinate_cuts', 'certs', 'sample_t14_L8.tgz')
ACCEPTED = 'all certificates passed, all claims covered'
# The only certificate file for its branch and range of A_1.
ONE_FILE = 'root_t14_A0_L8_m0_c00_67_223.jsonl'


def negate_multiplier(folder):
    """One leaf certificate gets a multiplier with the wrong sign."""
    path = os.path.join(folder, ONE_FILE)
    with open(path) as f:
        records = [json.loads(line) for line in f]
    for r in records:
        if r.get('type') == 'leaf' and any(r.get('lam', {}).values()):
            r['lam'] = {name: -value for name, value in r['lam'].items()}
            break
    else:
        raise SystemExit(f'{ONE_FILE}: no leaf with a multiplier to negate')
    with open(path, 'w') as f:
        f.writelines(json.dumps(r, separators=(',', ':')) + '\n' for r in records)


def remove_file(folder):
    """A claim loses the certificates that cover part of it."""
    os.remove(os.path.join(folder, ONE_FILE))


BROKEN = {'negated multiplier': negate_multiplier, 'missing certificate file': remove_file}


def run(checker, folder):
    return subprocess.run([checker, folder, str(os.cpu_count() or 2)], capture_output=True, text=True)


def main(argv):
    case = None
    checkers = []
    i = 0
    while i < len(argv):
        if argv[i] == '--case' and i + 1 < len(argv):
            case = argv[i + 1]
            i += 2
        elif argv[i].startswith('--case='):
            case = argv[i].split('=', 1)[1]
            i += 1
        else:
            checkers.append(argv[i])
            i += 1
    if not checkers:
        raise SystemExit('usage: check_rust_certs.py [--case unchanged|negated|missing] CHECKER [CHECKER ...]')
    case_map = {'negated': 'negated multiplier', 'missing': 'missing certificate file'}
    if case is not None and case not in ('unchanged', 'negated', 'missing'):
        raise SystemExit(f'unknown --case {case!r}: expected unchanged, negated or missing')
    failed = []
    with tempfile.TemporaryDirectory() as tmp:
        good = os.path.join(tmp, 'good')
        with tarfile.open(SAMPLE) as tar:
            tar.extractall(good, filter='data')
        folders = {}
        for name, damage in BROKEN.items():
            if case is not None and case_map.get(case) != name:
                continue
            folders[name] = os.path.join(tmp, name.replace(' ', '_'))
            shutil.copytree(good, folders[name])
            damage(folders[name])
        cases = []
        if case is None or case == 'unchanged':
            cases.append(('unchanged sample', good, 0))
        cases.extend((n, f, 1) for n, f in folders.items())
        for checker in checkers:
            label = os.path.basename(checker)
            for name, folder, want in cases:
                r = run(checker, folder)
                ok = r.returncode == want and (want == 1 or ACCEPTED in r.stdout)
                print(f'{"ok  " if ok else "FAIL"} {label}: {name}: exit {r.returncode}, expected {want}', flush=True)
                if not ok:
                    failed.append(f'{label}: {name}')
                    print(r.stdout[-4000:], r.stderr[-4000:], sep='\n')
    if failed:
        raise SystemExit('FAILED: ' + '; '.join(failed))


if __name__ == '__main__':
    main(sys.argv[1:])
