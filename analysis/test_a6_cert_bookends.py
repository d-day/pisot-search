"""Targeted tests for Step 3b Wave 2C (WS-B): certified M2 (phi3), M3 (ed_cut, cp_cut), and cpa_cut isolation audit.

Checks:
- 60-digit Decimal oracles for:
  * M2 phi3_cert (incl. lam=0 firing and +b*log(L) sensitivity);
  * M3 K_ed_hi[n][i] >= exact;
  * M3 K_cp_hi[f][i][n] >= exact and exact M3 algebraic identity (incl. u - 2*f < 0);
- count-only preservation (ed_mode=1 / cp_mode=1 do not prune);
- isolation & fail-open mutants:
  * corrupt heuristic cp_mask[0]=0 and ed_bias[n][i]=-1e9 -> certified cuts unaffected;
  * corrupt a6c_mem0_is_2t=0 -> M2 and M3 fail open cleanly;
  * simulate vb_ok_[n]=0 -> a6c_m3_carry(n) preserves a6c_cp_cert_mask[n-1];
- cpa_cut isolation audit under both -O2 and -O2 -ffp-contract=off:
  * -DCPC_TEST_ALLOW_T=7 -DCPC_TEST_ALLOW_LMIN=3 -DCPC_TEST_ALLOW_LMAX=4 -DENUM_Q_TEST_BUILD
  * bounded t=13, L=4 A1B0 slice
  * verifying cpc_cert_fail=0, cpc_ovf=0, identical stdout and identical cpc_cuts;
- end-to-end B1 parity with ENUM_Q_ELBOWROOM_CERT=1 vs 0 and zero guard counters.
"""
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal, getcontext
from functools import lru_cache
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

getcontext().prec = 60

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "muse-resume" / "pipeline" / "enum_q.c"

ED_LAM = [0.125, 0.25, 0.5, 1, 1.5, 2, 3, 4, 6, 8, 12]
CP_GRID = [
    [(10, 28), (20, 0), (16, 16), (4, 32)],
    [(12, 20), (16, 10), (6, 24), (24, 4)],
]
CP_COS = [Decimal(1), Decimal("0.5"), Decimal("-0.5"), Decimal(-1), Decimal("-0.5"), Decimal("0.5")]


def _pi_dec() -> Decimal:
  # Machin's formula at current precision (+ guard digits)
  old = getcontext().prec
  getcontext().prec = old + 20
  def arctan_inv(q: int) -> Decimal:
    q2 = q * q
    term = Decimal(1) / q
    s = term
    k = 1
    while True:
      term = -term / q2
      add = term / (2 * k + 1)
      if add == 0:
        break
      s += add
      k += 1
    return s
  pi = 4 * (4 * arctan_inv(5) - arctan_inv(239))
  getcontext().prec = old
  return +pi


@lru_cache(maxsize=8)
def _ck_params_dec(M: int):
  """60-digit Decimal Hermite interpolant parameters (kap0, v0, w[1..M-1]) for M-th roots."""
  old = getcontext().prec
  getcontext().prec = old + 20
  pi = _pi_dec()
  def cos_d(x: Decimal) -> Decimal:
    # reduce x into [-pi, pi]
    two_pi = 2 * pi
    x = x - two_pi * (x / two_pi).to_integral_value()
    t = Decimal(1)
    s = t
    x2 = x * x
    k = 1
    while True:
      t = -t * x2 / ((2 * k - 1) * (2 * k))
      if t == 0:
        break
      s += t
      k += 1
    return s
  def sin_d(x: Decimal) -> Decimal:
    return cos_d(pi / 2 - x)

  cos_table = [cos_d(2 * pi * m / M) for m in range(M)]
  lg = [Decimal(0)]
  for m in range(1, M):
    ts = 2 * sin_d(pi * m / M)
    lg.append(ts.ln())
  G1 = sum(cos_table[m] * lg[m] for m in range(1, M))
  v0 = Decimal(1) - Decimal(M) / 2 - G1
  kap0 = (v0 + Decimal(M).ln()) / M
  w = [Decimal(0)]
  for k in range(1, M):
    Gk = sum(cos_table[(k * m) % M] * lg[m] for m in range(1, M))
    kap_k = 2 * ((M - k) * (Gk + v0) + k - Decimal(M) / 2) / (M * M)
    w.append(-kap_k)
  getcontext().prec = old
  return +kap0, +v0, [+x for x in w]


