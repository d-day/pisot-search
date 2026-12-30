"""Nothing runs on a node unless the dashboard can say, in plain English, what it is.

Drew follows all work on the dashboard (AGENTS.md, DASHBOARD-TESTS; docs/TEST_RUNS.md, "Rules for
agents"). A program that runs on a node with no box and no description cannot be followed, stopped
or compared. This file turns that rule into tests, in five classes.

  NodeRefusesUndescribedJobs       a job with no description is not run, whatever kind of work it is
  RunnersRefuseUndescribedRuns     the runners ask again, so a run started another way is refused too
  NoUnlistedWayToRunOnANode        every script that can run a command on a node is on a list
  NoOpenDoorsAreLeft               the list of open doors is empty and stays empty
  OnlyTheOpsFolderLoadsTheLibrary  nothing outside cluster/ops/ loads lib.sh (which defines node_ssh), bar two
  Wiring                           the pieces the first three lean on are still connected

What this cannot do: a person with an SSH key can always type a command on a node, and a person who
can write a node's own settings can copy the shape of its power-on self-test. The tests close the
doors that this repository builds, and the third and fourth classes keep a list of the ones still open
(none now) and of the places that load the library that holds the last one (node_ssh). The
dashboard's "unmanaged activity" mark (muse-resume/pipeline/unmanaged_activity.py) is the backstop
for a command typed by hand: it shows the node is busy, but it cannot say with what.

A node applies the rule only once it runs this code (cluster/ops/update.sh brings it up to date).

Run:  python3 -m unittest checks.test_node_work_is_visible -v        (standard library only)
"""
import os
import re
import signal
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
for sub in ('cluster', os.path.join('cluster', 'node')):
    sys.path.insert(0, os.path.join(REPO, sub))
import jobs as J  # noqa: E402
import run_about  # noqa: E402
import strays  # noqa: E402

ABOUT = {'what': 'A test of the rule that every job says what it is: this one is described in full.',
         'learn': 'Whether a node lets a described job through, so that the refusals below mean something.',
         'series': 'This test stands alone, as part of the unit tests.'}
SHA = 'a' * 40

# One job of every kind of work a node can be given, written the way a person with access to the
# job list could write it by hand: no description. `kind` is how the dashboard labels it.
UNDESCRIBED = {
    'search':    dict(t_min=9, t_max=9, kind='benchmark'),
    'program':   dict(program=['gen/drive.py', '{out}'], code=SHA, workdir='analysis/t14', shared=False),
    # The node's own power-on self-test is the one run that needs no description, and it is not a
    # job. A job that only calls itself that must get no such favour.
    'program called post-x': dict(program=['gen/drive.py', '{out}'], code=SHA, workdir='analysis/t14',
                                  shared=False, kind='post-x'),
}


class FakeQueue:
    """Just enough of the job list's S3 queue for JobStore.jobs() to read specs from a dict."""
    prefix = 'queue/jobs'

    def __init__(self, specs):
        self.specs = specs

    def _get_json(self, key):
        name = key.rsplit('/', 1)[-1][:-len('.json')]
        return self.specs.get(name)


def store_of(**jobs):
    """A JobStore whose list holds these jobs, as the node would read it."""
    specs = {name: J.stored(J.check(dict(raw, id=name, created_ts=1, started_ts=1)))
             for name, raw in jobs.items()}
    store = J.JobStore.__new__(J.JobStore)
    store.uri = 's3://bucket/queue/jobs'
    store.q = FakeQueue(specs)
    store._cache = {}
    store._list = lambda sub: {name: f'etag-{name}' for name in specs} if sub == 'spec' else {}
    return store


