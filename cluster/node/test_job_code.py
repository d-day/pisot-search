"""Tests for cluster/node/job_code.sh, the checkout a pinned job runs from, using throw-away git repos
(no network, no cloud). The run.sh and build_linux.sh in them are stand-ins that only write down what they saw.

Run on Linux/WSL:  python3 -m unittest cluster.node.test_job_code -v
"""
import os, shutil, signal, subprocess, tempfile, time, unittest

JOB_CODE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "job_code.sh")
P = "muse-resume/pipeline"
GUARD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", P, "switch_guard.py")
OLD_SWITCHES = "SEARCH_SWITCHES = {'enum_q_version': 1, 'caps_version': 2, 'qcache_reuse': 3}\n"
NEW_SWITCHES = "SEARCH_SWITCHES = {'enum_q_version': 1, 'caps_version': 2, 'qcache_reuse': 3, 'enum_env': 4}\n"
FAKE_RUN = '#!/bin/bash\necho "$PISOT_SRC $(cat "$PISOT_SRC/VERSION")" > "$PISOT_DATA/ran"\nexit 0\n'
FAKE_BUILD = ('#!/bin/bash\nROOT="$(cd "$(dirname "$0")/.." && pwd)"\n'
              'cp "$ROOT/%s/enum_q.c" "$ROOT/%s/enum_q" && chmod +x "$ROOT/%s/enum_q"\n' % (P, P, P))


def sh(cmd, cwd=None, env=None, check=True):
    p = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True)
    if check and p.returncode:
        raise RuntimeError(f"{cmd}: {p.stderr}{p.stdout}")
    return p


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def put(path, text, mode=0o644):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", newline="\n") as f:
        f.write(text)
    os.chmod(path, mode)


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.origin = os.path.join(self.tmp, "origin")
        self.src = os.path.join(self.tmp, "src")
        self.data = os.path.join(self.tmp, "data")
        os.makedirs(self.data)
        sh(["git", "init", "-q", "-b", "main", self.origin])
        for k, v in (("user.email", "t@t"), ("user.name", "t"), ("uploadpack.allowReachableSHA1InWant", "true")):
            sh(["git", "config", k, v], cwd=self.origin)
        self.c1 = self.commit("one", VERSION="one\n", c="int one;\n")
        self.env = dict(os.environ, PISOT_DATA=self.data, PISOT_PIN_KEEP="3", PISOT_PIN_FETCH_WAIT="0")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def commit(self, msg, **files):
        """A commit on origin; VERSION and enum_q.c (c) change, the stand-in scripts stay. floor=False: one from before
        job_code.sh existed, the oldest code a job may be pinned to."""
        put(os.path.join(self.origin, "VERSION"), files.get("VERSION", msg + "\n"))
        put(os.path.join(self.origin, P, "enum_q.c"), files.get("c", "int main(){}\n"))
        put(os.path.join(self.origin, "cluster/build_linux.sh"), files.get("build", FAKE_BUILD), 0o755)
        put(os.path.join(self.origin, "cluster/node/run.sh"), files.get("run", FAKE_RUN), 0o755)
        put(os.path.join(self.origin, P, "switch_guard.py"), read(GUARD), 0o755)   # the real one
        if "row_origin" in files:                            # the switches this commit's row_origin.py defines
            put(os.path.join(self.origin, P, "row_origin.py"), files["row_origin"])
        floor = os.path.join(self.origin, "cluster/node/job_code.sh")
        if files.get("floor", True):
            put(floor, "#!/bin/bash\n", 0o755)
        elif os.path.exists(floor):
            os.remove(floor)
        sh(["git", "add", "-A"], cwd=self.origin)
        sh(["git", "commit", "-q", "-m", msg], cwd=self.origin)
        return sh(["git", "rev-parse", "HEAD"], cwd=self.origin).stdout.strip()

    def clone(self):
        """The node's own shallow checkout of origin's tip, with the binary and mark update.sh leaves."""
        sh(["git", "clone", "-q", "--depth=1", "file://" + self.origin, self.src])
        for k, v in (("user.email", "t@t"), ("user.name", "t")):
            sh(["git", "config", k, v], cwd=self.src)
        shutil.copyfile(os.path.join(self.src, P, "enum_q.c"), os.path.join(self.src, P, "enum_q"))
        os.chmod(os.path.join(self.src, P, "enum_q"), 0o755)
        blob = sh(["git", "rev-parse", f"HEAD:{P}/enum_q.c"], cwd=self.src).stdout.strip()
        put(os.path.join(self.src, P, ".enum_q.sha"), blob + "\n")

    def update_src(self):
        """What update.sh does to the node's checkout: fetch the tip, detach to it."""
        sh(["git", "fetch", "-q", "--depth=1", "origin", "main"], cwd=self.src)
        sh(["git", "checkout", "-q", "--detach", "FETCH_HEAD"], cwd=self.src)

    def run_pin(self, pin, **env):
        return subprocess.run(["bash", JOB_CODE, self.src, self.data, pin], env=dict(self.env, **env),
                              capture_output=True, text=True, timeout=60)

    def tree(self, pin):
        return os.path.join(self.data, "code", pin)

    def ran(self):
        with open(os.path.join(self.data, "ran")) as f:
            return f.read().split()


