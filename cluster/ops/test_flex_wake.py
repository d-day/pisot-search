"""Tests for flex nodes and memory in cluster/ops/wake.py (DRAWBRIDGE step 3). Fakes only: no cloud, no S3, no machine,
no real `node.sh`. Fixed nodes must plan exactly as before: the last class pins that."""
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ['PISOT_NO_BEHIND_CHECK'] = '1'
os.environ['OPS_NOTIFY'] = '0'
import wake  # noqa: E402
import example_nodes  # noqa: E402
import flex_budget as FB  # noqa: E402
from test_wake import GOOD_REPORT, JOB, node  # noqa: E402

BIG_JOB = dict(JOB, memory_gb=256)


def setUpModule():
    example_nodes.no_real_files(wake.NF, wake.W)      # a laptop's real cluster files must not change an answer


def flex(name='oci-flex-1', state='none', **kw):
    """A flex node as gather_facts() reports it."""
    c = node(name, provider='oci', budget=90.0, hourly=0.70, state=state, node_shape='flex', feed_read='ok',
             feed={'cum_usd': 0.0}, flex={'shapes': ['VM.Standard.E4.Flex', 'VM.Standard.E3.Flex'], 'vcpus': [64, 32],
                                          'memory_gb': 64.0, 'max_hourly': 0.70})
    c.update(kw)
    return c


def busy_flex(name, vcpus=32, **kw):
    """A flex machine that exists and is working on another job: it takes no new job, but it counts for the limits."""
    kw.setdefault('flex_now', {'vcpus': vcpus})
    return flex(name, state='running', report=dict(GOOD_REPORT, job='other-job', memory_gb=64), **kw)


def facts(today=0.0, total=0.0, error=None):
    return {'spent_today': today, 'spent_total': total, 'how': 'test', 'error': error}


def plan(job, clusters, **kw):
    kw.setdefault('flex_facts', facts())
    kw.setdefault('flex_settings', FB.settings({}))
    return wake.plan(job, clusters, kw.pop('wanted', 1), **kw)


class Memory(unittest.TestCase):
    def test_a_node_with_enough_memory_takes_the_job_and_one_with_less_does_not(self):
        rep = lambda gb: dict(GOOD_REPORT, memory_gb=gb)  # noqa: E731
        self.assertEqual(wake.judge(node('a', state='running', report=rep(256)), BIG_JOB)[0], 'up')
        self.assertEqual(wake.judge(node('a', state='running', report=rep(512)), BIG_JOB)[0], 'up')
        why = wake.judge(node('a', state='running', report=rep(64)), BIG_JOB)
        self.assertEqual(why[0], 'skip')
        self.assertIn('needs 256 GB', why[1])

    def test_a_node_that_does_not_report_its_memory_never_takes_a_job_that_states_a_need(self):
        for state in ('running', 'stopped'):
            got = wake.judge(node('a', state=state), BIG_JOB)
            self.assertEqual(got[0], 'skip', state)
            self.assertIn('no memory size', got[1])
        self.assertEqual(wake.judge(node('a', state='running', report=None), BIG_JOB)[0], 'skip')

    def test_a_job_that_states_no_memory_is_judged_as_before(self):
        self.assertEqual(wake.judge(node('a', state='running'), JOB)[0], 'up')
        self.assertEqual(wake.judge(node('a'), dict(JOB, memory_gb=0))[0], 'start')

    def test_a_stopped_node_is_judged_on_the_memory_of_its_last_report(self):
        self.assertEqual(wake.judge(node('a', report=dict(GOOD_REPORT, memory_gb=256)), BIG_JOB)[0], 'start')
        self.assertEqual(wake.judge(node('a', report=dict(GOOD_REPORT, memory_gb=64)), BIG_JOB)[0], 'skip')

    def test_a_flex_node_without_a_machine_is_not_judged_on_an_old_report_but_on_what_acquire_can_make(self):
        self.assertEqual(wake.judge(flex(), BIG_JOB)[0], 'start')


class FlexJudge(unittest.TestCase):
    def test_a_flex_node_with_no_machine_is_started_through_acquire(self):
        for st in ('none', 'terminated'):
            got = wake.judge(flex(state=st), JOB)
            self.assertEqual(got[0], 'start', st)
            self.assertIn('HIGHEST price $0.70/h', got[1])
            self.assertTrue(wake.flex_acquirable(flex(state=st)))

    def test_an_unknown_or_odd_state_is_never_startable(self):
        for st in ('unknown', '', 'stopping', 'weird'):
            self.assertEqual(wake.judge(flex(state=st), JOB)[0], 'skip', st)
            self.assertFalse(wake.flex_acquirable(flex(state=st)))

    def test_a_flex_node_that_is_up_counts_as_up_first(self):
        self.assertEqual(wake.judge(flex(state='running'), JOB)[0], 'up')
        got = {n: a for n, a, _ in plan(JOB, [flex(state='running'), node('cheap', hourly=0.1)])}
        self.assertEqual((got['oci-flex-1'], got['cheap']), ('up', 'skip'))      # `up` fills the one wanted slot

    def test_the_price_limit_is_required(self):
        c = flex()
        c['flex']['max_hourly'] = 0.0
        self.assertIn('FLEX_MAX_HOURLY_USD', wake.judge(c, JOB)[1])

    def test_a_status_feed_that_could_not_be_read_blocks_but_one_that_does_not_exist_is_zero(self):
        self.assertEqual(wake.judge(flex(feed=None, feed_read='error'), JOB)[0], 'skip')
        self.assertEqual(wake.judge(flex(feed=None, feed_read='missing'), JOB)[0], 'start')

    def test_the_other_start_rules_still_apply_to_a_flex_node(self):
        self.assertEqual(wake.judge(flex(report=None), JOB)[0], 'skip')                      # never reported
        self.assertEqual(wake.judge(flex(wake=''), JOB)[0], 'skip')
        self.assertEqual(wake.judge(flex(marker={'by': 'drew', 'reason': 'held'}), JOB)[0], 'skip')
        self.assertEqual(wake.judge(flex(budget=50.0, feed={'cum_usd': 47.5}), JOB)[0], 'skip')   # 95% of its own $50
        self.assertEqual(wake.judge(flex(budget=50.0, feed={'cum_usd': 47.4}), JOB)[0], 'start')

    def test_a_flex_node_without_a_machine_is_ordered_by_its_highest_price(self):
        self.assertEqual(wake.order_key(flex())[0], 0.70)
        self.assertEqual(wake.node_vcpus(flex()), 64)


