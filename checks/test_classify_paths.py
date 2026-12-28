"""Tests for checks/classify_paths.py, the Turnstile CI classifier. Synthetic path lists only."""
import os
import re
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import classify_paths as cp

ALL = dict(analysis=True, fleet=True, cluster=True, rust=True, enum=True)
NONE = dict(analysis=False, fleet=False, cluster=False, rust=False, enum=False)


def run(*paths, event='pull_request'):
    return cp.classify(list(paths), event)


def tiers(out):
    return {k: out[k] for k in cp.TIERS}


class LedgerChecks(unittest.TestCase):
    def test_ledger_and_its_readers_run_the_ledger_checks(self):
        for p in ('muse-resume/pipeline/q_search_results.jsonl', 'muse-resume/pipeline/ledger/t13/B_13_d0_L2.json.gz',
                  'muse-resume/pipeline/ledger/t13/B_13_d0_L2.compact.json', 'muse-resume/pipeline/evidence.py',
                  'checks/check_results.py', 'checks/check_survivors.py', 'checks/gitdiff.py', 'Makefile',
                  '.github/workflows/tests.yml'):
            self.assertTrue(cp.touches_ledger(['docs/x.md', p]), p)

    def test_other_changes_skip_the_ledger_checks(self):
        for p in ('docs/CI.md', 'analysis/foo.py', 'muse-resume/pipeline/worker.py', 'checks/check_docs.py',
                  'muse-resume/pipeline/ledger_notes.md', 'cluster/ledger_archive.py'):
            self.assertFalse(cp.touches_ledger([p]), p)
        self.assertFalse(cp.touches_ledger([]))

    def test_every_event_but_pull_request_runs_the_ledger_checks(self):
        for event in ('push', 'schedule', 'workflow_dispatch'):
            self.assertTrue(cp.touches_ledger([], event), event)

    def test_command_line(self):
        for text, want in (('docs/CI.md\n', 'ledger=false'), ('docs/CI.md\nchecks/gitdiff.py\n', 'ledger=true')):
            p = subprocess.run([sys.executable, os.path.join(HERE, 'classify_paths.py'), '--ledger'],
                               input=text, capture_output=True, text=True, check=True)
            self.assertEqual(p.stdout.strip(), want)


class Tiers(unittest.TestCase):
    def check(self, out, full=False, docs_only=False, **tier):
        want = dict(NONE, **tier)
        self.assertEqual((out['full'], out['docs_only'], tiers(out)), (full, docs_only, want))

    def test_docs_only_prose_no_test_reads(self):
        self.check(run('docs/DESIGN_SUMMARY.md', 'README.md', 'analysis/survivor_stats/README.md'), docs_only=True)
        self.check(run('docs/images/a.png', 'LICENSE'), docs_only=True)

    def test_empty_change_is_docs_only(self):
        self.check(run(), docs_only=True)

    def test_docs_a_test_reads_run_the_python_tiers(self):
        for p in ('docs/FABLE_REVIEW.md', 'docs/CUTS_AND_EXCLUSIONS.md', 'docs/COST_ACCOUNTING.md', 'AGENTS.md',
                  'docs/JOBS.md', 'rust/certcheck/README.md', '.gitignore'):
            self.check(run(p), analysis=True, fleet=True, cluster=True)

    def test_dashboard_page_and_fleet_json_run_analysis(self):
        for p in ('docs/dashboard.html', 'docs/fleet.json', 'docs/certified_rows.json', 'docs/exclusion_library.json',
                  'docs/dashboard_sim.js'):
            out = run(p)
            self.assertTrue(out['analysis'] and out['cluster'] and out['fleet'], p)
            self.assertFalse(out['docs_only'] or out['rust'] or out['enum'] or out['full'], p)

    def test_muse_resume_runs_enum_analysis_fleet_cluster(self):
        self.check(run('muse-resume/pipeline/worker.py'), enum=True, analysis=True, fleet=True, cluster=True)
        self.check(run('muse-resume/pipeline/enum_q.c'), enum=True, analysis=True, fleet=True, cluster=True)
        self.check(run('muse-resume/pipeline/q_search_results.jsonl'), enum=True, analysis=True, fleet=True, cluster=True)

    def test_checks_run_analysis_and_cluster(self):
        self.check(run('checks/check_docs.py'), analysis=True, cluster=True)

    def test_cluster_runs_cluster_fleet_and_analysis(self):
        self.check(run('cluster/ops/job.py'), analysis=True, fleet=True, cluster=True)

    def test_rust_runs_rust_and_analysis(self):
        self.check(run('rust/certsearch/src/main.rs'), rust=True, analysis=True)
        self.check(run('certificates/trace1_d16_certificate.json'), rust=True)
        self.check(run('checks/check_rust_certs.py'), rust=True, analysis=True, cluster=True)

    def test_dashboard_script_also_runs_fleet(self):
        self.check(run('analysis/dashboard_page.js'), analysis=True, fleet=True, cluster=False)

    def test_plumbing_runs_everything(self):
        for p in ('.github/workflows/tests.yml', '.github/workflows/other.yml', 'Makefile', 'checks/run_parallel.py',
                  'checks/classify_paths.py', 'cluster/requirements.txt', 'requirements.txt', 'analysis/requirements-dev.txt'):
            self.check(run(p), full=True, **ALL)

    def test_rename_from_code_into_docs_is_not_docs_only(self):
        # `git diff --name-only --no-renames` lists the old path and the new path.
        self.check(run('analysis/notes.py', 'docs/notes.md'), analysis=True)
        out = run('cluster/ops/README.txt', 'docs/README2.md')
        self.assertFalse(out['docs_only'])

    def test_one_code_file_among_docs_is_not_docs_only(self):
        out = run('docs/DESIGN_SUMMARY.md', 'analysis/foo.py')
        self.assertFalse(out['docs_only'])
        self.assertTrue(out['analysis'])

    def test_docs_file_adds_no_tier_of_its_own(self):
        # A README inside a tier's tree is prose; only the code beside it picks the tiers.
        self.check(run('rust/README.md', 'cluster/node/README.md'), docs_only=True)

    def test_unlisted_file_runs_only_the_fast_gate(self):
        self.check(run('benchmarks/history.jsonl'))

    def test_every_event_but_pull_request_runs_everything(self):
        for event in ('push', 'schedule', 'workflow_dispatch'):
            self.check(run(event=event), full=True, **ALL)

    def test_command_line_prints_the_outputs(self):
        p = subprocess.run([sys.executable, os.path.join(HERE, 'classify_paths.py'), '--event', 'pull_request'],
                           input='docs/dashboard.html\n', capture_output=True, text=True, check=True)
        lines = p.stdout.split()
        self.assertIn('analysis=true', lines)
        self.assertIn('docs_only=false', lines)
        self.assertIn('rust=false', lines)


