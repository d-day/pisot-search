#!/usr/bin/env python3
"""Mutation check for the ENUM_Q_BACKBONE_MARGINS code: each wrong change must fail analysis/test_a14_backbone_margins.py.

  python3 analysis/a14_exact_mutants.py --list
  python3 analysis/a14_exact_mutants.py M11          one wrong change: one run of the test file (seconds)
  python3 analysis/a14_exact_mutants.py --all        every one (minutes: run it in CI or on a node)
  python3 analysis/a14_exact_mutants.py T1 T2 -k test_t_    the same, running only the tests whose name has the text

It copies the test, the replay tool and muse-resume/pipeline into a temporary directory, changes one
line of the copy of enum_q.c and runs the test file there. The checkout is not touched.
Each line of output is `<name>: KILLED <failed tests>` or `<name>: SURVIVED`. Exit 0 when every chosen
change was killed, 1 when one survived, 2 when a pattern no longer matches the source.
Needs gcc. Standard library only.
"""
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# (name, what goes wrong, text in enum_q.c, replacement)
MUTANTS = (
    ('M1', 'the side of a critical-value condition is flipped',
     'int lower = ((sa > 0) == !(n & 1));', 'int lower = ((sa > 0) != !(n & 1));'),
    ('M2', 'the enclosure has no radius',
     'a14x_mul(R, nl, W); a14x_mul(R, nl, (a14x_u64)(t - k));', 'memset(R, 0, sizeof R);'),
    ('M3', 'Newton is not strict',
     '__int128 q = (num - 1)/(e2*(__int128)n*(t-n+2));', '__int128 q = num/(e2*(__int128)n*(t-n+2));'),
    ('M4', 'a lower condition excludes one integer too many',
     'return v->lower[i] ? (E <= v->lo[i]) :', 'return v->lower[i] ? (E <= v->lo[i] + 1) :'),
    ('M5', 'an upper condition excludes one integer too many',
     ': (E >= v->hi[i]); }', ': (E >= v->hi[i] - 1); }'),
    ('M6', 'the leaf and root-finder sites never keep',
     'return out != A14X_CONF;', 'return 0;'),
    ('M7', 'ceiling is floor',
     '  return -a14x_floor(w, nl, sh);\n', '  return a14x_floor(v, nl, sh);\n'),
    ('M8', 'a multiple root is never proved',
     '  for(int i=0;i<np;i++) if(ld_res_mod(Q, n, ld_pr_[i])) return 0;\n  return 1;', '  return 0;'),
    ('M9', 'a condition counts as met one integer too early',
     '(E >= v->hi[i] + 1) : (E <= v->lo[i] - 1)', '(E >= v->hi[i]) : (E <= v->lo[i])'),
    ('M10', 'the Newton bound is off by one',
     'if(a14x_newton(n, &nx) && nx + 1 < hb){ hb = nx + 1;', 'if(a14x_newton(n, &nx) && nx + 1 < hb){ hb = nx;'),
    ('M11', 'G_n(4) > 0 is not checked',
     '  return a14x_sgn(w, nl) > 0;\n', '  return 1;\n'),
    ('M12', 'H(4) is off by one',
     '  return a14x_floor(w, nl, A14X_FB*n);\n', '  return a14x_floor(w, nl, A14X_FB*n) - 1;\n'),
    ('M13', 'the size guard is removed',
     'v->guard = (n > 30 || t > 32);', 'v->guard = 0;'),
    ('M14', 'an undecided candidate is excluded',
     "if(a14x_disc_zero(n, E) == 1){ ct->kind = 'D'; a14x_disc_n++; return A14X_BAD; }\n  return A14X_UND;",
     "ct->kind = 'D'; return A14X_BAD;"),
    ('M15', 'the range is not widened',
     '  *pEmin = nmin; *pEmax = nmax;\n', '  (void)nmin; (void)nmax;\n'),
    ('M16', 'brackets count as complete without order and alternation',
     'if(!(v->B[i-1] < v->A[i]) || v->sg[i] == v->sg[i-1]) ok = 0;', '(void)0;'),
    ('M17', 'brackets count as complete with points missing',
     '  for(int i=1;i<=k;i++) if(v->st[i] != 1) ok = 0;\n  if(ok && v->sg[k] != -1) ok = 0;',
     '  if(v->st[k] != 1) ok = 0;'),
    ('M18', 'an excluded parent is ignored',
     "if(ps == A14X_BAD){ ct->kind = 'P'; return A14X_BAD; }", '(void)0;'),
    ('M19', 'the range loop does not read the rebuilt brackets (lower side)',
     "if(nb >= E){ lb = nb; e_lo = lb; c_lo.kind = 'C'; c_lo.idx = ni; E = lb; continue; }", '(void)ni;'),
    ('M20', 'the range loop does not read the rebuilt brackets (upper side)',
     "if(nb <= E){ hb = nb; e_hi = hb; c_hi.kind = 'C'; c_hi.idx = ni; E = hb; continue; }", '(void)ni;'),
    ('M21', 'an upper side with no certificate counts as confirmed (review of #956, High 1)',
     "    if(hk == '-'){ out_hi = A14X_UNC; nmax = A14X_SAT - 1; }", "    if(0){ out_hi = A14X_UNC; nmax = A14X_SAT - 1; }"),
    ('M22', 'the coefficient box excludes one integer too many',
     'if(bx && E >= bx){', 'if(bx && E >= bx - 1){'),
    ('M23', 'the multiple-root prime count rounds down (review of #956, High 2)',
     '  long np = (need + 60)/61;', '  long np = need/61;'),
    ('M24', 'a new prefix does not reset its table (ASTRA, review of the proven-margins design)',
     '  a14x_level *v = &a14x_lv[n];\n  int k = n - 1;\n  v->k = k; v->nl = a14x_nl(n); v->roots = roots;',
     '  if(1) return;\n  a14x_level *v = &a14x_lv[n];\n  int k = n - 1;\n  v->k = k; v->nl = a14x_nl(n); v->roots = roots;'),
    ('M25', 'a table for another prefix is read without a check',
     '  if(!a14x_fresh(n)){ a14x_stale++;', '  if(0){ a14x_stale++;'),
    ('M26', 'an uncertified status rejects (only a certified BAD may)',
     'return out != A14X_CONF;                                     // only', 'return out == A14X_REFU || out == A14X_UNDE;   // only'),
    # the trial-point inequality (a14x_tpoint; ASTRA's review of PR 1012)
    ('T1', 'the trial point drops its error terms',
     '  a14x_teval(v, n, x, &p, &eg, &dp, &ed, &h, &eh);\n',
     '  a14x_teval(v, n, x, &p, &eg, &dp, &ed, &h, &eh);\n  eg = 0.0; ed = 0.0; eh = 0.0;\n'),
    ('T2', 'the trial point tests the slope of the other side',
     'int want_nonpos = (upper == 0) ? even : !even;', 'int want_nonpos = (upper == 0) ? !even : even;'),
    ('T3', 'the trial point is a neighbouring root (lower end)',
     'tpok = a14x_tpoint(n, 0, roots[xp-1], fmin - 1);', 'tpok = a14x_tpoint(n, 0, roots[xp > 1 ? xp-2 : xp-1], fmin - 1);'),
    ('T4', 'the trial point excludes one integer too many (lower end)',
     'tpok = a14x_tpoint(n, 0, roots[xp-1], fmin - 1);', 'tpok = a14x_tpoint(n, 0, roots[xp-1], fmin);'),
    ('T5', 'the trial point has the sign of E_n wrong',
     'const double se = (n & 1) ? -(double)e0 : (double)e0;', 'const double se = (n & 1) ? (double)e0 : -(double)e0;'),
    ('T6', 'H is evaluated at a point other than the one of G_k',
     'y  = y*x + cH[j]; sy  = sy*x + fabs(cH[j]);', 'y  = y*(x + 0.001) + cH[j]; sy  = sy*x + fabs(cH[j]);'),
    ('T7', 'the inequality has the wrong weight (n-2 for n-1)',
     '(double)((n-1)*(t-n+1)) * ag * ag', '(double)((n-2)*(t-n+1)) * ag * ag'),
    ('T8', 'the forward error bounds are zero',
     '*peg = sp*(double)(2*k + 8)*u; *ped = sdp*(double)(4*k + 8)*u; *peh = sh*(double)(2*n + 8)*u;',
     '*peg = 0.0; *ped = 0.0; *peh = 0.0;'),
    ('T9', 'the trial point is a neighbouring root (upper end)',
     'tpok = a14x_tpoint(n, 1, roots[xp-1], fmax + 1);', 'tpok = a14x_tpoint(n, 1, roots[xp > 1 ? xp-2 : xp-1], fmax + 1);'),
    ('T10', 'the trial point excludes one integer too many (upper end)',
     'tpok = a14x_tpoint(n, 1, roots[xp-1], fmax + 1);', 'tpok = a14x_tpoint(n, 1, roots[xp-1], fmax);'),
    # round 2 (ASTRA's second review of PR 1012): three comparisons, edge proofs, root-search exit, integer cap
    ('U1', 'the three comparisons drop the error margin U on the slope',
     'isfinite(d) && isfinite(w) && z*d >= U && z*w >= T)', 'isfinite(d) && isfinite(w) && z*d >= 0.0 && z*w >= T)'),
    ('U2', 'the three comparisons drop the error margin T on the value of H + sE',
     'isfinite(d) && isfinite(w) && z*d >= U && z*w >= T)', 'isfinite(d) && isfinite(w) && z*d >= U && z*w >= 0.0)'),
    ('U3', 'the three comparisons have the sign of w wrong',
     'isfinite(d) && isfinite(w) && z*d >= U && z*w >= T)', 'isfinite(d) && isfinite(w) && z*d >= U && -z*w >= T)'),
    ('U4', 'the three comparisons forget the factor L',
     'd = (double)L * a14x_td[n-1][lane]', 'd = a14x_td[n-1][lane]'),
    ('U5', 'the three comparisons take the other side',
     'z = (upper ? 1.0 : -1.0) * s;', 'z = (upper ? -1.0 : 1.0) * s;'),
    ('U6', 'the three comparisons do not check that the value of G_k is small',
     '&& fabs(g) <= T && isfinite(d)', '&& isfinite(d)'),
    ('U7', 'the edge proof by one prime accepts a discriminant bound up to 2^62',
     'const a14x_u128 lim = (a14x_u128)1 << 61;', 'const a14x_u128 lim = (a14x_u128)1 << 62;'),
    ('U8', 'the edge proof by one prime uses a small prime',
     'if(ld_res_mod(Q, n, ld_pr_[0]) == 0){ a14x_eg_prime++;', 'if(ld_res_mod(Q, n, 3) == 0){ a14x_eg_prime++;'),
    ('U9', 'the rational double root is not checked on G_k',
     'if(a14x_horner0(Q, n, p, q) && a14x_horner0(R, k, p, q)){', 'if(a14x_horner0(Q, n, p, q)){'),
    # Known gaps of round 2, tried and SURVIVED (no small test cell has a valid E_n on the Newton cap, and the root
    # search exit is sound by construction: the tuple is paired with the evaluated point): U10 lowers the integer
    # cap by one (`Emax = cap_nx - 1`); U11 loosens the root-search exit to 2^-14 (or 2^-2) of the Newton step.
    # Known gap, tried and SURVIVED (no test cell puts a critical value within ~1e-13 of an integer, or a bracket
    # with equal end signs at a binding root): K1 drops the Lemma B error term R; K2 accepts equal end signs of G_k.
    ('K3', 'the kernel rounds its value bound the wrong way',
     'long double bd = low ? floorl(lo_) : ceill(hi_);', 'long double bd = low ? ceill(lo_) + 3 : floorl(hi_) - 3;'),
)


