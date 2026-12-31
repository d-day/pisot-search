"""The survivor sidecar (surv_*.jsonl) after a power cut.

On intr-g-4 (2026-12-30) a power cut kept the split state, which is written atomically and fsynced, but lost the
survivor lines appended to the sidecar just before. The resumed cell counted those pieces as done and finished
B11.1.5 with 588 of its 610 survivors. Now the sidecar is fsynced on each append, a resume that finds fewer lines
than the split state counts starts the cell fresh, lines past the count are dropped (their pieces run again), and
the result row refuses a short sidecar.

Run: python3 analysis/test_survivor_sidecar.py   (needs sympy and mpmath, as q_search does)
"""
import json, os, shutil, sys, tempfile, unittest
from unittest import mock

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, 'muse-resume', 'pipeline'))

try:
    import q_search as qs
except ImportError as e:            # pragma: no cover
    qs = None
    WHY = str(e)

KEY = ('B', 9, 1, 5)


def surv(i, status='EMPTY'):
    return {'Q': [5, -i, 3], 'F0': 0.5, 'LB': 0.4, 'lll_status': status}


@unittest.skipIf(qs is None, 'q_search needs sympy and mpmath')
class Sidecar(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        p = mock.patch.object(qs, 'CKPT_DIR', os.path.join(self.tmp, 'ckpt'))
        p.start()
        self.addCleanup(p.stop)
        self.fresh = qs.load_or_init_split(*KEY)

    def saved(self, n_counted, n_lines, done=7, legacy=()):
        """A split state that counts n_counted sidecar survivors, and a sidecar holding n_lines of them."""
        st = dict(self.fresh, subtasks_done=done, nodes_total=1234, survivors=list(legacy),
                  surv_count=len(legacy) + n_counted)
        qs._save_split(st)
        with open(qs._surv_path(*KEY), 'w') as f:
            for i in range(n_lines):
                f.write(json.dumps(surv(i)) + '\n')
        return st

    def lines(self):
        with open(qs._surv_path(*KEY)) as f:
            return [ln for ln in f if ln.strip()]

    def archived(self):
        d = os.path.join(qs.CKPT_DIR, 'archived')
        return sorted(os.listdir(d)) if os.path.isdir(d) else []

    def test_each_append_reaches_the_disk(self):
        st = dict(self.fresh)
        real = os.fsync
        with mock.patch.object(qs.os, 'fsync', side_effect=real) as fs:
            qs._append_survivors(st, [surv(1), surv(2)])
        self.assertEqual(fs.call_count, 1)
        self.assertEqual(st['surv_count'], 2)
        self.assertEqual(len(self.lines()), 2)

    def test_no_survivors_writes_nothing(self):
        st = dict(self.fresh)
        with mock.patch.object(qs.os, 'fsync') as fs:
            qs._append_survivors(st, [])
        fs.assert_not_called()
        self.assertFalse(os.path.exists(qs._surv_path(*KEY)))

    def test_a_short_sidecar_starts_the_cell_fresh_and_keeps_the_old_files(self):
        # intr-g-4: the split state counted 22 survivors, the sidecar had lost them.
        self.saved(n_counted=22, n_lines=0)
        st = qs.load_or_init_split(*KEY)
        self.assertEqual((st['subtasks_done'], st['nodes_total'], st['surv_count']), (0, 0, 0))
        arch = [d for d in self.archived() if '_survivors_lost_' in d]
        self.assertEqual(len(arch), 1, self.archived())
        old = json.load(open(os.path.join(qs.CKPT_DIR, 'archived', arch[0],
                                          os.path.basename(qs._split_state_path(*KEY)))))
        self.assertEqual((old['subtasks_done'], old['surv_count']), (7, 22))

    def test_a_partly_short_sidecar_also_starts_fresh(self):
        self.saved(n_counted=5, n_lines=3)
        self.assertEqual(qs.load_or_init_split(*KEY)['subtasks_done'], 0)
        self.assertEqual(len([d for d in self.archived() if '_survivors_lost_' in d]), 1)

    def test_lines_past_the_count_are_dropped_on_resume(self):
        # Appended and on disk, then the power went before the split state counting them was saved: their piece is
        # not marked done and runs again, so keeping the lines would list those survivors twice.
        self.saved(n_counted=2, n_lines=5)
        st = qs.load_or_init_split(*KEY)
        self.assertEqual(st['subtasks_done'], 7)
        self.assertEqual([json.loads(x)['Q'] for x in self.lines()], [surv(0)['Q'], surv(1)['Q']])
        self.assertEqual(self.archived(), [])

    def test_an_exact_sidecar_resumes_untouched(self):
        self.saved(n_counted=3, n_lines=3)
        before = os.stat(qs._surv_path(*KEY)).st_mtime_ns
        st = qs.load_or_init_split(*KEY)
        self.assertEqual((st['subtasks_done'], st['nodes_total']), (7, 1234))
        self.assertEqual(os.stat(qs._surv_path(*KEY)).st_mtime_ns, before)
        self.assertEqual(self.archived(), [])

    def test_a_state_with_no_sidecar_survivors_needs_no_sidecar(self):
        self.saved(n_counted=0, n_lines=0)
        os.remove(qs._surv_path(*KEY))
        self.assertEqual(qs.load_or_init_split(*KEY)['subtasks_done'], 7)

    def test_legacy_in_json_survivors_count_toward_surv_count(self):
        st = self.saved(n_counted=2, n_lines=2, legacy=[surv(90), surv(91)])
        got = qs._load_all_survivors(st)
        self.assertEqual([s['Q'] for s in got], [surv(90)['Q'], surv(91)['Q'], surv(0)['Q'], surv(1)['Q']])

    def test_the_result_lists_exactly_the_counted_survivors(self):
        st = self.saved(n_counted=2, n_lines=4)
        self.assertEqual(len(qs._load_all_survivors(st)), 2)

    def test_a_torn_counted_line_starts_the_cell_fresh(self):
        self.saved(n_counted=3, n_lines=2)
        with open(qs._surv_path(*KEY), 'a') as f:
            f.write('{"Q": [5, -9')                 # the power went mid-line
        self.assertEqual(qs.load_or_init_split(*KEY)['subtasks_done'], 0)
        self.assertEqual(len([d for d in self.archived() if '_survivors_lost_' in d]), 1)

    def test_a_torn_line_past_the_count_is_dropped(self):
        self.saved(n_counted=2, n_lines=2)
        with open(qs._surv_path(*KEY), 'a') as f:
            f.write('{"Q": [5, -9')
        self.assertEqual(qs.load_or_init_split(*KEY)['subtasks_done'], 7)
        self.assertEqual(len(self.lines()), 2)
        self.assertTrue(open(qs._surv_path(*KEY)).read().endswith('\n'))

    def test_a_last_line_without_its_newline_is_ended_on_resume(self):
        # Otherwise the next append joins two survivors on one line.
        self.saved(n_counted=2, n_lines=2)
        with open(qs._surv_path(*KEY)) as f:
            text = f.read()
        with open(qs._surv_path(*KEY), 'w') as f:
            f.write(text.rstrip('\n'))
        st = qs.load_or_init_split(*KEY)
        qs._append_survivors(st, [surv(50)])
        self.assertEqual([json.loads(x)['Q'] for x in self.lines()], [surv(0)['Q'], surv(1)['Q'], surv(50)['Q']])

    def test_an_orphan_sidecar_is_set_aside_before_a_fresh_start(self):
        # A sidecar with no split state (a move cut short): a fresh run would append after its lines, and the
        # result, which keeps the first surv_count lines, would list the old ones in place of the new.
        self.saved(n_counted=2, n_lines=2)
        os.remove(qs._split_state_path(*KEY))
        st = qs.load_or_init_split(*KEY)
        self.assertFalse(os.path.exists(qs._surv_path(*KEY)))
        self.assertEqual(len([d for d in self.archived() if '_orphan_' in d]), 1)
        qs._append_survivors(st, [surv(10), surv(11), surv(12)])
        qs._save_split(st)
        self.assertEqual([s['Q'] for s in qs._load_all_survivors(st)], [surv(i)['Q'] for i in (10, 11, 12)])

    def test_orphan_q_parts_are_set_aside_too(self):
        os.remove(qs._split_state_path(*KEY))
        os.makedirs(qs._parts_dir(*KEY))
        open(os.path.join(qs._parts_dir(*KEY), 'p.txt'), 'w').write('1 2 3\n')
        qs.load_or_init_split(*KEY)
        self.assertFalse(os.path.exists(qs._parts_dir(*KEY)))
        self.assertEqual(len([d for d in self.archived() if '_orphan_' in d]), 1)

    def test_an_archive_cut_short_after_its_first_move_is_restarted_safely(self):
        # The sidecar moves first, so a cut after one move leaves a split state with a short sidecar.
        self.saved(n_counted=2, n_lines=2)
        real, calls = qs.shutil.move, []
        def move(src, dst):
            calls.append(src)
            if len(calls) > 1:
                raise OSError('power cut')
            return real(src, dst)
        with mock.patch.object(qs.shutil, 'move', side_effect=move):
            with self.assertRaises(OSError):
                qs._archive_split(*KEY, 'superseded_by_remote')
        self.assertEqual(calls[0], qs._surv_path(*KEY))
        self.assertTrue(os.path.exists(qs._split_state_path(*KEY)))
        st = qs.load_or_init_split(*KEY)
        self.assertEqual((st['subtasks_done'], st['surv_count']), (0, 0))

    def test_the_result_refuses_a_short_sidecar(self):
        st = self.saved(n_counted=4, n_lines=1)
        with self.assertRaises(qs.SurvivorsLost):
            qs._load_all_survivors(st)
        with self.assertRaises(OSError):          # split_result's callers treat OSError as "do not store the cell"
            qs.split_result(st)


if __name__ == '__main__':
    unittest.main(verbosity=2)
