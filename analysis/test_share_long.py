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


@unittest.skipUnless(CC and hasattr(signal, 'SIGUSR2') and os.path.isdir('/proc'),
                     'needs a C compiler, SIGUSR2 and /proc')
class SameSearchTest(unittest.TestCase):
    def test_sharing_gives_the_same_results(self):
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
            got = {}
            def _run_case(name, sec):
                d = os.path.join(tmp, name)
                os.makedirs(d)
                env = dict(os.environ, PISOT_SHARE_LONG_SEC=sec, PISOT_RECERTIFY='0', PISOT_EXCLUSIONS=excl,
                           PISOT_SHADOW_LEDGER_PATH=os.path.join(d, 'shadow.jsonl'))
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
                else:
                    self.assertGreater(resumed, 0)      # pieces really were cut short
                    for e in shared:
                        self.assertLessEqual(e['asked'], e['idle'])
                return name, res, f'[{name}: {len(rows)} cells, {end["pieces_shared"]} asked, {resumed} resumed, {time.time() - t0:.0f}s]'
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                futs = [pool.submit(_run_case, n, s) for n, s in (('off', ''), ('on', '0.3'))]
                for fut in futs:
                    name, res, msg = fut.result()
                    got[name] = res
                    print(msg, end=' ')
            self.assertGreater(sum(v[0] for v in got['off'].values()), 0)
            self.assertEqual(got['on'], got['off'])


if __name__ == '__main__':
    unittest.main()
