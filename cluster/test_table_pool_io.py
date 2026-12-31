"""Taking a piece table for a job (cluster/table_pool_io.py) and the node loop's use of it."""
import contextlib
import io
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, 'node'))
import jobs as J  # noqa: E402
import job_loop  # noqa: E402
sys.path.insert(0, os.path.join(HERE, 'ops'))
import table_pool_io as tio  # noqa: E402

A, B = 'pisot-pieces', 'pisot-pieces-2'
TABLES = [(A, 'us-east-1'), (B, 'us-east-2')]
ABOUT = {'what': 'A test of the table pool: a job asks the pool for a piece table in a unit test.',
         'learn': 'Whether the pool gives a table, keeps a hold and makes the next job wait.',
         'series': 'This test stands alone, as part of the unit tests.'}


def job(jid='a', **kw):
    return J.check(dict({'id': jid, 't_min': 9, 't_max': 9, 'created_ts': 1, 'started_ts': 1, 'about': ABOUT}, **kw))


class FakeStore:
    """The parts of JobStore the pool uses: the hold file with an ETag, and `change`."""
    uri = 's3://bucket/queue/jobs'

    def __init__(self, jobs=()):
        self.specs = {j['id']: j for j in jobs}
        self.doc, self.tag = None, 0
        self.fail_next_write = False

    def _read(self, sub, name):
        assert (sub, name) == (tio.SUB, tio.NAME)
        return self.doc, (str(self.tag) if self.doc is not None else None)

    def _write(self, sub, name, obj, **cond):
        if self.fail_next_write:
            self.fail_next_write = False
            return False
        if cond.get('if_none_match') and self.doc is not None:
            return False
        if cond.get('if_match') and cond['if_match'] != str(self.tag):
            return False
        self.doc, self.tag = obj, self.tag + 1
        return True

    def change(self, jid, edit):
        new = edit(self.specs[jid])
        if new is not None:
            self.specs[jid] = J.check(new)
        return self.specs[jid]

    def jobs(self):
        return dict(self.specs), {}

    def nodes(self):
        return {}


def facts(hot=(), dec=None):
    dec = dec or {}
    return {n: {'units': 300 if n in hot else 25, 'decreases_today': dec.get(n, 0), 'last_decrease': 0}
            for n, _ in TABLES}