class NodeRefusesUndescribedJobs(unittest.TestCase):
    """The node reads the job list through JobStore.jobs(). A job it refuses there is never started."""

    def test_the_table_has_every_kind_of_work(self):
        kinds = {J.work_of(J.check(dict(raw, id='k', created_ts=1, started_ts=1)))
                 for raw in UNDESCRIBED.values()}
        self.assertEqual(kinds, set(J.NO_SEARCH) | {'search'},
                         'a new kind of work needs a line in UNDESCRIBED')

    def test_legacy_v1_active_specs_are_refused(self):
        legacy = {
            'survivors': dict(survivors='analysis/survivor_budgets/recert_results_2026-12-22.jsonl', shared=False),
            'certs':     dict(certs='/var/lib/pisot/data/certs-x', nodes=['n1'], shared=False),
            'recheck':   dict(recheck='t14cuts2/out/root', nodes=['n1'], shared=False),
        }
        for name, raw in legacy.items():
            with self.subTest(name):
                spec = dict(raw, id='old', created_ts=1, started_ts=1, about=ABOUT)
                store = J.JobStore.__new__(J.JobStore)
                store.uri = 's3://bucket/queue/jobs'
                store.q = FakeQueue({'old': spec})
                store._cache = {}
                store._list = lambda sub: {'old': 'etag-old'} if sub == 'spec' else {}
                good, bad = store.jobs()
                self.assertEqual(list(good), [])
                self.assertIn('#818', bad.get('old', ''))

    def test_each_kind_is_refused_without_a_description(self):
        for name, raw in UNDESCRIBED.items():
            with self.subTest(name):
                good, bad = store_of(job=raw).jobs()
                self.assertEqual(list(good), [], f'{name}: a node would run it with nothing to show')
                self.assertIn('description', bad.get('job', ''))

    def test_each_kind_is_let_through_with_one(self):
        for name, raw in UNDESCRIBED.items():
            with self.subTest(name):
                good, bad = store_of(job=dict(raw, about=ABOUT)).jobs()
                self.assertEqual((list(good), bad), (['job'], {}))

    def test_a_blank_or_partial_description_is_not_one(self):
        # The two halves meet here: J.check turns away a description that is there but wrong, and
        # require_description (used by JobStore.jobs) one that is not there at all. Neither alone is enough.
        raw = dict(UNDESCRIBED['program'], id='k', created_ts=1, started_ts=1)
        for about in ({'what': ABOUT['what']}, dict(ABOUT, learn=''), dict(ABOUT, series='   '),
                      {'what': ABOUT['what'], 'learn': ABOUT['learn'], 'series': None}):
            with self.subTest(about), self.assertRaises(J.BadJob):
                J.require_description(J.check(dict(raw, about=about)))
        with self.assertRaises(J.BadJob):
            J.require_description(J.check(raw))                              # none at all

    def test_only_a_job_that_is_on_is_asked(self):
        # Only a job that is on can be started. A stopped or finished one stays readable, so that
        # `job.py stop`, `show` and `results` still work on it; starting it again turns it on, and the
        # node asks then. The proof is the search itself and has its own rows.
        program = UNDESCRIBED['program']
        proof = dict(t_min=9, t_max=9, proof=True, queue='s3://bucket/queue/t9')
        good, bad = store_of(on=program, stopped=dict(program, state='stopped'),
                             done=dict(program, state='done'), proof=proof).jobs()
        self.assertEqual((sorted(good), sorted(bad)), (['done', 'proof', 'stopped'], ['on']))


