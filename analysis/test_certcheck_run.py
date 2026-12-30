"""certcheck_run.py, the driver of certificate-check test runs, against a stand-in checker.

Run: python3 -m unittest analysis.test_certcheck_run -v   (or make test-analysis)

The stand-in speaks the checker's progress protocol (CERTCHECK_GROUPS, CERTCHECK_GROUP,
CERTCHECK_SKIP, CERTCHECK_WORST_START), so no Rust toolchain is needed. The real checker
is rust/certcheck-fast; rust/build.sh builds it on a node.
"""
import json
import os
import signal
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PIPE = os.path.join(REPO, 'muse-resume', 'pipeline')
sys.path.insert(0, PIPE)
sys.path.insert(0, os.path.join(REPO, 'analysis'))

import certcheck_run as cr  # noqa: E402

GROUPS = ['cell 14 A0 7 0', 'cell 14 A0 7 1', 'cell 14 B1 6 0', 'file leaf_t12_B1_L4_0014.jsonl']
FAKE = textwrap.dedent('''\
    #!/usr/bin/env python3
    # Stand-in for rust/certcheck-fast: the progress protocol only.
    import json, os, sys, time
    groups = %r
    skip = set()
    if os.environ.get('CERTCHECK_SKIP'):
        skip = {l.strip() for l in open(os.environ['CERTCHECK_SKIP']) if l.strip()}
    with open(os.path.join(sys.argv[1], 'calls.jsonl'), 'a') as f:
        f.write(json.dumps({'skip': sorted(skip), 'worst': os.environ.get('CERTCHECK_WORST_START'),
                            'mode': os.environ.get('CERTCHECK_MODE')}) + '\\n')
    todo = [g for g in groups if g not in skip]
    print('CERTCHECK_GROUPS ' + json.dumps({'groups': [{'name': g, 'files': 1, 'bytes': 1000, 'claims': 1}
                                                      for g in todo], 'threads': 2}), file=sys.stderr, flush=True)
    fail = os.environ.get('FAKE_FAIL', '')
    empty = bool(os.environ.get('FAKE_EMPTY'))     # groups that hold no certificate and no claim
    worst = float(os.environ['CERTCHECK_WORST_START']) if os.environ.get('CERTCHECK_WORST_START') else None
    for i, g in enumerate(todo):
        time.sleep(float(os.environ.get('FAKE_SLEEP', '0')))
        bound = -0.5 + 0.1 * groups.index(g)
        worst = bound if worst is None else max(worst, bound)
        bad = g == fail
        if bad:
            print('GROUP FAILED ' + g, flush=True)
        print('CERTCHECK_GROUP ' + json.dumps({'name': g, 'failed': bad, 'certs': 0 if empty else 10, 'certs_failed': int(bad),
              'claims': 0 if empty else 1, 'claims_uncovered': 0, 'claims2': 0, 'leaf_claims': 0, 'leaf_claims_uncovered': 0,
              'splits': 2, 'bad_records': 0, 'messages': int(bad), 'sec': 0.01,
              'worst_so_far': '%%e' %% worst}), file=sys.stderr, flush=True)
    print('RESULT: ' + ('FAILED' if fail else 'all certificates passed, all claims covered'), flush=True)
    # FAKE_DISAGREE: the count of this session's checked groups; FAKE_DISAGREE_TWICE prints the line twice
    for _ in range(2 if os.environ.get('FAKE_DISAGREE_TWICE') else 1):
        print('fast path: 40 accepted, 0 left to the exact function; disagreements (CERTCHECK_MODE=both): %%d; '
              'largest fast-exact gap (scaled by lden): 0e0' %% (int(os.environ.get('FAKE_DISAGREE', '0')) if todo else 0),
              file=sys.stderr, flush=True)
    if os.environ.get('FAKE_IGNORED'):
        print('IGNORED: 1 entries are not certificate files and were not read: "notes.txt"', flush=True)
    runfail = bool(os.environ.get('FAKE_RUNFAIL'))   # a failure of the whole run that no group line shows
    if runfail:
        print('Level-2 report incomplete', flush=True)
        print('RESULT: FAILED', flush=True)
        sys.exit(1)
    if skip and not todo:
        print('RESULT: PARTIAL: %%d groups skipped (CERTCHECK_SKIP) were not checked here' %% len(skip), flush=True)
        sys.exit(0)
    sys.exit(1 if fail else 0)
    ''') % (GROUPS,)


