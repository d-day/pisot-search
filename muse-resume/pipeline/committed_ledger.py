"""The committed ledger's per-cell files, readable from this folder with the standard library only.

The committed ledger is q_search_results.jsonl plus one gzip file per big cell under ledger/
(cluster/ledger_archive.py writes them). Beside each cell file is a small summary,
`<cell>.compact.json`: the row as watch_status._compact_row keeps it, with the status of every
candidate run-length coded. The dashboard and recertify.py cannot open a cell file (one is
hundreds of MB), so they read these functions; cluster/ledger_archive.py imports them too, so the
format has one definition. A tool that needs full rows uses `archive()` for ledger_archive.iter_rows.
"""
import glob
import json
import os
import re
import sys

_NAME = re.compile(r'^([AB])_(\d+)_d([01])_L(\d+)\.json\.gz$')
COMPACT_SUFFIX = '.compact.json'


def archive():
    """cluster/ledger_archive.py: iter_rows and the rest (needs the whole repository)."""
    try:
        import ledger_archive
    except ImportError:
        here = os.path.dirname(os.path.abspath(__file__))
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(here)), 'cluster'))
        import ledger_archive
    return ledger_archive


def archive_dir_of(results_path):
    """The ledger/ folder that sits beside a results file, which may not exist."""
    return os.path.join(os.path.dirname(os.path.abspath(results_path)), 'ledger')


def archive_files(archive_dir):
    return sorted(glob.glob(os.path.join(archive_dir, 't*', '*.json.gz')))


def list_files(archive_dir, suffix='.json.gz'):
    """archive_files (or the summaries) for a program that must not miss one: glob skips a folder it
    cannot read, this raises. No archive folder at all means no files."""
    out = []
    try:
        folders = os.listdir(archive_dir)
    except FileNotFoundError:
        return out
    for d in (os.path.join(archive_dir, n) for n in folders if n.startswith('t')):
        try:
            out += [os.path.join(d, n) for n in os.listdir(d) if n.endswith(suffix) and not n.startswith('.')]
        except NotADirectoryError:
            continue
    return sorted(out)


def key_of_name(name):
    """(case, t, delta, L) a cell file is named for, or None."""
    m = _NAME.match(os.path.basename(name))
    return (m.group(1), int(m.group(2)), int(m.group(3)), int(m.group(4))) if m else None


def archived_keys(archive_dir):
    """Every archived cell, from file names only (nothing is opened)."""
    return {k for k in map(key_of_name, archive_files(archive_dir)) if k}


def summary_path(key, archive_dir):
    case, t, delta, L = key
    return os.path.join(archive_dir, f't{t}', f'{case}_{t}_d{delta}_L{L}{COMPACT_SUFFIX}')


def encode_compact(cr):
    """A compact row as plain JSON: tuples as lists, the status list run-length coded."""
    doc = {k: v for k, v in cr.items() if not k.startswith('_')}
    held = doc.pop('held', None)
    if held:                           # survivors whose direct test is unresolved (evidence.py)
        doc['held'] = sorted(held)
    found_q = doc.pop('found_q', None)
    if found_q:                        # Q of each solution; a summary from before this has none
        doc['found_q'] = found_q
    raw = cr.get('raw')
    if raw is None:
        doc['raw'] = None
        doc['fp'] = cr['_fp'][1]       # nothing undecided: the fingerprint is final
    else:
        runs = []
        for s in raw:
            if runs and runs[-1][0] == s:
                runs[-1][1] += 1
            else:
                runs.append([s, 1])
        doc['raw'] = runs
    return doc


def decode_compact(doc):
    """The compact row encode_compact was given."""
    cr = dict(doc)
    fp = cr.pop('fp', None)
    if cr.get('raw') is not None:
        cr['raw'] = [s for s, n in cr['raw'] for _ in range(n)]
    elif fp is not None:
        cr['_fp'] = ((), fp)
    cr['und'] = [tuple(x) for x in cr.get('und', [])]
    cr['found'] = [tuple(x) for x in cr.get('found', [])]
    cr['held'] = set(cr.get('held', ()))
    cr.setdefault('found_q', None if cr['found'] else [])      # None: it has solutions and does not name them
    return cr


def read_compact(path):
    with open(path, encoding='utf-8') as f:
        return decode_compact(json.load(f))


def paired_rows(archive_dir):
    """({cell: compact row}, {cell: path of its cell file}), or ValueError unless every cell file has a readable summary of its own cell and
    every summary has its cell file. For a program that must not miss a cell (compact_rows skips)."""
    cells, out, wrong = {}, {}, []
    for p in list_files(archive_dir):
        key = key_of_name(p)
        if key is None or key in cells:
            wrong.append(f'{os.path.basename(p)} is not named for one cell')
        cells[key] = p
    for p in list_files(archive_dir, COMPACT_SUFFIX):
        name = os.path.basename(p)
        try:
            cr = read_compact(p)
            key = cr['case'], cr['t'], cr['delta'], cr['L']
            if not isinstance(cr['n_surv'], int):
                raise ValueError('n_surv is not a number')
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            wrong.append(f'{name} cannot be read ({e!r})')
            continue
        if p != summary_path(key, archive_dir):
            wrong.append(f'{name} is the summary of another cell, {key}')
        elif key not in cells:
            wrong.append(f'{name} has no cell file')
        out[key] = cr
    wrong += [f'{os.path.basename(p)} has no usable summary' for key, p in cells.items() if key not in out]
    if wrong:
        raise ValueError(f'the ledger archive has {len(wrong)} unpaired file(s): ' + '; '.join(wrong[:10])
                         + '. See python3 cluster/ledger_archive.py summarize')
    return out, cells


def compact_rows(archive_dir):
    """The compact row of every archived cell that has a summary file."""
    for p in sorted(glob.glob(os.path.join(archive_dir, 't*', '*' + COMPACT_SUFFIX))):
        try:
            yield read_compact(p)
        except (OSError, ValueError, KeyError, TypeError):
            continue