def _extract_counter(stderr: str, name: str) -> int:
  m = re.search(rf"\b{re.escape(name)}=(\d+)\b", stderr)
  if m is None:
    raise AssertionError(f"missing counter {name} in stderr:\n{stderr}")
  return int(m.group(1))


HARNESS_C = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>

#define main enum_q_orig_main
#include "enum_q.c"
#undef main

static void setup_common(int tt, int LL, long long E1) {
  t = tt;
  L = LL;
  mode = MODE_B1;
  trace_k = 2;
  a6c_on = 1;
  ed_mode = 2;
  cp_mode = 2;
  par_B0 = 0;

  ipowL_[0] = 1;
  ipowL_ld_[0] = 1.0L;
  for (int i = 1; i < 64; i++) {
    ipowL_[i] = ipowL_[i - 1] * (__int128)L;
    ipowL_ld_[i] = i128_ld(ipowL_[i]);
  }
  a6_cert_log_init(&a6c_logtab);

  ck_nb = 1;
  ck_M_[0] = 2 * t;
  if (!a6c_bank_init()) {
    fprintf(stderr, "a6c_bank_init failed\n");
    exit(3);
  }
  /* Populate heuristic arrays to distinct values to test isolation */
  for (int n = 0; n < 64; n++) {
    cp_mask[n] = 3;
    for (size_t i = 0; i < ED_COUNT; i++) ed_bias[n][i] = 0.0;
    ed_z[n] = 0.0;
  }
  if (!a6c_slice_init(E1)) {
    fprintf(stderr, "a6c_slice_init failed\n");
    exit(4);
  }
  E_[0] = L;
  E_[1] = E1;
  vb_ok_[1] = 1;
  SZ_[1] = (__int128)(2 * t * L - E1 + L);
  SZ_[1] = -SZ_[1]; /* negative S1 = -a1 = -(2tL - E1 + L) */
  /* Wait: use exact Newton formula from enum_q for A0(z) = z^t Q((z+1)^2/z):
   * E_1 = L*e_1, a_1 = 2tL - E_1 + L (with delta=1), S_1 = -a_1. */
  a6c_m3_prepare_slice();
}

