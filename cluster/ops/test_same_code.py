"""Tests for `job.py start --same-code`: refuse to queue a job when the nodes that report now run different commits.
No cloud and no S3: the store is a stand-in that returns node reports."""
import contextlib
import io
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE)))
import job as cli  # noqa: E402
import jobs as J  # noqa: E402

NOW = 1_800_000_000


class Store:
    def __init__(self, reports=None, fail=False):
        self.reports, self.fail = reports or {}, fail

    def nodes(self):
        if self.fail:
            raise J.S3Transient('down')
        return self.reports


def rep(code, age=60):
    out = {'ts': NOW - age}
    if code is not None:
        out['code'] = code
    return out


def run(store, nodes=None):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        try:
            cli.check_same_code(store, nodes, NOW)
            code = None
        except SystemExit as e:
            code = str(e)
    return code, out.getvalue()


class SameCode(unittest.TestCase):
    def test_all_on_one_commit_passes(self):
        err, out = run(Store({'a': rep('86e001f12345'), 'b': rep('86e001fabcdef')}))
        self.assertIsNone(err)
        self.assertIn('2 reporting node(s) run 86e001f', out)

    def test_two_commits_refuse_and_name_both_groups(self):
        err, _ = run(Store({'a': rep('86e001f12345'), 'b': rep('86e001f12345'), 'c': rep('9111fdf00000')}))
        self.assertIn('different commits', err)
        self.assertIn('86e001f: a, b', err)
        self.assertIn('9111fdf: c', err)
        self.assertIn('Nothing was added', err)

    def test_pinned_list_ignores_other_nodes(self):
        store = Store({'a': rep('86e001f12345'), 'c': rep('9111fdf00000')})
        self.assertIsNone(run(store, ['a'])[0])
        self.assertIsNotNone(run(store, ['a', 'c'])[0])

    def test_a_silent_node_is_not_compared(self):
        err, _ = run(Store({'a': rep('86e001f12345'), 'c': rep('9111fdf00000', age=J_FRESH + 1)}))
        self.assertIsNone(err)

    def test_node_without_code_is_named_not_refused(self):
        err, out = run(Store({'a': rep('86e001f12345'), 'b': rep(None), 'c': rep('?')}))
        self.assertIsNone(err)
        self.assertIn('b, c did not report a commit', out)

    def test_unreadable_reports_say_unchecked_and_continue(self):
        err, out = run(Store(fail=True))
        self.assertIsNone(err)
        self.assertIn('were not compared', out)

    def test_nobody_reporting_says_nothing_compared(self):
        err, out = run(Store({}))
        self.assertIsNone(err)
        self.assertIn('none was compared', out)

    def test_flag_is_off_by_default(self):
        args = cli.parser().parse_args(['start', 'x', '--t', '9'])
        self.assertFalse(args.same_code)
        args = cli.parser().parse_args(['start', 'x', '--t', '9', '--same-code'])
        self.assertTrue(args.same_code)


J_FRESH = cli.FRESH_SEC

if __name__ == '__main__':
    unittest.main()
