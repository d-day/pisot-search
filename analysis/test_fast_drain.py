"""Checks for the fast drain: SIGUSR2 makes a running enum_q save its place.

Run: python3 -m unittest analysis.test_fast_drain -v

Builds enum_q.c into a temporary folder; skipped without a C compiler or SIGUSR2.
The search must come out the same however often it is interrupted.
"""
import json
import os
import random
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from fractions import Fraction

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PIPE = os.path.join(REPO, 'muse-resume', 'pipeline')
sys.path.insert(0, PIPE)
CC = shutil.which('gcc') or shutil.which('cc')

try:
    import q_search as q
except ImportError as e:   # sympy / mpmath missing
    raise unittest.SkipTest(str(e))


@unittest.skipUnless(CC and hasattr(signal, 'SIGUSR2') and os.path.isdir('/proc'),
                     'needs a C compiler, SIGUSR2 and /proc')
class FastDrainTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        # A copy of the code with its own enum_q: pool processes may import afresh
        # (Python 3.14 no longer forks them), so patching q_search.ENUM_Q is not enough.
        cls.pipe = os.path.join(cls.tmp, 'repo', 'muse-resume', 'pipeline')
        os.makedirs(cls.pipe)
        for name in os.listdir(PIPE):
            if name.endswith(('.py', '.json', '.c')):
                shutil.copy(os.path.join(PIPE, name), cls.pipe)
        for name in ('analysis', 'cluster'):    # the pipeline finds these beside itself
            os.symlink(os.path.join(REPO, name), os.path.join(cls.tmp, 'repo', name))
        cls.exe = os.path.join(cls.pipe, 'enum_q')
        subprocess.run([CC, '-O2', '-o', cls.exe, os.path.join(cls.pipe, 'enum_q.c'), '-lm'], check=True)
        # As in a pool process: enum_q inherits "ignore" until it installs its handler.
        cls.old = signal.signal(signal.SIGUSR2, signal.SIG_IGN)

    @classmethod
    def tearDownClass(cls):
        signal.signal(signal.SIGUSR2, cls.old)
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def enum(self, t, L, ceil, spec, mode, stop_after=None, max_sec=600):
        """(lines, nodes, cursor), signalling SIGUSR2 after stop_after seconds."""
        args = [self.exe, str(t), str(L), str(ceil.numerator), str(ceil.denominator)]
        for lo, hi in q._spec_ranges(spec):
            args += [str(lo), str(hi or 0)]
        env = dict(os.environ, ENUM_Q_TRACE='2')
        if mode:
            env['ENUM_Q_MODE'] = mode
        if max_sec:
            env['ENUM_Q_MAX_SEC'] = str(max_sec)
        if q._spec_resume(spec):
            env['ENUM_Q_RESUME'] = ','.join(map(str, q._spec_resume(spec)))
        t_spam = time.time() + 0.05
        p = subprocess.Popen(args, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if stop_after == 0:   # keep asking from the start, to land before its first step
            while p.poll() is None and time.time() < t_spam:
                p.send_signal(signal.SIGUSR2)
        elif stop_after is not None:
            time.sleep(stop_after)
            p.send_signal(signal.SIGUSR2)
        out, err = p.communicate(timeout=300)
        self.assertEqual(p.returncode, 0, err)
        # owned: nodes counted once across split pieces (nodes_total recounts shared prefixes)
        nodes = sum(int(x) for x in err.split('nodes_owned:')[1].splitlines()[0].split())
        cur = [int(x) for x in err.split('RESUME_CURSOR')[1].split()] if 'RESUME_CURSOR' in err else None
        return out.splitlines(), nodes, cur

    CASES = [(6, 3, Fraction(12), None), (7, 2, Fraction(27, 2), None), (8, 5, None, 'A1')]

    def test_interrupted_search_is_the_same_search(self):
        rng = random.Random(7)
        stops = lines_seen = immediate = 0
        for t, L, ceil, mode in self.CASES:
            ceil = ceil or q.ceiling('A', t, 1, L)
            start = [[1, None]] * 3
            t0 = time.time()
            want, want_nodes, cur = self.enum(t, L, ceil, start, mode)
            full = time.time() - t0
            self.assertIsNone(cur)
            # At least 3 trials per case, and keep going (bounded) until this case has
            # actually been interrupted 18 times. How often SIGUSR2 lands before a piece
            # finishes is timing luck (on a fast or lightly loaded runner pieces finish
            # before the signal), so earning the stops here replaces assuming a fixed
            # trial count produces them (flaked at 37 and 50 stops on main, 2026-12-31,
            # against the >50 assertion below; the equality checks run every trial).
            trials = case_stops = 0
            while trials < 3 or (case_stops < 18 and trials < 12):
                trials += 1
                got, nodes, queue, budget = [], 0, [start], 60
                while queue:
                    spec = queue.pop(rng.randrange(len(queue)))
                    after = None
                    if budget:      # often at once: while it still walks the old cursor path
                        after = rng.choice([0, 0, 0.002, 0.004, rng.random() * full / 3])
                        budget -= 1
                    ls, n, cur = self.enum(t, L, ceil, spec, mode, after)
                    got += ls
                    nodes += n
                    if cur:
                        stops += 1; case_stops += 1
                        old = q._spec_resume(spec)
                        if old:     # never back before its own starting point
                            self.assertGreaterEqual(cur, old)
                            immediate += cur == old
                        queue += q._continue_specs(spec, cur, t, L, ceil)
                self.assertEqual(sorted(got), sorted(want))     # no Q line lost or doubled
                self.assertEqual(nodes, want_nodes)
            lines_seen += len(want)
        self.assertGreater(stops, 50)
        self.assertGreater(lines_seen, 100)
        print(f'[{stops} stops, {immediate} without progress, {lines_seen} Q lines]', end=' ')

    def test_caller_that_ignores_cursors_is_never_cut_short(self):
        t, L, ceil, mode = self.CASES[0]
        spec = [[1, None]] * 3
        want = self.enum(t, L, ceil, spec, mode)
        for after in (0, 0.002, 0.05):
            self.assertEqual(self.enum(t, L, ceil, spec, mode, after, max_sec=None), want)

    def worker(self, d, *extra):
        os.makedirs(d, exist_ok=True)
        env = dict(os.environ, PISOT_SHADOW_LEDGER_PATH=os.path.join(d, 'shadow_ledger.jsonl'))
        return subprocess.Popen(
            [sys.executable, os.path.join(self.pipe, 'worker.py'), '--t-min', '8', '--t-max', '8',
             '--caps-mode', 'certified', '--workers', '4', '--ckpt-dir', os.path.join(d, 'ck'),
             '--results-file', os.path.join(d, 'r.jsonl'), *extra],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env, cwd=d)

    def wait_for_handler(self, p, sig, limit=120):
        """Until the worker catches sig (or has ended). Before that, sig kills it by the
        default action; on a busy machine its imports alone can take several seconds."""
        end = time.time() + limit
        while p.poll() is None:
            with open(f'/proc/{p.pid}/status') as f:
                caught = int(f.read().split('SigCgt:')[1].split()[0], 16)
            if caught >> (sig - 1) & 1:
                return
            if time.time() > end:
                p.kill()
                self.fail(f'worker had no {sig.name} handler after {limit}s: {p.communicate()[0][-2000:]}')
            time.sleep(0.02)

    def results(self, d):
        with open(os.path.join(d, 'r.jsonl')) as f:
            rows = [json.loads(x) for x in f]
        return {(r['case'], r['t'], r['delta'], r['L']): (r['Q_count'], r['survivors'])
                for r in rows}

    def test_worker_drains_fast_and_resumes_to_the_same_results(self):
        a, b = os.path.join(self.tmp, 'a'), os.path.join(self.tmp, 'b')
        p_a = self.worker(a)
        drains = 0
        for sig in (signal.SIGUSR1, signal.SIGTERM):
            p = self.worker(b)
            self.wait_for_handler(p, sig)
            time.sleep(2.5)     # let it get into the search
            t0 = time.time()
            p.send_signal(sig)
            out, _ = p.communicate(timeout=300)
            if p.returncode == 0:
                break
            self.assertEqual(p.returncode, 75, out[-2000:])
            with open(os.path.join(b, 'last_drain.json')) as f:
                m = json.load(f)
            self.assertEqual((m['abandoned'], m['lost_core_sec'], m['signal']), (0, 0, sig.name))
            self.assertEqual(m['paused'] + m['finished'], m['in_flight'])
            self.assertLess(time.time() - t0, 15)
            drains += 1
        with open(os.path.join(b, 'shadow_ledger.jsonl')) as f:
            ends = [json.loads(x) for x in f if '"run_end"' in x]
        self.assertIn('drain_sec', ends[0]['drain'])
        p = self.worker(b)
        out, _ = p.communicate(timeout=900)
        self.assertEqual(p.returncode, 0, out[-2000:])
        out_a, _ = p_a.communicate(timeout=900)
        self.assertEqual(p_a.returncode, 0, out_a[-2000:])
        self.assertGreater(drains, 0)
        self.assertEqual(self.results(a), self.results(b))
        # Every row says it came from a proof run (no --test-run here); the temporary copy of
        # the code has no git history, so no commit is named (row_origin.py).
        for d in (a, b):
            with open(os.path.join(d, 'r.jsonl')) as f:
                origins = [json.loads(x)['origin'] for x in f]
            self.assertTrue(origins)
            for o in origins:
                self.assertEqual((o['v'], o['mode'], o['run']), (1, 'proof', ''))
                # Which cuts and caps produced the row (docs/t14-readiness/certification-problems.md).
                self.assertEqual(o['enum_q_version'], q.ENUM_Q_VERSION)
                self.assertRegex(o['caps_version'], r'^[0-9a-f]{12}$')
        print(f'[{drains} drains, last {m}]', end=' ')


if __name__ == '__main__':
    unittest.main()
