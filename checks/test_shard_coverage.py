"""Every test file runs in CI, and in exactly one job.

A test file that no job runs stops guarding anything without anyone noticing. This reads the
real recipes (`make -n test-analysis-N`), asks `checks/run_parallel.py --list` what each job
would run, and compares with the files on disk.

Run: python3 -m unittest checks.test_shard_coverage -v   (needs `make`)
"""
import glob
import os
import re
import shlex
import shutil
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
RUN_PARALLEL = os.path.join(HERE, 'run_parallel.py')

# Test files that no CI job runs today. This list is the ONLY way for a file to be unrun; a new
# file that is not in a job and not here fails the test. Each entry says why, and the test also
# fails when an entry is no longer unrun, so the list cannot go stale.
# Moving a file out of this list means giving it a job in the `Makefile` (a decision for Drew).
# Nightly only (ANALYSIS_NIGHTLY in the Makefile): no shard runs these; the nightly schedule
# runs them through `test-analysis-nightly`, and `make test-analysis` still runs them locally.
NIGHTLY = {'analysis/test_cube_pair_consts_a.py', 'analysis/test_cube_pair_fp16_eval.py'}

KNOWN_UNRUN = {
    'analysis/test_certify_rows.py': 'pulled from CI on 2026-12-27 on purpose (ANALYSIS_PULLED in the Makefile)',
    'analysis/test_v04_bounds.py': 'needs a built enum_q and numpy; run by hand (docs/FABLE_REVIEW.md)',
    'analysis/test_run_report.py': 'a command-line tool for run reports, not a test',
    'cluster/node/test_code.sh': 'a helper that cluster/node/run.sh calls to copy code for a test run, not a test',
}

PIECE = re.compile(r'^(?P<mod>[\w.]+) \[(?P<k>\d+)/(?P<n>\d+)\]$')


def _make_n(target):
    out = subprocess.run(['make', '-n', target, 'TEST_JOBS=4'], cwd=REPO, capture_output=True,
                         text=True, check=True).stdout
    return out.replace('\\\n', ' ')


def _listed(recipe):
    """Labels `run_parallel.py --list` prints for each run_parallel.py line of a recipe."""
    labels = []
    for ln in recipe.splitlines():
        if 'run_parallel.py' not in ln or ln.lstrip().startswith(('printf', 'echo')):
            continue
        argv = shlex.split(ln.split(' & p1=')[0].strip())
        argv = [sys.executable, RUN_PARALLEL] + argv[argv.index('checks/run_parallel.py') + 1:] + ['--list']
        res = subprocess.run(argv, cwd=REPO, capture_output=True, text=True, check=True)
        labels += [x.split(None, 1)[1].strip() for x in res.stdout.splitlines() if x.strip()]
    return labels


def _files_of(labels, whole=True):
    """Map job labels to test files. With `whole`, pieces of one module must all be there, each once."""
    files, pieces = [], {}
    for lbl in labels:
        m = PIECE.match(lbl)
        if m:
            pieces.setdefault(m.group('mod'), []).append((int(m.group('k')), int(m.group('n'))))
        else:
            files.append(lbl.replace('\\', '/'))
    for mod, got in pieces.items():
        n = got[0][1]
        if whole:
            assert sorted(got) == [(k, n) for k in range(1, n + 1)], (mod, got)
        files.append(mod.replace('.', '/') + '.py')
    return files


