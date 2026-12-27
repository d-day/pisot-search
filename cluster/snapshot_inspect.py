#!/usr/bin/env python3
"""Read what a frozen snapshot holds, and say whether the ledger on main already has it.

A program job (docs/JOBS.md, "Program jobs"); the whole recipe is docs/SNAPSHOT_INSPECT.md.

    python3 cluster/ops/job.py start inspect-e1-archive --node aws-east1 --code <commit> --workdir cluster \\
        --program "snapshot_inspect.py --out {out} --code {code} --alias aws-e1-archive" \\
        --what ... --learn ... --series ...

Before it runs, on the laptop: `snapshot_mount_setup.sh <cluster>` and `snapshot_volume.py attach`.

What it does, in order:
  1. mounts the node's one spare disk read-only with `sudo /usr/local/sbin/pisot-snapshot-mount mount`
  2. walks it once: sizes by folder (three levels deep), every `q_search_results.jsonl`, every `q_search_checkpoint/`
  3. compares each results file with the committed ledger of this commit (`q_search_results.jsonl` plus the
     gzip files in `muse-resume/pipeline/ledger/`): rows the ledger has, rows it lacks, rows that differ
  4. lists checkpoint cells and whether the ledger already has them
  5. unmounts, whatever happened, and writes `report.json` and `report.md` into --out

The report holds counts, file names, sizes and cell keys, and never the content of a file. The snapshot
is of a machine's whole disk and holds keys and settings; none of them is read or copied.

Exit status: 0 the report is written (it may say the snapshot holds results the ledger lacks: read it),
1 it could not mount or read, 75 stopped on request. A walk that ran out of time says so in the report
and exits 0 with `complete: false`: an incomplete look is undecided, never "nothing there".
"""
import argparse
import json
import os
import re
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ledger_archive  # noqa: E402

HELPER = '/usr/local/sbin/pisot-snapshot-mount'
RESULTS_NAME = 'q_search_results.jsonl'
CKPT_NAME = 'q_search_checkpoint'
CELL_RE = re.compile(r'(?:split|qparts|surv)_([AB])_t(\d+)_d(\d+)_L(\d+)')
SKIP_LISTING = ('.ssh', '.aws', '.config', '.gnupg')     # folders by these names are never listed in the report
MAX_KEYS_SHOWN = 40


class Stopped(Exception):
    pass


def on_term(signum, frame):
    raise Stopped()


def ledger_rows(code):
    """{(case, t, delta, L): (Q_count, number of survivors)} of the ledger in this commit."""
    pipe = os.path.join(code, 'muse-resume', 'pipeline')
    rows = {}
    path = os.path.join(pipe, RESULTS_NAME)
    if os.path.exists(path):
        with open(path, encoding='utf-8') as f:
            for ln in f:
                if ln.strip():
                    r = json.loads(ln)
                    rows[(r['case'], r['t'], r['delta'], r['L'])] = (r.get('Q_count'), len(r.get('survivors', [])))
    for p in ledger_archive.archive_files(os.path.join(pipe, 'ledger')):
        r = ledger_archive.read_record(p)
        rows[(r['case'], r['t'], r['delta'], r['L'])] = (r.get('Q_count'), len(r.get('survivors', [])))
    return rows


def compare_results(path, ledger):
    """How one results file stands against the ledger. Cell keys only; no row content."""
    same = differ = bad = total = 0
    missing, differing = [], []
    with open(path, encoding='utf-8', errors='replace') as f:
        for ln in f:
            if not ln.strip():
                continue
            total += 1
            try:
                r = json.loads(ln)
                key = (r['case'], r['t'], r['delta'], r['L'])
                sig = (r.get('Q_count'), len(r.get('survivors', [])))
            except (ValueError, KeyError, TypeError):
                bad += 1
                continue
            if key not in ledger:
                missing.append(key)
            elif ledger[key] != sig:
                differ += 1
                differing.append(key)
            else:
                same += 1
    return {'rows': total, 'in_ledger_same': same, 'in_ledger_differ': differ, 'unreadable': bad,
            'not_in_ledger': len(missing), 'not_in_ledger_cells': [list(k) for k in sorted(set(missing))[:MAX_KEYS_SHOWN]],
            'differ_cells': [list(k) for k in sorted(set(differing))[:MAX_KEYS_SHOWN]]}


