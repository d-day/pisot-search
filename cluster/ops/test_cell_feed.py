"""Tests for the CELL-VISIBLE check that `job.py start --program` makes (cluster/ops/cell_feed.py).
No cloud and no S3: the program's source is read from fake commits, plus one read of this repository's own."""
import os
import sys
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import cell_feed as CF  # noqa: E402
import job as cli  # noqa: E402
import jobs as J  # noqa: E402

REASON = 'It measures how fast a disk is and visits no cells.'
FILES = {
    'w/feeds.py': 'import helper\nprint("go")\n',
    'w/helper.py': 'import deeper\n',
    'w/deeper.py': 'FEED = "stages.json"\nCKPT = "split_%s.json"\n',
    'w/only_box.py': 'FEED = "stages.json"\n',
    'cluster/job_helpers.py': 'FEED = "stages.json"\nCKPT = "split_%s.json"\n',
    'w/uses_lib.py': 'import job_helpers\n',
    'w/silent.py': 'import helper_no\nprint("hi")\n',
    'w/helper_no.py': 'X = 1\n',
    'w/cells.py': 'import subprocess\nsubprocess.run(["enum_q", "--t-min", "9"])\n',
}


def show(repo, sha, rel):
    return FILES.get(rel)


def args(**kw):
    return types.SimpleNamespace(**dict(dict(cell_feed=None, cell_feed_reason=None), **kw))


def want(program, **kw):
    return dict(dict(program=[program], code='c' * 40, workdir='w'), **kw)


class Declare(unittest.TestCase):
    def test_leaving_it_out_is_refused_and_names_the_rule(self):
        with self.assertRaises(J.BadJob) as cm:
            CF.declare(None, None)
        self.assertIn('CELL-VISIBLE', str(cm.exception))

    def test_yes_takes_no_reason(self):
        self.assertEqual(CF.declare('yes', None), ('yes', ''))
        with self.assertRaises(J.BadJob):
            CF.declare('yes', REASON)

    def test_no_needs_a_plain_sentence(self):
        self.assertEqual(CF.declare('no', REASON), ('no', REASON))
        for bad in (None, '', 'Too short.', 'a' * 200, 'it measures a disk and visits no cells at all.',
                    'It measures a disk and visits no cells at all'):
            with self.subTest(bad=bad), self.assertRaises(J.BadJob):
                CF.declare('no', bad)

    def test_only_yes_or_no(self):
        with self.assertRaises(J.BadJob):
            CF.declare('maybe', None)


class ProgramText(unittest.TestCase):
    def test_it_follows_imports_in_the_programs_own_folder(self):
        text = CF.program_text(want('feeds.py'), '/r', show)
        self.assertIn('stages.json', text)

    def test_it_stops_following_imports_after_a_few_levels(self):
        files = dict(FILES, **{'w/deeper.py': 'import last\n', 'w/last.py': 'FEED = "stages.json" + "split_"\n'})
        self.assertNotIn('split_', CF.program_text(want('feeds.py'), '/r', lambda r, s, rel: files.get(rel)))

    def test_a_program_that_cannot_be_read_gives_none(self):
        self.assertIsNone(CF.program_text(want('nope.py'), '/r', show))
        self.assertIsNone(CF.program_text(dict(program=['feeds.py']), '/r', show))        # no commit

    def test_an_import_that_is_not_in_the_folder_is_skipped(self):
        files = dict(FILES, **{'w/feeds.py': 'import json\nimport os\n'})
        self.assertEqual(CF.program_text(want('feeds.py'), '/r', lambda r, s, rel: files.get(rel)),
                         'import json\nimport os\n')

    def test_it_reads_a_real_commit_of_this_repository(self):
        repo = os.path.dirname(os.path.dirname(HERE))
        text = CF.program_text(dict(program=['sounding_job.py'], code='HEAD', workdir='analysis'), repo)
        if text is None:
            self.skipTest('this clone has no analysis/sounding_job.py at HEAD')
        self.assertTrue(all(m in text for m in CF.FEED_MARKS))          # the Sounding writes the cell feed, through sampler_feed.py

    def test_the_replay_job_writes_the_cell_feed(self):
        # analysis/cube-pair/replay_job.py visits cells, so `--cell-feed yes` has to pass for it (CELL-VISIBLE).
        repo = os.path.dirname(os.path.dirname(HERE))

        def tree(_repo, _sha, rel):
            try:
                with open(os.path.join(repo, rel), encoding='utf-8') as f:
                    return f.read()
            except OSError:
                return None
        said = []
        CF.check(dict(program=['replay_job.py', '{out}', '{workers}'], code='x', workdir='analysis/cube-pair'),
                 'yes', REASON, repo, said.append, tree)
        self.assertEqual(said, [])