def about(run_id):
    out = subprocess.run([sys.executable, os.path.join(REPO, 'cluster', 'run_about.py'), '--id', run_id,
                          '--what', 'A folder of saved certificates is checked again by the fast checker.',
                          '--learn', 'Whether every saved certificate still passes and how long the check takes.',
                          '--series', 'This test stands alone and has no follow-up run.'],
                         stdout=subprocess.PIPE, text=True, check=True).stdout.strip()
    return out.split('=', 1)[1]


class CertcheckRun(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.certs = os.path.join(self.tmp.name, 'certs')
        os.makedirs(self.certs)
        self.fake = os.path.join(self.tmp.name, 'fake-checker')
        with open(self.fake, 'w') as f:
            f.write(FAKE)
        os.chmod(self.fake, 0o755)
        self.run_id = 'certs-test-1'
        self.dir = os.path.join(self.tmp.name, 'data', 'speculative', self.run_id)
        self.env = dict(os.environ, PISOT_TEST_ABOUT=about(self.run_id), FAKE_SLEEP='0')
        for k in ('PISOT_TEST_CERTCHECK_MODE', 'FAKE_FAIL', 'PISOT_SHADOW_LEDGER_PATH', 'CERTCHECK_WORST_START'):
            self.env.pop(k, None)

    def tearDown(self):
        self.tmp.cleanup()

    def start(self, **env):
        return subprocess.Popen([sys.executable, os.path.join(PIPE, 'certcheck_run.py'), '--test-run', self.run_id,
                                 '--run-dir', self.dir, '--certs', self.certs, '--workers', '2',
                                 '--binary', self.fake], env={**self.env, **env},
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

    def lines(self, name):
        with open(os.path.join(self.dir, name)) as f:
            return [json.loads(line) for line in f if line.strip()]

    def stages(self):
        with open(os.path.join(self.dir, 'stages.json')) as f:
            return json.load(f)

    def test_groups_map_to_cells(self):
        self.assertEqual(cr.cell_of_group('cell 14 A0 7 0'), ('A', 14, 0, 7))
        self.assertEqual(cr.cell_of_group('cell 15 B1 10 3'), ('B', 15, 1, 10))
        self.assertEqual(cr.cell_of_group('file leaf_t12_B1_L4_0014.jsonl'), ('B', 12, 1, 4))
        self.assertIsNone(cr.cell_of_group('file notes.jsonl'))
        self.assertEqual(cr.mode_from({}), 'fast')
        self.assertEqual(cr.mode_from({'PISOT_TEST_CERTCHECK_MODE': 'both'}), 'both')
        with self.assertRaises(SystemExit):
            cr.mode_from({'PISOT_TEST_CERTCHECK_MODE': 'fastest'})

    def test_a_failure_of_the_whole_run_survives_a_restart(self):
        # no group failed, but the checker ended with exit 1 (as for "Level-2 report incomplete")
        p = self.start(FAKE_RUNFAIL='1')
        out, _ = p.communicate(timeout=60)
        self.assertEqual(p.returncode, 0, out)
        s = self.stages()
        self.assertEqual(s['result'], 'FAILED')
        self.assertIn('exited with 1', s['run_failed'])
        # restart: every group is done, so the checker skips them all, prints PARTIAL and exits 0
        p = self.start()
        out, _ = p.communicate(timeout=60)
        self.assertEqual(p.returncode, 0, out)
        s = self.stages()
        self.assertEqual(s['result'], 'FAILED', 'a restart must not turn a failed run into a passed one')
        self.assertIn('exited with 1', s['run_failed'])
        calls = self.lines(os.path.join(self.certs, 'calls.jsonl'))
        self.assertEqual(len(calls), 2, 'the second start did run the checker')
        self.assertEqual(len(calls[1]['skip']), 4)

    def test_disagreements_survive_restarts_and_are_not_counted_twice(self):
        import shutil
        import test_run_report
        # first: a run that also FAILED as a whole, so each restart runs the checker again (it skips every group
        # and prints 0); then: a run that passed, so a restart does not run the checker at all
        for first, starts in (({'FAKE_RUNFAIL': '1'}, 3), ({}, 1)):
            with self.subTest(first=first):
                shutil.rmtree(self.dir, ignore_errors=True)
                calls = os.path.join(self.certs, 'calls.jsonl')
                if os.path.exists(calls):
                    os.remove(calls)
                # session 1 checks every group and prints its count twice; it must count once
                p = self.start(PISOT_TEST_CERTCHECK_MODE='both', FAKE_DISAGREE='3', FAKE_DISAGREE_TWICE='1', **first)
                out, _ = p.communicate(timeout=60)
                self.assertEqual(p.returncode, 0, out)
                self.assertEqual(self.stages()['disagree'], 3)
                text, good = test_run_report.report(self.dir)
                self.assertFalse(good, 'a run with disagreements is not good')
                self.assertIn('disagreed', text)
                # two restarts: the total must stay 3 each time
                for _ in range(2):
                    p = self.start(PISOT_TEST_CERTCHECK_MODE='both')
                    out, _ = p.communicate(timeout=60)
                    self.assertEqual(p.returncode, 0, out)
                    self.assertEqual(self.stages()['disagree'], 3, 'a restart must neither forget nor double the count')
                    text, good = test_run_report.report(self.dir)
                    self.assertFalse(good, 'a restart must not hide the disagreements')
                self.assertEqual(len(self.lines(calls)), starts)

    def test_disagreements_of_earlier_sessions_are_added_to_a_resumed_session(self):
        # a stopped first session that recorded 2 disagreements in stages.json, then a resume that finds 1 more
        os.makedirs(self.dir)
        with open(os.path.join(self.dir, 'stages.json'), 'w') as f:
            json.dump({'result': 'stopped', 'disagree': 2, 'run_failed': None}, f)
        plan = [{'name': g, 'files': 1, 'bytes': 1000, 'claims': 1} for g in GROUPS]
        run = cr.Run(self.dir, plan, mode='both')
        self.assertEqual(run.disagree, 2)
        run.write(running=True)
        self.assertEqual(self.stages()['disagree'], 2, 'every write of stages.json keeps the count')
        p = self.start(PISOT_TEST_CERTCHECK_MODE='both', FAKE_DISAGREE='1')
        out, _ = p.communicate(timeout=60)
        self.assertEqual(p.returncode, 0, out)
        self.assertEqual(self.stages()['disagree'], 3)

    def test_a_failure_kept_in_stages_json_survives_a_hard_kill(self):
        # a kill leaves the stages.json that Run.write wrote last: it has run_failed but no result
        p = self.start(FAKE_RUNFAIL='1')
        p.communicate(timeout=60)
        s = self.stages()
        del s['result']
        with open(os.path.join(self.dir, 'stages.json'), 'w') as f:
            json.dump(s, f)
        p = self.start()
        out, _ = p.communicate(timeout=60)
        self.assertEqual(p.returncode, 0, out)
        self.assertEqual(self.stages()['result'], 'FAILED')

    def test_every_write_of_stages_json_keeps_the_failure(self):
        # a kill leaves whatever Run.write wrote last: it must still say the run failed
        os.makedirs(self.dir)
        with open(os.path.join(self.dir, 'stages.json'), 'w') as f:
            json.dump({'result': 'FAILED', 'run_failed': 'no certificate and no claim was checked'}, f)
        plan = [{'name': 'cell 14 A0 7 0', 'files': 1, 'bytes': 1, 'claims': 0}]
        run = cr.Run(self.dir, plan)
        self.assertEqual(run.run_failed, 'no certificate and no claim was checked')
        run.write(running=True)
        self.assertEqual(self.stages()['run_failed'], 'no certificate and no claim was checked')

    def test_a_run_that_checked_nothing_fails_and_stays_failed(self):
        p = self.start(FAKE_EMPTY='1')
        out, _ = p.communicate(timeout=60)
        self.assertEqual(p.returncode, 0, out)
        s = self.stages()
        self.assertEqual(s['result'], 'FAILED', 'no certificate and no claim was checked')
        self.assertIn('no certificate and no claim', s['run_failed'])
        p = self.start()
        out, _ = p.communicate(timeout=60)
        self.assertEqual(self.stages()['result'], 'FAILED', 'a restart must not hide it')

    def test_ignored_entries_are_kept_in_stages_json(self):
        with open(os.path.join(self.certs, 'notes.txt'), 'w') as f:
            f.write('x')
        p = self.start(FAKE_IGNORED='1')
        out, _ = p.communicate(timeout=60)
        self.assertEqual(p.returncode, 0, out)
        self.assertIn('IGNORED: 1 entries', self.stages()['ignored'])
        self.assertIn('IGNORED', out)

    def test_a_run_that_passed_stays_passed_after_a_restart(self):
        p = self.start()
        p.communicate(timeout=60)
        self.assertEqual(self.stages()['result'], 'passed')
        p = self.start()
        out, _ = p.communicate(timeout=60)
        self.assertEqual(p.returncode, 0, out)
        s = self.stages()
        self.assertEqual(s['result'], 'passed')
        self.assertIsNone(s.get('run_failed'))

    def test_a_whole_run(self):
        p = self.start(PISOT_TEST_CERTCHECK_MODE='both')
        out, _ = p.communicate(timeout=60)
        self.assertEqual(p.returncode, 0, out)
        with open(os.path.join(self.dir, 'run.json')) as f:
            run = json.load(f)
        self.assertEqual(run['work'], 'certs')
        self.assertEqual(run['certcheck_mode'], 'both')
        self.assertEqual(sorted(map(tuple, run['cells'])),
                         [('A', 14, 0, 7), ('B', 12, 1, 4), ('B', 14, 1, 6)])
        rows = self.lines('results.jsonl')
        self.assertEqual(len(rows), 3, 'one row per cell, after all its groups')
        a = next(r for r in rows if r['case'] == 'A')
        self.assertEqual((a['certcheck']['groups'], a['certcheck']['certs']), (2, 20))
        self.assertEqual(a['survivors'], [])
        s = self.stages()
        self.assertEqual((s['done'], s['total'], s['certs'], s['result'], s['disagree']), (4, 4, 40, 'passed', 0))
        self.assertAlmostEqual(float(s['worst']), -0.2)
        self.assertEqual(self.lines(os.path.join(self.certs, 'calls.jsonl'))[0]['mode'], 'both')
        events = [e['event'] for e in self.lines('shadow_ledger.jsonl')]
        self.assertEqual(events.count('cert_group'), 4)
        self.assertEqual(events.count('task_finish'), 3)
        self.assertEqual((events[0], events[-1]), ('run_start', 'run_end'))
        self.assertFalse(os.listdir(os.path.join(self.dir, 'ckpt')), 'no cell left in progress')
        import test_run_report
        text, good = test_run_report.report(self.dir)
        self.assertTrue(good, text)
        self.assertIn('certificate check', text)
        self.assertIn('Certificates: 40 checked, 0 failed', text)

    def test_a_failed_group_fails_the_run(self):
        p = self.start(FAKE_FAIL='cell 14 B1 6 0')
        out, _ = p.communicate(timeout=60)
        self.assertEqual(p.returncode, 0, 'the run itself finished')
        self.assertIn('LOOK: group cell 14 B1 6 0 FAILED', out)
        s = self.stages()
        self.assertEqual((s['result'], s['certs_failed'], s['failed_groups']), ('FAILED', 1, ['cell 14 B1 6 0']))
        self.assertEqual((s['failed_cells'], s['mode']), (['B|14|1|6'], 'fast'))
        row = next(r for r in self.lines('results.jsonl') if r['case'] == 'B' and r['t'] == 14)
        self.assertEqual(row['certcheck']['failed_groups'], ['cell 14 B1 6 0'])
        import test_run_report
        text, good = test_run_report.report(self.dir)
        self.assertFalse(good)
        self.assertIn('Failed groups: cell 14 B1 6 0', text)

    def test_a_stopped_run_resumes_where_it_stopped(self):
        p = self.start(FAKE_SLEEP='0.6')
        groups = os.path.join(self.dir, 'groups.jsonl')
        deadline = time.time() + 30
        while time.time() < deadline and not (os.path.exists(groups) and os.path.getsize(groups) > 0):
            time.sleep(0.05)
        p.send_signal(signal.SIGTERM)
        out, _ = p.communicate(timeout=60)
        self.assertEqual(p.returncode, 75, out)
        first = [g['name'] for g in self.lines('groups.jsonl')]
        self.assertTrue(0 < len(first) < 4, first)
        self.assertEqual(self.stages()['result'], 'stopped')
        p = self.start()
        out, _ = p.communicate(timeout=60)
        self.assertEqual(p.returncode, 0, out)
        names = [g['name'] for g in self.lines('groups.jsonl')]
        self.assertEqual(sorted(names), sorted(GROUPS), 'every group once')
        call = self.lines(os.path.join(self.certs, 'calls.jsonl'))[-1]
        self.assertEqual(call['skip'], sorted(first))
        self.assertEqual(float(call['worst']), max(-0.5 + 0.1 * GROUPS.index(n) for n in first))
        self.assertEqual(len(self.lines('results.jsonl')), 3)
        self.assertEqual(self.stages()['result'], 'passed')

    def test_a_missing_folder_is_refused(self):
        os.rmdir(self.certs)
        p = self.start()
        out, _ = p.communicate(timeout=60)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn('no such folder on this node', out)

    def test_a_folder_the_node_user_cannot_enter_is_not_called_missing(self):
        # /home/<user> is mode 750: to the service user a folder below it looks missing, but it is not
        if os.geteuid() == 0:
            self.skipTest('root can enter every folder')
        home = os.path.join(self.tmp.name, 'home')
        inner = os.path.join(home, 'me', 'certs')
        os.makedirs(inner)
        os.chmod(os.path.join(home, 'me'), 0)
        try:
            why = cr.folder_problem(inner)
            self.assertIn('may not enter', why)
            self.assertIn(os.path.join(home, 'me'), why)
            self.assertNotIn('no such folder', why)
            self.assertIn('Check a folder of certificates', why)
        finally:
            os.chmod(os.path.join(home, 'me'), 0o755)

    def test_a_folder_it_cannot_list_a_file_and_a_good_folder(self):
        if os.geteuid() == 0:
            self.skipTest('root can list every folder')
        locked = os.path.join(self.tmp.name, 'locked')
        os.makedirs(locked)
        os.chmod(locked, 0)
        try:
            self.assertIn('may not list', cr.folder_problem(locked))
        finally:
            os.chmod(locked, 0o755)
        plain = os.path.join(self.tmp.name, 'file.txt')
        with open(plain, 'w') as f:
            f.write('x')
        self.assertEqual(cr.folder_problem(plain), 'this is not a folder')
        self.assertEqual(cr.folder_problem(os.path.join(self.tmp.name, 'nope')), 'no such folder on this node')
        self.assertEqual(cr.folder_problem(self.certs), '')

    def test_the_run_names_the_reason_when_it_cannot_enter_the_folder(self):
        if os.geteuid() == 0:
            self.skipTest('root can enter every folder')
        parent = os.path.join(self.tmp.name, 'closed')
        os.makedirs(os.path.join(parent, 'certs'))
        self.certs = os.path.join(parent, 'certs')
        os.chmod(parent, 0)
        try:
            p = self.start()
            out, _ = p.communicate(timeout=60)
        finally:
            os.chmod(parent, 0o755)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn('may not enter', out)
        self.assertNotIn('no such folder', out)

    def test_missing_build_tools_are_named(self):
        have = {'gcc': '/usr/bin/gcc', 'make': '/usr/bin/make'}
        self.assertEqual(cr.missing_build_tools(have.get), ['m4', 'curl'])
        self.assertEqual(cr.missing_build_tools(lambda t: '/usr/bin/' + t), [])


if __name__ == '__main__':
    unittest.main()
