"""Targeted tests for Step 2a wiring of a6_cert_arith.h into enum_q.c (ENUM_Q_ELBOWROOM_CERT=1).

Checks:
- switch off (unset or =0) produces identical stdout and stderr with no a6c_ counters;
- switch =1 passes the startup gate, prints a6c_mode=1 and nonzero observability counters,
  and produces identical stdout solutions on small B0, A1, and B1 cells;
- switch =1 refuses unsupported domains/modes (t>17, L>120, RAW, S-mode) with exit status 2.
"""
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "muse-resume" / "pipeline" / "enum_q.c"


def _strip_elapsed(stderr: str) -> str:
  return re.sub(r"elapsed=\d+", "elapsed=X", stderr)


class TestA6CertStep2a(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls._tmp = tempfile.TemporaryDirectory()
    cls.exe = Path(cls._tmp.name) / "enum_q"
    cmd = ["gcc", "-O2", "-Wall", "-Wextra", "-o", str(cls.exe), str(SRC), "-lm"]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if res.returncode != 0:
      raise AssertionError(f"gcc failed:\n{res.stderr}\n{res.stdout}")

  @classmethod
  def tearDownClass(cls):
    cls._tmp.cleanup()

  def _run(self, args, env_extra):
    env = dict(os.environ)
    env.pop("ENUM_Q_ELBOWROOM_CERT", None)
    env.update(env_extra)
    return subprocess.run(
        [str(self.exe), *args], capture_output=True, text=True, env=env, check=False
    )

  def test_off_matches_unset_and_has_no_trace(self):
    args = ["7", "3", "27", "2"]
    r_unset = self._run(args, {"ENUM_Q_MODE": "B1"})
    r_zero = self._run(args, {"ENUM_Q_MODE": "B1", "ENUM_Q_ELBOWROOM_CERT": "0"})
    self.assertEqual(r_unset.returncode, 0)
    self.assertEqual(r_zero.returncode, 0)
    self.assertEqual(r_unset.stdout, r_zero.stdout)
    self.assertEqual(_strip_elapsed(r_unset.stderr), _strip_elapsed(r_zero.stderr))
    self.assertNotIn("a6c_", r_unset.stderr)

  def test_on_parity_and_counters_on_small_cells(self):
    cells = [
        ("B0", ["7", "3", "23", "2"]),
        ("A1", ["7", "4", "27", "2"]),
        ("B1", ["7", "3", "27", "2"]),
    ]
    for mode, args in cells:
      with self.subTest(mode=mode, args=args):
        r_off = self._run(args, {"ENUM_Q_MODE": mode})
        r_on = self._run(args, {"ENUM_Q_MODE": mode, "ENUM_Q_ELBOWROOM_CERT": "1"})
        self.assertEqual(r_off.returncode, 0)
        self.assertEqual(r_on.returncode, 0)
        self.assertEqual(r_off.stdout, r_on.stdout)
        self.assertIn("a6c_mode=1", r_on.stderr)
        m = re.search(r"a6c_vb_prep=(\d+)", r_on.stderr)
        self.assertIsNotNone(m)
        self.assertGreater(int(m.group(1)), 0)
        mm = re.search(r"a6c_a8_horner_mismatch=(\d+)", r_on.stderr)
        self.assertIsNotNone(mm)
        self.assertEqual(int(mm.group(1)), 0)

  def test_step2b_horner_and_lat_shadow_on_l7_slice(self):
    # L=7 activates weigh-in (A.8); cap nodes to keep test fast while exercising real DFS.
    args = ["7", "7", "23", "2", "50000"]
    r_off = self._run(args, {"ENUM_Q_MODE": "B0", "ENUM_Q_WEIGHIN": "1"})
    r_on = self._run(args, {"ENUM_Q_MODE": "B0", "ENUM_Q_WEIGHIN": "1", "ENUM_Q_ELBOWROOM_CERT": "1"})
    self.assertEqual(r_off.returncode, 0)
    self.assertEqual(r_on.returncode, 0)
    self.assertEqual(r_off.stdout, r_on.stdout)
    self.assertIn("a6c_a8_horner_mismatch=0", r_on.stderr)
    self.assertIn("a6c_lat_rem_preneg=", r_on.stderr)
    m_h = re.search(r"a6c_a8_horner_ok=(\d+)", r_on.stderr)
    m_g = re.search(r"a6c_a8_g1_ok=(\d+)", r_on.stderr)
    self.assertIsNotNone(m_h)
    self.assertIsNotNone(m_g)
    self.assertGreater(int(m_g.group(1)), 0)
    self.assertGreaterEqual(int(m_h.group(1)), 0)

  def test_inlined_header_matches_verbatim(self):
    h_text = (ROOT / "muse-resume" / "pipeline" / "a6_cert_arith.h").read_text(encoding="utf-8")
    c_text = SRC.read_text(encoding="utf-8")
    start_marker = "/* Inlined verbatim from a6_cert_arith.h so enum_q.c remains single-file self-contained. */\n"
    end_marker = "#endif /* A6_CERT_ARITH_H */\n"
    s = c_text.index(start_marker) + len(start_marker)
    e = c_text.index(end_marker, s) + len(end_marker)
    self.assertEqual(c_text[s:e], h_text)

  def test_startup_refusals(self):
    bad = [
        (["18", "2", "10", "1"], {"ENUM_Q_MODE": "B1"}),
        (["7", "121", "10", "1"], {"ENUM_Q_MODE": "B1"}),
        (["7", "3", "27", "2"], {"ENUM_Q_MODE": "RAW"}),
        (["7", "3", "27", "2"], {"ENUM_Q_MODE": "B1", "ENUM_Q_F": "3"}),
    ]
    for args, env_extra in bad:
      with self.subTest(args=args, env=env_extra):
        e = dict(env_extra)
        e["ENUM_Q_ELBOWROOM_CERT"] = "1"
        r = self._run(args, e)
        self.assertEqual(r.returncode, 2)
        self.assertIn("ENUM_Q_ELBOWROOM_CERT=1", r.stderr)


if __name__ == "__main__":
  unittest.main()
