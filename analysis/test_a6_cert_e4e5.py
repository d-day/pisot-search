"""Targeted tests for Step 3a WS2 (E10 + E4/E5) in enum_q.c (ENUM_Q_ELBOWROOM_CERT=1).

Covers:
- exact stdout parity across all 5 non-RAW modes (B0, A0, A1, B1, A1B0 ALIVE=0/1),
  both with default Step 3b cuts and with Step 3b cuts disabled (E4+E5 in isolation);
- counter sanity (a6c_e4_prunes > 0, a6c_e5_cuts > 0, guard counters == 0);
- off/unset byte-identical stdout and stderr with no a6c_ counters;
- resume parity with ENUM_Q_RESUME;
- multi-E1 slice_gen / V209 check, 60-digit Decimal oracle for a6c_bank_init() and
  a6c_slice_init(), and fail-open mutant checks (stale slice_gen, missing T_valid_mask
  bit, corrupted a6c_mem[0].ok).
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

getcontext().prec = 60

SELFTEST_DRIVER = r"""
#define main enum_q_orig_main
#include "enum_q.c"
#undef main

int main(void) {
  t = 7; L = 3; mode = MODE_B1; trace_k = 2;
  par_B0 = 0;
  a6c_on = 1;
  if (!a6_cert_fe64_ok() || !a6_cert_log_init(&a6c_logtab)) return 10;
  ipowL_[0] = 1;
  for (int i = 1; i < 64; i++) {
    long double nx = (long double)ipowL_[i-1] * (long double)L;
    ipowL_[i] = (ipowL_[i-1] != 0 && nx < 1e34L) ? ipowL_[i-1] * (__int128)L : 0;
  }
  ck_nb = 2;
  ck_M_[0] = 2 * t;
  ck_M_[1] = 2 * t + 1;
  if (!a6c_bank_init()) return 11;
  printf("BANK mem0_is_2t=%d w0_1_lo=%.17g w0_1_hi=%.17g c00=%.17g c11=%.17g\n",
         a6c_mem0_is_2t, a6c_w0_lo_d[1], a6c_w0_hi_d[1],
         a6c_const_hi_dl_ia[0][0][0], a6c_const_hi_dl_ia[1][1][0]);

  /* Multi-E1 slice check (V209): gen advances, req0 strictly increases with E1. */
  long long e1s[2] = {20, 24};
  for (int i = 0; i < 2; i++) {
    if (!a6c_slice_init(e1s[i])) return 12;
    double r00 = 0.0, r11 = 0.0;
    if (!a6c_get_req0_lo(0, 0, &r00) || !a6c_get_req0_lo(1, 1, &r11)) return 13;
    printf("SLICE e1=%lld gen=%llu req00=%.17g req11=%.17g f0lo=%.17g f0hi=%.17g\n",
           e1s[i], (unsigned long long)a6c_slice_gen, r00, r11,
           a6c_slice.F0_lo_d, a6c_slice.F0_hi_d);
  }

  /* Mutant 1: stale slice_gen mismatch -> a6c_get_req0_lo must refuse & bump slice_guard. */
  long long sg0 = a6c_slice_guard;
  double dummy = 0.0;
  a6c_slice.gen += 1;
  int m1_ret = a6c_get_req0_lo(0, 0, &dummy);
  printf("MUT1 ret=%d guard_inc=%lld\n", m1_ret, a6c_slice_guard - sg0);
  a6c_slice.gen = a6c_slice_gen;

  /* Mutant 2: missing T_valid_mask[n-1] bit -> ck_level returns 0, ck_c_interval returns UND. */
  a6c_T_valid_mask[1] = 0;
  double u_out = 0.0;
  int m2_lvl = a6c_ck_level(0, 2, 0, 0, &u_out);
  long long e_lo = 1, e_hi = 100;
  long long e5g0 = a6c_e5_guard;
  a6_cert_outcome_t m2_rng = a6c_ck_var_range(0, 2, 0, 0, (__int128)0, 1, 100, &e_lo, &e_hi);
  printf("MUT2 lvl=%d rng=%d e5_guard_inc=%lld\n", m2_lvl, (int)m2_rng, a6c_e5_guard - e5g0);

  /* Mutant 3: corrupted a6c_mem[0].ok = 0 -> falls back to valid member 1. */
  a6c_T_valid_mask[0] = 3;
  a6c_T_hat[0][0][0] = 0.0; a6c_T_hat[0][0][1] = 0.0;
  vb_ok_[1] = 1; SZ_[1] = 1;
  a6c_mem[0].ok = 0;
  int m3_fb = a6c_ck_level(0, 1, 0, 0, &u_out);
  a6c_mem[1].ok = 0;
  int m3_none = a6c_ck_level(0, 1, 0, 0, &u_out);
  printf("MUT3 fallback=%d none=%d\n", m3_fb, m3_none);
  return 0;
}
"""


def _strip_elapsed(stderr: str) -> str:
  return re.sub(r"elapsed=\d+", "elapsed=X", stderr)


def _dec_pi() -> Decimal:
  # Machin's formula: pi/4 = 4*atan(1/5) - atan(1/239)
  def atan_inv(q: int) -> Decimal:
    q2 = Decimal(q * q)
    term = Decimal(1) / Decimal(q)
    s = term
    k = 1
    while True:
      term = -term / q2
      add = term / Decimal(2 * k + 1)
      if abs(add) < Decimal("1e-58"):
        break
      s += add
      k += 1
    return s
  return Decimal(4) * (Decimal(4) * atan_inv(5) - atan_inv(239))


def _dec_cos(x: Decimal) -> Decimal:
  x2 = x * x
  term = Decimal(1)
  s = term
  k = 1
  while True:
    term = -term * x2 / Decimal((2 * k - 1) * (2 * k))
    if abs(term) < Decimal("1e-58"):
      break
    s += term
    k += 1
  return s


def _dec_sin(x: Decimal) -> Decimal:
  x2 = x * x
  term = x
  s = term
  k = 1
  while True:
    term = -term * x2 / Decimal((2 * k) * (2 * k + 1))
    if abs(term) < Decimal("1e-58"):
      break
    s += term
    k += 1
  return s


def _parse_counter(stderr: str, name: str) -> int:
  m = re.search(rf"\b{name}=(\d+)\b", stderr)
  if m is None:
    raise AssertionError(f"missing counter {name} in stderr: {stderr}")
  return int(m.group(1))


class TestA6CertE4E5(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls._tmp = tempfile.TemporaryDirectory()
    cls.exe = Path(cls._tmp.name) / "enum_q"
    cmd = ["gcc", "-O2", "-Wall", "-Wextra", "-o", str(cls.exe), str(SRC), "-lm"]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if res.returncode != 0:
      raise AssertionError(f"gcc failed:\n{res.stderr}\n{res.stdout}")

    cls.selftest_src = Path(cls._tmp.name) / "selftest.c"
    cls.selftest_exe = Path(cls._tmp.name) / "selftest"
    cls.selftest_src.write_text(SELFTEST_DRIVER, encoding="utf-8")
    res2 = subprocess.run(
        ["gcc", "-O2", "-Wall", "-Wextra", f"-I{SRC.parent}", "-o", str(cls.selftest_exe), str(cls.selftest_src), "-lm"],
        capture_output=True, text=True, check=False,
    )
    if res2.returncode != 0:
      raise AssertionError(f"selftest gcc failed:\n{res2.stderr}\n{res2.stdout}")

  @classmethod
  def tearDownClass(cls):
    cls._tmp.cleanup()

  def _run(self, args, env_extra):
    env = dict(os.environ)
    for k in ("ENUM_Q_ELBOWROOM_CERT", "ENUM_Q_ELBOWROOM_TAIL", "ENUM_Q_ELBOWROOM_LAT",
              "ENUM_Q_BOOKENDS_DUAL", "ENUM_Q_WEIGHIN", "ENUM_Q_TWINPAIR_ALIVE",
              "ENUM_Q_RESUME", "ENUM_Q_MAX_SEC"):
      env.pop(k, None)
    env.update(env_extra)
    return subprocess.run(
        [str(self.exe), *args], capture_output=True, text=True, env=env, check=False
    )

  def test_off_matches_unset(self):
    args = ["7", "3", "27", "2"]
    r_unset = self._run(args, {"ENUM_Q_MODE": "B1"})
    r_zero = self._run(args, {"ENUM_Q_MODE": "B1", "ENUM_Q_ELBOWROOM_CERT": "0"})
    self.assertEqual(r_unset.returncode, 0)
    self.assertEqual(r_zero.returncode, 0)
    self.assertEqual(r_unset.stdout, r_zero.stdout)
    self.assertEqual(_strip_elapsed(r_unset.stderr), _strip_elapsed(r_zero.stderr))
    self.assertNotIn("a6c_", r_unset.stderr)

  def test_parity_all_modes_default_and_isolated(self):
    cells = [
        ("B0",   ["7", "3", "23", "2"], {}),
        ("A0",   ["7", "3", "27", "2"], {}),
        ("A1",   ["7", "4", "27", "2"], {}),
        ("B1",   ["7", "3", "27", "2"], {}),
        ("A1B0", ["7", "3", "27", "2"], {"ENUM_Q_TWINPAIR_ALIVE": "1"}),
        ("A1B0", ["7", "3", "27", "2"], {"ENUM_Q_TWINPAIR_ALIVE": "0"}),
    ]
    isolated = {
        "ENUM_Q_ELBOWROOM_TAIL": "0",
        "ENUM_Q_ELBOWROOM_LAT": "0",
        "ENUM_Q_BOOKENDS_DUAL": "0",
        "ENUM_Q_WEIGHIN": "0",
    }
    for extra_label, extra_env in [("default", {}), ("isolated_e4e5", isolated)]:
      for mode, args, mode_env in cells:
        with self.subTest(config=extra_label, mode=mode, mode_env=mode_env):
          base_env = {"ENUM_Q_MODE": mode, **mode_env, **extra_env}
          r_off = self._run(args, {**base_env, "ENUM_Q_ELBOWROOM_CERT": "0"})
          r_on = self._run(args, {**base_env, "ENUM_Q_ELBOWROOM_CERT": "1"})
          self.assertEqual(r_off.returncode, 0)
          self.assertEqual(r_on.returncode, 0)
          self.assertEqual(r_off.stdout, r_on.stdout)
          self.assertEqual(_parse_counter(r_on.stderr, "a6c_e4_guard"), 0)
          self.assertEqual(_parse_counter(r_on.stderr, "a6c_e5_guard"), 0)
          self.assertEqual(_parse_counter(r_on.stderr, "a6c_slice_guard"), 0)
          self.assertGreater(_parse_counter(r_on.stderr, "a6c_e4_prunes"), 0)
          self.assertGreater(_parse_counter(r_on.stderr, "a6c_e5_cuts"), 0)

  def test_resume_parity(self):
    args = ["7", "3", "27", "2"]
    r_full = self._run(args, {"ENUM_Q_MODE": "B1", "ENUM_Q_ELBOWROOM_CERT": "1"})
    self.assertEqual(r_full.returncode, 0)
    # Resume from a valid mid-tree cursor with a6c_on=1 matches the same tail solutions
    # as with a6c_on=0.
    cursor = "20"
    r_res_off = self._run(args, {"ENUM_Q_MODE": "B1", "ENUM_Q_ELBOWROOM_CERT": "0", "ENUM_Q_RESUME": cursor})
    r_res_on = self._run(args, {"ENUM_Q_MODE": "B1", "ENUM_Q_ELBOWROOM_CERT": "1", "ENUM_Q_RESUME": cursor})
    self.assertEqual(r_res_off.returncode, 0)
    self.assertEqual(r_res_on.returncode, 0)
    self.assertEqual(r_res_off.stdout, r_res_on.stdout)
    self.assertEqual(_parse_counter(r_res_on.stderr, "a6c_e4_guard"), 0)
    self.assertEqual(_parse_counter(r_res_on.stderr, "a6c_e5_guard"), 0)

  def test_decimal_oracle_slice_gen_and_mutants(self):
    res = subprocess.run([str(self.selftest_exe)], capture_output=True, text=True, check=False)
    self.assertEqual(res.returncode, 0, f"selftest failed: {res.stderr}\n{res.stdout}")
    lines = {ln.split()[0]: ln for ln in res.stdout.strip().splitlines()}

    # 1. Exact 60-digit Decimal oracle for M = 2t = 14 Cohn-Kumar bank member 0.
    t, L, M, trace_k = 7, 3, 14, 2
    pi = _dec_pi()
    lg = [Decimal(0)] + [(Decimal(2) * _dec_sin(pi * Decimal(m) / Decimal(M))).ln() for m in range(1, M)]
    G1 = sum(_dec_cos(Decimal(2) * pi * Decimal(m) / Decimal(M)) * lg[m] for m in range(1, M))
    v0 = Decimal(1) - Decimal(M) / Decimal(2) - G1
    kap0 = (v0 + Decimal(M).ln()) / Decimal(M)
    kap = [Decimal(0)]
    for k in range(1, M):
      Gk = sum(_dec_cos(Decimal(2) * pi * Decimal((k * m) % M) / Decimal(M)) * lg[m] for m in range(1, M))
      kap.append((Decimal(2) / Decimal(M * M)) * (Decimal(M - k) * (Gk + v0) + Decimal(k) - Decimal(M) / Decimal(2)))
    w1_ref = -kap[1]
    N = Decimal(2 * t)
    c00_ref = kap0 * N * N - N * v0
    Kv_pi = kap0 + sum((-kap[k] if (k & 1) else kap[k]) for k in range(1, M))
    c11_ref = kap0 * (N + 1) * (N + 1) - (N + Decimal("0.5")) * v0 - Decimal("0.5") * Kv_pi

    mb = re.match(r"BANK mem0_is_2t=(\d+) w0_1_lo=([^ ]+) w0_1_hi=([^ ]+) c00=([^ ]+) c11=([^ ]+)", lines["BANK"])
    self.assertIsNotNone(mb)
    self.assertEqual(int(mb.group(1)), 1)
    self.assertLessEqual(Decimal(mb.group(2)), w1_ref)
    self.assertGreaterEqual(Decimal(mb.group(3)), w1_ref)
    self.assertGreaterEqual(Decimal(mb.group(4)), c00_ref)
    self.assertGreaterEqual(Decimal(mb.group(5)), c11_ref)

    # 2. Multi-E1 slice check (V209): gen advances, req0 strictly increases with E1, <= Decimal exact.
    slice_lines = [ln for ln in res.stdout.strip().splitlines() if ln.startswith("SLICE ")]
    self.assertEqual(len(slice_lines), 2)
    gens, req00s, req11s = [], [], []
    for ln in slice_lines:
      ms = re.match(r"SLICE e1=(\d+) gen=(\d+) req00=([^ ]+) req11=([^ ]+) f0lo=([^ ]+) f0hi=([^ ]+)", ln)
      self.assertIsNotNone(ms)
      E1 = int(ms.group(1))
      gens.append(int(ms.group(2)))
      r00, r11 = Decimal(ms.group(3)), Decimal(ms.group(4))
      f0lo, f0hi = Decimal(ms.group(5)), Decimal(ms.group(6))
      req00s.append(r00)
      req11s.append(r11)
      # MODE_B1: is_A=0, dl_s=1
      a1 = Decimal(2 * t * L - E1 + L)
      f0_ref = (Decimal(2) * a1 - Decimal(2 * trace_k * L) - Decimal(L * L)) / Decimal(L * L)
      self.assertLessEqual(f0lo, f0_ref)
      self.assertGreaterEqual(f0hi, f0_ref)
      for ia, dl, r_got in ((0, 0, r00), (1, 1, r11)):
        d = 2 * t + dl + (3 if ia else 2)
        req_ref = -Decimal(d + 2 * t) * Decimal(L).ln() - Decimal(2 * t) * (f0_ref / Decimal(2 * t)).ln()
        self.assertLessEqual(r_got, req_ref)
        self.assertGreater(r_got, req_ref - Decimal("1e-11"))
    self.assertGreater(gens[1], gens[0])
    self.assertGreater(req00s[1], req00s[0])
    self.assertGreater(req11s[1], req11s[0])

    # 3. Mutant checks.
    self.assertEqual(lines["MUT1"], "MUT1 ret=0 guard_inc=1")
    self.assertEqual(lines["MUT2"], "MUT2 lvl=0 rng=0 e5_guard_inc=1")
    self.assertEqual(lines["MUT3"], "MUT3 fallback=1 none=0")


if __name__ == "__main__":
  unittest.main()