def named_in(name, text):
    """True when `name` occurs in `text` and is not the tail of a longer path (`README.md` is not `rust/README.md`)."""
    for m in re.finditer(re.escape(name), text):
        if m.start() == 0 or not (text[m.start() - 1].isalnum() or text[m.start() - 1] in '_/.-'):
            return True
    return False


def tracked():
    try:
        out = subprocess.run(['git', 'ls-files'], cwd=REPO, capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return None
    return out.splitlines()


class TestsReadingDocs(unittest.TestCase):
    """A documentation file that a test names must be listed, or the classifier calls its change docs-only."""

    def test_every_documentation_file_a_test_names_is_listed(self):
        files = tracked()
        if files is None:
            self.skipTest('git is not available')
        sources = [f for f in files if os.path.basename(f).startswith('test_') and f.endswith(('.py', '.sh'))]
        sources += [f for f in files if f.startswith('checks/check_') and f.endswith('.py')]
        sources = [f for f in sources if f != 'checks/test_classify_paths.py']   # its sample paths are not reads
        text = {}
        for f in sources:
            with open(os.path.join(REPO, f), encoding='utf-8', errors='ignore') as fh:
                text[f] = fh.read()
        docs = [f for f in files if cp.is_docs_only(f) and f.endswith('.md') and f != 'LICENSE']
        missing = []
        for d in docs:
            base = os.path.basename(d)
            # A bare `README.md` is named by half the tests for unrelated reasons: match a README by its full
            # path, and a path only where no longer path contains it (`README.md` is not `rust/README.md`).
            names = (d,) if base == 'README.md' else (d, base)
            if d in cp.MENTIONED_ONLY:
                continue
            named = [f for f, t in text.items() if f != d and any(named_in(n, t) for n in names)]
            if named:
                missing.append('%s is named in %s' % (d, ', '.join(named[:3])))
        self.assertEqual(missing, [], 'add each to READ_BY_TESTS (a test opens it) or MENTIONED_ONLY (only a comment names it)')

    def test_listed_files_exist(self):
        files = tracked()
        if files is None:
            self.skipTest('git is not available')
        gone = sorted((cp.READ_BY_TESTS | cp.MENTIONED_ONLY) - set(files))
        self.assertEqual(gone, [], 'listed in checks/classify_paths.py but not in the repository')


if __name__ == '__main__':
    unittest.main()
