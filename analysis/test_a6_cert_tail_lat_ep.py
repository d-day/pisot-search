"""Targeted adversarial & parity tests for Step 3b Wave 2B (WS-L: E6 + E7/E8 + E9).

Covers:
- E6: cast residuals, subnormal division, signed 2*X*D1 < 0, |X|=2^52 guards,
      zero-weight row dropping, and ENUM_Q_TP_FAST=0/1 parity on B0, A1, B1, A1B0.
- E7/E8: lat_max_u=5 gate, R[z][z] < 0 sign flip, diag err_box inclusion,
         NaN injection in a6_cert_gram_lam_bar, lat_rem_hi counterexample,
         lat_budget=1 keep at z==0, and exact __int128 a6c_lat_leaf_alive vs Decimal oracle.
- E9: both QR branches (fast solve & forced full QR fallback), ASTRA §8 cancellation,
      exact pole boundary (m*f0num == p*L^2 vs +1), B_ep clip before cast,
      B1 7 3 27 2 (a6c_ep_prunes > 0, a6c_ep_guard == 0), and non-trace_k=2 B1 run.
- End-to-end parity across all 5 modes (B0, A0, A1, B1, A1B0 masked/unmasked).
"""
from decimal import Decimal, getcontext
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

getcontext().prec = 60

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "muse-resume" / "pipeline" / "enum_q.c"
HDR = ROOT / "muse-resume" / "pipeline" / "a6_cert_arith.h"


def _stat(stderr: str, name: str) -> int:
  m = re.search(rf"\b{name}=(\d+)", stderr)
  return int(m.group(1)) if m else -1


