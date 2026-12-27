#!/usr/bin/env python3
"""Check a folder of certificates with the Rust checker on many nodes: stage it once, then check one group per item.

`--certs FOLDER` (certcheck_run.py) gives a folder to rust/certcheck-fast on one node.  The checker works through the folder
one group at a time ("cell T CASE L MASK", or "file NAME" for a leaf file), and a group is self-contained, so many nodes can
share the folder if each checks whole groups.  This is the same plan as recheck_item.py (which does it for the Python checker),
and it uses the SAME staged copy: `recheck_item.py stage` makes it, and the groups of recheck.plan are the groups of the Rust
checker (checked below, by a port of the Rust grouping, when `certcheck_item.py stage` makes the copy).

  certcheck_item.py stage FOLDER OUT
      On the node that holds FOLDER.  Does what `recheck_item.py stage` does, then checks that the Rust checker would make the
      same groups from FOLDER, with the same claims, and refuses the staging if it would not.

  certcheck_item.py make-items --stage JOB [--expect-sha256 H] [--mode fast|exact|both]
      On every node of the job.  Prints one item per group of the staged copy (the same list on every node).  The payload names
      the group as the checker names it, and the checking mode (certcheck_run.py's PISOT_TEST_CERTCHECK_MODE, default fast).

  certcheck_item.py ITEM_FILE ITEM_OUT WORKERS
      One item.  Builds the checker once per node (see below), fetches the group the way recheck_item.py does (sizes and
      SHA-256 checked, files kept outside ITEM_OUT), runs `certcheck-fast FOLDER WORKERS` on that one-group folder, and writes
      ITEM_OUT/result.json.  The fetched files are removed afterwards.

  certcheck_item.py summarise --manifest FILE --results FILE [--out FILE]
      Adds the items up with the numbers and the words of certcheck_run.py (its Run.totals; "passed" only if the checker
      said so for every group).  It passes only if every group of the manifest has a complete answer that matches the
      manifest, all from ONE checker binary, ONE checker source and ONE mode.

Why the folder is checked as a folder and not with `certcheck --files`: `--files` makes one group named "files" and gives it no
claims (main.rs), so a group's claims would not be checked.  Directory mode finds the claims file of the group by what is in it.

The binary: `rust/build.sh certcheck-fast` builds it on the node from the job's commit, once per node.  Items that run side by side
wait for one build (a lock file), the build goes to a temporary folder that is renamed into place, and a binary is reused only if
the SHA-256 written next to it is its own and the source hash (rust/certcheck-fast, rust/build.sh) is the one this commit has.
Every result carries the binary's SHA-256 (`checker_sha256`), the source hash (`recheck_sha256`) and the mode; the summary refuses
to pass if they differ between items.

A group whose certificates fail, or whose claims are uncovered, makes its item FAIL (exit status 3, answer kept in result.json);
a crash, an unreadable or mismatching file or a checker that did not run exits 1 with "complete": false.  Either way the job ends
INCOMPLETE and never shows "passed" (see recheck_item.py).  Nothing here decides any mathematics, and nothing counts toward the proof.
"""
import argparse
import contextlib
import gzip
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time

try:
    import fcntl
except ImportError:                      # not Linux: nothing runs items there, and the lock cannot be taken
    fcntl = None

BASE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(BASE))
if BASE not in sys.path:
    sys.path.insert(0, BASE)
import certcheck_run as cr  # noqa: E402
import recheck_item as ri  # noqa: E402

CRATE = cr.CRATE
VERSION = 1
MODES = cr.MODES
SOURCE_FILES = ('rust/build.sh', f'rust/{CRATE}/Cargo.toml', f'rust/{CRATE}/Cargo.lock')
SOURCE_DIRS = (f'rust/{CRATE}/src',)
GROUP_NAME_RE = re.compile(r'(cell -?\d+ [AB][01] -?\d+ -?\d+|file [A-Za-z0-9_][A-Za-z0-9._-]{0,200})')
SUMMARY_RE = re.compile(r'groups (\d+); certificates: (\d+) checked, (\d+) failed; root claims: (\d+) checked, (\d+) uncovered; '
                        r'leaf claims: (\d+) checked, (\d+) uncovered$')