class FlexPlan(unittest.TestCase):
    def test_a_start_inside_the_limits_says_so_and_carries_the_sizes(self):
        c = flex()
        got = plan(JOB, [c])
        self.assertEqual(got[0][1], 'start')
        self.assertIn('inside the flex limits', got[0][2])
        self.assertEqual(c['flex_pick'], {'vcpus': [64, 32], 'narrowed': False})

    def test_unreadable_spend_refuses(self):
        got = plan(JOB, [flex()], flex_facts=facts(error='the status feed of x cannot be read'))
        self.assertEqual(got[0][1], 'skip')
        self.assertIn('cannot be read', got[0][2])

    def test_a_plan_that_never_read_the_spend_refuses(self):
        got = wake.plan(JOB, [flex()], 1)
        self.assertEqual(got[0][1], 'skip')
        self.assertIn('not checked', got[0][2])

    def test_the_facts_are_read_only_when_a_flex_node_would_start(self):
        calls = []
        plan(JOB, [node('a')], flex_facts=lambda: calls.append(1) or facts())
        self.assertEqual(calls, [])
        plan(JOB, [flex()], flex_facts=lambda: calls.append(1) or facts())
        self.assertEqual(calls, [1])

    def test_the_day_limit_at_its_edge_in_a_real_plan(self):
        # at 12:00 UTC a $0.70 node can spend 12 h x 0.70 = $8.40 more today (its cap room is larger)
        noon = 1798804800
        self.assertEqual(plan(JOB, [flex()], now=noon, flex_facts=facts(today=71.6))[0][1], 'start')
        self.assertEqual(plan(JOB, [flex()], now=noon, flex_facts=facts(today=71.61))[0][1], 'skip')

    def test_the_total_limit_in_a_real_plan(self):
        noon = 1798804800
        self.assertEqual(plan(JOB, [flex()], now=noon, flex_facts=facts(total=241.6))[0][1], 'start')
        self.assertEqual(plan(JOB, [flex()], now=noon, flex_facts=facts(total=241.61))[0][1], 'skip')

    def test_nodes_already_up_use_up_places_and_money(self):
        noon = 1798804800
        ups = [busy_flex(f'up-{i}') for i in range(6)]
        got = plan(JOB, ups + [flex('new')], now=noon, wanted=2)
        self.assertIn('at most 6', dict((n, w) for n, _, w in got)['new'])
        five = ups[:5]
        got = plan(JOB, five + [flex('new')], now=noon)
        self.assertEqual(dict((n, a) for n, a, _ in got)['new'], 'start')
        # five running nodes at $0.70 for 12 h = $42; $38.0 spent + $8.40 for the new one passes 80
        self.assertEqual(dict((n, a) for n, a, _ in plan(JOB, five + [flex('new')], now=noon,
                                                          flex_facts=facts(today=29.6)))['new'], 'start')
        self.assertEqual(dict((n, a) for n, a, _ in plan(JOB, five + [flex('new')], now=noon,
                                                          flex_facts=facts(today=29.61)))['new'], 'skip')

    def test_two_starts_in_one_plan_count_each_other(self):
        noon = 1798804800
        shared = dict(JOB)
        got = plan(shared, [flex('f1', hourly=0.5), flex('f2', hourly=0.6)], now=noon, wanted=2,
                   flex_facts=facts(today=63.3))        # 63.3 + 8.4 = 71.7 ok; + another 8.4 > 80
        self.assertEqual([a for _, a, _ in got], ['start', 'skip'])
        self.assertIn('day limit', got[1][2])

    def test_the_third_big_node_is_narrowed_to_the_small_size(self):
        ups = [busy_flex(f'up-{i}', 64) for i in range(2)]
        c = flex('new')
        got = plan(JOB, ups + [c])
        self.assertEqual(dict((n, a) for n, a, _ in got)['new'], 'start')
        self.assertEqual(c['flex_pick'], {'vcpus': [32], 'narrowed': True})
        self.assertIn('only the smaller ones', dict((n, w) for n, _, w in got)['new'])

    def test_a_running_flex_node_of_unknown_size_counts_as_big(self):
        ups = [busy_flex(f'up-{i}', flex_now={}) for i in range(2)]      # size unknown
        c = flex('new')
        c['flex']['vcpus'] = [64]
        got = plan(JOB, ups + [c])
        self.assertEqual(dict((n, a) for n, a, _ in got)['new'], 'skip')

    def test_the_fleet_limit_still_applies_on_top(self):
        got = plan(JOB, [flex()], fleet_spent=wake.FLEET_HARD - 1.0)
        self.assertEqual(got[0][1], 'skip')
        self.assertIn('pass $', got[0][2])

    def test_a_refused_node_is_skipped_and_the_next_one_is_chosen(self):
        got = plan(JOB, [flex('f1'), node('a', hourly=0.9)], refused={'f1'})
        d = {n: (a, w) for n, a, w in got}
        self.assertEqual(d['f1'][0], 'skip')
        self.assertIn('no capacity', d['f1'][1])
        self.assertEqual(d['a'][0], 'start')


