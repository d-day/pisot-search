"""Tests for cluster/node/cloud_init_once.sh and its call from bootstrap.sh (no cloud, no root).

Run on Linux/WSL:  python3 -m unittest cluster.node.test_cloud_init_once -v
"""
import os, shutil, subprocess, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "cloud_init_once.sh")
BOOTSTRAP = os.path.join(HERE, "bootstrap.sh")


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.cloud = os.path.join(self.tmp, "cloud")
        self.dmi = os.path.join(self.tmp, "dmi")
        self.node_env = os.path.join(self.tmp, "node.env")
        os.makedirs(self.cloud); os.makedirs(self.dmi)
        self.marker = os.path.join(self.cloud, "cloud-init.disabled")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def vendor(self, text, name="sys_vendor"):
        with open(os.path.join(self.dmi, name), "w", newline="\n") as f:
            f.write(text + "\n")

    def run_it(self, *args, **env):
        e = {k: v for k, v in os.environ.items() if not k.startswith("PISOT_")}
        e.update(PISOT_CLOUD_DIR=self.cloud, PISOT_DMI_DIR=self.dmi, PISOT_NODE_ENV_FILE=self.node_env, **env)
        return subprocess.run(["bash", SCRIPT, *args], env=e, capture_output=True, text=True)


class Apply(Case):
    def test_an_aws_machine_gets_the_marker(self):
        self.vendor("Amazon EC2")
        p = self.run_it()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(os.path.exists(self.marker))
        self.assertIn("wrote", p.stdout)
        self.assertIn("undo", p.stdout)             # says how to turn it back on

    def test_the_other_aws_firmware_fields_count_too(self):
        self.vendor("Amazon EC2", "chassis_asset_tag")
        self.run_it()
        self.assertTrue(os.path.exists(self.marker))

    def test_google_and_oracle_machines_are_left_alone(self):
        for vendor in ("Google", "OracleCloud.com", "QEMU", ""):
            self.vendor(vendor)
            p = self.run_it()
            self.assertEqual(p.returncode, 0)
            self.assertFalse(os.path.exists(self.marker), vendor)
            self.assertIn("not an AWS machine", p.stdout)

    def test_a_machine_with_no_firmware_data_is_left_alone(self):
        self.run_it()
        self.assertFalse(os.path.exists(self.marker))

    def test_opt_out_by_environment(self):
        self.vendor("Amazon EC2")
        p = self.run_it(PISOT_CLOUD_INIT_ONCE="0")
        self.assertFalse(os.path.exists(self.marker))
        self.assertIn("PISOT_CLOUD_INIT_ONCE=0", p.stdout)

    def test_opt_out_by_node_env(self):
        self.vendor("Amazon EC2")
        with open(self.node_env, "w", newline="\n") as f:
            f.write("PISOT_NODE_NAME=x\nPISOT_CLOUD_INIT_ONCE=0\n")
        self.run_it()
        self.assertFalse(os.path.exists(self.marker))

    def test_the_environment_beats_node_env_and_one_means_on(self):
        self.vendor("Amazon EC2")
        with open(self.node_env, "w", newline="\n") as f:
            f.write("PISOT_CLOUD_INIT_ONCE=0\n")
        self.run_it(PISOT_CLOUD_INIT_ONCE="1")
        self.assertTrue(os.path.exists(self.marker))

    def test_running_it_twice_is_harmless(self):
        self.vendor("Amazon EC2")
        self.run_it()
        p = self.run_it()
        self.assertEqual(p.returncode, 0)
        self.assertIn("already disabled", p.stdout)

    def test_no_cloud_directory_means_nothing_is_created(self):
        self.vendor("Amazon EC2")
        shutil.rmtree(self.cloud)
        p = self.run_it()
        self.assertEqual(p.returncode, 0)
        self.assertFalse(os.path.exists(self.cloud))

    def test_an_unwritable_directory_is_reported_not_fatal(self):
        self.vendor("Amazon EC2")
        os.chmod(self.cloud, 0o555)
        try:
            p = self.run_it()
        finally:
            os.chmod(self.cloud, 0o755)
        self.assertEqual(p.returncode, 0)
        if not os.path.exists(self.marker):          # root can write anywhere; then there is nothing to check
            self.assertIn("could not write", p.stdout)


class Undo(Case):
    def test_undo_removes_the_marker_and_status_reports_both_states(self):
        self.vendor("Amazon EC2")
        self.assertIn("enabled", self.run_it("--status").stdout)
        self.run_it()
        self.assertIn("disabled", self.run_it("--status").stdout)
        p = self.run_it("--undo")
        self.assertEqual(p.returncode, 0)
        self.assertFalse(os.path.exists(self.marker))
        self.assertIn("enabled", self.run_it("--status").stdout)

    def test_undo_works_even_with_the_opt_out_set(self):
        open(self.marker, "w").close()
        self.run_it("--undo", PISOT_CLOUD_INIT_ONCE="0")
        self.assertFalse(os.path.exists(self.marker))

    def test_a_wrong_flag_is_refused(self):
        self.assertEqual(self.run_it("--nope").returncode, 2)


class Bootstrap(unittest.TestCase):
    def text(self):
        with open(BOOTSTRAP, encoding="utf-8") as f:
            return f.read()

    def test_bootstrap_calls_it_after_the_service_starts_and_before_its_last_message(self):
        t = self.text()
        a, b, c = t.index("systemctl start pisot-node"), t.index("cloud_init_once.sh"), t.index('echo "pisot-node installed')
        self.assertTrue(a < b < c)

    def test_a_failure_of_it_cannot_fail_the_setup(self):
        line = [l for l in self.text().splitlines() if "cloud_init_once.sh" in l and not l.startswith("#")][0]
        self.assertIn("||", line)

    def test_the_script_parses(self):
        for f in (SCRIPT, BOOTSTRAP):
            self.assertEqual(subprocess.run(["bash", "-n", f]).returncode, 0, f)

    def test_bootstrap_installs_rust_gmp_build_tools(self):
        t = self.text()
        for pkg in ("gcc", "m4", "make", "curl"):
            self.assertRegex(t, rf"apt-get install[^\n]*\b{pkg}\b")


if __name__ == "__main__":
    unittest.main()
