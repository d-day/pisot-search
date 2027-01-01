"""No proof work from t = 14 on code that cannot write every search switch (muse-resume/pipeline/switch_guard.py, #942).

Small throw-away git repositories hold a row_origin.py with three switches (the code before PR #1020) and one with
four (enum_env added).  No network, no cloud.

Run:  python3 -m unittest analysis.test_switch_guard -v
"""
import contextlib
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, 'muse-resume', 'pipeline'))
import row_origin  # noqa: E402
import switch_guard  # noqa: E402

OLD = "SEARCH_SWITCHES = {\n    'enum_q_version': _is_version,\n    'caps_version': _is_text,\n    'qcache_reuse': _is_flag,\n}\n"
NEW = OLD.replace("    'qcache_reuse': _is_flag,\n", "    'qcache_reuse': _is_flag,\n    'enum_env': _is_hash12,\n")
NAMES_OLD = ['enum_q_version', 'caps_version', 'qcache_reuse']
NAMES_NEW = NAMES_OLD + ['enum_env']


def git(repo, *args):
    p = subprocess.run(['git', '-C', repo, '-c', 'user.name=t', '-c', 'user.email=t@t', *args],
                       capture_output=True, text=True, check=True)
    return p.stdout.strip()


def write(root, body):
    path = os.path.join(root, *switch_guard.ROW_ORIGIN.split('/'))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', newline='\n') as f:
        f.write(body)


class Names(unittest.TestCase):
    def test_the_names_are_read_in_order_without_running_the_file(self):
        self.assertEqual(switch_guard.switch_names('import os\n' + NEW), NAMES_NEW)
        self.assertEqual(switch_guard.switch_names('SEARCH_SWITCHES: dict = {"a": 1}\n'), ['a'])

    def test_a_source_with_no_such_constant_or_with_a_syntax_error_has_none(self):
        self.assertIsNone(switch_guard.switch_names('X = 1\n'))
        self.assertIsNone(switch_guard.switch_names('SEARCH_SWITCHES = {'))
        self.assertIsNone(switch_guard.switch_names('SEARCH_SWITCHES = dict(a=1)\n'))

    def test_the_real_row_origin_is_read_as_it_is_imported(self):
        path = os.path.join(ROOT, *switch_guard.ROW_ORIGIN.split('/'))
        with open(path, encoding='utf-8') as f:
            self.assertEqual(switch_guard.switch_names(f.read()), list(row_origin.SEARCH_SWITCHES))

    def test_the_threshold_is_the_certifiers(self):
        with open(os.path.join(ROOT, 'cluster', 'certify_rows.py'), encoding='utf-8') as f:
            m = re.search(r'^STAMPED_FROM_T\s*=\s*(\d+)', f.read(), re.M)
        self.assertEqual(switch_guard.STAMPED_FROM_T, int(m.group(1)))


class When(unittest.TestCase):
    def test_only_proof_work_that_reaches_t14_is_checked(self):
        f = switch_guard.needs_switches
        self.assertTrue(f(True, 14))
        self.assertTrue(f(True, 17))
        self.assertTrue(f(True, 13, ['B13.1.7', 'A14.1.4']))
        self.assertFalse(f(True, 13))
        self.assertFalse(f(False, 17))                      # a test job is never checked
        self.assertFalse(f(True, None))
        self.assertFalse(f(True, 14, ['B13.1.7']))          # named cells decide, not the range's top

    def test_the_top_t_is_that_of_the_named_cells(self):
        self.assertEqual(switch_guard.top_t(17, ['B13.1.7', 'A12.0.5']), 13)
        self.assertEqual(switch_guard.top_t(17, []), 17)
        self.assertIsNone(switch_guard.top_t(None))