def checkpoint_cells(ckpt_dir, ledger):
    """Cells with checkpoint files in a folder, the bytes each holds, and whether the ledger has the cell."""
    cells = {}
    newest = oldest = None
    for dirpath, _, names in os.walk(ckpt_dir):
        for n in names:
            m = CELL_RE.search(n) or CELL_RE.search(os.path.basename(dirpath))
            if not m:
                continue
            key = (m.group(1), int(m.group(2)), int(m.group(3)), int(m.group(4)))
            try:
                st = os.stat(os.path.join(dirpath, n))
            except OSError:
                continue
            c = cells.setdefault(key, {'files': 0, 'bytes': 0})
            c['files'] += 1
            c['bytes'] += st.st_size
            newest = st.st_mtime if newest is None else max(newest, st.st_mtime)
            oldest = st.st_mtime if oldest is None else min(oldest, st.st_mtime)
    out = [{'cell': list(k), 'files': v['files'], 'bytes': v['bytes'], 'in_ledger': k in ledger} for k, v in sorted(cells.items())]
    return {'cells': out, 'cells_not_in_ledger': sum(1 for c in out if not c['in_ledger']),
            'oldest': oldest, 'newest': newest}


def walk(root, ledger, max_seconds, clock=time.monotonic):
    """One pass over the mounted tree. Returns the findings and whether the pass finished."""
    start = clock()
    sizes, results, ckpts, files = {}, [], [], 0
    complete = True
    for dirpath, dirnames, names in os.walk(root, followlinks=False):
        if clock() - start > max_seconds:
            complete = False
            break
        rel = os.path.relpath(dirpath, root)
        top = '/' if rel == '.' else '/' + '/'.join(rel.split(os.sep)[:3])
        if CKPT_NAME in dirnames:
            ckpts.append(os.path.join(dirpath, CKPT_NAME))
        for n in names:
            files += 1
            fp = os.path.join(dirpath, n)
            try:
                st = os.lstat(fp)
            except OSError:
                continue
            blocks = getattr(st, 'st_blocks', None)      # disk use; Windows has none, and uses the file size
            sizes[top] = sizes.get(top, 0) + (blocks * 512 if blocks is not None else st.st_size)
            if n == RESULTS_NAME:
                results.append(fp)
    return {'complete': complete, 'files_seen': files, 'seconds': round(clock() - start, 1),
            'sizes': sizes, 'results_files': results, 'checkpoint_dirs': ckpts}


def inspect_tree(root, ledger, max_seconds=1800, clock=time.monotonic):
    found = walk(root, ledger, max_seconds, clock)
    rel = lambda p: '/' + os.path.relpath(p, root).replace(os.sep, '/')
    top = sorted(found['sizes'].items(), key=lambda kv: -kv[1])
    listed = [(p, b) for p, b in top if not any(part in SKIP_LISTING for part in p.split('/'))]
    return {
        'complete': found['complete'], 'files_seen': found['files_seen'], 'walk_seconds': found['seconds'],
        'total_bytes': sum(found['sizes'].values()),
        'biggest_folders': [{'path': p, 'bytes': b} for p, b in listed[:15]],
        'results_files': [dict(path=rel(p), size=os.path.getsize(p), **compare_results(p, ledger)) for p in found['results_files']],
        'checkpoint_dirs': [dict(path=rel(p), **checkpoint_cells(p, ledger)) for p in found['checkpoint_dirs']],
        'ledger_cells': len(ledger),
    }


def gb(n):
    return f'{n / 2 ** 30:.2f}'


def verdict(rep):
    """The one-line answer: does this snapshot hold anything the ledger lacks?"""
    if rep.get('error'):
        return 'UNDECIDED: ' + rep['error']
    missing = sum(f['not_in_ledger'] for f in rep['results_files'])
    differ = sum(f['in_ledger_differ'] for f in rep['results_files'])
    unread = sum(f['unreadable'] for f in rep['results_files'])
    ckpt = sum(d['cells_not_in_ledger'] for d in rep['checkpoint_dirs'])
    if not rep['complete']:
        return 'UNDECIDED: the walk ran out of time before it finished the disk'
    if missing or differ or unread or ckpt:
        return (f'READ BY A PERSON: {missing} result rows not in the ledger, {differ} that differ, {unread} unreadable, '
                f'{ckpt} checkpoint cells the ledger lacks')
    return 'COVERED: every result row is in the ledger and every checkpoint cell is finished there'