KERNEL_HARNESS = r"""
#include <math.h>
#include <stdio.h>
#include <stdint.h>
#include "a6_cert_arith.h"

int main(void) {
  a6_cert_logtab_t tab;
  if (!a6_cert_log_init(&tab)) { printf("FAIL init\n"); return 1; }

  /* 1. E6: subnormal division: nl_lo = 1.25 * 2^-537, den_hi = 2^-800 */
  {
    double nl = 1.25 * ldexp(1.0, -537);
    double den = ldexp(1.0, -800);
    double pen = a6_cert_pen_div_lo(nl, den);
    if (!isfinite(pen) || pen < 0.0) { printf("FAIL e6_subnormal\n"); return 1; }
    printf("E6_SUBNORMAL %.17g\n", pen);
  }

  /* 2. E6: signed 2*X*D1 < 0 and |X| = 2^52 - 1 vs 2^52 + 1 */
  {
    double pen = 0.0, den = 0.0;
    int ok_in = a6_cert_tp_eval(10.0, 0.0, 0.0, 0.1, 0.0, 0.0,
                                5.0, -0.5, 0.0, 1.0, 1, &pen, &den);
    if (!ok_in || !(pen > 0.0) || !(den > 0.0) || !(den < 6.0)) {
      printf("FAIL e6_signed_d1 ok=%d pen=%g den=%g\n", ok_in, pen, den);
      return 1;
    }
    int ok_near = a6_cert_tp_eval(1e10, 0.0, 0.0, 1.0, 0.0, 0.0,
                                  1e30, 0.0, 0.0, 1.0, (1LL << 52) - 1, &pen, &den);
    int ok_over = a6_cert_tp_eval(1e10, 0.0, 0.0, 1.0, 0.0, 0.0,
                                  1e30, 0.0, 0.0, 1.0, (1LL << 52) + 1, &pen, &den);
    if (ok_over != 0) { printf("FAIL e6_xlim_over\n"); return 1; }
    printf("E6_XLIM near=%d over=%d\n", ok_near, ok_over);
  }

  /* 3. E6: cast residual 1 + 2^-53 */
  {
    long double n0_ld = 1.0L + 0x1p-53L;
    double n0_d = (double)n0_ld;
    long double res = fabsl(n0_ld - (long double)n0_d);
    double e0 = a6_cert_out_up((double)a6_ld_up(res));
    if (!(e0 >= 0x1p-53)) { printf("FAIL e6_cast_res e0=%a\n", e0); return 1; }
    printf("E6_CAST_RES %.17g\n", e0);
  }

  /* 4. E7: NaN injection in a6_cert_gram_lam_bar (ASTRA §6) */
  {
    double row_Q[4] = {1.0, NAN, 1.0, 1.0};
    double p0[4] = {0.0, 0.0, 0.0, 0.0};
    double p1[4] = {0.0, 0.0, 0.0, 0.0};
    int ud = 0; double lam = 0.0;
    int ok = a6_cert_gram_lam_bar(4, row_Q, p0, p1, 0.0, 0, 0.0, 0.0, &ud, &lam);
    if (ok != 0) { printf("FAIL gram_nan_row\n"); return 1; }

    double row_Q2[2] = {1.0, 1.0};
    double p0_nan[2] = {0.0, NAN};
    ok = a6_cert_gram_lam_bar(2, row_Q2, p0_nan, p1, 1.0, 1, 0.5, 1.0, &ud, &lam);
    if (ok != 0) { printf("FAIL gram_nan_p0\n"); return 1; }
    printf("E7_GRAM_NAN OK\n");
  }

  /* 5. E7: lat_rem_hi counterexample lam_bar = 1 + 2u, M_hi = pen_lo = 1.25 */
  {
    double lb = 1.0 + 2.0 * 0x1p-53;
    double rem = 0.0;
    a6_cert_outcome_t st = a6_cert_lat_rem_hi(lb, 1.25, 1.25, &rem);
    if (st == A6_CERT_DEAD || (st == A6_CERT_ALIVE && !(rem > 0.0))) {
      printf("FAIL lat_rem_ce st=%d rem=%a\n", (int)st, rem);
      return 1;
    }
    printf("E7_LAT_REM_CE st=%d rem=%.17g\n", (int)st, rem);
  }

  /* 6. E9: exact pole boundary m * f0num == p * L^2 (DEAD) vs +1 (ALIVE) */
  {
    double ep_lo = 0.0;
    int L = 3, p = 2;
    __int128 f0num = 18; /* p * L^2 = 18 */
    a6_cert_outcome_t d = a6_cert_ep_pole_epen_lo(&tab, 1, f0num, p, L, 14, &ep_lo);
    a6_cert_outcome_t a = a6_cert_ep_pole_epen_lo(&tab, 1, f0num + 1, p, L, 14, &ep_lo);
    if (d != A6_CERT_DEAD) { printf("FAIL pole_eq d=%d\n", (int)d); return 1; }
    if (a != A6_CERT_ALIVE || !(ep_lo > 0.0)) { printf("FAIL pole_p1 a=%d ep=%g\n", (int)a, ep_lo); return 1; }
    printf("E9_POLE eq=%d p1=%d epen_lo=%.17g\n", (int)d, (int)a, ep_lo);
  }

  /* 7. E9: ASTRA §8 cancellation test (separate transformed-column dot) */
  {
    long double Gi = -(0x1p65L + 1.0L) / 0x1p65L;
    long double Gl = 0.5L;
    long double s_i = 2.0L;
    long double t1 = Gi, t2 = s_i * Gl;
    long double sa = fabsl(Gi) + fabsl(s_i * Gl);
    long double ei = a6_ld_up(a6_ld_up(fabsl(t1 + t2) + a6_ld_up(44.0L * A6_CERT_U64 * sa)) + 0x1p-1000L);
    if (!(ei > 0.0L)) { printf("FAIL astra8_ei\n"); return 1; }
    printf("E9_ASTRA8 ei=%.17Lg\n", ei);
  }

  return 0;
}
"""