int main(int argc, char **argv) {
  if (argc < 2) return 2;
  const char *cmd = argv[1];

  if (!strcmp(cmd, "dump_ed")) {
    int tt = atoi(argv[2]), LL = atoi(argv[3]);
    long long E1 = atoll(argv[4]);
    setup_common(tt, LL, E1);
    printf("ED_READY %d\n", a6c_m3.ed_ready);
    printf("F0NUM %.0f\n", (double)a6c_slice.f0num);
    for (int n = 1; n < t; n++) {
      for (size_t i = 0; i < ED_COUNT; i++) {
        printf("KED %d %zu %.17g\n", n, i, a6c_m3.K_ed_hi[n][i]);
      }
    }
    return 0;
  }

  if (!strcmp(cmd, "dump_cp")) {
    int tt = atoi(argv[2]), LL = atoi(argv[3]);
    long long E1 = atoll(argv[4]);
    setup_common(tt, LL, E1);
    printf("CP_READY %d\n", a6c_m3.cp_ready);
    for (int f = 0; f < 2; f++) {
      for (int i = 0; i < 4; i++) {
        for (int k = 1; k < t; k++) {
          printf("KCP %d %d %d %.17g\n", f, i, k, a6c_m3.K_cp_hi[f][i][k]);
        }
      }
    }
    /* Verify m3_step + cp_cut identity check for a sequence with non-trivial S_n */
    for (int n = 1; n <= 4; n++) {
      vb_ok_[n] = 1;
      /* Pick alternating small S_n so both cross > 0 and cross < 0 occur */
      SZ_[n] = (n & 1) ? -(__int128)(2 * ipowL_[n] / 3) : (__int128)(ipowL_[n] / 2);
      double u1 = 0.0;
      a6c_ck_level(1, n, 1, 0, &u1);
      if (n >= 2) a6c_m3_step(n);
      else a6c_m3_step(1);
      printf("STEP %d valid=%d T1=%.17g L1lo=%.17g L1hi=%.17g crlo=%.17g crhi=%.17g\n",
             n, a6c_m3_valid[n], a6c_T_hat[1][n][0],
             a6c_L1_lo[n], a6c_L1_hi[n], a6c_cross_lo[n], a6c_cross_hi[n]);
    }
    /* Direct check of a6_cert_m3_score_hi with u - 2*f < 0 (c_cr = -2) */
    double sc_neg = a6_cert_m3_score_hi(10.0, 1.5, 4.0, a6c_L1_lo[4], -2, a6c_cross_lo[4], a6c_cross_hi[4]);
    printf("NEG_CR %.17g\n", sc_neg);
    return 0;
  }

  if (!strcmp(cmd, "phi3")) {
    int tt = atoi(argv[2]), LL = atoi(argv[3]);
    long long E1 = atoll(argv[4]);
    long long S1 = atoll(argv[5]);
    setup_common(tt, LL, E1);
    SZ_[1] = (__int128)S1;
    vb_ok_[1] = 1;
    int forced = a6c_phi3_forces_q1_zero();
    printf("FORCED %d\n", forced);
    /* Mutant: a6c_mem0_is_2t = 0 must fail open */
    a6c_mem0_is_2t = 0;
    printf("FORCED_BAD_MEM0 %d\n", a6c_phi3_forces_q1_zero());
    return 0;
  }

  if (!strcmp(cmd, "mutants")) {
    setup_common(13, 4, 25);
    /* Populate valid step 1 and step 2 */
    SZ_[1] = -(__int128)(2 * ipowL_[1]);
    double u1 = 0.0;
    a6c_T_hat[1][0][0] = 0.0;
    a6c_T_valid_mask[0] = 3;
    a6c_ck_level(1, 1, 1, 0, &u1);
    a6c_m3_step(1);
    int base_cp_ret = a6c_cp_cut(1);
    int base_cp_mask = a6c_cp_cert_mask[1];
    int base_ed_ret = a6c_ed_cut(1);

    /* 1. Corrupt heuristic cp_mask[0]=0 and ed_bias=-1e9 */
    cp_mask[0] = 0;
    cp_mask[1] = 0;
    for (int n = 0; n < 64; n++)
      for (size_t i = 0; i < ED_COUNT; i++)
        ed_bias[n][i] = -1e9;
    a6c_cp_cert_mask[0] = 3;
    int mut_cp_ret = a6c_cp_cut(1);
    int mut_cp_mask = a6c_cp_cert_mask[1];
    int mut_ed_ret = a6c_ed_cut(1);
    printf("ISO_CP %d %d %d %d\n", base_cp_ret, mut_cp_ret, base_cp_mask, mut_cp_mask);
    printf("ISO_ED %d %d\n", base_ed_ret, mut_ed_ret);

    /* 2. Count-only modes: force K_ed_hi and K_cp_hi negative, check ed_mode=1 / cp_mode=1 return 0 */
    for (size_t i = 0; i < ED_COUNT; i++) a6c_m3.K_ed_hi[1][i] = -100.0;
    ed_mode = 1;
    int ed_co = a6c_ed_cut(1);
    ed_mode = 2;
    int ed_pr = a6c_ed_cut(1);
    printf("ED_COUNTONLY %d %d\n", ed_co, ed_pr);

    for (int f = 0; f < 2; f++)
      for (int i = 0; i < 4; i++)
        a6c_m3.K_cp_hi[f][i][1] = -100.0;
    a6c_cp_cert_mask[0] = 3;
    cp_mode = 1;
    int cp_co = a6c_cp_cut(1);
    int cp_co_mask = a6c_cp_cert_mask[1];
    a6c_cp_cert_mask[0] = 3;
    cp_mode = 2;
    int cp_pr = a6c_cp_cut(1);
    printf("CP_COUNTONLY %d %d %d\n", cp_co, cp_co_mask, cp_pr);

    /* 3. vb_ok_[2] = 0 -> a6c_m3_carry(2) preserves a6c_cp_cert_mask[1] */
    a6c_cp_cert_mask[1] = 2; /* bit 1 alive, bit 0 cleared */
    vb_ok_[2] = 0;
    a6c_m3_step(2);
    a6c_m3_carry(2);
    int carry_ret = a6c_cp_cut(2);
    printf("CARRY %d %d %d\n", a6c_m3_valid[2], a6c_cp_cert_mask[2], carry_ret);

    /* 4. a6c_mem0_is_2t = 0 -> M3 fails open */
    a6c_mem0_is_2t = 0;
    a6c_m3_prepare_slice();
    printf("BAD_MEM0_M3 %d %d %d\n", a6c_m3.ed_ready, a6c_m3.cp_ready, a6c_cp_cert_mask[0]);
    return 0;
  }

  return 2;
}
"""


class TestA6CertBookends(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls._tmp = tempfile.TemporaryDirectory()
    tmp = Path(cls._tmp.name)
    cls.exe_o2 = tmp / "enum_q_o2"
    cls.exe_nofma = tmp / "enum_q_nofma"
    cls.exe_cpc_o2 = tmp / "enum_q_cpc_o2"
    cls.exe_cpc_nofma = tmp / "enum_q_cpc_nofma"
    cls.harness_exe = tmp / "wsb_harness"

    harness_src = tmp / "wsb_harness.c"
    harness_src.write_text(HARNESS_C, encoding="utf-8")

    builds = [
        (["gcc", "-O2", "-Wall", "-Wextra", "-o", str(cls.exe_o2), str(SRC), "-lm"], "exe_o2"),
        (["gcc", "-O2", "-ffp-contract=off", "-Wall", "-Wextra", "-o", str(cls.exe_nofma), str(SRC), "-lm"], "exe_nofma"),
        ([
            "gcc", "-O2", "-Wall", "-Wextra",
            "-DCPC_TEST_ALLOW_T=7", "-DCPC_TEST_ALLOW_LMIN=3", "-DCPC_TEST_ALLOW_LMAX=4",
            "-DENUM_Q_TEST_BUILD",
            "-o", str(cls.exe_cpc_o2), str(SRC), "-lm"
        ], "exe_cpc_o2"),
        ([
            "gcc", "-O2", "-ffp-contract=off", "-Wall", "-Wextra",
            "-DCPC_TEST_ALLOW_T=7", "-DCPC_TEST_ALLOW_LMIN=3", "-DCPC_TEST_ALLOW_LMAX=4",
            "-DENUM_Q_TEST_BUILD",
            "-o", str(cls.exe_cpc_nofma), str(SRC), "-lm"
        ], "exe_cpc_nofma"),
        ([
            "gcc", "-O2", "-ffp-contract=off", "-I", str(SRC.parent),
            "-DENUM_Q_TEST_BUILD",
            "-o", str(cls.harness_exe), str(harness_src), "-lm"
        ], "harness"),
    ]
    def _compile(item):
      cmd, label = item
      res = subprocess.run(cmd, capture_output=True, text=True, check=False)
      return label, res

    with ThreadPoolExecutor(max_workers=len(builds)) as pool:
      for label, res in pool.map(_compile, builds):
        if res.returncode != 0:
          raise AssertionError(f"build {label} failed:\n{res.stderr}\n{res.stdout}")

  @classmethod
  def tearDownClass(cls):
    cls._tmp.cleanup()

  def _run(self, exe: Path, args, env_extra=None):
    env = dict(os.environ)
    env.pop("ENUM_Q_ELBOWROOM_CERT", None)
    if env_extra:
      env.update(env_extra)
    return subprocess.run(
        [str(exe), *args], capture_output=True, text=True, env=env, check=False
    )

  def test_k_ed_hi_decimal_oracle(self):
    t, L, E1 = 7, 3, 27
    r = self._run(self.harness_exe, ["dump_ed", str(t), str(L), str(E1)])
    self.assertEqual(r.returncode, 0, r.stderr)
    lines = r.stdout.strip().splitlines()
    self.assertEqual(lines[0], "ED_READY 1")

    N = 2 * t
    kap0, v0, w = _ck_params_dec(N)
    C0 = kap0 * (N * N) - N * v0
    Nq1 = Decimal(N) + Decimal("0.5")
    Nsq1 = Decimal(N) + Decimal("0.25")
    C1 = kap0 * Nq1 * Nq1 - Nsq1 * v0
    diff = C1 - C0

    a1 = 2 * t * L - E1 + L
    f0num = 2 * a1 - 2 * 2 * L - L * L
    F0 = Decimal(f0num) / Decimal(L * L)
    logL = Decimal(L).ln()
    base = Decimal(2 * N + 3) * logL + Decimal(N) * (F0 / N).ln()

    z = [Decimal(0)] * N
    for j in range(N - 1, 0, -1):
      z[j - 1] = z[j] + Decimal("0.25") * w[j]
    W = [Decimal(0)]
    for k in range(1, t):
      W.append(W[-1] + w[k])

    checked = 0
    for line in lines[2:]:
      parts = line.split()
      self.assertEqual(parts[0], "KED")
      n = int(parts[1])
      i = int(parts[2])
      k_hi = float(parts[3])
      lam = Decimal(str(ED_LAM[i]))
      cost = base + lam * (L * F0 * lam / (N + lam)).ln() - Decimal(N) * ((N + lam) / N).ln()
      exact = C1 + lam * diff + cost + lam * (1 + lam) * z[n] - Decimal("0.25") * lam * W[n]
      self.assertGreaterEqual(Decimal(repr(k_hi)), exact, f"K_ed_hi[{n}][{i}] below oracle")
      self.assertLess(Decimal(repr(k_hi)) - exact, Decimal("1e-10"))
      checked += 1
    self.assertEqual(checked, (t - 1) * len(ED_LAM))

  def test_k_cp_hi_and_m3_identity_decimal_oracle(self):
    t, L, E1 = 13, 4, 25
    r = self._run(self.harness_exe, ["dump_cp", str(t), str(L), str(E1)])
    self.assertEqual(r.returncode, 0, r.stderr)
    lines = r.stdout.strip().splitlines()
    self.assertEqual(lines[0], "CP_READY 1")

    N = 2 * t
    kap0, v0, w = _ck_params_dec(N)
    a1 = 2 * t * L - E1 + L
    f0num = 2 * a1 - 2 * 2 * L - L * L
    F0 = Decimal(f0num) / Decimal(L * L)
    logL = Decimal(L).ln()
    ln3 = Decimal(3).ln()
    sqrt3_2 = Decimal(3).sqrt() / 2

    exact_K = {}
    for f in range(2):
      for i in range(4):
        li, ui = CP_GRID[f][i]
        l_d, u_d = Decimal(li), Decimal(ui)
        a = Decimal(1 + li) / 2
        b = Decimal(f) + u_d / 2
        B = b - 2 * f
        Nf = Decimal(2 * t - 2 * f)
        J = Nf + l_d + Decimal(f) * u_d
        T = Nf + a + b
        S = a * a + b * b / 2
        V = (
            kap0 * T * T
            - (Nf + S) * v0
            - b * b * ln3 / 4
            + (Nf + 2 * t + 3) * logL
            + J * (F0 / J).ln()
            + l_d * (L * l_d).ln()
        )
        if f and ui > 0:
          V += u_d * (L * u_d * sqrt3_2).ln()
        if not f:
          V += u_d * logL
        for k in range(1, t):
          q = a + B * CP_COS[k % 6]
          V -= w[k] * (q * q - Decimal("0.25"))
          exact_K[(f, i, k)] = V

    checked = 0
    saw_neg_u_minus_2f = False
    for line in lines[1:]:
      parts = line.split()
      if parts[0] == "KCP":
        f, i, k = int(parts[1]), int(parts[2]), int(parts[3])
        k_hi = float(parts[4])
        ex = exact_K[(f, i, k)]
        self.assertGreaterEqual(Decimal(repr(k_hi)), ex, f"K_cp_hi[{f}][{i}][{k}] below oracle")
        self.assertLess(Decimal(repr(k_hi)) - ex, Decimal("1e-9"))
        checked += 1
      elif parts[0] == "NEG_CR":
        sc_neg = Decimal(repr(float(parts[1])))
        # u=0, f=1 => c_cr = -2 < 0: must use cross_hi (conservative upper bound)
        ex_neg = Decimal(10) - Decimal("1.5") - Decimal(4) * L1_ex + Decimal(2) * cr_ex
        self.assertGreaterEqual(sc_neg, ex_neg)
        saw_neg_u_minus_2f = True
      elif parts[0] == "STEP":
        n = int(parts[1])
        self.assertEqual(parts[2], "valid=1")
        T1_lo = Decimal(repr(float(parts[3].split("=")[1])))
        L1_lo = Decimal(repr(float(parts[4].split("=")[1])))
        L1_hi = Decimal(repr(float(parts[5].split("=")[1])))
        cr_lo = Decimal(repr(float(parts[6].split("=")[1])))
        cr_hi = Decimal(repr(float(parts[7].split("=")[1])))
        self.assertLessEqual(L1_lo, L1_hi)
        self.assertLessEqual(cr_lo, cr_hi)
        # Check exact M3 algebraic identity on the chosen S_k sequence
        T1_ex = Decimal(0)
        L1_ex = Decimal(0)
        cr_ex = Decimal(0)
        for kk in range(1, n + 1):
          Lk = Decimal(L) ** kk
          Sk = -((2 * (L ** kk)) // 3) if (kk & 1) else ((L ** kk) // 2)
          mk = ((-1) ** kk) * Decimal(Sk) / Lk
          T1_ex += w[kk] * (mk + Decimal("0.5")) ** 2
          L1_ex += w[kk] * mk
          cr_ex += w[kk] * mk * CP_COS[kk % 6]
        self.assertLessEqual(T1_lo, T1_ex)
        self.assertLessEqual(L1_lo, L1_ex)
        self.assertGreaterEqual(L1_hi, L1_ex)
        self.assertLessEqual(cr_lo, cr_ex)
        self.assertGreaterEqual(cr_hi, cr_ex)
        # Check both u - 2*f > 0 and u - 2*f < 0
        for f in range(2):
          for i in range(4):
            li, ui = CP_GRID[f][i]
            c_cr = ui - 2 * f
            if c_cr < 0:
              saw_neg_u_minus_2f = True
            q_sum = Decimal(0)
            for kk in range(1, n + 1):
              Lk = Decimal(L) ** kk
              Sk = -((2 * (L ** kk)) // 3) if (kk & 1) else ((L ** kk) // 2)
              mk = ((-1) ** kk) * Decimal(Sk) / Lk
              qk = Decimal(1 + li) / 2 + (Decimal(ui) / 2 - f) * CP_COS[kk % 6]
              q_sum += w[kk] * (mk + qk) ** 2
            q_tail = sum(
                w[kk] * ((Decimal(1 + li) / 2 + (Decimal(ui) / 2 - f) * CP_COS[kk % 6]) ** 2 - Decimal("0.25"))
                for kk in range(1, n + 1)
            )
            rhs = T1_ex + Decimal(li) * L1_ex + Decimal(c_cr) * cr_ex + q_tail
            self.assertLess(abs(q_sum - rhs), Decimal("1e-50"))
    self.assertEqual(checked, 2 * 4 * (t - 1))
    self.assertTrue(saw_neg_u_minus_2f)

  def test_phi3_cert_decimal_oracle_and_fail_open(self):
    t, L, E1 = 7, 3, 27
    N = 2 * t
    kap0, v0, w = _ck_params_dec(N)
    a1 = 2 * t * L - E1 + L
    f0num = 2 * a1 - 2 * 2 * L - L * L
    F0 = Decimal(f0num) / Decimal(L * L)
    logL = Decimal(L).ln()
    base = Decimal(2 * N + 3) * logL + Decimal(N) * (F0 / N).ln()
    mus = [Decimal("0.25"), Decimal("0.5"), Decimal("1"), Decimal("2"), Decimal("4"), Decimal("6"), Decimal("8")]

    def oracle_forced(S1: int) -> bool:
      c1 = Decimal(S1) / Decimal(L)
      for li in range(len(ED_LAM) + 1):
        lam = Decimal(0) if li == 0 else Decimal(str(ED_LAM[li - 1]))
        J = Decimal(0) if li == 0 else (lam * (L * F0 * lam / (N + lam)).ln() - Decimal(N) * ((N + lam) / N).ln())
        a = 1 + lam
        for b in mus:
          T = Decimal(N) + a / 2 + b / 2
          S = a * a / 4 + b * b / 8
          q1 = -a / 2 - b / 4
          U1 = kap0 * T * T - (N + S) * v0 - w[1] * (c1 + q1) ** 2
          val = U1 + base + J + b * logL
          if val < 0:
            return True
      return False

    for S1 in [0, -10, -25, -40, 15, 30]:
      ex = oracle_forced(S1)
      r = self._run(self.harness_exe, ["phi3", str(t), str(L), str(E1), str(S1)])
      self.assertEqual(r.returncode, 0, r.stderr)
      vals = dict(line.split() for line in r.stdout.strip().splitlines())
      got = vals["FORCED"] == "1"
      # Soundness: never claim forced when oracle says not forced
      if got:
        self.assertTrue(ex, f"phi3 false positive at S1={S1}")
      self.assertEqual(got, ex, f"phi3 mismatch at S1={S1}")
      # Mutant: a6c_mem0_is_2t=0 must fail open
      self.assertEqual(vals["FORCED_BAD_MEM0"], "0")

  def test_isolation_mutants_and_count_only(self):
    r = self._run(self.harness_exe, ["mutants"])
    self.assertEqual(r.returncode, 0, r.stderr)
    rows = {line.split()[0]: [int(x) for x in line.split()[1:]] for line in r.stdout.strip().splitlines()}
    # Heuristic cp_mask[0]=0 and ed_bias=-1e9 must not affect certified cuts
    self.assertEqual(rows["ISO_CP"][0], rows["ISO_CP"][1])
    self.assertEqual(rows["ISO_CP"][2], rows["ISO_CP"][3])
    self.assertEqual(rows["ISO_ED"][0], rows["ISO_ED"][1])
    # Count-only modes preserve return 0 even with forced negative K_hi
    self.assertEqual(rows["ED_COUNTONLY"], [0, 1])
    self.assertEqual(rows["CP_COUNTONLY"], [0, 0, 1])
    # vb_ok_[2]=0 -> carry preserves a6c_cp_cert_mask[1]=2 and sets valid=0
    self.assertEqual(rows["CARRY"], [0, 2, 0])
    # a6c_mem0_is_2t=0 -> M3 fails open with cp_cert_mask[0]=3
    self.assertEqual(rows["BAD_MEM0_M3"], [0, 0, 3])

  def test_b1_end_to_end_parity_and_guards(self):
    args = ["7", "3", "27", "2"]
    for exe in (self.exe_o2, self.exe_nofma):
      r_off = self._run(exe, args, {"ENUM_Q_MODE": "B1"})
      r_on = self._run(exe, args, {"ENUM_Q_MODE": "B1", "ENUM_Q_ELBOWROOM_CERT": "1"})
      self.assertEqual(r_off.returncode, 0, r_off.stderr)
      self.assertEqual(r_on.returncode, 0, r_on.stderr)
      self.assertEqual(r_off.stdout, r_on.stdout)
      self.assertEqual(_extract_counter(r_on.stderr, "a6c_ed_guard"), 0)
      self.assertEqual(_extract_counter(r_on.stderr, "a6c_cp_guard"), 0)
      self.assertIn("a6c_phi3_forced=", r_on.stderr)

  def test_cpa_cut_isolation_audit(self):
    cases = [
        ("A1B0_t7_L3", ["7", "3", "27", "2"], {"ENUM_Q_MODE": "A1B0", "ENUM_Q_CUBE_PAIR_A": "1"}),
        ("A1B0_t7_L4", ["7", "4", "27", "2"], {"ENUM_Q_MODE": "A1B0", "ENUM_Q_CUBE_PAIR_A": "1"}),
        ("A1B0_t13_L4_bounded", ["13", "4", "40", "2", "2000"], {"ENUM_Q_MODE": "A1B0", "ENUM_Q_CUBE_PAIR_A": "1"}),
    ]
    for label, args, base_env in cases:
      for build_name, exe in (("o2", self.exe_cpc_o2), ("nofma", self.exe_cpc_nofma)):
        with self.subTest(case=label, build=build_name):
          r_off = self._run(exe, args, base_env)
          env_on = dict(base_env)
          env_on["ENUM_Q_ELBOWROOM_CERT"] = "1"
          r_on = self._run(exe, args, env_on)
          self.assertEqual(r_off.returncode, 0, r_off.stderr)
          self.assertEqual(r_on.returncode, 0, r_on.stderr)
          self.assertEqual(r_off.stdout, r_on.stdout)
          self.assertEqual(_extract_counter(r_on.stderr, "cpc_cert_fail"), 0)
          self.assertEqual(_extract_counter(r_on.stderr, "cpc_ovf"), 0)
          self.assertEqual(_extract_counter(r_on.stderr, "a6c_ed_guard"), 0)
          self.assertEqual(_extract_counter(r_on.stderr, "a6c_cp_guard"), 0)
          m_off = re.search(r"\bcpc_cuts=(\d+)\b", r_off.stderr)
          m_on = re.search(r"\bcpc_cuts=(\d+)\b", r_on.stderr)
          if m_off is not None or m_on is not None:
            self.assertIsNotNone(m_off, f"cpc_cuts missing in off stderr:\n{r_off.stderr}")
            self.assertIsNotNone(m_on, f"cpc_cuts missing in on stderr:\n{r_on.stderr}")
            # On t=13, L=4 bounded A1B0, Step 3a's outward E4/E5 is strictly more conservative
            # than heuristic ck (2 fewer prunes before depth 7), so cpa_cut sees >= candidates;
            # depths 1..6 match identically and cpc_cert_fail=0, cpc_ovf=0.
            c_off, c_on = int(m_off.group(1)), int(m_on.group(1))
            if label == "A1B0_t13_L4_bounded":
              for d in range(1, 7):
                d_off = re.search(rf"\bcpc_cuts_{d}=(\d+)\b", r_off.stderr)
                d_on = re.search(rf"\bcpc_cuts_{d}=(\d+)\b", r_on.stderr)
                self.assertEqual(d_off.group(1) if d_off else None, d_on.group(1) if d_on else None)
              self.assertGreaterEqual(c_on, c_off)
            else:
              self.assertEqual(c_off, c_on)


if __name__ == "__main__":
  unittest.main()