class Take(unittest.TestCase):
    def pool(self, store, state=None, now=1000.0):
        self.reads = []
        def state_fn():
            self.reads.append(1)
            return state if state is not None else facts()
        return tio.Pool(store, TABLES, state_fn, wall=lambda: now)

    def test_an_auto_job_gets_the_warm_table_and_its_spec_names_it(self):
        j = job('a', table='auto')
        st = FakeStore([j])
        name, why = self.pool(st).take(j, 'n1', st.specs, {})
        self.assertEqual(name, A)
        self.assertEqual(st.specs['a']['table'], A)
        self.assertEqual(st.doc['tables'][A], {'job': 'a', 'node': 'n1', 'at': 1000})
        self.assertIn('warm', why)

    def test_the_next_job_waits_for_the_held_hot_table_unless_expedited(self):
        a, b, c = job('a', table='auto'), job('b', table='auto'), job('c', table='auto', expedite=True)
        st = FakeStore([a, b, c])
        reports = {'n1': {'job': 'a', 'ts': 1000}}
        self.assertEqual(self.pool(st, facts(hot=[A])).take(a, 'n1', st.specs, {})[0], A)
        name, why = self.pool(st, facts(hot=[A])).take(b, 'n2', st.specs, reports)
        self.assertIsNone(name)
        self.assertIn('waits', why)
        self.assertEqual(st.specs['b']['table'], 'auto')                 # nothing was written for it
        self.assertEqual(self.pool(st, facts(hot=[A])).take(c, 'n3', st.specs, reports)[0], B)
        self.assertEqual(st.specs['c']['table'], B)

    def test_a_job_that_finished_frees_its_table_for_reuse(self):
        a, b = job('a', table='auto'), job('b', table='auto')
        st = FakeStore([a, b])
        self.pool(st, facts(hot=[A])).take(a, 'n1', st.specs, {})
        st.specs['a'] = job('a', table=A, state='done')
        self.assertEqual(self.pool(st, facts(hot=[A])).take(b, 'n2', st.specs, {})[0], A)

    def test_a_second_node_joining_a_running_job_gets_its_own_table(self):
        a = job('a', table='auto')
        st = FakeStore([a])
        self.pool(st).take(a, 'n1', st.specs, {})
        joined = st.specs['a']
        reports = {'n1': {'job': 'a', 'ts': 1000}}
        name, _ = self.pool(st, facts(hot=[B])).take(joined, 'n2', st.specs, reports)
        self.assertEqual(name, A)                                        # pinned: not the hot one
        self.assertEqual(st.doc['tables'][A]['node'], 'n2')              # the hold is written again

    def test_a_pinned_job_reads_no_table_state(self):
        a = job('a', table=B)
        st = FakeStore([a])
        self.assertEqual(self.pool(st).take(a, 'n1', st.specs, {})[0], B)
        self.assertEqual(self.reads, [])

    def test_a_proof_run_keeps_its_table_and_a_test_takes_the_other(self):
        p, t = job('p', table='auto', proof=True, queue='s3://bucket/queue/q'), job('t', table='auto')
        st = FakeStore([p, t])
        self.assertEqual(self.pool(st, facts(hot=[A])).take(p, 'n1', st.specs, {})[0], A)
        reports = {'n1': {'job': 'p', 'ts': 1000}}
        self.assertEqual(self.pool(st, facts(hot=[A])).take(t, 'n2', st.specs, reports)[0], B)

    def test_losing_the_conditional_write_makes_the_job_try_again(self):
        a = job('a', table='auto')
        st = FakeStore([a])
        st.fail_next_write = True
        name, why = self.pool(st).take(a, 'n1', st.specs, {})
        self.assertIsNone(name)
        self.assertIn('trying again', why)
        self.assertEqual(st.specs['a']['table'], 'auto')

    def test_an_unreadable_table_is_not_a_guess(self):
        class Boom:
            def describe_table(self, **kw):
                raise OSError('no route')
        with self.assertRaises(tio.PoolUnavailable):
            tio.describe_state(TABLES, lambda region: Boom())

    def test_describe_state_reads_units_and_lowerings(self):
        import datetime
        when = datetime.datetime(2026, 12, 29, 12, 0, tzinfo=datetime.timezone.utc)
        class C:
            def describe_table(self, TableName):
                return {'Table': {'ProvisionedThroughput': {
                    'ReadCapacityUnits': 300, 'WriteCapacityUnits': 300,
                    'NumberOfDecreasesToday': 5, 'LastDecreaseDateTime': when}}}
        got = tio.describe_state(TABLES, lambda region: C())
        self.assertEqual(got[A], {'units': 300, 'decreases_today': 5, 'last_decrease': when.timestamp()})

    def test_a_table_outside_the_pool_is_refused(self):
        a = job('a', table='some-other-table')
        st = FakeStore([a])
        name, why = self.pool(st).take(a, 'n1', st.specs, {})
        self.assertIsNone(name)
        self.assertIn('not in the pool', why)

    def test_running_jobs_come_from_fresh_node_reports(self):
        r = {'n1': {'job': 'a', 'ts': 1000}, 'n2': {'job': 'b', 'ts': 1}, 'n3': {'job': None, 'ts': 1000}}
        self.assertEqual(tio.running_jobs(r, 1100), {'a'})


class Env(unittest.TestCase):
    def test_a_named_table_and_its_region_reach_the_job(self):
        env = J.job_env({}, 'n1', 's3://bucket/queue/jobs', job('a', table=B))
        self.assertEqual((env['PISOT_PIECES_TABLE'], env['PISOT_PIECES_REGION']), (B, 'us-east-2'))

    def test_no_table_or_auto_leaves_the_nodes_own_setting(self):
        for kw in ({}, {'table': 'auto'}):
            env = J.job_env({'PISOT_PIECES_TABLE': 'mine'}, 'n1', 's3://bucket/queue/jobs', job('a', **kw))
            self.assertEqual(env.get('PISOT_PIECES_TABLE'), 'mine')