def run(names, only=None):
    with tempfile.TemporaryDirectory() as dst:
        os.makedirs(os.path.join(dst, 'analysis'))
        for f in ('test_a14_backbone_margins.py', 'a14_exact_replay.py'):
            shutil.copy(os.path.join(ROOT, 'analysis', f), os.path.join(dst, 'analysis', f))
        os.makedirs(os.path.join(dst, 'muse-resume', 'pipeline'))
        for f in os.listdir(os.path.join(ROOT, 'muse-resume', 'pipeline')):
            if f.endswith(('.py', '.c', '.h')):
                shutil.copy(os.path.join(ROOT, 'muse-resume', 'pipeline', f), os.path.join(dst, 'muse-resume', 'pipeline', f))
        cpath = os.path.join(dst, 'muse-resume', 'pipeline', 'enum_q.c')
        with open(cpath, 'rb') as fh:
            orig = fh.read().decode().replace('\r\n', '\n')
        worst = 0
        for name, what, old, new in MUTANTS:
            if name not in names:
                continue
            if orig.count(old) != 1:
                print(f'{name}: the pattern matches {orig.count(old)} times, not once ({what})', flush=True)
                worst = 2
                continue
            with open(cpath, 'w', newline='\n') as fh:
                fh.write(orig.replace(old, new))
            cmd = [sys.executable, '-m', 'unittest', 'analysis.test_a14_backbone_margins']
            if only:                                    # -k PATTERN: only the tests whose name has it (a quick check of one group)
                cmd[3:3] = ['-k', only]
            r = subprocess.run(cmd, cwd=dst, capture_output=True, text=True)
            failed = sorted({ln.split()[1] for ln in r.stderr.splitlines() if ln.startswith(('FAIL:', 'ERROR:'))})
            if failed:
                print(f'{name}: KILLED {" ".join(failed)}', flush=True)
            else:
                print(f'{name}: SURVIVED (rc={r.returncode}; {what})', flush=True)
                worst = max(worst, 1)
        return worst


def main(argv):
    if len(argv) < 2 or argv[1] in ('-h', '--help'):
        print(__doc__)
        return 2
    if argv[1] == '--list':
        for name, what, _, _ in MUTANTS:
            print(f'{name}: {what}')
        return 0
    known = [m[0] for m in MUTANTS]
    only = None
    if '-k' in argv:
        i = argv.index('-k')
        only = argv[i + 1]
        argv = argv[:i] + argv[i + 2:]
    names = known if argv[1] == '--all' else argv[1:]
    for n in names:
        if n not in known:
            print(f'unknown change {n}; see --list', file=sys.stderr)
            return 2
    return run(names, only)


if __name__ == '__main__':
    sys.exit(main(sys.argv))
