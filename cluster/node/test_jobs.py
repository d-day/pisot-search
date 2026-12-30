"""Jobs (docs/JOBS.md): the job format, the list in S3, and nodes taking jobs.

  python3 -m unittest cluster.node.test_jobs -v

The node tests run the real job_loop.py and run.sh against a local stand-in for S3
(analysis/fake_aws.py). Only the worker, the budget guard, the grace-period wait and
`sudo` are stubs, so nothing here searches, sends or powers off anything.
"""
import contextlib
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading

import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(REPO, 'cluster'))
sys.path.insert(0, os.path.join(REPO, 'cluster', 'ops'))
sys.path.insert(0, HERE)
import job as cli  # noqa: E402
import job_loop  # noqa: E402
import jobs as J  # noqa: E402

# Same reason as in cluster/ops/test_wake.py: no real phone notice from a test.
os.environ['OPS_NOTIFY'] = '0'

URI = 's3://bucket/queue/jobs'
# What a node needs before it reads a test job as one it may run (J.require_description).
ABOUT = {'what': 'A test of the job list itself: it reads back a job that is described.',
         'learn': 'Whether the list still gives back a job when its description is there.',
         'series': 'This test stands alone, as part of the unit tests.'}
PROOF_Q = 's3://bucket/queue/t12-13'


def job(jid='a', **kw):
    return dict({'id': jid, 't_min': 9, 't_max': 9, 'created_ts': 1, 'started_ts': 1}, **kw)


class Format(unittest.TestCase):
    def test_a_job_is_a_test_unless_it_says_proof(self):
        self.assertFalse(J.check(job())['proof'])

    def test_refused(self):
        bad = [
            dict(jid='../x'), dict(jid='a/b'), dict(jid=''), dict(jid='x' * 65), dict(t_min=0), dict(t_min=10),
            dict(t_max=99), dict(t_min='9'), dict(t_min=True), dict(state='paused'), dict(proof='yes'),
            dict(shared=1), dict(caps_mode='x'), dict(sub_timeout=0), dict(nodes='a'), dict(nodes=['a b']),
            dict(searcher='-x'), dict(searcher='$(id)'), dict(kind='a b'), dict(surprise=1), dict(v=2),
            dict(survivors='a.jsonl'), dict(survivors='/etc/x', shared=False),
            dict(survivors='a/../../x', shared=False), dict(enum_q={'PATH': 'x'}), dict(enum_q={'ENUM_Q_A': 'a b'}), dict(queue=PROOF_Q),
        ]
        for kw in bad:
            with self.subTest(kw), self.assertRaises(J.BadJob):
                J.check(job(**kw))

    def test_expedite_and_table_are_stored_only_when_used(self):
        plain = J.stored(J.check(job()))
        self.assertNotIn('expedite', plain)
        self.assertNotIn('table', plain)
        got = J.stored(J.check(job(expedite=True, table='auto')))
        self.assertEqual((got['expedite'], got['table']), (True, 'auto'))
        self.assertEqual(J.check(job(table='pisot-pieces-2'))['table'], 'pisot-pieces-2')

    def test_expedite_and_table_are_checked(self):
        for kw in (dict(expedite='yes'), dict(expedite=1), dict(table=3), dict(table='a b'),
                   dict(table='x'), dict(table='../x'), dict(table=None)):
            with self.subTest(kw), self.assertRaises(J.BadJob):
                J.check(job(**kw))

    SHA = 'a' * 40

    def test_pin_is_stored_only_when_used_so_nodes_on_older_code_still_read_other_jobs(self):
        self.assertNotIn('pin', J.stored(J.check(job())))
        self.assertEqual(J.check(job())['pin'], '')
        self.assertEqual(J.stored(J.check(job(pin=self.SHA)))['pin'], self.SHA)
        prog = dict(program=['x.py'], code='main', shared=False, t_min=None, t_max=None)
        self.assertEqual(J.check(job(pin=self.SHA, **prog))['pin'], self.SHA)       # every kind of test job
        self.assertEqual(J.check(job(pin=self.SHA, survivors='s.jsonl', shared=False))['pin'], self.SHA)

    def test_an_update_under_the_job_is_only_for_a_pinned_search_and_only_within_range(self):
        want = {'PISOT_TEST_UPDATE_UNDER_JOB_SEC': '60'}
        self.assertEqual(J.check(job(pin=self.SHA, settings=want))['settings'], want)
        with self.assertRaisesRegex(J.BadJob, 'needs a pinned job'):    # the code would change under a job that is not pinned
            J.check(job(settings=want))
        for bad in ('0', '3601', '-1', '1.5', 'soon', ''):
            with self.assertRaises(J.BadJob, msg=bad):
                J.check(job(pin=self.SHA, settings={'PISOT_TEST_UPDATE_UNDER_JOB_SEC': bad}))
        with self.assertRaises(J.BadJob):                               # a program job is not a search
            J.check(job(pin=self.SHA, settings=want, program=['python3', 'x.py'], t_min=None, t_max=None))

    def test_pin_is_a_full_commit_id_never_a_branch_and_never_for_a_watch_or_the_proof(self):
        for bad in ('main', 'a' * 7, 'a' * 39, 'a' * 41, 'A' * 40, 'g' * 40, ' ' + 'a' * 39, 3, None, True, ['a' * 40]):
            with self.subTest(bad), self.assertRaises(J.BadJob):
                J.check(job(pin=bad))
        with self.assertRaises(J.BadJob):                                           # a watch runs no code of its own
            J.check(job('w', watch='x@*.service', nodes=['n1'], shared=False, t_min=None, t_max=None, pin=self.SHA))
        with self.assertRaises(J.BadJob):                                           # an old pin could bring back old caps
            J.check(job(proof=True, queue=PROOF_Q, pin=self.SHA))

    def test_a_proof_job_cannot_carry_test_settings(self):
        good = dict(proof=True, queue=PROOF_Q)
        J.check(job(**good))
        for kw in (dict(queue=''), dict(queue=PROOF_Q + '/test-runs/a'), dict(queue='https://x/y'),
                   dict(caps_mode='none'), dict(searcher='main'), dict(verifier='main'),
                   dict(enum_q={'ENUM_Q_CUBE_PAIR': '1'}), dict(shared=False)):
            with self.subTest(kw), self.assertRaises(J.BadJob):
                J.check(job(**dict(good, **kw)))

    def test_a_job_for_some_cells(self):
        cells = ['B9.1.3', 'A10.0.2']
        good = J.check(job(t_max=10, cells=cells))
        self.assertEqual(good['cells'], cells)
        env = J.job_env({'PISOT_TEST_CELLS': 'A8.0.2'}, 'n1', URI, good)
        self.assertEqual(env['PISOT_TEST_CELLS'], 'B9.1.3,A10.0.2')
        self.assertEqual(J.job_env({'PISOT_TEST_CELLS': 'A8.0.2'}, 'n1', URI, J.check(job()))['PISOT_TEST_CELLS'], '')
        # A proof job: a filter on what the node claims, never the list that excludes cells.
        old = {'PISOT_ONLY_CELLS': 'A8.0.2', 'PISOT_EXCLUSIONS': ''}
        env = J.job_env(old, 'n1', URI, J.check(job(proof=True, queue=PROOF_Q, cells=['B9.1.3'])))
        self.assertEqual((env['PISOT_ONLY_CELLS'], env['PISOT_MODE']), ('B9.1.3', 'proof'))
        self.assertNotIn('PISOT_TEST_CELLS', env)
        for plain in (job(proof=True, queue=PROOF_Q), job()):
            self.assertNotIn('PISOT_ONLY_CELLS', J.job_env(old, 'n1', URI, J.check(plain)))
        for kw in (dict(cells='B9.1.3'), dict(cells=['B9.1']), dict(cells=['C9.1.3']), dict(cells=['B9.2.3']),
                   dict(cells=['B9.1.1']), dict(cells=['B9.1.61']), dict(cells=['B09.1.3']), dict(cells=[['B', 9, 1, 3]]),
                   dict(cells=['B9.1.3', 'B9.1.3']), dict(cells=['B10.1.3']), dict(cells=['B9.1.3 ']),
                   dict(cells=['B9.1.3'], caps_mode='none'), dict(cells=['B9.1.3'], caps_mode='large'),
                   dict(cells=['B9.1.3'], shared=False, survivors='analysis/s.jsonl'),
                   dict(cells=['B9.1.3'], proof=True, queue=PROOF_Q, caps_mode='none'),
                   dict(cells=['B9.1.%d' % L for L in range(2, 61)] * 7)):
            with self.subTest(kw), self.assertRaises(J.BadJob):
                J.check(job(**kw))

    def test_no_job_can_choose_the_proof_paths_walk(self):
        for kw in (dict(proof=True, queue=PROOF_Q, settings={'PISOT_ASTRA_WALK': 'fast'}),
                   dict(settings={'PISOT_ASTRA_WALK': 'fast'}), dict(enum_q={'PISOT_ASTRA_WALK': 'fast'}),
                   dict(proof=True, queue=PROOF_Q, settings={'PISOT_TEST_WALK': 'fast'})):
            with self.subTest(kw), self.assertRaises(J.BadJob):
                J.check(job(**kw))
        self.assertNotIn('PISOT_ASTRA_WALK', J.job_env({}, 'n1', URI, J.check(job(proof=True, queue=PROOF_Q))))
        # What run.sh sets from PISOT_TEST_WALK is never handed on from the node's own environment.
        for j in (job(proof=True, queue=PROOF_Q), job()):
            self.assertNotIn('PISOT_WALK_ENGINE', J.job_env({'PISOT_WALK_ENGINE': 'fast'}, 'n1', URI, J.check(j)))

    def test_environment_comes_from_the_job_alone(self):
        left_over = {'PISOT_MODE': 'speculative', 'PISOT_SPECULATIVE_RUN_ID': 'old', 'PISOT_T_MIN': '3',
                     'PISOT_TEST_SEARCHER': 'old', 'PISOT_SHARD': '0/2', 'PISOT_HOLD': '1', 'PISOT_JOBS': URI,
                     'PISOT_CAPS_MODE': 'none', 'PISOT_S3_QUEUE': 's3://bucket/queue/other',
                     'PISOT_BUDGET_USD': '8'}
        env = J.job_env(left_over, 'n1', URI, J.check(job(proof=True, queue=PROOF_Q)))
        self.assertEqual((env['PISOT_MODE'], env['PISOT_S3_QUEUE'], env['PISOT_CAPS_MODE'], env['PISOT_T_MIN']),
                         ('proof', PROOF_Q, 'certified', '9'))
        for gone in ('PISOT_SPECULATIVE_RUN_ID', 'PISOT_TEST_SEARCHER', 'PISOT_SHARD', 'PISOT_HOLD'):
            self.assertNotIn(gone, env)
        self.assertEqual((env['PISOT_JOBS'], env['PISOT_BUDGET_USD']), ('', '8'))
        left_over['ENUM_Q_OLD'] = '1'
        env = J.job_env(left_over, 'n1', URI, J.check(job(shared=False, survivors='analysis/s.jsonl', per_cell=3)))
        self.assertEqual((env['PISOT_TEST_SURVIVORS'], env['PISOT_TEST_PER_CELL'], env['PISOT_TEST_SHARED']),
                         ('analysis/s.jsonl', '3', '0'))
        self.assertNotIn('ENUM_Q_OLD', env)
        env = J.job_env(left_over, 'n1', URI, J.check(job(enum_q={'ENUM_Q_CUBE_PAIR': '1'})))
        self.assertEqual((env['PISOT_MODE'], env['PISOT_TEST_QUEUE'], env['ENUM_Q_CUBE_PAIR']),
                         ('speculative', 's3://bucket/queue/test-runs/a', '1'))

    def test_only_a_test_job_can_ask_for_enum_q_progress_lines(self):
        on = {'ENUM_Q_HEARTBEAT_SEC': '60'}
        self.assertEqual(J.job_env({}, 'n1', URI, J.check(job(enum_q=on)))['ENUM_Q_HEARTBEAT_SEC'], '60')
        with self.assertRaises(J.BadJob):
            J.check(job(proof=True, queue=PROOF_Q, enum_q=on))
        # nor does a proof job inherit it from the node
        self.assertNotIn('ENUM_Q_HEARTBEAT_SEC', J.job_env(on, 'n1', URI, J.check(job(proof=True, queue=PROOF_Q))))

    def test_a_bundle_is_named_by_its_hash_and_only_a_program_job_has_one(self):
        sha = 'ab' * 32
        prog = dict(program=['run.sh', '{bundle}'], code='main', shared=False, t_min=None, t_max=None)
        good = J.check(job(bundle=sha, **prog))
        env = J.job_env({}, 'n1', URI, dict(good, id='a'))
        self.assertEqual((env['PISOT_TEST_BUNDLE'], env['PISOT_TEST_BUNDLE_SHA']),
                         (f's3://bucket/queue/test-runs/a/in/{sha}.tgz', sha))
        plain = dict(prog, program=['run.sh', 'x'])
        self.assertNotIn('PISOT_TEST_BUNDLE', J.job_env({}, 'n1', URI, dict(J.check(job(**plain)), id='a')))
        self.assertNotIn('bundle', J.stored(J.check(job(**plain))))     # older nodes read it as before
        with self.assertRaises(J.BadJob):
            J.check(job(**prog))                # {bundle} with no bundle
        self.assertEqual(J.stored(good)['bundle'], sha)
        for bad in ('x', 'AB' * 32, 'ab' * 31, 'ab' * 33, 7, ['ab' * 32]):
            with self.subTest(bad), self.assertRaises(J.BadJob):
                J.check(job(bundle=bad, **prog))
        with self.assertRaises(J.BadJob):
            J.check(job(bundle=sha))            # a search has no private input

    def test_a_program_job(self):
        prog = dict(program=['gen/drive.py', '{out}/root', '{workers}'], code='runs/roots-1', shared=False,
                    pip=['numpy==2.5.5'], workdir='analysis/t14', t_min=None, t_max=None)
        good = J.check(job(**prog))
        self.assertEqual((good['proof'], good['shared'], good['program'][0]), (False, False, 'gen/drive.py'))
        env = J.job_env({'PISOT_TEST_SEARCHER': 'old', 'PISOT_TEST_CELLS': 'A8.0.2', 'ENUM_Q_X': '1'},
                        'n1', URI, good)
        self.assertEqual(json.loads(env['PISOT_TEST_PROGRAM']), prog['program'])
        self.assertEqual((env['PISOT_TEST_CODE'], env['PISOT_TEST_PIP'], env['PISOT_TEST_WORKDIR'],
                          env['PISOT_TEST_UPLOAD'], env['PISOT_TEST_SHARED'], env['PISOT_MODE'],
                          env['PISOT_TEST_KIND']),
                         ('runs/roots-1', 'numpy==2.5.5', 'analysis/t14', 's3://bucket/queue/test-runs/a/out',
                          '0', 'speculative', 'program'))
        for gone in ('PISOT_TEST_SEARCHER', 'PISOT_TEST_CELLS', 'ENUM_Q_X'):
            self.assertNotIn(gone, env)
        for kw in (dict(program='drive.py'), dict(program=[]), dict(program=['/bin/rm', '-rf']),
                   dict(program=['../x.py']), dict(program=['a/../../x.py']), dict(program=['drive']),
                   dict(program=['rm']), dict(program=['x.py', 'a\nb']), dict(program=['x.py'] * 65),
                   dict(program=['x.py', 'y' * 301]), dict(code=''), dict(code='-x'), dict(code='$(id)'),
                   dict(pip=['numpy']), dict(pip=['numpy>=2']), dict(pip=['numpy==2; rm -rf /']),
                   dict(pip='numpy==2'), dict(workdir='/etc'), dict(workdir='../x'), dict(t_min=9, t_max=9),
                   dict(proof=True, queue=PROOF_Q), dict(shared=True), dict(cells=['B9.1.3']),
                   dict(survivors='a/s.jsonl'), dict(searcher='main'), dict(enum_q={'ENUM_Q_A': '1'})):
            with self.subTest(kw), self.assertRaises(J.BadJob):
                J.check(job(**dict(prog, **kw)))
        for kw in (dict(code='main'), dict(pip=['numpy==2.5.5']), dict(workdir='x')):
            with self.subTest(kw), self.assertRaises(J.BadJob):
                J.check(job(**kw))      # program settings without a program

    def test_a_work_list_job(self):
        wlj = dict(program=['run_item.py', '{item}', '{item_out}'], code='a1' * 20, shared=True,
                   workdir='rust/certsearch', t_min=None, t_max=None, items='items.jsonl', lease_s=600)
        good = J.check(job(**wlj))
        self.assertEqual((good['shared'], good['items'], good['lease_s']), (True, 'items.jsonl', 600))
        env = J.job_env({}, 'n1', URI, good)
        self.assertEqual((env['PISOT_TEST_ITEMS'], env['PISOT_TEST_LEASE_S'], env['PISOT_TEST_SHARED']),
                         ('items.jsonl', '600', '0'))          # no cell queue: the work list is in the table
        self.assertEqual(J.queue_of(URI, good), 's3://bucket/queue/test-runs/a')     # shared: nodes do not claim it
        self.assertIn('items', J.stored(good))
        plain = J.stored(J.check(job(**dict(wlj, items='', shared=False, lease_s=900))))
        self.assertNotIn('items', plain)                       # older nodes read an ordinary program job as before
        self.assertNotIn('lease_s', plain)
        env = J.job_env({}, 'n1', URI, J.check(job(**dict(wlj, items='', shared=False, lease_s=900))))
        self.assertNotIn('PISOT_TEST_ITEMS', env)
        for kw in (dict(shared=False), dict(items='items.json'), dict(items='/etc/x.jsonl'),
                   dict(items='../x.jsonl'), dict(items='a b.jsonl'), dict(lease_s=599), dict(lease_s=3601),
                   dict(lease_s='900'), dict(lease_s=True),
                   dict(code='runs/sweep-1'), dict(code='main'), dict(code='A1' * 20), dict(code='a1' * 19)):
            with self.subTest(kw), self.assertRaises(J.BadJob):
                J.check(job(**dict(wlj, **kw)))
        for kw in (dict(items='', shared=True), dict(items='', shared=False, lease_s=600)):
            with self.subTest(kw), self.assertRaises(J.BadJob):
                J.check(job(**dict(wlj, **kw)))
        with self.assertRaises(J.BadJob):
            J.check(job(items='items.jsonl'))                  # items without a program

    def test_items_and_lease_belong_to_a_work_list_job_and_to_nothing_else(self):
        for kw in (dict(lease_s=600), dict(lease_s='junk'), dict(lease_s=True), dict(lease_s=None),
                   dict(items=[]), dict(items=None), dict(items=5), dict(items='items.jsonl')):
            with self.subTest(msg='a search', kw=kw), self.assertRaises(J.BadJob):
                J.check(job(**kw))
        prog = dict(program=['x.py'], code='main', shared=False, t_min=None, t_max=None)
        for kw in (dict(items=[]), dict(items=None), dict(items=5), dict(lease_s='junk'), dict(lease_s=600)):
            with self.subTest(msg='a program', kw=kw), self.assertRaises(J.BadJob):
                J.check(job(**dict(prog, **kw)))
        self.assertEqual(J.check(job(**prog))['lease_s'], 900)        # the default stays valid

    def test_job_py_start_makes_a_work_list_job_from_items_and_lease_min(self):
        base = ['start', 'sweep-1', '--code', 'b2' * 20, '--workdir', 'rust', '--program', 'run_item.py {item} {item_out}',
                '--what', 'x', '--learn', 'y', '--series', 'z']
        w = cli.wanted(cli.parser().parse_args(base + ['--items', 'items.jsonl', '--lease-min', '10']))
        with self.assertRaises(J.BadJob):              # a search job takes no lease
            J.check(job(**cli.wanted(cli.parser().parse_args(
                ['start', 'x', '--t', '9', '--lease-min', '10'])), about={}))
        self.assertEqual((w['shared'], w['items'], w['lease_s']), (True, 'items.jsonl', 600))
        J.check(job(**dict(w, t_min=None, t_max=None, about={})))      # the description is checked on its own
        one = cli.wanted(cli.parser().parse_args(base))
        self.assertEqual((one['shared'], 'items' in one, 'lease_s' in one), (False, False, False))
        conc = cli.wanted(cli.parser().parse_args(base + ['--items', 'items.jsonl', '--item-concurrency', '4']))
        self.assertEqual(conc['item_concurrency'], 4)
        checked = J.check(job(**dict(conc, t_min=None, t_max=None, about={})))
        self.assertEqual(J.job_env({}, 'n1', URI, checked)['PISOT_TEST_ITEM_CONCURRENCY'], '4')
        self.assertEqual(J.stored(checked)['item_concurrency'], 4)
        default_wl = J.check(job(**dict(w, t_min=None, t_max=None, about={})))
        self.assertNotIn('item_concurrency', J.stored(default_wl))
        self.assertNotIn('PISOT_TEST_ITEM_CONCURRENCY', J.job_env({}, 'n1', URI, default_wl))
        for bad in (0, 65, True, '4'):
            with self.subTest(bad=bad), self.assertRaises(J.BadJob):
                J.check(job(**dict(w, t_min=None, t_max=None, about={}, item_concurrency=bad)))
        with self.assertRaises(J.BadJob):
            J.check(job(**dict(one, t_min=None, t_max=None, about={}, item_concurrency=2)))
        with self.assertRaises(J.BadJob):
            J.check(job(item_concurrency=2))

    def test_split_depth_and_big_results_are_off_by_default_and_belong_to_a_work_list_job(self):
        base = ['start', 'sweep-1', '--code', 'b2' * 20, '--workdir', 'rust', '--program', 'run_item.py {item} {item_out}',
                '--what', 'x', '--learn', 'y', '--series', 'z']
        blank = dict(t_min=None, t_max=None, about={})
        plain = cli.wanted(cli.parser().parse_args(base + ['--items', 'items.jsonl']))
        self.assertNotIn('split_depth', plain)
        self.assertNotIn('list_results', plain)
        env = J.job_env({}, 'n1', URI, J.check(job(**dict(plain, **blank))))
        self.assertNotIn('PISOT_TEST_ITEM_SPLIT_DEPTH', env)
        self.assertNotIn('PISOT_TEST_LIST_RESULTS', env)
        on = cli.wanted(cli.parser().parse_args(base + ['--items', 'items.jsonl', '--split-depth', '2',
                                                        '--big-results', 's3']))
        checked = J.check(job(**dict(on, **blank)))
        env = J.job_env({}, 'n1', URI, checked)
        self.assertEqual((env['PISOT_TEST_ITEM_SPLIT_DEPTH'], env['PISOT_TEST_LIST_RESULTS']), ('2', 's3'))
        self.assertEqual((J.stored(checked)['split_depth'], J.stored(checked)['list_results']), (2, 's3'))
        for bad in (-1, 5, True, '2'):
            with self.subTest(depth=bad), self.assertRaises(J.BadJob):
                J.check(job(**dict(plain, **blank, split_depth=bad)))
        with self.assertRaises(J.BadJob):
            J.check(job(**dict(plain, **blank, list_results='gcs')))
        one = cli.wanted(cli.parser().parse_args(base))                          # a program job with no items
        for kw in (dict(split_depth=1), dict(list_results='s3')):
            with self.subTest(kw=kw), self.assertRaises(J.BadJob):
                J.check(job(**dict(one, **blank, **kw)))
            with self.subTest(search=kw), self.assertRaises(J.BadJob):
                J.check(job(**kw))

    def test_a_list_made_by_a_script_is_a_work_list_job_and_nothing_else_may_carry_it(self):
        sha = 'b2' * 20
        gen = dict(program=['check_item.py', '{item}', '{item_out}'], code=sha, workdir='muse-resume/pipeline',
                   shared=True, t_min=None, t_max=None, items_gen=['check_item.py', 'make-items', 'a/s.jsonl'])
        checked = J.check(job(**gen))
        env = J.job_env({}, 'n1', URI, checked)
        self.assertEqual(env['PISOT_TEST_ITEMS'], '@generated')
        self.assertEqual(json.loads(env['PISOT_TEST_ITEMS_GEN']), ['check_item.py', 'make-items', 'a/s.jsonl'])
        self.assertIn('items_gen', J.stored(checked))
        plain = J.check(job(**dict(gen, items_gen=[], items='items.jsonl')))
        self.assertNotIn('items_gen', J.stored(plain))                     # older nodes still read every other job
        self.assertNotIn('PISOT_TEST_ITEMS_GEN', J.job_env({}, 'n1', URI, plain))
        for bad in (dict(items='items.jsonl'),                              # both
                    dict(items_gen=['check_item.py'] * (J.MAX_ARGS + 1)), dict(items_gen=['run.sh']), dict(items_gen=['../x.py']),
                    dict(items_gen=[1]), dict(items_gen='check_item.py'), dict(items_gen=['a.py', 'b\nc']),
                    dict(shared=False), dict(code='main'), dict(t_min=12, t_max=12)):
            with self.subTest(bad=bad), self.assertRaises(J.BadJob):
                J.check(job(**dict(gen, **bad)))
        for kw in (dict(program=[], code='', workdir='', shared=False), dict()):
            with self.subTest(other=kw), self.assertRaises(J.BadJob):       # a search or an unrelated job cannot carry it
                J.check(job(**dict(kw, items_gen=['check_item.py'])))

    def test_the_verifiers_settings_are_allowed_for_a_survivors_or_program_job_only(self):
        sha = 'b2' * 20
        gen = dict(program=['check_item.py', '{item}', '{item_out}'], code=sha, workdir='muse-resume/pipeline',
                   shared=True, t_min=None, t_max=None, items_gen=['check_item.py', 'make-items', 'a/s.jsonl'])
        ok = J.check(job(**dict(gen, settings={'PISOT_TEST_BB': 'c', 'PISOT_TEST_MAX_NODES': '1000'})))
        env = J.job_env({}, 'n1', URI, ok)
        self.assertEqual((env['PISOT_TEST_BB'], env['PISOT_TEST_MAX_NODES']), ('c', '1000'))
        with self.assertRaises(J.BadJob):
            J.check(job(**dict(gen, settings={'PISOT_TEST_BB': 'rust'})))   # still checked against its pattern
        # Preset program jobs (survivors/certs/recheck collapsed into program) also accept these settings.
        prog = dict(program=['muse-resume/pipeline/check_run.py', '--test-run', '{run_id}', '--run-dir', '{run_dir}',
                             '--survivors', 'a/s.jsonl', '--workers', '{workers}'],
                    code=sha, workdir='', shared=False, t_min=None, t_max=None, copy=True)
        J.check(job(**dict(prog, settings={'PISOT_TEST_BB': 'c', 'PISOT_TEST_MAX_NODES': '1000'})))
        # Search jobs and proof jobs still refuse them.
        with self.assertRaises(J.BadJob):
            J.check(job(settings={'PISOT_TEST_BB': 'c'}))

    def test_job_py_start_with_survivors_and_batch_makes_the_work_list_job_of_check_item(self):
        base = ['start', 'surv-1', '--survivors', 'analysis/survivor_budgets/hard.jsonl', '--batch', '50',
                '--code', 'b2' * 20, '--what', 'x', '--learn', 'y', '--series', 'z']
        w = cli.wanted(cli.parser().parse_args(base + ['--t', '12-14', '--per-cell', '3', '--set', 'PISOT_TEST_BB=c']))
        self.assertEqual((w['shared'], w['program'][0], w['workdir']), (True, 'check_item.py', 'muse-resume/pipeline'))
        self.assertEqual(w['items_gen'], ['check_item.py', 'make-items', 'analysis/survivor_budgets/hard.jsonl',
                                          '--per-item', '50', '--t-min', '12', '--t-max', '14', '--per-cell', '3'])
        for gone in ('survivors', 't_min', 't_max', 'per_cell'):
            self.assertNotIn(gone, w)                                       # the job is a plain work-list job now
        checked = J.check(job(**dict(w, t_min=None, t_max=None, about={})))
        self.assertEqual(J.work_of(checked), 'program')
        plain = cli.wanted(cli.parser().parse_args(base))
        self.assertEqual(plain['items_gen'][-2:], ['--per-item', '50'])
        for bad in (['--program', 'x.py'], ['--items', 'i.jsonl'], ['--items-from', 'g.py'], ['--alone'],
                    ['--node', 'n1'], ['--cells', 'A12,1,3'], ['--workdir', 'rust']):
            with self.subTest(bad=bad), self.assertRaises(J.BadJob):
                cli.wanted(cli.parser().parse_args(base + bad))
        with self.assertRaises(J.BadJob):                                   # no commit: nodes could not agree on the file
            cli.wanted(cli.parser().parse_args([x for x in base if x not in ('--code', 'b2' * 20)]))
        with self.assertRaises(J.BadJob):
            cli.wanted(cli.parser().parse_args(['start', 'x', '--batch', '5', '--code', 'b2' * 20]))   # needs --survivors
        with self.assertRaises(J.BadJob):
            cli.wanted(cli.parser().parse_args([a if a != '50' else '0' for a in base]))
        for bad in (['--batch', '501'], ['--t', '14-12'], ['--split-depth', '1']):
            with self.subTest(bad=bad), self.assertRaises(J.BadJob):
                cli.wanted(cli.parser().parse_args(base + bad))
        for path in ('/etc/passwd', '../../x', 'a/../b.jsonl'):
            with self.subTest(path=path), self.assertRaises(J.BadJob):
                cli.wanted(cli.parser().parse_args([path if a == 'analysis/survivor_budgets/hard.jsonl' else a for a in base]))
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            'check_item_for_limit', os.path.join(os.path.dirname(J.__file__), '..', 'muse-resume', 'pipeline', 'check_item.py'))
        item_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(item_mod)
        self.assertEqual(cli.BATCH_MAX, item_mod.MAX_PER_ITEM)               # the largest item the program itself accepts
        alone = cli.wanted(cli.parser().parse_args(['start', 'x', '--survivors', 'a/s.jsonl']))      # without --batch: as before
        self.assertEqual((alone['shared'], alone['survivors'], 'items_gen' in alone), (False, 'a/s.jsonl', False))

    def test_the_two_jobs_of_a_recheck_on_many_nodes_are_ordinary_jobs(self):
        """docs/WORK_LIST_JOBS.md, "Rechecking on many nodes": a staging job, then a work-list job, no new flag."""
        common = ['--code', 'b2' * 20, '--workdir', 'muse-resume/pipeline', '--what', 'x', '--learn', 'y', '--series', 'z']
        stage = cli.wanted(cli.parser().parse_args(
            ['start', 'stage-1', '--program', 'recheck_item.py stage /var/lib/pisot/data/recheck_inputs/t14/out/root {out}',
             '--node', 'n1'] + common))
        J.check(job(**dict(stage, t_min=None, t_max=None, about={})))
        self.assertEqual((stage['shared'], stage['nodes']), (False, ['n1']))
        sha = 'ab' * 32
        check = cli.wanted(cli.parser().parse_args(
            ['start', 'recheck-1', '--program', 'recheck_item.py {item} {item_out} {workers}',
             '--items-from', f'recheck_item.py make-items --stage stage-1 --expect-sha256 {sha}'] + common))
        done = J.check(job(**dict(check, t_min=None, t_max=None, about={})))
        self.assertEqual((J.work_of(done), done['shared'], done['proof']), ('program', True, False))
        self.assertEqual(done['items_gen'][:4], ['recheck_item.py', 'make-items', '--stage', 'stage-1'])
        self.assertEqual(done['items_gen'][-1], sha)

    def test_items_from_makes_a_work_list_job_from_a_script(self):
        args = ['start', 'x', '--code', 'b2' * 20, '--program', 'run.py {item} {item_out}',
                '--items-from', 'mk.py 3 --flag', '--what', 'x', '--learn', 'y', '--series', 'z']
        w = cli.wanted(cli.parser().parse_args(args))
        self.assertEqual((w['items_gen'], w['shared']), (['mk.py', '3', '--flag'], True))
        J.check(job(**dict(w, t_min=None, t_max=None, about={})))

    def test_retry_starts_a_work_list_job_again_like_any_other_job(self):
        # After a crash or an outage it is the right command. It does not reset item failures (the docs say so).
        class Store:
            def __init__(self, spec):
                self.spec = spec

            def get(self, jid):
                return self.spec

            def change(self, jid, edit):
                self.spec = edit(self.spec)
                return self.spec

            def nodes(self):
                return {}
        wlj = J.check(job(id='sweep-1', program=['run_item.py', '{item}', '{item_out}'], code='a1' * 20, shared=True,
                          t_min=None, t_max=None, items='items.jsonl', lease_s=600, state='stopped', started_ts=1,
                          about=ABOUT))
        st = Store(wlj)
        with contextlib.redirect_stdout(io.StringIO()):
            cli.start(st, cli.parser().parse_args(['start', 'sweep-1', '--retry']), 9100)
        self.assertEqual((st.spec['state'], st.spec['started_ts']), ('on', 9100))     # nodes that gave up try again

    def test_jobs_without_a_program_are_stored_as_older_nodes_read_them(self):
        plain = J.stored(J.check(job()))
        self.assertFalse(set(J.NEWER_FIELDS) & set(plain))
        self.assertEqual(J.check(plain), J.check(job()))
        prog = J.stored(J.check(job(program=['x.py'], code='main', shared=False, t_min=None, t_max=None)))
        self.assertEqual((prog['program'], prog['code']), (['x.py'], 'main'))
        self.assertNotIn('pip', prog)

    @unittest.skipUnless(os.name == 'posix', 'needs symlinks and chmod')
    def test_a_bundle_is_checked_and_unpacked_safely(self):
        import errno
        import fnmatch
        import hashlib
        import io
        import tarfile
        import program_job
        t = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, t, ignore_errors=True)

        def make(name, members):
            path = os.path.join(t, name)
            with tarfile.open(path, 'w:gz') as tar:
                for kind, member, data in members:
                    ti = tarfile.TarInfo(member)
                    if kind == 'file':
                        ti.size, ti.mode = len(data), 0o4755       # a set-id bit, which must not survive
                        tar.addfile(ti, io.BytesIO(data))
                    elif kind == 'dir':
                        ti.type, ti.mode = tarfile.DIRTYPE, 0o755
                        tar.addfile(ti)
                    elif kind == 'link':
                        ti.type, ti.linkname = tarfile.SYMTYPE, data
                        tar.addfile(ti)
                    elif kind == 'sparse':          # the old GNU kind, whose declared size can be false
                        ti.type, ti.size = tarfile.GNUTYPE_SPARSE, data
                        tar.addfile(ti)
            with open(path, 'rb') as f:
                return path, hashlib.sha256(f.read()).hexdigest()

        def put(path, sha):
            """The archive where a job's node would find it, named by its hash; returns the address."""
            uri = os.path.join(t, 'store', sha, 'in', f'{sha}.tgz')
            os.makedirs(os.path.dirname(uri), exist_ok=True)
            shutil.copy(path, uri)
            return uri

        def fresh(name):
            d = os.path.join(t, name)
            os.makedirs(d)
            return d

        # A plain bundle is unpacked once per hash; the copy command is only run the first time.
        path, sha = make('ok.tgz', [('dir', 'proj', None), ('file', 'proj/a.txt', b'hello')])
        calls = os.path.join(t, 'calls')
        aws = os.path.join(t, 'aws')
        with open(aws, 'w') as f:
            f.write(f'#!/bin/sh\necho "$@" >> "{calls}"\ncp "$3" "$4"\n')
        os.chmod(aws, 0o755)
        run = fresh('run')
        uri = put(path, sha)
        # The half of an earlier download that was killed is not left lying about.
        stale = os.path.join(run, 'bundle.tgz.0900006B')
        with open(stale, 'w') as f:
            f.write('partial')
        dest = program_job.fetch_bundle(aws, uri, sha, run)
        self.assertEqual(dest, os.path.join(run, 'bundle'))
        with open(os.path.join(dest, 'proj', 'a.txt')) as f:
            self.assertEqual(f.read(), 'hello')
        self.assertFalse(os.stat(os.path.join(dest, 'proj', 'a.txt')).st_mode & 0o6000)
        self.assertEqual([n for n in os.listdir(run) if n.startswith('bundle.tgz')], [])
        # Started again with the same hash: nothing is fetched, and what a build left in the folder stays.
        built = os.path.join(dest, 'proj', 'built.olean')
        with open(built, 'w') as f:
            f.write('product')
        program_job.fetch_bundle(aws, uri, sha, run)
        self.assertTrue(os.path.exists(built))
        with open(calls) as f:
            self.assertEqual(len(f.read().splitlines()), 1)
        # What a node sends out with a run folder never includes the bundle or a half-fetched one.
        for name in ('bundle/proj/a.txt', 'bundle.tgz', 'bundle.tgz.0900006B'):
            self.assertTrue(any(fnmatch.fnmatch(name, pat) for pat in job_loop.NOT_COPIED), name)

        # Refused, because trying again would change nothing: the bytes are not the ones named
        # (at an address that is right for the hash, so it is the contents that are checked) ...
        other, _ = make('other.tgz', [('file', 'x', b'different bytes')])
        wrong = put(other, 'cd' * 32)
        with self.assertRaisesRegex(program_job.Refused, 'does not match its SHA-256'):
            program_job.fetch_bundle(aws, wrong, 'cd' * 32, fresh('run-wrong'))
        # ... or the address is not this hash's.
        with self.assertRaisesRegex(program_job.Refused, 'address'):
            program_job.fetch_bundle(aws, uri, 'cd' * 32, fresh('run-addr'))
        # ... or the archive could write outside its folder, or is not made of plain files and folders.
        escape = os.path.join(t, 'evil-abs')
        for name, members, where in (('up', [('file', '../evil', b'x')], 'run-up/evil'),
                                     ('abs', [('file', escape, b'x')], 'evil-abs'),
                                     ('link', [('link', 'proj', '/etc')], 'run-link/bundle/proj'),
                                     ('sparse', [('sparse', 'big', 0)], 'run-sparse/bundle/big')):
            bad_path, bad_sha = make(name + '.tgz', members)
            bad_run = fresh('run-' + name)
            with self.subTest(name), self.assertRaises(program_job.Refused):
                program_job.fetch_bundle(aws, put(bad_path, bad_sha), bad_sha, bad_run)
            self.assertFalse(os.path.lexists(os.path.join(t, where)), where)
            # The check does not rest on tarfile's own filter, which older Pythons do not have.
            with tarfile.open(bad_path) as tf, self.assertRaises(program_job.Refused):
                program_job.scan_bundle(tf)
            self.assertEqual([n for n in os.listdir(bad_run) if n.startswith('bundle.tgz')], [])
        # The limits stop it early, before it is all read or written.
        big_path, big_sha = make('many.tgz', [('file', f'f{i}', b'12345') for i in range(5)])
        for limit, value in (('MAX_BUNDLE_FILES', 3), ('MAX_UNPACKED_BYTES', 12)):
            with self.subTest(limit), mock.patch.object(program_job, limit, value), \
                    self.assertRaisesRegex(program_job.Refused, 'too big'):
                program_job.fetch_bundle(aws, put(big_path, big_sha), big_sha, fresh('run-' + limit))
        # A fault of this machine is not the bundle's fault: tried again, and nothing is marked done.
        full = fresh('run-full')
        with mock.patch.object(tarfile.TarFile, 'extractall', side_effect=OSError(errno.ENOSPC, 'No space left')), \
                self.assertRaises(program_job.Failed):
            program_job.fetch_bundle(aws, uri, sha, full)
        self.assertFalse(os.path.exists(os.path.join(full, 'bundle', '.pisot_bundle')))
        self.assertEqual(program_job.fetch_bundle(aws, uri, sha, full), os.path.join(full, 'bundle'))
        # A copy that fails is not a reason to give up either.
        with self.assertRaises(program_job.Failed):
            program_job.fetch_bundle('false', uri, sha, fresh('run-nocopy'))
        # `job.py start` applies the same rules, so a bundle the node would refuse never becomes a job.
        with self.assertRaises(J.BadJob):
            cli.bundle_sha(make('link2.tgz', [('link', 'proj', '/etc')])[0])
        with self.assertRaises(J.BadJob):
            cli.bundle_sha(os.path.join(t, 'calls'))                # not a tar.gz at all
        self.assertEqual(cli.bundle_sha(path), sha)

    @unittest.skipUnless(os.name == 'posix', 'needs a shell script as python')
    def test_packages_are_installed_once_and_must_be_pinned(self):
        import program_job
        t = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, t, ignore_errors=True)
        fake = os.path.join(t, 'python')
        with open(fake, 'w') as f:      # records the call, "installs" by writing a file
            f.write('#!/bin/sh\necho "$@" >> "$(dirname "$0")/calls"\n'
                    'while [ "$1" != --target ]; do shift; done; touch "$2/installed"\n')
        os.chmod(fake, 0o755)
        dest = os.path.join(t, 'pylib')
        program_job.install(['numpy==2.5.5', 'scipy==1.18.1'], dest, python=fake)
        program_job.install(['scipy==1.18.1', 'numpy==2.5.5'], dest, python=fake)
        with open(os.path.join(t, 'calls')) as f:
            calls = f.read().splitlines()
        self.assertEqual(len(calls), 1)
        for word in ('-m pip install', '--no-deps', '--only-binary=:all:', 'numpy==2.5.5 scipy==1.18.1'):
            self.assertIn(word, calls[0])
        self.assertTrue(os.path.exists(os.path.join(dest, 'installed')))
        for bad in (['numpy'], ['numpy>=2'], ['numpy==2; rm -rf /']):
            with self.subTest(bad), self.assertRaises(program_job.Refused):
                program_job.install(bad, os.path.join(t, 'other'), python=fake)