FAST_PATH_RE = re.compile(r'fast path: (\d+) accepted, (\d+) left to the exact function; disagreements \(CERTCHECK_MODE=both\): (\d+);')
RESULT_PASSED = 'RESULT: all certificates passed, all claims covered'
RESULT_FAILED = 'RESULT: FAILED'
SELFTEST_TIMEOUT_S = 900
CHILD_ENV_DROP = ('CERTCHECK_SKIP', 'CERTCHECK_WORST_START', 'CERTCHECK_MSGS', 'CERTCHECK_DETAIL')   # change what is printed, not verdicts


class Refused(Exception):
    """The checker cannot be had on this node (missing tools, build failed, lock unavailable)."""


class Crashed(Exception):
    """The checker did not give an answer that can be read: not a verdict."""


# ---- the groups of the Rust checker ---------------------------------------------------------------------------------

def group_name(key):
    """The name the Rust checker gives the group of a manifest key: 'cell T CASE L MASK' or 'file NAME'."""
    if isinstance(key, (list, tuple)) and len(key) == 2 and key[0] == 'leaf' and isinstance(key[1], str):
        name = f'file {key[1]}'
    elif (isinstance(key, (list, tuple)) and len(key) == 4 and all(type(x) is int for x in (key[0], key[2], key[3]))
          and key[1] in ('A0', 'A1', 'B0', 'B1')):
        name = f'cell {key[0]} {key[1]} {key[2]} {key[3]}'
    else:
        raise ValueError(f'not a group key: {key!r}')
    if not GROUP_NAME_RE.fullmatch(name):
        raise ValueError(f'not a group name the checker can print back: {name!r}')
    return name


def _i64(text):
    """Rust's str::parse::<i64>: an optional sign and ASCII digits, in range."""
    if not re.fullmatch(r'[+-]?[0-9]+', text):
        return None
    v = int(text)
    return v if -(1 << 63) <= v < (1 << 63) else None


def cell_of_name(b):
    """(t, case, L, mask) of a root-mode file name, as main.rs `cell_of_name` reads it, else None."""
    for prefix in ('root_', 'fb_', 'l2_'):
        if b.startswith(prefix):
            rest = b[len(prefix):]
            break
    else:
        return None
    it = rest.split('_')
    if len(it) < 5:
        return None
    t = _i64(it[0][1:]) if it[0].startswith('t') else None
    L = _i64(it[2][1:]) if it[2].startswith('L') else None
    m = _i64(it[3][1:]) if it[3].startswith('m') else None
    if t is None or it[1] not in ('A0', 'A1', 'B0', 'B1') or L is None or m is None:
        return None
    return t, it[1], L, m


def _lines(path):
    with (gzip.open(path, 'rt') if path.endswith('.gz') else open(path)) as f:
        return f.read().splitlines()


def rust_view(folder):
    """What `certcheck-fast FOLDER` makes of a folder, by a port of main.rs: ({group name: [files]}, {group name: claim lines},
    [orphans: claims that name no group]).  The port exists to compare the staged copy with the checker's own grouping before
    anything is checked; at run time the binary's own list of groups (CERTCHECK_GROUPS) is compared as well."""
    groups, claims, orphan = {}, {}, []
    for b in sorted(os.listdir(folder)):
        p = os.path.join(folder, b)
        if not (b.endswith('.jsonl') or b.endswith('.jsonl.gz')):
            continue
        cell = cell_of_name(b)
        if cell:
            groups.setdefault('cell %d %s %d %d' % cell, []).append(b)
        elif b.startswith('claims'):
            for line in _lines(p):
                if not line.strip():
                    continue
                try:
                    v = json.loads(line)
                except ValueError:
                    key = 'cell unreadable'
                else:
                    v = v if isinstance(v, dict) else {}
                    num = lambda k: v[k] if type(v.get(k)) is int else -1      # serde_json as_i64: an integer, not 14.0
                    key = 'cell %d %s %d %d' % (num('t'), v['case'] if isinstance(v.get('case'), str) else '?', num('L'), num('mask'))
                claims.setdefault(key, []).append(line)
        else:
            groups['file ' + b] = [b]
    for k, v in claims.items():
        if k not in groups:
            orphan.append(f'{k} ({len(v)} claims)')
    return groups, {k: v for k, v in claims.items() if k in groups}, orphan


