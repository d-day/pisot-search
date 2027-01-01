#!/usr/bin/env python3
"""Mutation check for the ENUM_Q_A14_EXACT code: each wrong change must fail analysis/test_a14_exact.py.

  python3 analysis/a14_exact_mutants.py --list
  python3 analysis/a14_exact_mutants.py --check      every pattern matches its file exactly once (no test run)
  python3 analysis/a14_exact_mutants.py M11          one wrong change: one run of the test file (seconds)
  python3 analysis/a14_exact_mutants.py --all        every one (minutes: run it in CI or on a node)

It copies the test, the replay tool and muse-resume/pipeline into a temporary directory, changes one
line of the copy of enum_q.c (or of q_search.py, for the split bounds) and runs the test file there.
The checkout is not touched.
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

# (name, what goes wrong, text in enum_q.c, replacement[, the file when it is not enum_q.c])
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
     'return out == A14X_REFU || out == A14X_UNDE;', 'return 0;'),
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
     "    if(hk == '-') out_hi = A14X_UNC;", "    if(0) out_hi = A14X_UNC;"),
    ('M22', 'the coefficient box excludes one integer too many',
     'if(bx && E >= bx){', 'if(bx && E >= bx - 1){'),
    ('M23', 'the multiple-root prime count rounds down (review of #956, High 2)',
     '  long np = (need + 60)/61;', '  long np = need/61;'),
    # ---- second part (review of #956, High 3) ----
    ('M24', 'AM-GM excludes the equality case',
     'a14x_bpow(&b, (ld_u128)L, t-1);\n  if(a14x_bfail()) return -1;\n  return lfx_cmp(&a, &b) < 0;',
     'a14x_bpow(&b, (ld_u128)L, t-1);\n  if(a14x_bfail()) return -1;\n  return lfx_cmp(&a, &b) <= 0;'),
    ('M25', 'the start of the E_1 loop is accepted without its check',
     '    if(x == 1) break;\n    if(x < 0 || s >= 64){ g = 1; r = -1; break; }', '    break;'),
    ('M26', 'the E_1 loop stops one value before the ceiling',
     'int below = ((__int128)E1*a14x_cden < (__int128)a14x_cnum*L);',
     'int below = ((__int128)(E1 + 1)*a14x_cden < (__int128)a14x_cnum*L);'),
    ('M27', 'a small positive F0 counts as F0 <= 0',
     "return a14x_done(A14X_F0, 1, E1, (f <= 0) ? 1 : 0, 'f', (long long)f);",
     "return a14x_done(A14X_F0, 1, E1, (f <= 2) ? 1 : 0, 'f', (long long)f);"),
    ('M28', 'the residue factor of the floor is swapped between the modes',
     'int b = (mode == MODE_B1 || mode == MODE_A0) ? 1 : 2;', 'int b = (mode == MODE_B1 || mode == MODE_A0) ? 2 : 1;'),
    ('M29', 'the exact floor is one too large',
     '__int128 qx = ((__int128)L*L) / ((__int128)b*f) + 1;', '__int128 qx = ((__int128)L*L) / ((__int128)b*f) + 2;'),
    ('M30', 'a floor above the exact one is not lowered',
     '  if(bad) *pf = want;\n', '  (void)want;\n'),
    ('M31', 'the Newton-ratio product has its binomials swapped',
     'a14x_bpow(&a, (ld_u128)ibinom_[t][n-1], m);\n  lfx_set(&b, (ld_u128)q); a14x_bpow(&b, (ld_u128)xp, m); a14x_bpow(&b, (ld_u128)ibinom_[t][n], m+1);',
     'a14x_bpow(&a, (ld_u128)ibinom_[t][n], m);\n  lfx_set(&b, (ld_u128)q); a14x_bpow(&b, (ld_u128)xp, m); a14x_bpow(&b, (ld_u128)ibinom_[t][n-1], m+1);'),
    ('M32', 'Newton for 4 - y loses a binomial factor',
     'lfx_mul128(&a, (ld_u128)EW_[n-2]); a14x_bpow(&a, (ld_u128)ibinom_[t][n-1], 2);',
     'lfx_mul128(&a, (ld_u128)EW_[n-2]); a14x_bpow(&a, (ld_u128)ibinom_[t][n-1], 3);'),
    ('M33', 'a small positive variance counts as V <= 0',
     'int r = !ok ? -1 : ((vn <= 0 || qs <= 0) ? 1 : 0);', 'int r = !ok ? -1 : ((vn <= (__int128)2*t*L || qs <= 0) ? 1 : 0);'),
    ('M34', 'the magnitude bound on e_n(2 - y) has a wrong power of L',
     'a14x_bpow(&x, (ld_u128)L, 2*n-2);', 'a14x_bpow(&x, (ld_u128)L, 2*n-1);'),
    ('M35', 'the tail sum ignores the odd part of the remainder',
     '  return lfx_cmp(&b, &X) < 0;\n', '  return 1;\n'),
    ('M36', 'the whole-polynomial bound takes the A0 extra term from the wrong end',
     'else if(ia){ xn = D4; xd = N4; }', 'else if(ia){ xn = D0; xd = N0; }'),
    ('M37', 'the whole-polynomial bound ignores delta in the power of |Q(0)|',
     'for(int i=0;i<1+dl;i++){ tmp = dn;', 'for(int i=0;i<1;i++){ tmp = dn;'),
    ('M38', 'the shared mode drops both cases when one is excluded',
     'r = (r1 == 1 && r2 == 1) ? 1 : ((r1 == 0 || r2 == 0) ? 0 : -1);', 'r = (r1 == 1 || r2 == 1) ? 1 : 0;'),
    ('M39', 'the leaf whole-polynomial rejection is never refused',
     '  return (r == 1) ? 1 : ((r == 0) ? 0 : -1);\n', '  (void)r; return 1;\n'),
    ('M40', 'a lifted bound moves without its check',
     'if(a14x_done(A14X_LIFT, n, E0, r, what, q)) *end = p;', 'a14x_done(A14X_LIFT, n, E0, r, what, q); *end = p;'),
    ('M41', 'the exact end EW_n >= 1 is off by one (odd levels)',
     '__int128 hi = ew_base - 1; if(hi < (__int128)Emax)', '__int128 hi = ew_base - 2; if(hi < (__int128)Emax)'),
    ('M42', 'the exact end EW_n >= 1 is off by one (even levels)',
     '__int128 lo = 1 - ew_base; if(lo > (__int128)Emin)', '__int128 lo = 2 - ew_base; if(lo > (__int128)Emin)'),
    ('M43', 'a lifted tail bound is checked one integer too far out',
     'q0 ? a14x_tail_lt(n, au_base + (__int128)(p - 1), 2, q0) : -1, p - 1, q0);',
     'q0 ? a14x_tail_lt(n, au_base + (__int128)(p - 2), 2, q0) : -1, p - 1, q0);'),
    ('M44', 'fixed-factor mode counts as checked',
     '  if(smode){ r = -2; a14x_mode_unc++; }\n', '  if(smode){ a14x_mode_unc++; }\n'),
    ('M45', 'the first E_1 of the split is one too large',
     '    return max(1, r if r ** t >= n else r + 1)\n', '    return max(1, r + 1)\n', 'q_search.py'),
    ('M46', 'the exact Maclaurin end of the split is one too small',
     '    return -((-x.numerator) // x.denominator) - 1\n', '    return -((-x.numerator) // x.denominator) - 2\n', 'q_search.py'),
    ('M47', 'the exact Newton end of the split drops a factor',
     'out = min(out, hi1 * hi1 * (k - 1) * (t - k + 1) // (lo2 * k * (t - k + 2)))',
     'out = min(out, hi1 * hi1 * (k - 1) * (t - k) // (lo2 * k * (t - k + 2)))', 'q_search.py'),
    ('M48', 'the split keeps a float bound that is below the exact one',
     '        if best < exact:\n', '        if False:\n', 'q_search.py'),
)


def parts(m):
    return m[0], m[1], m[2], m[3], (m[4] if len(m) > 4 else 'enum_q.c')


def check():
    """Every pattern matches its file exactly once."""
    bad = 0
    text = {}
    for m in MUTANTS:
        name, what, old, new, f = parts(m)
        if f not in text:
            with open(os.path.join(ROOT, 'muse-resume', 'pipeline', f), 'rb') as fh:
                text[f] = fh.read().decode().replace('\r\n', '\n')
        c = text[f].count(old)
        if c != 1 or old == new:
            print(f'{name}: the pattern matches {c} times in {f}, not once ({what})')
            bad += 1
    print(f'{len(MUTANTS)} changes, {bad} bad patterns')
    return 2 if bad else 0


def run(names):
    with tempfile.TemporaryDirectory() as dst:
        os.makedirs(os.path.join(dst, 'analysis'))
        for f in ('test_a14_exact.py', 'a14_exact_replay.py'):
            shutil.copy(os.path.join(ROOT, 'analysis', f), os.path.join(dst, 'analysis', f))
        os.makedirs(os.path.join(dst, 'muse-resume', 'pipeline'))
        for f in os.listdir(os.path.join(ROOT, 'muse-resume', 'pipeline')):
            if f.endswith(('.py', '.c', '.h')):
                shutil.copy(os.path.join(ROOT, 'muse-resume', 'pipeline', f), os.path.join(dst, 'muse-resume', 'pipeline', f))
        pdir = os.path.join(dst, 'muse-resume', 'pipeline')
        worst = 0
        for m in MUTANTS:
            name, what, old, new, f = parts(m)
            if name not in names:
                continue
            with open(os.path.join(ROOT, 'muse-resume', 'pipeline', f), 'rb') as fh:
                orig = fh.read().decode().replace('\r\n', '\n')
            if orig.count(old) != 1:
                print(f'{name}: the pattern matches {orig.count(old)} times, not once ({what})', flush=True)
                worst = 2
                continue
            with open(os.path.join(pdir, f), 'w', newline='\n') as fh:
                fh.write(orig.replace(old, new))
            r = subprocess.run([sys.executable, '-m', 'unittest', 'analysis.test_a14_exact'], cwd=dst,
                               capture_output=True, text=True)
            failed = sorted({ln.split()[1] for ln in r.stderr.splitlines() if ln.startswith(('FAIL:', 'ERROR:'))})
            if failed:
                print(f'{name}: KILLED {" ".join(failed)}', flush=True)
            else:
                print(f'{name}: SURVIVED (rc={r.returncode}; {what})', flush=True)
                worst = max(worst, 1)
            with open(os.path.join(pdir, f), 'w', newline='\n') as fh:     # put the file back for the next change
                fh.write(orig)
        return worst


def main(argv):
    if len(argv) < 2 or argv[1] in ('-h', '--help'):
        print(__doc__)
        return 2
    if argv[1] == '--list':
        for m in MUTANTS:
            print(f'{m[0]}: {m[1]}')
        return 0
    if argv[1] == '--check':
        return check()
    known = [m[0] for m in MUTANTS]
    names = known if argv[1] == '--all' else argv[1:]
    for n in names:
        if n not in known:
            print(f'unknown change {n}; see --list', file=sys.stderr)
            return 2
    return run(names)


if __name__ == '__main__':
    sys.exit(main(sys.argv))
