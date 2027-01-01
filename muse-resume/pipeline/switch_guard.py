#!/usr/bin/env python3
"""Refuse proof work from t = 14 on code that cannot write every search switch (issue #942).

From t = 14, cluster/certify_rows.py refuses a row unless every cell record carries all of
row_origin.SEARCH_SWITCHES and they agree.  Code older than a switch writes none of it, so a t >= 14
proof job on that code would run for hours and then be refused at certification.  This module makes
it fail at the start instead.  Three places use it:

  * `job.py start` (cluster/ops/job.py) for a proof job whose pin is too old:  refusal_for_pin().
  * a node, in cluster/node/job_code.sh, after it made the pinned checkout and before it starts that
    checkout's run.sh:  `python3 switch_guard.py guard --tree <pinned checkout> --need <node checkout> ...`.
  * the worker itself (worker.py), before it works a t >= 14 proof cell:  origin_problems().

Which code writes the records: the PINNED checkout.  A pinned job runs `<data>/code/<pin>/cluster/node/run.sh`,
so the worker, enum_q and row_origin all come from the pin; only job_loop.py, cluster/jobs.py and the
idle run.sh stay the node's own (cluster/node/job_code.sh, docs/JOBS.md "Pinned code").  A job without a
pin (older jobs, and test jobs started with --pin none) runs the node's own checkout.

The rule follows the code, not a commit id: the switches the certifier needs are the keys of
SEARCH_SWITCHES in the row_origin.py it will run against, and a commit can write them when ITS
row_origin.py defines the same keys (worker._search_switches refuses to start without a value for each
one, and analysis/test_row_origin.py keeps the two lists equal).  A later switch therefore needs no edit here.
Reading `git show <commit>:muse-resume/pipeline/row_origin.py` needs only the local repository.

Standard library only.
"""
import argparse
import ast
import os
import subprocess
import sys

STAMPED_FROM_T = 14          # the same number as cluster/certify_rows.STAMPED_FROM_T (analysis/test_switch_guard.py checks)
ROW_ORIGIN = 'muse-resume/pipeline/row_origin.py'


