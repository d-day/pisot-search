"""Targeted tests for Step 3b Wave 2A WS-T (Certified Toeplitz E1-E3 + 448-bit fallback + lazy M1).

Checks:
- 60-digit Decimal oracle on a6_cert_tfast_eval, a6c_tzx_form_hi, a6c_tz_logdet_hi (kinds 0..3),
  a6c_tz_logdet_448, and a6c_toep_logD_hi (E2 split + E3 joint with -ln(2) for ia=1,dl=1);
- E1 near-zero negative (tfast UND -> cold 448-bit confirms), near-zero positive (kept), and
  clear negative (tfast kill without 448-bit call);
- Cache invalidation on prefix_gen, slice_gen, and a6c_t_invalidate();
- End-to-end parity across all 5 modes (B0, A0, A1, B1, A1B0 masked/unmasked) on t=7, L=3/4/7,
  a6c_e23_guard==0, a6c_e23_prunes>0 at toep_gate=0.0, and a6c_m1_toep_tight_calls>0 on L=7.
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


def _exact_logdet_decimal(S, Ns, L_val, n_use):
  """60-digit Decimal exact log det T_{Ns-1} using Levinson up to j=min(n_use, Ns-1) + tail."""
  L_d = Decimal(L_val)
  c = [Decimal(S[d]) / (L_d ** d) for d in range(n_use + 1)]
  beta = Decimal(Ns)
  phi = [Decimal(1)]
  acc = beta.ln()
  last_lg = acc
  J = min(n_use, Ns - 1)
  for j in range(1, J + 1):
    num = sum(phi[i] * c[i + 1] for i in range(j))
    al = num / beta
    w = [Decimal(0)] * (j + 1)
    for i in range(j):
      w[i + 1] = phi[i]
    for i in range(j):
      w[i] -= al * phi[j - 1 - i]
    om = Decimal(1) - al * al
    if om <= 0:
      break
    beta = beta * om
    lg = beta.ln()
    acc += lg
    last_lg = lg
    phi = w
  rem = Ns - 1 - J
  if rem > 0:
    acc += Decimal(rem) * last_lg
  return acc


def _exact_q_decimal(w, S, L_val):
  j = len(w) - 1
  L_d = Decimal(L_val)
  c = [Decimal(S[d]) / (L_d ** d) for d in range(j + 1)]
  q = Decimal(0)
  for d in range(j + 1):
    if d == 0:
      s = sum(w[i] * w[i] for i in range(j + 1))
    else:
      s = Decimal(2) * sum(w[i] * w[i + d] for i in range(j + 1 - d))
    q += s * c[d]
  return q


def _shifted_S(S_base, kind, t_val, L_val):
  ia = (kind >> 1) & 1
  dl = kind & 1
  out = [2 * t_val + dl + ia]
  for d in range(1, len(S_base)):
    oo = (1 if ia else 0) + (((-1) if (d & 1) else 1) if dl else 0)
    out.append(S_base[d] + oo * (L_val ** d))
  return out


def _get_counter(stderr, name):
  m = re.search(rf"\b{re.escape(name)}=(\d+)\b", stderr)
  if m is None:
    raise AssertionError(f"counter {name} missing from stderr:\n{stderr}")
  return int(m.group(1))


class TestA6CertToep(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls._tmp = tempfile.TemporaryDirectory()
    cls.exe = Path(cls._tmp.name) / "enum_q"
    cmd = ["gcc", "-O2", "-Wall", "-Wextra", "-o", str(cls.exe), str(SRC), "-lm"]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if res.returncode != 0:
      raise AssertionError(f"gcc failed:\n{res.stderr}\n{res.stdout}")

    # Direct C harness wrapping enum_q.c to test internal WS-T functions directly.
    harness_c = Path(cls._tmp.name) / "wst_harness.c"
    harness_c.write_text(
        f"""
#define main enum_q_orig_main
#include "{SRC}"
#undef main

