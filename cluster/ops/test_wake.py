"""Tests for cluster/ops/wake.py with fakes: no cloud, no S3, no machine is started."""
import contextlib
import io
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ['PISOT_NO_BEHIND_CHECK'] = '1'      # job.main() must not run git or fetch in these tests
import wake  # noqa: E402
import example_nodes  # noqa: E402  (cluster/ is on the path once wake is imported)

# These tests run job.main: it must never send a real phone notice from a laptop that has cluster files.
os.environ['OPS_NOTIFY'] = '0'


def setUpModule():
    example_nodes.no_real_files(wake.NF, wake.W)      # a laptop's real cluster files must not change an answer

# A job as a node reads it: a test job that is on carries its description (jobs.require_description).
JOB = {'id': 'cut-1', 'nodes': [], 'shared': True, 'state': 'on', 'proof': False,
       'about': {'what': 'A short search is run on a woken node to try out the wake command.',
                 'learn': 'Whether the wake command starts the node for a job that is described.',
                 'series': 'This test stands alone, as part of the unit tests.'}}
GOOD_REPORT = {'idle_poweroff': True, 'grace_sec': 45}


def node(name, **kw):
    c = {'name': name, 'provider': 'aws', 'wake': 'auto', 'node': name, 'state': 'stopped', 'marker': None,
         'report': dict(GOOD_REPORT), 'feed': {'cum_usd': 1.0}, 'budget': 8.0, 'hourly': 0.4}
    c.update(kw)
    return c


@contextlib.contextmanager
def cluster_files(**texts):
    """This computer's cluster files are these and no others: {cluster name: its text}, with `_` for `-`."""
    with tempfile.TemporaryDirectory() as d, mock.patch.object(wake.W, 'clusters_dir', lambda: d):
        for name, text in texts.items():
            with open(os.path.join(d, name.replace('_', '-') + '.env'), 'w', encoding='utf-8') as f:
                f.write(text)
        yield


def oracle(vcpus):
    """The text of a cluster file for an Oracle node of this size."""
    return f'PROVIDER=oci\nOCI_SHAPE=VM.Standard.E4.Flex\nOCI_OCPUS={vcpus // 2}\n'


def verdict(c, job=JOB):
    return wake.judge(c, job)[0]


class NoRealFiles(unittest.TestCase):
    def test_these_tests_do_not_see_this_computers_cluster_files(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {'PISOT_CLUSTERS_DIR': d}):
            with open(os.path.join(d, 'a-real-node.env'), 'w', encoding='utf-8') as f:
                f.write('WAKE=auto\nPISOT_NODE_NAME=a-real-node\n')
            self.assertEqual(wake._list_clusters(None), [])
            self.assertNotIn('a-real-node', wake.node_facts())


class Judge(unittest.TestCase):
    def test_a_ready_node_is_started(self):
        self.assertEqual(verdict(node('a')), 'start')

    def test_the_cluster_file_must_say_auto(self):
        self.assertEqual(verdict(node('a', wake='')), 'skip')

    def test_the_orchestrators_machine_is_never_woken(self):
        # even with WAKE=auto and a good report, with or without its cluster file here, and whatever that file says
        for files in ({}, {'oci_free_micro': 'PROVIDER=oci\n'}, {'oci_free_micro': 'PROVIDER=oci\nPISOT_TAKES_JOBS=yes\n'}):
            with cluster_files(**files):
                self.assertEqual(verdict(node('oci-free-micro')), 'skip')
                self.assertIn('takes no jobs', wake.judge(node('x', node='oci-free-micro'), JOB)[1])
                self.assertEqual(verdict(node('oci-free-micro'), dict(JOB, nodes=['oci-free-micro'])), 'skip')
                self.assertEqual(wake.nodes_that_take_no_jobs(), {'oci-free-micro'})

    def test_a_node_whose_cluster_file_says_it_takes_no_jobs_is_never_woken(self):
        with cluster_files(a='PROVIDER=aws\nPISOT_TAKES_JOBS=no\n', b='PROVIDER=aws\n'):
            self.assertEqual((verdict(node('a')), verdict(node('b'))), ('skip', 'start'))

    def test_this_pcs_own_node_is_never_woken(self):
        self.assertEqual(verdict(node('a', provider='local')), 'skip')

    def test_a_job_limited_to_other_nodes_skips_it(self):
        self.assertEqual(verdict(node('a'), dict(JOB, nodes=['b'])), 'skip')
        self.assertEqual(verdict(node('a'), dict(JOB, nodes=['a'])), 'start')

    def test_running_and_starting_nodes_count_as_up(self):
        self.assertEqual(verdict(node('a', state='running')), 'up')
        self.assertEqual(verdict(node('a', state='pending')), 'up')

    def test_other_states_are_skipped(self):
        self.assertEqual(verdict(node('a', state='stopping')), 'skip')

    def test_a_person_parked_node_stays_off(self):
        m = {'by': 'drew', 'reason': 'stopped by stop.sh'}
        self.assertEqual(verdict(node('a', marker=m)), 'skip')

    def test_a_node_that_parked_itself_for_no_work_may_start(self):
        for why in ('powered itself off: out of work', 'powered itself off: idle', 'powered itself off: job done'):
            self.assertEqual(verdict(node('a', marker={'by': 'node', 'reason': why})), 'start', why)

    def test_a_node_that_parked_itself_for_a_problem_stays_off(self):
        for why in ('powered itself off: budget cap', 'powered itself off: crash loop',
                    'powered itself off: self-test failed'):
            self.assertEqual(verdict(node('a', marker={'by': 'node', 'reason': why})), 'skip', why)

    def test_an_unreadable_marker_means_no(self):
        self.assertEqual(verdict(node('a', marker='unreadable')), 'skip')

    def test_a_node_that_never_reported_or_does_not_power_off_is_skipped(self):
        self.assertEqual(verdict(node('a', report=None)), 'skip')
        self.assertEqual(verdict(node('a', report={'state': 'idle'})), 'skip')           # an older node
        self.assertEqual(verdict(node('a', report={'idle_poweroff': False})), 'skip')    # held

    def test_budget_rules(self):
        self.assertEqual(verdict(node('a', budget=0)), 'skip')
        self.assertEqual(verdict(node('a', budget=40)), 'start')                         # nothing spent
        self.assertEqual(verdict(node('a', budget=40, feed={'cum_usd': 38.0})), 'skip')  # 95% of $40
        self.assertEqual(verdict(node('a', budget=40, feed={'cum_usd': 37.9})), 'start')
        self.assertEqual(verdict(node('a', feed=None)), 'skip')
        self.assertEqual(verdict(node('a', feed={'cum_usd': 7.7})), 'skip')              # 95% of $8
        self.assertEqual(verdict(node('a', feed={'cum_usd': 7.5})), 'start')

    def test_a_big_node_budget_is_judged_on_what_it_has_spent_against_its_budget(self):
        oracle = dict(budget=50.0, feed={'cum_usd': 0.7}, provider='oci', hourly=0.14)
        self.assertEqual(verdict(node('o', **oracle)), 'start')                          # $0.70 spent of $50: go, no --budget needed
        self.assertEqual(verdict(node('o', **oracle), dict(JOB, budget_usd=0.5)), 'start')
        self.assertEqual(verdict(node('o', **oracle), dict(JOB, budget_usd=30)), 'start')
        self.assertEqual(verdict(node('o', **dict(oracle, budget=0))), 'skip')           # budget unset
        self.assertEqual(verdict(node('o', **dict(oracle, feed=None))), 'skip')          # feed unreadable
        self.assertEqual(verdict(node('o', **dict(oracle, feed={'cum_usd': 47.5}))), 'skip')    # 95% of $50
        self.assertEqual(verdict(node('o', **dict(oracle, feed={'cum_usd': 47.4}))), 'start')
        self.assertEqual(verdict(node('o', **dict(oracle, feed={'cum_usd': 48.0})), dict(JOB, budget_usd=0.5)), 'skip')  # a job limit does not lift the budget

    def test_a_job_limit_does_not_raise_what_an_ordinary_node_is_judged_on(self):
        self.assertEqual(verdict(node('a', budget=8.0, feed={'cum_usd': 7.7}), dict(JOB, budget_usd=0.5)), 'skip')
        self.assertEqual(verdict(node('a', budget=40, feed={'cum_usd': 38.5}), dict(JOB, budget_usd=0.5)), 'skip')

    def test_the_nodes_own_budget_is_its_only_limit(self):
        self.assertEqual(verdict(node('o', budget=50.0, feed={'cum_usd': 47.4})), 'start')
        self.assertEqual(verdict(node('o', budget=50.0, feed={'cum_usd': 47.5})), 'skip')    # 95% of $50
        self.assertEqual(verdict(node('o', budget=8.0, feed={'cum_usd': 7.6})), 'skip')      # its own $8
        self.assertEqual(verdict(node('o', budget=0)), 'skip')                               # unset: never unlimited

    def test_the_fleet_total_counts_what_is_left_of_the_budget_or_the_job_limit(self):
        oracle = [node(n, budget=30.0, feed={'cum_usd': 0.7}, hourly=h) for n, h in (('o1', 0.13), ('o2', 0.14))]
        job = dict(JOB, budget_usd=0.5, shared=True)
        got = wake.plan(job, oracle, 2, fleet_spent=440.0)
        self.assertEqual([a for _, a, _ in got], ['start', 'start'])                     # 440 + 0.5 + 0.5: under $450
        none = wake.plan(dict(JOB, shared=True), oracle, 2, fleet_spent=440.0)
        self.assertEqual([a for _, a, _ in none], ['skip', 'skip'])                      # no job limit: $29.30 each is over $450
        open_room = wake.plan(dict(JOB, shared=True), oracle, 2, fleet_spent=300.0)
        self.assertEqual([a for _, a, _ in open_room], ['start', 'start'])               # 300 + 29.3 + 29.3

    def test_at_risk_is_what_is_left_of_the_budget(self):
        c = node('o', budget=30.0)
        self.assertAlmostEqual(wake.at_risk(c, JOB, spent=0.7), 29.3)
        self.assertAlmostEqual(wake.at_risk(c, dict(JOB, budget_usd=0.5), spent=0.7), 0.5)
        self.assertAlmostEqual(wake.at_risk(c, JOB, spent=40.0), 0.0)
        self.assertAlmostEqual(wake.at_risk(node('a', budget=8.0), JOB, spent=2.0), 6.0)

    def test_disk_gb_skips_short_and_older_nodes_and_credits_resumed_growth(self):
        big = dict(JOB, disk_gb=200)            # needs 240 GB
        self.assertEqual(verdict(node('a', report=dict(GOOD_REPORT, disk_free_gb=100)), big), 'skip')
        self.assertEqual(verdict(node('a', state='running', report=dict(GOOD_REPORT, disk_free_gb=100)), big), 'skip')
        self.assertEqual(verdict(node('a', report=dict(GOOD_REPORT)), big), 'skip')      # no disk_free_gb
        self.assertEqual(verdict(node('a', report=dict(GOOD_REPORT, disk_free_gb=240)), big), 'start')
        resuming = dict(GOOD_REPORT, disk_free_gb=100, disk_job_growth_gb={'cut-1': 150})
        self.assertEqual(verdict(node('a', report=resuming), big), 'start')

    def test_owner_and_same_node_as_pin_wake_to_that_node(self):
        self.assertEqual(wake.judge(node('a'), dict(JOB, shared=False), owner='b')[0], 'skip')
        self.assertEqual(wake.judge(node('b'), dict(JOB, shared=False), owner='b')[0], 'start')
        self.assertEqual(wake.judge(node('a', state='running'), dict(JOB, shared=False), owner='b')[0], 'skip')
        aff = dict(JOB, same_node_as='prev-1')
        self.assertEqual(wake.judge(node('a'), aff, allowed_nodes=[])[0], 'skip')
        self.assertEqual(wake.judge(node('a'), aff, allowed_nodes=['b'])[0], 'skip')
        self.assertEqual(wake.judge(node('b'), aff, allowed_nodes=['b'])[0], 'start')