def check_same_groups(manifest, folder):
    """'' if the Rust checker would make exactly the groups of the manifest from FOLDER and every claim finds its group; else what
    differs.  (A claim the checker cannot place, such as one whose t is written 14.0, would be an orphan there and fail the item.)"""
    groups, claims, orphan = rust_view(folder)
    want = {}
    for g in manifest['groups']:
        want[group_name(g['key'])] = g
    if orphan:
        return f'the checker would see claims that belong to no group: {orphan[:3]}'
    if set(groups) != set(want):
        extra, lacking = sorted(set(groups) - set(want))[:3], sorted(set(want) - set(groups))[:3]
        return f'the checker would make other groups than the staged copy: it only sees {extra}, it does not see {lacking}'
    return ''


# ---- stage and items ------------------------------------------------------------------------------------------------

def stage(folder, out):
    """The staged copy of recheck_item.py, then the check that the Rust checker groups FOLDER the same way.  If it does not,
    manifest.json is removed again (a copy without it is not a staged copy) and the staging is refused."""
    manifest = ri.stage(folder, out)
    problem = check_same_groups(manifest, folder)
    if problem:
        os.remove(os.path.join(out, 'manifest.json'))
        raise SystemExit(f'ERROR: {problem}; the staged copy was not completed')
    return manifest


def make_items(manifest, stage_id, expect='', mode='fast'):
    if mode not in MODES:
        raise SystemExit(f'ERROR: --mode must be one of {", ".join(MODES)}, not {mode!r}')
    items = ri.make_items(manifest, stage_id, expect)
    names = []
    for (item_id, payload), g in zip(items, manifest['groups']):
        try:
            payload['group'] = group_name(g['key'])
        except ValueError as e:
            raise SystemExit(f'ERROR: {e}')
        payload['mode'] = mode
        names.append(payload['group'])
    if len(set(names)) != len(names):
        raise SystemExit('ERROR: two groups of the staged copy would have the same name for the checker')
    return items


# ---- the binary -----------------------------------------------------------------------------------------------------

def source_sha256(repo=REPO):
    """One hash of everything the binary is made from: the crate (sources, Cargo.toml, Cargo.lock) and rust/build.sh
    (which pins the toolchain)."""
    names = list(SOURCE_FILES)
    for d in SOURCE_DIRS:
        for root, _, files in os.walk(os.path.join(repo, d)):
            names += [os.path.relpath(os.path.join(root, f), repo).replace(os.sep, '/') for f in files]
    h = hashlib.sha256()
    for rel in sorted(set(names)):
        h.update(rel.encode() + b'\0' + ri.recheck_run.sha256_of(os.path.join(repo, rel)).encode() + b'\n')
    return h.hexdigest()


def _build_with_script(out_dir, rust_home, repo, log):
    env = dict(os.environ)
    if rust_home:
        env['PISOT_RUST_HOME'] = rust_home
    p = subprocess.Popen(['bash', os.path.join(repo, 'rust', 'build.sh'), CRATE, out_dir], env=env, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True, start_new_session=True)
    try:
        text, _ = p.communicate()
    except BaseException:                   # asked to stop (SIGTERM) while building: take cargo down with the script
        with contextlib.suppress(OSError):
            os.killpg(p.pid, signal.SIGKILL)
        raise
    for line in text.splitlines():
        log(line)
    path = os.path.join(out_dir, CRATE)
    return path if p.returncode == 0 and os.path.exists(path) else None


def _selftest(path, run=subprocess.run):
    try:
        p = run([path, '--selftest'], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=SELFTEST_TIMEOUT_S, check=False)
    except (OSError, subprocess.TimeoutExpired) as e:
        return f'did not run: {e}'
    ok = p.returncode == 0 and 'RESULT: self-test passed' in p.stdout
    return '' if ok else f'ended with status {p.returncode}: {p.stdout.strip()[-200:]}'


def _valid(folder, src_sha):
    """The binary of a finished build in FOLDER, if its meta.json says it was built from `src_sha` and the file still has the
    SHA-256 written there; else None."""
    try:
        with open(os.path.join(folder, 'meta.json')) as f:
            meta = json.load(f)
        path = os.path.join(folder, CRATE)
        if (meta.get('source_sha256') == src_sha and os.access(path, os.X_OK)
                and ri.recheck_run.sha256_of(path) == meta.get('binary_sha256')):
            return dict(meta, path=path)
    except (OSError, ValueError, AttributeError):
        pass
    return None


