"""The committed ledger's per-cell files, readable from this folder with the standard library only.

The committed ledger is q_search_results.jsonl plus one gzip file per big cell under ledger/
(cluster/ledger_archive.py writes them). Beside each cell file is a small summary,
`<cell>.compact.json`: the row as watch_status._compact_row keeps it, with the status of every
candidate run-length coded. The dashboard and recertify.py cannot open a cell file (one is
hundreds of MB), so they read these functions; cluster/ledger_archive.py imports them too, so the
format has one definition. A tool that needs full rows uses `archive()` for ledger_archive.iter_rows.

Reference-only files: ledger/reference_only.json lists cell files kept in git for checking later but
not part of the committed ledger (B14.1.5 from test run e1prof-b14-1, decided 2026-12-31). Every
function here except reference_files() leaves them and their summaries out, so nothing counts them,
shows their cell as done or refuses to run it again. The cell's next record is `<cell>.r2.json.gz`
(cell_file() gives the name), so it never collides with the kept file.
"""
import glob
import json
import os
import re
import sys

_NAME = re.compile(r'^([AB])_(\d+)_d([01])_L(\d+)(?:\.r([2-9]|[1-9]\d+))?\.json\.gz$')
COMPACT_SUFFIX = '.compact.json'
REFERENCE_LIST = 'reference_only.json'
REFERENCE_FIELDS = ('file', 'line_sha256', 'date', 'decided_by', 'reason')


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


def reference_entries(archive_dir):
    """{path of a reference-only cell file: its entry in <archive_dir>/reference_only.json}. No list means
    none. A list that cannot be read raises ValueError: a file must never count by mistake."""
    path = os.path.join(archive_dir, REFERENCE_LIST)
    try:
        with open(path, encoding='utf-8') as f:
            doc = json.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        raise ValueError(f'{path} cannot be read ({e!r})')
    out = {}
    for e in doc.get('files', []) if isinstance(doc, dict) else [None]:
        if not isinstance(e, dict) or any(not isinstance(e.get(k), str) or not e[k] for k in REFERENCE_FIELDS):
            raise ValueError(f'{path}: every entry needs ' + ', '.join(REFERENCE_FIELDS))
        rel = e['file']
        if key_of_name(rel) is None or rel.count('/') != 1 or not rel.startswith('t'):
            raise ValueError(f'{path}: {rel!r} is not t<t>/<cell file>')
        out[os.path.normpath(os.path.join(archive_dir, rel))] = e
    return out


def is_reference(path, archive_dir, entries=None):
    """True if `path` is a reference-only cell file, or the summary of one."""
    if path.endswith(COMPACT_SUFFIX):
        path = path[:-len(COMPACT_SUFFIX)] + '.json.gz'
    refs = reference_entries(archive_dir) if entries is None else entries
    return os.path.normpath(path) in refs


def reference_files(archive_dir):
    """The reference-only cell files that exist (for tools that check or compare against them)."""
    return sorted(p for p in reference_entries(archive_dir) if os.path.exists(p))


def summary_of(path):
    """The summary file beside a cell file."""
    return path[:-len('.json.gz')] + COMPACT_SUFFIX


def cell_file(key, archive_dir):
    """Where the committed record of a cell is, or goes: <cell>.json.gz, or <cell>.r2.json.gz (r3, ...) when the
    names before it are reference-only."""
    case, t, delta, L = key
    refs = reference_entries(archive_dir)
    n = 1
    while True:
        p = os.path.join(archive_dir, f't{t}', f'{case}_{t}_d{delta}_L{L}' + (f'.r{n}' if n > 1 else '') + '.json.gz')
        if os.path.normpath(p) not in refs:
            return p
        n += 1


def archive_files(archive_dir):
    refs = reference_entries(archive_dir)
    return sorted(p for p in glob.glob(os.path.join(archive_dir, 't*', '*.json.gz')) if not is_reference(p, archive_dir, refs))


def summary_files(archive_dir):
    """Every summary file except those of reference-only cell files (a folder that cannot be read is skipped)."""
    refs = reference_entries(archive_dir)
    return sorted(p for p in glob.glob(os.path.join(archive_dir, 't*', '*' + COMPACT_SUFFIX))
                  if not is_reference(p, archive_dir, refs))


def list_files(archive_dir, suffix='.json.gz', reference=False):
    """archive_files (or the summaries) for a program that must not miss one: glob skips a folder it
    cannot read, this raises. No archive folder at all means no files. Reference-only files are left
    out unless reference=True."""
    refs = {} if reference else reference_entries(archive_dir)
    out = []
    try:
        folders = os.listdir(archive_dir)
    except FileNotFoundError:
        return out
    for d in (os.path.join(archive_dir, n) for n in folders if n.startswith('t')):
        try:
            out += [os.path.join(d, n) for n in os.listdir(d) if n.endswith(suffix) and not n.startswith('.')
                    and not is_reference(os.path.join(d, n), archive_dir, refs)]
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
    """The summary file of a cell's committed record (cell_file)."""
    return summary_of(cell_file(key, archive_dir))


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
    for p in summary_files(archive_dir):
        try:
            yield read_compact(p)
        except (OSError, ValueError, KeyError, TypeError):
            continue