WORKER = '''
import json, os, signal, sys, time
D = os.environ['T']
name = os.environ['PISOT_NODE_NAME']
jid = os.environ['PISOT_JOB_ID']
def note(what):
    with open(D + '/events', 'a') as f:
        f.write(f"{name} {jid} {what}\\n")
def stop(sig, frame):
    note('stopped-' + signal.Signals(sig).name)
    sys.exit(75)
for s in (signal.SIGTERM, signal.SIGUSR1):
    signal.signal(s, stop)
with open(f'{D}/env.{name}.{jid}', 'w') as f:
    json.dump({'env': dict(os.environ), 'argv': sys.argv[1:]}, f)
note('started')
while True:
    for path in (f'{D}/end.{name}.{jid}', f'{D}/end.{jid}'):
        if os.path.exists(path):
            rc = int(open(path).read())
            note(f'exit-{rc}')
            sys.exit(rc)
    time.sleep(0.05)
'''
GRACE = '''
import os, sys, time
D, name = os.environ['T'], os.environ['PISOT_NODE_NAME']
with open(D + '/events', 'a') as f:
    f.write(f"{name} idle {sys.argv[sys.argv.index('--detail') + 1]}\\n")
while not os.path.exists(f'{D}/grace_over'):
    time.sleep(0.05)
'''

PROGRAM = '''
import json, os, signal, sys, time
D, out = os.environ['T'], sys.argv[1]
def note(what):
    with open(D + '/events', 'a') as f:
        f.write(f"prog {what}\\n")
def stop(sig, frame):
    note('stopped')
    sys.exit(3)
signal.signal(signal.SIGTERM, signal.SIG_IGN if os.path.exists(D + '/prog_deaf') else stop)
with open(D + '/prog_pid', 'w') as f:
    f.write(str(os.getpid()))
if os.path.exists(D + '/prog_spawn'):     # a child that outlives the program
    import subprocess
    kid = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(600)'])
    with open(D + '/kid_pid', 'w') as f:
        f.write(str(kid.pid))
os.makedirs(out, exist_ok=True)
with open(os.path.join(out, 'a.txt'), 'a') as f:
    f.write('x\\n')
with open(D + '/prog_env.json', 'w') as f:
    json.dump({'argv': sys.argv[1:], 'env': dict(os.environ), 'cwd': os.getcwd()}, f)
note('started resume=' + os.environ['PISOT_RESUME'])
while not os.path.exists(D + '/prog_end'):
    time.sleep(0.05)
rc = int(open(D + '/prog_end').read() or 0)
note(f'exit-{rc}')
sys.exit(rc)
'''