def ensure_binary(root, repo=REPO, rust_home=None, log=print, which=None, build=None, commit='', selftest=_selftest):
    """The checker binary for this commit, built once per node.  Returns {'path', 'binary_sha256', 'source_sha256', 'built'}.
    `root` holds one folder per source hash (certcheck-<16 hex digits>/ with the binary and meta.json) and its lock file.
    Items running side by side wait for the first one's build; a build that fails leaves nothing behind that a later call would
    take for a binary.  `build(out_dir)` stands in for rust/build.sh in tests (returns the binary's path or None)."""
    src = source_sha256(repo)
    name = f'certcheck-{src[:16]}'
    final = os.path.join(root, name)
    hit = _valid(final, src)               # the common case needs neither the lock nor the build tools
    if hit:
        return dict(hit, built=False)
    if fcntl is None:
        raise Refused('this node cannot take the lock that makes the items share one build (needs Linux)')
    os.makedirs(root, exist_ok=True)
    with open(os.path.join(root, name + '.lock'), 'a+') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            log('another item is building the checker; waiting for it')
            fcntl.flock(lock, fcntl.LOCK_EX)
        hit = _valid(final, src)           # the one that held the lock may have built it
        if hit:
            return dict(hit, built=False)
        lacking = cr.missing_build_tools(which)
        if lacking and build is None:
            raise Refused('this node has no ' + ', '.join(lacking) + ': install them once as a user with sudo '
                          '(sudo apt-get install -y ' + ' '.join(cr.BUILD_TOOLS) + '), then the items will be tried again')
        for stale in os.listdir(root):                       # left by a build that was killed: nobody else builds now
            if stale.startswith(f'.{name}.build-'):
                shutil.rmtree(os.path.join(root, stale), ignore_errors=True)
        tmp = os.path.join(root, f'.{name}.build-{os.getpid()}')
        os.makedirs(tmp)
        try:
            log(f'building {CRATE} (source {src[:16]}); the first time takes a few minutes')
            path = build(tmp) if build else _build_with_script(tmp, rust_home, repo, log)
            if not path or not os.path.exists(path):
                raise Refused('the checker could not be built; see the lines above')
            bad = selftest(path)
            if bad:
                raise Refused(f'the checker was built but its own --selftest {bad}')
            os.chmod(path, 0o755)
            meta = {'version': VERSION, 'source_sha256': src, 'binary_sha256': ri.recheck_run.sha256_of(path), 'commit': commit,
                    'built_ts': int(time.time())}
            if os.path.abspath(path) != os.path.join(tmp, CRATE):
                shutil.move(path, os.path.join(tmp, CRATE))
            with open(os.path.join(tmp, 'meta.json'), 'w') as f:
                json.dump(meta, f)
            shutil.rmtree(final, ignore_errors=True)        # a folder that is not a valid build (we hold the lock)
            os.rename(tmp, final)
            tmp = None
        finally:
            if tmp:
                shutil.rmtree(tmp, ignore_errors=True)
        hit = _valid(final, src)
        if not hit:
            raise Refused('the checker was built but is not readable where it was put')
        return dict(hit, built=True)


# ---- running the checker on one group -------------------------------------------------------------------------------