class RunnersRefuseUndescribedRuns(unittest.TestCase):
    """The node's runners ask again, for a run that was started some other way (docs/TEST_RUNS.md)."""

    SELFTEST = 'post-fast-n1-1735000000'        # the shape of a run id that run.sh gives its self-test

    def refusal(self, run_id='r-1', **env):
        return run_about.refusal('/no/such/run.json', run_id, env)

    def test_only_the_nodes_own_selftest_goes_without(self):
        self.assertIsNone(self.refusal(self.SELFTEST, PISOT_TEST_KIND='post-fast'))     # run.sh, at power-on
        shapes = {
            'a job that calls itself post-': (self.SELFTEST, dict(PISOT_TEST_KIND='post-fast', PISOT_JOB_ID='j-1')),
            'a post- kind with another id':  ('r-1', dict(PISOT_TEST_KIND='post-fast')),
            'a post- id with another kind':  (self.SELFTEST, dict(PISOT_TEST_KIND='verification')),
            'no kind at all':                (self.SELFTEST, {}),
        }
        for setting in run_about.NOT_A_SELFTEST:
            shapes[f'a self-test shape plus {setting}'] = (
                self.SELFTEST, {'PISOT_TEST_KIND': 'post-fast', setting: 'x'})
        for name, (run_id, env) in shapes.items():
            with self.subTest(name):
                self.assertIn('plain-English description', self.refusal(run_id, **env) or '')

    def test_every_kind_of_job_is_refused_without_one(self):
        for kind in ('', 'verification', 'program', 'watch', 'benchmark', 'post-x', 'post-fast'):
            with self.subTest(kind):
                self.assertIn('plain-English description',
                              self.refusal(PISOT_TEST_KIND=kind, PISOT_JOB_ID='j-1') or '')

    def test_a_description_that_fits_the_rules_is_enough(self):
        env = {'PISOT_TEST_KIND': 'verification', 'PISOT_JOB_ID': 'j-1', run_about.ENV: run_about.encode(ABOUT)}
        self.assertEqual(run_about.problems(ABOUT), [])
        self.assertIsNone(self.refusal(**env))

    @unittest.skipUnless(hasattr(signal, 'SIGUSR1'), 'the runners are for Linux nodes')
    def test_the_program_runner_starts_nothing_without_one(self):
        import program_job
        with tempfile.TemporaryDirectory() as d:
            run_dir = os.path.join(d, 'run')
            a = type('A', (), {'run_dir': run_dir, 'src': d, 'workers': 1, 'sync_sec': 300, 'tick': 0.05,
                               'aws': 'aws'})()
            env = {'PISOT_JOB_ID': 'j-1', 'PISOT_NODE_NAME': 'n1', 'PISOT_TEST_KIND': 'post-x',
                   'PISOT_TEST_PROGRAM': '["gen/drive.py"]', 'PISOT_TEST_CODE': SHA}
            self.assertEqual(program_job.Run(a, env).main(), 2)
            self.assertFalse(os.path.exists(run_dir), 'it made its folder before it asked')

    def test_every_runner_the_stray_guard_knows_asks(self):
        # strays.SEARCH_SCRIPTS is the list of programs that do a node's work. A new one lands there
        # (or the guard would not see it), and so it has to ask, as the rest do.
        runners = sorted(strays.SEARCH_SCRIPTS)
        for name in runners:
            with self.subTest(name):
                found = [os.path.join(REPO, d, name) for d in ('cluster/node', 'muse-resume/pipeline')
                         if os.path.isfile(os.path.join(REPO, d, name))]
                self.assertEqual(len(found), 1, f'{name}: where is it? Fix this test or the list.')
                calls = [t for _, t in code_lines(found[0]) if re.search(r'\brefusal\(', t)]
                self.assertTrue(calls, f'{name} can start work but never asks for the description '
                                       '(run_about.refusal, as check_run.py does)')


class NoOpenDoorsAreLeft(unittest.TestCase):
    def test_the_list_of_open_doors_is_empty(self):
        self.assertEqual(OUTSIDE_THE_HARNESS, {}, (
            'OUTSIDE_THE_HARNESS stays empty. Run node work through the cluster job system so you get '
            'dashboard visibility, answer checks, cost tracking, and verdict.json:\n'
            '  - test a cut:      job.py measure-cut <id> --searcher <ref> --what ... --learn ... --series ...\n'
            '  - check parity:    job.py check-parity <id> --searcher <ref> --what ... --learn ... --series ...\n'
            '  - estimate cost:   job.py estimate-cost <id> --t <14..17> --what ... --learn ... --series ...\n'
            '  - custom program:  job.py start <id> --program ... --code ... --what ... --learn ... --series ...\n'
            'See docs/JOBS.md. A script that only starts, stops or copies joins HARNESS with its reason, '
            'in a pull request that Drew reads.'))