static void setup_env(int tt, int LL, int md) {{
  t = tt;
  L = LL;
  mode = md;
  trace_k = 2;
  a6c_on = 1;
  ipowL_[0] = 1;
  ipowL_ld_[0] = 1.0L;
  for (int i = 1; i < 64; i++) {{
    __int128 p = 0;
    if (!__builtin_mul_overflow(ipowL_[i-1], (__int128)L, &p)) {{
      ipowL_[i] = p;
      ipowL_ld_[i] = i128_ld(p);
    }} else {{
      ipowL_[i] = 0;
      ipowL_ld_[i] = 0.0L;
    }}
  }}
  if (!a6_cert_fe64_ok() || !a6_cert_log_init(&a6c_logtab)) {{
    fprintf(stderr, "init logtab failed\\n");
    exit(2);
  }}
  if (!a6_cert_init_consts(&a6c_ln2, &a6c_pi)) {{
    fprintf(stderr, "init consts failed\\n");
    exit(2);
  }}
  a6c_logL = a6_iv_log(a6c_ln2, a6_iv_pt((long double)L));
  a6c_logL_lo_d = a6_iv_to_d_lo(a6c_logL);
  a6c_logL_hi_d = a6_iv_to_d_hi(a6c_logL);
  E_[0] = L;
  SZ_[0] = 2 * t;
  vb_ok_[0] = 1;
  a6c_bump_gen(&a6c_slice_gen);
  a6c_slice.valid = 1;
  a6c_slice.gen = a6c_slice_gen;
  a6c_bump_gen(&a6c_cand_gen);
  a6c_cand.cand_gen = a6c_cand_gen;
}}