def parse_run(stdout, stderr, rc, expect, mode):
    """The answer of one run of `certcheck-fast FOLDER` over a folder holding the one group `expect`.  Returns the answer dict
    (rc 0: passed; rc 1: a failed certificate or claim) or raises Crashed.  The counts come from the CERTCHECK_GROUP line, as
    in certcheck_run.py, and must agree with the printed summary line."""
    out_lines, err_lines = stdout.splitlines(), stderr.splitlines()
    listed = [json.loads(l.split(' ', 1)[1]) for l in err_lines if l.startswith('CERTCHECK_GROUPS ')]
    if len(listed) != 1 or [g.get('name') for g in listed[0].get('groups', [])] != [expect]:
        raise Crashed(f'the checker did not see the one group {expect!r}: it listed {[g.get("name") for l in listed for g in l.get("groups", [])][:4]}')
    done = [json.loads(l.split(' ', 1)[1]) for l in err_lines if l.startswith('CERTCHECK_GROUP ')]
    if len(done) != 1 or done[0].get('name') != expect:
        raise Crashed(f'the checker reported {len(done)} finished groups, not the one group {expect!r}')
    g = done[0]
    for k in cr.Run.COUNTS:
        if type(g.get(k)) is not int or g[k] < 0:
            raise Crashed(f'the checker\'s group line has no count {k}')
    if not isinstance(g.get('failed'), bool) or not isinstance(g.get('sec'), (int, float)):
        raise Crashed('the checker\'s group line has no verdict or no time')
    sums = [SUMMARY_RE.fullmatch(l) for l in out_lines]
    sums = [m for m in sums if m]
    if len(sums) != 1:
        raise Crashed(f'the checker printed {len(sums)} summary lines, not 1')
    n, certs, cfail, rootc, rootu, leafc, leafu = (int(x) for x in sums[0].groups())
    if (n, certs, cfail, rootc, rootu, leafc, leafu) != (1, g['certs'], g['certs_failed'], g['claims'], g['claims_uncovered'],
                                                         g['leaf_claims'], g['leaf_claims_uncovered']):
        raise Crashed('the printed summary does not agree with the group line')
    results = [l for l in out_lines if l.startswith('RESULT:')]
    if len(results) != 1 or results[0] not in (RESULT_PASSED, RESULT_FAILED):
        raise Crashed(f'the checker printed no clear RESULT line: {results[:2]}')
    fast = [FAST_PATH_RE.search(l) for l in err_lines]
    fast = [m for m in fast if m]
    disagree = int(fast[0].group(3)) if fast else None
    if mode == 'both' and disagree is None:
        raise Crashed('mode both: the checker printed no count of disagreements')
    orphans = [l[:300] for l in out_lines if l.startswith('CLAIMS WITHOUT CERTIFICATE FILES')]
    failed_by_counts = bool(g['certs_failed'] or g['claims_uncovered'] or g['leaf_claims_uncovered'] or g['bad_records'])
    if g['failed'] != failed_by_counts:
        raise Crashed('the checker\'s group line says "failed" and its counts say otherwise')
    if rc == 0:
        if results[0] != RESULT_PASSED or g['failed'] or orphans:
            raise Crashed('the checker exited 0 but its output says a group failed')
    elif rc == 1:
        if results[0] != RESULT_FAILED or not (g['failed'] or orphans):
            raise Crashed('the checker exited 1 but its output does not show what failed')
    else:
        raise Crashed(f'the checker ended with status {rc}')
    shown = [l[:300] for l in out_lines if not l.startswith('  t=') and not SUMMARY_RE.fullmatch(l)
             and not l.startswith(('least negative', 'of the root claims', 'level 2:', 'RESULT:'))][:5]
    return {'rc': rc, 'group': expect, 'mode': mode, 'failed': rc != 0,
            'leaves': [g['certs'], g['certs_failed']], 'claims': [g['claims'], g['claims_uncovered']],
            'qclaims': [g['leaf_claims'], g['leaf_claims_uncovered']], 'sec': g['sec'], 'table': [],
            'counts': {k: g[k] for k in cr.Run.COUNTS}, 'worst': g.get('worst_so_far'), 'disagree': disagree or 0,
            'fast_path': fast[0].group(0) if fast else None, 'orphans': orphans[:1],
            'fastbug': [l[:300] for l in err_lines if l.startswith('FASTBUG')][:3],
            'bad': shown if rc else []}


def child_env(env, mode):
    out = {k: v for k, v in env.items() if k not in CHILD_ENV_DROP}
    out.update(CERTCHECK_PROGRESS='1', CERTCHECK_MODE=mode)
    return out