class Plan(unittest.TestCase):
    def actions(self, clusters, wanted, job=JOB, **kw):
        return {n: a for n, a, _ in wake.plan(job, clusters, wanted, **kw)}

    def test_it_starts_no_more_than_asked_for(self):
        cs = [node('a'), node('b'), node('c')]
        got = self.actions(cs, 1)
        self.assertEqual(sorted(k for k, v in got.items() if v == 'start'), ['a'])

    def test_running_nodes_count_toward_the_target(self):
        cs = [node('a', state='running'), node('b'), node('c')]
        got = self.actions(cs, 2)
        self.assertEqual((got['a'], got['b'], got['c']), ('up', 'start', 'skip'))

    def test_starts_as_many_as_asked_for_and_an_alone_job_gets_one(self):
        cs = [node(n) for n in 'abcd']
        self.assertEqual(list(self.actions(cs, 3).values()).count('start'), 3)
        self.assertEqual(list(self.actions(cs, 9).values()).count('start'), 4)
        self.assertEqual(list(self.actions(cs, 9, dict(JOB, shared=False)).values()).count('start'), 1)

    def test_not_more_nodes_than_unfinished_cells(self):
        cs = [node(n) for n in 'abc']
        self.assertEqual(list(self.actions(cs, 2, unfinished=1).values()).count('start'), 1)

    def test_cheapest_node_first_then_by_name(self):
        cs = [node('a', hourly=0.9), node('b', hourly=0.3), node('c', hourly=0.3)]
        self.assertEqual([n for n, a, _ in wake.plan(JOB, cs, 1)][:2], ['b', 'c'])
        self.assertEqual(self.actions(cs, 1)['b'], 'start')

    def test_prefer_fastest_starts_the_node_with_most_cores_then_cheapest(self):
        cs = [node('a', hourly=0.1), node('b', hourly=0.6), node('c', hourly=0.5), node('d', hourly=0.05)]
        with cluster_files(a=oracle(8), b=oracle(32), c=oracle(32)):
            fast = wake.plan(JOB, cs, 1, prefer=wake.FASTEST)
            self.assertEqual([n for n, _, _ in fast], ['c', 'b', 'a', 'd'])      # d: cores unknown, last
            self.assertEqual({n: a for n, a, _ in fast}['c'], 'start')
            cheap = wake.plan(JOB, cs, 1)                                         # the default is unchanged
            self.assertEqual([n for n, _, _ in cheap], ['d', 'a', 'c', 'b'])

    def test_prefer_fastest_still_uses_a_node_that_is_up_and_keeps_the_caps(self):
        with cluster_files(a=oracle(8), b=oracle(32)):
            got = {n: a for n, a, _ in wake.plan(JOB, [node('a', state='running'), node('b')], 1, prefer=wake.FASTEST)}
            self.assertEqual(got, {'b': 'skip', 'a': 'up'})             # one node is wanted and it is already up
            capped = wake.plan(JOB, [node('b')], 1, fleet_spent=445.0, prefer=wake.FASTEST)
            self.assertEqual(capped[0][1], 'skip')                      # the fleet cap still applies

    def test_node_vcpus_reads_the_cluster_file_and_gives_none_when_unknown(self):
        with cluster_files(a=oracle(16), z='PROVIDER=oci\nOCI_OCPUS=many\n'):
            self.assertEqual(wake.node_vcpus(node('a')), 16)
            self.assertIsNone(wake.node_vcpus(node('z')))
            self.assertIsNone(wake.node_vcpus(node('nobody')))
        with cluster_files():
            self.assertIsNone(wake.node_vcpus(node('a')))

    def test_the_fleet_cap_stops_a_start(self):
        got = wake.plan(JOB, [node('a')], 1, fleet_spent=445.0)
        self.assertEqual(got[0][1], 'skip')
        self.assertIn('pass $450', got[0][2])

    def test_a_start_that_takes_the_fleet_past_360_carries_a_warning(self):
        got = wake.plan(JOB, [node('a')], 1, fleet_spent=355.0)
        self.assertEqual(got[0][1], 'start')
        self.assertIn('WARNING', got[0][2])

    def test_running_small_disk_node_does_not_block_waking_a_big_disk_node(self):
        big = dict(JOB, disk_gb=200)
        cs = [node('small', state='running', hourly=0.2, report=dict(GOOD_REPORT, disk_free_gb=50)),
              node('big', state='stopped', hourly=0.6, report=dict(GOOD_REPORT, disk_free_gb=300))]
        got = self.actions(cs, 1, big)
        self.assertEqual((got['small'], got['big']), ('skip', 'start'))

    def test_alone_job_with_owner_wakes_only_its_owner_even_if_dearer(self):
        alone = dict(JOB, shared=False)
        cs = [node('cheap', hourly=0.2), node('owner', hourly=0.8)]
        got = {n: a for n, a, _ in wake.plan(alone, cs, 1, owner='owner')}
        self.assertEqual((got['cheap'], got['owner']), ('skip', 'start'))


class Fakes:
    """ops() and read() stand-ins for run()."""

    def __init__(self, cluster_text, fail=()):
        self.cluster_text, self.started, self.fail, self.calls = cluster_text, [], set(fail), 0

    def ops(self, name, script, dry_run=False, timeout=180):
        self.calls += 1
        if 'start.sh' in script:
            if name in self.fail:
                return 1, ''
            self.started.append(name)
            return 0, ''
        return 0, self.cluster_text.get(name, '')

    def read(self, uri):
        if '/parked/' in uri:
            return 'missing', None
        return 'ok', json.dumps({'cum_usd': 1.0}).encode()


def cluster_text(name='a', wake_flag='auto', provider='aws'):
    return '\n'.join([provider, wake_flag, name, f's3://b/status_{name}.json', '8', '0.40', 'stopped']) + '\n'


class Store:
    def nodes(self):
        return {'a': dict(GOOD_REPORT), 'b': dict(GOOD_REPORT)}