class Checkout(Case):
    def test_the_job_runs_from_a_checkout_of_its_commit_not_the_nodes_code(self):
        self.c2 = self.commit("two", VERSION="two\n", c="int two;\n")
        self.clone()                                         # the node is on two
        p = self.run_pin(self.c1)
        self.assertEqual(p.returncode, 0, p.stderr + p.stdout)
        self.assertEqual(self.ran(), [self.tree(self.c1), "one"])   # one: the pin; the node's code says two
        self.assertIn("checkout=made fetched=yes", p.stdout)        # a shallow node had to fetch it by id
        self.assertTrue(os.path.exists(os.path.join(self.tree(self.c1), ".pin_ready")))

    def test_the_pin_line_is_also_in_the_workers_log_where_the_result_copy_finds_it(self):
        self.clone()
        self.assertEqual(self.run_pin(self.c1).returncode, 0)
        self.assertEqual(self.run_pin(self.c1).returncode, 0)
        with open(os.path.join(self.data, "worker.log")) as f:
            lines = [x for x in f.read().splitlines() if x.startswith("[pin] ready")]
        self.assertEqual(len(lines), 2)                      # one for each start, appended, not overwritten
        self.assertIn("checkout=made", lines[0])
        self.assertIn("checkout=reused", lines[1])

    def test_a_second_start_reuses_the_checkout(self):
        self.clone()
        self.assertEqual(self.run_pin(self.c1).returncode, 0)
        p = self.run_pin(self.c1)
        self.assertIn("checkout=reused", p.stdout)
        self.assertIn("fetched=no", p.stdout)
        self.assertEqual(self.ran()[1], "one")

    def test_updating_the_nodes_own_code_leaves_the_checkout_alone(self):
        self.clone()
        self.assertEqual(self.run_pin(self.c1).returncode, 0)
        self.commit("two", VERSION="two\n", c="int two;\n")
        self.update_src()                                    # the node moves on, as update.sh would
        self.assertEqual(sh(["git", "log", "-1", "--format=%H"], cwd=self.tree(self.c1)).stdout.strip(), self.c1)
        with open(os.path.join(self.tree(self.c1), "VERSION")) as f:
            self.assertEqual(f.read(), "one\n")
        p = self.run_pin(self.c1)                            # a resumed job: still the pin
        self.assertIn("checkout=reused", p.stdout)
        self.assertEqual(self.ran()[1], "one")

    def test_enum_q_is_copied_when_the_source_is_the_same_and_built_when_it_is_not(self):
        self.c2 = self.commit("two", c="int two;\n")
        self.c3 = self.commit("three", c="int two;\n")        # same enum_q.c as two
        self.clone()                                         # the node is on three, binary built from it
        p = self.run_pin(self.c2)
        self.assertIn("enum_q=copied", p.stdout)
        p = self.run_pin(self.c1)
        self.assertIn("enum_q=built", p.stdout)
        with open(os.path.join(self.tree(self.c1), P, "enum_q")) as f:
            self.assertEqual(f.read(), "int one;\n")         # built here from the pinned source

    def test_a_binary_the_node_did_not_mark_as_built_from_its_source_is_not_trusted(self):
        self.clone()
        os.remove(os.path.join(self.src, P, ".enum_q.sha"))
        self.assertIn("enum_q=built", self.run_pin(self.c1).stdout)

    def test_a_bad_commit_id_is_refused_before_anything_is_made(self):
        self.clone()
        for bad in ("main", self.c1[:7], self.c1.upper(), "../x", ""):
            p = self.run_pin(bad)
            self.assertEqual(p.returncode, 2, bad)
        self.assertFalse(os.path.exists(os.path.join(self.data, "code")))


