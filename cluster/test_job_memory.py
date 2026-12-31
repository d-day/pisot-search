"""Tests for job memory (`memory_gb`), the node's memory rule, `job.py disks` (report only) and the new job.py options
(DRAWBRIDGE step 3). Fakes only: no cloud, no S3. One file, a few seconds."""
import inspect
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, 'ops'))
sys.path.insert(0, os.path.join(HERE, 'node'))
os.environ['PISOT_NO_BEHIND_CHECK'] = '1'
os.environ['OPS_NOTIFY'] = '0'
import jobs as J  # noqa: E402
import job as cli  # noqa: E402
import job_loop  # noqa: E402
import old_disks  # noqa: E402


def job(**kw):
    return J.check(dict({'id': 'a', 't_min': 9, 't_max': 9, 'created_ts': 1, 'started_ts': 1}, **kw))


class JobMemory(unittest.TestCase):
    def test_default_is_none_stated_and_fits_anywhere(self):
        self.assertEqual(job()['memory_gb'], 0)
        self.assertEqual(J.memory_ok(job(), None), (True, 0))
        self.assertEqual(J.memory_ok(job(), 1), (True, 0))

    def test_a_stated_need_is_met_at_the_edge_and_not_below(self):
        j = job(memory_gb=64)
        self.assertEqual(J.memory_ok(j, 64), (True, 64))
        self.assertEqual(J.memory_ok(j, 63), (False, 64))

    def test_a_node_that_does_not_say_its_memory_never_takes_it(self):
        j = job(memory_gb=8)
        for have in (None, 'many', True, '64'):
            self.assertFalse(J.memory_ok(j, have)[0], have)

    def test_bad_values_are_refused(self):
        for bad in (-1, 'x', 1.5, J.MEMORY_MAX_GB + 1):
            with self.assertRaises(J.BadJob, msg=bad):
                job(memory_gb=bad)

    def test_old_code_stays_safe_a_job_without_memory_is_stored_without_the_field(self):
        self.assertNotIn('memory_gb', J.stored(job()))
        self.assertEqual(J.stored(job(memory_gb=32))['memory_gb'], 32)
        self.assertIn('memory_gb', J.NEWER_FIELDS)

    def test_memory_fit_lists_short_and_silent_nodes(self):
        now = 10000
        nodes = {'big': {'ts': now - 10, 'memory_gb': 64}, 'small': {'ts': now - 10, 'memory_gb': 16},
                 'old-code': {'ts': now - 10}, 'stale': {'ts': 1, 'memory_gb': 4}}
        short, unknown = J.memory_fit(job(memory_gb=32), nodes, now)
        self.assertEqual(short, [('small', 16, 32)])
        self.assertEqual(unknown, ['old-code'])
        self.assertEqual(J.memory_fit(job(), nodes, now), ([], []))


class NodeMemory(unittest.TestCase):
    def loop(self, meminfo_kb):
        x = job_loop.Loop.__new__(job_loop.Loop)
        d = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__('shutil').rmtree(d, ignore_errors=True))
        x.meminfo_path = os.path.join(d, 'meminfo')
        if meminfo_kb is not None:
            with open(x.meminfo_path, 'w') as f:
                f.write(f'MemTotal:       {meminfo_kb} kB\nMemFree: 1 kB\n')
        x.disk_total, x.disk_used, x.disk_growth = None, 0, {}
        return x

    def test_memory_is_rounded_up_to_a_multiple_of_4_gb(self):
        self.assertEqual(self.loop(62 * 1024 * 1024 - 3000).memory_gb(), 64)    # a "64 GB" machine reads about 62
        self.assertEqual(self.loop(64 * 1024 * 1024).memory_gb(), 64)
        self.assertEqual(self.loop(64 * 1024 * 1024 + 1).memory_gb(), 68)

    def test_unreadable_memory_is_none(self):
        self.assertIsNone(self.loop(None).memory_gb())

    def test_short_node_skips_with_a_reason_and_a_job_without_a_need_is_untouched(self):
        x = self.loop(16 * 1024 * 1024)
        self.assertIn('memory is 16 GB, the job needs 32 GB', x.disk_short_reason(job(memory_gb=32)))
        self.assertIsNone(x.disk_short_reason(job(memory_gb=16)))
        self.assertIsNone(x.disk_short_reason(job()))

    def test_a_node_that_cannot_read_its_memory_refuses_a_job_that_states_a_need(self):
        x = self.loop(None)
        self.assertIn('cannot be read', x.disk_short_reason(job(memory_gb=8)))
        self.assertIsNone(x.disk_short_reason(job()))

    def test_the_report_carries_memory_only_when_known(self):
        self.assertEqual(self.loop(16 * 1024 * 1024).memory_fields(), {'memory_gb': 16})
        self.assertEqual(self.loop(None).memory_fields(), {})

    def test_disk_fields_stay_as_on_main_with_no_memory_in_them(self):
        self.assertEqual(self.loop(16 * 1024 * 1024).disk_fields(), {})


OCID = 'ocid1.volume.oc1.us-ashburn-1.aaaabbbbccccdddd'


