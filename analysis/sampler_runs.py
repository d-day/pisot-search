#!/usr/bin/env python3
"""The list of sampler runs the Cutboard page lets you pick from and compare (docs/sampler_runs.json).

Each run keeps only what a comparison needs: per cell the sampled size (log10 of tree nodes), its
relative standard error and the paths behind it. A run is added from the `sampler_data.json` that
a Sounding job (analysis/sounding_job.py) writes, so the numbers are never typed by hand.

  sampler_runs.py add sampler-2 --data ~/pisot-test-runs/sampler-2/out/sampler_data.json
  sampler_runs.py check                     validate docs/sampler_runs.json

This file does not change the Cutboard's own numbers (docs/sampler_data.json); it only keeps runs side by side.
"""
import argparse
import json
import os
import re
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNS = os.path.join(REPO, 'docs', 'sampler_runs.json')
ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,63}')
SAMPLED = 'sampled-fleet'


def cells_of(data):
    """[{t, L, log10, rel_se, paths}] for the sampled cells of a sampler_data.json, ordered by t then L."""
    out = [{'t': c['t'], 'L': c['L'], 'log10': c['sampled_log10'], 'rel_se': c['sampled_rel_se'], 'paths': c['paths']}
           for c in data['cells'] if c.get('sampled_log10') is not None]
    return sorted(out, key=lambda c: (c['t'], c['L']))


def run_from(data, run_id, label=None, when=None, where=None):
    """One run record from a job's sampler_data.json. ValueError when it has no sampled cells."""
    if not ID.fullmatch(run_id):
        raise ValueError(f'run id {run_id!r}: use letters, digits, . _ and -')
    cells = cells_of(data)
    if not cells:
        raise ValueError('that file has no sampled cells')
    s = data.get('sounding') or {}
    return {'id': run_id, 'label': label or run_id, 'date': when or str(s.get('generated', '')).split(' ')[0],
            'where': where or s.get('where', ''), 'paths_per_slice': s.get('paths_per_slice'), 'paths': s.get('paths'),
            'wall_sec': s.get('wall_sec'), 'cells': cells}


def problems(doc):
    """What is wrong with a runs file, as a list of sentences (empty when it is sound)."""
    out = []
    runs = doc.get('runs') if isinstance(doc, dict) else None
    if not isinstance(runs, list) or not runs:
        return ['"runs" must be a list with at least one run']
    ids = [r.get('id') for r in runs]
    if len(set(ids)) != len(ids):
        out.append('two runs have the same id')
    for r in runs:
        name = r.get('id')
        if not isinstance(name, str) or not ID.fullmatch(name):
            out.append(f'bad run id {name!r}')
            continue
        for k in ('label', 'date', 'where'):
            if not isinstance(r.get(k), str):
                out.append(f'{name}: {k} must be text')
        for k in ('paths_per_slice', 'paths', 'wall_sec'):
            if not isinstance(r.get(k), int) or isinstance(r.get(k), bool) or r[k] <= 0:
                out.append(f'{name}: {k} must be a positive whole number')
        keys = [(c.get('t'), c.get('L')) for c in r.get('cells') or []]
        if not keys:
            out.append(f'{name}: no cells')
        if len(set(keys)) != len(keys):
            out.append(f'{name}: a cell is listed twice')
        for c in r.get('cells') or []:
            if not (isinstance(c.get('log10'), (int, float)) and isinstance(c.get('rel_se'), (int, float))
                    and c['rel_se'] >= 0 and isinstance(c.get('paths'), int)):
                out.append(f'{name}: bad cell {c.get("t")}/{c.get("L")}')
                break
    return out


def load(path=RUNS):
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def save(doc, path=RUNS):
    bad = problems(doc)
    if bad:
        raise ValueError('; '.join(bad))
    runs = []
    for r in doc['runs']:       # one line per cell keeps the file short and a change of one cell readable
        head = json.dumps({k: v for k, v in r.items() if k != 'cells'}, indent=1)[:-2]
        cells = ',\n'.join('   ' + json.dumps(c) for c in r['cells'])
        runs.append(head.replace('\n', '\n ') + ',\n  "cells": [\n ' + cells.replace('\n', '\n ') + '\n  ]\n }')
    text = '{\n"runs": [\n ' + ',\n '.join(runs) + '\n]\n}\n'
    json.loads(text)            # never write what cannot be read back
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write(text)


def add(path, run, replace=False):
    """Append a run to the file at `path` (made if it is not there). A run with that id is refused unless replace."""
    doc = load(path) if os.path.exists(path) else {'runs': []}
    old = [r for r in doc['runs'] if r['id'] == run['id']]
    if old and not replace:
        raise ValueError(f'a run called {run["id"]} is already there; --replace overwrites it')
    doc['runs'] = [r for r in doc['runs'] if r['id'] != run['id']] + [run]
    save(doc, path)
    return doc


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    a = sub.add_parser('add', help='add a run from a job\'s sampler_data.json')
    a.add_argument('id')
    a.add_argument('--data', required=True, help='the sampler_data.json the job wrote')
    a.add_argument('--label', help='the name shown in the list (default: the id)')
    a.add_argument('--date', help='YYYY-MM-DD (default: from the file)')
    a.add_argument('--where', help='where it ran, e.g. "fleet: aws-east2, job sampler-2" (default: from the file)')
    a.add_argument('--replace', action='store_true')
    a.add_argument('--runs', default=RUNS)
    c = sub.add_parser('check', help='validate the runs file')
    c.add_argument('--runs', default=RUNS)
    args = ap.parse_args(argv)
    try:
        if args.cmd == 'check':
            bad = problems(load(args.runs))
            print('\n'.join(bad) if bad else f'{args.runs}: ok')
            return 1 if bad else 0
        with open(args.data, encoding='utf-8') as f:
            run = run_from(json.load(f), args.id, args.label, args.date, args.where)
        doc = add(args.runs, run, args.replace)
    except (OSError, ValueError, KeyError) as e:
        print(f'error: {e}', file=sys.stderr)
        return 2
    print(f'{args.runs}: {len(doc["runs"])} runs; added {run["id"]} with {len(run["cells"])} cells')
    return 0


if __name__ == '__main__':
    sys.exit(main())
