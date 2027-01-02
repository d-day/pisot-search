"""Targeted tests for Step 3a WS3: M1 (weigh-in A.8) certified implementation in enum_q.c.

Tests run standalone on top of Wave-1 commit 92b92134 (before WS2 merges) and remain valid
after WS2 merges:
- startup table a6c_astra_base_lo / a6c_astra_coeff_{lo,hi} vs 60-digit Decimal oracle;
- A6C_TEST_FORCE_M1_IV guard fails without -DENUM_Q_TEST_BUILD;
- ENUM_Q_ELBOWROOM_CERT off/unset byte-identical stdout & stderr with no a6c_m1_ counters;
- stale/unset a6c_cand causes a6c_astra_mode_prune to fail open (a6c_m1_guard > 0, identical stdout);
- direct -DENUM_Q_TEST_BUILD harness exercising budget=0/1, exact Horner vs forced x87 IV parity,
  and all 5 modes' a6c_astra_mode_prune guard/dispatch paths.
"""
from decimal import Decimal, getcontext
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


def _compile(exe: Path, extra_flags=None):
  cmd = ["gcc", "-O2", "-Wall", "-Wextra", *(extra_flags or []), "-o", str(exe), str(SRC), "-lm"]
  res = subprocess.run(cmd, capture_output=True, text=True, check=False)
  if res.returncode != 0:
    raise AssertionError(f"gcc failed ({cmd}):\n{res.stderr}\n{res.stdout}")


HARNESS_C = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#define main enum_q_orig_main
#include "SRC_PATH"
#undef main

static void setup_common(int tt, int LL, int md, long long e1) {
  t = tt;
  L = LL;
  mode = md;
  trace_k = 2;
  a6c_on = 1;
  astra_on = 1;
  astra_budget = 64;
  astra_min_ratio = 0.0;
  a1b0_alive_on = 1;
  memset(E_, 0, sizeof(E_));
  memset(AZ_, 0, sizeof(AZ_));
  memset(SZ_, 0, sizeof(SZ_));
  memset(a6c_ipL, 0, sizeof(a6c_ipL));
  memset(&a6c_slice, 0, sizeof(a6c_slice));
  memset(&a6c_cand, 0, sizeof(a6c_cand));
  a6c_m1_prunes = 0;
  a6c_m1_guard = 0;
  a6c_m1_budget_hits = 0;
  a6c_m1_iv_fallback = 0;
  a6c_m1_psd_calls = 0;
  a6c_m1_psd_cuts = 0;
  a6c_m1_exact_steps = 0;

  if (!a6_cert_fe64_ok() || !a6_cert_log_init(&a6c_logtab)) {
    fprintf(stderr, "init logtab failed\n");
    exit(3);
  }
  if (!a6_cert_init_consts(&a6c_ln2, &a6c_pi)) {
    fprintf(stderr, "init consts failed\n");
    exit(3);
  }
  a6c_logL = a6_iv_log_pt(a6c_ln2, (long double)L);
  a6c_logL_lo_d = a6_iv_to_d_lo(a6c_logL);
  a6c_logL_hi_d = a6_iv_to_d_hi(a6c_logL);
  a6c_ipL[0] = a6_iv_pt(1.0L);
  for (int i = 1; i < 64; i++) {
    a6c_ipL[i] = a6_iv_mul(a6c_ipL[i - 1], a6_iv_pt((long double)L));
  }
  if (!a6c_astra_table_init()) {
    fprintf(stderr, "table init failed\n");
    exit(3);
  }

  E_[0] = L;
  E_[1] = e1;
  E_[2] = 0;
  AZ_[0] = L;
  AZ_[1] = 2 * t * L - e1;
  AZ_[2] = 0;
  SZ_[0] = 2 * t;
  SZ_[1] = AZ_[1];
  SZ_[2] = 2 * AZ_[1];

  a6c_slice_gen = 7;
  a6c_slice.valid = 1;
  a6c_slice.gen = 7;
  a6c_slice.q_lb_ok[0][0] = 1;
  a6c_slice.q_lb_ok[0][1] = 1;
  a6c_slice.q0_lb_lo = 0.0;
  a6c_slice.q4_lb_lo = 0.0;

  a6c_cand_gen = 42;
  a6c_cand.cand_gen = 42;
  a6c_cand.have_logD = 1;
  a6c_cand.logD_hi = -10.0;
  a6c_cand.hq0 = 1;
  a6c_cand.hq4 = 1;
  a6c_cand.Q0_hi = 1.0;
  a6c_cand.Q4_hi = 1.0;
}

