"""checks/tollbooth.py: the CI time data behind the tollbooth page.

`gh` is replaced by a fake that serves canned answers and records the writes.
"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tollbooth as T  # noqa: E402


def t(sec):
    return '2026-12-28T10:%02d:%02dZ' % (sec // 60, sec % 60)


def run_obj(rid, end, event='pull_request', conclusion='success', created=None):
    return {'id': rid, 'head_branch': 'feat/x', 'event': event, 'conclusion': conclusion,
            'created_at': created or '2026-12-28T09:%02d:00Z' % (rid % 60), 'run_started_at': t(0),
            'updated_at': t(end), 'head_sha': 'abc', 'html_url': 'https://example.test/%d' % rid,
            'pull_requests': []}


def job(name, start, end, conclusion='success'):
    return {'name': name, 'started_at': t(start), 'completed_at': t(end), 'conclusion': conclusion,
            'steps': [{'name': 'Run actions/checkout@v4', 'started_at': t(start), 'completed_at': t(start + 4)}]}


class Fake:
    def __init__(self, runs, merged_at=(), prev=None, branch_head=None, logs=None):
        self.runs = {r['id']: r for r in runs}
        self.order = [r['id'] for r in runs]
        self.merged_at, self.prev, self.branch_head = list(merged_at), prev, branch_head
        self.logs = logs or {}
        self.fetched, self.writes = [], []

    def __call__(self, args, stdin=None):
        a = ' '.join(args)
        if '/actions/workflows/tests.yml/runs' in a:
            return json.dumps({'workflow_runs': [self.runs[i] for i in self.order]})
        if args[:2] == ['api', '--paginate']:
            rid = int(args[2].split('/runs/')[1].split('/')[0])
            self.fetched.append(rid)
            return '\n'.join(json.dumps(j) for j in [job('analysis (a)', 5, 70), job('cluster (b)', 6, 50)])
        if args[0] == 'api' and '/actions/runs/' in a and '/jobs' not in a:
            return json.dumps(self.runs[int(args[1].rsplit('/', 1)[1])])
        if args[0] == 'run':
            return self.logs.get(int(args[2]), '')
        if args[:2] == ['pr', 'list']:
            return json.dumps([{'mergedAt': m} for m in self.merged_at])
        if 'contents/tollbooth.json' in a:
            if self.prev is None:
                raise RuntimeError('404')
            return json.dumps(self.prev)
        if 'git/ref/heads/' in a:
            if not self.branch_head:
                raise RuntimeError('404')
            return json.dumps({'object': {'sha': self.branch_head}})
        if '/git/' in a and '-X' in args:
            method = args[args.index('-X') + 1]
            body = json.loads(stdin)
            self.writes.append((method, [x for x in args if '/git/' in x][0].split('/git/')[1], body))
            n = len(self.writes)
            return json.dumps({'sha': 'sha%d' % n})
        raise AssertionError('unexpected gh call: ' + a)


class Build(unittest.TestCase):
    def test_cancelled_runs_are_left_out_and_rows_are_oldest_first(self):
        runs = [run_obj(3, 100, created='2026-12-28T09:30:00Z'), run_obj(2, 100, conclusion='cancelled'),
                run_obj(1, 100, created='2026-12-28T09:10:00Z')]
        data, fetched = T.build('o/r', None, 30, Fake(runs))
        self.assertEqual([r['id'] for r in data['runs']], [1, 3])
        self.assertEqual(fetched, 2)

    def test_only_the_newest_n_are_kept(self):
        runs = [run_obj(i, 100, created='2026-12-28T09:%02d:00Z' % i) for i in range(10, 0, -1)]
        data, _ = T.build('o/r', None, 4, Fake(runs))
        self.assertEqual([r['id'] for r in data['runs']], [7, 8, 9, 10])

    def test_runs_already_in_the_previous_file_are_not_fetched_again(self):
        runs = [run_obj(2, 100, created='2026-12-28T09:20:00Z'), run_obj(1, 100, created='2026-12-28T09:10:00Z')]
        first, _ = T.build('o/r', None, 30, Fake(runs))
        f = Fake(runs + [run_obj(3, 100, created='2026-12-28T09:30:00Z')][::-1])
        f.order = [3, 2, 1]
        data, fetched = T.build('o/r', first, 30, f)
        self.assertEqual(fetched, 1)
        self.assertEqual(f.fetched, [3])
        self.assertEqual([r['id'] for r in data['runs']], [1, 2, 3])

    def test_a_row_uses_the_bots_numbers_and_the_limit_of_its_kind(self):
        log = 'x\tslow suite (>60s): analysis/test_a.py (72.0s)\n'
        runs = [run_obj(5, 160, 'pull_request'), run_obj(6, 160, 'push')]
        f = Fake(runs, logs={5: log, 6: ''})
        data, _ = T.build('o/r', None, 30, f)
        by = {r['id']: r for r in data['runs']}
        self.assertEqual((by[5]['warn_sec'], by[6]['warn_sec']), (T.C.WARN_SEC, T.C.WARN_SEC_FULL))
        self.assertEqual(by[5]['wall'], 160.0)
        self.assertEqual(by[5]['suites'], [['analysis/test_a.py', 72.0, 60.0]])
        self.assertEqual(by[5]['longest_job_name'], 'analysis (a)')
        self.assertEqual(by[5]['failed_jobs'], [])

    def test_tiers_add_up_and_share_time_while_tiers_overlap(self):
        jobs = [job('changes', 4, 14), job('analysis (a, 4)', 14, 54), job('rust (x)', 14, 34),
                job('turnstile', 64, 69)]
        tiers = T.tier_seconds(run_obj(1, 69), jobs)
        self.assertEqual(tiers, {'wait': 4.0, 'changes': 10.0, 'analysis': 30.0, 'rust': 10.0, 'gap': 10.0, 'turnstile': 5.0})
        self.assertEqual(sum(tiers.values()), 69.0)

    def test_rows_without_tiers_are_fetched_again(self):
        old = {'id': 5, 'created': 'x', 'wall': 1.0}
        data, fetched = T.build('o/r', {'runs': [old]}, 30, Fake([run_obj(5, 160)]))
        self.assertEqual(fetched, 1)
        self.assertIn('tiers', data['runs'][0])

    def test_failed_jobs_are_named(self):
        class F(Fake):
            def __call__(self, args, stdin=None):
                if args[:2] == ['api', '--paginate']:
                    return '\n'.join(json.dumps(j) for j in [job('analysis (a)', 5, 70),
                                                              job('cluster (b)', 6, 50, 'failure')])
                return super().__call__(args, stdin)
        data, _ = T.build('o/r', None, 30, F([run_obj(1, 100, conclusion='failure')]))
        self.assertEqual(data['runs'][0]['failed_jobs'], ['cluster (b)'])

    def test_the_file_states_the_limits_the_page_draws(self):
        data, _ = T.build('o/r', None, 30, Fake([run_obj(1, 100)]))
        self.assertEqual(data['limits']['pr'], 150.0)
        self.assertEqual(data['limits']['full'], 300.0)
        self.assertEqual(data['limits']['suite_warn'], 60.0)


class Merges(unittest.TestCase):
    def test_counts_only_merges_after_the_cut(self):
        f = Fake([], merged_at=['2026-12-28T09:00:00Z', '2026-12-28T11:00:00Z', '2026-12-28T12:00:00Z', None])
        self.assertEqual(T.merges_since('o/r', '2026-12-28T10:00:00Z', f), 2)


def main_with(fake, *extra):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = T.main(['--repo', 'o/r'] + list(extra), runner=fake)
    return rc, buf.getvalue()


class Main(unittest.TestCase):
    def prev(self, when='2026-12-28T10:00:00Z'):
        return {'v': 1, 'generated_at': when, 'limits': {}, 'runs': []}

    def test_first_run_creates_the_orphan_branch_with_one_file(self):
        f = Fake([run_obj(1, 100)])
        rc, out = main_with(f)
        self.assertEqual(rc, 0)
        self.assertIn('created', out)
        kinds = [w[1] for w in f.writes]
        self.assertEqual(kinds, ['blobs', 'trees', 'commits', 'refs'])
        self.assertEqual(f.writes[2][2]['parents'], [])
        self.assertEqual(f.writes[3][0], 'POST')
        self.assertEqual([x['path'] for x in f.writes[1][2]['tree']], ['tollbooth.json'])

    def test_later_run_adds_a_commit_on_top_and_moves_the_branch(self):
        f = Fake([run_obj(1, 100)], merged_at=['2026-12-28T11:00:00Z'] * 10, prev=self.prev(), branch_head='headsha')
        rc, out = main_with(f)
        self.assertIn('updated', out)
        self.assertEqual(f.writes[2][2]['parents'], ['headsha'])
        self.assertEqual((f.writes[3][0], f.writes[3][1]), ('PATCH', 'refs/heads/tollbooth-data'))
        self.assertFalse(f.writes[3][2]['force'])

    def test_fewer_than_ten_merges_does_nothing(self):
        f = Fake([run_obj(1, 100)], merged_at=['2026-12-28T11:00:00Z'] * 9, prev=self.prev(), branch_head='h')
        rc, out = main_with(f)
        self.assertEqual((rc, f.writes, f.fetched), (0, [], []))
        self.assertIn('nothing to do', out)

    def test_force_ignores_the_merge_count(self):
        f = Fake([run_obj(1, 100)], merged_at=[], prev=self.prev(), branch_head='h')
        main_with(f, '--force')
        self.assertEqual(len(f.writes), 4)

    def test_dry_run_builds_but_publishes_nothing_and_out_is_written(self):
        f = Fake([run_obj(1, 100)])
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, 'x.json')
            rc, out = main_with(f, '--dry-run', '--out', p)
            data = json.load(open(p, encoding='utf-8'))
        self.assertEqual(f.writes, [])
        self.assertEqual(data['v'], 1)
        self.assertEqual(len(data['runs']), 1)
        self.assertIn('dry run', out)


if __name__ == '__main__':
    unittest.main()