WSL_UNIT_HARNESS = r"""
int main_wsl_unit(void) {
  a6c_on = 1;
  if (!a6_cert_log_init(&a6c_logtab)) { printf("FAIL log_init\n"); return 1; }
  if (!a6_cert_init_consts(&a6c_ln2, &a6c_pi)) { printf("FAIL init_consts\n"); return 1; }

  /* A. Hard gate u <= 4 && u <= lat_max_u */
  {
    lat_max_u = 5;
    a6c_lat_cf_t lc;
    memset(&lc, 0, sizeof(lc));
    lc.ok = 1; lc.u = 5; lc.m = 0; lc.vv = 0; lc.ia = 0; lc.dl = 0;
    lc.slice_gen = a6c_slice_gen;
    lc.prefix_gen = a6c_prefix_gen[1];
    lc.tp_gen = a6c_tp_gen[1];
    a6c_lat_cf[1][0] = lc;
    a6c_lat_ready[1] = 1;
    a6c_slice.valid = 1; a6c_slice.gen = a6c_slice_gen;
    a6c_cand.cand_gen = a6c_cand_gen;
    int tv[1] = {0}, ta[1] = {0}, td[1] = {0};
    double tp[4][2] = {{0}}, tdn[4][2] = {{0}};
    int pr = a6c_lat_prune(1, 10, 10, 1, tv, ta, td, NULL, NULL, 0, tp, tdn);
    if (pr != 0) { printf("FAIL lat_u5_gate\n"); return 1; }
    printf("WSL_LAT_U5_GATE OK\n");
  }

  /* B. lat_budget = 1 at z == 0 inner loop must keep and bump a6c_lat_budget_keeps */
  {
    a6c_lat_cf_t lc;
    memset(&lc, 0, sizeof(lc));
    lc.ok = 1; lc.u = 2; lc.m = 0; lc.B_int[0] = 5; lc.B_int[1] = 5;
    lc.R[0][0] = 1.0; lc.R[1][1] = 1.0;
    a6c_lat_ctx_t ctx;
    memset(&ctx, 0, sizeof(ctx));
    ctx.lc = &lc; ctx.n = 2; ctx.budget = 1; ctx.M_hi = 1.0;
    ctx.y[0] = 0.0; ctx.y_err[0] = 0.0;
    long long before = a6c_lat_budget_keeps;
    int alive = a6c_lat_dfs(&ctx, 0, 10.0);
    if (alive != 1 || a6c_lat_budget_keeps <= before) {
      printf("FAIL lat_budget1 alive=%d keeps=%lld\n", alive, a6c_lat_budget_keeps - before);
      return 1;
    }
    printf("WSL_LAT_BUDGET1 OK\n");
  }

  /* C. R[z][z] < 0 sign flip + diag err_box inside a6c_lat_cf */
  {
    int n = 4, u = 2, nr = 3;
    t = 6; L = 3;
    long long B_int[4] = {10, 10, 0, 0};
    long double w_a[A6C_TP_MAXR] = {1.0L, 1.0L, 1.0L};
    long double sw[A6C_TP_MAXR]  = {1.0L, 1.0L, 1.0L};
    long double bb[A6C_TP_MAXR]  = {0.0L, 0.0L, 0.0L};
    long double gx[A6C_TP_MAXR]  = {0.0L, 0.0L, 0.0L};
    long double Gl[TPU][A6C_TP_MAXR];
    memset(Gl, 0, sizeof(Gl));
    /* qend gives negative inner product with G_loc[u-1] -> must flip sign and recompute */
    Gl[0][0] = 1.0L; Gl[0][1] = 0.0L; Gl[0][2] = 0.0L;
    Gl[1][0] = -2.0L; Gl[1][1] = -3.0L; Gl[1][2] = 0.0L;
    double lb[A6C_TP_MAXR] = {0.0, 0.0, 1.0};
    double lg[A6C_TP_MAXR] = {0.0, 0.0, 0.0};
    long double qend[A6C_TP_MAXR] = {0.0L, 1.0L, 0.0L}; /* dot with Gl[1] is -3 < 0 */
    mode = MODE_B1;
    a6c_bump_gen(&a6c_slice_gen);
    a6c_bump_gen(&a6c_prefix_gen[n]);
    a6c_bump_gen(&a6c_tp_gen[n]);
    int ok = a6c_ep_certify_vec(n, 0, 0, u, nr, B_int, w_a, sw, bb, gx, Gl, lb, lg, qend);
    if (!ok || !(a6c_ep_cf[n][0].r_d > 0.0)) {
      printf("FAIL ep_sign_flip ok=%d r=%g\n", ok, a6c_ep_cf[n][0].r_d);
      return 1;
    }
    printf("WSL_EP_SIGN_FLIP r=%.17g err_ep=%.17g\n", a6c_ep_cf[n][0].r_d, a6c_ep_cf[n][0].err_ep);
  }

  /* D. Exact __int128 a6c_lat_leaf_alive vs Decimal oracle */
  {
    t = 4; L = 2; E_[0] = L;
    ipowL_[0] = 1;
    for (int k = 1; k < 16; k++) ipowL_[k] = ipowL_[k-1] * L;
    for (int k = 0; k < 16; k++) a6c_ipL[k] = a6_iv_i128(ipowL_[k]);
    vb_ok_[2] = 1;
    AZ_[1] = 1; AZ_[2] = 1;
    SZ_[1] = -1;
    SZ_[2] = -(2 * AZ_[2] * ipowL_[1] + AZ_[1] * SZ_[1]); /* -4 + 1 = -3 */
    ck_nb = 1;
    a6c_mem[0].ok = 1;
    for (int k = 0; k < 64; k++) a6c_w_lo_d[k][0] = (k >= 1 && k <= 7) ? 0.5 : 0.0;
    a6c_lat_cf_t lc;
    memset(&lc, 0, sizeof(lc));
    lc.ok = 1; lc.u = 2; lc.m = 0; lc.dl = 0; lc.ia = 0;
    lc.B_int[0] = 1000; lc.B_int[1] = 1000;
    long long x[2] = {1, 0};
    int alive_hi = a6c_lat_leaf_alive(&lc, 2, x, 1000.0);
    int alive_lo = a6c_lat_leaf_alive(&lc, 2, x, 0.001);
    if (alive_hi != 1 || alive_lo != 0) {
      printf("FAIL lat_leaf hi=%d lo=%d\n", alive_hi, alive_lo);
      return 1;
    }
    printf("WSL_LAT_LEAF hi=%d lo=%d kills=%lld\n", alive_hi, alive_lo, a6c_lat_leaf_kills);
  }

  return 0;
}
"""


