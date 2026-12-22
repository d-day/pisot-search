"""Tests for cluster/node/update.sh using throw-away git repos (no network, no cloud).

Run on Linux/WSL:  python3 -m unittest cluster/node/test_update.py -v
"""
import os, subprocess, tempfile, unittest, shutil

UPDATE_SH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "update.sh")
QS = "muse-resume/pipeline/q_search.py"
ENUM_C = "muse-resume/pipeline/enum_q.c"


def put(path, text, mode="w"):
    with open(path, mode, newline="\n") as f:
        f.write(text)


def sh(cmd, cwd=None, env=None, check=True):
    p = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True)
    if check and p.returncode:
        raise RuntimeError(f"{cmd}: {p.stderr}{p.stdout}")
    return p


class RepoCase(unittest.TestCase):
    """A throw-away origin and a shallow node checkout of it."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.origin = os.path.join(self.tmp, "origin")
        self.src = os.path.join(self.tmp, "src")
        self.data = os.path.join(self.tmp, "data")
        self.ckpt = os.path.join(self.tmp, "ckpt")
        os.makedirs(self.data); os.makedirs(self.ckpt)
        sh(["git", "init", "-q", "-b", "main", self.origin])
        for k, v in (("user.email", "t@t"), ("user.name", "t")):
            sh(["git", "config", k, v], cwd=self.origin)
        self.write_origin(QS, "ENUM_Q_VERSION = 1\n")
        self.write_origin(ENUM_C, "int main(){return 0;}\n")
        self.write_origin("cluster/build_linux.sh", "#!/bin/bash\ntouch \"$(dirname \"$0\")/../muse-resume/pipeline/enum_q\"\n")
        self.commit("v1")
        sh(["git", "clone", "-q", "--depth=1", "file://" + self.origin, self.src])
        for k, v in (("user.email", "t@t"), ("user.name", "t")):
            sh(["git", "config", k, v], cwd=self.src)
        binary = os.path.join(self.src, "muse-resume/pipeline/enum_q")
        put(binary, "#!/bin/sh\n"); os.chmod(binary, 0o755)
        self.env = dict(os.environ, PISOT_SRC=self.src, PISOT_DATA=self.data, PISOT_CKPT=self.ckpt,
                        PISOT_REF="main", PISOT_AUTO_UPDATE="1",
                        PISOT_NTFY_TOPIC="", NTFY_TOPIC="")  # never send real notices

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write_origin(self, rel, text):
        p = os.path.join(self.origin, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        put(p, text)

    def commit(self, msg):
        sh(["git", "add", "-A"], cwd=self.origin)
        sh(["git", "commit", "-q", "-m", msg], cwd=self.origin)

    def head(self):
        return sh(["git", "rev-parse", "HEAD"], cwd=self.src).stdout.strip()

    def origin_head(self):
        return sh(["git", "rev-parse", "HEAD"], cwd=self.origin).stdout.strip()

    def inflight(self, n=1):
        for i in range(n):
            put(os.path.join(self.ckpt, f"split_{i}.json"), "{}")

    def run_update(self, *args):
        p = sh(["bash", UPDATE_SH, *args], env=self.env, check=False)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        return p.stdout


class UpdateTest(RepoCase):
    def test_up_to_date(self):
        self.assertIn("up to date", self.run_update())

    def test_updates_when_nothing_in_flight(self):
        self.write_origin(QS, "ENUM_Q_VERSION = 2\n"); self.commit("v2")
        out = self.run_update()
        self.assertIn("updated", out)
        self.assertEqual(self.head(), self.origin_head())

    def test_holds_when_version_changes_and_work_in_flight(self):
        old = self.head(); self.inflight(3)
        self.write_origin(QS, "ENUM_Q_VERSION = 2\n"); self.commit("v2")
        out = self.run_update()
        self.assertIn("HOLD", out); self.assertIn("3 task(s)", out)
        self.assertEqual(self.head(), old)
        self.assertTrue(os.path.exists(os.path.join(self.data, "update_held")))

    def test_updates_when_version_same_even_with_work_in_flight(self):
        self.inflight(2)
        self.write_origin("README.md", "hi\n"); self.commit("docs")
        self.assertIn("updated", self.run_update())
        self.assertEqual(self.head(), self.origin_head())
        self.assertEqual(len(os.listdir(self.ckpt)), 2)  # checkpoints untouched

    def test_force_updates_despite_in_flight_work(self):
        self.inflight(1)
        self.write_origin(QS, "ENUM_Q_VERSION = 2\n"); self.commit("v2")
        self.assertIn("updated", self.run_update("--force"))
        self.assertEqual(self.head(), self.origin_head())

    def test_check_changes_nothing(self):
        old = self.head()
        self.write_origin("README.md", "hi\n"); self.commit("docs")
        self.assertIn("WOULD UPDATE", self.run_update("--check"))
        self.assertEqual(self.head(), old)

    def test_dirty_tracked_files_hold(self):
        old = self.head()
        put(os.path.join(self.src, QS), "# local edit\n", "a")
        self.write_origin("README.md", "hi\n"); self.commit("docs")
        self.assertIn("HOLD: tracked files", self.run_update())
        self.assertEqual(self.head(), old)
        with open(os.path.join(self.src, QS)) as f:
            self.assertIn("local edit", f.read())

    def test_runtime_written_progress_file_does_not_block_update(self):
        prog = "muse-resume/pipeline/progress_pipeline.txt"
        self.write_origin(prog, "v1\n"); self.commit("progress file")
        sh(["git", "pull", "-q", "--ff-only"], cwd=self.src)  # shallow clone: fetch it
        put(os.path.join(self.src, prog), "written by the worker\n")
        self.write_origin("README.md", "hi\n"); self.commit("docs")
        self.assertIn("updated", self.run_update())
        self.assertEqual(self.head(), self.origin_head())

    def test_fetch_failure_keeps_running(self):
        old = self.head()
        shutil.rmtree(self.origin)
        self.assertIn("cannot reach origin", self.run_update())
        self.assertEqual(self.head(), old)

    def test_rebuilds_only_when_enum_q_c_changes(self):
        binary = os.path.join(self.src, "muse-resume/pipeline/enum_q")
        os.utime(binary, (1, 1))
        self.write_origin("README.md", "hi\n"); self.commit("docs")
        self.assertNotIn("rebuilding", self.run_update())
        self.assertEqual(os.stat(binary).st_mtime, 1)
        self.write_origin(ENUM_C, "int main(){return 1;}\n"); self.commit("c")
        self.assertIn("rebuilding", self.run_update())
        self.assertGreater(os.stat(binary).st_mtime, 1)

    def test_build_failure_rolls_back(self):
        old = self.head()
        self.write_origin("cluster/build_linux.sh", "#!/bin/bash\nexit 1\n")
        self.write_origin(ENUM_C, "int main(){return 2;}\n"); self.commit("bad")
        out = self.run_update()
        self.assertIn("BUILD FAILED", out)
        self.assertEqual(self.head(), old)

    def test_auto_update_disabled(self):
        old = self.head(); self.env["PISOT_AUTO_UPDATE"] = "0"
        self.write_origin("README.md", "hi\n"); self.commit("docs")
        self.assertIn("disabled", self.run_update())
        self.assertEqual(self.head(), old)



# Stands in for muse-resume/pipeline/pisot_ntfy.py: logs each notice it is asked to send.
FAKE_NTFY = ("import os, sys\n"
             "line = ' '.join(sys.argv[1:]).replace(chr(10), ' | ')\n"
             "open(os.environ['NTFY_LOG'], 'a').write(line + chr(10))\n")


class UpdateNoticeTest(RepoCase):
    """update.sh's phone notices: code updated, update held (once), update failed."""

    def setUp(self):
        super().setUp()
        self.log = os.path.join(self.tmp, "ntfy.log")
        self.write_origin("muse-resume/pipeline/pisot_ntfy.py", FAKE_NTFY); self.commit("fake ntfy")
        self.run_update()   # the node now has the fake sender
        self.env.update(PISOT_NTFY_TOPIC="t", NTFY_LOG=self.log)

    def notices(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as f:
            return f.read().splitlines()

    def test_code_updated(self):
        self.write_origin("README.md", "hi\n"); self.commit("docs: say hi")
        self.run_update()
        [n] = self.notices()
        self.assertTrue(n.startswith("code_updated "), n)
        self.assertIn("subject=docs: say hi", n)

    def test_up_to_date_sends_nothing(self):
        self.run_update()
        self.assertEqual(self.notices(), [])

    def test_held_once_per_commit(self):
        self.inflight(2)
        self.write_origin(QS, "ENUM_Q_VERSION = 2\n"); self.commit("v2")
        self.run_update(); self.run_update()
        [n] = self.notices()
        self.assertTrue(n.startswith("update_held "), n)
        self.assertIn("reason=version", n)
        self.assertIn("inflight=2", n)
        self.write_origin(QS, "ENUM_Q_VERSION = 3\n"); self.commit("v3")
        self.run_update()
        self.assertEqual(len(self.notices()), 2)   # a new held commit is announced

    def test_check_mode_sends_nothing(self):
        self.inflight(1)
        self.write_origin(QS, "ENUM_Q_VERSION = 2\n"); self.commit("v2")
        self.run_update("--check")
        self.assertEqual(self.notices(), [])

    def test_build_failure(self):
        self.write_origin("cluster/build_linux.sh", "#!/bin/bash\nexit 1\n")
        self.write_origin(ENUM_C, "int main(){return 2;}\n"); self.commit("bad")
        self.run_update()
        [n] = self.notices()
        self.assertTrue(n.startswith("update_failed "), n)
        self.assertIn("log=/tmp/pisot-build.log", n)

    def test_no_topic_sends_nothing(self):
        self.env["PISOT_NTFY_TOPIC"] = ""
        self.write_origin("README.md", "hi\n"); self.commit("docs")
        self.run_update()
        self.assertEqual(self.notices(), [])


if __name__ == "__main__":
    unittest.main()