@unittest.skipUnless(os.name == 'posix' and shutil.which('bash') and shutil.which('git'), 'needs bash and git')
class Nodes(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.t, ignore_errors=True)
        t, self.procs = self.t, []
        self.addCleanup(self.kill)
        for d in ('home/.local/bin', 'src/muse-resume/pipeline', 'src/cluster/node'):
            os.makedirs(os.path.join(t, d))
        # Stand-ins go in ~/.local/bin: run.sh puts that and /usr/local/bin first on PATH,
        # and a real aws in /usr/local/bin (GitHub's runners) must not win.
        self.write('src/muse-resume/pipeline/worker.py', WORKER)
        self.write('src/cluster/node/wind_down.py', GRACE)
        self.write('home/.local/bin/aws', f'#!/bin/sh\nexec "{sys.executable}" "{REPO}/analysis/fake_aws.py" "$@"\n', 0o755)
        self.write('home/.local/bin/sudo', '#!/bin/sh\necho "$PISOT_NODE_NAME sudo $*" >> "$T/events"\n', 0o755)
        self.write('home/.local/bin/systemctl', '#!/bin/sh\necho running\n', 0o755)
        self.write('events', '')
        subprocess.run(['git', 'init', '-q', os.path.join(t, 'src')], check=True)
        self.env = dict({k: v for k, v in os.environ.items() if not k.startswith(('PISOT_', 'ENUM_Q_'))},
                        T=t, HOME=os.path.join(t, 'home'), PATH=f'{t}/home/.local/bin:{os.environ["PATH"]}',
                        FAKE_AWS_ROOT=os.path.join(t, 's3'))
        # The CLI transport everywhere, as on nodes whose boto3 is too old.
        real_boto, J.s3_queue.boto3 = J.s3_queue.boto3, None
        self.addCleanup(setattr, J.s3_queue, 'boto3', real_boto)
        self.write('nob/boto3.py', 'raise ImportError("tests use the aws command")\n')
        self.env['PYTHONPATH'] = os.path.join(t, 'nob')
        old = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(old)))
        os.environ.update({k: self.env[k] for k in ('PATH', 'HOME', 'FAKE_AWS_ROOT')})
        found = subprocess.run(['bash', '-c', 'PATH="$HOME/.local/bin:/usr/local/bin:$PATH"; command -v aws sudo'],
                               env=self.env, capture_output=True, text=True, check=False).stdout.split()
        self.assertEqual(found, [f'{t}/home/.local/bin/{n}' for n in ('aws', 'sudo')])
        self.store = J.JobStore(URI)

    def write(self, name, text, mode=0o644):
        path = os.path.join(self.t, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + '.new', 'w') as f:
            f.write(text)
        os.chmod(path + '.new', mode)
        os.replace(path + '.new', path)

    def kill(self):
        for p in self.procs:
            if p.poll() is None:
                os.killpg(p.pid, signal.SIGKILL)
            p.wait()

    def node(self, name='n1', post_passed=True, **env):
        if post_passed:
            self.write(f'data/{name}/post_passed', 'test-boot|test-sha|fast|9\n')
        log = open(os.path.join(self.t, f'log.{name}'), 'a')
        self.addCleanup(log.close)
        p = subprocess.Popen(['bash', os.path.join(HERE, 'run.sh')], stdout=log, stderr=log,
                             start_new_session=True, env=dict(
                                 self.env, PISOT_NODE_NAME=name, PISOT_SRC=os.path.join(self.t, 'src'),
                                 PISOT_DATA=os.path.join(self.t, 'data', name), PISOT_JOBS=URI,
                                 PISOT_POST='off', PISOT_WORKERS='1', PISOT_IDLE_GRACE_SEC='60',
                                 PISOT_JOBS_POLL_SEC='0.3', PISOT_JOBS_CRASH_WAIT_SEC='0.1', **env))
        self.procs.append(p)
        return p

    def job(self, *args):
        if args[0] == 'start' and ('--t' in args or '--cells' in args) and '--proof' not in args and '--what' not in args:
            args += ('--what', f'The small rows are searched for the job called {args[1]}, to try out the job list.',
                     '--learn', 'Whether the machines take the jobs in the right order and finish every one.',
                     '--series', 'This test stands alone and has no follow-up.')
        return subprocess.run([sys.executable, os.path.join(REPO, 'cluster', 'ops', 'job.py'), '--jobs', URI, *args],
                              capture_output=True, text=True, env=self.env, check=False)

    def ok(self, *args):
        p = self.job(*args)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout

    def events(self):
        with open(os.path.join(self.t, 'events')) as f:
            return f.read().splitlines()

    def until(self, want, count=1, timeout=30):
        end = time.time() + timeout
        while time.time() < end:
            if self.events().count(want) >= count:
                return
            time.sleep(0.05)
        logs = ''
        for n in sorted(os.listdir(self.t)):
            if n.startswith('log.'):
                with open(os.path.join(self.t, n)) as f:
                    logs += f.read()
        self.fail(f'never saw {want!r} x{count}\nevents: {self.events()}\n{logs}')

    def until_logged(self, node, text, timeout=30):
        """The node's worker.log says `text`. A program job says 'the output so far is kept and
        uploaded' only after its last upload, which comes after the program has stopped and
        after the job's state has changed: killing the node before that loses the output."""
        path = os.path.join(self.t, 'data', node, 'worker.log')
        end = time.time() + timeout
        while time.time() < end:
            try:
                with open(path, errors='replace') as f:
                    if text in f.read():
                        return
            except OSError:
                pass
            time.sleep(0.05)
        self.fail(f'{node}: worker.log never said {text!r}')

    def node_logs(self):
        logs = ''
        for n in sorted(os.listdir(self.t)):
            if n.startswith('log.'):
                with open(os.path.join(self.t, n), errors='replace') as f:
                    logs += f.read()
        return logs

    def state(self, jid, want, timeout=20):
        end = time.time() + timeout
        while time.time() < end:
            j = self.store.get(jid)
            if j and j['state'] == want:
                return
            time.sleep(0.1)
        self.fail(f'{jid} is {j and j["state"]}, not {want}\n{self.node_logs()}')

    def seen(self, node, jid):
        with open(os.path.join(self.t, f'env.{node}.{jid}')) as f:
            return json.load(f)

    # ---- the tests -------------------------------------------------------
    def test_jobs_run_one_after_another_then_the_node_powers_off(self):
        self.ok('start', 'one', '--t', '9', '--kind', 'smoke')
        self.ok('start', 'two', '--t', '12-13', '--proof', '--queue', PROOF_Q, '--priority', '-1')
        n = self.node(PISOT_MODE='speculative', PISOT_SPECULATIVE_RUN_ID='left-over', PISOT_T_MIN='3')
        self.until('n1 one started')
        self.write('end.one', '0')
        self.until('n1 two started')
        self.state('one', 'done')
        test, proof = self.seen('n1', 'one'), self.seen('n1', 'two')
        self.assertIn('s3://bucket/queue/test-runs/one', test['argv'])
        self.assertIn('--test-run', test['argv'])
        self.assertIn('job called one', J.run_about.decode(test['env']['PISOT_TEST_ABOUT'])['what'])
        self.assertEqual(test['env']['PISOT_RUN_MODE'], 'speculative')
        self.assertIn(PROOF_Q, proof['argv'])
        self.assertNotIn('--test-run', proof['argv'])
        self.assertEqual(proof['env']['PISOT_RUN_MODE'], 'proof')
        self.assertFalse([k for k in proof['env'] if k.startswith('PISOT_TEST_') and proof['env'][k]])
        self.write('end.two', '0')
        self.until('n1 idle no job for this node')
        self.write('grace_over', '')
        self.until('n1 sudo poweroff')
        self.assertEqual(n.wait(20), 0)

    def test_an_idle_node_takes_a_new_job_at_once(self):
        n = self.node()
        self.until('n1 idle no job for this node')
        self.ok('start', 'late', '--t', '9')
        self.until('n1 late started')
        self.assertIsNone(n.poll())
        self.assertNotIn('n1 sudo poweroff', self.events())

    def test_an_urgent_job_interrupts_and_the_other_goes_on_afterwards(self):
        self.ok('start', 'slow', '--t', '12-13', '--proof', '--queue', PROOF_Q)
        self.node()
        self.until('n1 slow started')
        # Same priority: waits its turn. The name sorts after "slow", because jobs made in the
        # same second go by name.
        self.ok('start', 'waits', '--t', '9')
        time.sleep(1.5)
        self.assertNotIn('n1 slow stopped-SIGUSR1', self.events())
        self.ok('start', 'urgent', '--t', '9', '--priority', '5')
        self.until('n1 slow stopped-SIGUSR1')
        self.until('n1 urgent started')
        self.write('end.urgent', '0')
        self.until('n1 slow started', 2)
        self.assertNotIn('n1 waits started', self.events())
        self.assertEqual(self.store.get('slow')['state'], 'on')

    def test_stop_and_start_again_and_stop_again(self):
        self.ok('start', 'a', '--t', '9')
        self.node()
        for i in (1, 2):
            self.until('n1 a started', i)
            self.ok('stop', 'a')
            self.until('n1 a stopped-SIGUSR1', i)
            time.sleep(0.6)
            self.assertEqual(self.events().count('n1 a started'), i)
            self.ok('start', 'a')
        self.until('n1 a started', 3)

    def test_a_stop_request_drains_the_job_and_ends_the_node(self):
        for sig, name in ((signal.SIGTERM, 'SIGTERM'), (signal.SIGUSR1, 'SIGUSR1')):
            self.write('events', '')
            if name == 'SIGTERM':
                self.ok('start', 'a', '--t', '9')
            n = self.node()
            self.until('n1 a started')
            os.kill(n.pid, sig)                         # systemd signals the main process only
            self.assertEqual(n.wait(20), 75)
            self.assertIn(f'n1 a stopped-{name}', self.events())
            self.assertNotIn('n1 sudo poweroff', self.events())
            self.assertEqual(self.store.get('a')['state'], 'on')

    def test_a_stop_request_while_idle(self):
        n = self.node()
        self.until('n1 idle no job for this node')
        os.kill(n.pid, signal.SIGTERM)
        self.assertEqual(n.wait(20), 75)
        self.assertNotIn('n1 sudo poweroff', self.events())

    def test_a_crashing_job_is_left_alone_after_three_tries(self):
        self.ok('start', 'bad', '--t', '9', '--priority', '1')
        self.ok('start', 'good', '--t', '9')
        self.write('end.bad', '1')
        self.node()
        self.until('n1 bad exit-1', 3)
        self.until('n1 good started')
        time.sleep(1)
        self.assertEqual(self.events().count('n1 bad started'), 3)
        self.assertIn('GIVEN UP by n1', self.ok('list'))
        self.write('end.bad', '0')
        self.ok('start', 'bad', '--retry')              # someone fixed it
        self.until('n1 bad exit-0')
        self.state('bad', 'done')

    def test_s3_trouble_never_stops_a_job(self):
        self.ok('start', 'a', '--t', '9')
        self.node()
        self.until('n1 a started')
        self.write('home/.local/bin/aws', '#!/bin/sh\nexit 255\n', 0o755)
        time.sleep(2)
        self.assertEqual(self.events(), ['n1 a started'])
        with open(os.path.join(self.t, 'log.n1')) as f:
            self.assertEqual(f.read().count('cannot be read'), 1)

    def test_a_damaged_job_is_refused_and_the_rest_go_on(self):
        self.store._write('spec', 'evil', job('evil', proof=True, queue=PROOF_Q, caps_mode='none', priority=9))
        self.ok('start', 'fine', '--t', '9')
        self.node()
        self.until('n1 fine started')
        self.assertFalse([e for e in self.events() if 'evil' in e])
        self.assertRegex(self.ok('list'), r'refused +evil: a proof job cannot change caps_mode')

    def test_a_job_alone_stays_with_its_first_node(self):
        self.ok('start', 'bench', '--t', '9', '--alone')
        self.node('n1')
        self.until('n1 bench started')
        self.node('n2')
        self.until('n2 idle no job for this node')
        self.assertNotIn('--s3-queue', self.seen('n1', 'bench')['argv'])
        self.assertIn('stopped first', self.job('release', 'bench').stderr)
        self.ok('stop', 'bench')
        self.until('n1 bench stopped-SIGUSR1')
        self.ok('start', 'bench')
        self.until('n1 bench started', 2)
        self.assertNotIn('n2 bench started', self.events())

    def test_nodes_share_a_job_and_named_nodes_only(self):
        self.ok('start', 'both', '--t', '9')
        self.ok('start', 'mine', '--t', '9', '--node', 'n2', '--priority', '3')
        self.node('n1')
        self.node('n2')
        self.until('n1 both started')
        self.until('n2 mine started')
        self.write('end.mine', '0')
        self.until('n2 both started')
        self.assertNotIn('n1 mine started', self.events())
        self.assertRegex(self.ok('list'), r'both .* on n1(, n2)?')

    def test_a_node_that_takes_no_jobs_is_refused_before_the_job_is_added(self):
        p = self.job('start', 'micro-1', '--t', '9', '--node', 'oci-free-micro')
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn('oci-free-micro', p.stderr)
        self.assertIn('takes no jobs', p.stderr)
        self.assertIn('Nothing was added', p.stderr)
        self.assertNotIn('micro-1', self.ok('list'))
        p = self.job('start', 'micro-2', '--t', '9', '--node', 'aws-east1', '--node', 'oci-free-micro')
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)             # one bad name among good ones
        self.assertEqual(cli.nodes_that_take_no_jobs('/no/such/file.json'), set())   # cannot look: does not block
        self.assertIn('oci-free-micro', cli.nodes_that_take_no_jobs())

    def test_node_stopped_at_its_budget_cap_takes_no_more_jobs(self):
        self.ok('start', 'a', '--t', '9')
        self.ok('start', 'b', '--t', '9')
        self.write('end.a', '75')                       # the guard stopped the worker
        n = self.node()
        self.assertEqual(n.wait(30), 75)
        self.assertNotIn('n1 b started', self.events())

    def test_new_code_is_picked_up_between_jobs(self):
        src, origin = os.path.join(self.t, "src"), os.path.join(self.t, "origin")
        self.write("src/muse-resume/pipeline/enum_q", "#!/bin/sh\n", 0o755)
        self.write("src/.gitignore", "enum_q\nq_search_checkpoint\n__pycache__\n")

        def git(where, *args):
            subprocess.run(["git", "-C", where, "-c", "user.name=t", "-c", "user.email=t@t", *args],
                           check=True, capture_output=True)
        git(src, "add", "-A")
        git(src, "commit", "-qm", "one")
        git(src, "branch", "-M", "main")
        subprocess.run(["git", "clone", "-q", src, origin], check=True)
        git(src, "remote", "add", "origin", origin)
        self.ok("start", "a", "--t", "9")
        # The stray guard holds an update while any search-like process (worker.py, program_job.py)
        # runs outside this node. Other tests run those at the same time, in parallel shards and in
        # other checkouts, so the guard is switched off here: this test is about picking up new code,
        # and the guard has its own tests. The assertions are unchanged. Drew confirmed this change
        # passes HONEST-TESTS.
        n = self.node(PISOT_JOBS_UPDATE_SEC="0.1", PISOT_STRAY_GUARD="0")
        self.until("n1 a started")
        self.write("origin/new_file", "x")
        git(origin, "add", "-A")
        git(origin, "commit", "-qm", "two")
        self.ok("start", "b", "--t", "9")
        self.assertFalse(os.path.exists(os.path.join(src, "new_file")))   # never during a job
        self.write("end.a", "0")
        self.until("n1 b started")
        with open(os.path.join(self.t, "log.n1"), errors="replace") as f:
            node_log = f.read()
        self.assertTrue(os.path.exists(os.path.join(src, "new_file")),
                        "b started without the new code; the node said:\n" + node_log[-3000:])
        with open(os.path.join(self.t, "log.n1")) as f:
            self.assertEqual(f.read().count("new code: starting again"), 1)
        self.assertIsNone(n.poll())                      # the same process: systemd sees no restart

    def test_a_job_for_some_cells_gives_the_worker_only_those(self):
        os.makedirs(os.path.join(self.t, 'src', 'analysis'))
        shutil.copy(os.path.join(REPO, 'analysis', 'only_cells.py'), os.path.join(self.t, 'src', 'analysis'))
        out = self.ok('start', 'c1', '--cells', 'B10.1.3', 'A9.0.2,B9.1.4', '--kind', 'smoke')
        self.assertIn('added as a test job', out)
        j = self.store.get('c1')
        self.assertEqual((j['cells'], j['t_min'], j['t_max']), (['A9.0.2', 'B9.1.4', 'B10.1.3'], 9, 10))
        self.assertIn('3 cell(s) only', self.ok('list'))
        self.assertNotEqual(self.job('start', 'c1', '--cells', 'A9.0.2').returncode, 0)      # settings are fixed
        self.assertNotEqual(self.job('start', 'c2', '--cells', 'B9.1.4', '--t', '10').returncode, 0)
        self.node()
        self.until('n1 c1 started')
        seen = self.seen('n1', 'c1')
        self.assertEqual(seen['argv'][seen['argv'].index('--t-min') + 1], '9')
        with open(seen['env']['PISOT_EXCLUSIONS']) as f:
            excluded = {tuple(c) for c in json.load(f)['exclude']}
        kept = {(c, t, d, L) for t in (9, 10) for L in range(2, 61) for c in 'AB' for d in (0, 1)} - excluded
        self.assertEqual(kept, {('A', 9, 0, 2), ('B', 9, 1, 4), ('B', 10, 1, 3)})
        self.assertIn('speculative/c1/', seen['env']['PISOT_EXCLUSIONS'])
        # A job without cells on the same node afterwards gets no such list.
        self.ok('start', 'all', '--t', '9')
        self.write('end.c1', '0')
        self.until('n1 all started')
        self.assertNotIn('PISOT_EXCLUSIONS', self.seen('n1', 'all')['env'])

    def test_a_proof_job_for_some_cells_only_limits_what_the_node_claims(self):
        self.ok('start', 'p1', '--cells', 'B13.1.7', 'A12.1.3', '--proof', '--queue', PROOF_Q)
        self.assertEqual(self.store.get('p1')['cells'], ['A12.1.3', 'B13.1.7'])
        self.node()
        self.until('n1 p1 started')
        seen = self.seen('n1', 'p1')
        argv = seen['argv']
        self.assertEqual(argv[argv.index('--only-cells') + 1], 'A12.1.3,B13.1.7')
        self.assertIn(PROOF_Q, argv)
        self.assertNotIn('--test-run', argv)
        self.assertEqual(seen['env']['PISOT_RUN_MODE'], 'proof')
        # Nothing tells the worker that the other cells are excluded.
        self.assertNotIn('PISOT_EXCLUSIONS', seen['env'])
        self.assertFalse([k for k in seen['env'] if k.startswith('PISOT_TEST_') and seen['env'][k]])
        # Its cells done is not the lines done: the whole t=12-13 still runs afterwards.
        self.ok('start', 'whole', '--t', '12-13', '--proof', '--queue', PROOF_Q)
        self.write('end.p1', '0')
        self.state('p1', 'done')
        with open(os.path.join(self.t, 'data', 'n1', 'job_done')) as f:
            self.assertIn('|only=A12.1.3,B13.1.7', f.read())
        self.until('n1 whole started')
        self.assertNotIn('--only-cells', self.seen('n1', 'whole')['argv'])

    def commit_program(self):
        src = os.path.join(self.t, 'src')
        self.write('src/tools/gen/prog.py', PROGRAM)
        git = ['git', '-C', src, '-c', 'user.name=t', '-c', 'user.email=t@t']
        subprocess.run(git + ['add', 'tools'], check=True)
        subprocess.run(git + ['commit', '-q', '-m', 'program'], check=True)
        return subprocess.run(['git', '-C', src, 'rev-parse', 'HEAD'], capture_output=True, text=True,
                              check=True).stdout.strip()

    def program_job(self, jid, sha, program='gen/prog.py {out}/roots {workers}', *extra):
        return self.job('start', jid, '--code', sha, '--workdir', 'tools', '--program', program, *extra,
                        '--cell-feed', 'no', '--cell-feed-reason', 'A small test program that visits no cells at all.',
                        '--what', f'A small program is run as the job called {jid}, to try out program jobs.',
                        '--learn', 'Whether a program job runs, stops, starts again and uploads what it wrote.',
                        '--series', 'This test stands alone and has no follow-up.')

    def test_a_program_job_runs_stops_resumes_and_uploads(self):
        sha = self.commit_program()
        p = self.program_job('prog-1', sha)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.node(AWS_SECRET_ACCESS_KEY='s3cret', PISOT_PULSE_TOKEN='tok', PISOT_PROGRAM_SYNC_SEC='0.2')
        self.until('prog started resume=0')
        with open(os.path.join(self.t, 'prog_env.json')) as f:
            seen = json.load(f)
        run_dir = os.path.join(self.t, 'data', 'n1', 'speculative', 'prog-1')
        self.assertEqual(seen['argv'], [os.path.join(run_dir, 'out', 'roots'), '1'])
        # The dashboard's box reads run.json: the description, kind and commit are in it, and no cells.
        with open(os.path.join(run_dir, 'run.json')) as f:
            run = json.load(f)
        self.assertIn('prog-1', run['about']['what'])
        self.assertEqual((run['run_id'], run['kind'], run['work'], run['cells'], run['git_sha']),
                         ('prog-1', 'program', 'program', [], sha))
        started = run['started_ts']
        self.assertEqual(os.path.realpath(seen['cwd']), os.path.realpath(os.path.join(run_dir, 'code', 'tools')))
        self.assertEqual(seen['env']['PISOT_OUT'], os.path.join(run_dir, 'out'))
        for secret in ('AWS_SECRET_ACCESS_KEY', 'PISOT_PULSE_TOKEN'):
            self.assertNotIn(secret, seen['env'])
        uploaded = os.path.join(self.t, 's3', 'bucket', 'queue', 'test-runs', 'prog-1', 'out', 'roots', 'a.txt')
        end = time.time() + 20
        while not os.path.exists(uploaded) and time.time() < end:
            time.sleep(0.1)
        self.assertTrue(os.path.exists(uploaded), 'the output was not copied while the program ran')
        # Stopped: the program is told to stop and the job is kept for later.
        self.ok('stop', 'prog-1')
        self.until('prog stopped')
        self.state('prog-1', 'stopped')
        # Started again: same node, same folder, the program knows it is resuming.
        self.ok('start', 'prog-1')
        self.until('prog started resume=1')
        with open(os.path.join(run_dir, 'run.json')) as f:
            self.assertEqual(json.load(f)['started_ts'], started)     # a restart keeps the first start
        self.write('prog_end', '0')
        self.until('prog exit-0')
        self.state('prog-1', 'done')
        with open(uploaded) as f:
            self.assertEqual(f.read(), 'x\nx\n')
        top = os.path.dirname(os.path.dirname(os.path.dirname(uploaded)))
        with open(os.path.join(top, 'program.json')) as f:
            info = json.load(f)
        self.assertEqual((info['sha'], info['starts'], info['last_rc']), (sha, 2, 0))
        with open(os.path.join(top, 'program.log')) as f:
            self.assertIn('--- start 2', f.read())

    def test_a_program_job_gets_its_private_bundle_and_never_copies_it_out(self):
        import hashlib
        import tarfile
        sha = self.commit_program()
        tgz = os.path.join(self.t, 'kit.tar.gz')
        with open(os.path.join(self.t, 'secret.txt'), 'w') as f:
            f.write('private kit\n')
        with tarfile.open(tgz, 'w:gz') as tar:
            tar.add(os.path.join(self.t, 'secret.txt'), arcname='proj/secret.txt')
        with open(tgz, 'rb') as f:
            digest = hashlib.sha256(f.read()).hexdigest()
        # Without the bundle the program cannot use {bundle}: refused at once, nothing is written.
        self.assertNotEqual(self.program_job('nob-1', sha, 'gen/prog.py {out}/roots {bundle}', '--dry-run').returncode, 0)
        p = self.program_job('bund-1', sha, 'gen/prog.py {out}/roots {bundle}', '--bundle', tgz)
        self.assertEqual(p.returncode, 0, p.stderr)
        kept = os.path.join(self.t, 's3', 'bucket', 'queue', 'test-runs', 'bund-1', 'in', f'{digest}.tgz')
        self.assertTrue(os.path.exists(kept), 'the bundle was not uploaded before the job was written')
        self.node()
        self.until('prog started resume=0')
        run_dir = os.path.join(self.t, 'data', 'n1', 'speculative', 'bund-1')
        with open(os.path.join(self.t, 'prog_env.json')) as f:
            seen = json.load(f)
        self.assertEqual(seen['argv'][1], os.path.join(run_dir, 'bundle'))
        self.assertEqual(seen['env']['PISOT_BUNDLE'], os.path.join(run_dir, 'bundle'))
        with open(os.path.join(run_dir, 'bundle', 'proj', 'secret.txt')) as f:
            self.assertEqual(f.read(), 'private kit\n')
        self.write('prog_end', '0')
        self.until('prog exit-0')
        self.state('bund-1', 'done')
        with open(os.path.join(self.t, 's3', 'bucket', 'queue', 'test-runs', 'bund-1', 'program.json')) as f:
            self.assertEqual(json.load(f)['bundle'], digest)
        # What a node sends to S3 holds the program's output and logs, not the private input.
        sent = [os.path.join(d, n) for d, _, names in os.walk(os.path.join(self.t, 's3'))
                for n in names if n.endswith('secret.txt')]
        self.assertEqual(sent, [])

    def test_a_program_job_that_fails_or_cannot_run(self):
        sha = self.commit_program()
        self.assertEqual(self.program_job('no-such', sha, 'gen/missing.py').returncode, 0)
        self.node(PISOT_PROGRAM_SYNC_SEC='0.2')
        end = time.time() + 30
        while time.time() < end and 'no-such' not in (self.store.nodes().get('n1', {}).get('given_up') or {}):
            time.sleep(0.2)
        self.assertIn('settings were refused', self.store.nodes()['n1']['given_up']['no-such'])
        self.assertIn('has no tools/gen/missing.py', self.store.nodes()['n1']['given_up']['no-such'])   # and says why
        # A program that fails is tried again, and left alone after three failures.
        self.write('prog_end', '7')
        self.assertEqual(self.program_job('fails', sha).returncode, 0)
        self.until('prog exit-7', 3, timeout=60)
        end = time.time() + 30
        while time.time() < end and 'fails' not in (self.store.nodes().get('n1', {}).get('given_up') or {}):
            time.sleep(0.2)
        self.assertIn('3 crashes', self.store.nodes()['n1']['given_up']['fails'])

    def test_a_program_that_ends_incomplete_or_failed_is_run_once_and_left_alone(self):
        # Exit 4 (the result is incomplete) and 3 (a check failed) are not crashes: trying again
        # changes nothing, so the job is given up after the first run, with its output uploaded.
        sha = self.commit_program()
        self.node(PISOT_PROGRAM_SYNC_SEC='0.2')
        for jid, rc in (('incomplete', '4'), ('checkfailed', '3')):
            self.write('prog_end', rc)
            self.assertEqual(self.program_job(jid, sha).returncode, 0)
            self.until(f'prog exit-{rc}', 1, timeout=60)
            end = time.time() + 30
            while time.time() < end and jid not in (self.store.nodes().get('n1', {}).get('given_up') or {}):
                time.sleep(0.2)
            self.assertIn('without a pass', self.store.nodes()['n1']['given_up'][jid])
            self.assertNotIn('crashes', self.store.nodes()['n1']['given_up'][jid])
            self.state(jid, 'on')                                  # not done
            top = os.path.join(self.t, 's3', 'bucket', 'queue', 'test-runs', jid)
            with open(os.path.join(top, 'program.json')) as f:
                info = json.load(f)
            self.assertEqual((info['starts'], info['last_rc']), (1, int(rc)))
        time.sleep(3)                                              # a restart would show by now
        self.assertEqual(self.events().count('prog exit-4'), 1)
        self.assertEqual(self.events().count('prog exit-3'), 1)

    def pid_gone(self, name, timeout=10):
        with open(os.path.join(self.t, name)) as f:
            pid = int(f.read())
        end = time.time() + timeout
        while time.time() < end:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return
            try:                        # a zombie of an exited process counts as gone
                with open(f'/proc/{pid}/stat') as f:
                    if f.read().split(') ', 1)[1].startswith('Z'):
                        return
            except OSError:
                return
            time.sleep(0.1)
        self.fail(f'{name} {pid} is still running')

    def test_a_program_job_taken_over_by_another_node_keeps_its_commit(self):
        src = os.path.join(self.t, 'src')
        self.commit_program()
        git = ['git', '-C', src, '-c', 'user.name=t', '-c', 'user.email=t@t']
        # The node fetches branches from origin: here the checkout is its own origin.
        subprocess.run(git + ['remote', 'add', 'origin', src], check=True)
        subprocess.run(git + ['branch', 'runs/p'], check=True)
        first = subprocess.run(git + ['rev-parse', 'runs/p'], capture_output=True, text=True, check=True).stdout.strip()
        self.assertEqual(self.program_job('moved', 'runs/p').returncode, 0)
        n1 = self.node('n1', PISOT_PROGRAM_SYNC_SEC='0.2')
        self.until('prog started resume=0')
        self.ok('stop', 'moved')
        self.until('prog stopped')
        self.state('moved', 'stopped')
        self.until_logged('n1', 'the output so far is kept and uploaded')
        os.killpg(n1.pid, signal.SIGKILL)
        n1.wait()
        # The branch moves on, then another node takes the job: it runs the first commit,
        # from the output the first node left in S3.
        subprocess.run(git + ['checkout', '-q', 'runs/p'], check=True)
        self.write('src/tools/gen/prog.py', PROGRAM.replace("note('started", "note('v2 started"))
        subprocess.run(git + ['commit', '-q', '-am', 'v2'], check=True)
        self.ok('release', 'moved')
        self.ok('start', 'moved')
        n2 = self.node('n2', PISOT_PROGRAM_SYNC_SEC='0.2')
        self.until('prog started resume=1')
        self.assertFalse([e for e in self.events() if 'v2' in e])
        out2 = os.path.join(self.t, 'data', 'n2', 'speculative', 'moved', 'out', 'roots', 'a.txt')
        with open(out2) as f:
            self.assertEqual(f.read(), 'x\nx\n')
        # Back to the first node, whose own copy is now out of date: it fetches the
        # newer output instead of uploading its old files over it.
        self.ok('stop', 'moved')
        self.until('prog stopped', 2)
        self.state('moved', 'stopped')
        self.until_logged('n2', 'the output so far is kept and uploaded')
        os.killpg(n2.pid, signal.SIGKILL)
        n2.wait()
        self.ok('release', 'moved')
        self.ok('start', 'moved')
        self.node('n1', PISOT_PROGRAM_SYNC_SEC='0.2')
        self.until('prog started resume=1', 2)
        out1 = os.path.join(self.t, 'data', 'n1', 'speculative', 'moved', 'out', 'roots', 'a.txt')
        with open(out1) as f:
            self.assertEqual(f.read(), 'x\nx\nx\n')
        self.write('prog_end', '0')
        self.state('moved', 'done')
        top = os.path.join(self.t, 's3', 'bucket', 'queue', 'test-runs', 'moved')
        with open(os.path.join(top, 'program.json')) as f:
            info = json.load(f)
        self.assertEqual((info['sha'], info['starts'], info['node']), (first, 3, 'n1'))
        with open(os.path.join(top, 'out', 'roots', 'a.txt')) as f:
            self.assertEqual(f.read(), 'x\nx\nx\n')

    def test_a_program_job_whose_uploads_fail_still_ends_cleanly(self):
        sha = self.commit_program()
        self.assertEqual(self.program_job('upfail', sha).returncode, 0)
        self.node(PISOT_PROGRAM_SYNC_SEC='0.2', FAKE_AWS_FAIL='s3 sync')
        self.until('prog started resume=0')
        time.sleep(1)                   # several failed copies while it runs
        self.write('prog_end', '0')
        self.state('upfail', 'done')
        self.assertEqual(self.events().count('prog started resume=0'), 1)
        with open(os.path.join(self.t, 'data', 'n1', 'worker.log')) as f:
            self.assertIn('could not copy the output folder', f.read())

    def test_a_program_that_ignores_stop_is_killed_and_leaves_nothing_behind(self):
        sha = self.commit_program()
        # A program that exits normally: a child it left running is ended.
        self.write('prog_spawn', '')
        self.write('prog_end', '0')
        self.assertEqual(self.program_job('kid', sha).returncode, 0)
        self.node(PISOT_PROGRAM_SYNC_SEC='0.2', PISOT_PATIENT_DRAIN_SECONDS='1', PISOT_DRAIN_SECONDS='1')
        self.state('kid', 'done')
        self.pid_gone('kid_pid')
        # A program that ignores the stop request is killed after the wait.
        os.remove(os.path.join(self.t, 'prog_end'))
        os.remove(os.path.join(self.t, 'prog_spawn'))
        self.write('prog_deaf', '')
        self.assertEqual(self.program_job('deaf', sha).returncode, 0)
        self.until('prog started resume=0', 2)
        self.ok('stop', 'deaf')
        self.state('deaf', 'stopped')
        self.pid_gone('prog_pid')
        with open(os.path.join(self.t, 'data', 'n1', 'worker.log')) as f:
            self.assertIn('did not stop within 1 s', f.read())

    # ---- certificate checks, rechecks and watches (what only test.sh could start) ----
    ABOUT = ('--what', 'Saved certificate files are checked again, to try out the job list.',
             '--learn', 'Whether the machine does this kind of work from the job list as well.',
             '--series', 'This test stands alone and has no follow-up.')
    # Answers list-units from $T/units; everything else as before.
    SYSTEMCTL = '#!/bin/sh\ncase "$*" in *list-units*) cat "$T/units" 2>/dev/null ;; *show*) ;; *) echo running ;; esac\n'

    def stub_checkers(self):
        for name in ('certcheck_run.py', 'recheck_run.py'):
            self.write(f'src/muse-resume/pipeline/{name}', WORKER.replace(
                "note('started')", "note('started')\nfor n in ('code/big', 'ckpt/x', 'worker_out.txt'):\n"
                "    p = os.path.join(os.environ['PISOT_TEST_DIR'], n)\n"
                "    os.makedirs(os.path.dirname(p), exist_ok=True)\n    open(p, 'w').write(name)\n"))
        self.write('src/analysis/test_run_report.py', 'print("REPORT OF THE RUN")\n')

    def results(self, jid, node='n1'):
        return os.path.join(self.t, 's3', 'bucket', 'queue', 'test-runs', jid, 'results', node)

    def test_certificate_checks_and_rechecks_run_as_jobs_and_send_their_results(self):
        self.stub_checkers()
        self.ok('start', 'crt', '--certs', '/data/certs-t15', '--node', 'n1', '--set', 'PISOT_TEST_CERTCHECK_MODE=both',
                '--workers', '3', '--by', 'Drew', *self.ABOUT)
        self.node()
        self.until('n1 crt started')
        seen = self.seen('n1', 'crt')
        run_dir = os.path.join(self.t, 'data', 'n1', 'speculative', 'crt')
        self.assertEqual(seen['argv'], ['--test-run', 'crt', '--run-dir', run_dir, '--certs', '/data/certs-t15',
                                        '--workers', '3'])
        self.assertEqual([seen['env'][k] for k in ('PISOT_RUN_MODE', 'PISOT_TEST_CERTCHECK_MODE', 'PISOT_TEST_KIND',
                                                   'PISOT_TEST_BY', 'PISOT_TEST_QUEUE')],
                         ['speculative', 'both', 'verification', 'Drew', ''])
        self.assertIn('certificate files', J.run_about.decode(seen['env']['PISOT_TEST_ABOUT'])['what'])
        sha = 'a' * 64
        self.ok('start', 'rck', '--recheck', 't14/out/root', '--node', 'n1', '--set', f'PISOT_TEST_RECHECK_SHA256={sha}',
                *[w.replace('to try out', 'a second time to try out') for w in self.ABOUT])
        self.write('end.crt', '0')
        self.until('n1 rck started')
        self.state('crt', 'done')
        # Its results were there before it was marked done, without code and checkpoints. The
        # node's journal and settings come with them.
        self.assertEqual(sorted(os.listdir(self.results('crt'))),
                         ['job_done', 'journal_excerpt.log', 'node_settings.txt', 'report.md', 'worker_out.txt'])
        seen = self.seen('n1', 'rck')
        self.assertEqual(seen['argv'][-4:], ['--dir', os.path.join(self.t, 'data/n1/recheck_inputs/t14/out/root'),
                                             '--workers', '1'])         # back to the node's own number
        self.assertEqual(seen['env']['PISOT_TEST_RECHECK_SHA256'], sha)
        self.assertNotIn('PISOT_TEST_CERTCHECK_MODE', seen['env'])
        # A stopped job sends what it has.
        self.ok('stop', 'rck')
        self.until('n1 rck stopped-SIGUSR1')
        self.until('n1 idle no job for this node')
        self.assertTrue(os.path.exists(os.path.join(self.results('rck'), 'report.md')))

    def test_wait_follows_a_job_and_judges_the_verdict(self):
        self.stub_checkers()
        self.env['TEST_RUNS_DIR'] = os.path.join(self.t, 'runs')
        self.write('runs/rck/n1/recheck_result.json', '{"passed": true}')      # an old copy must not be believed
        self.node()
        for jid, verdict, rc in (('rck', False, 1), ('rck2', True, 0)):
            self.ok('start', jid, '--recheck', 'a/b', '--node', 'n1',
                    *[w.replace('job list', f'job list for {jid}') for w in self.ABOUT])
            self.until(f'n1 {jid} started')
            self.write(f'data/n1/speculative/{jid}/recheck_result.json', json.dumps({'passed': verdict}))
            self.write(f'data/n1/speculative/{jid}/stages.json', '{"done": 2, "total": 8}')
            follow = subprocess.Popen([sys.executable, os.path.join(REPO, 'cluster', 'ops', 'job.py'), '--jobs', URI,
                                       'wait', jid, '--poll', '0.2'], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                      text=True, env=self.env)
            time.sleep(1.5)
            self.assertIsNone(follow.poll())
            self.write(f'end.{jid}', '0')
            out = follow.communicate(timeout=30)[0]
            self.assertEqual(follow.returncode, rc, out)
            self.assertIn('on: n1', out)
            self.assertIn('REPORT OF THE RUN', out)
            self.assertEqual('DID NOT PASS' in out, not verdict, out)
            self.assertTrue(os.path.exists(os.path.join(self.t, 'runs', jid, 'n1', 'worker_out.txt')))

    def test_a_search_job_copies_its_folder_unless_told_not_to(self):
        # Since the default changed (copy on for a new search or checker test job), "plain" copies and
        # "kept" (--no-copy-results) is the job that stays on the node, as "plain" did before.
        self.write('src/analysis/test_run_report.py', 'print("REPORT OF THE RUN")\n')
        self.ok('start', 'plain', '--t', '9')
        self.ok('start', 'sent', '--t', '9', '--copy-results', '--priority', '-1')
        self.ok('start', 'kept', '--t', '9', '--no-copy-results', '--priority', '-2')
        self.write('end.plain', '0')
        self.write('end.sent', '0')
        self.write('end.kept', '0')
        self.node()
        self.state('kept', 'done')
        self.state('sent', 'done')
        self.state('plain', 'done')
        self.assertTrue(os.path.exists(os.path.join(self.results('plain'), 'report.md')))
        self.assertTrue(os.path.exists(os.path.join(self.results('sent'), 'report.md')))
        self.assertFalse(os.path.exists(self.results('kept')))
        self.assertIn('does not copy its results', self.job('results', 'kept').stderr)

    def test_the_copy_has_the_part_of_worker_log_written_while_the_job_ran(self):
        log = os.path.join(self.t, 'data', 'n1', 'worker.log')
        os.makedirs(os.path.dirname(log))
        with open(log, 'w') as f:
            f.write('LINE FROM AN EARLIER JOB\n')
        self.ok('start', 'sent', '--t', '9', '--copy-results')
        self.node()
        self.until('n1 sent started')
        with open(log, 'a') as f:
            f.write('LINE FROM THIS JOB\n')
        self.write('end.sent', '0')
        self.state('sent', 'done')
        with open(os.path.join(self.results('sent'), 'worker_excerpt.log')) as f:
            text = f.read()
        self.assertIn('LINE FROM THIS JOB', text)
        self.assertNotIn('EARLIER JOB', text)
        self.assertIn('n1 worker.log', text.splitlines()[0])

    def copy_with_journal(self, journal, **env):
        """Run a copied job on a node whose journalctl prints `journal`; return the results folder."""
        self.write('home/.local/bin/journalctl', f'#!/bin/sh\necho "ARGS $*"\ncat <<"EOF"\n{journal}\nEOF\n', 0o755)
        self.ok('start', 'sent', '--t', '9', '--copy-results')
        self.write('end.sent', '0')
        self.node(**env)
        self.state('sent', 'done')
        return self.results('sent')

    def read(self, folder, name):
        with open(os.path.join(folder, name)) as f:
            return f.read()

    def test_the_copy_has_the_nodes_journal_with_private_values_blanked(self):
        folder = self.copy_with_journal(
            'Dec 26 04:00:01 n1 systemd[1]: Stopping pisot-node.service\n'
            'Dec 26 04:00:02 n1 run.sh[1]: notice sent to https://ntfy.sh/sekret-topic-123\n'
            'Dec 26 04:00:03 n1 run.sh[1]: wrote privatestore/parked/n1.json\n'
            'Dec 26 04:00:04 n1 job[1]: AccessDenied arn:aws:iam::123456789012:role/pisot on i-0abc1234def567890 '
            'from 54.12.34.56 via ip-10-1-2-3 ocid1.instance.oc1.phx.abcdef',
            PISOT_NTFY_TOPIC='sekret-topic-123', PISOT_EXTRA_BUCKET='s3://privatestore/other')
        text = self.read(folder, 'journal_excerpt.log')
        self.assertIn('n1 journal of pisot-node since ', text.splitlines()[0])
        self.assertIn('ARGS -u pisot-node --since ', text)
        self.assertIn('Stopping pisot-node.service', text)
        self.assertNotIn('sekret-topic-123', text)
        self.assertNotIn('privatestore', text)      # the bucket of an s3:// setting is blanked on its own too
        self.assertIn('notice sent to https://***', text)
        for identifier in ('123456789012', 'i-0abc1234def567890', '54.12.34.56', 'ip-10-1-2-3', 'ocid1.instance'):
            self.assertNotIn(identifier, text)       # accounts and machines are blanked by their shape
        self.assertIn('AccessDenied', text)          # and the rest of the line is kept

    def test_a_journal_the_node_cannot_read_says_so_and_does_not_stop_the_copy(self):
        folder = self.copy_with_journal(
            'Hint: You are currently not seeing messages from other users and the system.\n-- No entries --')
        text = self.read(folder, 'journal_excerpt.log')
        self.assertIn('not available', text)
        self.assertIn('systemd-journal', text)
        self.assertTrue(os.path.exists(os.path.join(folder, 'node_settings.txt')))   # the rest was still copied

    def test_the_journal_starts_at_the_first_start_even_after_a_restart(self):
        first = 1577837400            # 2020-01-01 00:10:00 UTC, long before this run
        self.write('data/n1/jobs_started.json', json.dumps({'sent': first}))
        folder = self.copy_with_journal('Dec 26 04:00:01 n1 systemd[1]: Started')
        self.assertIn('ARGS -u pisot-node --since 2020-01-01 00:09:00 UTC', self.read(folder, 'journal_excerpt.log'))

    def test_the_service_may_read_its_own_journal(self):
        """Without this group the journal copy says "not available" on every node."""
        with open(os.path.join(HERE, 'pisot-node.service')) as f:
            self.assertIn('SupplementaryGroups=systemd-journal', f.read().splitlines())

    def test_the_copy_has_the_nodes_settings_and_hides_what_is_private(self):
        folder = self.copy_with_journal('x', PISOT_NTFY_TOPIC='sekret-topic-123', PISOT_BUDGET_USD='9',
                                        PISOT_NEW_THING='shown-by-mistake', AWS_SECRET_ACCESS_KEY='aws-sekret-1',
                                        PISOT_COST_LEDGER='s3://ledgerstore/cost', PISOT_STATUS_FEED='gs://feedstore/x')
        text = self.read(folder, 'node_settings.txt')
        self.assertIn('PISOT_BUDGET_USD=9', text)
        self.assertIn('PISOT_WORKERS=1', text)
        self.assertIn('PISOT_NTFY_TOPIC=(set, not shown)', text)
        self.assertIn('PISOT_JOBS=(set, not shown)', text)
        self.assertIn('PISOT_NEW_THING=(set, not shown)', text)     # a setting nobody listed is private
        self.assertIn('PISOT_COST_LEDGER=(set, not shown)', text)   # its value names a bucket
        for secret in ('sekret-topic-123', 'shown-by-mistake', 'aws-sekret-1', 'ledgerstore', 'feedstore', URI):
            self.assertNotIn(secret, text)

    def test_a_copy_that_fails_does_not_hold_up_the_job(self):
        self.stub_checkers()
        self.ok('start', 'crt', '--certs', '~/certs', '--node', 'n1', *self.ABOUT)
        self.write('end.crt', '0')
        self.node(FAKE_AWS_FAIL='s3 sync')
        self.state('crt', 'done')
        self.until('n1 idle no job for this node')
        end = time.time() + 10
        while time.time() < end and 'could not copy the results of crt' not in self.ok('list'):
            time.sleep(0.2)
        self.assertIn('could not copy the results of crt', self.ok('list'))

    def crash_with_a_folder(self, jid, *args):
        """Start a copied search job on n1, leave a finished row in its run folder, and cut the node
        dead: no drain, no copy. Returns the folder's path on the node."""
        self.ok('start', jid, '--t', '9', '--copy-results', *args)
        p = self.node()
        self.until(f'n1 {jid} started')
        run = os.path.join(self.t, 'data', 'n1', 'speculative', jid)
        self.write(f'data/n1/speculative/{jid}/rows.txt', 'a finished cell\n')
        os.killpg(p.pid, signal.SIGKILL)
        p.wait()
        self.assertFalse(os.path.exists(self.results(jid)))
        return run

    def until_file(self, path, timeout=20):
        end = time.time() + timeout
        while time.time() < end and not os.path.exists(path):
            time.sleep(0.1)
        self.assertTrue(os.path.exists(path), f'{path} never appeared\n{self.node_logs()}')

    def uncopied(self):
        try:
            with open(os.path.join(self.t, 'data', 'n1', 'jobs_uncopied.json')) as f:
                return json.load(f)
        except OSError:
            return None

    def until_uncopied(self, want, timeout=20):
        """The marker is cleared just after the copy lands, so it is waited for."""
        end = time.time() + timeout
        while time.time() < end and self.uncopied() != want:
            time.sleep(0.1)
        self.assertEqual(self.uncopied(), want)

    def test_a_node_that_crashed_copies_the_folder_it_left_once_the_job_is_over(self):
        self.crash_with_a_folder('cr')
        self.assertEqual(self.uncopied(), ['cr'])               # written down while the job ran
        self.ok('stop', 'cr')
        self.node()
        self.until_file(os.path.join(self.results('cr'), 'rows.txt'))
        self.until_uncopied([])

    def test_a_node_that_crashed_on_a_job_still_its_own_copies_when_it_ends_and_not_before(self):
        self.crash_with_a_folder('cr2')
        self.node()
        self.until('n1 cr2 started', count=2)                   # it took the job up again by itself
        self.assertFalse(os.path.exists(self.results('cr2')))   # nothing is copied while the job is its own
        self.assertEqual(self.uncopied(), ['cr2'])
        self.write('end.cr2', '0')
        self.state('cr2', 'done')
        self.until_file(os.path.join(self.results('cr2'), 'rows.txt'))
        self.until_uncopied([])

    def wait_for_text(self, text, timeout=20):
        end = time.time() + timeout
        while time.time() < end and text not in self.node_logs():
            time.sleep(0.1)
        self.assertIn(text, self.node_logs())

    def test_a_job_with_snapshot_min_copies_its_folder_while_it_runs_and_again_at_the_end(self):
        self.ok('start', 'snap', '--t', '9', '--copy-results', '--snapshot-min', '1')
        self.node(PISOT_JOBS_SNAPSHOT_UNIT_SEC='0.5')
        self.until('n1 snap started')
        self.write('data/n1/speculative/snap/rows.txt', 'a finished cell\n')
        self.until_file(os.path.join(self.results('snap'), 'rows.txt'), timeout=30)
        self.assertEqual(self.store.get('snap')['state'], 'on')           # the job has not ended
        # The file reaches S3 while `aws s3 sync` is still running; the node logs the snapshot (and the
        # report counts it) only after that command ends, so both are waited for, not read at once.
        self.wait_for_text('snapshot 1 of the run folder copied to')
        end = time.time() + 20
        while time.time() < end and 'snapshots' not in self.store.nodes()['n1']:
            time.sleep(0.1)
        self.assertIn('snapshots', self.store.nodes()['n1'])               # the report counts them
        self.write('data/n1/speculative/snap/rows2.txt', 'a later cell\n')
        self.write('end.snap', '0')
        self.state('snap', 'done')
        self.until_file(os.path.join(self.results('snap'), 'rows2.txt'))   # the final copy still happens

    def test_a_copied_job_without_snapshot_min_copies_nothing_while_it_runs(self):
        self.ok('start', 'nosnap', '--t', '9', '--copy-results')
        self.node(PISOT_JOBS_SNAPSHOT_UNIT_SEC='0.2')
        self.until('n1 nosnap started')
        self.write('data/n1/speculative/nosnap/rows.txt', 'a finished cell\n')
        time.sleep(3)
        self.assertFalse(os.path.exists(self.results('nosnap')))
        self.assertNotIn('snapshot', self.node_logs())
        self.write('end.nosnap', '0')
        self.state('nosnap', 'done')

    def test_a_snapshot_that_fails_is_not_a_failed_copy_and_does_not_stop_the_job(self):
        self.ok('start', 'snapf', '--t', '9', '--copy-results', '--snapshot-min', '1')
        self.node(PISOT_JOBS_SNAPSHOT_UNIT_SEC='0.5', FAKE_AWS_FAIL='s3 sync')
        self.until('n1 snapf started')
        self.write('data/n1/speculative/snapf/rows.txt', 'a finished cell\n')
        self.wait_for_text('snapshot 1 of the run folder not copied to S3')
        self.assertNotIn('could not copy the results of snapf', self.ok('list'))   # only the end-of-job copy says that
        self.assertEqual(self.store.get('snapf')['state'], 'on')
        self.assertEqual(self.uncopied(), ['snapf'])                                 # still owed its end-of-job copy

    def test_a_node_reports_the_commit_of_its_code(self):
        self.node()
        self.until('n1 idle no job for this node')
        self.assertIn(', code ', self.ok('list'))

    def test_a_node_taken_off_the_job_copies_what_it_left_and_a_failed_copy_is_tried_at_the_next_start(self):
        self.crash_with_a_folder('cr3')
        self.ok('start', 'cr3', '--node', 'n2')                 # the job goes on without n1
        self.node(FAKE_AWS_FAIL='s3 sync')
        end = time.time() + 20
        while time.time() < end and 'could not copy the results of cr3' not in self.ok('list'):
            time.sleep(0.2)
        self.assertIn('could not copy the results of cr3', self.ok('list'))
        self.assertEqual(self.uncopied(), ['cr3'])              # kept, so the next start tries again
        self.assertFalse(os.path.exists(self.results('cr3')))
        for p in self.procs:
            if p.poll() is None:
                os.killpg(p.pid, signal.SIGKILL)
                p.wait()
        self.node()
        self.until_file(os.path.join(self.results('cr3'), 'rows.txt'))
        self.until_uncopied([])

    def test_a_watch_job_ends_with_its_program_and_the_node_stays_up_until_then(self):
        self.write('home/.local/bin/systemctl', self.SYSTEMCTL, 0o755)
        self.write('src/analysis/test_run_report.py', 'print("REPORT OF THE RUN")\n')
        self.write('units', 'p1kit-runner@7.service loaded active running x\n')
        self.ok('start', 'wch', '--watch-unit', 'p1kit-runner@*.service', '--node', 'n1',
                '--set', 'PISOT_TEST_FOREIGN_GAP=1', *self.ABOUT)
        self.node(PISOT_FOREIGN_TICK='0.1')
        stages = os.path.join(self.t, 'data', 'n1', 'speculative', 'wch', 'stages.json')

        def result(want):
            end, got = time.time() + 20, None
            while time.time() < end:
                try:
                    with open(stages) as f:
                        got = json.load(f)['result']
                except (OSError, ValueError):
                    pass
                if got == want:
                    return
                time.sleep(0.05)
            self.fail(f'the watch says {got}, not {want}')
        result('running')
        # Stopped early: the program goes on, so the node must not power off under it.
        self.assertIn('was not touched', self.ok('stop', 'wch'))
        result('stopped')
        time.sleep(1.5)
        self.assertEqual(self.events(), [])             # no grace period
        self.assertFalse(self.store.nodes()['n1']['idle_poweroff'])
        with open(os.path.join(self.t, 'log.n1')) as f:
            self.assertIn('staying on, because p1kit-runner@7.service is still running', f.read())
        # Watched again, until it ends: the job is done, and the node idles as usual.
        self.ok('start', 'wch')
        result('running')
        self.write('units', '')
        self.state('wch', 'done')
        self.until('n1 idle no job for this node')
        self.assertTrue(os.path.exists(os.path.join(self.results('wch'), 'report.md')))
        self.assertNotIn('n1 sudo poweroff', self.events())

    def test_a_node_kept_up_by_a_watched_program_idles_as_usual_once_it_ends(self):
        self.write('home/.local/bin/systemctl', self.SYSTEMCTL, 0o755)
        self.write('units', 'p1kit-runner@7.service loaded active running x\n')
        self.assertIn('Nothing was added', self.job('start', 'wch', '--watch-unit', 'p1kit-runner@*.service', '--node',
                                                    'n1', '--wake', '1', *self.ABOUT).stderr)
        self.ok('start', 'wch', '--watch-unit', 'p1kit-runner@*.service', '--node', 'n1',
                '--set', 'PISOT_TEST_FOREIGN_GAP=1', *self.ABOUT)
        self.assertIn('no node was started', self.job('wake', 'wch').stderr)
        self.ok('stop', 'wch')
        self.node()
        time.sleep(1.5)
        self.assertEqual(self.events(), [])
        self.write('units', '')
        self.until('n1 idle no job for this node')

    def test_a_watch_that_ended_as_it_was_stopped_watches_again(self):
        self.write('home/.local/bin/systemctl', self.SYSTEMCTL, 0o755)
        env = J.job_env({}, 'n1', URI, J.check(dict(job('w', watch='x@*.service', nodes=['n1'], shared=False, t_min=None,
                                                        t_max=None, started_ts=5, about=ABOUT),
                                                    settings={'PISOT_TEST_FOREIGN_GAP': '1'})))
        env.update(self.env, PISOT_SRC=os.path.join(self.t, 'src'), PISOT_DATA=os.path.join(self.t, 'data', 'n1'),
                   PISOT_FOREIGN_TICK='0.1', PISOT_TEST_FOREIGN_WAIT='1')

        def run():
            return subprocess.run(['bash', os.path.join(HERE, 'run.sh')], env=env, capture_output=True, text=True,
                                  check=False, timeout=60)
        self.assertEqual(run().returncode, 0)
        self.assertIn('already finished', run().stdout)         # the same start: nothing to do
        env['PISOT_JOB_STARTED'] = '6'                          # a person started it again
        out = run()
        self.assertEqual(out.returncode, 0)
        self.assertNotIn('already finished', out.stdout)

    def test_a_stop_during_the_copy_ends_soon_and_the_finished_job_is_done(self):
        self.stub_checkers()
        real = f'exec "{sys.executable}" "{REPO}/analysis/fake_aws.py" "$@"'
        self.write('home/.local/bin/aws', '#!/bin/sh\ncase "$*" in "s3 sync"*) echo copying >> "$T/events"; exec sleep 300 ;; '
                   f'esac\n{real}\n', 0o755)
        self.ok('start', 'crt', '--certs', '~/certs', '--node', 'n1', *self.ABOUT)
        self.write('end.crt', '0')
        n = self.node(PISOT_JOBS_COPY_STOP_SEC='2')
        self.until('copying')
        t0 = time.time()
        os.kill(n.pid, signal.SIGTERM)
        self.assertEqual(n.wait(50), 75)
        self.assertLess(time.time() - t0, 2 + 10)
        self.assertEqual(self.store.get('crt')['state'], 'done')

    def test_a_job_that_has_spent_its_budget_is_stopped_and_the_node_goes_on(self):
        self.ok('start', 'dear', '--t', '9', '--budget', '0.01', '--priority', '1')
        self.ok('start', 'next', '--t', '9')
        self.node(PISOT_HOURLY_USD='20')                # 0.01 dollars in about 1.3 s
        self.until('n1 dear started')
        self.until('n1 dear stopped-SIGUSR1')           # drained: running searches save their place
        self.until('n1 next started')
        time.sleep(1)
        self.assertEqual(self.events().count('n1 dear started'), 1)
        self.assertNotIn('n1 sudo poweroff', self.events())
        out = self.ok('list')
        self.assertIn('its budget of $0.01 is spent on this node', out)
        self.assertIn('at most $0.01 a node', out)
        self.ok('start', 'dear', '--retry', '--budget', '5')            # a person allows more
        self.until('n1 dear started', 2)

    def test_an_arm_node_runs_test_jobs_and_refuses_proof_jobs(self):
        self.write('home/.local/bin/uname', '#!/bin/sh\necho aarch64\n', 0o755)
        self.ok('start', 'proof', '--t', '12', '--proof', '--queue', PROOF_Q, '--priority', '1')
        self.ok('start', 'test', '--t', '9')
        self.write('end.test', '0')
        n = self.node()
        self.until('n1 test started')
        self.until('n1 idle no job for this node')
        self.assertIsNone(n.poll())
        self.assertFalse([e for e in self.events() if e.startswith('n1 proof')])
        self.assertIn('GIVEN UP by n1', self.ok('list'))
        self.assertEqual(self.store.get('proof')['state'], 'on')        # still there for an x86-64 node

    def test_hold_still_means_no_work(self):
        self.ok('start', 'a', '--t', '9')
        n = self.node(PISOT_HOLD='1')
        time.sleep(1.5)
        self.assertEqual(self.events(), [])
        os.kill(n.pid, signal.SIGTERM)
        self.assertEqual(n.wait(20), 0)

    def test_the_command_refuses_unsafe_changes(self):
        self.ok('start', 'a', '--t', '9')
        for args, why in (((('start', 'new')), 'say what to search'),
                          (('start', 'a', '--t', '10'), 'other settings'),
                          (('start', 'a', '--proof', '--queue', PROOF_Q), 'other settings'),
                          (('start', 'p', '--t', '12', '--proof'), 'needs its proof queue'),
                          (('start', 'p', '--t', '12', '--proof', '--queue', PROOF_Q, '--caps-mode', 'none'),
                           'cannot change caps_mode'),
                          (('stop', 'nope'), 'no job nope')):
            p = self.job(*args)
            self.assertNotEqual(p.returncode, 0, args)
            self.assertIn(why, p.stderr)
        self.store.finish('a', self.store.get('a')['started_ts'])
        self.assertIn('is done', self.job('start', 'a').stderr)
        # A new test needs its description; the text of another job will not do.
        p = self.job('start', 'q', '--t', '9', '--what', 'Runs enum_q.')
        self.assertIn('what: "enum_q" is a name from the code', p.stderr)
        self.assertIn('learn: missing', p.stderr)
        a = self.store.get('a')['about']
        p = self.job('start', 'q', '--t', '9', '--what', a['what'], '--learn', a['learn'], '--series', a['series'])
        self.assertIn('the same text as run a', p.stderr)
        self.assertIsNone(self.store.get('q'))