class OnlyTheOpsFolderLoadsTheLibrary(unittest.TestCase):
    """cluster/ops/lib.sh defines node_ssh. Two lines in a shell (load the library, call node_ssh) do
    what a deleted door script did, so the files that load it are kept to cluster/ops/ and a short list."""

    def loaders(self):
        found = set()
        for rel in scripts(tests=True):
            if rel == THIS_FILE or rel.startswith('cluster/ops/'):
                continue
            if any(LOADS_LIB.search(text) for _, text in code_lines(rel)):
                found.add(rel)
        return found

    def test_nothing_outside_the_ops_folder_loads_the_library_but_the_listed_files(self):
        new = sorted(self.loaders() - set(LIBRARY_USERS))
        self.assertEqual(new, [], (
            'These files load cluster/ops/lib.sh from outside cluster/ops/: ' + ', '.join(new) + '.\n'
            'It defines node_ssh, which sends any text to a node. Put the step in a script under cluster/ops/ '
            'or run it as a job (docs/JOBS.md). A file that passes only text it writes itself may join '
            'LIBRARY_USERS, with its reason, in a pull request that Drew reads.'))

    def test_a_file_that_stopped_loading_the_library_leaves_the_list(self):
        stale = sorted(set(LIBRARY_USERS) - self.loaders())
        self.assertEqual(stale, [], 'no longer loads lib.sh, or gone: take it off LIBRARY_USERS: ' + ', '.join(stale))

    def test_every_entry_says_why(self):
        for rel, why in LIBRARY_USERS.items():
            self.assertGreater(len(why.split()), 4, rel)

    def test_the_scan_sees_the_forms_it_claims_to(self):
        for text in ('. ./lib.sh', 'source cluster/ops/lib.sh', 'cd x && . ./lib.sh && load_cluster a',
                     "cmd = ['bash', '-c', f'. \"$1/lib.sh\"; load_cluster \"$2\"']", 'x; source "$OPS/lib.sh"',
                     '(. lib.sh; node_state)', '. "$here/lib.sh"'):
            with self.subTest(text):
                self.assertTrue(LOADS_LIB.search(text), text)
        for text in ('shutil.copy(os.path.join(REPO, "cluster", "ops", "lib.sh"), d)', 'see cluster/ops/lib.sh for node_state',
                     'hashlib.sha256(x).hexdigest()', 'import lib', 'echo "run . ./other.sh"', 'cluster/ops/lib.sh',
                     'x = "cluster/ops/lib.sh"'):
            with self.subTest(text):
                self.assertIsNone(LOADS_LIB.search(text), text)


class Wiring(unittest.TestCase):
    """Pieces the classes above lean on, which a quiet edit could disconnect."""

    def test_the_selftest_starts_without_a_job_id(self):
        # run_about.is_selftest refuses the waiver when PISOT_JOB_ID is set, so run.sh must clear it
        # for the self-test, or a node with that setting would fail its own power-on test.
        line = next(t for _, t in code_lines('cluster/node/run.sh') if t.lstrip().startswith('env PISOT_JOBS='))
        self.assertIn('PISOT_JOB_ID=', line)
        for name in ('PISOT_TEST_PROGRAM=', 'PISOT_TEST_FOREIGN=', 'PISOT_TEST_CERTS=', 'PISOT_TEST_RECHECK=',
                     'PISOT_TEST_SURVIVORS='):
            self.assertIn(name, ' '.join(t for _, t in code_lines('cluster/node/run.sh')))

    def test_the_node_reads_the_list_through_the_gate(self):
        src = '\n'.join(t for _, t in code_lines('cluster/jobs.py'))
        self.assertIn('require_description(check(raw))', src, 'JobStore.jobs() no longer asks for a description')

    def test_node_services_are_named_so_the_cpu_meter_counts_them(self):
        # muse-resume/pipeline/unmanaged_activity.py counts everything outside a pisot*.service as
        # "unmanaged activity". A node unit with another name would make its own work look unmanaged.
        folder = os.path.join(REPO, 'cluster', 'node')
        units = [n for n in os.listdir(folder) if n.endswith('.service')]
        self.assertTrue(units)
        for name in units:
            self.assertTrue(name.startswith('pisot'), name)