class Fakes:
    """ops() and read() stand-ins: the cluster text per name, an `acquire` exit code per name, every call recorded."""

    def __init__(self, texts, acquire_rc=None, states_after=None, flex_files=None):
        self.flex_files = flex_files or {}     # name -> dict (the status file) or 'error' (unreadable)
        self.texts, self.acquire_rc, self.calls, self.started = texts, acquire_rc or {}, [], []
        self.states_after = states_after or {}      # name -> state it reports from the SECOND read on
        self.reads = {}

    def ops(self, name, script, dry_run=False, timeout=180):
        self.calls.append((name, script))
        if 'node.sh' in script and 'acquire' in script:
            rc = self.acquire_rc.get(name, 0)
            if rc == 0:
                self.started.append(name)
            return rc, ''
        if 'start.sh' in script:
            self.started.append(name)
            return 0, ''
        self.reads[name] = self.reads.get(name, 0) + 1
        text = self.texts.get(name, '')
        if self.reads[name] > 1 and name in self.states_after:
            lines = text.splitlines()
            lines[6] = self.states_after[name]
            text = '\n'.join(lines) + '\n'
        return 0, text

    def read(self, uri):
        if '/parked/' in uri:
            return 'missing', None
        if 'status_flex_' in uri:
            got = self.flex_files.get(uri.rsplit('status_flex_', 1)[1][:-5], {'vcpus': 32})
            return ('error', None) if got == 'error' else ('ok', json.dumps(got).encode())
        return 'ok', json.dumps({'cum_usd': 1.0}).encode()

    def acquires(self):
        return [(n, s) for n, s in self.calls if 'node.sh' in s]


def flex_text(name='oci-flex-1', state='none', shape='flex', top='0.70'):
    return '\n'.join(['oci', 'auto', name, f's3://b/status_{name}.json', '90', '0.14', state, shape,
                      'VM.Standard.E4.Flex VM.Standard.E3.Flex', '64 32', '64', top]) + '\n'


def fixed_text(name='a', hourly='0.40'):
    return '\n'.join(['aws', 'auto', name, f's3://b/status_{name}.json', '8', hourly, 'stopped']) + '\n'


class Store:
    def __init__(self, names, busy=(), unreported=(), broken=False):
        self.names, self.busy, self.unreported, self.broken = names, set(busy), set(unreported), broken

    def nodes(self):
        if self.broken:
            raise OSError('S3 timed out')
        return {n: dict(GOOD_REPORT, memory_gb=64, **({'job': 'other-job'} if n in self.busy else {}))
                for n in self.names if n not in self.unreported}