def markdown(rep, alias):
    L = [f'# Snapshot inspection: `{alias}`', '', f'**{verdict(rep)}**', '',
         f'The disk holds {gb(rep.get("total_bytes", 0))} GB in {rep.get("files_seen", 0):,} files '
         f'(walked in {rep.get("walk_seconds", 0)} s, `complete: {str(rep.get("complete")).lower()}`).',
         f'The ledger of this commit has {rep.get("ledger_cells", 0)} cells.', '']
    L += ['## Results files', '']
    for f in rep.get('results_files', []):
        L += [f'* `{f["path"]}`: {f["rows"]} rows, {gb(f["size"])} GB; `{f["in_ledger_same"]}` same as the ledger, '
              f'`{f["in_ledger_differ"]}` differ, `{f["not_in_ledger"]}` not in it, `{f["unreadable"]}` unreadable']
        if f['not_in_ledger_cells']:
            L += ['  * not in the ledger: ' + ', '.join('`%s%d.%d.%d`' % (c[0], c[1], c[2], c[3]) for c in f['not_in_ledger_cells'])]
    if not rep.get('results_files'):
        L += ['* none found']
    L += ['', '## Checkpoints', '']
    for d in rep.get('checkpoint_dirs', []):
        L += [f'* `{d["path"]}`: {len(d["cells"])} cells, `{d["cells_not_in_ledger"]}` not finished in the ledger']
        for c in d['cells']:
            if not c['in_ledger']:
                k = c['cell']
                L += [f'  * `{k[0]}{k[1]}.{k[2]}.{k[3]}`: {c["files"]} files, {c["bytes"]:,} bytes']
    if not rep.get('checkpoint_dirs'):
        L += ['* none found']
    L += ['', '## Biggest folders', '', '| Folder | GB |', '|---|---|']
    L += [f'| `{b["path"]}` | {gb(b["bytes"])} |' for b in rep.get('biggest_folders', [])]
    return '\n'.join(L) + '\n'


def sudo_helper(verb):
    p = subprocess.run(['sudo', '-n', HELPER, verb], capture_output=True, text=True)
    return p.returncode, p.stdout.strip().splitlines()[-1:] or [''], p.stderr.strip()


def write_report(out, rep, alias):
    os.makedirs(out, exist_ok=True)
    for name, text in (('report.json', json.dumps(rep, indent=1) + '\n'), ('report.md', markdown(rep, alias))):
        tmp = os.path.join(out, '.' + name + '.tmp')
        with open(tmp, 'w', encoding='utf-8', newline='\n') as f:
            f.write(text)
        os.replace(tmp, os.path.join(out, name))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--out', required=True, help='the job output folder ({out})')
    ap.add_argument('--code', default=os.path.dirname(HERE), help='top of the checked-out commit ({code})')
    ap.add_argument('--alias', default='snapshot', help='the frozen disk, for the report heading')
    ap.add_argument('--max-seconds', type=int, default=1800, help='stop walking after this long (default 1800)')
    ap.add_argument('--mount-root', help='test only: look in this folder instead of mounting a disk')
    a = ap.parse_args(argv)
    signal.signal(signal.SIGTERM, on_term)
    mounted = False
    rep, rc = {}, 0
    try:
        ledger = ledger_rows(a.code)
        root = a.mount_root
        if root is None:
            code, last, err = sudo_helper('mount')
            if code != 0:
                raise RuntimeError(f'could not mount the spare disk ({err or "no message"}); '
                                   f'was snapshot_mount_setup.sh run and the volume attached?')
            root, mounted = last[0], True
        rep = inspect_tree(root, ledger, a.max_seconds)
    except Stopped:
        rep, rc = {'error': 'stopped on request', 'complete': False}, 75
    except (OSError, RuntimeError, ValueError) as e:
        rep, rc = {'error': str(e), 'complete': False}, 1
    finally:
        if mounted:
            code, _, err = sudo_helper('umount')
            if code != 0:
                print('WARNING: the disk is still mounted: ' + err, file=sys.stderr)
    rep.setdefault('results_files', []); rep.setdefault('checkpoint_dirs', [])
    write_report(a.out, rep, a.alias)
    print(verdict(rep))
    return rc


if __name__ == '__main__':
    sys.exit(main())
