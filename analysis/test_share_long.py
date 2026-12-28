"""Checks for sharing long pieces (PISOT_SHARE_LONG_SEC): idle cores get part of a
running piece, and the search still gives the same results.

Run: python3 -m unittest analysis.test_share_long -v
"""
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PIPE = os.path.join(REPO, 'muse-resume', 'pipeline')
sys.path.insert(0, PIPE)
CC = shutil.which('gcc') or shutil.which('cc')

try:
    import worker
except ImportError as e:   # sympy / mpmath missing
    raise unittest.SkipTest(str(e))


class PickTest(unittest.TestCase):
    """Which pieces are asked to stop."""

    def share(self, running, idle, asked, min_sec=10):
        with mock.patch.object(worker, '_running_enum_q', return_value=running), \
                mock.patch.object(worker.os, 'kill') as kill:
            n = worker._share_long_pieces(idle, min_sec, asked)
        self.assertEqual(n, kill.call_count)
        return [c.args[0] for c in kill.call_args_list]

    @unittest.skipUnless(hasattr(signal, 'SIGUSR2'), 'needs SIGUSR2')
    def test_oldest_first_one_per_idle_core_and_only_once(self):
        running = [(90, 1, 11), (50, 2, 12), (20, 3, 13), (4, 4, 14)]
        asked = set()
        self.assertEqual(self.share(running, 2, asked), [1, 2])
        self.assertEqual(self.share(running, 9, asked), [3])      # 4 is too young
        self.assertEqual(self.share(running, 9, asked), [])
        # The same pid with another start time is another process.
        self.assertEqual(self.share([(30, 1, 99)], 1, asked), [1])
        self.assertEqual(asked, {(1, 99)})                        # gone ones are forgotten

    def test_setting(self):
        for raw, want in (('', 0), ('0', 0), ('10', 10), (' 2.5 ', 2.5), ('x', 0), ('-1', 0),
                          ('nan', 0), ('inf', 0)):
            with mock.patch('builtins.print'):
                self.assertEqual(worker.share_long_sec({'PISOT_SHARE_LONG_SEC': raw}), want, raw)
        self.assertEqual(worker.share_long_sec({}), 0)            # off unless asked for

    def test_fanout_and_low_water_settings(self):
        for raw, want in (('', 0), ('0', 0), ('4', 4), ('16', 16), ('17', 0), ('-1', 0), ('x', 0)):
            with mock.patch('builtins.print'):
                self.assertEqual(worker.share_fanout({'PISOT_SHARE_FANOUT': raw}), want, raw)
        for raw, want in (('', 0), ('0', 0), ('12', 12), ('128', 128), ('129', 0), ('-1', 0), ('x', 0)):
            with mock.patch('builtins.print'):
                self.assertEqual(worker.share_low_water({'PISOT_SHARE_LOW_WATER': raw}), want, raw)
        self.assertEqual(worker.share_request_count(32, 32, 0, low_water=0), 0)
        self.assertEqual(worker.share_request_count(32, 28, 0, low_water=0), 4)
        self.assertEqual(worker.share_request_count(32, 32, 2, low_water=8), 6)
        self.assertEqual(worker.share_request_count(32, 20, 6, low_water=8), 12)
        self.assertEqual(worker.share_request_count(32, 32, 10, low_water=8), 0)

    def test_fan_out_children_exact_partition(self):
        import q_search as q
        from fractions import Fraction
        # Resume spec + near sibling + wide outermost plain child [1..16]
        kids = [
            {'ranges': [[1, 1], [1, 1], [1, 4]], 'resume': [1, 1, 2]},
            [[1, 1], [2, 3], [1, 4]],
            [[2, 17], [1, 4], [1, 4]],
        ]
        unchanged, made0 = q.fan_out_children(kids, 12, 2, Fraction(22), budget=0, depth=6)
        self.assertEqual((unchanged, made0), (kids, 0))
        out, made = q.fan_out_children(kids, 12, 2, Fraction(22), budget=4, depth=6)
        self.assertEqual(made, 4)
        # Resume and near sibling stay untouched at the front; last child becomes 5 disjoint pieces.
        self.assertEqual(out[:2], kids[:2])
        self.assertEqual(len(out), 2 + 5)
        e1_pts = []
        for sp in out[2:]:
            lo, hi = sp[0]
            e1_pts.extend(range(lo, hi + 1))
        self.assertEqual(sorted(e1_pts), list(range(2, 18)))
        # Resume-only list is untouched
        only_res = [{'ranges': [[1, 1], [1, 1], [1, 4]], 'resume': [1, 1, 2]}]
        self.assertEqual(q.fan_out_children(only_res, 12, 2, Fraction(22), budget=4, depth=6),
                         (only_res, 0))


@unittest.skipUnless(CC and hasattr(signal, 'SIGUSR2') and os.path.isdir('/proc'),
                     'needs a C compiler, SIGUSR2 and /proc')