int main(int argc, char **argv) {{
  if (argc < 2) return 2;
  const char *cmd = argv[1];

  if (strcmp(cmd, "oracle_logdet") == 0) {{
    int tt = atoi(argv[2]), LL = atoi(argv[3]), n = atoi(argv[4]);
    setup_env(tt, LL, MODE_A1);
    for (int d = 1; d <= n; d++) {{
      SZ_[d] = strtoll(argv[4 + d], NULL, 10);
      vb_ok_[d] = 1;
    }}
    a6c_bump_gen(&a6c_prefix_gen[n]);
    a6c_cand.hq0 = 1; a6c_cand.Q0_hi = 15.0;
    a6c_cand.hq4 = 1; a6c_cand.Q4_hi = 18.0;
    for (int kind = 0; kind < 4; kind++) {{
      double ld_fast = 0.0, ld_448 = 0.0;
      int ok_f = a6c_tz_logdet_hi(n, kind, &ld_fast);
      __int128 S[20];
      long double c_tmp = 0.0L;
      for (int d = 0; d <= n; d++) a6c_tz_fill_moment(d, kind, &S[d], &c_tmp);
      int Ns = 2 * t + (kind & 1) + ((kind >> 1) & 1);
      int ok_4 = a6c_tz_logdet_448(n, S, Ns, &ld_448);
      printf("KIND %d %d %.17g %d %.17g\\n", kind, ok_f, ld_fast, ok_4, ld_448);
    }}
    for (int ia = 0; ia < 2; ia++) {{
      for (int dl = 0; dl < 2; dl++) {{
        double lD = 0.0;
        int ok = a6c_toep_logD_hi(n, ia, dl, &lD);
        printf("LOGD %d %d %d %.17g\\n", ia, dl, ok, lD);
      }}
    }}
    return 0;
  }}

  if (strcmp(cmd, "tfast_form_check") == 0) {{
    setup_env(7, 3, MODE_B0);
    /* S_0=14, S_1=3, S_2=6 */
    SZ_[1] = 3; SZ_[2] = 6; vb_ok_[1] = 1; vb_ok_[2] = 1;
    long double c_hat[3] = {{ 14.0L, 1.0L, 6.0L / 9.0L }};
    long double w[3] = {{ -0.25L, 0.5L, 1.0L }};
    long double q_hi_ld = 0.0L;
    double beta_hi_d = 0.0;
    a6_cert_outcome_t o = a6_cert_tfast_eval(2, w, c_hat, &q_hi_ld, &beta_hi_d);
    __int128 S[3] = {{ 14, 3, 6 }};
    long long v[3] = {{ 0 }};
    a6c_tz_quantize_monic(2, w, v);
    long double q448_hi = 0.0L;
    int ok448 = a6c_tzx_form_hi(2, v, S, &q448_hi);
    printf("TFAST %d %.21Lg %.17g %d %.21Lg\\n", (int)o, q_hi_ld, beta_hi_d, ok448, q448_hi);
    return 0;
  }}

  if (strcmp(cmd, "e1_cases") == 0) {{
    /* Build exact t=2, L=1 prefix where Toeplitz matrix T_1 = [[4, c1], [c1, 4]].
     * For w = [-1, 1], form is w^T T_1 w = 8 - 2*c1.
     * Note tz_exact_infeasible checks power sums against E_1..E_n, so construct real E_. */
    setup_env(2, 1, MODE_B0);
    ibinom_[0][0] = 1;
    for (int r = 1; r < 64; r++) {{
      ibinom_[r][0] = ibinom_[r][r] = 1;
      for (int c = 1; c < r; c++) ibinom_[r][c] = ibinom_[r-1][c-1] + ibinom_[r-1][c];
    }}
    /* Case A: E_1 = 0 => A_1 = 4, S_1 = -4, T_1 = [[4,-4],[-4,4]].
     * Wait: pick E_1 = -1 => A_1 = 3, S_1 = -3 => w=[1,1] gives 8-6=2 (positive).
     * Pick E_1 = 9 => A_1 = -5? Actually A_1 = C(4,1)*E_0 - E_1 = 4 - E_1, S_1 = -A_1 = E_1 - 4.
     * For E_1 = 9: S_1 = 5 > 4, w=[-1, 1] gives 8 - 10 = -2 < 0 (clear negative!). */
    E_[1] = 9;
    AZ_[1] = 4 - 9;
    SZ_[1] = 9 - 4;
    vb_ok_[1] = 1;
    long double w_clear[2] = {{ -1.0L, 1.0L }};
    int k1 = a6c_tz_e1_infeasible(1, w_clear);
    printf("CASE_CLEAR kill=%d tfast=%lld c448=%lld k448=%lld\\n",
           k1, a6c_e1_tfast_kills, a6c_e1_448_calls, a6c_e1_448_kills);

    /* Case B: Near-zero negative with exact integer quantization at j=3:
     * Take t=3, L=1, E_[1..3] such that S_0=6, S_1=5, S_2=0, S_3=0? No, just use
     * t=2, L=1, S_0=4, S_1=5? Wait: for t=3, L=1, any E_[1..3] gives exact AZ_/SZ_ via
     * tzx_power_sums. We just need S_1 = 5*t/2 -> pick t=4 (S_0=8), E_1 = 8 + 10 = 18
     * (A_1 = 8 - 18 = -10, S_1 = 10) => T_1 = [[8, 10],[10, 8]], root at x=-2 (no: x=-0.5!).
     * Better: S_0=8, S_1=10 -> w = [0, 0, -2 + 2^-57, 1]: exact q = -12*2^-57 + 8*2^-114 < 0.
     * For j=3, (2*j+14)=20, A = 8*(4+1) + 2*2*10 + 2*|c_2|*... >= 80,
     * err = 20 * 2^-64 * A >= 12.5 * 2^-57 > 12 * 2^-57 = |q|!
     * So q_hi > 0 (a6_cert_tfast_eval does NOT kill!), and cold 448-bit confirms kill=1! */
    a6c_e1_tfast_kills = a6c_e1_448_calls = a6c_e1_448_kills = 0;
    setup_env(4, 1, MODE_B0);
    ibinom_[0][0] = 1;
    for (int r = 1; r < 64; r++) {{
      ibinom_[r][0] = ibinom_[r][r] = 1;
      for (int c = 1; c < r; c++) ibinom_[r][c] = ibinom_[r-1][c-1] + ibinom_[r-1][c];
    }}
    E_[0] = 1; E_[1] = 18; E_[2] = 0; E_[3] = 0;
    tzx_power_sums(3, AZ_, SZ_);
    vb_ok_[1] = vb_ok_[2] = vb_ok_[3] = 1;
    long double c_b[4] = {{ 8.0L, i128_ld(SZ_[1]), i128_ld(SZ_[2]), i128_ld(SZ_[3]) }};
    long double w_near_neg[4] = {{ 0.0L, 0.0L, -2.0L + 0x1p-57L, 1.0L }};
    long double qhi_b = 0.0L; double bd_b = 0.0;
    a6_cert_outcome_t ob = a6_cert_tfast_eval(3, w_near_neg, c_b, &qhi_b, &bd_b);
    int k2 = a6c_tz_e1_infeasible(3, w_near_neg);
    printf("CASE_NEAR_NEG tfast_o=%d kill=%d tfast=%lld c448=%lld k448=%lld\\n",
           (int)ob, k2, a6c_e1_tfast_kills, a6c_e1_448_calls, a6c_e1_448_kills);

    /* Case C: Near-zero positive: w = [0, 0, -2 - 2^-57, 1] => exact q = +12*2^-57 > 0 (kept!). */
    a6c_e1_tfast_kills = a6c_e1_448_calls = a6c_e1_448_kills = 0;
    long double w_near_pos[4] = {{ 0.0L, 0.0L, -2.0L - 0x1p-57L, 1.0L }};
    int k3 = a6c_tz_e1_infeasible(3, w_near_pos);
    printf("CASE_NEAR_POS kill=%d tfast=%lld c448=%lld k448=%lld\\n",
           k3, a6c_e1_tfast_kills, a6c_e1_448_calls, a6c_e1_448_kills);
    return 0;
  }}

  if (strcmp(cmd, "cache_inval") == 0) {{
    setup_env(7, 3, MODE_B0);
    SZ_[1] = 3; vb_ok_[1] = 1;
    SZ_[2] = 6; vb_ok_[2] = 1;
    a6c_bump_gen(&a6c_prefix_gen[2]);
    double ld1 = 0.0, ld2 = 0.0, ld3 = 0.0;
    int ok1 = a6c_tz_logdet_hi(2, 0, &ld1);
    int v_before = a6c_tz_pref[2][0].valid;
    /* Mutate SZ_[1] without bumping prefix_gen: stale cache hit expected. */
    SZ_[1] = 18;
    int ok2 = a6c_tz_logdet_hi(2, 0, &ld2);
    /* Bump prefix_gen[2]: must miss cache and recompute with SZ_[1]=18. */
    a6c_bump_gen(&a6c_prefix_gen[2]);
    int ok3 = a6c_tz_logdet_hi(2, 0, &ld3);
    /* Populate cand0 and test a6c_t_invalidate(). */
    a6c_cand.hq0 = 1; a6c_cand.Q0_hi = 10.0;
    a6c_cand.hq4 = 1; a6c_cand.Q4_hi = 10.0;
    double lD = 0.0;
    a6c_toep_logD_hi(2, 0, 0, &lD);
    int c0_before = a6c_tz_cand0.valid;
    a6c_t_invalidate();
    int v_after = a6c_tz_pref[2][0].valid;
    int c0_after = a6c_tz_cand0.valid;
    printf("CACHE %d %.17g %d %.17g %d %.17g vb=%d va=%d c0b=%d c0a=%d\\n",
           ok1, ld1, ok2, ld2, ok3, ld3, v_before, v_after, c0_before, c0_after);
    return 0;
  }}

  return 2;
}}
""",
        encoding="utf-8",
    )
    cls.harness = Path(cls._tmp.name) / "wst_harness"
    hcmd = ["gcc", "-O2", "-o", str(cls.harness), str(harness_c), "-lm"]
    hres = subprocess.run(hcmd, capture_output=True, text=True, check=False)
    if hres.returncode != 0:
      raise AssertionError(f"harness gcc failed:\n{hres.stderr}\n{hres.stdout}")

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

  def test_decimal_oracle_logdet_and_identities(self):
    # (t=7, L=3, n=4) with realistic small moments (PSD Toeplitz).
    t_val, L_val = 7, 3
    S_tail = [3, 6, 9, 12]
    S_base = [2 * t_val] + S_tail
    res = subprocess.run(
        [str(self.harness), "oracle_logdet", str(t_val), str(L_val), "4",
         *[str(x) for x in S_tail]],
        capture_output=True, text=True, check=True,
    )
    exact_ld = {}
    fast_ld = {}
    for line in res.stdout.splitlines():
      parts = line.split()
      if parts[0] == "KIND":
        kind = int(parts[1])
        ok_f, ld_f = int(parts[2]), Decimal(parts[3])
        ok_4, ld_4 = int(parts[4]), Decimal(parts[5])
        Ns = 2 * t_val + (kind & 1) + ((kind >> 1) & 1)
        Sk = _shifted_S(S_base, kind, t_val, L_val)
        ex = _exact_logdet_decimal(Sk, Ns, L_val, 4)
        exact_ld[kind] = ex
        fast_ld[kind] = ld_f
        self.assertEqual(ok_f, 1, f"kind={kind} fast failed")
        self.assertEqual(ok_4, 1, f"kind={kind} 448 failed")
        self.assertGreaterEqual(ld_f, ex, f"kind={kind}: ld_fast < exact")
        self.assertGreaterEqual(ld_4, ex, f"kind={kind}: ld_448 < exact")
      elif parts[0] == "LOGD":
        ia, dl, ok, lD = int(parts[1]), int(parts[2]), int(parts[3]), Decimal(parts[4])
        self.assertEqual(ok, 1)
        # Verify E2 split and E3 joint upper bounds against exact oracle.
        ex_split = exact_ld[0]
        if dl:
          ex_split += Decimal(15).ln() - Decimal(L_val).ln()
        if ia:
          ex_split += Decimal(18).ln() - Decimal(L_val).ln()
        kind = (ia << 1) | dl
        if kind != 0:
          ex_joint = Decimal("0.5") * (exact_ld[0] + exact_ld[kind])
          if ia and dl:
            ex_joint -= Decimal(2).ln()
          self.assertGreaterEqual(lD, min(ex_split, ex_joint), f"ia={ia} dl={dl}: lD < exact min")
        else:
          self.assertGreaterEqual(lD, ex_split, "ia=0 dl=0: lD < exact")

  def test_tfast_and_448_form_oracle(self):
    res = subprocess.run(
        [str(self.harness), "tfast_form_check"],
        capture_output=True, text=True, check=True,
    )
    parts = res.stdout.strip().split()
    self.assertEqual(parts[0], "TFAST")
    outcome, q_hi_ld, beta_hi_d, ok448, q448_hi = (
        int(parts[1]), Decimal(parts[2]), Decimal(parts[3]), int(parts[4]), Decimal(parts[5])
    )
    self.assertEqual(outcome, 1)  # A6_CERT_ALIVE
    self.assertEqual(ok448, 1)
    ex_q = _exact_q_decimal([Decimal("-0.25"), Decimal("0.5"), Decimal("1")], [14, 3, 6], 3)
    self.assertGreaterEqual(q_hi_ld, ex_q)
    self.assertGreaterEqual(beta_hi_d, ex_q)
    self.assertGreaterEqual(q448_hi, ex_q)

  def test_e1_clear_near_neg_and_near_pos(self):
    res = subprocess.run(
        [str(self.harness), "e1_cases"],
        capture_output=True, text=True, check=True,
    )
    lines = {ln.split()[0]: ln for ln in res.stdout.strip().splitlines()}
    # Clear negative: killed by T-fast, zero 448-bit fallback calls.
    self.assertIn("kill=1 tfast=1 c448=0 k448=0", lines["CASE_CLEAR"])
    # Near-zero negative: T-fast returns ALIVE (1) (q_hi > 0), cold 448-bit confirms kill.
    self.assertIn("tfast_o=1 kill=1 tfast=0 c448=1 k448=1", lines["CASE_NEAR_NEG"])
    # Near-zero positive: kept (kill=0).
    self.assertIn("kill=0", lines["CASE_NEAR_POS"])

  def test_cache_invalidation(self):
    res = subprocess.run(
        [str(self.harness), "cache_inval"],
        capture_output=True, text=True, check=True,
    )
    parts = res.stdout.strip().split()
    self.assertEqual(parts[0], "CACHE")
    ok1, ld1, ok2, ld2, ok3, ld3 = (
        int(parts[1]), float(parts[2]),
        int(parts[3]), float(parts[4]),
        int(parts[5]), float(parts[6]),
    )
    self.assertEqual((ok1, ok2, ok3), (1, 1, 1))
    self.assertEqual(ld1, ld2)       # same prefix_gen -> cache hit
    self.assertNotEqual(ld1, ld3)    # bumped prefix_gen -> recomputed
    self.assertIn("vb=1 va=0 c0b=1 c0a=0", res.stdout)

  def test_end_to_end_parity_all_modes_and_lazy_m1(self):
    cells = [
        ("B0", ["7", "3", "23", "2"], {}),
        ("A0", ["7", "3", "23", "2"], {}),
        ("A1", ["7", "4", "27", "2"], {}),
        ("B1", ["7", "3", "27", "2"], {}),
        ("A1B0", ["7", "4", "27", "2"], {"ENUM_Q_A1B0_ALIVE": "0"}),
        ("A1B0", ["7", "4", "27", "2"], {"ENUM_Q_A1B0_ALIVE": "1"}),
    ]
    total_e23_prunes = 0
    for mode, args, extra in cells:
      with self.subTest(mode=mode, args=args, extra=extra):
        base = {"ENUM_Q_MODE": mode, "ENUM_Q_ELBOWROOM_TOEP_GATE": "0.0", **extra}
        r_off = self._run(args, base)
        r_on = self._run(args, {**base, "ENUM_Q_ELBOWROOM_CERT": "1"})
        self.assertEqual(r_off.returncode, 0)
        self.assertEqual(r_on.returncode, 0)
        self.assertEqual(r_off.stdout, r_on.stdout)
        self.assertEqual(_get_counter(r_on.stderr, "a6c_e23_guard"), 0)
        total_e23_prunes += _get_counter(r_on.stderr, "a6c_e23_prunes")
    self.assertGreater(total_e23_prunes, 0)

    # Lazy M1 tightening check on L=7 with toep_gate=10.0 (skips eager Toeplitz).
    args_l7 = ["7", "7", "23", "2", "100000"]
    env_l7 = {
        "ENUM_Q_MODE": "B0",
        "ENUM_Q_WEIGHIN": "1",
        "ENUM_Q_ELBOWROOM_TOEP_GATE": "10.0",
    }
    r_off = self._run(args_l7, env_l7)
    r_on = self._run(args_l7, {**env_l7, "ENUM_Q_ELBOWROOM_CERT": "1"})
    self.assertEqual(r_off.returncode, 0)
    self.assertEqual(r_on.returncode, 0)
    self.assertEqual(r_off.stdout, r_on.stdout)
    self.assertEqual(_get_counter(r_on.stderr, "a6c_e23_guard"), 0)
    self.assertGreater(_get_counter(r_on.stderr, "a6c_m1_toep_tight_calls"), 0)


if __name__ == "__main__":
  unittest.main()