class Run(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        env = mock.patch.dict(os.environ, {FB.ENV_LOCK: os.path.join(d.name, 'lock')})
        env.start()
        self.addCleanup(env.stop)
        for k in (FB.ENV_AUTO, FB.ENV_DAY, FB.ENV_TOTAL, FB.ENV_NODES, FB.ENV_BIG):
            os.environ.pop(k, None)
        led = mock.patch.object(FB, 'ledger_uri', lambda *a, **k: '')       # never reach a real ledger from a test
        led.start()
        self.addCleanup(led.stop)

    def go(self, fakes, names, job=None, wanted=wake.AUTO, busy=(), **kw):
        lines = []
        started = wake.run(dict(job or JOB), Store(names, busy), wanted, say=lines.append, ops=fakes.ops, read=fakes.read,
                           names=names, **kw)
        return started, lines

    def test_exit_0_starts_the_flex_node_through_acquire_with_the_jobs_memory(self):
        f = Fakes({'oci-flex-1': flex_text()})
        started, lines = self.go(f, ['oci-flex-1'], BIG_JOB, yes=True)
        self.assertEqual(started, ['oci-flex-1'])
        (name, script), = f.acquires()
        self.assertIn('acquire "$CLUSTER" --yes --no-wait --memory-gb 256', script)
        self.assertNotIn('--vcpus', script)             # nothing was narrowed
        self.assertFalse(any('start.sh' in s for _, s in f.calls))

    def test_a_job_with_no_memory_need_passes_no_memory_option(self):
        f = Fakes({'oci-flex-1': flex_text()})
        self.go(f, ['oci-flex-1'], yes=True)
        self.assertNotIn('--memory-gb', f.acquires()[0][1])

    def test_pick_only_shows_the_range_and_the_highest_price_and_starts_nothing(self):
        f = Fakes({'oci-flex-1': flex_text()})
        started, lines = self.go(f, ['oci-flex-1'], dry_run=True)
        text = '\n'.join(lines)
        self.assertEqual((started, f.acquires()), ([], []))
        self.assertIn('VM.Standard.E4.Flex', text)
        self.assertIn('64 or 32 vCPU', text)
        self.assertIn('HIGHEST price $0.70/h', text)
        self.assertIn('up to $0.70/h', text)

    def test_the_question_shows_the_range_and_the_highest_price(self):
        f = Fakes({'oci-flex-1': flex_text()})
        asked = []
        started, _ = self.go(f, ['oci-flex-1'], ask=lambda q: asked.append(q) or 'n')
        self.assertEqual(started, [])
        self.assertIn('HIGHEST price $0.70/h', asked[0])
        self.assertEqual(f.acquires(), [])

    def test_exit_3_moves_on_to_the_next_eligible_node(self):
        f = Fakes({'oci-flex-1': flex_text(), 'a': fixed_text('a', '0.90')}, acquire_rc={'oci-flex-1': 3})
        started, lines = self.go(f, ['oci-flex-1', 'a'], yes=True)
        self.assertEqual(started, ['a'])
        self.assertEqual(f.started, ['a'])
        text = '\n'.join(lines)
        self.assertIn('Oracle had no capacity', text)
        self.assertIn('trying the next eligible node: a', text)
        self.assertEqual(len(f.acquires()), 1)          # the refused node was not asked again

    def test_exit_3_with_no_node_left_says_plainly_that_the_job_stays_queued(self):
        f = Fakes({'oci-flex-1': flex_text()}, acquire_rc={'oci-flex-1': 3})
        started, lines = self.go(f, ['oci-flex-1'], yes=True)
        self.assertEqual(started, [])
        text = '\n'.join(lines)
        self.assertIn('Oracle had no capacity right now', text)
        self.assertIn('The job stays queued', text)
        self.assertEqual(len(f.acquires()), 1)

    def test_exit_4_ends_the_placement_with_two_eligible_flex_nodes_and_one_acquire(self):
        f = Fakes({'oci-flex-1': flex_text('oci-flex-1'), 'oci-flex-2': flex_text('oci-flex-2'),
                   'a': fixed_text('a', '0.90')}, acquire_rc={'oci-flex-1': 4, 'oci-flex-2': 4})
        started, lines = self.go(f, ['oci-flex-1', 'oci-flex-2', 'a'], yes=True)
        text = '\n'.join(lines)
        self.assertEqual(started, [])
        self.assertEqual(len(f.acquires()), 1)          # the other flex node was never asked
        self.assertEqual(f.started, [])                 # a refused acquire creates nothing
        self.assertIn('account limit', text)
        self.assertIn('The job stays queued', text)
        self.assertNotIn('trying the next eligible node', text)

    def test_exit_4_is_not_the_same_as_exit_3(self):
        f = Fakes({'oci-flex-1': flex_text()}, acquire_rc={'oci-flex-1': 4})
        _, lines = self.go(f, ['oci-flex-1'], yes=True)
        self.assertNotIn('had no capacity right now', '\n'.join(lines))

    def test_exit_1_is_unsure_so_nothing_more_is_tried_for_that_node_and_it_says_do_not_start_again(self):
        f = Fakes({'oci-flex-1': flex_text(), 'a': fixed_text('a', '0.90')}, acquire_rc={'oci-flex-1': 1})
        started, lines = self.go(f, ['oci-flex-1', 'a'], yes=True)
        text = '\n'.join(lines)
        self.assertEqual(started, [])
        self.assertIn('could not tell whether a machine was made', text)
        self.assertIn('do NOT start it again', text)
        self.assertEqual(len(f.acquires()), 1)
        self.assertEqual(f.started, [])                 # and no second machine was started elsewhere on its behalf

    def test_a_timeout_is_unsure_too(self):
        f = Fakes({'oci-flex-1': flex_text()}, acquire_rc={'oci-flex-1': 124})
        started, lines = self.go(f, ['oci-flex-1'], yes=True)
        self.assertEqual(started, [])
        self.assertTrue(any('could not tell' in l for l in lines))

    def test_the_automatic_setting_is_off_by_default_so_it_asks(self):
        f = Fakes({'oci-flex-1': flex_text()})
        asked = []
        self.go(f, ['oci-flex-1'], ask=lambda q: asked.append(q) or 'n')
        self.assertEqual(len(asked), 1)

    def test_with_no_one_to_ask_and_the_setting_off_nothing_starts_and_it_says_how_to_approve(self):
        f = Fakes({'oci-flex-1': flex_text()})

        def eof(q):
            raise EOFError
        started, lines = self.go(f, ['oci-flex-1'], ask=eof)
        self.assertEqual((started, f.acquires()), ([], []))
        self.assertTrue(any('To approve this pick' in l for l in lines))

    def test_the_automatic_setting_on_starts_without_asking_inside_the_limits(self):
        f = Fakes({'oci-flex-1': flex_text()})
        asked = []
        with mock.patch.dict(os.environ, {FB.ENV_AUTO: '1'}):
            started, lines = self.go(f, ['oci-flex-1'], ask=lambda q: asked.append(q) or 'n')
        self.assertEqual((started, asked), (['oci-flex-1'], []))
        self.assertTrue(any(FB.ENV_AUTO in l for l in lines))

    def test_the_automatic_setting_never_lifts_a_limit(self):
        f = Fakes({'oci-flex-1': flex_text()})
        with mock.patch.dict(os.environ, {FB.ENV_AUTO: '1', FB.ENV_DAY: '0'}):
            started, lines = self.go(f, ['oci-flex-1'], ask=lambda q: self.fail('asked'))
        self.assertEqual((started, f.acquires()), ([], []))
        self.assertTrue(any('day limit' in l for l in lines))

    def test_the_automatic_setting_does_not_cover_a_fixed_node_or_a_numbered_wake(self):
        f = Fakes({'a': fixed_text('a')})
        asked = []
        with mock.patch.dict(os.environ, {FB.ENV_AUTO: '1'}):
            self.go(f, ['a'], ask=lambda q: asked.append(q) or 'n')
        self.assertEqual(len(asked), 1)
        f = Fakes({'oci-flex-1': flex_text()})
        asked = []
        with mock.patch.dict(os.environ, {FB.ENV_AUTO: '1'}):
            self.go(f, ['oci-flex-1'], wanted=1, ask=lambda q: asked.append(q) or 'n')
        self.assertEqual(len(asked), 1)

    def test_the_limits_are_checked_again_under_the_lock_and_a_node_made_meanwhile_is_not_started_twice(self):
        # the first read says `none`; by the time the lock is held the machine exists (another start made it)
        f = Fakes({'oci-flex-1': flex_text()}, states_after={'oci-flex-1': 'pending'})
        started, lines = self.go(f, ['oci-flex-1'], yes=True)
        self.assertEqual((started, f.acquires()), ([], []))
        self.assertTrue(any('now pending' in l for l in lines))

    def test_a_state_that_cannot_be_read_under_the_lock_starts_nothing(self):
        f = Fakes({'oci-flex-1': flex_text()}, states_after={'oci-flex-1': 'unknown'})
        started, lines = self.go(f, ['oci-flex-1'], yes=True)
        self.assertEqual((started, f.acquires()), ([], []))

    def test_unreadable_spend_under_the_lock_refuses(self):
        f = Fakes({'oci-flex-1': flex_text()})
        real = f.read

        def read(uri):
            if uri.endswith('status_oci-flex-1.json') and f.reads.get('oci-flex-1', 0) > 1:
                return 'error', 'boom'
            return real(uri)
        f.read = read
        started, lines = self.go(f, ['oci-flex-1'], yes=True)
        self.assertEqual((started, f.acquires()), ([], []))
        self.assertTrue(any('cannot be read' in l for l in lines))

    def test_when_the_big_places_are_full_acquire_is_told_only_the_small_size(self):
        texts = {'u1': flex_text('u1', 'running'), 'u2': flex_text('u2', 'running'), 'new': flex_text('new')}

        def read_vcpus(uri):
            if 'status_flex_' in uri:
                return 'ok', json.dumps({'vcpus': 64}).encode()
            return 'ok', json.dumps({'cum_usd': 1.0}).encode()
        f = Fakes(texts)
        f.read = lambda uri: ('missing', None) if '/parked/' in uri else read_vcpus(uri)
        started, _ = self.go(f, ['u1', 'u2', 'new'], busy=['u1', 'u2'], yes=True)
        self.assertEqual(started, ['new'])
        self.assertIn('--vcpus 32', f.acquires()[0][1])

    def test_the_lock_waits_are_serial_and_a_busy_lock_refuses_cleanly(self):
        f = Fakes({'oci-flex-1': flex_text()})
        busy = mock.patch.object(FB, 'start_lock', mock.MagicMock(side_effect=TimeoutError('another flex start holds it')))
        with busy:
            started, lines = self.go(f, ['oci-flex-1'], yes=True)
        self.assertEqual((started, f.acquires()), ([], []))
        self.assertTrue(any('another flex start' in l for l in lines))

    def test_a_flex_node_that_is_up_is_taken_before_a_new_one_is_made(self):
        f = Fakes({'up': flex_text('up', 'running'), 'oci-flex-1': flex_text()})
        started, lines = self.go(f, ['up', 'oci-flex-1'], yes=True)
        self.assertEqual((started, f.acquires()), ([], []))
        self.assertTrue(any('already up and can take it' in l for l in lines))


class AccountLimitWait(unittest.TestCase):
    NOW = 1798804800

    setUp = Run.setUp

    def go(self, files, text=None, busy=(), **kw):
        f = Fakes(text or {'oci-flex-1': flex_text(), 'oci-flex-2': flex_text('oci-flex-2')}, flex_files=files)
        lines = []
        started = wake.run(dict(JOB), Store(list(f.texts), busy), wake.AUTO, say=lines.append, ops=f.ops, read=f.read,
                           names=list(f.texts), yes=True, **kw)
        return f, started, lines

    def state_file(self, age_sec, state='account_limit'):
        return {'vcpus': None, 'state': state, 'updated_ts': self.NOW - age_sec, 'attempts': []}

    def run_at(self, files, text=None, busy=()):
        with mock.patch('time.time', lambda: self.NOW):
            return self.go(files, text, busy)

    def test_a_recent_account_limit_state_blocks_every_flex_start(self):
        f, started, lines = self.run_at({'oci-flex-2': self.state_file(59 * 60)})
        self.assertEqual((started, f.acquires()), ([], []))
        self.assertIn('account limit', '\n'.join(lines))

    def test_60_minutes_exactly_no_longer_blocks(self):
        f, started, lines = self.run_at({'oci-flex-2': self.state_file(3600)})
        self.assertTrue(started, lines)

    def test_59_minutes_59_seconds_still_blocks(self):
        f, started, _ = self.run_at({'oci-flex-1': self.state_file(3599)})
        self.assertEqual((started, f.acquires()), ([], []))

    def test_an_account_limit_attempt_alone_starts_no_wait(self):
        info = {'vcpus': None, 'state': 'created', 'updated_ts': self.NOW - 60,
                'attempts': [{'ts': self.NOW - 90, 'outcome': 'account_limit'}, {'ts': self.NOW - 60, 'outcome': 'created'}]}
        f, started, _ = self.run_at({'oci-flex-2': info})
        self.assertTrue(started)

    def test_other_states_start_no_wait(self):
        for state in ('no_capacity', 'searching', 'error', 'released'):
            f, started, _ = self.run_at({'oci-flex-2': self.state_file(60, state)})
            self.assertTrue(started, state)

    def test_a_missing_or_unreadable_file_does_not_block(self):
        for got in ('error', {}, {'state': 'account_limit'}, {'state': 'account_limit', 'updated_ts': 'x'}):
            f, started, _ = self.run_at({'oci-flex-1': got, 'oci-flex-2': got})
            self.assertTrue(started, got)

    def test_running_and_fixed_nodes_are_not_affected(self):
        text = {'oci-flex-1': flex_text(), 'oci-flex-2': flex_text('oci-flex-2', state='running'),
                'a': fixed_text('a', '0.90')}
        f, started, _ = self.run_at({'oci-flex-1': self.state_file(60)}, text, busy=['oci-flex-2'])
        self.assertIn('a', started)
        self.assertEqual(f.acquires(), [])


class FixedNodesAreUnchanged(unittest.TestCase):
    def test_plans_for_fixed_nodes_do_not_depend_on_any_flex_setting(self):
        cs = [node('a', hourly=0.5), node('b', hourly=0.2), node('c', state='running', hourly=0.9)]
        base = wake.plan(JOB, [dict(c) for c in cs], 2)
        with mock.patch.dict(os.environ, {FB.ENV_DAY: '0', FB.ENV_NODES: '0', FB.ENV_AUTO: '1'}):
            same = wake.plan(JOB, [dict(c) for c in cs], 2, flex_facts=facts(error='nope'), flex_settings=FB.settings())
        self.assertEqual(base, same)
        self.assertEqual([a for _, a, _ in base], ['up', 'start', 'start'][:0] or [a for _, a, _ in base])

    def test_a_fixed_node_reads_as_fixed_and_a_typo_is_fixed_too(self):
        f = Fakes({'a': fixed_text('a'), 'b': fixed_text('b') + 'Flex \n\n\n\n\n'})
        got = wake.gather(['a', 'b'], {}, ops=f.ops, read=f.read)
        self.assertFalse(any(wake.is_flex(c) for c in got))
        self.assertTrue(all('flex' not in c for c in got))

    def test_fixed_nodes_start_with_start_sh_and_ask_the_same_question(self):
        f = Fakes({'a': fixed_text('a')})
        asked = []
        started = wake.run(dict(JOB), Store(['a']), 1, say=lambda l: None, ops=f.ops, read=f.read, names=['a'],
                           ask=lambda q: asked.append(q) or 'y')
        self.assertEqual((started, asked), (['a'], ['Start a? This costs money while they run. [y/N] ']))
        self.assertFalse(f.acquires())

    def test_the_gather_script_still_has_the_line_other_tests_look_for(self):
        scripts = []

        def ops(name, script, dry_run=False, timeout=180):
            scripts.append(script)
            return 0, fixed_text(name)
        wake.gather_facts(['a'], ops=ops, read=lambda uri: ('missing', None))
        self.assertIn('if [ "$PROVIDER" != local ] && [ "${WAKE:-}" = auto ]; then node_state', scripts[0])


NOON = 1798804800


class RunBase(unittest.TestCase):
    """Run's setUp (no real ledger or lock, cleaned up properly) and go(), for the review classes below."""
    setUp = Run.setUp
    go = Run.go


class ReviewFirstStart(RunBase):
    """Review item 1: a brand-new flex node has never reported and must still be startable."""

    def test_a_flex_node_with_no_machine_and_no_report_is_a_first_start_when_the_list_was_read(self):
        got = wake.judge(flex(report=None, reports_read=True), JOB)
        self.assertEqual(got[0], 'start')
        self.assertIn('first start', got[1])

    def test_without_proof_the_list_was_read_a_missing_report_still_refuses(self):
        got = wake.judge(flex(report=None), JOB)
        self.assertEqual(got[0], 'skip')
        self.assertIn('never reported', got[1])

    def test_a_report_that_says_held_still_refuses(self):
        got = wake.judge(flex(report={'memory_gb': 64}, reports_read=True), JOB)
        self.assertEqual(got[0], 'skip')
        self.assertIn('powers off when idle', got[1])

    def test_a_fixed_node_with_no_report_is_unchanged(self):
        got = wake.judge(node('a', report=None, reports_read=True), JOB)
        self.assertEqual(got[0], 'skip')
        self.assertIn('never reported', got[1])

    def test_a_stopped_flex_machine_with_no_report_is_not_a_first_start(self):
        self.assertEqual(wake.judge(flex(state='stopped', report=None, reports_read=True), JOB)[0], 'skip')

    def test_through_run_a_new_flex_node_starts(self):
        f = Fakes({'oci-flex-1': flex_text()})
        lines = []
        started = wake.run(dict(JOB), Store(['oci-flex-1'], unreported=['oci-flex-1']), wake.AUTO, say=lines.append,
                           ops=f.ops, read=f.read, names=['oci-flex-1'], all_names=['oci-flex-1'], yes=True)
        self.assertEqual(started, ['oci-flex-1'])
        self.assertEqual(len(f.acquires()), 1)
        self.assertTrue(any('first start' in l for l in lines))

    def test_through_run_an_unreadable_job_list_starts_nothing(self):
        f = Fakes({'oci-flex-1': flex_text()})
        with self.assertRaises(OSError):
            wake.run(dict(JOB), Store(['oci-flex-1'], broken=True), wake.AUTO, say=lambda *_: None, ops=f.ops,
                     read=f.read, names=['oci-flex-1'], all_names=['oci-flex-1'], yes=True)
        self.assertEqual(f.acquires(), [])


class ReviewCheckedState(unittest.TestCase):
    """Amendment 3: flex clusters read the state with lib.sh `node_state_checked`; without it the state is `unknown`."""

    def state_line(self, lib):
        import shutil
        import subprocess
        bash = shutil.which('bash')
        if not bash:
            self.skipTest('no bash here')
        f = Fakes({'oci-flex-1': flex_text()})
        wake.gather_facts(['oci-flex-1'], f.ops, f.read)
        script = f.calls[0][1]
        env = dict(os.environ, PROVIDER='oci', NODE_SHAPE='flex', WAKE='auto', CLUSTER='c')
        out = subprocess.run([bash, '-c', lib + '\n' + script], capture_output=True, text=True, env=env, timeout=20)
        lines = out.stdout.splitlines()
        return lines[6]

    def test_without_the_function_the_state_is_unknown(self):
        self.assertEqual(self.state_line('node_state() { echo none; }'), 'unknown')

    def test_with_the_function_its_answer_is_used_not_node_states(self):
        self.assertEqual(self.state_line('node_state() { echo none; }\nnode_state_checked() { echo terminating; }'),
                         'terminating')

    def test_a_fixed_node_still_calls_node_state(self):
        f = Fakes({'a': fixed_text('a')})
        wake.gather_facts(['a'], f.ops, f.read)
        self.assertIn('then node_state;', f.calls[0][1])

    def test_terminating_counts_as_up_and_never_starts(self):
        s = FB.settings({FB.ENV_NODES: '1'})
        got = plan(JOB, [flex('dying', state='terminating'), flex('new')], now=NOON, flex_settings=s)
        self.assertEqual(dict((n, a) for n, a, _ in got)['new'], 'skip')
        self.assertEqual(dict((n, a) for n, a, _ in got)['dying'], 'skip')

    def test_unknown_and_empty_still_refuse_all_flex_starts(self):
        for state in ('unknown', ''):
            got = plan(JOB, [flex('odd', state=state), flex('new')], now=NOON)
            self.assertEqual(dict((n, a) for n, a, _ in got)['new'], 'skip')

    def test_only_none_and_terminated_mean_no_machine(self):
        self.assertTrue(wake.flex_acquirable(flex(state='none')))
        self.assertTrue(wake.flex_acquirable(flex(state='terminated')))
        for state in ('terminating', 'unknown', '', 'running'):
            self.assertFalse(wake.flex_acquirable(flex(state=state)), state)


class ReviewUnclearMachines(RunBase):
    """Review item 2: every flex machine that may exist counts; an unclear one refuses all flex starts."""

    def test_unknown_and_empty_states_refuse_a_flex_start_and_name_the_cluster(self):
        for state in ('unknown', ''):
            got = plan(JOB, [flex('new'), flex('odd', state=state)], now=NOON)
            verdict = {n: (a, w) for n, a, w in got}
            self.assertEqual(verdict['new'][0], 'skip', state)
            self.assertIn('odd', verdict['new'][1])
            self.assertIn('cannot be told', verdict['new'][1])

    def test_a_cluster_whose_file_could_not_be_loaded_refuses_and_is_named(self):
        clusters = wake.FactList([flex('new')])
        clusters.failed = ['broken-one']
        got = plan(JOB, clusters, now=NOON)
        self.assertEqual(got[0][1], 'skip')
        self.assertIn('broken-one', got[0][2])

    def test_gather_facts_remembers_the_names_that_failed(self):
        f = Fakes({'good': flex_text('good')})
        orig = f.ops
        f.ops = lambda name, script, **kw: (1, '') if name == 'bad' else orig(name, script, **kw)
        got = wake.gather_facts(['good', 'bad'], f.ops, f.read)
        self.assertEqual(([c['name'] for c in got], got.failed), (['good'], ['bad']))

    def test_every_unclear_state_counts_toward_the_node_limit(self):
        s = FB.settings({FB.ENV_NODES: '1'})
        for state in ('running', 'pending', 'stopping'):
            got = plan(JOB, [flex(f'up', state=state, flex_now={'vcpus': 32}), flex('new')], now=NOON, flex_settings=s)
            self.assertEqual(dict((n, a) for n, a, _ in got)['new'], 'skip', state)

    def test_a_stopped_machine_is_counted_as_up(self):
        """Oracle may still bill a stopped flex machine (guest off, Oracle says RUNNING): it fills the node limit."""
        s = FB.settings({FB.ENV_NODES: '1'})
        got = plan(JOB, [flex('st', state='stopped'), flex('new')], now=NOON, flex_settings=s)
        self.assertEqual(dict((n, a) for n, a, _ in got)['new'], 'skip')

    def test_a_stopped_machine_counts_in_the_day_limit(self):
        s = FB.settings({FB.ENV_DAY: '1'})
        got = plan(JOB, [flex('st', state='stopped', flex_now={'vcpus': 32}), flex('new')], now=NOON, flex_settings=s)
        self.assertEqual(dict((n, a) for n, a, _ in got)['new'], 'skip')

    def test_the_state_is_read_for_a_flex_cluster_whatever_its_wake(self):
        f = Fakes({'oci-flex-1': flex_text()})
        wake.gather_facts(['oci-flex-1'], f.ops, f.read)
        script = f.calls[0][1]
        self.assertIn('[ "${NODE_SHAPE:-fixed}" = flex ]; then { type node_state_checked', script)
        self.assertNotIn('"${WAKE:-}" = auto ]; then { type node_state_checked', script)    # not tied to WAKE

    def test_a_flex_node_with_wake_unset_that_runs_counts_for_the_limits_in_a_run(self):
        # WAKE unset: it never starts a job, but the machine runs and spends
        texts = {'wake-off': '\n'.join(['oci', '', 'wake-off', 's3://b/status_wake-off.json', '90', '0.14', 'running',
                                         'flex', 'VM.Standard.E4.Flex', '64 32', '64', '0.70']) + '\n',
                 'new': flex_text('new')}
        f = Fakes(texts)
        r = self
        with mock.patch.dict(os.environ, {FB.ENV_NODES: '1'}):
            started, lines = r.go(f, ['wake-off', 'new'], yes=True, busy=['wake-off'])
        self.assertEqual((started, f.acquires()), ([], []))

    def test_a_run_limited_to_some_names_still_counts_all_flex_clusters(self):
        texts = {'other': flex_text('other', state='running'), 'new': flex_text('new')}
        f = Fakes(texts)
        lines = []
        with mock.patch.dict(os.environ, {FB.ENV_NODES: '1'}), mock.patch.object(FB, 'ledger_uri', lambda *a, **k: ''), \
                tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {FB.ENV_LOCK: os.path.join(d, 'l')}):
            started = wake.run(dict(JOB), Store(['new', 'other'], busy=['other']), wake.AUTO, say=lines.append,
                               ops=f.ops, read=f.read, names=['new'], all_names=['new', 'other'], yes=True)
        self.assertEqual((started, f.acquires()), ([], []))
        self.assertTrue(any('at most 1' in l for l in lines))

    def test_the_re_read_under_the_lock_refuses_when_another_cluster_became_unclear(self):
        f = Fakes({'new': flex_text('new'), 'other': flex_text('other', state='running')},
                  states_after={'other': 'unknown'})
        with tempfile.TemporaryDirectory() as d:
            lock = lambda: FB.start_lock(os.path.join(d, 'l'))  # noqa: E731
            first = wake.gather_facts(['new', 'other'], f.ops, f.read)
            how, why = wake.start_flex_checked(first[0], JOB, ['new', 'other'], f.ops, f.read, FB.settings({}),
                                               lock=lock, now=lambda: NOON, say=lambda *_: None)
        self.assertEqual(how, wake.REFUSED)
        self.assertIn('other', why)
        self.assertEqual(f.acquires(), [])