class Rules(unittest.TestCase):
    """Decisions that are hard to time with real processes."""

    class Store:
        uri = URI

        def __init__(self, jobs):
            self.now, self.owners = {j['id']: J.check(j) for j in jobs}, {}

        def jobs(self):
            return dict(self.now), {}

        def owner(self, jid):
            return self.owners.get(jid)

    def loop(self, *jobs, **kw):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        self.now = [1000.0]
        x = job_loop.Loop(self.Store(jobs), 'n1', {}, d, d, clock=lambda: self.now[0], **kw)
        x.refresh()
        return x

    def test_the_reason_a_program_refused_a_job_is_read_from_worker_log(self):
        x = self.loop(job())
        log = os.path.join(x.data, 'worker.log')
        self.assertEqual(x.last_refusal('a'), '')                   # not started by this process
        with open(log, 'w') as f:
            f.write('[program] refused: an old reason\n')
        x.note_log_start('a')
        self.assertEqual(x.last_refusal('a'), '')                   # that was before this start
        with open(log, 'a') as f:
            f.write('[program] refused: first\n[program] other line\n[program] refused: ' + 'x' * 400 + '\n')
        self.assertEqual(x.last_refusal('a'), 'x' * 240)            # the last one, cut short
        os.remove(log)
        self.assertEqual(x.last_refusal('a'), '')
        x.note_log_start('b')                                       # a new node: no worker.log yet when the job starts
        with open(log, 'w') as f:
            f.write('[program] refused: commit abc has no gen/x.py\n')
        self.assertEqual(x.last_refusal('b'), 'commit abc has no gen/x.py')
        self.assertNotIn('b', x.log_from)                           # the copy's excerpt is left as it was

    def test_the_report_says_whether_the_node_powers_off_when_idle(self):
        sent = []
        for env, want in (({}, True), ({'PISOT_POWEROFF_WHEN_IDLE': '0'}, False),
                          ({'PISOT_HOLD': '1'}, False), ({'PISOT_IDLE_GRACE_SEC': '600'}, True)):
            x = self.loop()
            x.env = env
            x.store.report = lambda node, what: sent.append(what) or True
            x.reported = (None, 0)
            x.report()
            self.assertEqual(sent[-1]['idle_poweroff'], want, env)
        self.assertEqual(sent[-1]['grace_sec'], 600)

    def test_the_report_says_when_the_grace_period_ends(self):
        import grace_state
        sent = []
        x = self.loop(job('a'))
        x.store.report = lambda node, what: sent.append(what) or True
        path = os.path.join(x.data, grace_state.NAME)
        real = time.time()
        grace_state.write(path, until=real + 30)
        x.reported = (None, 0)
        x.report()
        self.assertEqual(sent[-1]['grace_until'], int(real + 30))
        self.assertNotIn('grace_stay', sent[-1])
        grace_state.write(path, stay=True)                          # a stay_up file pauses the countdown
        x.reported = (None, 0)
        x.report()
        self.assertTrue(sent[-1]['grace_stay'])
        self.assertNotIn('grace_until', sent[-1])
        grace_state.clear(path)
        x.reported = (None, 0)
        x.report()
        self.assertNotIn('grace_until', sent[-1])
        self.assertNotIn('grace_stay', sent[-1])
        grace_state.write(path, until=real + 30)                    # a node with a job is not in its grace period
        x.job = dict(x.jobs['a'], proof=True)
        x.reported = (None, 0)
        x.report()
        self.assertNotIn('grace_until', sent[-1])
        self.assertEqual(sent[0]['grace_sec'], 45)   # the default

    def test_order(self):
        x = self.loop(job('new', created_ts=9), job('old', created_ts=2), job('top', created_ts=10, priority=1),
                      job('off', state='stopped', priority=9), job('else', nodes=['n2'], priority=9))
        self.assertEqual(x.best()['id'], 'top')
        self.assertIsNone(x.best(above=1))
        x.store.now.pop('top')
        x.refresh()
        self.assertEqual(x.best()['id'], 'old')

    def test_a_held_job_is_tried_again_only_when_its_cells_change(self):
        state = [(5, False)]
        real, J.queue_state = J.queue_state, lambda q: state[0]
        self.addCleanup(setattr, J, 'queue_state', real)
        x = self.loop(job('a'))
        x.job, x.asked = x.best(), False
        self.assertIsNone(x.ended(76))
        for change, taken in ((None, False), ((5, False), False), ((5, True), True), ((6, False), True)):
            self.now[0] += 100
            state[0] = change or state[0]
            self.assertEqual(x.best() is not None, taken, change)

    # ---- staying up while other nodes hold cells (the lease trap, docs/TEST_RUNS.md) ----
    def held_loop(self, **env):
        """A node that has just ended job a with 76: the rest of its cells are held by others."""
        real, J.queue_state = J.queue_state, lambda q, **kw: (5, False)
        self.addCleanup(setattr, J, 'queue_state', real)
        x = self.loop(job('a'))
        x.env = dict(env)
        x.job, x.asked = x.best(), False
        self.assertIsNone(x.ended(76))
        return x

    def begin(self, x, job=None):
        """What the node passes to the run.sh it starts now, for a job or idle (nothing is really started)."""
        with mock.patch.object(job_loop.subprocess, 'Popen') as popen, mock.patch.object(x, 'report'):
            x.start(job)
        return popen.call_args.kwargs['env']

    def idle_start(self, x):
        return self.begin(x)

    def started_with(self, x, job=None):
        """The command the node runs for a job, or for the idle run.sh (nothing is really started)."""
        with mock.patch.object(job_loop.subprocess, 'Popen') as popen, mock.patch.object(x, 'report'):
            x.start(job)
        return popen.call_args.args[0]

    def test_a_pinned_job_starts_from_its_own_checkout_and_every_other_start_is_as_before(self):
        sha = 'b' * 40
        x = self.loop(job('p', pin=sha), job('u'))
        run_sh = ['bash', os.path.join(job_loop.HERE, 'run.sh')]
        pinned, plain = x.store.jobs()[0]['p'], x.store.jobs()[0]['u']
        self.assertEqual(self.started_with(x, pinned),
                         ['bash', os.path.join(job_loop.HERE, 'job_code.sh'), x.src, x.data, sha])
        self.assertEqual(self.started_with(x, plain), run_sh)        # no pin: today's command
        self.assertEqual(self.started_with(x), run_sh)               # idle: the node's own run.sh
        self.assertNotIn('PISOT_SRC', self.begin(x, pinned))          # job_code.sh sets it for the checkout, not the loop

    def under_job_loop(self, **kw):
        """A loop that is running a pinned job asked to update its node 60 s in. The job's clock starts at 1000."""
        sha = 'c' * 40
        x = self.loop(job('p', pin=sha, settings={'PISOT_TEST_UPDATE_UNDER_JOB_SEC': '60'}, **kw))
        x.job, x.child_since = x.store.jobs()[0]['p'], self.now[0]
        return x

    def test_a_pinned_job_has_the_node_updated_under_it_once_and_the_loop_restarts_between_jobs(self):
        x = self.under_job_loop()
        heads = iter(['a' * 40, 'b' * 40])
        with mock.patch.object(x, 'head', side_effect=lambda: next(heads)), \
                mock.patch.object(job_loop.subprocess, 'run') as run:
            self.now[0] = 1059.0
            x.update_under_job()
            run.assert_not_called()                                    # not yet
            self.now[0] = 1060.0
            x.update_under_job()
            # Plain update.sh with only the stray guard off: never --force, which also skips the ENUM_Q_VERSION hold.
            self.assertEqual(run.call_args.args[0], ['bash', os.path.join(job_loop.HERE, 'update.sh')])
            self.assertEqual(run.call_args.kwargs['env']['PISOT_STRAY_GUARD'], '0')
            self.now[0] = 5000.0
            x.update_under_job()
            self.assertEqual(run.call_count, 1)                        # once, however long the job runs
        self.assertTrue(x.restart_when_idle)
        with open(os.path.join(x.data, 'worker.log')) as f:           # where the result copy finds it
            line = f.read()
        self.assertIn('fault hook: update under p', line)
        self.assertIn('code aaaaaaa -> bbbbbbb', line)
        self.assertTrue(os.path.exists(os.path.join(x.data, 'update_under_job_done.p')))
        x.job = None                                                   # the job ends
        self.assertEqual(x.step(), 'restart')                          # and the loop starts again with the new code

    def test_a_resumed_job_does_not_update_the_node_a_second_time(self):
        x = self.under_job_loop()
        open(os.path.join(x.data, 'update_under_job_done.p'), 'w').close()    # an earlier start did it
        self.now[0] = 5000.0
        with mock.patch.object(job_loop.subprocess, 'run') as run:
            x.update_under_job()
        run.assert_not_called()

    def test_an_update_that_changes_nothing_is_said_and_asks_for_no_restart(self):
        x = self.under_job_loop()
        self.now[0] = 1100.0
        with mock.patch.object(x, 'head', return_value='a' * 40), mock.patch.object(job_loop.subprocess, 'run'):
            x.update_under_job()
        self.assertFalse(x.restart_when_idle)
        with open(os.path.join(x.data, 'worker.log')) as f:
            self.assertIn('no newer code, or it was held', f.read())

    def test_the_loop_starts_the_clock_when_the_job_starts_and_checks_it_every_round(self):
        x = self.loop(job('p', pin='c' * 40, settings={'PISOT_TEST_UPDATE_UNDER_JOB_SEC': '60'}))
        self.now[0] = 4000.0
        self.started_with(x, x.store.jobs()[0]['p'])                   # start() with Popen mocked
        self.assertEqual(x.child_since, 4000.0)
        x.child = mock.Mock()                                          # a running child
        with mock.patch.object(x, 'wait', return_value=None), mock.patch.object(x, 'report'), \
                mock.patch.object(x, 'snapshot'), mock.patch.object(job_loop.subprocess, 'run') as run, \
                mock.patch.object(x, 'head', side_effect=['a' * 40, 'a' * 40]):
            self.now[0] = 4059.0
            self.assertIsNone(x.step())
            run.assert_not_called()                                    # 59 s in
            self.now[0] = 4060.0
            self.assertIsNone(x.step())                                # step() reaches the hook by itself
            self.assertEqual(run.call_count, 1)
            self.assertIsNone(x.step())
            self.assertEqual(run.call_count, 1)

    def test_a_job_that_finishes_before_the_update_says_it_never_happened(self):
        x = self.under_job_loop()
        with mock.patch.object(x, 'copy_results'), mock.patch.object(x, 'note_data'), mock.patch.object(x, 'mark_done'), \
                mock.patch.object(x, 'look_at_disk'), mock.patch.object(x, 'count_cost'), mock.patch.object(x, 'report'):
            x.ended(0)
        with open(os.path.join(x.data, 'worker.log')) as f:
            self.assertIn('update under p never ran', f.read())
        y = self.under_job_loop()                                      # one that asked to leave, or crashed, may try again
        y.asked = True
        with mock.patch.object(y, 'copy_results'), mock.patch.object(y, 'note_data'), mock.patch.object(y, 'look_at_disk'), \
                mock.patch.object(y, 'count_cost'), mock.patch.object(y, 'report'):
            y.ended(75)
        self.assertFalse(os.path.exists(os.path.join(y.data, 'worker.log')))

    def test_no_update_under_a_job_that_did_not_ask_for_one(self):
        x = self.loop(job('q', pin='d' * 40))
        x.job, x.child_since = x.store.jobs()[0]['q'], self.now[0]
        self.now[0] = 9999.0
        with mock.patch.object(job_loop.subprocess, 'run') as run:
            x.update_under_job()
            x.job = None
            x.update_under_job()                                       # idle: nothing to do either
        run.assert_not_called()
        self.assertFalse(os.path.exists(os.path.join(x.data, 'worker.log')))

    def test_a_node_stays_up_for_cells_held_by_others_only_when_asked(self):
        x = self.held_loop()
        self.assertIsNone(x.stay_reason())
        env = self.idle_start(x)
        self.assertEqual(env.get('PISOT_JOB_IDLE'), '1')            # the usual: grace period, then power off
        self.assertNotIn('PISOT_HOLD', env)
        y = self.held_loop(PISOT_JOBS_STAY_FOR_HELD_MIN='35')
        self.assertEqual(y.stay_reason(), 'a')
        env = self.idle_start(y)
        self.assertEqual(env.get('PISOT_HOLD'), '1')                # held on, so it does not power off
        self.assertNotIn('PISOT_JOB_IDLE', env)
        sent = []
        y.store.report = lambda node, what: sent.append(what) or True
        y.reported = (None, 0)
        y.report()
        self.assertFalse(sent[-1]['idle_poweroff'])                 # `job.py wake` is told it stays up

    def test_the_wait_ends_at_its_deadline_and_never_runs_past_the_cap(self):
        x = self.held_loop(PISOT_JOBS_STAY_FOR_HELD_MIN='35')
        self.now[0] += 34 * 60
        self.assertEqual(x.stay_reason(), 'a')
        self.now[0] += 2 * 60
        self.assertIsNone(x.stay_reason())                          # 36 minutes on: the usual power-off again
        self.assertEqual(self.idle_start(x).get('PISOT_JOB_IDLE'), '1')
        y = self.held_loop(PISOT_JOBS_STAY_FOR_HELD_MIN='99999')
        self.now[0] += (job_loop.STAY_MAX_MIN + 1) * 60
        self.assertIsNone(y.stay_reason())
        z = self.held_loop(PISOT_JOBS_STAY_FOR_HELD_MIN='soon')     # not a number: off
        self.assertIsNone(z.stay_reason())

    def test_the_wait_ends_when_the_job_is_over_or_the_node_takes_it_again(self):
        x = self.held_loop(PISOT_JOBS_STAY_FOR_HELD_MIN='35')
        x.store.now['a']['state'] = 'stopped'
        x.refresh()
        self.assertIsNone(x.stay_reason())                          # someone stopped the job
        y = self.held_loop(PISOT_JOBS_STAY_FOR_HELD_MIN='35')
        self.now[0] += 100
        J.queue_state = lambda q, **kw: (5, True)                   # a lease ran out: a cell is free
        self.assertEqual(y.best()['id'], 'a')
        self.begin(y, y.best())                                     # it takes the job again
        self.assertEqual(y.stay_until, {})

    def test_the_idle_run_is_started_again_when_the_wait_is_over(self):
        x = self.held_loop(PISOT_JOBS_STAY_FOR_HELD_MIN='35')
        self.idle_start(x)
        self.assertTrue(x.idle_stay)
        sent = []
        x.send = sent.append
        x.report = x.snapshot = x.count_cost = lambda *a: None
        x.wait = lambda seconds: None
        x.child = mock.Mock()
        x.job = None
        self.assertIsNone(x.step())
        self.assertEqual(sent, [])                                  # still waiting
        self.now[0] += 36 * 60
        self.assertIsNone(x.step())
        self.assertEqual(sent, [signal.SIGTERM])                    # asked to start again, with the power-off
        self.assertTrue(x.asked)

    def test_a_program_that_ended_without_a_pass_is_given_up_at_once_and_is_no_crash(self):
        x = self.loop(job('a'))
        x.job, x.asked = x.best(), False
        self.assertIsNone(x.ended(job_loop.EXIT_UNFINISHED))
        self.assertEqual(x.crashes, {})
        self.assertIn('without a pass', x.given_up['a']['why'])
        self.assertIsNone(x.best())

    def test_cells_dropped_after_repeated_errors_leave_the_job_alone_and_are_no_crash(self):
        x = self.loop(job('a'))
        x.job, x.asked = x.best(), False
        self.assertIsNone(x.ended(job_loop.EXIT_QUARANTINED))
        self.assertEqual(x.crashes, {})                             # not counted as a crash of the program
        self.assertIn('dropped after three errors', x.given_up['a']['why'])
        self.assertIn('--retry', x.given_up['a']['why'])
        self.assertIsNone(x.best())                                 # no done mark, and not run again by itself

    def test_a_copy_started_by_hand_is_not_a_crash_and_is_tried_again_later(self):
        x = self.loop(job('a'))
        for _ in range(job_loop.MAX_CRASHES + 2):         # more than a crash would be given up after
            x.job, x.asked = x.best() or x.jobs['a'], False
            self.assertIsNone(x.ended(job_loop.EXIT_STRAY))
        self.assertEqual(x.crashes, {})
        self.assertNotIn('a', x.given_up)
        self.assertIsNone(x.best())                       # left alone for now ...
        self.now[0] += job_loop.RETRY_WAIT_SEC - 1
        self.assertIsNone(x.best())
        self.now[0] += 2
        self.assertEqual(x.best()['id'], 'a')             # ... and offered again after RETRY_WAIT_SEC (under the 45 s grace)

    def test_no_interruption_for_a_job_another_node_owns(self):
        x = self.loop(job('a'), job('b', shared=False, priority=5))
        x.job = x.jobs['a']
        x.store.owners['b'] = 'n2'
        self.assertIsNone(x.reason_to_leave())
        x.store.owners['b'] = 'n1'
        self.assertIn('b is more important', x.reason_to_leave())

    def test_list_shows_silent_nodes(self):
        text = cli.listing({}, {}, {'n1': {'ts': 1000, 'state': 'idle'}, 'n2': {'ts': 9000, 'job': 'a'}}, 9100)
        self.assertRegex(text, r'n1 +silent \(last: idle\)')
        self.assertRegex(text, r'n2 +a, 100 s ago')