def switch_names(source):
    """The names in `SEARCH_SWITCHES = {...}` of a row_origin.py source text, in order; None when it defines none."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return None
    for node in tree.body:
        targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
        if any(isinstance(t, ast.Name) and t.id == 'SEARCH_SWITCHES' for t in targets) and isinstance(node.value, ast.Dict):
            return [k.value for k in node.value.keys if isinstance(k, ast.Constant) and isinstance(k.value, str)]
    return None


def _git(repo, *args):
    try:
        p = subprocess.run(['git', '-C', repo, *args], capture_output=True, text=True, encoding='utf-8',
                           errors='replace', timeout=30, check=False)
    except (OSError, subprocess.SubprocessError):
        return None, ''
    return p.returncode, p.stdout


def switches_of_commit(repo, ref):
    """(names, None) for the switches the commit's row_origin.py defines, or (None, why not).  A commit from before
    row_origin.py existed defines none: ([], None)."""
    rc, _ = _git(repo, 'cat-file', '-e', f'{ref}^{{commit}}')
    if rc is None:
        return None, 'git could not be run'
    if rc != 0:
        return None, f'{str(ref)[:12]} is not a commit in {repo}'
    rc, _ = _git(repo, 'cat-file', '-e', f'{ref}:{ROW_ORIGIN}')
    if rc != 0:
        return [], None
    rc, text = _git(repo, 'show', f'{ref}:{ROW_ORIGIN}')
    names = switch_names(text) if rc == 0 else None
    if names is None:
        return None, f'{ROW_ORIGIN} at {str(ref)[:12]} could not be read'
    return names, None


def switches_of_tree(folder):
    """(names, None) for the row_origin.py in a checked-out folder, or (None, why not)."""
    path = os.path.join(folder, *ROW_ORIGIN.split('/'))
    try:
        with open(path, encoding='utf-8') as f:
            names = switch_names(f.read())
    except OSError:
        return None, f'{path} cannot be read'
    return (names, None) if names is not None else (None, f'{path} defines no SEARCH_SWITCHES')


def top_t(t_max, cells=()):
    """The highest t a job covers: that of its named cells (`B13.1.7` is t = 13), else its t_max; None if neither."""
    ts = []
    for c in cells or ():
        digits = ''.join(ch for ch in str(c).split('.')[0] if ch.isdigit())
        if digits:
            ts.append(int(digits))
    if ts:
        return max(ts)
    return t_max if isinstance(t_max, int) and not isinstance(t_max, bool) else None


def needs_switches(proof, t_max, cells=()):
    """True for proof work that reaches t >= STAMPED_FROM_T.  Test jobs and lower t are never checked."""
    top = top_t(t_max, cells)
    return bool(proof) and top is not None and top >= STAMPED_FROM_T


def _fix_text(missing, what):
    return (f'{what} does not define the search switch{"es" if len(missing) > 1 else ""} {", ".join(missing)} '
            f'that cluster/certify_rows.py requires on every cell record from t = {STAMPED_FROM_T}: its rows '
            f'would be refused at certification after the search had run')


def refusal_for_pin(repo, pin, need, t_max, cells=(), proof=True, job_id=''):
    """The error text for a proof job that reaches t >= 14 on a pin that cannot write every switch, or None.
    `need` is the list of switch names the certifier requires (switches_needed).  Reads git only."""
    if not needs_switches(proof, t_max, cells):
        return None
    name = f'{job_id}: ' if job_id else ''
    have, why = switches_of_commit(repo, pin) if pin else (None, None)
    if not pin:
        return (f'{name}a proof job that reaches t = {STAMPED_FROM_T} must be pinned, so that the code that writes its '
                'records can be checked. Leave out --pin.')
    if have is None:
        return f'{name}cannot check pin {pin[:12]}: {why}. Run "git fetch origin", then start the job again.'
    missing = [n for n in need if n not in have]
    if not missing:
        return None
    return (f'{name}this proof job reaches t = {top_t(t_max, cells)}, and pin {pin[:12]} '
            + _fix_text(missing, 'has a row_origin.py that')
            + '. To fix it: run "git fetch origin" and leave out --pin (a proof job runs on origin/main), and if '
            'main is still too old, merge the switch change into main first. Update the nodes too '
            '(cluster/ops/update.sh).')


def switches_needed(repo, checkout):
    """What the certifier requires: the switches of this checkout's row_origin.py together with those of origin/main
    as this clone last fetched it (the later of the two can only add names).  (names, None) or (None, why not)."""
    have, why = switches_of_tree(checkout)
    if have is None:
        return None, why
    names = list(have)
    other, _ = switches_of_commit(repo, 'origin/main')
    for n in other or ():
        if n not in names:
            names.append(n)
    return names, None


def origin_problems(origin, proof, cells):
    """For the worker: the switches missing from, or badly written in, `origin` (the dict it will stamp into every
    row), as text, when it is about to work proof cells (tuples with t in [1]) at t >= STAMPED_FROM_T; else [].
    `row_origin` is imported here because the worker has it on its path and a checkout may not."""
    import row_origin
    if not proof or not any(c[1] >= STAMPED_FROM_T for c in cells):
        return []
    bad = []
    for name, ok in row_origin.SEARCH_SWITCHES.items():
        if name not in origin:
            bad.append(f'{name} is missing')
        elif not ok(origin[name]):
            bad.append(f'{name} {origin[name]!r} is not written the way this switch is')
    return bad


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    sub = p.add_subparsers(dest='cmd', required=True)
    g = sub.add_parser('guard', help='a node: may the pinned checkout do this proof work? exit 2 if not')
    g.add_argument('--tree', required=True, help='the pinned checkout the node is about to run')
    g.add_argument('--need', required=True, help='the node\'s own checkout: what the certifier needs is read from it')
    g.add_argument('--mode', default='')
    g.add_argument('--t-max', type=int, default=0)
    g.add_argument('--cells', default='')
    a = p.parse_args(argv)
    cells = [c for c in a.cells.split(',') if c]
    if not needs_switches(a.mode == 'proof', a.t_max, cells):
        return 0
    need, why = switches_of_tree(a.need)
    if need is None:
        print(f'refused: cannot tell what the certifier requires ({why})')
        return 2
    have, why = switches_of_tree(a.tree) if os.path.isdir(a.tree) else (None, f'{a.tree} is not a folder')
    if have is None:
        have = []           # a pinned checkout from before row_origin.py
    missing = [n for n in need if n not in have]
    if missing:
        print('refused: this proof job reaches t = %s and ' % top_t(a.t_max, cells)
              + _fix_text(missing, 'the pinned code') + '. Start the job again on newer code '
              '(job.py start with no --pin, after "git fetch origin"), and update this node (cluster/ops/update.sh)')
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