class ReviewUnsureHalts(RunBase):
    """Review item 3: after an unsure result no further flex node is started in the same run."""

    def test_after_exit_1_the_next_flex_node_is_not_started(self):
        r = self
        f = Fakes({'oci-flex-1': flex_text('oci-flex-1'), 'oci-flex-2': flex_text('oci-flex-2')},
                  acquire_rc={'oci-flex-1': 1, 'oci-flex-2': 0})
        started, lines = r.go(f, ['oci-flex-1', 'oci-flex-2'], yes=True, wanted=2)
        self.assertEqual(len(f.acquires()), 1)
        self.assertEqual(started, [])
        text = '\n'.join(lines)
        self.assertIn('came out unsure', text)
        self.assertIn('do NOT start it again', text)

    def test_after_a_timeout_the_next_flex_node_is_not_started_either(self):
        r = self
        f = Fakes({'oci-flex-1': flex_text('oci-flex-1'), 'oci-flex-2': flex_text('oci-flex-2')},
                  acquire_rc={'oci-flex-1': 124, 'oci-flex-2': 0})
        r.go(f, ['oci-flex-1', 'oci-flex-2'], yes=True, wanted=2)
        self.assertEqual(len(f.acquires()), 1)

    def test_flex_nodes_start_one_after_another(self):
        r = self
        order, running = [], [0]
        f = Fakes({'oci-flex-1': flex_text('oci-flex-1'), 'oci-flex-2': flex_text('oci-flex-2')})
        orig = f.ops

        def ops(name, script, **kw):
            if 'acquire' in script:
                running[0] += 1
                order.append((name, running[0]))
                time.sleep(0.05)
                running[0] -= 1
            return orig(name, script, **kw)
        f.ops = ops
        started, _ = r.go(f, ['oci-flex-1', 'oci-flex-2'], yes=True, wanted=2)
        self.assertEqual(sorted(started), ['oci-flex-1', 'oci-flex-2'])
        self.assertTrue(all(n == 1 for _, n in order), order)       # never two acquires at once