# ---- the doors ---------------------------------------------------------------------------------

SKIP_DIRS = {'.git', '__pycache__', 'node_modules', 'target', '.venv', 'venv', 'archive'}
SCRIPT_END = ('.sh', '.bash', '.py', '.js', '.yml', '.yaml')
# A line that can run a command on a node, copy a file to or from one, or hand a new node a script.
DOOR = re.compile(
    r'\bnode_ssh\b|\bnode_scp_from\b'
    r'|\bgcloud\b.*\bcompute\s+(?:ssh|scp)\b|\baws\s+ssm\b|\bsend[_-]command\b|\binstance-agent\b'
    r'|--user-data(?:-file)?\b|--metadata-from-file\b|\bstartup-script\b'
    r'|(?<![\w./-])(?:ssh|scp|sshpass)\s+(?:-[A-Za-z]|["\'$({]|[\w.-]+@|[\w.-]+\s+["\'])'
    r'|(?<![\w./-])(?:scp|rsync)\b.*\S@[\w.${}-]+:'                 # a copy to or from user@host:
    r'|["\'](?:[\w./-]*/)?(?:ssh|scp|sshpass)["\']'
    r'|(?<![\w.-])(?:node_do|q|put|getfile)\.sh\b')
# Ways to leave something running on a node after the connection closes.
DETACH = re.compile(r'\bnohup\b|\bsetsid\b|\bsystemd-run\b|\btmux\b|\bscreen\s+-')
BACKGROUND = re.compile(r'(?<![&>])&\s*[\'"]?\s*$')
# Starting a node's own search programs. Naming one to look for it (`pgrep -f`) is not starting it.
LAUNCHES = re.compile(r'(?:python3?\s+(?:-u\s+)?|bash\s+|exec\s+|\./)\S*\b'
                      r'(?:worker|check_run|certcheck_run|recheck_run|program_job)\.py\b|\./enum_q\b')

# The harness: it starts and stops nodes, writes the settings a job or test run is given, and
# collects what they leave. Work that follows arrives through the node's job loop or test settings,
# which ask for the description (run_about.refusal, JobStore.jobs); a test below keeps these scripts
# from starting any themselves.
HARNESS = {
    'cluster/ops/lib.sh': 'defines node_ssh and node_scp_from; start, stop, drain and state checks',
    'cluster/ops/deploy.sh': 'creates a node whose first boot installs the agent; refuses a test run with no description',
    'cluster/ops/release.sh': 'ends a hold on a node (settings and a restart of its service)',
    'cluster/ops/set_env.sh': 'changes one allowlisted line of a running node\'s node.env (a drain and a restart of its service); refuses every other key',
    'cluster/ops/stop.sh': 'drains a node, then powers it off',
    'cluster/ops/teardown.sh': 'drains a node, copies its data off, then deletes it',
    'cluster/ops/update.sh': 'drains a node and restarts it on newer code',
    'cluster/ops/snapshot_mount_setup.sh': 'installs, checks or removes one root-owned mount helper and its sudoers rule on a running node; runs no search and no job',
}