class NodeLoop(unittest.TestCase):
    class Store(FakeStore):
        def owner(self, jid):
            return None

    def loop(self, jobs, pool):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        self.now = [1000.0]
        x = job_loop.Loop(self.Store(jobs), 'n1', {}, d, d, clock=lambda: self.now[0], pool_factory=lambda: pool)
        x.refresh()
        return x

    class Pool:
        def __init__(self, answer):
            self.answer, self.calls = answer, 0

        def take(self, j, node, jobs, reports):
            self.calls += 1
            return self.answer

    def test_a_job_with_no_table_never_asks_the_pool(self):
        pool = self.Pool((A, 'x'))
        x = self.loop([job('a')], pool)
        job_ = x.best()
        self.assertEqual(job_['id'], 'a')
        self.assertEqual(pool.calls, 0)

    def test_a_waiting_job_is_looked_at_again_later_and_the_report_says_why(self):
        pool = self.Pool((None, 'waits: pisot-pieces is hot'))
        x = self.loop([job('a', table='auto')], pool)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertIsNone(x.take_table(x.jobs['a']))
        self.assertGreater(x.not_before['a'], self.now[0])
        self.assertIsNone(x.best())                                     # held back until then
        self.assertEqual(x.table_wait, {'a': 'waits: pisot-pieces is hot'})

    def test_a_job_that_got_its_table_runs_with_it(self):
        pool = self.Pool((B, 'reuses'))
        x = self.loop([job('a', table='auto')], pool)
        with contextlib.redirect_stdout(io.StringIO()):
            got = x.take_table(x.jobs['a'])
        self.assertEqual(got['table'], B)
        self.assertEqual(J.job_env({}, 'n1', x.store.uri, got)['PISOT_PIECES_TABLE'], B)

    def test_an_unreadable_pool_makes_the_job_wait_without_crashing(self):
        class Broken:
            def take(self, *a):
                raise tio.PoolUnavailable('cannot read table pisot-pieces')
        x = self.loop([job('a', table='auto')], Broken())
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertIsNone(x.take_table(x.jobs['a']))
        self.assertIn('cannot read', x.table_wait['a'])


class Preview(Take):
    def test_a_new_job_previews_the_warm_table_and_writes_nothing(self):
        j = job('a', table='auto')
        st = FakeStore([j])
        name, why, behind = self.pool(st).preview(j, st.specs, {})
        self.assertEqual((name, behind), (A, []))
        self.assertIsNone(st.doc)
        self.assertEqual(st.specs['a']['table'], 'auto')

    def test_a_job_behind_a_held_hot_table_names_the_holder(self):
        a, b = job('a', table='auto'), job('b', table='auto')
        st = FakeStore([a, b])
        self.pool(st, facts(hot=[A])).take(a, 'n1', st.specs, {})
        before = (st.doc, st.tag)
        name, why, behind = self.pool(st, facts(hot=[A])).preview(b, st.specs, {'n1': {'job': 'a', 'ts': 1000}})
        self.assertIsNone(name)
        self.assertEqual(behind, ['a'])
        self.assertEqual((st.doc, st.tag), before)

    def test_a_joining_job_previews_its_own_table(self):
        a = job('a', table='auto')
        st = FakeStore([a])
        self.pool(st).take(a, 'n1', st.specs, {})
        name, _, behind = self.pool(st, facts(hot=[B])).preview(st.specs['a'], st.specs, {'n1': {'job': 'a', 'ts': 1000}})
        self.assertEqual((name, behind), (A, []))


class FakePool:
    def __init__(self, answer=None, error=None):
        self.answer, self.error = answer, error

    def preview(self, job, jobs, reports):
        if self.error:
            raise self.error
        return self.answer


class TableNotes(unittest.TestCase):
    def notes(self, pool, **kw):
        import job as cli
        j = job('a', **kw)
        return cli.table_notes(FakeStore([j]), j, {}, 1000, pool=pool)

    def test_a_job_without_a_table_prints_nothing(self):
        self.assertEqual(self.notes(FakePool(('x', 'y', []))), [])

    def test_a_table_is_named(self):
        self.assertEqual(self.notes(FakePool((A, 'warm', [])), table='auto'),
                         [f'piece table: a node would take {A} now (warm)'])

    def test_a_wait_names_the_run_it_is_behind(self):
        out = self.notes(FakePool((None, 'hot table held', ['x1', 'x2'])), table='auto')
        self.assertEqual(len(out), 1)
        self.assertIn('waits behind x1, x2', out[0])

    def test_a_wait_with_no_holder_still_says_waits(self):
        self.assertIn('piece table: waits (', self.notes(FakePool((None, 'why', [])), table='auto')[0])

    def test_an_error_becomes_a_note(self):
        out = self.notes(FakePool(error=RuntimeError('boom')), table='auto')
        self.assertTrue(out[0].startswith('note: the piece table was not previewed'))



if __name__ == '__main__':
    unittest.main()