class FakeStore:
    def __init__(self, reports=None, specs=None, notes=(), broken=False):
        self.reports, self.specs, self.notes, self.broken = reports or {}, specs or {}, list(notes), broken

    def nodes(self):
        if self.broken:
            raise OSError('S3 timed out')
        return self.reports

    def _list(self, sub, stem=''):
        return self.notes

    def get(self, jid):
        return self.specs.get(jid)


def ops_for(text, rc=0):
    return lambda name, script, **kw: (rc, text)


LISTING = f'oci\nflex\noci-flex-1\n{OCID} AD-2 50 2026-12-30T01:00:00\n'


class OldDisks(unittest.TestCase):
    def say(self, store, text=LISTING, rc=0):
        lines = []
        code = old_disks.report('oci-flex-1', store, ops_for(text, rc), say=lines.append)
        return code, '\n'.join(lines)

    def copying(self):
        return {'a': job(copy=True)}

    def test_safe_when_every_job_copies_results_and_nothing_is_uncopied(self):
        store = FakeStore({'oci-flex-1': {'ran_jobs': ['a']}}, self.copying())
        code, out = self.say(store)
        self.assertEqual(code, 0)
        self.assertIn('SAFE', out)
        self.assertIn('domain 2', out)
        self.assertNotIn('NOT SAFE', out)

    def test_not_safe_when_the_report_names_an_uncopied_run(self):
        store = FakeStore({'oci-flex-1': {'ran_jobs': ['a'], 'not_copied': ['a']}}, self.copying())
        self.assertIn('NOT SAFE', self.say(store)[1])

    def test_not_safe_when_a_job_keeps_its_results_only_on_the_machine(self):
        store = FakeStore({'oci-flex-1': {'ran_jobs': ['a']}}, {'a': job(copy=False)})
        self.assertIn('NOT SAFE', self.say(store)[1])

    def test_unknown_when_the_node_never_reported_or_has_no_job_on_record(self):
        self.assertIn('UNKNOWN', self.say(FakeStore())[1])
        self.assertIn('UNKNOWN', self.say(FakeStore({'oci-flex-1': {}}))[1])

    def test_unknown_for_a_proof_job_a_gone_job_file_and_an_unreadable_store(self):
        proof = FakeStore({'oci-flex-1': {'ran_jobs': ['a']}}, {'a': job(proof=True, queue='s3://b/queue/q')})
        self.assertIn('UNKNOWN', self.say(proof)[1])
        gone = FakeStore({'oci-flex-1': {'ran_jobs': ['zz']}})
        self.assertIn('UNKNOWN', self.say(gone)[1])
        self.assertIn('UNKNOWN', self.say(FakeStore(broken=True))[1])

    def test_a_data_note_counts_as_a_job_on_record(self):
        store = FakeStore({'oci-flex-1': {}}, self.copying(), notes=['a@oci-flex-1', 'b@other'])
        self.assertIn('SAFE', self.say(store)[1])

    def test_an_unreadable_disk_list_is_an_error_never_no_disks(self):
        code, out = self.say(FakeStore(), text='oci\nflex\noci-flex-1\nLISTFAILED\n')
        self.assertEqual(code, 1)
        self.assertNotIn('no kept disks', out)
        code, out = self.say(FakeStore(), text='', rc=1)
        self.assertEqual(code, 1)
        self.assertNotIn('no kept disks', out)

    def test_an_empty_ok_list_says_no_kept_disks(self):
        code, out = self.say(FakeStore(), text='oci\nflex\noci-flex-1\n')
        self.assertEqual((code, out), (0, 'oci-flex-1: no kept disks'))

    def test_a_fixed_node_is_refused_with_a_reason(self):
        code, out = self.say(FakeStore(), text='oci\nfixed\nn1\n')
        self.assertEqual(code, 1)
        self.assertIn('not a flex', out)

    def test_no_cloud_id_is_printed_and_the_file_has_no_delete_code(self):
        _, out = self.say(FakeStore({'oci-flex-1': {'ran_jobs': ['a']}}, self.copying()))
        self.assertNotIn('ocid', out)
        self.assertNotIn(OCID, out)
        code = inspect.getsource(old_disks)
        body = code.split('"""', 2)[2]      # after the docstring, which says "delete" in words
        for word in ('--delete', 'terminate', 'oci_delete', 'os.remove', 'rmtree', 'unlink'):
            self.assertNotIn(word, body.replace('oci_disks.sh <cluster> --delete', '').replace(
                "f'{cluster} --delete, which asks you to type the name.)'", ''), word)


class JobPyOptions(unittest.TestCase):
    def test_memory_gb_is_a_start_setting_that_can_be_corrected_later(self):
        a = cli.parser().parse_args(['start', 'x', '--t', '9', '--memory-gb', '128'])
        self.assertEqual(cli.wanted(a)['memory_gb'], 128)
        self.assertNotIn('memory_gb', cli.wanted(cli.parser().parse_args(['start', 'x', '--t', '9'])))
        self.assertNotIn('memory_gb', cli.FIXED)

    def test_the_disks_command_takes_a_cluster(self):
        a = cli.parser().parse_args(['disks', 'oci-flex-1'])
        self.assertEqual((a.cmd, a.cluster), ('disks', 'oci-flex-1'))


if __name__ == '__main__':
    unittest.main()