# The doors the audit of 2026-12-26 found open: scripts that run a command, or a whole script, on a
# node over plain SSH, outside the queue, the worker and the dashboard. They were all removed or
# moved onto `job.py start --program` (docs/JOBS.md), and NoOpenDoorsAreLeft keeps this empty: a new
# script that runs a command on a node is a job, or joins HARNESS with its reason.
OUTSIDE_THE_HARNESS = {}

# The only places outside cluster/ops/ that load cluster/ops/lib.sh, the library that defines
# `node_ssh` (it sends any text to a node). Each one passes only text that it writes itself, so none
# is a way for a person to run their own command. This list may only shrink.
LIBRARY_USERS = {
    'cluster/orchestrator/watchdog.py': 'the orchestrator reads a cluster\'s settings and node state and starts a node, with three fixed snippets',
    'checks/check_fleet.py': 'check_fleet --refresh reads a node\'s power state with one fixed snippet (node_state)',
}
# Loading the library in a shell: `. lib.sh`, `. ./lib.sh`, `. "$1/lib.sh"`, `source ops/lib.sh`,
# alone on a line, after `;`, `&&`, `|`, `(`, or inside a quoted string handed to `bash -c`.
LOADS_LIB = re.compile(r'(?:^|[\s;&|(\'"`])(?:\.|source)\s+["\']?[^\s"\';&|)]*\blib\.sh\b')

THIS_FILE = os.path.relpath(os.path.abspath(__file__), REPO).replace(os.sep, '/')


def code_lines(rel):
    """(line number, text) of the lines of a file that are not comments."""
    with open(os.path.join(REPO, rel), encoding='utf-8', errors='replace') as f:
        return [(i, ln) for i, ln in enumerate(f.read().splitlines(), 1) if not ln.lstrip().startswith('#')]


def remote_lines(rel):
    """The lines of a script that run on a node: each line with a door in it, and the body of any
    here-document that line sends (`node_ssh 'sudo bash -s' <<EOF ... EOF`)."""
    out, end = [], None
    for n, text in code_lines(rel):
        if end is not None:
            if text.strip() == end:
                end = None
            else:
                out.append((n, text))
            continue
        if DOOR.search(text):
            out.append((n, text))
            m = re.search(r'<<-?\s*[\'"]?(\w+)[\'"]?', text)
            end = m.group(1) if m else None
    return out


def scripts(tests=False):
    """Every script in the repository that could run on a laptop or PC, except tests unless asked.
    The files git knows (tracked, or new and not ignored); the folder walk when git is not there."""
    try:
        out = subprocess.run(['git', 'ls-files', '--cached', '--others', '--exclude-standard'], cwd=REPO,
                             capture_output=True, text=True, check=True, timeout=60).stdout
        names = [n for n in out.splitlines() if n]
    except (OSError, subprocess.SubprocessError):
        names = []
        for top, dirs, files in os.walk(REPO):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
            names += [os.path.relpath(os.path.join(top, f), REPO).replace(os.sep, '/') for f in files]
    for rel in names:
        base = os.path.basename(rel)
        if (base.endswith(SCRIPT_END) or base == 'Makefile') and (tests or not base.startswith('test_')) \
                and not SKIP_DIRS & set(rel.split('/')) and os.path.isfile(os.path.join(REPO, rel)):
            yield rel


