# Optimization review #2 — for Neon to double-check (2026-12-20, @ 96bd662)

> **Archived 2026-12-26.**
> Historical record, not current truth.
> See `docs/INDEX.md` for the current map.

Context: v0.6.2 implemented review-#1 item 2 (lifted EW/AU/ph2/ph4, pre-loop
interval, memoized tp_pen); v0.6.3 implemented part of item 1 (depth-1 Phi3
forced Q(1)=0, B1 only).\
Items below are new or sharpened.\
Each needs
verification before implementation — gains are estimates unless marked measured.\
Separate PRs already open: S3 lease heartbeat; ENUM_Q_CK_SUBSET prototype
(measured ~1% wall on B11d1L3, nodes +0.02%, identical survivors — probably
not worth enabling; A/B at t=16-17 / A0-A1-B0 would settle it).

Local benchmark grounding (gcc -O3 -march=native): B9d1L4 0.86M nodes 4.0s;
B11d1L3 11.6M nodes 71.5s, 449 survivors, tail_prunes 34.1M, ep_prunes 14.9M,
ck_range_cut 196M.\
Tail/endpoint work dominates B1; CK bank does not.

## 1. Levinson in double + log; gate Toeplitz

The idea is to do one repeated calculation with faster, less precise numbers.

vb_levinson is O(n) long double + 3x logl per surviving candidate.\
Certificate
needs alpha^2 > 1+1e-9 and log-sums ~1e-6 relative; double with widened margin
(1+1e-7) should suffice, ill-conditioned case already bails at om < 1e-3.\
Also vb_toep_mode_lb runs whenever tz_ok even if lb_ck << F0; gate on
lb_ck > 0.9*F0 (tune; changes nodes, measure).\
Est 10-30% on survivor-heavy
levels.\
Gate: identical survivor sets; alpha near +-1 must bail, never prune.

## 2. Gate hz_extend / tp_node_prepare / vb_prepare on use

The idea is to skip preparation work that is never used.

hz_extend(n) O(n) __int128 per survivor, but HZ only consumed by tp_build at
n+1 when n+1 <= t-2 and 2(n+1)-1 > t; outside that window pure waste.\
tp_node_prepare O(R*u^2) long-double per node regardless of E-loop width;
width 1-3 loops never repay it — add width threshold. vb_prepare similarly
when E-interval is a singleton.\
Est 5-15%.\
Gate: identical output; check
hz_ok flags don't leak across sibling subtrees.

## 3. False-position root-finding start

The idea is a better first guess, so finding each root takes fewer steps.

Newton loop starts at bracket midpoint despite knowing flo/fhi magnitudes
(hv[i-1]+c, hv[i]+c).\
Secant first step cuts 1-3 of ~4-6 Horner O(n)
iterations/root.\
Keep 1e-12 tolerance and bracket safeguards.\
Gate: identical node/survivor counts.

## 4. Joint Q(0)*Q(4) cap (new math — verify proof first)
Q0_max/Q4_max bounded independently, but roots cannot maximize both.\
e_k of {y_j(4-y_j)} for k <= n/2 are exact polynomials in E_1..E_n, giving
Newton/Maclaurin caps on prod = Q(0)Q(4)/L^2; feed joint cap on Q0^a Q4^b
(a,b in {1,2}) into ext terms (vb_ck_logD, vb_toep_logD, calc_whole_lb).\
Cheap offline test first: joint vs separate caps on saved prefixes.\
Gate: proof + bound never exceeds true product on corpus.

## 5. Python/IO diet

The idea is to spend less time writing files.

- Survivors serialized+fsynced in split-state JSON every subtask: O(S^2).\
  Append-only survivor file; state JSON = queue/counters only.\
  write_progress rewritten every wait iteration: throttle to 1 Hz.
- emit_solution: printf per coefficient + fflush per Q. setvbuf 1MB, drop
  fflush (timeout path discards partial stdout anyway).
- Emit leaf whole-lb/log-disc from C (already computed at leaf); Python
  prefilter then skips (2t-1)^3 Bareiss per Q except margin zone.\
Gates: kill-and-resume survivor identity; Q counts identical; prefilter
decisions identical incl. margin-zone corpus.

## 6. Build flags

The idea is to try other settings when compiling the program.

cluster/build_linux.sh is plain -O3 -march=native.\
Test -fno-math-errno
(sqrt/log errno in hot paths), PGO trained on B10d1L4, clang vs gcc.\
NOT -ffast-math without margin audit: prunes rely on 1e-6/1e-9 margins and
isfinite checks fast-math breaks.\
Gate: parity + node counts unchanged.

## Still open from review #1 (higher ceiling than most of the above)

These earlier ideas could gain more but are not done.

- Multi-site charged CK beyond depth-1 B1: y=2,3 (Phi4/Phi6) sites, other
  cases, in-tree force-or-branch on Q(y0)=0 with linear propagation.
- Frontier suspend/resume in enum_q (timeout waste, atomic tail).
- Astra mass-moment DFS below L=7 (heaviest tasks are L=3-6).
- (Q(0),Q(1),Q(2)) tuple branching + lattice enumeration in CK ellipsoid.
- Joint KL moment test at leaf; factor-orbit mass quantization scan.