def run_item(item_file, item_out, source, workers=1, get_binary=None, env=None, runner=subprocess.run, scratch=None, commit=''):
    """Check one group.  `get_binary()` returns ensure_binary's dict.  Returns the exit status (0 passed, 3 a certificate or claim
    failed, 1 anything else)."""
    env = os.environ if env is None else env
    with open(item_file) as f:
        payload = json.load(f)
    os.makedirs(item_out, exist_ok=True)
    mode, expect = payload.get('mode', 'fast'), payload.get('group')
    if mode not in MODES:
        return ri._fail(item_out, f'bad checking mode {mode!r}')
    if not (isinstance(expect, str) and GROUP_NAME_RE.fullmatch(expect)):
        return ri._fail(item_out, f'the item names no group the checker can print back: {expect!r}')
    try:
        info = get_binary()
    except (Refused, OSError) as e:
        return ri._fail(item_out, f'no checker binary: {e}')

    def check(paths):
        folder = os.path.dirname(os.path.abspath(paths[0]))
        # the folder holds the group's files and nothing else; the binary reads every .jsonl in it
        if sorted(os.listdir(folder)) != sorted(os.path.basename(p) for p in paths):
            raise Crashed(f'the group folder holds other files than the group: {sorted(os.listdir(folder))[:4]}')
        try:
            p = runner([info['path'], folder, str(max(1, int(workers)))], env=child_env(env, mode), stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, text=True, check=False)
        except OSError as e:
            raise Crashed(f'the checker could not be started: {e}')
        try:
            answer = parse_run(p.stdout, p.stderr, p.returncode, expect, mode)
        except (ValueError, AttributeError) as e:                   # a group line that is not JSON
            raise Crashed(f'the checker\'s output could not be read: {e!r}')
        answer['commit'] = commit
        for line in answer['fastbug']:
            print('LOOK: ' + line, flush=True)
        return answer
    return ri.run_item(item_file, item_out, source, check, info['binary_sha256'], info['source_sha256'], scratch)


# ---- the verdict ----------------------------------------------------------------------------------------------------