class Check(unittest.TestCase):
    def check(self, program, feed, **kw):
        said = []
        CF.check(want(program, **kw), feed, REASON, '/r', said.append, show)
        return said

    def test_yes_passes_when_a_module_writes_the_feed(self):
        self.assertEqual(self.check('feeds.py', 'yes'), [])

    def test_yes_follows_an_import_from_the_library_folder(self):
        self.assertEqual(self.check('uses_lib.py', 'yes'), [])

    def test_yes_needs_the_cell_checkpoints_too_not_only_the_box_file(self):
        with self.assertRaises(J.BadJob):
            self.check('only_box.py', 'yes')       # stages.json alone is also written by a plain verdict

    def test_yes_is_refused_when_nothing_writes_the_feed(self):
        with self.assertRaises(J.BadJob) as cm:
            self.check('silent.py', 'yes')
        self.assertIn('stages.json', str(cm.exception))

    def test_yes_for_a_program_not_in_this_clone_is_noted_not_refused(self):
        said = self.check('nope.py', 'yes')
        self.assertEqual(len(said), 1)
        self.assertIn('not checked', said[0])

    def test_no_for_a_program_with_no_cell_work_is_quiet(self):
        self.assertEqual(self.check('silent.py', 'no'), [])

    def test_no_warns_when_the_program_looks_like_cell_work(self):
        said = self.check('cells.py', 'no')
        self.assertEqual(len(said), 1)
        self.assertTrue(said[0].startswith('WARNING'))
        self.assertIn('enum_q', said[0])
        self.assertIn(REASON, said[0])

    def test_no_warns_when_the_job_has_cells_or_a_range_of_t(self):
        for kw in (dict(t_min=9, t_max=9), dict(cells=['B13.1.7'])):
            with self.subTest(kw=kw):
                self.assertIn('--t or --cells', ' '.join(self.check('silent.py', 'no', **kw)))

    def test_no_warns_when_the_arguments_look_like_cell_work(self):
        said = []
        CF.check(dict(want('silent.py'), program=['silent.py', '--t-min', '14']), 'no', REASON, '/r', said.append, show)
        self.assertIn('a range of t', said[0])


class Apply(unittest.TestCase):
    def apply(self, a, w, said=None):
        return CF.apply(a, w, '/r', (said if said is not None else []).append, show)

    def test_a_job_that_is_not_a_program_is_left_alone(self):
        w = dict(t_min=9, t_max=9)
        self.assertIsNone(self.apply(args(), w))
        self.assertEqual(w, dict(t_min=9, t_max=9))

    def test_the_flag_on_a_job_that_is_not_a_program_is_refused(self):
        with self.assertRaises(J.BadJob):
            self.apply(args(cell_feed='no', cell_feed_reason=REASON), dict(t_min=9, t_max=9))

    def test_a_program_job_must_say(self):
        with self.assertRaises(J.BadJob):
            self.apply(args(), want('silent.py'))

    def test_no_puts_the_reason_in_the_note(self):
        w = want('silent.py')
        self.assertEqual(self.apply(args(cell_feed='no', cell_feed_reason=REASON), w), ('no', REASON))
        self.assertEqual(w['note'], CF.NOTE_PREFIX + REASON)

    def test_no_keeps_the_note_the_person_wrote(self):
        w = want('silent.py', note='Disk test.')
        self.apply(args(cell_feed='no', cell_feed_reason=REASON), w)
        self.assertEqual(w['note'], 'Disk test. ' + CF.NOTE_PREFIX + REASON)

    def test_a_note_that_would_be_too_long_is_refused(self):
        with self.assertRaises(J.BadJob):
            self.apply(args(cell_feed='no', cell_feed_reason=REASON), want('silent.py', note='x' * 190))

    def test_yes_adds_no_note(self):
        w = want('feeds.py')
        self.assertEqual(self.apply(args(cell_feed='yes'), w), ('yes', ''))
        self.assertNotIn('note', w)

    def test_the_declaration_is_printed(self):
        said = []
        self.apply(args(cell_feed='no', cell_feed_reason=REASON), want('silent.py'), said)
        self.assertTrue(any(line.startswith('cell feed: no, ') for line in said))


class StartRefuses(unittest.TestCase):
    """`job.py start` itself, with a list that must never be written to."""

    class MemStore:
        def get(self, jid): return None
        def add(self, j): raise AssertionError('written')
        def jobs(self): return {}, {}
        def nodes(self): return {}

    def start(self, *extra):
        # --pin none: these tests are about the cell-feed flag, and a pinned job would need --code to be a real commit.
        a = cli.parser().parse_args(['start', 'cells-1', '--program', 'run.py {out}', '--code', 'b2' * 20, '--dry-run', '--pin', 'none',
                                     '--what', 'A small program is run as a new job, to try the check on cell declarations.',
                                     '--learn', 'Whether a program job that does not say about cells is refused.',
                                     '--series', 'This test stands alone and has no follow-up.', *extra])
        return cli.start(self.MemStore(), a, 9100)

    def test_a_program_job_without_the_flag_is_refused_before_anything_is_written(self):
        with self.assertRaises(SystemExit) as cm:
            self.start()
        self.assertIn('CELL-VISIBLE', str(cm.exception))
        self.assertIn('Nothing was added', str(cm.exception))

    def test_a_bad_reason_is_refused(self):
        with self.assertRaises(SystemExit) as cm:
            self.start('--cell-feed', 'no', '--cell-feed-reason', 'Nope.')
        self.assertIn('--cell-feed-reason', str(cm.exception))

    def test_a_declared_job_goes_on_to_the_dry_run(self):
        job, _ = self.start('--cell-feed', 'no', '--cell-feed-reason', REASON)
        self.assertEqual(job['note'], CF.NOTE_PREFIX + REASON)


if __name__ == '__main__':
    unittest.main()