class Run(unittest.TestCase):
    def go(self, fakes, **kw):
        lines = []
        started = wake.run(dict(JOB), Store(), kw.pop('wanted', 1), say=lines.append, ops=fakes.ops,
                           read=fakes.read, names=kw.pop('names', ['a', 'b']), **kw)
        return started, lines

    def fakes(self, **kw):
        return Fakes({'a': cluster_text('a'), 'b': cluster_text('b')}, **kw)

    def test_dry_run_starts_nothing(self):
        f = self.fakes()
        started, lines = self.go(f, dry_run=True)
        self.assertEqual((started, f.started), ([], []))
        self.assertTrue(any('would start' in l for l in lines))

    def test_a_no_at_the_prompt_starts_nothing(self):
        f = self.fakes()
        started, _ = self.go(f, ask=lambda q: 'n')
        self.assertEqual((started, f.started), ([], []))

    def test_yes_starts_the_planned_nodes(self):
        f = self.fakes()
        started, _ = self.go(f, yes=True, wanted=2)
        self.assertEqual(started, ['a', 'b'])
        self.assertEqual(f.started, ['a', 'b'])

    def test_a_failed_start_is_reported_and_the_rest_go_on(self):
        f = self.fakes(fail=['a'])
        started, lines = self.go(f, yes=True, wanted=2)
        self.assertEqual(started, ['b'])
        self.assertTrue(any('could not start' in l for l in lines))

    def test_nothing_ready_says_so(self):
        f = Fakes({'a': cluster_text('a', wake_flag='')})
        started, lines = self.go(f, yes=True, names=['a'])
        self.assertEqual(started, [])
        self.assertIn('nothing to start', lines)

    def test_two_runs_choose_the_same_nodes(self):
        f1, f2 = self.fakes(), self.fakes()
        self.assertEqual(self.go(f1, yes=True)[0], self.go(f2, yes=True)[0])

    def test_run_honours_owner_and_same_node_as_from_store(self):
        class OwnedStore(Store):
            def owner(self, jid):
                return 'b' if jid in ('cut-1', 'prev-1') else None

            def job_nodes(self, jid, reports=None):
                return ['b'] if jid == 'prev-1' else []

        f = self.fakes()
        lines = []
        started = wake.run(dict(JOB, shared=False), OwnedStore(), 1, yes=True, say=lines.append,
                           ops=f.ops, read=f.read, names=['a', 'b'])
        self.assertEqual(started, ['b'])
        f2 = self.fakes()
        started2 = wake.run(dict(JOB, same_node_as='prev-1'), OwnedStore(), 1, yes=True, say=lines.append,
                            ops=f2.ops, read=f2.read, names=['a', 'b'])
        self.assertEqual(started2, ['b'])
        f3 = self.fakes()
        started3 = wake.run(dict(JOB, same_node_as='unrun-1'), OwnedStore(), 1, yes=True, say=lines.append,
                            ops=f3.ops, read=f3.read, names=['a', 'b'])
        self.assertEqual(started3, [])


class LiveBudget(unittest.TestCase):
    class Live(Store):
        def __init__(self, objs, broken=False):
            self.objs, self.broken = objs, broken

        def live_read(self, name):
            if self.broken:
                raise OSError('bucket unreachable')
            return self.objs.get(name), 'tag'

    def go(self, store, text=None):
        fakes = Fakes({'a': text or cluster_text('a')})
        lines = []
        started = wake.run(dict(JOB), store, 1, yes=True, say=lines.append, ops=fakes.ops, read=fakes.read, names=['a'])
        return started, '\n'.join(lines)

    def doc(self, usd):
        return {'v': 1, 'settings': {'PISOT_BUDGET_USD': usd}}

    def test_a_live_budget_replaces_the_cluster_files(self):
        started, out = self.go(self.Live({'node-a': self.doc(1)}))       # the feed says $1.00 spent: 95% of $1 is past
        self.assertEqual(started, [])
        self.assertIn('of its $1.00 cap', out)
        _, out = self.go(self.Live({'node-a': self.doc(90)}))
        self.assertIn('$89.00 of its $90.00 cap left', out)

    def test_nothing_set_or_opted_out_keeps_the_cluster_files(self):
        _, out = self.go(self.Live({}))
        self.assertIn('$7.00 of its $8.00 cap left', out)
        self.assertNotIn('unreadable', out)
        # PISOT_LIVE_SETTINGS=0 is the 13th line the script prints, after the state and the five flex lines
        opted_out = cluster_text('a') + '\n' * 5 + '0\n'
        _, out = self.go(self.Live({'node-a': self.doc(90)}), text=opted_out)
        self.assertIn('$7.00 of its $8.00 cap left', out)

    def test_an_unreachable_bucket_keeps_the_cluster_files_and_says_so(self):
        started, out = self.go(self.Live({}, broken=True))
        self.assertEqual(started, ['a'])
        self.assertIn("live budget unreadable, using the cluster file's $8", out)