def _worst_key(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def summarise(manifest, results):
    """The verdict of the whole check from the manifest and the items' results: the numbers of certcheck_run.Run.totals() and
    its words ("passed" or "FAILED").  A group with no complete answer is missing: the run is incomplete and has not passed.
    Answers must come from one binary, one source and one mode, and each must be for the group the manifest has at that place."""
    names = [group_name(g['key']) for g in manifest['groups']]
    answers, missing = {}, []
    binaries, sources, modes = set(), set(), set()
    for i, g in enumerate(manifest['groups']):
        r = results.get(g['id'])
        a = r.get('answer') if isinstance(r, dict) else None
        if not (r and r.get('complete') is True and isinstance(a, dict) and r.get('gid') == g['id']
                and r.get('inputs') == manifest['inputs_sha256'] and r.get('digest') == g['digest']
                and r.get('key') == g['key'] and r.get('cell') == g['cell'] and r.get('checker_sha256') and r.get('recheck_sha256')
                and a.get('group') == names[i] and a.get('mode') in MODES and isinstance(a.get('counts'), dict)
                and set(a['counts']) == set(cr.Run.COUNTS) and all(type(v) is int for v in a['counts'].values())
                and isinstance(a.get('failed'), bool) and isinstance(a.get('sec'), (int, float)) and r.get('rc') == a.get('rc')
                and a['failed'] == bool(a.get('rc'))):
            missing.append(g['id'])
            continue
        answers[i] = a
        binaries.add(r['checker_sha256'])
        sources.add(r['recheck_sha256'])
        modes.add(a['mode'])
    one = len(binaries) <= 1 and len(sources) <= 1 and len(modes) <= 1
    mode = next(iter(modes)) if len(modes) == 1 else 'mixed'
    plan = [{'name': n, 'files': 0, 'bytes': g['bytes'], 'claims': 0} for n, g in zip(names, manifest['groups'])]
    with tempfile.TemporaryDirectory() as d:
        run = cr.Run(d, plan, None, mode)                 # the class certcheck_run.py keeps its totals with
        worst = None
        for i, g in enumerate(manifest['groups']):
            a = answers.get(i)
            if a is None:
                continue
            line = dict(a['counts'], name=names[i], failed=a['failed'], sec=a['sec'], worst_so_far=a.get('worst'))
            run._count(line)
            w = _worst_key(a.get('worst'))
            if w is not None and (worst is None or w > worst[0]):
                worst = (w, a['worst'])
        for c in run.cells:
            run.close_if_done(c)                          # a cell is finished when all its groups are, failed or not
        run.disagree = sum(a['disagree'] for a in answers.values() if isinstance(a.get('disagree'), int))
        totals = run.totals()
    totals['worst'] = worst[1] if worst else None
    complete = not missing
    failed = [names[i] for i, a in answers.items() if a['failed']]
    passed = bool(complete and one and not failed and answers)
    conflicting = sorted(i for i, r in results.items() if r is None)
    totals.update(complete=complete, passed=passed, missing=len(missing), missing_groups=missing[:20],
                  conflicting=conflicting[:20], binaries=sorted(binaries), sources=sorted(sources), modes=sorted(modes),
                  inputs_sha256=manifest['inputs_sha256'])
    if not one and answers:
        totals['mixed'] = True
    totals['result'] = 'passed' if passed else ('FAILED' if failed else 'incomplete')
    return totals


# ---- command line ---------------------------------------------------------------------------------------------------

def _binary_root(env):
    return env.get('PISOT_CERTCHECK_BIN') or os.path.join(env.get('PISOT_DATA') or '/var/lib/pisot/data', 'certcheck_bin')


def _commit(env):
    """The commit the program runs from, as the harness wrote it to program.json next to the output folder; '' if unknown."""
    out = env.get('PISOT_OUT')
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(out)), 'program.json')) as f:
            sha = str(json.load(f).get('sha', ''))
        return sha if re.fullmatch(r'[0-9a-f]{40}', sha) else ''
    except (OSError, ValueError, AttributeError, TypeError):
        return ''


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    mode = argv[0] if argv and argv[0] in ('stage', 'make-items', 'summarise') else None
    if mode == 'stage':
        ap = argparse.ArgumentParser(prog='certcheck_item.py stage')
        ap.add_argument('folder')
        ap.add_argument('out')
        a = ap.parse_args(argv[1:])
        m = stage(a.folder, a.out)
        print(f'staged {m["input_files"]} files as {len(m["groups"])} groups, grouped the same way by the Rust checker; '
              f'inputs sha256 {m["inputs_sha256"]}', flush=True)
        return 0
    if mode in ('make-items', 'summarise'):
        ap = argparse.ArgumentParser(prog=f'certcheck_item.py {mode}')
        ap.add_argument('--stage', required=mode == 'make-items', help='the id of the staging job')
        ap.add_argument('--stage-dir', help='read the staged copy from this folder instead of S3')
        if mode == 'make-items':
            ap.add_argument('--expect-sha256', default='')
            ap.add_argument('--mode', default='fast', help='fast, exact or both (PISOT_TEST_CERTCHECK_MODE of certcheck_run.py)')
        else:
            ap.add_argument('--results', required=True)
            ap.add_argument('--manifest', help='the manifest.json of the staging job, fetched with aws s3 cp')
            ap.add_argument('--out')
        a = ap.parse_args(argv[1:])
        if mode == 'summarise' and a.manifest:
            if os.path.basename(a.manifest) != 'manifest.json':
                raise SystemExit('ERROR: --manifest is the file manifest.json of the staging job')
            source = ri.Source(folder=os.path.dirname(os.path.abspath(a.manifest)))
        elif a.stage:
            source = ri.source_for(a.stage, folder=a.stage_dir)
        else:
            raise SystemExit('ERROR: summarise needs --manifest FILE, or --stage JOB with --stage-dir')
        manifest = ri.read_manifest(source)
        if mode == 'make-items':
            for item_id, payload in make_items(manifest, a.stage, a.expect_sha256, a.mode):
                print(json.dumps({'id': item_id, 'payload': payload}))
            return 0
        out = summarise(manifest, ri.read_results(a.results))
        text = json.dumps(out, indent=1)
        if a.out:
            ri._write_json(a.out, out)
        print(text)
        return 0 if out['passed'] else 1
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('item_file')
    ap.add_argument('item_out')
    ap.add_argument('workers', type=int, nargs='?', default=1)      # threads of the checker for this one group
    a = ap.parse_args(argv)
    with open(a.item_file) as f:
        stage_id = json.load(f).get('stage')
    env = dict(os.environ)
    signal.signal(signal.SIGTERM, lambda signum, frame: sys.exit(128 + signum))     # the checker is killed, the fetched files removed
    root, commit = _binary_root(env), _commit(env)
    return run_item(a.item_file, a.item_out, ri.source_for(stage_id, folder=env.get('PISOT_RECHECK_STAGE_DIR')), a.workers,
                    lambda: ensure_binary(root, rust_home=env.get('PISOT_RUST_HOME') or (
                        os.path.join(env['PISOT_DATA'], 'rust') if env.get('PISOT_DATA') else None), commit=commit),
                    env=env, commit=commit)


if __name__ == '__main__':
    sys.exit(main())