class SameSearchTest(unittest.TestCase):
    """The same search three ways must give the same results.

    This was one test running three full searches (`off`, `on`, `fanout_lw`) side by side and
    comparing the last two with the first. It is now two tests, each running `off` and one other
    case, so CI can put them in different jobs; `off` therefore runs twice in all. Every assertion
    of the single test is kept: the per-case checks in `_run_case` and the three comparisons.
    """

    # name -> (PISOT_SHARE_LONG_SEC, extra environment)
    CASES = {'off': ('', None),
             'on': ('0.3', None),
             'fanout_lw': ('0.3', {'PISOT_SHARE_FANOUT': '4', 'PISOT_SHARE_LOW_WATER': '16'})}

    def _run_cases(self, names):
        """Run the named cases at once on one copy of the code; return {name: results}."""
        import concurrent.futures
        got = {}
        with tempfile.TemporaryDirectory() as tmp:
            # A copy of the code with its own enum_q: pool processes may import afresh.
            pipe = os.path.join(tmp, 'repo', 'muse-resume', 'pipeline')
            os.makedirs(pipe)
            for name in os.listdir(PIPE):
                if name.endswith(('.py', '.json', '.c')):
                    shutil.copy(os.path.join(PIPE, name), pipe)
            subprocess.run([CC, '-O2', '-o', os.path.join(pipe, 'enum_q'),
                            os.path.join(pipe, 'enum_q.c'), '-lm'], check=True)
            # Only B10 d1 L4 (about 36 core-seconds, 80 Q lines): long pieces, few of them.
            skip = [[c, 10, d, L] for c in 'AB' for d in (0, 1) for L in range(2, 61)
                    if (c, d, L) != ('B', 1, 4)]
            excl = os.path.join(tmp, 'exclusions.json')
            with open(excl, 'w') as f:
                json.dump({'version': 1, 'trace_k': 2, 'exclude': skip}, f)

            def _run_case(name, sec, extra_env=None):
                d = os.path.join(tmp, name)
                os.makedirs(d)
                env = dict(os.environ, PISOT_SHARE_LONG_SEC=sec, PISOT_RECERTIFY='0', PISOT_EXCLUSIONS=excl,
                           PISOT_SHADOW_LEDGER_PATH=os.path.join(d, 'shadow.jsonl'),
                           **(extra_env or {}))
                t0 = time.time()
                p = subprocess.run([sys.executable, 'worker.py', '--t-min', '10', '--t-max', '10',
                                    '--caps-mode', 'certified', '--workers', '12',
                                    '--ckpt-dir', os.path.join(d, 'ck'),
                                    '--results-file', os.path.join(d, 'r.jsonl')],
                                   env=env, cwd=pipe, capture_output=True, text=True, timeout=1200)
                self.assertEqual(p.returncode, 0, (p.stdout + p.stderr)[-2000:])
                with open(os.path.join(d, 'r.jsonl')) as f:
                    rows = [json.loads(x) for x in f]
                with open(os.path.join(d, 'shadow.jsonl')) as f:
                    ev = [json.loads(x) for x in f]
                res = {(r['case'], r['t'], r['delta'], r['L']):
                       (r['Q_count'], sorted(json.dumps(s['Q']) for s in r['survivors']))
                       for r in rows}
                shared = [e for e in ev if e['event'] == 'pieces_shared']
                resumed = sum(e.get('status') == 'resumed' for e in ev)
                end = [e for e in ev if e['event'] == 'run_end'][-1]
                self.assertEqual(end['pieces_shared'], sum(e['asked'] for e in shared))
                if name == 'off':
                    self.assertEqual((len(shared), resumed), (0, 0))
                elif name == 'on':
                    self.assertGreater(resumed, 0)      # pieces really were cut short
                    for e in shared:
                        self.assertLessEqual(e['asked'], e['idle'])
                else:
                    self.assertGreater(resumed, 0)
                    self.assertGreater(end.get('plain_fanout_splits', 0), 0)
                return name, res, f'[{name}: {len(rows)} cells, {end["pieces_shared"]} asked, {resumed} resumed, {time.time() - t0:.0f}s]'

            with concurrent.futures.ThreadPoolExecutor(max_workers=len(names)) as pool:
                futs = [pool.submit(_run_case, n, *self.CASES[n]) for n in names]
                for fut in futs:
                    name, res, msg = fut.result()
                    got[name] = res
                    print(msg, end=' ')
        return got

    def test_on_gives_the_same_results_as_off(self):
        got = self._run_cases(('off', 'on'))
        self.assertGreater(sum(v[0] for v in got['off'].values()), 0)
        self.assertEqual(got['on'], got['off'])

    def test_fanout_and_low_water_give_the_same_results_as_off(self):
        got = self._run_cases(('off', 'fanout_lw'))
        self.assertGreater(sum(v[0] for v in got['off'].values()), 0)
        self.assertEqual(got['fanout_lw'], got['off'])


if __name__ == '__main__':
    unittest.main()