class Auto(unittest.TestCase):
    """--wake auto: the system picks the node; no one is asked which."""

    def go(self, texts, **kw):
        f = Fakes(texts)
        lines = []
        started = wake.run(dict(JOB), Store(), wake.AUTO, say=lines.append, ops=f.ops, read=f.read,
                           names=sorted(texts), **kw)
        return started, f, lines

    def texts(self, **states):
        out = {}
        for name, (price, state) in states.items():
            out[name] = cluster_text(name).replace('0.40', price).replace('stopped', state)
        return out

    def test_picks_the_cheapest_node_that_fits_and_says_so(self):
        started, f, lines = self.go(self.texts(a=('0.90', 'stopped'), b=('0.30', 'stopped')), yes=True)
        self.assertEqual((started, f.started), (['b'], ['b']))          # one node, the cheaper
        place = [l for l in lines if l.startswith('placement:')]
        self.assertEqual(len(place), 1)
        self.assertIn('picked b', place[0])
        self.assertIn('$0.30/h', place[0])

    def test_run_reads_the_job_list_so_a_starting_node_with_queued_work_is_skipped(self):
        class Listed(Store):
            def __init__(self, bad=False):
                self.bad = bad

            def jobs(self):
                if self.bad:
                    raise OSError('s3 down')
                return {'old-1': {'id': 'old-1', 'state': 'on', 'nodes': [], 'shared': True, 'watch': None,
                                  'priority': 0, 'created_ts': 1, 'same_node_as': None}}, {}
        for state in ('pending', 'running'):                        # a node that is starting, or up with no job
            texts = self.texts(a=('0.30', state), b=('0.90', 'stopped'))
            f, lines = Fakes(texts), []
            started = wake.run(dict(JOB), Listed(), wake.AUTO, yes=True, say=lines.append, ops=f.ops, read=f.read,
                               names=['a', 'b'])
            self.assertEqual(started, ['b'], state)
            self.assertTrue(any('queued job(s) (old-1)' in l for l in lines), state)
        texts = self.texts(a=('0.30', 'pending'), b=('0.90', 'stopped'))
        f, lines = Fakes(texts), []
        started = wake.run(dict(JOB), Listed(bad=True), wake.AUTO, yes=True, say=lines.append, ops=f.ops,
                           read=f.read, names=['a', 'b'])
        self.assertEqual(started, [])                                          # unreadable: as before, a counts as up
        self.assertTrue(any('could not read the job list' in l for l in lines))

    def test_prefer_fastest_picks_the_bigger_node_and_says_so(self):
        with cluster_files(a=oracle(32), b=oracle(8)):
            started, f, lines = self.go(self.texts(a=('0.90', 'stopped'), b=('0.30', 'stopped')), yes=True,
                                        prefer=wake.FASTEST)
        self.assertEqual((started, f.started), (['a'], ['a']))
        place = [l for l in lines if l.startswith('placement:')]
        self.assertIn('picked a (fastest eligible, 32 vCPU, $0.90/h)', place[0])

    def test_the_approve_command_repeats_prefer_fastest_only_when_set(self):
        def approve(prefer):
            lines = []
            with mock.patch('builtins.input', side_effect=EOFError):
                f = Fakes(self.texts(a=('0.90', 'stopped')))
                wake.run(dict(JOB), Store(), wake.AUTO, say=lines.append, ops=f.ops, read=f.read, names=['a'],
                         ask=input, prefer=prefer)
            return [l for l in lines if l.startswith('not started')][0]
        self.assertIn('--wake auto --yes', approve(wake.CHEAPEST))
        self.assertIn('--wake auto --prefer fastest --yes', approve(wake.FASTEST))

    def test_a_node_that_is_up_already_means_nothing_is_started(self):
        started, f, lines = self.go(self.texts(a=('0.90', 'running'), b=('0.30', 'stopped')), yes=True)
        self.assertEqual((started, f.started), ([], []))
        self.assertIn('placement: a already up and can take it; nothing to power on', lines)

    def test_a_node_that_is_busy_with_another_job_is_not_picked(self):
        busy = {'a': dict(GOOD_REPORT, job='old-1')}
        steps = wake.plan(JOB, [node('a', state='running', hourly=0.9, report=busy['a']), node('b', hourly=0.3)], 1)
        got = {n: (a, why) for n, a, why in steps}
        self.assertEqual(got['a'][0], 'skip')
        self.assertIn('busy with old-1', got['a'][1])
        self.assertEqual(got['b'][0], 'start')                     # the cheaper stopped node is woken instead

    def test_a_running_node_busy_outside_its_service_is_not_offered(self):
        now = time.time()
        feed = {'cum_usd': 1.0, 'updated_ts': now - 30, 'unmanaged': {'state': 'busy', 'cores': 3.5}}
        c = node('a', state='running', feed=feed)
        got = wake.judge(c, JOB)
        self.assertEqual(got[0], 'skip')
        self.assertIn('unmanaged activity (3.5 cores', got[1])
        self.assertEqual(wake.judge(dict(c, state='pending'), JOB)[0], 'skip')       # a node that is starting too
        self.assertEqual(wake.judge(c, dict(JOB, nodes=['a']))[0], 'up')              # --node a: nowhere else to go
        steps = {n: a for n, a, _ in wake.plan(JOB, [c, node('b', hourly=0.9)], 1)}
        self.assertEqual(steps, {'a': 'skip', 'b': 'start'})                          # the next node is woken instead

    def test_unmanaged_busy_ignores_a_feed_that_is_old_idle_unreadable_or_missing(self):
        now = time.time()
        busy = {'state': 'busy', 'cores': 2}
        for feed in (None, 'junk', {'updated_ts': now - 30}, {'updated_ts': now - 30, 'unmanaged': {'state': 'none'}},
                     {'updated_ts': now - 30, 'unmanaged': {'state': 'unknown', 'cores': None}},
                     {'updated_ts': now - 30, 'unmanaged': {'state': 'busy'}},
                     {'updated_ts': now - 3600, 'unmanaged': busy}, {'unmanaged': busy},
                     {'updated_ts': 'x', 'unmanaged': busy}):
            self.assertIsNone(wake.unmanaged_busy(node('a', feed=feed), now), feed)
            if feed is not None:
                self.assertEqual(verdict(node('a', state='running', feed=feed)), 'up')
        self.assertEqual(wake.unmanaged_busy(node('a', feed={'updated_ts': now - 30, 'unmanaged': busy}), now), 2.0)

    def test_a_starting_node_with_a_queued_job_waiting_is_not_offered(self):
        c = node('a', state='pending')
        got = wake.judge(c, JOB, queued={'a': ['old-1', 'old-2']})
        self.assertEqual(got[0], 'skip')
        self.assertIn('starting for 2 queued job(s) (old-1, old-2)', got[1])
        self.assertEqual(wake.judge(c, JOB, queued={'b': ['old-1']})[0], 'up')            # waiting for another node
        self.assertEqual(wake.judge(c, JOB)[0], 'up')                                       # nothing known: as before
        self.assertEqual(wake.judge(c, dict(JOB, nodes=['a']), queued={'a': ['old-1']})[0], 'up')   # pinned here
        idle = wake.judge(node('a', state='running'), JOB, queued={'a': ['old-1']})         # up, no job: it will take it
        self.assertEqual(idle[0], 'skip')
        self.assertIn('about to start work for 1 queued job(s) (old-1)', idle[1])
        mine = node('a', state='running', report=dict(GOOD_REPORT, job=JOB['id']))          # already working on this job
        self.assertEqual(wake.judge(mine, JOB, queued={'a': ['old-1']})[0], 'up')
        steps = {n: a for n, a, _ in wake.plan(JOB, [c, node('b', hourly=0.9)], 1, queued={'a': ['old-1']})}
        self.assertEqual(steps, {'a': 'skip', 'b': 'start'})

    def in_grace(self, **kw):
        """A running node with no job whose report says its grace period ends 30 s from now."""
        return node('a', state='running', report=dict(GOOD_REPORT, grace_until=int(time.time()) + 30, **kw))

    def test_a_node_in_its_grace_period_is_judged_like_a_stopped_node(self):
        c = self.in_grace()
        action, why = wake.judge(c, JOB)
        self.assertEqual(action, 'start')                          # not `up`: it counts as off
        self.assertIn('in its grace period, counted as off', why)
        self.assertIn('$0.40/h', why)

    def test_a_node_in_grace_is_skipped_for_work_it_is_about_to_start_but_not_for_outside_activity(self):
        c = self.in_grace()
        action, why = wake.judge(c, JOB, queued={'a': ['old-1']})
        self.assertEqual(action, 'skip')                  # two jobs placed close together must not land on one grace node
        self.assertIn('about to start work for 1 queued job', why)
        self.assertEqual(wake.judge(c, JOB, queued={'a': ['old-1']}, allowed_nodes=['a'])[0], 'start')   # pinned: nowhere else
        self.assertEqual(wake.judge(c, JOB, queued={'b': ['old-1']})[0], 'start')           # queued for another node
        outside = dict(c, feed={'updated_ts': time.time() - 30, 'unmanaged': {'cores': 2.0}})
        self.assertEqual(wake.judge(outside, JOB)[0], 'start')                              # nor for outside activity

    def test_a_node_in_grace_keeps_the_rules_for_a_stopped_node(self):
        capped = dict(self.in_grace(), feed={'cum_usd': 7.9})                # at 95% of its $8 budget
        self.assertEqual(wake.judge(capped, JOB)[0], 'skip')
        held = self.in_grace()
        held['report'] = dict(held['report'], idle_poweroff=False)
        self.assertEqual(wake.judge(held, JOB)[0], 'skip')                   # a node that stays up is not "off"
        parked = dict(self.in_grace(), marker={'reason': 'stopped by stop.sh', 'by': 'person'})
        self.assertEqual(wake.judge(parked, JOB)[0], 'skip')
        self.assertEqual(wake.judge(dict(self.in_grace(), wake='off'), JOB)[0], 'skip')
        self.assertEqual(wake.judge(self.in_grace(), dict(JOB, nodes=['b']))[0], 'skip')

    def test_a_deadline_that_has_passed_or_a_job_is_not_grace(self):
        late = node('a', state='running', report=dict(GOOD_REPORT, grace_until=int(time.time()) - 600))
        self.assertEqual(wake.judge(late, JOB)[0], 'up')                     # the report is old: as before
        busy = self.in_grace(job='old-1')
        self.assertEqual(wake.judge(busy, JOB)[0], 'skip')
        self.assertIn('busy with old-1', wake.judge(busy, JOB)[1])
        paused = node('a', state='running', report=dict(GOOD_REPORT, grace_stay=True))
        self.assertEqual(wake.judge(paused, JOB)[0], 'up')                   # a stay_up file: it stays up, it is not going off
        self.assertFalse(wake.in_grace(node('a', state='stopped', report=dict(GOOD_REPORT, grace_until=time.time() + 30))))

    def test_a_node_that_has_just_passed_its_deadline_is_powering_off_not_up(self):
        for ago in (1, 40):
            c = node('a', state='running', report=dict(GOOD_REPORT, grace_until=int(time.time()) - ago))
            action, why = wake.judge(c, JOB)
            self.assertEqual(action, 'skip', ago)
            self.assertIn('powering off', why)
        feed = node('a', state='running', report=GOOD_REPORT, feed={'powering_off': True})
        self.assertEqual(wake.judge(feed, JOB)[0], 'skip')
        self.assertEqual(wake.judge(node('a', state='running', report=GOOD_REPORT), JOB)[0], 'up')   # idle, no deadline
        busy = node('a', state='running', report=dict(GOOD_REPORT, job='old-1', grace_until=int(time.time()) - 1))
        self.assertNotIn('powering off', wake.judge(busy, JOB)[1])           # a job wins over a leftover deadline

    def test_a_node_in_grace_is_ordered_by_price_with_the_stopped_ones(self):
        cheap_off = node('b', hourly=0.2)
        steps = wake.plan(JOB, [dict(self.in_grace(), hourly=0.9), cheap_off], 1)
        self.assertEqual([(n, a) for n, a, _ in steps], [('b', 'start'), ('a', 'skip')])
        steps = wake.plan(JOB, [dict(self.in_grace(), hourly=0.1), node('b', hourly=0.2)], 1)
        self.assertEqual([(n, a) for n, a, _ in steps], [('a', 'start'), ('b', 'skip')])    # cheapest wins, grace or not

    def test_the_placement_line_says_a_pick_is_in_grace(self):
        c = dict(self.in_grace(), hourly=0.1)
        steps = wake.plan(JOB, [c], 1)
        self.assertIn('picked a (cheapest eligible, $0.10/h, in its grace period, counted as off)',
                      wake.placement_line(steps, [c], ['a']))
        off = node('a')
        self.assertNotIn('grace', wake.placement_line(wake.plan(JOB, [off], 1), [off], ['a']))

    def test_which_queued_jobs_wait_for_a_starting_node(self):
        def j(i, **kw):
            return dict({'id': i, 'state': 'on', 'nodes': [], 'shared': True, 'watch': None, 'priority': 0,
                         'created_ts': 1, 'same_node_as': None}, **kw)
        now = 10000.0
        jobs = {x['id']: x for x in (
            j('cut-1'),                                   # the job being placed: never counts
            j('wait-1'), j('stopped-1', state='stopped'), j('done-1', state='done'), j('watch-1', watch='u'),
            j('taken-1'), j('given-1'), j('disk-1'), j('bad-1'), j('other-1', nodes=['b']), j('mine-1', nodes=['a']))}
        reports = {'x': {'job': 'taken-1', 'ts': now - 60},                 # a node is working on it
                   'a': {'given_up': {'given-1': 'no'}, 'skipped_disk': {'disk-1': 'x'}, 'refused': {'bad-1': 'x'}}}
        got = wake.queued_for_nodes(JOB, jobs, reports, ['a', 'b'], now=now)
        self.assertEqual(sorted(got['a']), ['mine-1', 'wait-1'])
        self.assertEqual(sorted(got['b']), ['bad-1', 'disk-1', 'given-1', 'other-1', 'wait-1'])   # a alone gave up, skipped or refused them
        old = {'x': {'job': 'taken-1', 'ts': now - 5000}}                    # a report that old says nothing
        self.assertIn('taken-1', wake.queued_for_nodes(JOB, jobs, old, ['a'], now=now)['a'])

        class Owned:
            def owner(self, jid):
                return 'b' if jid == 'alone-1' else None

            def job_nodes(self, jid, reports=None):
                return ['b'] if jid == 'run-1' else []
        more = {'alone-1': j('alone-1', shared=False), 'follow-1': j('follow-1', same_node_as='run-1')}
        got = wake.queued_for_nodes(JOB, more, {}, ['a', 'b'], store=Owned(), now=now)
        self.assertEqual(got, {'b': ['alone-1', 'follow-1']})               # an owned or follow-up job waits for its node only

    def test_a_running_node_with_no_job_or_with_this_job_is_still_up(self):
        self.assertEqual(verdict(node('a', state='running', report=dict(GOOD_REPORT, job=None))), 'up')
        self.assertEqual(verdict(node('a', state='running', report=dict(GOOD_REPORT, job=JOB['id']))), 'up')

    def test_a_job_pinned_to_a_busy_node_still_counts_it_as_up(self):
        rep = dict(GOOD_REPORT, job='old-1')
        c = node('a', state='running', report=rep)
        self.assertEqual(verdict(c, dict(JOB, nodes=['a'])), 'up')                       # --node a
        self.assertEqual(wake.judge(c, dict(JOB, shared=False), owner='a')[0], 'up')    # an --alone job's owner
        self.assertEqual(wake.judge(c, dict(JOB), allowed_nodes=['a'])[0], 'up')         # --same-node-as

    def test_a_node_that_is_only_starting_is_not_called_busy_from_an_old_report(self):
        self.assertEqual(verdict(node('a', state='pending', report=dict(GOOD_REPORT, job='old-1'))), 'up')

    def test_no_node_that_fits_says_so(self):
        started, _, lines = self.go({'a': cluster_text('a', wake_flag='')}, yes=True)
        self.assertEqual(started, [])
        self.assertTrue(any(l.startswith('placement: no node can take it') for l in lines))

    def test_nobody_to_ask_holds_the_pick_and_gives_the_approving_command(self):
        def no_stdin(prompt):
            raise EOFError
        started, f, lines = self.go(self.texts(a=('0.40', 'stopped')), ask=no_stdin)
        self.assertEqual((started, f.started), ([], []))
        held = [l for l in lines if l.startswith('not started: no one to ask here')]
        self.assertEqual(len(held), 1)
        self.assertIn('job.py wake cut-1 --wake auto --yes', held[0])

    def test_the_only_question_is_about_money_not_about_the_node(self):
        asked = []
        self.go(self.texts(a=('0.40', 'stopped')), ask=lambda q: asked.append(q) or 'n')
        self.assertEqual(len(asked), 1)
        self.assertIn('costs money', asked[0])
        self.assertNotIn('which', asked[0].lower())

    def test_a_dry_run_asks_nothing_and_starts_nothing(self):
        def boom(prompt):
            raise AssertionError('asked')
        started, f, lines = self.go(self.texts(a=('0.40', 'stopped')), dry_run=True, ask=boom)
        self.assertEqual((started, f.started), ([], []))
        self.assertTrue(any('would start a' in l for l in lines))