class Pin(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.repo = os.path.join(cls.tmp, 'r')
        subprocess.run(['git', 'init', '-q', '-b', 'main', cls.repo], check=True)
        with open(os.path.join(cls.repo, 'f'), 'w') as f:
            f.write('before row_origin.py existed\n')
        git(cls.repo, 'add', '-A')
        git(cls.repo, 'commit', '-q', '-m', 'ancient')
        cls.ancient = git(cls.repo, 'rev-parse', 'HEAD')
        write(cls.repo, OLD)
        git(cls.repo, 'add', '-A')
        git(cls.repo, 'commit', '-q', '-m', 'old')
        cls.old = git(cls.repo, 'rev-parse', 'HEAD')
        write(cls.repo, NEW)
        git(cls.repo, 'add', '-A')
        git(cls.repo, 'commit', '-q', '-m', 'new')
        cls.new = git(cls.repo, 'rev-parse', 'HEAD')

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def refusal(self, pin, t_max=14, **kw):
        return switch_guard.refusal_for_pin(self.repo, pin, NAMES_NEW, t_max, **kw)

    def test_a_pin_is_read_from_git_not_from_the_checkout(self):
        self.assertEqual(switch_guard.switches_of_commit(self.repo, self.old), (NAMES_OLD, None))
        self.assertEqual(switch_guard.switches_of_commit(self.repo, self.new), (NAMES_NEW, None))
        self.assertEqual(switch_guard.switches_of_commit(self.repo, self.ancient), ([], None))
        names, why = switch_guard.switches_of_commit(self.repo, 'f' * 40)
        self.assertIsNone(names)
        self.assertIn('not a commit', why)

    def test_a_proof_job_at_t14_on_an_old_pin_is_refused_and_the_message_says_what_to_do(self):
        msg = self.refusal(self.old)
        self.assertIn('enum_env', msg)
        self.assertNotIn('caps_version,', msg)                     # only what is missing is named
        self.assertIn(self.old[:12], msg)
        self.assertIn('t = 14', msg)
        self.assertIn('git fetch origin', msg)                     # what to do: newer pin ...
        self.assertIn('leave out --pin', msg)
        self.assertIn('update.sh', msg)                            # ... and updated nodes
        self.assertIn('refused at certification', msg)

    def test_code_from_before_row_origin_existed_is_refused_naming_every_switch(self):
        msg = self.refusal(self.ancient)
        for name in NAMES_NEW:
            self.assertIn(name, msg)

    def test_the_same_job_on_a_new_pin_is_allowed(self):
        self.assertIsNone(self.refusal(self.new))

    def test_a_proof_job_below_t14_is_allowed_on_an_old_pin(self):
        self.assertIsNone(self.refusal(self.old, t_max=13))
        self.assertIsNone(self.refusal(self.old, t_max=17, cells=['B13.1.7']))

    def test_a_test_job_is_allowed_on_an_old_pin(self):
        self.assertIsNone(self.refusal(self.old, t_max=17, proof=False))

    def test_a_proof_job_without_a_pin_or_with_an_unreadable_one_is_refused_not_passed(self):
        self.assertIn('must be pinned', self.refusal(''))
        self.assertIn('cannot check pin', self.refusal('f' * 40))

    def test_a_later_switch_needs_no_edit_here(self):
        msg = switch_guard.refusal_for_pin(self.repo, self.new, NAMES_NEW + ['walk_mode'], 14)
        self.assertIn('walk_mode', msg)

    def test_the_needed_set_is_this_checkouts_and_origin_mains_together(self):
        co = os.path.join(self.tmp, 'co')
        write(co, OLD)
        subprocess.run(['git', 'clone', '-q', self.repo, os.path.join(self.tmp, 'c2')], check=True, capture_output=True)
        c2 = os.path.join(self.tmp, 'c2')
        git(c2, 'update-ref', 'refs/remotes/origin/main', self.new)
        need, why = switch_guard.switches_needed(c2, co)        # the checkout is old; origin/main adds enum_env
        self.assertEqual((need, why), (NAMES_NEW, None))
        self.assertEqual(switch_guard.switches_needed(c2, os.path.join(self.tmp, 'empty'))[0], None)


class Node(unittest.TestCase):
    """`switch_guard.py guard`, as cluster/node/job_code.sh runs it on a node."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.node, self.old, self.new = (os.path.join(self.tmp, n) for n in ('node', 'old', 'new'))
        write(self.node, NEW)
        write(self.old, OLD)
        write(self.new, NEW)

    def guard(self, tree, **kw):
        args = dict(mode='proof', t_max='14', cells='')
        args.update(kw)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = switch_guard.main(['guard', '--tree', tree, '--need', self.node, '--mode', args['mode'],
                                    '--t-max', str(args['t_max']), '--cells', args['cells']])
        return rc, out.getvalue()

    def test_an_old_checkout_is_refused_for_a_proof_job_at_t14(self):
        rc, text = self.guard(self.old)
        self.assertEqual(rc, 2)
        self.assertTrue(text.startswith('refused: '))            # job_loop.last_refusal reads this line
        self.assertIn('enum_env', text)
        self.assertIn('update', text)

    def test_a_new_checkout_an_old_range_and_a_test_job_pass(self):
        self.assertEqual(self.guard(self.new)[0], 0)
        self.assertEqual(self.guard(self.old, t_max=13)[0], 0)
        self.assertEqual(self.guard(self.old, mode='speculative')[0], 0)
        self.assertEqual(self.guard(self.old, cells='B13.1.7')[0], 0)

    def test_a_checkout_from_before_row_origin_is_refused(self):
        bare = os.path.join(self.tmp, 'bare')
        os.makedirs(bare)
        self.assertEqual(self.guard(bare)[0], 2)

    def test_when_the_nodes_own_code_cannot_say_what_is_needed_the_job_is_refused(self):
        rc, text = self.guard(self.new)
        self.assertEqual(rc, 0)
        shutil.rmtree(self.node)
        rc, text = self.guard(self.new)
        self.assertEqual(rc, 2)
        self.assertIn('cannot tell what the certifier requires', text)


class Worker(unittest.TestCase):
    """The worker's own check: a row it would write lacks a switch, or writes one the certifier would refuse."""

    def origin(self, **drop):
        o = row_origin.build('', 'abc', enum_q_version=8, caps_version='c', qcache_reuse=True, enum_env='4f53cda18c2b')
        for k in drop:
            o.pop(k)
        return o

    def test_a_complete_origin_passes_at_t14(self):
        self.assertEqual(switch_guard.origin_problems(self.origin(), True, [('B', 14, 1, 5)]), [])

    def test_a_missing_switch_stops_a_proof_run_that_reaches_t14(self):
        got = switch_guard.origin_problems(self.origin(enum_env=0), True, [('B', 13, 1, 5), ('B', 14, 1, 5)])
        self.assertEqual(got, ['enum_env is missing'])

    def test_a_switch_the_certifier_would_not_accept_stops_it_too(self):
        o = self.origin()
        o['caps_version'] = ''
        got = switch_guard.origin_problems(o, True, [('B', 14, 1, 5)])
        self.assertEqual(len(got), 1)
        self.assertIn('caps_version', got[0])

    def test_below_t14_or_in_a_test_run_nothing_is_checked(self):
        bare = self.origin(enum_env=0)
        self.assertEqual(switch_guard.origin_problems(bare, True, [('B', 13, 1, 5)]), [])
        self.assertEqual(switch_guard.origin_problems(bare, False, [('B', 14, 1, 5)]), [])

    def test_the_worker_calls_it_before_its_first_cell(self):
        with open(os.path.join(ROOT, 'muse-resume', 'pipeline', 'worker.py'), encoding='utf-8') as f:
            src = f.read()
        self.assertLess(src.index('switch_guard.origin_problems('), src.index('run_piece_queue('))
        self.assertIn('import switch_guard', src)


if __name__ == '__main__':
    unittest.main()