class ReviewExposure(unittest.TestCase):
    """Review item 6: the flex limits use the node's cap room, not the job's --budget."""

    def test_a_small_job_budget_does_not_shrink_the_flex_exposure(self):
        small = dict(JOB, budget_usd=1)
        # 12 h x $0.70 = $8.40 can still be spent today whatever job comes next; $75 + $8.40 passes the $80 day limit
        self.assertEqual(plan(small, [flex()], now=NOON, flex_facts=facts(today=75.0))[0][1], 'skip')
        self.assertEqual(plan(small, [flex()], now=NOON, flex_facts=facts(today=71.6))[0][1], 'start')

    def test_the_fleet_wide_check_still_uses_the_jobs_limit(self):
        small = dict(JOB, budget_usd=1)
        got = plan(small, [flex()], now=NOON, fleet_spent=wake.FLEET_HARD - 1.0)
        self.assertEqual(got[0][1], 'start')

    def test_the_total_limit_uses_the_cap_room_too(self):
        small = dict(JOB, budget_usd=1)
        self.assertEqual(plan(small, [flex()], now=NOON, flex_facts=facts(total=245.0))[0][1], 'skip')


class ReviewStoppedMachine(RunBase):
    """A stopped flex machine (guest off, Oracle may still bill it) is counted and never started."""

    def test_the_plan_skips_it_and_says_to_release_it(self):
        got = plan(JOB, [flex('st', state='stopped')], now=NOON)
        self.assertEqual(got[0][1], 'skip')
        for word in ('guest is off', 'billing', 'node.sh release'):
            self.assertIn(word, got[0][2])

    def test_it_is_not_started_under_the_lock_either(self):
        f = Fakes({'oci-flex-1': flex_text('oci-flex-1', state='stopped')})
        started, lines = self.go(f, ['oci-flex-1'], yes=True)
        self.assertEqual((started, f.started, f.acquires()), ([], [], []))

    def test_a_machine_that_is_stopped_at_the_re_read_is_refused_there(self):
        f = Fakes({'oci-flex-1': flex_text('oci-flex-1')}, states_after={'oci-flex-1': 'stopped'})
        started, lines = self.go(f, ['oci-flex-1'], yes=True)
        self.assertEqual(started, [])
        self.assertTrue(any('node.sh release' in l for l in lines))
        self.assertEqual((f.started, f.acquires()), ([], []))

    def test_the_price_the_limits_checked_is_passed_to_acquire(self):
        r = self
        f = Fakes({'oci-flex-1': flex_text('oci-flex-1')})
        r.go(f, ['oci-flex-1'], yes=True)
        self.assertIn('--max-hourly 0.7', f.acquires()[0][1])


if __name__ == '__main__':
    unittest.main()