class Commands(unittest.TestCase):
    def test_wake_accepts_a_number_or_auto_and_nothing_else(self):
        self.assertEqual(wake.count_arg('2'), 2)
        self.assertEqual(wake.count_arg('auto'), 'auto')
        import argparse
        for bad in ('0', '-1', 'two', ''):
            with self.assertRaises(argparse.ArgumentTypeError):
                wake.count_arg(bad)

    def test_wake_auto_parses_on_start_wake_and_evaluate(self):
        import job
        a = job.parser().parse_args(['start', 'x', '--t', '9', '--wake', 'auto'])
        self.assertEqual(a.wake, 'auto')
        self.assertEqual(job.parser().parse_args(['wake', 'x', '--wake', 'auto']).wake, 'auto')
        import evaluate
        self.assertEqual(evaluate.wake_count('auto'), 'auto')

    def test_prefer_parses_on_start_wake_and_evaluate_and_defaults_to_cheapest(self):
        import argparse
        import job
        import evaluate
        self.assertEqual(job.parser().parse_args(['start', 'x', '--t', '9']).prefer, 'cheapest')
        self.assertEqual(job.parser().parse_args(['start', 'x', '--t', '9', '--prefer', 'fastest']).prefer, 'fastest')
        self.assertEqual(job.parser().parse_args(['wake', 'x', '--prefer', 'fastest']).prefer, 'fastest')
        self.assertEqual(job.parser().parse_args(['wake', 'x']).prefer, 'cheapest')
        with self.assertRaises(argparse.ArgumentTypeError):
            wake.count_prefer('cheap')
        import job as jobcmd
        for extra, want in (([], None), (['--prefer', 'fastest'], 'fastest')):
            with mock.patch.object(jobcmd, 'main', return_value=0) as m:
                evaluate.main(['run', 'e-1', '--searcher', 'enum_q.c', '--cells', 'B10.1.4', '--what', 'w',
                               '--learn', 'l', '--series', 's', '--wake', 'auto'] + extra)
            argv = m.call_args[0][0]
            self.assertEqual(argv[argv.index('--prefer') + 1] if '--prefer' in argv else None, want)

    def test_start_without_wake_never_touches_the_cloud(self):
        import job
        called = []
        real = job.wake_for
        job.wake_for = lambda *a: called.append(a)
        try:
            args = job.parser().parse_args(['start', 'x', '--t', '9'])
            self.assertIsNone(args.wake)
        finally:
            job.wake_for = real
        self.assertEqual(called, [])

    def test_wake_flags_parse(self):
        import job
        a = job.parser().parse_args(['start', 'x', '--t', '9', '--wake', '2', '--dry-run'])
        self.assertEqual((a.wake, a.dry_run), (2, True))
        a = job.parser().parse_args(['wake', 'x'])
        self.assertEqual(a.wake, 1)

    def test_gather_preserves_order_and_skips_non_wake_checks(self):
        reads, scripts = [], {}

        def ops(name, script, dry_run=False, timeout=180):
            scripts[name] = script
            if name == 'loc':
                return 0, cluster_text('loc', wake_flag='auto', provider='local')
            if name == 'noauto':
                return 0, cluster_text('noauto', wake_flag='', provider='aws')
            return 0, cluster_text(name, wake_flag='auto', provider='aws')

        def read(uri):
            reads.append(uri)
            if '/parked/' in uri:
                return 'missing', None
            return 'ok', json.dumps({'cum_usd': 1.5}).encode()

        got = wake.gather(['z', 'loc', 'noauto', 'a'], {}, ops=ops, read=read)
        self.assertEqual([c['name'] for c in got], ['z', 'loc', 'noauto', 'a'])
        self.assertIn('if [ "$PROVIDER" != local ] && [ "${WAKE:-}" = auto ]; then node_state', scripts['a'])
        self.assertIn('s3://b/parked/z.json', reads)
        self.assertIn('s3://b/parked/a.json', reads)
        self.assertNotIn('s3://b/parked/loc.json', reads)
        self.assertNotIn('s3://b/parked/noauto.json', reads)
        # Fleet spend feed is still fetched for non-WAKE=auto cloud nodes.
        self.assertIn('s3://b/status_noauto.json', reads)
        self.assertNotIn('s3://b/status_loc.json', reads)

    def test_wake_for_reuses_job_and_reports(self):
        import job
        called = {'get': 0, 'nodes': 0}

        class SpyStore:
            def get(self, jid):
                called['get'] += 1
                return dict(JOB)

            def nodes(self):
                called['nodes'] += 1
                return {'a': dict(GOOD_REPORT)}

        seen = {}
        real_run, real_prefetch = wake.run, wake.Prefetch
        wake.run = lambda j, s, w, **kw: seen.update(job=j, reports=kw.get('reports'))
        try:
            j = dict(JOB, watch=None)
            a = job.parser().parse_args(['start', 'cut-1', '--t', '9', '--wake', '1'])
            job.wake_for(SpyStore(), a, job=j, reports={'a': dict(GOOD_REPORT)})
        finally:
            wake.run = real_run
        self.assertEqual(called, {'get': 0, 'nodes': 0})
        self.assertEqual(seen['reports'], {'a': dict(GOOD_REPORT)})


class Rules(unittest.TestCase):
    """The agent rules must not tell anyone to ask Drew which node; they must point at the system's pick."""
    REPO = os.path.dirname(os.path.dirname(HERE))

    def text(self, rel):
        with open(os.path.join(self.REPO, rel), encoding='utf-8') as f:
            return f.read()

    def test_no_rule_asks_for_a_choice_of_node(self):
        old_wordings = ('available nodes with live state', 'List every node that could take the work',
                        '**Available nodes.**', 'wait for his choice', 'Drew\'s choice approves that one test',
                        'let Drew choose before launching')
        for rel in ('AGENTS.md', 'docs/TEST_RUNS.md', 'docs/CONTROL_SUMMARY.md'):
            body = self.text(rel)
            for words in old_wordings:
                self.assertNotIn(words, body, f'{rel} again asks for a choice of node: "{words}"')

    def test_the_rules_point_at_the_pick_and_the_flags_exist(self):
        agents, runs, jobs = self.text('AGENTS.md'), self.text('docs/TEST_RUNS.md'), self.text('docs/JOBS.md')
        self.assertIn('NODE-PLACEMENT', agents)
        for name, body in (('AGENTS.md', agents), ('docs/TEST_RUNS.md', runs), ('docs/JOBS.md', jobs)):
            self.assertIn('job.py where', body, f'{name} does not say how to find the node that holds a job\'s data')
        for flag in ('--pick-only', '--wake auto'):
            for name, body in (('AGENTS.md', agents), ('docs/TEST_RUNS.md', runs), ('docs/JOBS.md', jobs)):
                self.assertIn(flag, body, f'{name} does not mention {flag}')
        import job
        self.assertTrue(job.parser().parse_args(['start', 'x', '--t', '9', '--pick-only']).pick_only)