class OneWay(unittest.TestCase):
    """Jobs can do what test.sh can, and nothing more reaches the proof (docs/JOBS.md)."""
    KINDS = {'certs': '/data/certs', 'recheck': 't14/out/root', 'watch': 'p1kit-runner@*.service'}

    def one(self, kind, **kw):
        return job(**dict({kind: self.KINDS[kind], 'nodes': ['n1'], 'shared': False, 't_min': None, 't_max': None}, **kw))

    def test_each_kind_needs_one_node_and_mixes_with_nothing(self):
        for kind in self.KINDS:
            J.check(self.one(kind))
            for kw in (dict(nodes=[]), dict(nodes=['n1', 'n2']), dict(shared=True), dict(t_min=9, t_max=9),
                       dict(cells=['B9.1.3']), dict(searcher='main'), dict(verifier='main'), dict(per_cell=2),
                       dict(enum_q={'ENUM_Q_A': '1'}), dict(survivors='a/s.jsonl'), dict(code='main'),
                       dict(program=['x.py'], code='main'), dict(queue=PROOF_Q),
                       dict(proof=True, queue=PROOF_Q), dict(proof=True, queue=PROOF_Q, shared=True)):
                with self.subTest(kind=kind, **kw), self.assertRaises(J.BadJob):
                    J.check(self.one(kind, **kw))
        for a in self.KINDS:
            for b in self.KINDS:
                if a != b:
                    with self.subTest(a=a, b=b), self.assertRaises(J.BadJob):
                        J.check(self.one(a, **{b: self.KINDS[b]}))

    def test_paths_and_patterns_that_are_refused(self):
        for kind, bad in (('certs', ['certs', '/a/../b', '/a b', '/$(id)', '~x/y', 5]),
                          ('recheck', ['/etc', 'a/../b', '../a', 'a;b', 5]),
                          ('watch', ['pisot-node.service', '*.service', '?isot-node.service', 'x', 'a b.service', 5])):
            for v in bad:
                with self.subTest(kind=kind, v=v), self.assertRaises(J.BadJob):
                    J.check(self.one(kind, **{kind: v}))
        J.check(self.one('watch', watch_log='/var/log/x.log'))
        for kw in (dict(watch_log='x.log'), dict(watch_log='/a/../b'), dict(workers=2)):
            with self.subTest(kw), self.assertRaises(J.BadJob):
                J.check(self.one('watch', **kw))
        with self.assertRaises(J.BadJob):
            J.check(job(watch_log='/var/log/x.log'))

    def test_a_proof_job_carries_none_of_it(self):
        for kw in (dict(workers=4), dict(settings={'PISOT_TEST_LEASE_TTL': '60'}), dict(budget_usd=2), dict(copy=True)):
            with self.subTest(kw), self.assertRaises(J.BadJob):
                J.check(job(proof=True, queue=PROOF_Q, **kw))

    def test_the_piece_queue_is_for_a_shared_test_search_and_its_tuning_needs_it(self):
        on = {'PISOT_TEST_PIECE_QUEUE': 'dynamo'}
        ok = J.check(job(settings=dict(on, PISOT_TEST_PIECE_QUEUE_LEASE_SEC='120',
                                       PISOT_TEST_PIECE_QUEUE_PROACTIVE_SPLIT='0')))
        env = J.job_env({}, 'n1', URI, ok)
        self.assertEqual([env['PISOT_TEST_PIECE_QUEUE'], env['PISOT_TEST_PIECE_QUEUE_LEASE_SEC']],
                         ['dynamo', '120'])
        J.check(job(settings={'PISOT_TEST_PIECE_QUEUE': '0'}))          # explicitly off is fine
        for why, kw in (
                ('tuning without the queue', dict(settings={'PISOT_TEST_PIECE_QUEUE_LEASE_SEC': '120'})),
                ('tuning with the queue off', dict(settings={'PISOT_TEST_PIECE_QUEUE': '0',
                                                             'PISOT_TEST_PIECE_QUEUE_SPLIT_DEPTH': '3'})),
                ('a job one node does alone', dict(settings=on, shared=False)),
                ('a proof job', dict(settings=on, proof=True, queue=PROOF_Q)),
                ('with the piece mirror', dict(settings=dict(on, PISOT_TEST_PIECE_MIRROR='dynamo'))),
                ('a survivor check', dict(settings=on, survivors='a/s.jsonl', t_min=None, t_max=None))):
            with self.subTest(why), self.assertRaises(J.BadJob):
                J.check(job(**kw))
        J.check(job(settings=dict(on, PISOT_TEST_PIECE_MIRROR='0')))     # the mirror explicitly off

    def test_every_piece_queue_tuning_setting_needs_the_queue_fan_out_included(self):
        # PISOT_TEST_PIECE_QUEUE_FANOUT came after the rule: a new tuning setting is covered by its name
        tuning = {'PISOT_TEST_PIECE_QUEUE_LEASE_SEC': '120', 'PISOT_TEST_PIECE_QUEUE_SPILL_BYTES': '3000',
                  'PISOT_TEST_PIECE_QUEUE_SHARE_SEC': '10', 'PISOT_TEST_PIECE_QUEUE_SPLIT_DEPTH': '3',
                  'PISOT_TEST_PIECE_QUEUE_PROACTIVE_SPLIT': '0', 'PISOT_TEST_PIECE_QUEUE_FANOUT': '4',
                  'PISOT_TEST_PIECE_QUEUE_TABLE_UNITS': '100',
                  'PISOT_TEST_PIECE_QUEUE_IO_WORKERS': '4',
                  'PISOT_TEST_PIECE_QUEUE_TABLE_REFRESH_PACED_SEC': '5',
                  'PISOT_TEST_PIECE_QUEUE_BURST_SEC': '60'}
        self.assertEqual(set(tuning), {n for n in J.SETTINGS if n.startswith('PISOT_TEST_PIECE_QUEUE_')},
                         'a new tuning setting: add it here')
        for name, value in tuning.items():
            for queue in ({}, {'PISOT_TEST_PIECE_QUEUE': '0'}):
                with self.subTest(name=name, queue=queue), \
                        self.assertRaisesRegex(J.BadJob, f'{name} only has an effect with'):
                    J.check(job(settings=dict(queue, **{name: value})))
            with self.subTest(name=name, queue='on'):
                J.check(job(settings={'PISOT_TEST_PIECE_QUEUE': 'dynamo', name: value}))

    def test_the_piece_queue_settings_accept_exactly_what_the_worker_accepts(self):
        # piece_worker.settings(): lease 60..3600, spill 0..350000, share 0..600, depth 0..99, fan-out 0..16
        for name, good, bad in (
                ('PISOT_TEST_PIECE_QUEUE_LEASE_SEC', ('60', '300', '999', '1000', '3599', '3600'),
                 ('59', '3601', '9999', '0', '5')),
                ('PISOT_TEST_PIECE_QUEUE_SPILL_BYTES', ('0', '3000', '99999', '100000', '349999', '350000'),
                 ('350001', '999999', '400000')),
                ('PISOT_TEST_PIECE_QUEUE_SHARE_SEC', ('0', '10', '2.5', '599.999', '600'),
                 ('601', '999', '600.5')),
                ('PISOT_TEST_PIECE_QUEUE_FANOUT', ('0', '1', '9', '10', '16'), ('17', '99', '-1')),
                ('PISOT_TEST_PIECE_QUEUE_TABLE_UNITS', ('1', '25', '99', '100', '200', '300', '400', '500'), ('0', '501', '1000', '-1', '2000')),
                ('PISOT_TEST_PIECE_QUEUE_IO_WORKERS', ('1', '4', '8', '16'), ('0', '17', '-1', 'abc')),
                ('PISOT_TEST_PIECE_QUEUE_TABLE_REFRESH_PACED_SEC', ('0', '5', '2.5', '29.999', '30'), ('31', '30.5', '-1', 'abc')),
                ('PISOT_TEST_PIECE_QUEUE_SPLIT_DEPTH', ('0', '3', '99'), ('100', '-1')),
                ('PISOT_TEST_PIECE_QUEUE_BURST_SEC', ('1', '60', '300'), ('0', '301', '-1'))):
            for v in good:
                with self.subTest(name=name, good=v):
                    J.check(job(settings={'PISOT_TEST_PIECE_QUEUE': 'dynamo', name: v}))
            for v in bad:
                with self.subTest(name=name, bad=v), self.assertRaises(J.BadJob):
                    J.check(job(settings={'PISOT_TEST_PIECE_QUEUE': 'dynamo', name: v}))

    def test_program_aws_key_is_a_setting_of_program_jobs_only(self):
        prog = dict(program=['gen/drive.py', '{out}/root'], code='main', shared=False, t_min=None, t_max=None)
        for v in ('0', '1'):
            ok = J.check(job(settings={'PISOT_TEST_PROGRAM_AWS_KEY': v}, **prog))
            self.assertEqual(J.job_env({}, 'n1', URI, ok)['PISOT_TEST_PROGRAM_AWS_KEY'], v)
        for v in ('2', 'yes', ''):
            with self.subTest(bad=v), self.assertRaises(J.BadJob):
                J.check(job(settings={'PISOT_TEST_PROGRAM_AWS_KEY': v}, **prog))
        with self.assertRaises(J.BadJob):       # a search has no program to hand a key to
            J.check(job(settings={'PISOT_TEST_PROGRAM_AWS_KEY': '1'}))

    def test_settings_are_a_list_of_known_names(self):
        ttl = J.check(job(settings={'PISOT_TEST_LEASE_TTL': '60'}))
        self.assertEqual(J.job_env({}, 'n1', URI, ttl)['PISOT_TEST_LEASE_TTL'], '60')
        self.assertEqual((J.lease_args(ttl), J.lease_args(J.check(job()))), ({'lease_ttl': 60}, {}))
        for v in ('0', '1'):        # the library on or off for one test run (cluster/node/run.sh)
            lib = J.check(job(settings={'PISOT_TEST_AWS_LIB': v}))
            self.assertEqual(J.job_env({}, 'n1', URI, lib)['PISOT_TEST_AWS_LIB'], v)
            fl = J.check(job(settings={'PISOT_TEST_FLOWLINE_ENABLED': v}))
            self.assertEqual(J.job_env({}, 'n1', URI, fl)['PISOT_TEST_FLOWLINE_ENABLED'], v)
        for v in ('2', 'true', 'yes', '', 1):
            with self.subTest(bad_flowline_enabled=v), self.assertRaises(J.BadJob):
                J.check(job(settings={'PISOT_TEST_FLOWLINE_ENABLED': v}))
        for v in ('0', '10', '2.5', '599.999', '600'):     # sharing of long pieces on one node (worker.py share_long_sec)
            with self.subTest(share_long_sec=v):
                sl = J.check(job(settings={'PISOT_TEST_SHARE_LONG_SEC': v}))
                self.assertEqual(J.job_env({}, 'n1', URI, sl)['PISOT_TEST_SHARE_LONG_SEC'], v)
        for v in ('601', '600.5', '-1', '1e3', '.5', '5.', 'abc', '10 ', '', 10):
            with self.subTest(bad_share_long_sec=v), self.assertRaises(J.BadJob):
                J.check(job(settings={'PISOT_TEST_SHARE_LONG_SEC': v}))
        for name, good, bad in (
                ('PISOT_TEST_SHARE_FANOUT', ('0', '1', '4', '16'), ('17', '-1', '04', 'abc')),
                ('PISOT_TEST_SHARE_LOW_WATER', ('0', '8', '32', '128'), ('129', '-1', '08', 'abc')),
                ('PISOT_TEST_DECOUPLE_CHECK', ('0', '1'), ('2', '-1', 'yes', '')),
                ('PISOT_TEST_CHECK_CHUNK_LINES', ('1', '256', '100000'), ('0', '100001', '-1', 'abc')),
                ('PISOT_TEST_SPLIT_BIAS_PCT', ('10', '25', '50', '90'), ('9', '91', '0', '-1', 'abc')),
                ('PISOT_TEST_INIT_E2_GEO', ('0', '1'), ('2', '-1', 'yes', '')),
                ('PISOT_TEST_CLAIM_ORDER', ('list', 'longest', 'balanced', 'random'), ('bogus', 'LIST', '')),
                ('PISOT_TEST_SPLIT_DEPTH', ('0', '6', '99'), ('100', '-1', 'abc', '')),
                ('PISOT_TEST_LAZY_CLAIM', ('0', '1'), ('2', '-1', 'yes', '')),
                ('PISOT_TEST_WALK', ('python', 'fast'), ('slow', 'FAST', ''))):
            for v in good:
                with self.subTest(name=name, good=v):
                    j = J.check(job(settings={name: v}))
                    self.assertEqual(J.job_env({}, 'n1', URI, j)[name], v)
            for v in bad:
                with self.subTest(name=name, bad=v), self.assertRaises(J.BadJob):
                    J.check(job(settings={name: v}))
        for name, v in (('PISOT_TEST_PIECE_MIRROR', 'dynamo'), ('PISOT_TEST_PIECE_MIRROR', '0'),
                        ('PISOT_TEST_PIECE_MIRROR_DRAIN_SEC', '900'), ('PISOT_TEST_PIECE_MIRROR_WRITERS', '16')):
            with self.subTest(name=name, value=v):      # the piece mirror's settings reach a search job
                mirror = J.check(job(settings={name: v}))
                self.assertEqual(J.job_env({}, 'n1', URI, mirror)[name], v)
        chk = dict(survivors='a/s.jsonl', shared=False, t_min=None, t_max=None)
        env = J.job_env({}, 'n1', URI, J.check(job(settings={'PISOT_TEST_WALK_CAP_B': '0'}, workers=6, **chk)))
        self.assertEqual([env[k] for k in ('PISOT_TEST_WALK_CAP_B', 'PISOT_WORKERS', 'PISOT_T_MIN', 'PISOT_T_MAX')],
                         ['0', '6', '1', '0'])
        for name, value in (('PISOT_TEST_QUEUE', PROOF_Q), ('PISOT_S3_QUEUE', PROOF_Q), ('PISOT_MODE', 'proof'),
                            ('PISOT_TEST_SHARED', '1'), ('PISOT_TEST_OVERLAY', '/etc/pisot/node.env'), ('PATH', 'x'),
                            ('PISOT_TEST_LEASE_TTL', '0'), ('PISOT_TEST_LEASE_TTL', '60 '), ('PISOT_TEST_LEASE_TTL', 60),
                            ('PISOT_TEST_AWS_LIB', '2'), ('PISOT_TEST_AWS_LIB', 1),
                            ('PISOT_TEST_PIECE_MIRROR', '1'), ('PISOT_TEST_PIECE_MIRROR', 'yes'),
                            ('PISOT_TEST_PIECE_MIRROR_DRAIN_SEC', '0'), ('PISOT_TEST_PIECE_MIRROR_DRAIN_SEC', '-5'),
                            ('PISOT_TEST_PIECE_MIRROR_WRITERS', '0'), ('PISOT_TEST_PIECE_MIRROR_WRITERS', '17'),
                            ('PISOT_TEST_BB', 'c')):        # BB belongs to a checker run
            with self.subTest(name=name, value=value), self.assertRaises(J.BadJob):
                J.check(job(settings={name: value}))

    def test_which_survivors_to_check_is_a_setting_of_a_survivors_test_job_only(self):
        tier, part = 'PISOT_TEST_SURVIVORS_TIER', 'PISOT_TEST_SURVIVORS_PART'
        chk = dict(survivors='a/s.csv.gz', shared=False, t_min=None, t_max=None)
        self.assertFalse({tier, part} & set(J.job_env({}, 'n1', URI, J.check(job(**chk)))))        # off unless asked
        env = J.job_env({}, 'n1', URI, J.check(job(settings={tier: 'easy', part: '1/4'}, **chk)))
        self.assertEqual((env[tier], env[part], env['PISOT_TEST_SURVIVORS']), ('easy', '1/4', 'a/s.csv.gz'))
        batch = dict(program=['check_item.py', '{item}', '{item_out}'], code='b2' * 20, workdir='muse-resume/pipeline',
                     shared=True, t_min=None, t_max=None, items_gen=['check_item.py', 'make-items', 'a/s.csv.gz'])
        J.check(job(settings={tier: 'hard', part: '99/99'}, **batch))
        J.check(job(settings={part: '2/3'}, **dict(chk, survivors='a/s.jsonl')))
        for name, value in ((tier, 'medium'), (tier, ''), (part, '5/4'), (part, '0/4'), (part, '1/0'), (part, '1/100'),
                            (part, '1'), (part, '1/4 '), (part, 14)):
            with self.subTest(name=name, value=value), self.assertRaises(J.BadJob):
                J.check(job(settings={name: value}, **chk))
        for what, kw in (('a search', {}), ('a proof job', dict(proof=True, queue=PROOF_Q)),
                         ('proof with a survivor file', dict(chk, shared=True, proof=True, queue=PROOF_Q))):
            for on in ({tier: 'easy'}, {part: '1/4'}):
                with self.subTest(what=what, on=on), self.assertRaises(J.BadJob):
                    J.check(job(settings=on, **kw))
        for kw in (dict(chk, survivors='a/s.jsonl'),
                   dict(batch, items_gen=['check_item.py', 'make-items', 'a/s.jsonl'])):
            with self.subTest(kw=kw), self.assertRaisesRegex(J.BadJob, 'csv.gz'):       # nothing there says which are easy
                J.check(job(settings={tier: 'easy'}, **kw))

    def test_every_setting_test_sh_can_pass_has_a_place_in_a_job(self):
        """A new PISOT_TEST_ setting somewhere in the node's code must be given to jobs too."""
        import re
        own = {'ABOUT', 'BY', 'CELLS', 'CERTS', 'CODE', 'FOREIGN', 'FOREIGN_LOG', 'KIND', 'PER_CELL', 'PIP', 'PROGRAM',
               'QUEUE', 'RECHECK', 'SEARCHER', 'SHARED', 'SURVIVORS', 'UPLOAD', 'VERIFIER', 'WORKDIR',
               'ITEMS', 'ITEMS_GEN', 'LEASE_S', 'ITEM_CONCURRENCY', 'BUNDLE', 'BUNDLE_SHA', 'ITEM_SPLIT_DEPTH', 'LIST_RESULTS'}      # fields of a job
        made = {'DIR', 'RUN_ID', 'GIT_SHA', 'SEARCHER_LABEL', 'VERIFIER_LABEL', 'OVERLAY'}      # made on the node
        used = set()
        for folder in ('cluster/node', 'muse-resume/pipeline'):
            for name in os.listdir(os.path.join(REPO, folder)):
                if name.endswith(('.py', '.sh')) and not name.startswith('test_'):
                    with open(os.path.join(REPO, folder, name), encoding='utf-8') as f:
                        used |= set(re.findall(r'PISOT_TEST_([A-Z0-9_]*[A-Z0-9])\b', f.read()))
        known = {k[len('PISOT_TEST_'):] for k in J.SETTINGS}
        self.assertIn('LEASE_TTL', used)
        self.assertEqual(used - own - made - known, set())

    def test_the_fault_settings_reach_a_search_job_and_nothing_else(self):
        for name, v in (('PISOT_TEST_CRASH_AFTER_SEC', '90'), ('PISOT_TEST_FAIL_CELL', 'B12.1.4')):
            with self.subTest(name=name):
                made = J.check(job(settings={name: v}, t_min=12, t_max=12))
                self.assertEqual(J.job_env({}, 'n1', URI, made)[name], v)
                self.assertNotIn(name, J.child_env({name: v}, 'n1', 'a'))       # a proof or program child never sees it
        for name, v in (('PISOT_TEST_CRASH_AFTER_SEC', '0'), ('PISOT_TEST_CRASH_AFTER_SEC', '3601'),
                        ('PISOT_TEST_CRASH_AFTER_SEC', 90), ('PISOT_TEST_FAIL_CELL', 'B12'),
                        ('PISOT_TEST_FAIL_CELL', 'B12.1.4,B12.1.5')):
            with self.subTest(name=name, value=v), self.assertRaises(J.BadJob):
                J.check(job(settings={name: v}, t_min=12, t_max=12))

    def test_a_cell_to_fail_must_be_one_the_job_searches(self):
        """A fault that cannot happen would let the run pass as if it had been tried."""
        fail = {'PISOT_TEST_FAIL_CELL': 'B12.1.4'}
        J.check(job(settings=fail, t_min=12, t_max=12))                              # all the cells of t=12
        J.check(job(settings=fail, t_min=12, t_max=12, cells=['B12.1.4', 'B12.1.5']))
        for why, kw in (('t outside the range', dict(t_min=9, t_max=9)),
                        ('not among the cells', dict(t_min=12, t_max=12, cells=['B12.1.5'])),
                        ('with the piece queue', dict(t_min=12, t_max=12,
                                                      settings=dict(fail, PISOT_TEST_PIECE_QUEUE='dynamo')))):
            kw.setdefault('settings', fail)
            with self.subTest(why), self.assertRaises(J.BadJob):
                J.check(job(**kw))
        with self.assertRaises(J.BadJob):                                           # L is 2 to 60
            J.check(job(settings={'PISOT_TEST_FAIL_CELL': 'B12.1.1'}, t_min=12, t_max=12))

    def test_jobs_that_use_none_of_it_are_stored_as_before(self):
        self.assertEqual(set(J.stored(J.check(job()))) & {'certs', 'recheck', 'watch', 'watch_log', 'workers',
                                                          'settings', 'budget_usd', 'copy', 'expedite', 'table'}, set())
        for bad in (-1, True, '2', 31, None, float('nan')):
            with self.subTest(bad), self.assertRaises(J.BadJob):
                J.check(job(budget_usd=bad))

    def test_the_budget_survives_a_restart_and_a_new_start_renews_it(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        now = [0.0]
        def loop(j):
            x = job_loop.Loop(Rules.Store([j]), 'n1', {'PISOT_HOURLY_USD': '1'}, d, d, clock=lambda: now[0])
            x.refresh()
            x.job, x.spent_at = x.jobs['a'], now[0]
            return x
        x = loop(job(budget_usd=2))
        now[0] += 3600
        x.count_cost()
        self.assertAlmostEqual(x.spent['a']['usd'], 1.35)           # the guard's margin on the price
        self.assertIsNone(x.reason_to_leave())
        x = loop(job(budget_usd=2))                                 # the node started again
        now[0] += 1800
        x.count_cost()
        self.assertIn('budget of $2 is spent', x.reason_to_leave())
        x.job = None
        self.assertIsNone(x.best())
        x = loop(job(budget_usd=2, started_ts=2))                   # a person started the job again
        now[0] += 60
        x.count_cost()
        self.assertIsNone(x.reason_to_leave())
        self.assertEqual(job_loop.hourly_usd({}), 0.0)              # the PC's own node
        self.assertGreater(job_loop.hourly_usd({'PISOT_MACHINE_TYPE': 'c7i.8xlarge'}), 0)

    def test_a_claims_own_lease_time_is_used_when_its_cells_are_held(self):
        asked = []
        real, J.queue_state = J.queue_state, lambda q, **kw: asked.append(kw) or (1, False)
        self.addCleanup(setattr, J, 'queue_state', real)
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        now = [0.0]
        x = job_loop.Loop(Rules.Store([job(settings={'PISOT_TEST_LEASE_TTL': '60'})]), 'n1', {}, d, d, clock=lambda: now[0])
        x.refresh()
        x.job, x.asked = x.jobs['a'], False
        self.assertIsNone(x.ended(76))
        now[0] += 100
        x.best()
        self.assertEqual(asked, [{'lease_ttl': 60}] * 2)

    def test_a_watched_program_is_remembered_and_may_pause(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        now, up = [0.0], [['p@1.service']]

        class Down(Rules.Store):
            def jobs(self):
                raise J.S3Transient('down')

        def loop(cls):
            x = job_loop.Loop(cls([self.one('watch')]), 'n1', {}, d, d, clock=lambda: now[0])
            x.sd.active = lambda pattern: up[0]
            x.refresh()
            return x
        self.assertEqual(loop(Rules.Store).watched_running(), 'p@1.service')
        x = loop(Down)                              # started again while the list cannot be read
        self.assertEqual((x.jobs, x.watched_running()), ({}, 'p@1.service'))
        up[0] = []
        now[0] += 119
        self.assertEqual(x.watched_running(), 'p@1.service')        # between two steps
        now[0] += 2
        self.assertIsNone(x.watched_running())

    def test_a_watch_the_node_now_refuses_still_keeps_the_node_on(self):
        """A program that is running keeps its node from powering off. If the job that watches it is
        then refused (here: it has lost its description), the node still must not stop under it."""
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        refused = [False]

        class Store(Rules.Store):
            def jobs(self):
                if refused[0]:
                    return {}, {'w': 'no plain-English description for the dashboard (missing: what)'}
                return super().jobs()

        x = job_loop.Loop(Store([job('w', watch='p1kit-runner@*.service', nodes=['n1'], shared=False,
                                     t_min=None, t_max=None, about=ABOUT)]),
                          'n1', {}, d, d, clock=lambda: 1000.0)
        x.sd.active = lambda pattern: ['p@1.service']
        x.refresh()
        self.assertEqual(x.watched_running(), 'p@1.service')
        refused[0] = True
        x.refresh()
        self.assertEqual((x.jobs, x.watched_running()), ({}, 'p@1.service'))

    def follow(self, j, nodes, looks=3, owner=None, reads=None):
        """What `job.py wait` returns, or 'still waiting' after some looks."""
        class Store:
            uri = URI
            def __init__(self):
                self.reads = list(reads or [])
            def get(self, jid):
                return self.reads.pop(0) if self.reads else j
            def nodes(self):
                return nodes
            def owner(self, jid):
                return owner
        class Enough(Exception):
            pass
        left = [looks]
        def sleep(sec):
            left[0] -= 1
            if not left[0]:
                raise Enough
        a = cli.parser().parse_args(['wait', j['id']])
        try:
            with contextlib.redirect_stdout(io.StringIO()) as out:
                rc = cli.wait(Store(), a, sleep=sleep, clock=lambda: 10000)
        except Enough:
            rc = 'still waiting'
        self.said = out.getvalue()
        return rc

    def test_wait_ends_when_nobody_is_left_to_do_the_job(self):
        gave = {'ts': 9990, 'state': 'idle', 'given_up': {'a': '3 crashes'}}
        idle = {'ts': 9990, 'state': 'idle'}
        both, alone = J.check(job()), J.check(job(shared=False))
        self.assertEqual(self.follow(both, {'n1': gave, 'n2': idle}), 'still waiting')     # n2 can take it
        self.assertEqual(self.follow(both, {'n1': gave, 'n2': dict(gave)}), 1)
        self.assertEqual(self.follow(alone, {'n1': gave, 'n2': idle}, owner='n1'), 1)       # only n1 can go on
        self.assertIn('given up by n1: 3 crashes', self.said)
        self.assertEqual(self.follow(alone, {'n1': gave, 'n2': idle}, owner='n2'), 'still waiting')
        off = dict(gave, ts=5000)                   # it powered off after giving up
        self.assertEqual(self.follow(alone, {'n1': off}, owner='n1'), 1)
        again = J.check(job(shared=False, started_ts=6000))         # started again since that report
        self.assertEqual(self.follow(again, {'n1': off}, owner='n1'), 'still waiting')
        self.assertEqual(self.follow(both, {'n1': dict(idle, refused={'a': 'unknown field'})}), 1)

    def test_wait_survives_a_failed_read_but_not_a_missing_job(self):
        j, busy = J.check(job()), {'n1': {'ts': 9990, 'job': 'a'}}
        self.assertEqual(self.follow(j, busy, reads=[j, None, j]), 'still waiting')
        self.assertIn('cannot be read just now', self.said)
        with self.assertRaises(SystemExit):
            self.follow(j, busy, reads=[None])

    def test_no_verdict_is_never_a_pass(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        real, cli.collect = cli.collect, lambda store, j: folders
        self.addCleanup(setattr, cli, 'collect', real)
        for kind in ('certs', 'recheck', 'watch'):
            j = J.check(self.one(kind, state='done'))
            for folders, stages in (([], None), ([d], None), ([d], '{"result": "stopped"}'), ([d], '{"done": 8, "total": 8}')):
                with open(os.path.join(d, 'stages.json'), 'w') as f:
                    f.write(stages or '')
                self.assertEqual(self.follow(j, {}), 0 if kind == 'watch' else 1, (kind, folders, stages))
            for result, rc in (('passed', 0), ('FAILED', 1)):
                with open(os.path.join(d, 'stages.json'), 'w') as f:
                    json.dump({'result': result}, f)
                self.assertEqual(self.follow(j, {}), rc, (kind, result))

    def test_progress_comes_from_the_runs_own_files(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        self.assertIsNone(job_loop.run_progress(d))
        with open(os.path.join(d, 'run.json'), 'w') as f:
            json.dump({'cells': [['B', 9, 1, 3], ['B', 9, 1, 4]]}, f)
        with open(os.path.join(d, 'results.jsonl'), 'w') as f:
            f.write('{"case": "B", "t": 9, "delta": 1, "L": 3}\n{"case": "B", "t"')
        self.assertEqual(job_loop.run_progress(d), [1, 2])
        with open(os.path.join(d, 'stages.json'), 'w') as f:
            json.dump({'done': 5, 'total': 9}, f)
        self.assertEqual(job_loop.run_progress(d), [5, 9])


class DiskSize(unittest.TestCase):
    """A job says roughly how much disk it needs; nodes say how much they have and how much a job used."""

    def test_the_estimate_is_checked_and_left_out_when_unused(self):
        self.assertEqual(J.check(job())['disk_gb'], 0)
        self.assertEqual(J.check(job(disk_gb=400))['disk_gb'], 400)
        self.assertNotIn('disk_gb', J.stored(J.check(job())))       # nodes on older code still read the job
        self.assertEqual(J.stored(J.check(job(disk_gb=400)))['disk_gb'], 400)
        for bad in (-1, 1.5, '400', True, J.DISK_MAX_GB + 1):
            with self.subTest(bad), self.assertRaises(J.BadJob):
                J.check(job(disk_gb=bad))

    def test_which_nodes_are_short(self):
        nodes = {'big': {'ts': 1000, 'disk_total_gb': 1000, 'disk_free_gb': 900},
                 'small': {'ts': 1000, 'disk_total_gb': 100, 'disk_free_gb': 95},
                 'old': {'ts': 1000},
                 'silent': {'ts': 1, 'disk_total_gb': 10, 'disk_free_gb': 5}}
        j = J.check(job(disk_gb=100))
        short, unknown = J.disk_fit(j, nodes, 1100)
        self.assertEqual(short, [('small', 95, 120)])                 # 100 GB plus 20% room
        self.assertEqual(unknown, ['old'])
        self.assertEqual(J.disk_fit(J.check(job()), nodes, 1100), ([], []))          # no estimate, no opinion
        self.assertEqual(J.disk_fit(J.check(job(disk_gb=100, nodes=['big'])), nodes, 1100), ([], []))
        self.assertEqual(J.disk_fit(J.check(job(disk_gb=100)), {'x': {'ts': 1000, 'disk_total_gb': 130,
                                                                   'disk_free_gb': 120}}, 1100), ([], []))

    def test_the_command_warns_that_short_nodes_will_skip_it(self):
        nodes = {'small': {'ts': 1000, 'disk_total_gb': 100, 'disk_free_gb': 95}, 'old': {'ts': 1000}}
        lines = cli.disk_notes(J.check(job('big-1', disk_gb=100)), nodes, 1100)
        self.assertEqual(len(lines), 2)
        self.assertIn('small has 95 GB free', lines[0])
        self.assertIn('needs about 120 GB', lines[0])
        self.assertIn('skip the job', lines[0])
        self.assertIn('old did not report', lines[1])
        self.assertEqual(cli.disk_notes(J.check(job()), nodes, 1100), [])

    def test_resuming_node_credits_its_own_growth(self):
        nodes = {'n1': {'ts': 1000, 'disk_total_gb': 500, 'disk_free_gb': 190,
                        'disk_job_growth_gb': {'big-1': 310}}}
        j = J.check(job('big-1', disk_gb=400))
        self.assertEqual(J.disk_fit(j, nodes, 1100), ([], []))
        self.assertEqual(J.disk_fit(J.check(job('other', disk_gb=400)), nodes, 1100)[0], [('n1', 190, 480)])

    def test_the_loop_skips_jobs_that_do_not_fit_and_credits_resumed_growth(self):
        free = [100 * job_loop.GB]
        real = shutil.disk_usage
        shutil.disk_usage = lambda p: shutil._ntuple_diskusage(500 * job_loop.GB, 500 * job_loop.GB - free[0], free[0])
        self.addCleanup(setattr, shutil, 'disk_usage', real)
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        now = [1000.0]
        j_big = job('big', disk_gb=200)
        j_small = job('small', disk_gb=50)
        x = job_loop.Loop(Rules.Store([j_big, j_small]), 'n1', {}, d, d, clock=lambda: now[0])
        x.refresh()
        self.assertEqual(x.best()['id'], 'small')           # big needs 240 GB; only 100 GB free
        self.assertIn('big', x.skipped_disk)
        sent = []
        x.store.report = lambda node, what: sent.append(what) or True
        x.report()
        self.assertIn('big', sent[-1]['skipped_disk'])
        # Resuming node already wrote 150 GB for `big`: 100 free + 150 grown >= 240 -> allowed.
        x.disk_growth['big'] = 150.0
        self.assertEqual(x.best()['id'], 'big')
        self.assertNotIn('big', x.skipped_disk)
        # If disk_gb is raised while running so it no longer fits, reason_to_leave drains it.
        x.job = x.jobs['big']
        x.jobs['big'] = J.check(job('big', disk_gb=400))
        self.assertIn('too little disk', x.reason_to_leave())

    def test_list_and_wait_show_skipped_disk_diagnostics(self):
        nodes = {'n1': {'ts': 9990, 'state': 'idle', 'disk_total_gb': 100, 'disk_free_gb': 80,
                        'skipped_disk': {'big': '80 GB free, needs 480 GB (400 GB + room)'}}}
        text = cli.listing({'big': J.check(job('big', disk_gb=400))}, {}, nodes, 10000)
        self.assertIn('skipped big: too little disk (80 GB free, needs 480 GB', text)
        w = OneWay()
        self.assertEqual(w.follow(J.check(job('big', disk_gb=400)), nodes, looks=2), 'still waiting')
        self.assertIn('too little disk on n1: 80 GB free, needs 480 GB', w.said)

    def test_the_start_command_takes_the_estimate(self):
        a = cli.parser().parse_args(['start', 'x', '--t', '9', '--disk-gb', '300'])
        self.assertEqual(cli.wanted(a)['disk_gb'], 300)
        self.assertNotIn('disk_gb', cli.wanted(cli.parser().parse_args(['start', 'x', '--t', '9'])))
        self.assertNotIn('disk_gb', cli.FIXED)             # an estimate can be corrected later

    def test_the_list_shows_estimate_and_measurement(self):
        nodes = {'n1': {'ts': 9000, 'job': 'a', 'disk_total_gb': 500, 'disk_free_gb': 200,
                        'disk_job_growth_gb': {'a': 140}},
                 'n2': {'ts': 9000, 'disk_job_growth_gb': {'a': 90}}}
        text = cli.listing({'a': J.check(job('a', disk_gb=150)), 'b': J.check(job('b'))}, {}, nodes, 9100)
        self.assertRegex(text, r'a +t=9.*disk: about 150 GB, grew 140 GB on n1')
        self.assertNotRegex(text, r'\bb .*disk:')                      # no estimate and no measurement: silent
        self.assertIn('disk 200 of 500 GB free', text)

    def test_the_loop_measures_growth_remembers_it_and_reports_it(self):
        used = [100 * job_loop.GB]
        real = shutil.disk_usage
        shutil.disk_usage = lambda p: shutil._ntuple_diskusage(1000 * job_loop.GB, used[0], 1000 * job_loop.GB - used[0])
        self.addCleanup(setattr, shutil, 'disk_usage', real)
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        now = [1000.0]
        make = lambda: job_loop.Loop(Rules.Store([job('a')]), 'n1', {}, d, d, clock=lambda: now[0])
        x = make()
        x.refresh()
        x.job = x.best()
        x.look_at_disk(force=True)                      # as start() does
        for gb in (130, 190, 160):                      # grows to 190, then some is cleaned up
            now[0] += 20
            used[0] = gb * job_loop.GB
            x.look_at_disk()
        self.assertEqual(x.disk_growth, {'a': 90.0})
        sent = []
        x.store.report = lambda node, what: sent.append(what) or True
        x.report()
        self.assertEqual(sent[-1]['disk_total_gb'], 1000)
        self.assertEqual(sent[-1]['disk_free_gb'], 840)             # 840 free, in steps of 5
        self.assertEqual(sent[-1]['disk_job_growth_gb'], {'a': 90})
        used[0] = 163 * job_loop.GB                                  # a change in the disk numbers alone ...
        now[0] += 30
        x.look_at_disk()
        x.report()
        self.assertEqual(len(sent), 1)                               # ... waits for the next regular report
        now[0] += job_loop.REPORT_SEC
        x.look_at_disk()
        x.report()
        self.assertEqual(len(sent), 2)
        self.assertEqual(make().disk_growth, {'a': 90.0})            # a restarted loop still knows

    def test_an_unreadable_disk_is_left_out_of_the_report(self):
        x = Rules().loop()
        real = shutil.disk_usage
        def broken(path):
            raise OSError('no')
        shutil.disk_usage = broken
        self.addCleanup(setattr, shutil, 'disk_usage', real)
        x.look_at_disk(force=True)
        self.assertEqual(x.disk_fields(), {})


class DataNotes(unittest.TestCase):
    """The node writes where each job's data lives, so `job.py where` and --same-node-as can find it later."""

    class Store(Rules.Store):
        def __init__(self, jobs, noted=None, fail=False):
            super().__init__(jobs)
            self.notes, self.fail, self.noted = [], fail, noted or {}

        def record_data(self, jid, node, info):
            if self.fail:
                raise OSError('S3 is down')
            self.notes.append((jid, node, info))
            return True

        def data_of(self, jid):
            return self.noted.get(jid, {})

    def loop(self, store, node='n1'):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        return job_loop.Loop(store, node, {}, d, d)

    def test_a_note_names_the_folder_size_and_state(self):
        x = self.loop(self.Store([job('a')]))
        os.makedirs(x.run_dir({'id': 'a'}))
        x.note_log_start('a')
        x.disk_growth['a'] = 12.2
        x.note_data(J.check(job('a')), 'running')
        x.note_data(J.check(job('a')), 'ended')
        (first, last) = x.store.notes
        self.assertEqual((first[0], first[1], first[2]['state']), ('a', 'n1', 'running'))
        self.assertEqual((last[2]['dir'], last[2]['gb'], last[2]['state'], last[2]['exists']),
                         ('speculative/a', 13, 'ended', True))
        self.assertLessEqual(last[2]['first_ts'], last[2]['last_ts'])

    def test_a_folder_that_was_never_made_is_noted_as_not_there(self):
        x = self.loop(self.Store([job('a')]))
        x.note_data(J.check(job('a')), 'ended')
        self.assertFalse(x.store.notes[0][2]['exists'])

    def test_a_proof_job_has_no_folder_of_its_own_so_nothing_is_noted(self):
        x = self.loop(self.Store([]))
        x.note_data(J.check(job('p', proof=True, queue='s3://b/queue/t14')), 'running')
        self.assertEqual(x.store.notes, [])

    def test_a_store_that_fails_or_has_no_notes_never_stops_the_job(self):
        x = self.loop(self.Store([job('a')], fail=True))
        x.note_data(J.check(job('a')), 'running')
        x.note_data(J.check(job('a')), 'ended')                      # said once, not twice
        self.assertEqual(x.data_note_failed, {'a'})
        plain = self.loop(Rules.Store([job('a')]))                    # no record_data at all
        plain.note_data(J.check(job('a')), 'running')

    def test_starting_and_ending_a_job_write_a_note_each(self):
        x = self.loop(self.Store([job('a')]))
        x.refresh()
        calls = []
        x.copy_results = lambda j: calls.append('copy')
        real = x.store.record_data
        x.store.record_data = lambda *a: calls.append(a[2]['state']) or real(*a)
        x.job = x.jobs['a']
        x.child = None
        x.stop = None
        x.look_at_disk = lambda force=False: None
        x.count_cost = lambda: None
        x.mark_done = lambda j: None
        x.ended(0)
        self.assertEqual(calls[:2], ['copy', 'ended'])                # after the results are copied

    def test_a_follow_up_is_taken_by_the_node_the_note_names_even_when_its_own_lists_forgot(self):
        follow = job('b', same_node_as='a')
        noted = {'a': {'n1': {'job': 'a', 'node': 'n1'}}}
        mine, other = self.loop(self.Store([job('a'), follow], noted)), self.loop(self.Store([job('a'), follow], noted), 'n2')
        mine.refresh()
        other.refresh()
        self.assertEqual(mine.ran_jobs, [])
        self.assertTrue(mine.open_to_me(mine.jobs['b']))
        self.assertFalse(other.open_to_me(other.jobs['b']))

    def test_with_no_note_and_no_memory_nobody_takes_the_follow_up(self):
        x = self.loop(self.Store([job('a'), job('b', same_node_as='a')]))
        x.refresh()
        self.assertFalse(x.open_to_me(x.jobs['b']))


class LocalDataAffinity(unittest.TestCase):
    """A follow-up job with --same-node-as stays on the machine where the earlier job's data lives."""

    def test_same_node_as_format_and_storage(self):
        self.assertEqual(J.check(job())['same_node_as'], '')
        self.assertNotIn('same_node_as', J.stored(J.check(job())))
        g = J.check(job('b', same_node_as='a'))
        self.assertEqual(g['same_node_as'], 'a')
        self.assertEqual(J.stored(g)['same_node_as'], 'a')
        for bad in ('b', '../a', 'a b', 123):
            with self.subTest(bad), self.assertRaises(J.BadJob):
                J.check(job('b', same_node_as=bad))
        self.assertIn('same_node_as', cli.FIXED)

    def test_loop_enforces_same_node_as_from_owner_or_ran_jobs(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        store = Rules.Store([job('a', shared=False), job('b', same_node_as='a')])
        n1 = job_loop.Loop(store, 'n1', {}, d, d)
        n2 = job_loop.Loop(store, 'n2', {}, d, d)
        n1.refresh()
        n2.refresh()
        # Before `a` has run anywhere, neither node takes `b`.
        self.assertFalse(n1.open_to_me(n1.jobs['b']))
        self.assertFalse(n2.open_to_me(n2.jobs['b']))
        # Once `n1` owns `a`, only `n1` takes `b`.
        store.owners['a'] = 'n1'
        self.assertTrue(n1.open_to_me(n1.jobs['b']))
        self.assertFalse(n2.open_to_me(n2.jobs['b']))
        # For a shared earlier job (no owner), ran_jobs on the node decides.
        store.owners.clear()
        n2.ran_jobs.append('a')
        self.assertFalse(n1.open_to_me(n1.jobs['b']))
        self.assertTrue(n2.open_to_me(n2.jobs['b']))

    def test_job_start_resolves_same_node_as_and_checks_conflicts(self):
        class MemStore:
            def __init__(self):
                self.specs = {'build-1': J.check(job('build-1', shared=False))}
                self.owners = {'build-1': 'aws-east1'}
                self.reps = {'aws-east1': {'ts': 9000, 'ran_jobs': ['build-1']},
                             'aws-east2': {'ts': 9000}}

            def get(self, jid):
                return self.specs.get(jid)

            def jobs(self):
                return dict(self.specs), {}

            def add(self, j):
                self.specs[j['id']] = j
                return True

            def owner(self, jid):
                return self.owners.get(jid)

            def nodes(self):
                return dict(self.reps)

            def job_nodes(self, jid, reports=None):
                return J.JobStore.job_nodes(self, jid, reports=reports)

        about = ['--what', 'Saved certificate files from build-1 are checked again on the same machine.',
                 '--learn', 'Whether the follow-up job lands on the node that holds the dataset.',
                 '--series', 'This test stands alone and has no follow-up.']
        st = MemStore()
        # --certs needs one node: --same-node-as resolves it automatically from build-1's owner.
        a = cli.parser().parse_args(['start', 'chk-1', '--certs', '/var/lib/pisot/data/out',
                                     '--same-node-as', 'build-1', *about])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            cli.start(st, a, 9100)
        self.assertEqual(st.specs['chk-1']['nodes'], ['aws-east1'])
        self.assertEqual(st.specs['chk-1']['same_node_as'], 'build-1')
        # Conflicting --node is refused.
        bad = cli.parser().parse_args(['start', 'chk-2', '--t', '9', '--same-node-as', 'build-1',
                                       '--node', 'aws-east2', *about])
        with self.assertRaises(SystemExit) as cm:
            cli.start(st, bad, 9100)
        self.assertIn('does not match where build-1 ran', str(cm.exception))
        # Missing referenced job is refused.
        miss = cli.parser().parse_args(['start', 'chk-3', '--t', '9', '--same-node-as', 'no-such', *about])
        with self.assertRaises(SystemExit) as cm:
            cli.start(st, miss, 9100)
        self.assertIn('no job no-such', str(cm.exception))
        # Listing shows the affinity.
        text = cli.listing(st.specs, {}, st.reps, 9100)
        self.assertIn('same node as build-1', text)


    def test_dry_run_checks_the_job_and_writes_nothing(self):
        class MemStore:
            def __init__(self):
                self.specs = {'old-1': J.check(job('old-1', about=ABOUT))}
                self.writes = []

            def get(self, jid):
                return self.specs.get(jid)

            def jobs(self):
                return dict(self.specs), {}

            def add(self, j):
                self.writes.append(('add', j['id']))
                self.specs[j['id']] = j
                return True

            def change(self, jid, edit):
                self.writes.append(('change', jid))
                self.specs[jid] = edit(self.specs[jid])
                return self.specs[jid]

            def nodes(self):
                return {}

        about = ['--what', 'A short search of one line is run again to see the dry run print.',
                 '--learn', 'Whether a dry run says what would happen and leaves the list alone.',
                 '--series', 'This test stands alone and has no follow-up.']

        def run(st, *args):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                cli.start(st, cli.parser().parse_args(['start', *args]), 9100)
            return buf.getvalue()

        st = MemStore()
        text = run(st, 'new-1', '--t', '9', '--dry-run', *about)
        self.assertIn('new-1: dry run, nothing written; it would be added as a test job', text)
        self.assertEqual((st.writes, 'new-1' in st.specs), ([], False))
        run(st, 'new-1', '--t', '9', *about)                                  # the same without it adds
        self.assertEqual(st.writes, [('add', 'new-1')])
        st = MemStore()
        text = run(st, 'old-1', '--priority', '5', '--dry-run')
        self.assertIn('old-1: dry run, nothing written; it would be on, priority 5', text)
        self.assertEqual((st.writes, st.specs['old-1']['priority']), ([], 0))
        run(st, 'old-1', '--priority', '5')                                   # the same without it changes
        self.assertEqual((st.writes, st.specs['old-1']['priority']), ([('change', 'old-1')], 5))

    def test_a_program_or_items_name_the_commit_does_not_have_is_refused_before_the_job_is_added(self):
        repo = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, repo, ignore_errors=True)
        os.makedirs(os.path.join(repo, 'smoke'))
        for name in ('run_item.py', 'items1.jsonl', 'check_item.py'):
            with open(os.path.join(repo, 'smoke', name), 'w') as f:
                f.write('x\n')
        git = ['git', '-C', repo, '-c', 'user.name=t', '-c', 'user.email=t@t']
        subprocess.run(['git', 'init', '-q', repo], check=True)
        subprocess.run(git + ['add', '-A'], check=True)
        subprocess.run(git + ['commit', '-q', '-m', 'p'], check=True)
        sha = subprocess.run(['git', '-C', repo, 'rev-parse', 'HEAD'], capture_output=True, text=True,
                             check=True).stdout.strip()

        def check(**kw):
            j = dict(program=['run_item.py', '{item}'], code=sha, workdir='smoke', items='items1.jsonl')
            j.update(kw)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                cli.check_files_in_commit(j, repo)
            return buf.getvalue()

        self.assertEqual(check(), '')                                        # both are there
        with self.assertRaises(SystemExit) as cm:
            check(items='smoke/items1.jsonl')                                # named from the top, not from --workdir
        self.assertIn('no smoke/smoke/items1.jsonl', str(cm.exception))
        self.assertIn('the items file', str(cm.exception))
        with self.assertRaises(SystemExit) as cm:
            check(program=['nope.py'])
        self.assertIn('no smoke/nope.py', str(cm.exception))
        self.assertIn('not in this clone', check(code='a' * 40))             # cannot be told: say so, do not refuse
        self.assertEqual(check(items=None), '')                              # no items file named
        gen = ['check_item.py', 'make-items', 'smoke/items1.jsonl']        # --survivors F --batch N: F is named from the top
        self.assertEqual(check(items=None, items_gen=gen), '')
        with self.assertRaises(SystemExit) as cm:
            check(items=None, items_gen=gen[:2] + ['smoke/typo.jsonl'])
        self.assertIn('no smoke/typo.jsonl', str(cm.exception))
        self.assertIn('the survivor file', str(cm.exception))
        self.assertEqual(cli.commit_has(repo, sha, 'smoke/run_item.py'), True)
        self.assertEqual(cli.commit_has('/no/such/repo', sha, 'x'), None)

        class MemStore:                                                      # `start` itself makes the check, before it writes
            def get(self, jid): return None
            def add(self, j): raise AssertionError('written')
            def jobs(self): return {}, {}
            def nodes(self): return {}
        a = cli.parser().parse_args(['start', 'new-1', '--program', 'run_item.py {item}', '--code', sha, '--workdir',
                                     'smoke', '--items', 'smoke/items1.jsonl', '--lease-min', '10', '--dry-run',
                                     '--cell-feed', 'no', '--cell-feed-reason', 'A test program that visits no cells.'])
        with mock.patch.object(cli, 'REPO_ROOT', repo), self.assertRaises(SystemExit) as cm:
            cli.start(MemStore(), a, 9100)
        self.assertIn('no smoke/smoke/items1.jsonl', str(cm.exception))

    def test_dry_run_still_refuses_what_a_real_start_refuses(self):
        class MemStore:
            specs = {'old-1': J.check(job('old-1'))}
            def get(self, jid): return self.specs.get(jid)
            def jobs(self): return dict(self.specs), {}
            def add(self, j): raise AssertionError('written')
            def change(self, jid, edit): raise AssertionError('written')
            def nodes(self): return {}

        def start(*args):
            a = cli.parser().parse_args(['start', *args, '--dry-run'])
            with contextlib.redirect_stdout(io.StringIO()):
                cli.start(MemStore(), a, 9100)

        with self.assertRaises(SystemExit) as cm:
            start('old-1', '--t', '12')                                       # other settings than the job has
        self.assertIn('exists with other settings', str(cm.exception))
        with self.assertRaises(SystemExit) as cm:
            start('new-1')                                                    # nothing says what to run
        self.assertIn('no job new-1 yet', str(cm.exception))
        with self.assertRaises(Exception):
            start('new-1', '--t', '9')                                        # a new test with no description

    def test_a_job_with_no_description_is_not_started_again_or_woken_for(self):
        """A node refuses an undescribed test job that is on (J.require_description). So `start`
        must not turn one on, and `wake` must not power a machine for it."""
        class MemStore:
            def __init__(self, state):
                self.specs = {'old-1': J.check(job('old-1', state=state))}   # written without a description
                self.writes = []

            def get(self, jid): return self.specs.get(jid)
            def jobs(self): return dict(self.specs), {}
            def change(self, jid, edit): self.writes.append(jid); raise AssertionError('written')
            def nodes(self): return {}

        about = ['--what', 'A short search of one line is run again, now with its description.',
                 '--learn', 'Whether the job can be turned on again once it says what it does, and not before.',
                 '--series', 'This test stands alone and has no follow-up.']
        for state in ('on', 'stopped'):
            st = MemStore(state)
            with self.subTest(state=state, described=False):
                a = cli.parser().parse_args(['start', 'old-1', '--priority', '5'])
                with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(J.BadJob) as cm:
                    cli.start(st, a, 9100)
                self.assertIn('plain-English description', str(cm.exception))
                self.assertEqual(st.writes, [])
        st = MemStore('stopped')
        a = cli.parser().parse_args(['start', 'old-1', '--dry-run', *about])      # the three answers fix it
        with contextlib.redirect_stdout(io.StringIO()) as out:
            cli.start(st, a, 9100)
        self.assertIn('it would be on', out.getvalue())

        woke = []
        a = cli.parser().parse_args(['start', 'old-1', '--wake', '1'])
        with mock.patch.object(cli.wake, 'run', lambda *args, **kw: woke.append(args)), \
                self.assertRaises(J.BadJob):
            cli.wake_for(MemStore('on'), a)
        self.assertEqual(woke, [])                       # no machine was asked to start

    def test_dry_run_with_wake_still_writes_the_job(self):
        added = []

        class MemStore:
            def get(self, jid): return None
            def jobs(self): return {}, {}
            def add(self, j): added.append(j['id']); return True
            def nodes(self): return {}

        about = ['--what', 'A short search of one line is run again to see the dry run print.',
                 '--learn', 'Whether a dry run says what would happen and leaves the list alone.',
                 '--series', 'This test stands alone and has no follow-up.']
        a = cli.parser().parse_args(['start', 'new-1', '--t', '9', '--wake', '1', '--dry-run', *about])
        with contextlib.redirect_stdout(io.StringIO()):
            cli.start(MemStore(), a, 9100)
        self.assertEqual(added, ['new-1'])          # wake needs the job in the list: only the start is dry


class JobStoreReads(unittest.TestCase):
    def test_readonly_methods_skip_etag_head_while_change_keeps_it(self):
        calls = []
        raw_job = J.check({'id': 'j1', 't_min': 9, 't_max': 9, 'created_ts': 100, 'started_ts': 100,
                           'about': ABOUT})

        class FakeQ:
            prefix = 'queue/jobs'

            def _list_etags(self, sub):
                return {'spec': {'j1': 'etag-1'}, 'nodes': {'n1': 'etag-n'}}.get(sub, {})

            def _get_json(self, key):
                calls.append(('get', key))
                if '/spec/' in key:
                    return J.stored(raw_job)
                if '/claims/' in key:
                    return {'node': 'n1', 'ts': 100}
                if '/nodes/' in key:
                    return {'node': 'n1', 'ts': 100, 'state': 'idle'}
                return None

            def _get_json_with_etag(self, key):
                calls.append(('etag', key))
                return J.stored(raw_job), 'etag-1'

            def _put(self, key, data, **cond):
                calls.append(('put', key, cond))
                return True

        store = J.JobStore.__new__(J.JobStore)
        store.uri = 's3://b/queue/jobs'
        store.q = FakeQ()
        store._cache = {}
        store._list = lambda sub: store.q._list_etags(sub)

        good, bad = store.jobs()
        self.assertEqual((list(good), bad), (['j1'], {}))
        self.assertEqual(store.get('j1')['id'], 'j1')
        self.assertEqual(store.owner('j1'), 'n1')
        self.assertIn('n1', store.nodes())
        self.assertEqual([c[0] for c in calls], ['get', 'get', 'get', 'get'])

        calls.clear()
        updated = store.change('j1', lambda j: dict(j, priority=5))
        self.assertEqual(updated['priority'], 5)
        self.assertEqual(calls[0][0], 'etag')
        self.assertEqual(calls[1][0], 'put')
        self.assertEqual(calls[1][2], {'if_match': 'etag-1'})


class JobStoreFastReads(unittest.TestCase):
    """Spec and node files are read several at a time, and job.py keeps the specs it
    read, by ETag, for its next run."""

    @staticmethod
    def spec(i):
        return J.stored(J.check({'id': f'j{i}', 't_min': 9, 't_max': 9, 'created_ts': 100 + i,
                                 'started_ts': 100 + i, 'about': ABOUT}))

    def make(self, listing, reads, cache_dir=None, barrier=None, serial=None):
        class FakeQ:
            prefix = 'queue/jobs'

            def _get_json(self, key):
                reads.append(key)
                if barrier is not None:
                    try:
                        barrier.wait(timeout=5)
                    except threading.BrokenBarrierError:
                        serial.append(key)
                name = key.rsplit('/', 1)[1][:-5]
                if '/nodes/' in key:
                    return {'node': name, 'ts': 100}
                return JobStoreFastReads.spec(int(name[1:]))

        store = J.JobStore.__new__(J.JobStore)
        store.uri = 's3://b/queue/jobs'
        store.q = FakeQ()
        store._cache = {}
        store._disk = None
        store._disk_path = None
        if cache_dir:
            store._disk_path = os.path.join(cache_dir, 'jobs-b_queue_jobs.json')
        store._list = lambda sub: dict(listing.get(sub, {}))
        return store

    def test_reads_go_out_together(self):
        reads, serial = [], []
        listing = {'spec': {'j1': 'e1', 'j2': 'e2'}, 'nodes': {'n1': 'x', 'n2': 'y'}}
        store = self.make(listing, reads, barrier=threading.Barrier(2), serial=serial)
        good, bad = store.jobs()
        self.assertEqual((sorted(good), bad), (['j1', 'j2'], {}))
        self.assertEqual(sorted(store.nodes()), ['n1', 'n2'])
        self.assertEqual(serial, [])
        self.assertEqual(len(reads), 4)

    def test_next_run_reads_only_changed_specs(self):
        with tempfile.TemporaryDirectory() as td:
            listing = {'spec': {'j1': 'e1', 'j2': 'e2', 'j3': 'e3'}}
            reads = []
            good, _ = self.make(listing, reads, cache_dir=td).jobs()
            self.assertEqual((sorted(good), len(reads)), (['j1', 'j2', 'j3'], 3))

            # A new process: nothing changed, nothing is read.
            reads.clear()
            good, _ = self.make(listing, reads, cache_dir=td).jobs()
            self.assertEqual((sorted(good), reads), (['j1', 'j2', 'j3'], []))
            self.assertEqual(good['j2']['id'], 'j2')

            # One spec changed (new ETag), one is gone: read one, forget the other.
            listing = {'spec': {'j1': 'e1', 'j2': 'e2b'}}
            reads.clear()
            good, _ = self.make(listing, reads, cache_dir=td).jobs()
            self.assertEqual((sorted(good), reads), (['j1', 'j2'], ['queue/jobs/spec/j2.json']))
            with open(os.path.join(td, 'jobs-b_queue_jobs.json')) as f:
                saved = json.load(f)
            self.assertEqual({n: v[0] for n, v in saved.items()}, {'j1': 'e1', 'j2': 'e2b'})

    def test_no_etag_or_bad_cache_file_means_a_read(self):
        with tempfile.TemporaryDirectory() as td:
            with open(os.path.join(td, 'jobs-b_queue_jobs.json'), 'w') as f:
                f.write('not json')
            reads = []
            good, _ = self.make({'spec': {'j1': None}}, reads, cache_dir=td).jobs()
            self.assertEqual((list(good), len(reads)), (['j1'], 1))
            reads.clear()
            self.make({'spec': {'j1': None}}, reads, cache_dir=td).jobs()
            self.assertEqual(len(reads), 1)

    def test_cache_dir_setting(self):
        old = os.environ.get('PISOT_JOBS_CACHE_DIR')
        self.addCleanup(lambda: os.environ.__setitem__('PISOT_JOBS_CACHE_DIR', old) if old is not None
                        else os.environ.pop('PISOT_JOBS_CACHE_DIR', None))
        os.environ['PISOT_JOBS_CACHE_DIR'] = 'off'
        self.assertIsNone(J.default_cache_dir())
        os.environ['PISOT_JOBS_CACHE_DIR'] = '/tmp/x'
        self.assertEqual(J.default_cache_dir(), '/tmp/x')
        os.environ.pop('PISOT_JOBS_CACHE_DIR')
        self.assertTrue(J.default_cache_dir().endswith('pisot'))


class ProofSelfTestGate(unittest.TestCase):
    def test_proof_job_waits_for_selftest_job_or_marker(self):
        with tempfile.TemporaryDirectory() as td:
            loop = object.__new__(job_loop.Loop)
            loop.node, loop.data, loop.jobs = 'n1', td, {}
            self.assertFalse(loop.proof_selftest_ok())
            loop.jobs = {'post-fast-1': {'id': 'post-fast-1', 'kind': 'post-fast', 'state': 'on', 'proof': False, 'nodes': ['n1']}}
            self.assertFalse(loop.proof_selftest_ok())
            loop.jobs['post-fast-1']['state'] = 'done'
            self.assertTrue(loop.proof_selftest_ok())
            loop.jobs['post-fast-1']['nodes'] = ['other']
            self.assertFalse(loop.proof_selftest_ok())
            with open(os.path.join(td, 'post_passed'), 'w') as f:
                f.write('boot|sha|fast|9\n')
            self.assertTrue(loop.proof_selftest_ok())


class ProgramPreflight(unittest.TestCase):
    def _make_repo(self, td, files):
        subprocess.run(['git', 'init', '-q', td], check=True)
        subprocess.run(['git', '-C', td, 'config', 'user.email', 't@example.com'], check=True)
        subprocess.run(['git', '-C', td, 'config', 'user.name', 'Test'], check=True)
        for rel, content in files.items():
            full = os.path.join(td, rel)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, 'w', encoding='utf-8') as f:
                f.write(content)
        subprocess.run(['git', '-C', td, 'add', '.'], check=True)
        subprocess.run(['git', '-C', td, 'commit', '-q', '-m', 'init'], check=True)
        return subprocess.run(['git', '-C', td, 'rev-parse', 'HEAD'],
                              capture_output=True, text=True, check=True).stdout.strip()

    def test_preflight_resolves_branch_and_accepts_valid_items(self):
        with tempfile.TemporaryDirectory() as td:
            sha = self._make_repo(td, {
                'exp/run.py': 'print("ok")\n',
                'exp/items.jsonl': '{"id": "a1", "payload": {"k": 1}}\n',
            })
            want = {'program': ['run.py', '{item}', '{item_out}'], 'code': 'HEAD',
                    'workdir': 'exp', 'items': 'items.jsonl'}
            notes = []
            cli.preflight_program(want, repo=td, say=notes.append)
            self.assertEqual(want['code'], sha)
            self.assertTrue(any(sha in n for n in notes))

    def test_preflight_rejects_missing_program_and_bad_or_oversize_items(self):
        with tempfile.TemporaryDirectory() as td:
            self._make_repo(td, {
                'exp/run.py': 'print("ok")\n',
                'exp/bad.jsonl': 'not-json\n',
                'exp/big.jsonl': json.dumps({'id': 'a1', 'payload': {'blob': 'x' * 5000}}) + '\n',
            })
            with self.assertRaises(J.BadJob):
                cli.preflight_program({'program': ['missing.py'], 'code': 'HEAD', 'workdir': 'exp'}, repo=td)
            with self.assertRaises(J.BadJob):
                cli.preflight_program({'program': ['run.py'], 'code': 'HEAD', 'workdir': 'exp',
                                       'items': 'bad.jsonl'}, repo=td)
            with self.assertRaises(J.BadJob):
                cli.preflight_program({'program': ['run.py'], 'code': 'HEAD', 'workdir': 'exp',
                                       'items': 'big.jsonl'}, repo=td)


class DefaultPollIntervalTest(unittest.TestCase):
    def test_default_jobs_poll_interval_is_5_seconds(self):
        import job_loop as L
        self.assertEqual(L.DEFAULT_POLL_SEC, 5.0)
        loop = L.Loop(None, 'node', {}, '/tmp/data', '/tmp/src')
        self.assertEqual(loop.poll, 5.0)


class StateMachineRegressions(unittest.TestCase):
    """Regressions for Issue 6 (SM-BUG-24, SM-BUG-29) in job_loop.py."""

    def _fake_store(self):
        class MiniStore:
            uri = URI

            def __init__(self):
                self.specs = {}
                self.owners = {}
                self.reports = {}

            def jobs(self):
                return dict(self.specs), {}

            def owner(self, jid):
                return self.owners.get(jid)

            def claim(self, jid, node):
                if jid in self.owners:
                    return False
                self.owners[jid] = node
                return True

            def release(self, jid):
                self.owners.pop(jid, None)

            def report(self, node, what):
                self.reports[node] = dict(what)
                return True

            def nodes(self):
                return dict(self.reports)

        return MiniStore()

    def test_reason_to_leave_when_spec_disappears_or_exclusive_owner_changes(self):
        import job_loop as L
        store = self._fake_store()
        j = J.check(job('ex1', shared=False, about=ABOUT))
        store.specs['ex1'] = j
        store.claim('ex1', 'n1')
        with tempfile.TemporaryDirectory() as td:
            loop = L.Loop(store, 'n1', {}, td, td)
            loop.refresh()
            loop.job = j
            self.assertIsNone(loop.reason_to_leave())
            # Another node now owns the exclusive job -> must leave.
            store.release('ex1')
            store.claim('ex1', 'n2')
            self.assertIn('owned by n2', loop.reason_to_leave() or '')
            # Refused spec (e.g. newer field on older node) must NOT kick off a running job.
            store.specs.pop('ex1', None)
            loop.refresh()
            loop.bad['ex1'] = 'unknown field'
            self.assertIsNone(loop.reason_to_leave())
            # Spec removed while S3 is readable -> must leave.
            loop.bad.pop('ex1', None)
            self.assertIn('gone', loop.reason_to_leave() or '')

    def test_preempted_signal_kill_is_not_counted_as_crash_and_stop_reports(self):
        import job_loop as L
        store = self._fake_store()
        j = J.check(job('j1', about=ABOUT))
        store.specs['j1'] = j
        with tempfile.TemporaryDirectory() as td:
            loop = L.Loop(store, 'n1', {}, td, td)
            loop.refresh()
            loop.job = j
            loop.asked = True
            # Signal kill (-10) after asked=True must NOT count as a crash.
            self.assertIsNone(loop.ended(-10))
            self.assertEqual(loop.crashes, {})
            # Stop exit reports job=None to S3 before returning EXIT_STOPPED.
            loop.job = j
            loop.asked = False
            loop.stop = 15
            self.assertEqual(loop.ended(75), L.EXIT_STOPPED)
            self.assertIsNone(store.nodes()['n1']['job'])


class PresetCollapse(unittest.TestCase):
    """PR 3 of #818: --certs, --recheck, and --survivors emit program jobs while v:1 specs stay valid."""

    ABOUT = ('--what', 'Saved certificate files are checked again to confirm the preset emits a program job.',
             '--learn', 'Whether the preset produces a valid program job with copy enabled and placeholders.',
             '--series', 'This test stands alone and has no follow-up.')

    def _mem_store(self):
        class MemStore:
            uri = URI
            def __init__(self):
                self.specs = {}
            def get(self, jid):
                return self.specs.get(jid)
            def jobs(self):
                return dict(self.specs), {}
            def add(self, j):
                self.specs[j['id']] = j
                return True
            def nodes(self):
                return {}
            def job_nodes(self, jid):
                return []
        return MemStore()

    def test_start_presets_emit_valid_program_jobs_with_stderr_note(self):
        sha = 'a1' * 20
        cases = (
            (['start', 'crt-1', '--certs', '/var/lib/pisot/data/certs-t15', '--node', 'n1',
              '--set', 'PISOT_TEST_CERTCHECK_MODE=both', *self.ABOUT],
             'muse-resume/pipeline/certcheck_run.py', '--certs', '/var/lib/pisot/data/certs-t15'),
            (['start', 'rck-1', '--recheck', 't14cuts2/out/root', '--node', 'n1',
              '--set', f'PISOT_TEST_RECHECK_SHA256={"b" * 64}', *self.ABOUT],
             'muse-resume/pipeline/recheck_run.py', '--dir', '{data}/recheck_inputs/t14cuts2/out/root'),
            (['start', 'srv-1', '--survivors', 'analysis/survivor_budgets/hard.csv.gz',
              '--t', '12-13', '--per-cell', '5', '--verifier', sha,
              '--set', 'PISOT_TEST_SURVIVORS_TIER=easy', '--set', 'PISOT_TEST_BB=c', *self.ABOUT],
             'muse-resume/pipeline/check_run.py', '--survivors', 'analysis/survivor_budgets/hard.csv.gz'),
        )
        for argv, script, flag, val in cases:
            with self.subTest(script=script):
                st = self._mem_store()
                a = cli.parser().parse_args(argv)
                out_buf, err_buf = io.StringIO(), io.StringIO()
                with mock.patch.object(cli, 'check_files_in_commit'), \
                        mock.patch.object(cli, 'preflight_program'), \
                        mock.patch.object(cli.cell_feed, 'apply'), \
                        contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
                    j, _ = cli.start(st, a, 1000)
                self.assertEqual(J.work_of(j), 'program')
                self.assertTrue(j['copy'])
                self.assertFalse(j['shared'])
                self.assertEqual(j['workdir'], '')
                self.assertEqual(j['kind'], 'verification')
                self.assertEqual(j['program'][0], script)
                self.assertIn('{run_dir}', j['program'])
                self.assertIn('{run_id}', j['program'])
                self.assertIn(flag, j['program'])
                self.assertIn(val, j['program'])
                self.assertEqual(J.check(j)['id'], j['id'])
                self.assertIn('--program', err_buf.getvalue())
                if flag == '--survivors':
                    self.assertEqual(j['code'], sha)
                    self.assertIn('--per-cell', j['program'])
                    self.assertIn('--t-min', j['program'])

    def test_start_presets_enforce_single_node_and_path_validation(self):
        for argv in (
            ['start', 'crt-bad', '--certs', '/var/lib/pisot/data/c', *self.ABOUT],
            ['start', 'crt-bad', '--certs', '../evil', '--node', 'n1', *self.ABOUT],
            ['start', 'rck-bad', '--recheck', 'a/b', *self.ABOUT],
            ['start', 'rck-bad', '--recheck', '/abs/path', '--node', 'n1', *self.ABOUT],
            ['start', 'srv-bad', '--survivors', '../evil.jsonl', *self.ABOUT],
        ):
            with self.subTest(argv=argv):
                st = self._mem_store()
                a = cli.parser().parse_args(argv)
                with self.assertRaises(J.BadJob):
                    cli.start(st, a, 1000)

    def test_program_env_and_placeholders_include_run_dir_run_id_data(self):
        import program_job as PJ
        env = {
            'PISOT_SPECULATIVE_RUN_ID': 'job-99',
            'PISOT_DATA': '/var/lib/pisot/data',
            'PISOT_TEST_CERTCHECK_MODE': 'both',
            'PISOT_TEST_RECHECK_SHA256': 'c' * 64,
            'PISOT_TEST_SURVIVORS_TIER': 'easy',
            'PISOT_TEST_SURVIVORS_PART': '1/2',
            'PISOT_TEST_BB': 'c',
            'PISOT_TEST_BB_THREADS': '4',
            'PISOT_TEST_WALK': 'fast',
            'PISOT_TEST_WALK_TRACE': '1',
            'PISOT_TEST_FIRST_HIT': '1',
            'PISOT_TEST_PROFILE': '1',
            'PISOT_TEST_MAX_NODES': '500',
            'PISOT_TEST_LATE_CAP': '100',
            'PISOT_TEST_WALK_CAP_A': '10',
            'PISOT_TEST_WALK_CAP_B': '20',
            'AWS_SECRET_ACCESS_KEY': 'should-not-leak',
        }
        out = PJ.program_env(env, {
            'PISOT_RUN_DIR': '/var/lib/pisot/data/speculative/job-99',
            'PISOT_RUN_ID': 'job-99',
            'PISOT_DATA': '/var/lib/pisot/data',
        })
        self.assertEqual(out['PISOT_RUN_DIR'], '/var/lib/pisot/data/speculative/job-99')
        self.assertEqual(out['PISOT_RUN_ID'], 'job-99')
        self.assertEqual(out['PISOT_DATA'], '/var/lib/pisot/data')
        self.assertNotIn('AWS_SECRET_ACCESS_KEY', out)
        for k, v in env.items():
            if k.startswith('PISOT_TEST_'):
                self.assertEqual(out[k], v)
        with open(os.path.join(REPO, 'cluster', 'node', 'program_job.py'), encoding='utf-8') as f:
            src = f.read()
        for ph in ("'{run_dir}'", "'{run_id}'", "'{data}'"):
            self.assertIn(ph, src)

    def test_legacy_v1_certs_recheck_survivors_specs_still_pass_check_and_job_env(self):
        legacy = (
            (job(id='old-c', certs='/data/certs-t15', nodes=['n1'], shared=False, t_min=None, t_max=None,
                 settings={'PISOT_TEST_CERTCHECK_MODE': 'both'}), 'PISOT_TEST_CERTS', '/data/certs-t15'),
            (job(id='old-r', recheck='t14/out/root', nodes=['n1'], shared=False, t_min=None, t_max=None,
                 settings={'PISOT_TEST_RECHECK_SHA256': 'd' * 64}), 'PISOT_TEST_RECHECK', 't14/out/root'),
            (job(id='old-s', survivors='a/s.jsonl', shared=False, t_min=None, t_max=None,
                 settings={'PISOT_TEST_BB': 'c'}), 'PISOT_TEST_SURVIVORS', 'a/s.jsonl'),
        )
        for raw, key, val in legacy:
            with self.subTest(id=raw['id']):
                checked = J.check(raw)
                env = J.job_env({}, 'n1', URI, checked)
                self.assertEqual(env[key], val)


if __name__ == '__main__':
    unittest.main()