class Safety(Case):
    def test_code_from_before_test_jobs_is_refused_because_it_would_do_the_job_as_proof_work(self):
        old = self.commit("old", floor=False)                # no cluster/node/job_code.sh: older than the first pinnable code
        self.commit("tip", c="int tip;\n")
        self.clone()
        p = self.run_pin(old)
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        self.assertIn("older than the first code a job can be pinned to", p.stdout)
        self.assertFalse(os.path.exists(os.path.join(self.data, "ran")))       # its run.sh was never started
        self.assertEqual(os.listdir(os.path.join(self.data, "code")), [])      # and no checkout was made

    def test_the_pin_fetch_never_leaves_its_commit_in_FETCH_HEAD_for_update_sh_to_read(self):
        self.commit("tip", c="int tip;\n")
        self.clone()
        self.update_src()                                    # update.sh's own fetch: FETCH_HEAD is the node's tip
        with open(os.path.join(self.src, ".git", "FETCH_HEAD")) as f:
            before = f.read()
        self.assertIn("fetched=yes", self.run_pin(self.c1).stdout)
        with open(os.path.join(self.src, ".git", "FETCH_HEAD")) as f:
            self.assertEqual(f.read(), before)

    def test_a_bad_keep_setting_falls_back_to_a_safe_one(self):
        self.clone()
        for keep in ("08", "x", "0", ""):
            p = self.run_pin(self.c1, PISOT_PIN_KEEP=keep)
            self.assertEqual(p.returncode, 0, (keep, p.stderr))
            self.assertNotIn("too great", p.stderr)