class PickOnly(unittest.TestCase):
    """job.py start --pick-only: say which node the system would pick, without queueing the job."""

    def run_main(self, extra, configured=('a',)):
        import contextlib
        import io
        import job
        added, started = [], []

        class FakeStore:
            def __init__(self, *a, **k):
                pass

            def get(self, jid):
                return None

            def jobs(self):
                return {}, []

            def nodes(self):
                return {'a': dict(GOOD_REPORT, ts=time.time())}

            def owner(self, jid):
                return None

            def add(self, j):
                added.append(j)
                return True

        def ops(name, script, dry_run=False, timeout=180):
            if 'start.sh' in script:
                started.append(name)
                return 0, ''
            return 0, cluster_text(name)

        def read(uri):
            return ('missing', None) if '/parked/' in uri else ('ok', json.dumps({'cum_usd': 1.0}).encode())

        real_prefetch = wake.Prefetch
        self.told = []      # every phone notice job.py would send; the stub sends nothing
        argv = ['--jobs', 's3://b/queue/jobs', 'start', 'pick-1', '--t', '9', '--kind', 'smoke', '--by', 'Drew',
                '--what', 'A short search of one small line, to see which machine the system chooses for it.',
                '--learn', 'Whether the system finds a machine on its own, so that no one has to be asked.',
                '--series', 'This test stands alone, apart from any larger comparison.', *extra]
        out = io.StringIO()
        with mock.patch.object(job.J, 'JobStore', FakeStore), \
                mock.patch.object(job, 'tell', lambda *a, **k: self.told.append(a)), \
                mock.patch.object(wake, 'start_node', lambda name, ops=None: started.append(name) or True), \
                mock.patch.object(wake, 'Prefetch', lambda: real_prefetch(configured, ops, read)):
            with contextlib.redirect_stdout(out):
                code = job.main(argv)
        return code, out.getvalue(), added, started

    def test_pick_only_sends_no_phone_notice(self):
        """A preview changes nothing, so it must not buzz a phone or use up the notice service's rate limit."""
        self.run_main(['--pick-only'])
        self.assertEqual(self.told, [])

    def test_a_real_start_still_sends_its_notice(self):
        self.run_main(['--wake', 'auto', '--yes'])
        self.assertEqual([t[:2] for t in self.told], [('start', 'pick-1')])

    def test_pick_only_names_the_pick_and_writes_and_starts_nothing(self):
        code, out, added, started = self.run_main(['--pick-only'])
        self.assertEqual(code, 0)
        self.assertEqual((added, started), ([], []))
        self.assertIn('dry run, nothing written', out)
        self.assertIn('placement: no node is up that can take it; picked a', out)
        self.assertIn('dry run: would start a', out)
        self.assertIn('guarded rate', out)
        self.assertNotIn('wake: job is in the list', out)

    def test_pick_only_reports_no_cluster_configuration_as_unavailable(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code, _, added, started = self.run_main(['--pick-only'], configured=())
        self.assertEqual((code, added, started), (2, [], []))
        self.assertIn('no cluster files found', err.getvalue())

    def test_the_same_job_with_wake_auto_and_yes_does_queue_and_start(self):
        code, out, added, started = self.run_main(['--wake', 'auto', '--yes'])
        self.assertEqual(code, 0)
        self.assertEqual([j['id'] for j in added], ['pick-1'])
        self.assertEqual(started, ['a'])
        self.assertIn('placement:', out)


class Parallel(unittest.TestCase):
    """job.py start --wake: the cloud reads overlap the job write; the start waits for the write."""

    def run_main(self, fail=(), start_fails=False, env=None, argv_extra=()):
        import job
        t0 = time.time()
        events = []
        mark = lambda what: events.append((what, round(time.time() - t0, 2)))
        text = {'a': cluster_text('a')}

        def ops(name, script, dry_run=False, timeout=180):
            if 'start.sh' in script:
                mark('start-asked')
                time.sleep(0.2)
                return (1, '') if fail else (0, '')
            mark('facts-begin')
            time.sleep(0.4)                 # the slow cloud reads
            return 0, text.get(name, '')

        def read(uri):
            return ('missing', None) if '/parked/' in uri else ('ok', json.dumps({'cum_usd': 1.0}).encode())

        def slow_start(store, a, now):
            time.sleep(0.5)                 # the slow job-list reading and writing
            mark('job-written')
            if start_fails:
                sys.exit('error: could not add x: S3 refused the write, or the id was just taken')
            return dict(JOB, watch=None), {'a': dict(GOOD_REPORT)}

        real_run, real_prefetch = wake.run, wake.Prefetch
        with mock.patch.object(job, 'start', slow_start), mock.patch.object(job.J, 'JobStore', lambda *a, **k: object()), \
                mock.patch.object(wake, 'Prefetch', lambda: real_prefetch(['a'], ops, read)), \
                mock.patch.object(wake, 'run', lambda *a, **kw: real_run(*a, ops=ops, read=read, names=['a'], **kw)), \
                mock.patch.dict(os.environ, env or {}):
            import io
            import contextlib
            out, code = io.StringIO(), 0
            with contextlib.redirect_stdout(out):
                try:
                    code = job.main(['--jobs', 's3://b/queue/jobs', 'start', 'x', '--t', '9', '--wake', '1', '--yes', *argv_extra])
                except SystemExit as e:
                    code = e.code
        return events, out.getvalue(), code, time.time() - t0

    def test_cloud_reads_begin_before_the_job_write_ends_and_the_start_follows_it(self):
        events, out, code, took = self.run_main()
        at = dict(events)
        self.assertEqual(code, 0)
        self.assertLess(at['facts-begin'], at['job-written'])      # overlapped
        self.assertLessEqual(at['job-written'], at['start-asked'])  # never before the job exists
        self.assertLess(took, 0.5 + 0.4 + 0.2 + 0.25)             # one 0.4 s read hidden inside the 0.5 s write
        self.assertIn('wake: cloud facts took', out)
        self.assertIn('wake: launching the start', out)
        self.assertIn('wake: start asked for in', out)
        self.assertIn('a: starting', out)

    def test_the_opt_out_goes_back_to_one_step_after_the_other(self):
        events, out, code, took = self.run_main(env={'PISOT_WAKE_PARALLEL': '0'})
        at = dict(events)
        self.assertGreaterEqual(at['facts-begin'], at['job-written'])
        self.assertNotIn('wake: cloud facts took', out)
        self.assertIn('a: starting', out)

    def test_a_start_the_cloud_refuses_is_reported_as_before(self):
        events, out, code, _ = self.run_main(fail=True)
        self.assertIn('a: could not start it; run the command again to try another node', out)
        self.assertNotIn('a: starting', out)
        self.assertEqual(code, 0)       # same as before this change: the command itself ends 0

    def test_a_refused_job_write_starts_nothing_and_still_exits_with_the_error(self):
        events, out, code, _ = self.run_main(start_fails=True)
        self.assertEqual(code, 'error: could not add x: S3 refused the write, or the id was just taken')
        self.assertNotIn('start-asked', dict(events))

    def test_a_watched_program_gets_no_prefetch(self):
        import job
        with mock.patch.object(wake, 'Prefetch', side_effect=AssertionError('prefetch')):
            with self.assertRaises(SystemExit) as cm:
                job.main(['--jobs', 's3://b/queue/jobs', 'start', 'x', '--watch-unit', 'u@*.service', '--wake', '1'])
        self.assertIn('--watch-unit', str(cm.exception.code))
        self.assertIn('removed (#818)', str(cm.exception.code))

    def test_a_failing_prefetch_surfaces_like_the_old_read(self):
        def boom(name, script, dry_run=False, timeout=180):
            raise OSError('no bash')
        p = wake.Prefetch(['a'], boom, lambda u: ('missing', None))
        with self.assertRaises(OSError):
            p.result()

    def test_two_starts_are_asked_for_together(self):
        text = {'a': cluster_text('a'), 'b': cluster_text('b')}
        asked = []

        def ops(name, script, dry_run=False, timeout=180):
            if 'start.sh' in script:
                asked.append(time.time())
                time.sleep(0.3)
                return 0, ''
            return 0, text[name]

        class S(Store):
            pass
        t = time.time()
        started = wake.run(dict(JOB), S(), 2, yes=True, say=lambda l: None, ops=ops,
                           read=lambda u: ('missing', None) if '/parked/' in u else ('ok', b'{"cum_usd": 1}'),
                           names=['a', 'b'])
        self.assertEqual(started, ['a', 'b'])
        self.assertLess(asked[1] - asked[0], 0.15)
        self.assertLess(time.time() - t, 0.55)


class Fleet(unittest.TestCase):
    def test_fleet_snapshot_and_format_cover_cloud_and_local_nodes(self):
        def ops(name, script, dry_run=False, timeout=180):
            if name == 'local-pc':
                return 0, 'local\n\nlocal-pc\n\n0\n0\n2\nstopped\n'
            return 0, f'aws\nauto\n{name}\ns3://b/status_{name}.json\n20\n0.50\n32\nrunning\n'

        def read(uri):
            return 'ok', json.dumps({'cum_usd': 4.25}).encode()

        reports = {'aws-e2': {'job': 'cut-1', 'disk_free_gb': 65, 'disk_total_gb': 100}}
        rows = wake.fleet_snapshot(reports=reports, ops=ops, read=read, names=['aws-e2', 'local-pc'])
        self.assertEqual([r['node'] for r in rows], ['local-pc', 'aws-e2'])
        self.assertEqual(rows[1]['remaining_usd'], 15.75)
        self.assertEqual(rows[1]['job'], 'cut-1')
        text = wake.format_fleet(rows)
        self.assertIn('local-pc', text)
        self.assertIn('aws-e2', text)
        self.assertIn('$4.25 of $20', text)                  # what it SPENT against its budget, not what is left
        self.assertNotIn('$15.75', text)
        self.assertIn('65/100G', text)

    def test_fleet_table_never_shows_remaining_budget_as_spend(self):
        """An Oracle node ($90 budget) that spent $0.46 once printed as '$89.54/90' and read as $89.54 spent."""
        row = dict(cluster='oci-s3-ad1', node='oci-s3-ad1', provider='oci', state='stopped', availability='STOPPED_MANUAL',
                   workers=6, cpu_pct=None, hourly_usd=0.129, budget_usd=90.0, spent_usd=0.46, remaining_usd=89.54,
                   wake='off', job=None, disk_free_gb=40, disk_total_gb=47, source='status_fleet')
        text = wake.format_fleet([row])
        self.assertIn('$0.46 of $90', text)
        self.assertNotIn('89.54', text)


class FleetSilence(unittest.TestCase):
    def rows(self, ts_by_node):
        def ops(name, script, dry_run=False, timeout=180):
            prov = 'local' if name == 'pc' else 'oci'
            return 0, f'{prov}\nauto\n{name}\ns3://b/s_{name}.json\n0\n0.1\n4\nrunning\n'
        now = time.time()
        reports = {n: {'ts': now - age} for n, age in ts_by_node.items()}
        return wake.fleet_snapshot(reports=reports, ops=ops, read=lambda u: ('missing', None), names=list(ts_by_node))

    def test_a_running_node_silent_for_hours_is_called_out(self):
        text = wake.format_fleet(self.rows({'quiet': 6 * 3600}))
        self.assertIn('quiet: the cloud says running, but it has not reported to the job list for 6.0 h', text)

    def test_a_node_that_reported_lately_gets_no_note(self):
        self.assertNotIn('has not reported', wake.format_fleet(self.rows({'fresh': 120})))

    def test_a_node_that_never_reported_or_is_local_gets_no_note(self):
        self.assertNotIn('has not reported', wake.format_fleet(self.rows({'pc': 6 * 3600})))
        rows = self.rows({'new': 0})
        rows[0]['report_age_sec'] = None
        self.assertNotIn('has not reported', wake.format_fleet(rows))

    def test_a_stopped_node_is_not_called_silent(self):
        rows = self.rows({'quiet': 6 * 3600})
        rows[0]['state'] = 'stopped'
        self.assertNotIn('has not reported', wake.format_fleet(rows))


class FleetFromOrchestrator(unittest.TestCase):
    FEED = {'updated_ts': 1000, 'nodes': [
        {'name': 'aws-e2', 'mode': 'watch', 'provider': 'aws', 'state': 'stopped', 'spend_usd': 18.371,
         'hold': 'powered itself off: out of work'},
        {'name': 'oci-x', 'mode': 'watch', 'provider': 'oci', 'state': 'running', 'spend_usd': 0.2, 'hold': None}]}

    def rows(self, **kw):
        args = dict(read=lambda u: ('ok', json.dumps(self.FEED).encode()), now=1025)
        args.update(kw)
        with cluster_files(aws_e2='PROVIDER=aws\nAWS_INSTANCE_TYPE=c7i.8xlarge\nPISOT_HOURLY_USD=0.5\n'):
            return wake.orchestrator_fleet('s3://b/status_orchestrator.json', reports={'aws-e2': {'job': 'j1', 'disk_free_gb': 40, 'disk_total_gb': 50}}, **args)

    def test_rows_carry_state_spend_cores_and_reports(self):
        rows = {r['node']: r for r in self.rows()}
        self.assertEqual(rows['aws-e2']['state'], 'stopped')
        self.assertEqual(rows['aws-e2']['workers'], 32)
        self.assertEqual(rows['aws-e2']['hourly_usd'], 0.5)
        self.assertEqual(rows['aws-e2']['spent_usd'], 18.37)
        self.assertEqual(rows['aws-e2']['job'], 'j1')
        self.assertEqual(rows['aws-e2']['feed_age_sec'], 25)
        self.assertIsNone(rows['oci-x']['workers'])

    def test_format_says_where_the_state_came_from(self):
        text = wake.format_fleet(self.rows())
        self.assertIn("orchestrator's feed, 25 s old", text)
        self.assertIn('$18.37 used', text)
        self.assertIn('aws-e2: powered itself off: out of work', text)

    def test_unreadable_feed_or_no_address_gives_no_rows(self):
        self.assertEqual(self.rows(read=lambda u: ('error', 'denied')), [])
        self.assertEqual(self.rows(read=lambda u: ('ok', b'not json')), [])
        self.assertEqual(wake.orchestrator_fleet('', read=lambda u: self.fail('read with no address')), [])

    def test_status_address_comes_from_the_job_list_bucket(self):
        self.assertEqual(wake.orchestrator_status_uri('s3://bkt/queue/jobs', environ={}), 's3://bkt/status_orchestrator.json')
        self.assertEqual(wake.orchestrator_status_uri('s3://bkt/queue/jobs', environ={'ORCH_STATUS_S3_URI': 's3://o/s.json'}), 's3://o/s.json')
        self.assertEqual(wake.orchestrator_status_uri('/tmp/jobs', environ={}), '')


class ClustersDir(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.t = tempfile.mkdtemp()

    def mk(self, *parts, files=()):
        d = os.path.join(self.t, *parts)
        os.makedirs(d)
        for f in files:
            open(os.path.join(d, f), 'w').close()
        return d

    def test_checkout_without_real_files_falls_back_to_the_ops_clone(self):
        ops = self.mk('repo', 'clusters', files=['a.env.example'])
        clone = self.mk('home', 'pisot-ops-main', 'cluster', 'ops', 'clusters', files=['a.env', 'a.env.bak-1'])
        self.assertEqual(wake.W.clusters_dir(home=os.path.join(self.t, 'home'), ops_dir=os.path.dirname(ops), environ={}), clone)

    def test_the_checkouts_own_files_win_when_present(self):
        ops = self.mk('repo', 'clusters', files=['a.env'])
        self.mk('home', 'pisot-ops-main', 'cluster', 'ops', 'clusters', files=['b.env'])
        self.assertEqual(wake.W.clusters_dir(home=os.path.join(self.t, 'home'), ops_dir=os.path.dirname(ops), environ={}), ops)

    def test_env_var_and_config_file_come_before_the_clone(self):
        ops = self.mk('repo', 'clusters', files=['a.env.example'])
        mine = self.mk('mine', files=['m.env'])
        self.mk('home', 'pisot-ops-main', 'cluster', 'ops', 'clusters', files=['b.env'])
        home = os.path.join(self.t, 'home')
        self.assertEqual(wake.W.clusters_dir(home=home, ops_dir=os.path.dirname(ops), environ={'PISOT_CLUSTERS_DIR': mine}), mine)
        os.makedirs(os.path.join(home, '.config', 'pisot'))
        with open(os.path.join(home, '.config', 'pisot', 'clusters_dir'), 'w') as f:
            f.write(mine + '\n')
        self.assertEqual(wake.W.clusters_dir(home=home, ops_dir=os.path.dirname(ops), environ={}), mine)

    def test_nothing_anywhere_returns_the_checkouts_folder(self):
        ops = self.mk('repo', 'clusters')
        self.assertEqual(wake.W.clusters_dir(home=os.path.join(self.t, 'nohome'), ops_dir=os.path.dirname(ops), environ={}), ops)


class FastFleetAndStatusTest(unittest.TestCase):
    """PR 3 (FULL-ORCHESTRATION): fast-first status_fleet.json / status_jobs.json and job.py status."""

    def _fleet_doc(self, updated_ts=1000, last_check_ts=990):
        return json.dumps({
            'v': 1, 'updated_ts': updated_ts, 'last_check_ts': last_check_ts,
            'owner': 'oci-free-micro', 'includes_local': False, 'cpu_pct': 12.0,
            'nodes': [{
                'name': 'oci-s3-ad1', 'cluster': 'oci-s3-ad1', 'provider': 'oci',
                'mode': 'restart', 'state': 'stopped', 'availability': 'STOPPED_WAKEABLE',
                'vcpus': 6, 'cpu_pct': 0.0, 'hourly_usd': 0.13, 'budget_usd': 8.0,
                'spend_usd': 1.5, 'remaining_usd': 6.5, 'wake': 'auto',
                'disk_free_gb': 41, 'disk_total_gb': 50, 'job': None,
            }],
        }).encode()

    def _jobs_doc(self, updated_ts=1000):
        return json.dumps({
            'v': 1, 'updated_ts': updated_ts, 'owner': 'oci-free-micro', 'done_limit': 20,
            'counts': {'on': 1, 'stopped': 0, 'done': 5, 'refused': 0},
            'jobs': [{
                'id': 'bench-1', 'state': 'on', 'proof': False, 'work': 'search',
                't_min': 9, 't_max': 9, 'priority': 0, 'nodes': ['aws-east2'],
                'active_nodes': ['aws-east2'], 'given_up_nodes': [], 'budget_usd': 2.0, 'disk_gb': 0,
            }],
        }).encode()

    def test_fresh_fleet_skips_live_cloud_calls(self):
        import job, io, contextlib
        buf = io.StringIO()
        with mock.patch.object(wake, 'fleet_from_status', return_value=([
            {'cluster': 'oci-s3-ad1', 'node': 'oci-s3-ad1', 'provider': 'oci', 'state': 'stopped',
             'availability': 'STOPPED_WAKEABLE', 'workers': 6, 'cpu_pct': 0.0, 'hourly_usd': 0.13,
             'budget_usd': 8.0, 'spent_usd': 1.5, 'remaining_usd': 6.5, 'wake': 'auto', 'job': None,
             'disk_free_gb': 41, 'disk_total_gb': 50, 'source': 'status_fleet', 'check_age_sec': 10,
             'feed_age_sec': 10, 'stale': False, 'owner': 'oci-free-micro', 'includes_local': False}
        ], {'source': 'status_fleet', 'stale': False, 'age_sec': 10, 'check_age_sec': 10,
            'owner': 'oci-free-micro', 'includes_local': False})), \
                mock.patch.object(wake, 'fleet_snapshot', side_effect=AssertionError('must not call live cloud')), \
                contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
            rc = job.main(['fleet', '--json'])
        self.assertEqual(rc, 0)
        rows = json.loads(buf.getvalue())
        self.assertEqual(rows[0]['node'], 'oci-s3-ad1')
        self.assertEqual(rows[0]['source'], 'status_fleet')

    def test_status_reads_both_feeds_and_returns_exit_codes(self):
        import job, io, contextlib
        def fake_http(url, timeout=10):
            if url.endswith('status_fleet.json'):
                return 'ok', self._fleet_doc(updated_ts=1000, last_check_ts=990)
            if url.endswith('status_jobs.json'):
                return 'ok', self._jobs_doc(updated_ts=1000)
            return 'missing', None

        buf = io.StringIO()
        with mock.patch.object(wake, 'http_read', fake_http), \
                mock.patch.object(job.time, 'time', return_value=1020), \
                contextlib.redirect_stdout(buf):
            rc = job.main(['status'])
        self.assertEqual(rc, 0)
        out = buf.getvalue()
        self.assertIn('STOPPED_WAKEABLE', out)
        self.assertIn('bench-1', out)
        self.assertIn('local-pc is not in this feed', out)

    def test_status_partial_returns_2_and_stale_warns(self):
        import job, io, contextlib
        def fake_http(url, timeout=10):
            if url.endswith('status_fleet.json'):
                return 'ok', self._fleet_doc(updated_ts=100, last_check_ts=100)
            return 'missing', None

        buf = io.StringIO()
        with mock.patch.object(wake, 'http_read', fake_http), \
                mock.patch.object(wake, 'fleet_snapshot', return_value=[]), \
                mock.patch.object(job.time, 'time', return_value=1000), \
                contextlib.redirect_stdout(buf), \
                contextlib.redirect_stderr(io.StringIO()):
            rc = job.main(['status'])
        self.assertEqual(rc, 2)
        self.assertIn('WARNING: STALE DATA', buf.getvalue())


class BehindMain(unittest.TestCase):
    """job.py warns when its checkout is behind origin/main, and says where `fleet` got its node list."""

    def setUp(self):
        import job, tempfile, types
        self.job = job
        self.dir = tempfile.mkdtemp()
        self.addCleanup(__import__('shutil').rmtree, self.dir, True)
        self.stamp = os.path.join(self.dir, 'pisot_behind_check')
        self.calls = []
        self.behind, self.fetch_rc = '0', 0
        self.R = types.SimpleNamespace

    def fake_git(self, args, **kw):
        sub = args[3:]                                       # after: git -C <repo>
        self.calls.append(sub)
        if sub[0] == 'rev-parse':
            return self.R(returncode=0, stdout=self.stamp + '\n')
        if sub[0] == 'fetch':
            return self.R(returncode=self.fetch_rc, stdout='')
        if sub[0] == 'rev-list':
            return self.R(returncode=0, stdout=self.behind + '\n')
        raise AssertionError(sub)

    def note(self, now=10_000, env=None):
        return self.job.behind_main_note(repo=self.dir, now=now, env={} if env is None else env, run=self.fake_git)

    def fetched(self):
        return any(c[0] == 'fetch' for c in self.calls)

    def test_it_can_be_turned_off(self):
        self.behind = '9'
        self.assertEqual(self.note(env={'PISOT_NO_BEHIND_CHECK': '1'}), '')
        self.assertEqual(self.calls, [])                     # no git at all

    def test_a_current_checkout_says_nothing(self):
        self.assertEqual(self.note(), '')

    def test_a_checkout_behind_main_warns_with_the_count_and_the_fix(self):
        self.behind = '36'
        text = self.note()
        self.assertIn('36 commits behind origin/main', text)
        self.assertIn("git fetch", text)
        self.assertIn('git show origin/main:AGENTS.md', text)
        self.behind = '1'
        self.assertIn('1 commit behind', self.note())

    def test_it_fetches_when_its_stamp_is_over_an_hour_old_and_not_before(self):
        self.note(now=10_000)
        self.assertTrue(self.fetched())                      # no stamp yet
        self.assertTrue(os.path.exists(self.stamp))
        self.calls.clear()
        self.note(now=10_000 + 3000)
        self.assertFalse(self.fetched())                     # 50 minutes later: uses the last fetch
        os.utime(self.stamp, (10_000, 10_000))
        self.note(now=10_000 + 3601)
        self.assertTrue(self.fetched())                      # over an hour

    def test_an_offline_fetch_does_not_fail_and_is_not_retried_at_once(self):
        self.fetch_rc, self.behind = 128, '2'
        self.assertIn('2 commits behind', self.note(now=10_000))
        self.assertTrue(os.path.exists(self.stamp))          # stamped after the failure
        self.calls.clear()
        self.note(now=10_100)
        self.assertFalse(self.fetched())

    def test_it_says_nothing_when_it_cannot_tell(self):
        def no_git(args, **kw):
            raise OSError('git not found')
        self.assertEqual(self.job.behind_main_note(repo=self.dir, now=1, env={}, run=no_git), '')

        def not_a_repo(args, **kw):
            return self.R(returncode=128, stdout='')
        self.assertEqual(self.job.behind_main_note(repo=self.dir, now=1, env={}, run=not_a_repo), '')

    def test_fleet_header_names_the_source_and_the_age(self):
        h = self.job.fleet_header({'source': 'status_fleet', 'check_age_sec': 87, 'stale': False})
        self.assertIn('orchestrator feed', h)
        self.assertIn('checked 87 s ago', h)
        self.assertIn('cluster files', self.job.fleet_header({'source': 'live', 'check_age_sec': 0}))
        self.assertIn('STALE', self.job.fleet_header({'source': 'orchestrator', 'check_age_sec': 900, 'stale': True}))
        self.assertIn('age unknown', self.job.fleet_header({'source': 'none', 'check_age_sec': None}))

    def run_fleet(self, *args, note=''):
        import io, contextlib
        out, err = io.StringIO(), io.StringIO()
        rows = [{'node': 'a', 'cluster': 'a', 'provider': 'aws', 'state': 'stopped', 'workers': 32, 'cpu_pct': None,
                 'hourly_usd': 0.4, 'budget_usd': 30, 'spent_usd': 1, 'remaining_usd': 29, 'wake': 'off', 'job': None,
                 'disk_free_gb': 40, 'disk_total_gb': 96}]
        meta = {'source': 'status_fleet', 'stale': False, 'check_age_sec': 5}
        with mock.patch.object(self.job, 'resolve_fleet', return_value=(rows, meta)), \
                mock.patch.object(self.job, 'behind_main_note', return_value=note), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = self.job.main(['fleet', *args])
        return rc, out.getvalue(), err.getvalue()

    def test_fleet_text_starts_with_the_warning_then_the_header(self):
        rc, out, err = self.run_fleet(note='WARNING: this checkout is 3 commits behind origin/main, x')
        lines = out.splitlines()
        self.assertEqual(rc, 0)
        self.assertTrue(lines[0].startswith('WARNING: this checkout is 3 commits behind'))
        self.assertTrue(lines[1].startswith('== Fleet (source: orchestrator feed'))
        self.assertIn('node ', lines[2])

    def test_fleet_json_keeps_stdout_valid_json(self):
        rc, out, err = self.run_fleet('--json', note='WARNING: behind')
        self.assertEqual(json.loads(out)[0]['node'], 'a')
        self.assertIn('WARNING: behind', err)
        self.assertIn('== Fleet (source: orchestrator feed', err)


class StateMachineRegressions(unittest.TestCase):
    """Regressions for SM-BUG-28 in wake.py."""

    def test_running_parked_node_is_skipped_and_idle_poweroff_false_is_up(self):
        parked_running = node('o1', state='running', marker={'by': 'person', 'reason': 'maintenance'})
        self.assertEqual(verdict(parked_running), 'skip')
        idle_off_running = node('o2', state='running', report={'idle_poweroff': False, 'job': None})
        self.assertEqual(verdict(idle_off_running), 'up')

    def test_given_up_node_is_skipped_whether_running_or_stopped(self):
        rep = dict(GOOD_REPORT, given_up={'cut-1': '3 crashes'})
        self.assertEqual(verdict(node('a', state='stopped', report=rep)), 'skip')
        self.assertEqual(verdict(node('b', state='running', report=rep)), 'skip')

    def test_retry_ignores_previous_give_up_even_if_report_was_uploaded_after_retry(self):
        job = dict(JOB, started_ts=200, nodes=['a'], shared=False)
        reason = {'cut-1': 'its budget of $0.7 is spent on this node'}
        old = dict(GOOD_REPORT, given_up=reason, ts=199)
        for report in (old, dict(old, ts=201, given_up_attempts={'cut-1': 100})):
            self.assertEqual(wake.judge(node('a', report=report), job, owner='a')[0], 'start')
        current = dict(old, ts=201, given_up_attempts={'cut-1': 200})
        self.assertEqual(wake.judge(node('a', report=current), job, owner='a')[0], 'skip')


if __name__ == '__main__':
    unittest.main()