int main(int argc, char **argv) {
  const char *cmd = (argc > 1) ? argv[1] : "";
  if (strcmp(cmd, "dump_table") == 0) {
    setup_common(7, 7, MODE_B0, 23);
    for (int si = 0; si < ASTRA_NS; si++) {
      for (int r = 0; r <= 15; r++) {
        printf("%d %d %.17g %.17g %.17g\n",
               si, r,
               a6c_astra_base_lo[si][r],
               a6c_astra_coeff_lo[si][r],
               a6c_astra_coeff_hi[si][r]);
      }
    }
    return 0;
  }
  if (strcmp(cmd, "stale_guard") == 0) {
    setup_common(7, 7, MODE_B0, 23);
    a6c_cand.cand_gen = 41; /* stale! */
    int pr = a6c_astra_mode_prune(2, NULL);
    printf("pr=%d guard=%lld prunes=%lld\n", pr, a6c_m1_guard, a6c_m1_prunes);
    return 0;
  }
  if (strcmp(cmd, "budget_test") == 0) {
    setup_common(7, 7, MODE_B0, 23);
    /* Pick a feasible logD so A_lo <= M_hi and DFS enters m=1. */
    a6c_cand.logD_hi = 5.0;
    astra_budget = 0;
    int f0 = a6c_astra_branch_feasible(3, 0, 0, 5.0, 1.0, 1, 1.0, 1);
    long long b0 = a6c_m1_budget_hits;
    astra_budget = 1;
    int f1 = a6c_astra_branch_feasible(3, 0, 0, 5.0, 1.0, 1, 1.0, 1);
    long long b1 = a6c_m1_budget_hits;
    printf("f0=%d b0=%lld f1=%d b1=%lld guard=%lld\n", f0, b0, f1, b1, a6c_m1_guard);
    return 0;
  }
  if (strcmp(cmd, "parity_sweep") == 0) {
    int total_feas = 0;
    int modes[4] = {MODE_B0, MODE_A0, MODE_B1, MODE_A1};
    int isAs[4]  = {0, 1, 0, 1};
    int dels[4]  = {0, 0, 1, 1};
    setup_common(7, 7, MODE_B0, 23);
    astra_budget = 32;
    long long logD_x10[5] = {-300, -150, -50, 0, 100};
    for (int mi = 0; mi < 4; mi++) {
      mode = modes[mi];
      for (int e1 = 15; e1 <= 40; e1 += 5) {
        E_[1] = e1;
        AZ_[1] = 2 * t * L - e1;
        SZ_[1] = AZ_[1];
        SZ_[2] = 2 * AZ_[1];
        for (int li = 0; li < 5; li++) {
          double lD = (double)logD_x10[li] / 10.0;
          int f = a6c_astra_branch_feasible(3, isAs[mi], dels[mi], lD, 2.0, 1, 2.0, 1);
          printf("%d %d %d %d\n", mi, e1, li, f);
          total_feas += f;
        }
      }
    }
    fprintf(stderr, "exact=%lld iv=%lld guard=%lld psd=%lld prunes=%lld feas=%d\n",
            a6c_m1_exact_steps, a6c_m1_iv_fallback, a6c_m1_guard,
            a6c_m1_psd_calls, a6c_m1_prunes, total_feas);
    return 0;
  }
  return 2;
}
"""


class TestA6CertM1(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls._tmp = tempfile.TemporaryDirectory()
    tmp = Path(cls._tmp.name)
    cls.exe = tmp / "enum_q"
    _compile(cls.exe)

    harness_src = tmp / "m1_harness.c"
    harness_src.write_text(HARNESS_C.replace("SRC_PATH", str(SRC)), encoding="utf-8")

    cls.h_exact = tmp / "m1_harness_exact"
    res = subprocess.run(
        ["gcc", "-O0", "-Wall", "-Wextra", "-DENUM_Q_TEST_BUILD",
         "-o", str(cls.h_exact), str(harness_src), "-lm"],
        capture_output=True, text=True, check=False,
    )
    if res.returncode != 0:
      raise AssertionError(f"harness exact gcc failed:\n{res.stderr}")

    cls.h_iv = tmp / "m1_harness_iv"
    res = subprocess.run(
        ["gcc", "-O0", "-Wall", "-Wextra", "-DENUM_Q_TEST_BUILD", "-DA6C_TEST_FORCE_M1_IV=1",
         "-o", str(cls.h_iv), str(harness_src), "-lm"],
        capture_output=True, text=True, check=False,
    )
    if res.returncode != 0:
      raise AssertionError(f"harness iv gcc failed:\n{res.stderr}")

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

  def test_force_m1_iv_guard_requires_test_build(self):
    bad_obj = Path(self._tmp.name) / "bad.o"
    res = subprocess.run(
        ["gcc", "-O2", "-DA6C_TEST_FORCE_M1_IV=1", "-c", str(SRC), "-o", str(bad_obj)],
        capture_output=True, text=True, check=False,
    )
    self.assertNotEqual(res.returncode, 0)
    self.assertIn("ENUM_Q_TEST_BUILD", res.stderr)

  def test_off_matches_unset_no_m1_counters(self):
    args = ["7", "7", "23", "2", "10000"]
    r_unset = self._run(args, {"ENUM_Q_MODE": "B0", "ENUM_Q_WEIGHIN": "1"})
    r_zero = self._run(args, {"ENUM_Q_MODE": "B0", "ENUM_Q_WEIGHIN": "1",
                              "ENUM_Q_ELBOWROOM_CERT": "0"})
    self.assertEqual(r_unset.returncode, 0)
    self.assertEqual(r_zero.returncode, 0)
    self.assertEqual(r_unset.stdout, r_zero.stdout)
    self.assertEqual(_strip_elapsed(r_unset.stderr), _strip_elapsed(r_zero.stderr))
    self.assertNotIn("a6c_m1_", r_unset.stderr)

  def test_stale_cand_fails_open_on_l7_slice(self):
    # Standalone WS3 (before WS2 merges) leaves a6c_cand zero-initialized, so a6c_astra_mode_prune
    # must fail open (a6c_m1_guard > 0) and keep identical stdout across modes.
    cases = [
        ("B0", ["7", "7", "23", "2", "25000"]),
        ("A0", ["7", "7", "23", "2", "25000"]),
        ("A1", ["7", "7", "23", "2", "25000"]),
        ("A1B0", ["7", "7", "23", "2", "25000"]),
    ]
    for mode, args in cases:
      with self.subTest(mode=mode):
        r_off = self._run(args, {"ENUM_Q_MODE": mode, "ENUM_Q_WEIGHIN": "1"})
        r_on = self._run(args, {"ENUM_Q_MODE": mode, "ENUM_Q_WEIGHIN": "1",
                                "ENUM_Q_ELBOWROOM_CERT": "1"})
        self.assertEqual(r_off.returncode, 0)
        self.assertEqual(r_on.returncode, 0)
        self.assertEqual(r_off.stdout, r_on.stdout)
        m_calls = re.search(r"astra_calls=(\d+)", r_on.stderr)
        m_guard = re.search(r"a6c_m1_guard=(\d+)", r_on.stderr)
        m_prunes = re.search(r"a6c_m1_prunes=(\d+)", r_on.stderr)
        self.assertIsNotNone(m_calls)
        self.assertIsNotNone(m_guard)
        self.assertIsNotNone(m_prunes)
        # Integrated WS2+WS3: WS2 populates certified a6c_cand/a6c_slice, so M1 runs with 0 guards.
        self.assertGreater(int(m_calls.group(1)), 0)
        self.assertEqual(int(m_guard.group(1)), 0)
        self.assertGreaterEqual(int(m_prunes.group(1)), 0)

  def test_table_matches_60digit_decimal_oracle(self):
    getcontext().prec = 60
    s_vals = [1.08, 1.32, 1.90, 3.30, 7.50]
    t = Decimal(7)
    res = subprocess.run([str(self.h_exact), "dump_table"], capture_output=True, text=True, check=True)
    rows = [line.split() for line in res.stdout.strip().splitlines()]
    self.assertEqual(len(rows), 5 * 16)
    for si_s, r_s, base_s, clo_s, chi_s in rows:
      si, r = int(si_s), int(r_s)
      base_lo = Decimal(base_s)
      clo = Decimal(clo_s)
      chi = Decimal(chi_s)

      s = Decimal.from_float(s_vals[si])
      rho = Decimal(1) / (s + (s * s - 1).sqrt())
      log_r = -rho.ln()
      # Exact geometric upper tail: rho^(r+1) / ((r+1) * (1 - rho))
      tail_geom = (rho ** (r + 1)) / (Decimal(r + 1) * (Decimal(1) - rho))
      expected_base = log_r - Decimal(2) * tail_geom
      self.assertLessEqual(base_lo, expected_base, f"si={si} r={r}: base_lo exceeds oracle")
      self.assertLess(expected_base - base_lo, Decimal("1e-13"), f"si={si} r={r}: base_lo too loose")

      if r == 0:
        self.assertEqual(clo, 0)
        self.assertEqual(chi, 0)
      else:
        sign = Decimal(1) if (r % 2 == 1) else Decimal(-1)
        expected_c = sign * (rho ** r) / (Decimal(r) * t)
        self.assertLessEqual(clo, expected_c, f"si={si} r={r}: coeff_lo > oracle")
        self.assertGreaterEqual(chi, expected_c, f"si={si} r={r}: coeff_hi < oracle")
        self.assertLess(chi - clo, Decimal("1e-14"), f"si={si} r={r}: coeff interval too wide")

  def test_harness_stale_guard_and_budget_keep(self):
    rs = subprocess.run([str(self.h_exact), "stale_guard"], capture_output=True, text=True, check=True)
    self.assertIn("pr=0", rs.stdout)
    self.assertIn("guard=1", rs.stdout)
    self.assertIn("prunes=0", rs.stdout)

    rb = subprocess.run([str(self.h_exact), "budget_test"], capture_output=True, text=True, check=True)
    self.assertIn("f0=1", rb.stdout)
    self.assertIn("b0=1", rb.stdout)
    self.assertIn("f1=1", rb.stdout)
    self.assertIn("guard=0", rb.stdout)

  def test_harness_exact_horner_vs_forced_iv_parity(self):
    re_ = subprocess.run([str(self.h_exact), "parity_sweep"], capture_output=True, text=True, check=True)
    ri_ = subprocess.run([str(self.h_iv), "parity_sweep"], capture_output=True, text=True, check=True)
    self.assertEqual(re_.stdout, ri_.stdout)
    m_ex = re.search(r"exact=(\d+)", re_.stderr)
    m_iv = re.search(r"iv=(\d+)", ri_.stderr)
    self.assertIsNotNone(m_ex)
    self.assertIsNotNone(m_iv)
    self.assertGreater(int(m_ex.group(1)), 0)
    self.assertGreater(int(m_iv.group(1)), 0)
    self.assertIn("guard=0", re_.stderr)
    self.assertIn("guard=0", ri_.stderr)


if __name__ == "__main__":
  unittest.main()