class NoUnlistedWayToRunOnANode(unittest.TestCase):
    def found(self):
        return {rel for rel in scripts() if rel != THIS_FILE and any(DOOR.search(t) for _, t in code_lines(rel))}

    def test_every_way_in_is_on_one_of_the_two_lists(self):
        found = self.found()
        known = set(HARNESS) | set(OUTSIDE_THE_HARNESS)
        new = sorted(found - known)
        self.assertEqual(new, [], (
            'A script can run commands on a node (or hand one a script), and is on neither list: ' + ', '.join(new) + '.\n'
            'Use a cluster intent recipe or program job so the dashboard shows it with answer checks, '
            'cost tracking, and verdict.json:\n'
            '  - test a cut:      job.py measure-cut <id> --searcher <ref> --what ... --learn ... --series ...\n'
            '  - check parity:    job.py check-parity <id> --searcher <ref> --what ... --learn ... --series ...\n'
            '  - estimate cost:   job.py estimate-cost <id> --t <14..17> --what ... --learn ... --series ...\n'
            '  - custom program:  job.py start <id> --program ... --code ... --what ... --learn ... --series ...\n'
            'See docs/JOBS.md. A script that only starts, stops or copies may join HARNESS, with its reason, '
            'in a pull request that Drew reads. This catches the usual ways in (ssh, scp, rsync, node_ssh, '
            'gcloud compute ssh, --user-data); it cannot catch every possible one.'))

    def test_a_script_that_stopped_being_a_way_in_leaves_its_list(self):
        stale = sorted((set(HARNESS) | set(OUTSIDE_THE_HARNESS)) - self.found())
        self.assertEqual(stale, [], 'no longer a way onto a node, or gone: take it off the list: ' + ', '.join(stale))

    def test_the_two_lists_are_apart_and_every_entry_says_why(self):
        self.assertEqual(set(HARNESS) & set(OUTSIDE_THE_HARNESS), set())
        for table in (HARNESS, OUTSIDE_THE_HARNESS):
            for rel, why in table.items():
                self.assertGreater(len(why.split()), 2, rel)

    def test_the_harness_leaves_nothing_running_and_starts_no_search(self):
        for rel in sorted(HARNESS):
            for n, text in code_lines(rel):
                with self.subTest(f'{rel}:{n}'):
                    self.assertIsNone(DETACH.search(text), f'{rel}:{n} leaves a program running on a node: {text.strip()}')
            for n, text in remote_lines(rel):
                with self.subTest(f'{rel}:{n} (on the node)'):
                    self.assertIsNone(LAUNCHES.search(text),
                                      f'{rel}:{n} starts a search program from the outside: {text.strip()}')
                    self.assertIsNone(BACKGROUND.search(text),
                                      f'{rel}:{n} sends a command to the background on a node: {text.strip()}')

    def test_the_scan_sees_the_forms_it_claims_to(self):
        # The patterns are the whole of this check, so they are checked too.
        for text in ('node_ssh "ls"', 'ssh -i key ubuntu@host true', 'ssh node1 "ls"', 'ssh ubuntu@h ls',
                     'subprocess.run(f"ssh {h} cmd")', "['/usr/bin/ssh', h]", 'scp file ubuntu@h:/tmp', 'rsync -a x ubuntu@h:',
                     'client.send_command(x)', 'gcloud --project p compute ssh x', 'gcloud compute scp a b',
                     'aws ssm send-command', 'oci compute instance-agent command create',
                     'run-instances --user-data file://x', 'bash node_do.sh c cmd', '../ops/q.sh c s'):
            with self.subTest(text):
                self.assertTrue(DOOR.search(text), text)
        for text in ('wait_ssh || die', 'echo "ssh is up"', 'sshd_config', 'SSH_OPTS=(-o x)', 'grep -q ssh_key x',
                     'gcloud storage rsync -r gs://b/x /tmp/x', "[gcloud, 'storage', 'rsync', '-r', uri, tmp]"):
            with self.subTest(text):
                self.assertIsNone(DOOR.search(text), text)
        self.assertTrue(LAUNCHES.search('nohup python3 -u worker.py --t-min 9 &'))
        self.assertTrue(LAUNCHES.search('cd x && ./enum_q 9 1 7'))
        self.assertIsNone(LAUNCHES.search("pgrep -f '[w]orker.py' >/dev/null"))
        self.assertTrue(BACKGROUND.search("node_ssh 'cmd &'"))
        self.assertIsNone(BACKGROUND.search('node_ssh "a && b"'))


if __name__ == '__main__':
    unittest.main()