@unittest.skipUnless(shutil.which('make'), 'needs make')
class ShardCoverage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.labels = [_listed(_make_n(f'test-analysis-{n}')) for n in range(1, 7)]
        cls.shards = [_files_of(x, whole=False) for x in cls.labels]
        cls.whole = _files_of(_listed(_make_n('test-analysis')))
        # What else runs: every other recipe and CI line, as text.
        cls.other = _make_n('test-cluster') + _make_n('test-fleet') + _make_n('test-shell')
        with open(os.path.join(REPO, 'Makefile'), encoding='utf-8') as f:
            cls.makefile = f.read()

    def test_the_six_jobs_run_what_the_whole_target_runs_each_once(self):
        labels = [x for job in self.labels for x in job]
        self.assertEqual(len(labels), len(set(labels)), 'a suite is in two jobs')
        flat = _files_of(labels)       # also checks every piece of a split module is there, once
        self.assertGreater(len(self.whole), 40)
        self.assertEqual(sorted(set(flat) | NIGHTLY), sorted(self.whole))
        self.assertFalse(set(flat) & NIGHTLY, 'a nightly-only file is back in a shard')

    def test_the_nightly_target_runs_the_nightly_files(self):
        recipe = _make_n('test-analysis-nightly')
        for rel in NIGHTLY:
            dotted = rel[:-3].replace('/', '.')
            self.assertIn(dotted, recipe, f'{rel} is not in the test-analysis-nightly recipe')

    def test_no_job_is_empty_or_far_heavier_than_the_rest(self):
        import json
        with open(os.path.join(HERE, 'shard_weights.json'), encoding='utf-8') as f:
            weights = json.load(f)
        loads = []
        for n in range(1, 7):
            lbls = _listed(_make_n(f'test-analysis-{n}'))
            self.assertTrue(lbls, f'test-analysis-{n} runs nothing')
            loads.append(sum(weights.get(x, 5.0) for x in lbls))
        self.assertLess(max(loads) - min(loads), 0.25 * max(loads), loads)

    def test_every_analysis_test_file_is_in_a_job_or_known_unrun(self):
        on_disk = {p.replace('\\', '/') for p in
                   (os.path.relpath(x, REPO) for x in glob.glob(os.path.join(REPO, 'analysis', 'test_*.py')))}
        in_jobs = {f for shard in self.shards for f in shard} | NIGHTLY
        # test_test_runs.py is the fleet tier's (FLEET_SHARDS), not an analysis job's.
        in_jobs |= {f for f in on_disk if f in self.other or f'{f} ' in self.other}
        unrun = on_disk - in_jobs
        self.assertEqual(unrun, {f for f in KNOWN_UNRUN if f.startswith('analysis/')},
                         'a test file runs in no job; add it to a job or, if on purpose, to KNOWN_UNRUN')

    def test_every_cluster_and_checks_test_is_run_or_known_unrun(self):
        files = []
        for pat in ('cluster/**/test_*.py', 'cluster/**/test_*.sh'):
            files += glob.glob(os.path.join(REPO, pat), recursive=True)
        unrun = set()
        for path in files:
            rel = os.path.relpath(path, REPO).replace('\\', '/')
            dotted = rel[:-3].replace('/', '.')
            if rel not in self.makefile and dotted not in self.makefile:
                unrun.add(rel)
        # checks/test_*.py all run through `discover -s checks` (asserted next).
        self.assertIn('discover -s checks -p test_*.py', self.makefile)
        self.assertEqual(unrun, {f for f in KNOWN_UNRUN if f.startswith('cluster/')},
                         'a cluster test is in no Makefile recipe; add it or, if on purpose, to KNOWN_UNRUN')

    def test_test_run_sh_runs_all_three_parts_once_in_the_cluster_jobs(self):
        # `bash cluster/node/test_run.sh N` runs part N of the script; the three parts are all of it.
        parts = []
        for target in ('test-cluster-rest-1', 'test-cluster-rest-2'):
            parts += re.findall(r'cluster/node/test_run\.sh (\w+)', _make_n(target))
        self.assertEqual(sorted(parts), ['1', '2', '3'])
        # and the whole-script targets (`test-shell`, no argument) still run it all
        self.assertIn('bash cluster/node/test_run.sh"', self.makefile)

    def test_known_unrun_files_exist(self):
        for rel in KNOWN_UNRUN:
            self.assertTrue(os.path.exists(os.path.join(REPO, rel)), f'{rel} is gone: drop it from KNOWN_UNRUN')


if __name__ == '__main__':
    unittest.main()