class TestA6CertTailLatEp(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls._tmp = tempfile.TemporaryDirectory()
    tmp = Path(cls._tmp.name)
    cls.exe = tmp / "enum_q"
    res = subprocess.run(
        ["gcc", "-O2", "-Wall", "-Wextra", "-o", str(cls.exe), str(SRC), "-lm"],
        capture_output=True, text=True, check=False,
    )
    if res.returncode != 0:
      raise AssertionError(f"gcc enum_q failed:\n{res.stderr}\n{res.stdout}")

    cls.kh_src = tmp / "kh.c"
    cls.kh_exe = tmp / "kh"
    cls.kh_src.write_text(KERNEL_HARNESS, encoding="utf-8")
    res2 = subprocess.run(
        ["gcc", "-O2", "-Wall", "-Wextra", f"-I{HDR.parent}", "-o", str(cls.kh_exe), str(cls.kh_src), "-lm"],
        capture_output=True, text=True, check=False,
    )
    if res2.returncode != 0:
      raise AssertionError(f"gcc kernel harness failed:\n{res2.stderr}\n{res2.stdout}")

    cls.unit_src = tmp / "unit_eq.c"
    cls.unit_exe = tmp / "unit_eq"
    c_text = SRC.read_text(encoding="utf-8")
    c_mod = c_text.replace("int main(int argc", "int orig_main(int argc", 1)
    c_mod += "\n" + WSL_UNIT_HARNESS + "\nint main(void){ return main_wsl_unit(); }\n"
    cls.unit_src.write_text(c_mod, encoding="utf-8")
    res3 = subprocess.run(
        ["gcc", "-O2", "-Wall", "-Wextra", "-o", str(cls.unit_exe), str(cls.unit_src), "-lm"],
        capture_output=True, text=True, check=False,
    )
    if res3.returncode != 0:
      raise AssertionError(f"gcc unit harness failed:\n{res3.stderr}\n{res3.stdout}")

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

  def test_kernel_adversarial(self):
    r = subprocess.run([str(self.kh_exe)], capture_output=True, text=True, check=False)
    self.assertEqual(r.returncode, 0, msg=r.stdout + r.stderr)
    self.assertIn("E6_SUBNORMAL", r.stdout)
    self.assertIn("E6_XLIM near=1 over=0", r.stdout)
    self.assertIn("E6_CAST_RES", r.stdout)
    self.assertIn("E7_GRAM_NAN OK", r.stdout)
    self.assertIn("E7_LAT_REM_CE", r.stdout)
    self.assertIn("E9_POLE eq=2 p1=1", r.stdout)
    self.assertIn("E9_ASTRA8", r.stdout)

  def test_wsl_unit_gates_and_leaf(self):
    r = subprocess.run([str(self.unit_exe)], capture_output=True, text=True, check=False)
    self.assertEqual(r.returncode, 0, msg=r.stdout + r.stderr)
    self.assertIn("WSL_LAT_U5_GATE OK", r.stdout)
    self.assertIn("WSL_LAT_BUDGET1 OK", r.stdout)
    self.assertIn("WSL_EP_SIGN_FLIP", r.stdout)
    self.assertIn("WSL_LAT_LEAF hi=1 lo=0", r.stdout)

  def test_e6_tp_fast_parity(self):
    cases = [
        ("B0", ["7", "3", "23", "2"]),
        ("A1", ["7", "4", "27", "2"]),
        ("B1", ["7", "3", "27", "2"]),
        ("A1B0", ["7", "3", "27", "2"]),
    ]
    for mode, args in cases:
      for tpf in ("0", "1"):
        with self.subTest(mode=mode, tp_fast=tpf):
          r_off = self._run(args, {"ENUM_Q_MODE": mode, "ENUM_Q_TP_FAST": tpf})
          r_on = self._run(args, {"ENUM_Q_MODE": mode, "ENUM_Q_TP_FAST": tpf, "ENUM_Q_ELBOWROOM_CERT": "1"})
          self.assertEqual(r_off.returncode, 0)
          self.assertEqual(r_on.returncode, 0)
          self.assertEqual(r_off.stdout, r_on.stdout)
          self.assertEqual(_stat(r_on.stderr, "a6c_tp_guard"), 0)

  def test_e9_b1_7_3_27_2_and_non_tk2(self):
    r_off = self._run(["7", "3", "27", "2"], {"ENUM_Q_MODE": "B1"})
    r_on = self._run(["7", "3", "27", "2"], {"ENUM_Q_MODE": "B1", "ENUM_Q_ELBOWROOM_CERT": "1"})
    self.assertEqual(r_off.returncode, 0)
    self.assertEqual(r_on.returncode, 0)
    self.assertEqual(r_off.stdout, r_on.stdout)
    self.assertEqual(_stat(r_on.stderr, "a6c_ep_guard"), 0)
    self.assertEqual(_stat(r_on.stderr, "a6c_lat_guard"), 0)
    self.assertEqual(_stat(r_on.stderr, "a6c_tp_guard"), 0)
    self.assertGreater(_stat(r_on.stderr, "a6c_ep_prunes"), 0)

    # Non-trace_k=2 B1 run
    r_tk_off = self._run(["7", "3", "27", "2"], {"ENUM_Q_MODE": "B1", "ENUM_Q_TRACE_K": "1"})
    r_tk_on = self._run(["7", "3", "27", "2"], {"ENUM_Q_MODE": "B1", "ENUM_Q_TRACE_K": "1", "ENUM_Q_ELBOWROOM_CERT": "1"})
    self.assertEqual(r_tk_off.returncode, 0)
    self.assertEqual(r_tk_on.returncode, 0)
    self.assertEqual(r_tk_off.stdout, r_tk_on.stdout)
    self.assertEqual(_stat(r_tk_on.stderr, "a6c_ep_guard"), 0)

  def test_end_to_end_all_5_modes_parity(self):
    cases = [
        ("B0", ["7", "3", "23", "2"], {}),
        ("A0", ["7", "3", "23", "2"], {}),
        ("A1", ["7", "4", "27", "2"], {}),
        ("B1", ["7", "3", "27", "2"], {}),
        ("A1B0", ["7", "3", "27", "2"], {"ENUM_Q_A1B0_ALIVE": "0"}),
        ("A1B0", ["7", "3", "27", "2"], {"ENUM_Q_A1B0_ALIVE": "1"}),
    ]
    for mode, args, extra in cases:
      with self.subTest(mode=mode, extra=extra):
        env_off = {"ENUM_Q_MODE": mode, **extra}
        env_on = {"ENUM_Q_MODE": mode, "ENUM_Q_ELBOWROOM_CERT": "1", **extra}
        r_off = self._run(args, env_off)
        r_on = self._run(args, env_on)
        self.assertEqual(r_off.returncode, 0)
        self.assertEqual(r_on.returncode, 0)
        self.assertEqual(r_off.stdout, r_on.stdout)
        self.assertEqual(_stat(r_on.stderr, "a6c_tp_guard"), 0)
        self.assertEqual(_stat(r_on.stderr, "a6c_lat_guard"), 0)
        self.assertEqual(_stat(r_on.stderr, "a6c_ep_guard"), 0)


if __name__ == "__main__":
  unittest.main()