class Failures(Case):
    def test_a_commit_the_origin_does_not_have_leaves_no_checkout(self):
        self.clone()
        p = self.run_pin("0" * 40)
        self.assertEqual(p.returncode, 1)
        self.assertIn("cannot fetch", p.stdout)
        self.assertEqual(os.listdir(os.path.join(self.data, "code")), [])

    def test_a_failed_build_is_not_marked_ready_and_the_next_start_tries_again(self):
        bad = self.commit("bad", c="int bad;\n", build="#!/bin/bash\necho compiler broke\nexit 3\n")
        self.commit("tip", c="int tip;\n")                   # the node is on newer code, so its binary does not serve
        self.clone()
        p = self.run_pin(bad)
        self.assertEqual(p.returncode, 1)
        self.assertIn("the build failed", p.stdout)
        self.assertIn("compiler broke", p.stdout)
        self.assertFalse(os.path.exists(os.path.join(self.tree(bad), ".pin_ready")))
        p = self.run_pin(bad)                                # not taken for a ready checkout
        self.assertEqual(p.returncode, 1)
        self.assertIn("the build failed", p.stdout)
        self.assertFalse(os.path.exists(os.path.join(self.data, "ran")))        # run.sh was never started

    def test_a_checkout_that_a_kill_left_locked_does_not_block_the_pin_for_good(self):
        self.clone()
        self.assertEqual(self.run_pin(self.c1).returncode, 0)
        # What a power cut during `git worktree add` leaves: git's record, locked "initializing", and no folder.
        sh(["git", "worktree", "lock", "--reason", "initializing", self.tree(self.c1)], cwd=self.src)
        shutil.rmtree(self.tree(self.c1))
        p = self.run_pin(self.c1)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("checkout=made", p.stdout)
        self.assertEqual(self.ran()[1], "one")

    def test_a_short_outage_of_origin_does_not_lose_the_job_a_crash(self):
        self.commit("tip", c="int tip;\n")
        self.clone()
        real = shutil.which("git")
        shim = os.path.join(self.tmp, "shim")
        counter = os.path.join(self.tmp, "fetches")
        put(os.path.join(shim, "git"),
            '#!/bin/bash\ncase " $* " in *" fetch "*) n=$(cat "%s" 2>/dev/null || echo 0); echo $((n+1)) > "%s"; '
            '[ "$n" -ge 2 ] || exit 1 ;; esac\nexec "%s" "$@"\n' % (counter, counter, real), 0o755)
        p = self.run_pin(self.c1, PATH=shim + os.pathsep + os.environ["PATH"], PISOT_PIN_FETCH_WAIT="0")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)      # the third try got through
        self.assertIn("fetched=yes", p.stdout)
        with open(counter) as f:
            self.assertEqual(f.read().strip(), "3")
        p = self.run_pin("0" * 40, PATH=shim + os.pathsep + os.environ["PATH"], PISOT_PIN_FETCH_WAIT="0")
        self.assertEqual(p.returncode, 1)                           # a commit that is not there is still given up on

    def test_a_stop_while_building_ends_the_build_and_leaves_nothing_ready(self):
        slow = self.commit("slow", c="int slow;\n",
                           build='#!/bin/bash\necho $$ > "$PISOT_DATA/build.pid"\nsleep 60\n')
        self.commit("tip", c="int tip;\n")                   # the node is on newer code, so its binary does not serve
        self.clone()
        kid = subprocess.Popen(["bash", JOB_CODE, self.src, self.data, slow], env=self.env,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        pidfile = os.path.join(self.data, "build.pid")
        for _ in range(100):
            if os.path.exists(pidfile):
                break
            time.sleep(0.1)
        self.assertTrue(os.path.exists(pidfile), "the build never started")
        started = time.time()
        kid.send_signal(signal.SIGTERM)
        out, _ = kid.communicate(timeout=20)
        self.assertEqual(kid.returncode, 75, out)
        self.assertLess(time.time() - started, 10)
        self.assertFalse(os.path.exists(os.path.join(self.tree(slow), ".pin_ready")))
        time.sleep(0.3)
        with open(pidfile) as f:
            pid = int(f.read())
        with self.assertRaises(ProcessLookupError):          # the build itself ended, not only the script
            os.kill(pid, 0)


class Cleanup(Case):
    def test_only_the_newest_few_checkouts_are_kept_and_the_shared_checkpoints_survive(self):
        pins = [self.c1]
        for n in ("two", "three", "four"):
            pins.append(self.commit(n, c="int %s;\n" % n))
        self.clone()
        ckpt = os.path.join(self.data, "q_search_checkpoint")
        put(os.path.join(ckpt, "split_0.json"), "{}")
        for i, pin in enumerate(pins):
            p = self.run_pin(pin, PISOT_PIN_KEEP="2")
            self.assertEqual(p.returncode, 0, p.stderr + p.stdout)
            # run.sh links the shared checkpoint folder into the checkout it runs from
            os.symlink(ckpt, os.path.join(self.tree(pin), P, "q_search_checkpoint"))
            os.utime(os.path.join(self.tree(pin), ".pin_ready"), (1000 + i, 1000 + i))
        p = self.run_pin(pins[3], PISOT_PIN_KEEP="2")
        self.assertEqual(sorted(os.listdir(os.path.join(self.data, "code"))), sorted(pins[2:]))
        self.assertTrue(os.path.exists(os.path.join(ckpt, "split_0.json")))   # unlinked, not followed
        worktrees = sh(["git", "worktree", "list", "--porcelain"], cwd=self.src).stdout
        self.assertNotIn(pins[0], worktrees)

    def test_the_checkout_about_to_run_is_never_the_one_cleaned_up(self):
        self.c2 = self.commit("two", c="int two;\n")
        self.clone()
        self.assertEqual(self.run_pin(self.c2).returncode, 0)
        os.utime(os.path.join(self.tree(self.c2), ".pin_ready"), (time.time() + 3600, time.time() + 3600))   # a clock that jumped
        p = self.run_pin(self.c1, PISOT_PIN_KEEP="1")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(os.listdir(os.path.join(self.data, "code")), [self.c1])
        self.assertEqual(self.ran()[1], "one")

    def test_a_half_made_checkout_of_another_commit_is_dropped(self):
        self.clone()
        os.makedirs(os.path.join(self.data, "code", "f" * 40, "junk"))
        self.assertEqual(self.run_pin(self.c1).returncode, 0)
        self.assertEqual(os.listdir(os.path.join(self.data, "code")), [self.c1])


class SearchSwitches(Case):
    """From t = 14 a proof job needs every search switch on its records (muse-resume/pipeline/switch_guard.py): the node
    refuses, before run.sh starts, a pinned checkout that cannot write one (#942)."""

    def setUp(self):
        super().setUp()
        self.old = self.commit("old", row_origin=OLD_SWITCHES)
        self.new = self.commit("new", row_origin=NEW_SWITCHES)
        self.clone()                                         # the node's own code is the newer one

    def proof(self, pin, t_max, **env):
        return self.run_pin(pin, PISOT_MODE="proof", PISOT_T_MAX=str(t_max), **env)

    def test_an_old_pin_is_refused_for_a_proof_job_at_t14_and_run_sh_never_starts(self):
        p = self.proof(self.old, 14)
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)          # exit 2: the job's settings are refused
        self.assertIn("[pin] refused: ", p.stdout)                      # the line job_loop.last_refusal reads
        self.assertIn("enum_env", p.stdout)
        self.assertFalse(os.path.exists(os.path.join(self.data, "ran")))

    def test_a_new_pin_an_old_range_and_a_test_job_start_as_before(self):
        self.assertEqual(self.proof(self.new, 14).returncode, 0)
        self.assertEqual(self.proof(self.old, 13).returncode, 0)
        self.assertEqual(self.proof(self.old, 17, PISOT_ONLY_CELLS="B13.1.7").returncode, 0)
        p = self.run_pin(self.old, PISOT_MODE="speculative", PISOT_T_MAX="17")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)


if __name__ == "__main__":
    unittest.main()
