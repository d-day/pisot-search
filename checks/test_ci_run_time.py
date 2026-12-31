"""checks/ci_run_time.py: the whole-run CI time warning.

The cases are the real runs of 2026-12-27: a normal one, a queued one (#567), a stalled
checkout (#571 on main), and a run that is fast overall but has one slow test suite.
"""
import contextlib
import io
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ci_run_time as C  # noqa: E402


def t(sec):
    return '2026-12-27T17:%02d:%02dZ' % (sec // 60, sec % 60)


def job(name, start, end, checkout=4):
    return {'name': name, 'started_at': t(start), 'completed_at': t(end),
            'steps': [{'name': 'Run actions/checkout@v4', 'started_at': t(start), 'completed_at': t(start + checkout)}]}


def run(end, event='push', conclusion='success'):
    return {'run_started_at': t(0), 'updated_at': t(end), 'event': event, 'conclusion': conclusion,
            'head_sha': 'abcdef0123456789', 'html_url': 'https://example.test/run/1',
            'pull_requests': [{'number': 7}] if event == 'pull_request' else []}


NORMAL = [job('test (a)', 5, 65), job('test (b)', 8, 70), job('rust (c)', 10, 45)]


class Analyse(unittest.TestCase):
    def test_a_normal_run_is_quiet(self):
        a = C.analyse(run(72), NORMAL, '')
        self.assertFalse(a['over'])
        self.assertFalse(a['notify'])
        self.assertEqual(a['cause'], 'none')

    def test_queued_jobs_are_named_as_waiting_for_runners(self):
        jobs = [job('test (a)', 5, 60), job('test (b)', 100, 158), job('test (c)', 170, 225)]
        a = C.analyse(run(230, 'pull_request'), jobs, '')
        self.assertTrue(a['over'])
        self.assertIn('waited for runners', a['cause'])
        self.assertAlmostEqual(a['start_spread'], 165)

    def test_a_stalled_checkout_is_named_before_anything_else(self):
        jobs = [job('test (a)', 5, 60), job('test (cluster-jobs, 8)', 5, 400, checkout=367)]
        a = C.analyse(run(405), jobs, '')
        self.assertIn('checkout step stalled', a['cause'])
        self.assertIn('cluster-jobs', a['cause'])

    def test_one_slow_job_is_named(self):
        jobs = [job('test (a)', 5, 60), job('test (b)', 6, 135)]
        a = C.analyse(run(140), jobs, '')
        self.assertIn('one job was slow', a['cause'])

    def test_fast_jobs_but_slow_run_still_says_so(self):
        a = C.analyse(run(210, 'pull_request'), NORMAL, '')
        self.assertTrue(a['over'])
        self.assertIn('no single cause', a['cause'])

    def test_pull_requests_and_full_runs_have_their_own_line(self):
        self.assertEqual((C.WARN_SEC, C.WARN_SEC_FULL), (200.0, 320.0))
        for event, wall, over in [('pull_request', 190, False), ('pull_request', 210, True),
                                  ('push', 190, False), ('push', 330, True),
                                  ('schedule', 190, False), ('schedule', 330, True),
                                  ('workflow_dispatch', 330, True)]:
            a = C.analyse(run(wall, event), NORMAL, '')
            self.assertEqual(a['over'], over, (event, wall))
            self.assertEqual(a['warn_sec'], C.WARN_SEC if event == 'pull_request' else C.WARN_SEC_FULL)

    def test_the_line_is_a_parameter(self):
        self.assertFalse(C.analyse(run(130), NORMAL, '', warn_sec=200)['over'])
        self.assertTrue(C.analyse(run(130), NORMAL, '', warn_sec=100)['over'])

    def test_a_job_that_never_started_is_ignored(self):
        skipped = {'name': 'skipped', 'started_at': None, 'completed_at': None, 'steps': []}
        self.assertEqual(C.analyse(run(72), NORMAL + [skipped], '')['jobs'], 3)

    def test_a_slow_suite_alone_posts_no_note_but_is_recorded(self):
        log = ('x\t::warning::slow suite (>60s): analysis/test_decouple_check.py (83.1s)\n'
               'y\tslow suite (>60s): analysis/test_decouple_check.py (64.0s)\n')
        a = C.analyse(run(72), NORMAL, log)
        self.assertFalse(a['over'])
        self.assertFalse(a['notify'])
        self.assertEqual(a['suites'], [('analysis/test_decouple_check.py', 83.1, 60.0)])

    def test_a_slow_suite_in_an_over_line_run_still_posts_and_is_listed(self):
        a = C.analyse(run(210, 'pull_request'), NORMAL, 'slow suite (>60s): s.py (61.5s)')
        self.assertTrue(a['notify'])
        self.assertEqual(a['suites'], [('s.py', 61.5, 60.0)])


class Render(unittest.TestCase):
    def test_note_has_marker_numbers_and_link(self):
        jobs = [job('test (a)', 5, 60), job('test (b)', 100, 158)]
        body = C.render(C.analyse(run(210, 'pull_request'), jobs, 'slow suite (>60s): s.py (61.5s)'), 99,
                        'https://example.test/run/1')
        self.assertTrue(body.startswith('<!-- ci-run-time:99 -->\n'))
        self.assertIn('CI took 3:30, over the 3:20 warning line.', body)
        self.assertIn('`slow suite`: `s.py` took 61.5 s', body)
        self.assertIn('https://example.test/run/1', body)

    def test_suite_only_note_says_the_run_was_inside_the_line(self):
        body = C.render(C.analyse(run(72, 'pull_request'), NORMAL, 'slow suite (>60s): s.py (61.5s)'), 1, 'u')
        self.assertIn('inside the 3:20 line, but a test suite went over', body)


class Fake:
    """Stands in for `gh`: serves canned API answers, records the writes."""
    def __init__(self, run_obj, jobs, log, log_fails=False):
        self.run_obj, self.jobs, self.log, self.log_fails, self.writes = run_obj, jobs, log, log_fails, []

    def __call__(self, args, stdin=None):
        if args[:2] == ['api', '--paginate']:
            return '\n'.join(json.dumps(j) for j in self.jobs)
        if args[0] == 'api' and 'comments' not in args[1]:
            return json.dumps(self.run_obj)
        if args[0] == 'run':
            if self.log_fails:
                raise RuntimeError('no log')
            return self.log
        self.writes.append(args)
        return ''


def main_with(fake, *extra):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = C.main(['--repo', 'o/r', '--run-id', '5'] + list(extra), runner=fake)
    return rc, buf.getvalue()


class Main(unittest.TestCase):
    def test_quiet_run_posts_nothing(self):
        f = Fake(run(72, 'pull_request'), NORMAL, '')
        rc, out = main_with(f)
        self.assertEqual(rc, 0)
        self.assertEqual(f.writes, [])
        self.assertIn('no note posted', out)

    def test_slow_pull_request_run_comments_on_the_pull_request(self):
        jobs = [job('test (a)', 5, 60), job('test (b)', 100, 158)]
        f = Fake(run(210, 'pull_request'), jobs, '')
        rc, out = main_with(f)
        self.assertEqual(rc, 0)
        self.assertEqual(len(f.writes), 1)
        self.assertEqual(f.writes[0][:3], ['pr', 'comment', '7'])
        self.assertIn('::warning::CI took 3:30', out)

    def test_slow_push_run_comments_on_the_commit(self):
        jobs = [job('test (a)', 5, 400, checkout=367)]
        f = Fake(run(405, 'push'), jobs, '')
        main_with(f)
        self.assertEqual(f.writes[0][0], 'api')
        self.assertIn('commits/abcdef0123456789/comments', f.writes[0][1])

    def test_cancelled_run_is_skipped(self):
        f = Fake(run(400, 'pull_request', conclusion='cancelled'), NORMAL, '')
        rc, out = main_with(f)
        self.assertEqual((rc, f.writes), (0, []))
        self.assertIn('cancelled', out)

    def test_dry_run_prints_and_posts_nothing(self):
        f = Fake(run(330, 'push'), NORMAL, '')
        rc, out = main_with(f, '--dry-run')
        self.assertEqual(f.writes, [])
        self.assertIn('<!-- ci-run-time:5 -->', out)

    def test_missing_log_still_times_the_run(self):
        f = Fake(run(330, 'push'), NORMAL, '', log_fails=True)
        rc, out = main_with(f, '--dry-run')
        self.assertEqual(rc, 0)
        self.assertIn('could not read the run log', out)
        self.assertIn('CI took 5:30', out)

    def test_a_failed_post_never_fails_the_run(self):
        class Boom(Fake):
            def __call__(self, args, stdin=None):
                if args[0] == 'pr' or (args[0] == 'api' and 'comments' in args[1]):
                    raise RuntimeError('403')
                return super().__call__(args, stdin)
        rc, out = main_with(Boom(run(300, 'pull_request'), NORMAL, ''))
        self.assertEqual(rc, 0)
        self.assertIn('could not post the note', out)


class DataLimits(unittest.TestCase):
    def test_good_file_parses(self):
        self.assertEqual(C.parse_limits('{"pr": 180, "full": 400.5}'), {'pr': 180.0, 'full': 400.5})

    def test_bad_files_are_refused(self):
        for text in ['', 'nope', '[1, 2]', '{"pr": 180}', '{"pr": "180", "full": 300}', '{"pr": true, "full": 300}',
                     '{"pr": 59, "full": 300}', '{"pr": 200, "full": 1801}']:
            with self.assertRaises(ValueError, msg=text):
                C.parse_limits(text)

    def test_off_by_default(self):
        class Spy(Fake):
            def __call__(self, args, stdin=None):
                assert 'contents' not in args[1], 'read the limits file without --data-limits'
                return super().__call__(args, stdin)
        rc, out = main_with(Spy(run(190, 'pull_request'), NORMAL, ''))
        self.assertIn('line 3:20, from built-in', out)

    def _with_file(self, text, ev, wall):
        class WithFile(Fake):
            def __call__(self, args, stdin=None):
                if args[0] == 'api' and 'contents' in args[1]:
                    if text is None:
                        raise RuntimeError('404')
                    return text
                return super().__call__(args, stdin)
        f = WithFile(run(wall, ev), NORMAL, '')
        return f, main_with(f, '--data-limits')[1]

    def test_file_sets_each_kind_of_run_its_own_line(self):
        f, out = self._with_file('{"pr": 100, "full": 400}', 'pull_request', 130)
        self.assertIn('line 1:40, from ci_limits.json', out)
        self.assertEqual(len(f.writes), 1)
        f, out = self._with_file('{"pr": 100, "full": 400}', 'push', 330)
        self.assertEqual(f.writes, [])

    def test_missing_or_refused_file_falls_back(self):
        for text, word in [(None, '::notice::'), ('{"pr": 5, "full": 400}', '::warning::ci_limits.json refused')]:
            f, out = self._with_file(text, 'pull_request', 190)
            self.assertIn(word, out)
            self.assertIn('line 3:20, from built-in', out)
            self.assertEqual(f.writes, [])

    def test_flag_beats_the_file(self):
        class WithFile(Fake):
            def __call__(self, args, stdin=None):
                assert 'contents' not in args[1]
                return super().__call__(args, stdin)
        rc, out = main_with(WithFile(run(190, 'pull_request'), NORMAL, ''), '--data-limits', '--warn-sec', '100')
        self.assertIn('line 1:40, from flag', out)


if __name__ == '__main__':
    unittest.main()
