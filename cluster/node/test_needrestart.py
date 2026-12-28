"""Tests for the needrestart override that keeps Ubuntu's automatic updates from restarting
pisot-node in the middle of a job (no cloud, no root).

Run on Linux/WSL:  python3 -m unittest cluster.node.test_needrestart -v
"""
import os, re, shutil, subprocess, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CONF = os.path.join(HERE, "needrestart-pisot.conf")
BOOTSTRAP = os.path.join(HERE, "bootstrap.sh")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class Override(unittest.TestCase):
    def lines(self):
        return [l for l in read(CONF).splitlines() if l.strip() and not l.lstrip().startswith("#")]

    def test_one_line_that_blocks_restarts_of_pisot_units(self):
        self.assertEqual(self.lines(), ["$nrconf{override_rc}->{qr(^pisot-)} = 0;"])

    def test_the_pattern_matches_our_unit_and_nothing_else_we_run(self):
        pat = re.compile(r"^pisot-")
        self.assertTrue(pat.search("pisot-node.service"))
        for other in ("ssh.service", "systemd-networkd.service", "unattended-upgrades.service"):
            self.assertFalse(pat.search(other), other)

    @unittest.skipUnless(shutil.which("perl"), "perl is needed to parse the override")
    def test_it_parses_and_sets_the_value_needrestart_reads(self):
        """needrestart evaluates conf.d files as Perl with %nrconf in scope."""
        prog = "our %nrconf; do $ARGV[0]; die $@ if $@; " \
               "my ($k) = keys %{$nrconf{override_rc}}; print defined $k ? 'ok' : 'empty'"
        p = subprocess.run(["perl", "-e", prog, CONF], capture_output=True, text=True)
        self.assertEqual((p.returncode, p.stdout), (0, "ok"), p.stderr)
        prog2 = "our %nrconf; do $ARGV[0]; " \
                "my ($k, $v) = %{$nrconf{override_rc}}; print(('pisot-node.service' =~ $k) ? $v : 'nomatch')"
        p = subprocess.run(["perl", "-e", prog2, CONF], capture_output=True, text=True)
        self.assertEqual(p.stdout, "0", p.stderr)


class Bootstrap(unittest.TestCase):
    def test_bootstrap_installs_it_before_the_service_starts(self):
        text = read(BOOTSTRAP)
        install = text.index("/etc/needrestart/conf.d/pisot.conf")
        self.assertIn("cluster/node/needrestart-pisot.conf", text)
        self.assertLess(install, text.index("systemctl start pisot-node"))

    def test_bootstrap_still_parses(self):
        p = subprocess.run(["bash", "-n", BOOTSTRAP], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)


if __name__ == "__main__":
    unittest.main()
