//! One node of the search as a concave program (port of `FModel` of gen/rootgen.py):
//!
//!     maximise s   subject to   f_c(x) - s >= 0  for every constraint c,   A x = b
//!
//! with f_c = const_c + sum log |x_i - x_j| or log |x_i - k|.  A dense log-barrier Newton method.
//!   s* < 0  ->  the multipliers of the centred point are a candidate certificate
//!   s  > 0  ->  a feasible point of the relaxation: the caller splits the pattern
//! Nothing here is trusted: a certificate counts only after the checker has accepted it.
use crate::lp::*;
use crate::pat::*;
use crate::pts::*;

/// counters for profiling (process-wide): Newton iterations, merit evaluations, start programs, ns in them
pub mod prof {
    use std::sync::atomic::{AtomicU64, Ordering::Relaxed};
    pub static NEWTON: AtomicU64 = AtomicU64::new(0);
    pub static MERIT: AtomicU64 = AtomicU64::new(0);
    pub static LP: AtomicU64 = AtomicU64::new(0);
    pub static LP_NS: AtomicU64 = AtomicU64::new(0);
    pub static STAGES: AtomicU64 = AtomicU64::new(0);
    pub static SEEDED: AtomicU64 = AtomicU64::new(0);
    pub static SKIPPED: AtomicU64 = AtomicU64::new(0);
    pub static LP2SAME: AtomicU64 = AtomicU64::new(0);
    pub static KNOWN: AtomicU64 = AtomicU64::new(0);
    /// bits of the largest minimal gap of the last start program that called its cell empty (NaN bits: none yet); diagnosis only
    pub static EMPTY_MARGIN: AtomicU64 = AtomicU64::new(0x7ff8_0000_0000_0000);
    /// exact candidates of cert::exact_candidates, for diagnosis: built with / without the bound equation, systems with no
    /// solution, solutions with a negative multiplier, and the bits of the bound (the left side of the bound equation) of the last one
    pub static EXACT_WITH: AtomicU64 = AtomicU64::new(0);
    pub static EXACT_WITHOUT: AtomicU64 = AtomicU64::new(0);
    pub static EXACT_NOSOL: AtomicU64 = AtomicU64::new(0);
    pub static EXACT_NEG: AtomicU64 = AtomicU64::new(0);
    pub static EXACT_BOUND: AtomicU64 = AtomicU64::new(0x7ff8_0000_0000_0000);
    pub fn add(c: &AtomicU64, v: u64) {
        c.fetch_add(v, Relaxed);
    }
    pub fn get(c: &AtomicU64) -> u64 {
        c.load(Relaxed)
    }
}

fn solvelog() -> Option<&'static std::sync::Mutex<std::fs::File>> {
    static L: std::sync::OnceLock<Option<std::sync::Mutex<std::fs::File>>> = std::sync::OnceLock::new();
    L.get_or_init(|| std::env::var("CERTSEARCH_SOLVELOG").ok().map(|p| std::sync::Mutex::new(std::fs::File::create(p).unwrap()))).as_ref()
}
fn st_name(s: &St) -> &'static str {
    match s {
        St::Excluded => "excl",
        St::Feasible => "feas",
        St::Undecided => "undec",
        St::Empty => "empty",
    }
}

/// CERTSEARCH_LP2: unset = skip the second start program where it must repeat the first; "always" = solve
/// it; "check" = solve it and stop the process if it differs
fn lp2_mode() -> u8 {
    static K: std::sync::OnceLock<u8> = std::sync::OnceLock::new();
    *K.get_or_init(|| match std::env::var("CERTSEARCH_LP2").as_deref() {
        Ok("always") => 1,
        Ok("check") => 2,
        _ => 0,
    })
}

/// experiment switches (default on unless set to 0)
fn knob(name: &str) -> bool {
    static K: std::sync::OnceLock<std::collections::HashMap<String, bool>> = std::sync::OnceLock::new();
    let k = K.get_or_init(|| std::env::vars().filter(|(k, _)| k.starts_with("CERTSEARCH_")).map(|(k, v)| (k, v != "0")).collect());
    *k.get(name).unwrap_or(&true)
}
fn knobd(name: &str, dflt: bool) -> bool {
    match std::env::var(name) {
        Ok(v) => v != "0",
        Err(_) => dflt,
    }
}
fn knobf(name: &str, dflt: f64) -> f64 {
    std::env::var(name).ok().and_then(|v| v.parse().ok()).unwrap_or(dflt)
}
/// an early stop needs the estimated bound below -EARLY
const EARLY: f64 = 1e-4;

pub const MARGIN: f64 = 2e-5;
const NONE: usize = usize::MAX;

#[derive(Clone, Copy, Debug)]
pub enum CT {
    X(usize),
    C(f64),
}

/// level 2: the second moment c2 of the roots of Q is known up to the range of A_2
pub struct Lvl2 {
    pub c2lo: f64,
    #[allow(dead_code)]
    pub c2hi: f64,
    pub f2: f64,
    pub ylo: Vec<f64>,
    pub yhi: Vec<f64>,
}

pub struct FModel {
    /// pattern coordinates; the first tf are roots of Q
    pub n: usize,
    pub tf: usize,
    /// all variables: coordinates, the auxiliary variable (A_1 or c2) if it is free, then s
    pub nu: usize,
    pub var_a: bool,
    pub alo: f64,
    pub ahi: f64,
    pub names: Vec<String>,
    pub konst: Vec<f64>,
    ri: Vec<usize>,
    rj: Vec<usize>,
    rk: Vec<f64>,
    /// declared sign of each factor (from the pattern)
    pub rsg: Vec<i8>,
    cstart: Vec<usize>,
    pub a: Vec<Vec<f64>>,
    pub b: Vec<f64>,
    pub chains: Vec<(CT, CT)>,
    pub lvl2: Option<Lvl2>,
    /// enclosing box of every variable except s, from the cell's own inequalities and the equalities
    bx: std::sync::OnceLock<Vec<(f64, f64)>>,
    /// the factors in the order of the Newton loop (built at the first solve; the model must not change after)
    kern: std::sync::OnceLock<Kern>,
}

pub struct Sol {
    pub u: Vec<f64>,
    pub s: f64,
    pub lam: Vec<f64>,
    pub nu: Vec<f64>,
    pub mu: f64,
    pub lex: Vec<f64>,
    /// the solve stopped early, because the estimated bound of these multipliers was already negative
    pub early: bool,
}

#[derive(Clone, Copy, Debug, PartialEq)]
pub enum St {
    Excluded,
    Feasible,
    Undecided,
    Empty,
}

pub struct Out {
    pub st: St,
    pub sol: Option<Sol>,
    /// multipliers of the cell's own inequalities and of the equalities, when the cell is empty
    pub farkas: Option<(Vec<f64>, Vec<f64>)>,
}

/// sum of log |d| over a slice, with few calls of ln
#[inline]
fn sum_ln(d: &[f64]) -> f64 {
    let mut s = 0.0;
    for ch in d.chunks(8) {
        let mut p = 1.0f64;
        for x in ch {
            p *= x.abs();
        }
        if p > 1e-280 && p < 1e280 {
            s += p.ln();
        } else {
            for x in ch {
                s += x.abs().ln();
            }
        }
    }
    s
}

impl FModel {
    pub fn empty_model(n: usize, tf: usize, var_a: bool) -> FModel {
        FModel {
            n,
            tf,
            nu: n + if var_a { 1 } else { 0 } + 1,
            var_a,
            alo: 0.0,
            ahi: 0.0,
            names: vec![],
            konst: vec![],
            ri: vec![],
            rj: vec![],
            rk: vec![],
            rsg: vec![],
            cstart: vec![0],
            a: vec![],
            b: vec![],
            chains: vec![],
            lvl2: None,
            bx: std::sync::OnceLock::new(),
            kern: std::sync::OnceLock::new(),
        }
    }
    pub fn add_constraint(&mut self, name: &str, konst: f64, atoms: &[Atom]) {
        self.names.push(name.to_string());
        self.konst.push(konst);
        for at in atoms {
            self.ri.push(at.i);
            self.rj.push(at.j.unwrap_or(NONE));
            self.rk.push(at.c);
            self.rsg.push(at.sg);
        }
        self.cstart.push(self.ri.len());
    }
    pub fn p(&self) -> usize {
        self.names.len()
    }
    pub fn has(&self, name: &str) -> bool {
        self.names.iter().any(|x| x == name)
    }

    /// Root mode.  lvl2 = (blo, bhi): level 2 for the single A_1 = alo = ahi and A_2 in [blo, bhi]; two more
    /// constraints (not logarithms), c2 - F2 - sum y^2 >= 0 and sum chord_i(y_i) + F2 - c2 >= 0, where
    /// c2 is the auxiliary variable when blo < bhi.
    pub fn root(pat: &Pat, rl: &Rules, alo: i64, ahi: i64, lvl2: Option<(i64, i64)>) -> FModel {
        let n = pat.n;
        let cell = &pat.cell;
        let var_a = match lvl2 {
            Some((blo, bhi)) => bhi > blo,
            None => ahi > alo,
        };
        let mut fm = FModel::empty_model(n, pat.tf, var_a);
        fm.alo = alo as f64;
        fm.ahi = ahi as f64;
        if let Some((blo, bhi)) = lvl2 {
            assert!(alo == ahi);
            let c2lo = c2_of(cell.t, cell.l, alo, bhi).to_f64();
            let c2hi = c2_of(cell.t, cell.l, alo, blo).to_f64();
            fm.alo = c2lo;
            fm.ahi = c2hi;
            let mut f2: f64 = cell.j.iter().map(|&j| (j as f64) * (j as f64)).sum();
            for (g, st) in &pat.key.gst {
                if st == "q" {
                    if let Some(gi) = gidx(g) {
                        let c = &tab().g[gi].c;
                        f2 += (c[1] * c[1] - 2 * c[2]) as f64;
                    }
                }
            }
            fm.lvl2 = Some(Lvl2 {
                c2lo,
                c2hi,
                f2,
                ylo: (0..pat.tf).map(|i| pat.ybox(i).0.val()).collect(),
                yhi: (0..pat.tf).map(|i| pat.ybox(i).1.val()).collect(),
            });
        }
        let mut cand: Vec<String> = vec!["n".into()];
        cand.extend((0..5).map(|j| format!("X{}", j)));
        cand.extend((0..5).filter(|&j| rl.wmin[j].is_some()).map(|j| format!("W{}", j)));
        cand.extend(rl.xg.iter().map(|g| format!("XG{}", g)));
        cand.extend(rl.wg.iter().map(|g| format!("WG{}", g)));
        for nm in &cand {
            if let Ok((lf, atoms)) = pat.constraint(nm, rl) {
                fm.add_constraint(nm, lf, &atoms);
            }
        }
        let nu = fm.nu;
        let mut a = vec![vec![0.0; nu]; 2];
        for i in 0..pat.tf {
            a[0][i] = 1.0;
        }
        for i in pat.tf..n {
            a[1][i] = 1.0;
        }
        let mut b1 = pat.b1.to_f64();
        if var_a && lvl2.is_none() {
            a[0][n] = 1.0 / cell.l as f64;
        } else {
            b1 -= alo as f64 / cell.l as f64;
        }
        fm.a = a;
        fm.b = vec![b1, pat.cvf.to_f64()];
        let ct = |t: &Term| match *t {
            Term::X(i) => CT::X(i),
            Term::Pt(p) => CT::C(p.val()),
        };
        fm.chains = pat.chains().iter().map(|(lo, hi)| (ct(lo), ct(hi))).collect();
        fm
    }

    /// Largest minimal gap of the cell's own inequalities, by a linear program.
    /// (Some(point), _) a strictly interior point; (None, Some(multipliers)) the cell is empty and these
    /// multipliers may prove it; (None, None) no point and no multipliers.
    pub fn start(&self) -> (Option<Vec<f64>>, Option<(Vec<f64>, Vec<f64>)>) {
        let t0 = std::time::Instant::now();
        let r = self.start_inner();
        prof::add(&prof::LP, 1);
        prof::add(&prof::LP_NS, t0.elapsed().as_nanos() as u64);
        r
    }
    fn start_inner(&self) -> (Option<Vec<f64>>, Option<(Vec<f64>, Vec<f64>)>) {
        let (n, nu) = (self.n, self.nu);
        let neq = self.a.len();
        let build = |fixed_a: Option<f64>| -> (usize, Vec<Vec<(usize, f64)>>, Vec<f64>) {
            // variables: the coordinates, the auxiliary variable unless it is fixed, s
            let with_a = self.var_a && fixed_a.is_none();
            let nz = n + if with_a { 1 } else { 0 } + 1;
            let si = nz - 1;
            let mut g: Vec<Vec<(usize, f64)>> = Vec::new();
            let mut h: Vec<f64> = Vec::new();
            for (lo, hi) in &self.chains {
                let mut row = Vec::with_capacity(3);
                let mut rhs = 0.0;
                match *lo {
                    CT::X(i) => row.push((i, 1.0)),
                    CT::C(c) => rhs -= c,
                }
                match *hi {
                    CT::X(i) => row.push((i, -1.0)),
                    CT::C(c) => rhs += c,
                }
                row.push((si, 1.0));
                g.push(row);
                h.push(rhs);
            }
            for e in 0..neq {
                let mut rhs = self.b[e];
                let mut row: Vec<(usize, f64)> = (0..n).filter(|&i| self.a[e][i] != 0.0).map(|i| (i, self.a[e][i])).collect();
                if self.var_a {
                    match fixed_a {
                        Some(av) => rhs -= self.a[e][n] * av,
                        None => {
                            if self.a[e][n] != 0.0 {
                                row.push((n, self.a[e][n]));
                            }
                        }
                    }
                }
                g.push(row.clone());
                h.push(rhs);
                g.push(row.iter().map(|&(i, v)| (i, -v)).collect());
                h.push(-rhs);
            }
            g.push(vec![(si, 1.0)]);
            h.push(1.0);
            if with_a {
                g.push(vec![(n, 1.0)]);
                h.push(self.ahi);
                g.push(vec![(n, -1.0)]);
                h.push(-self.alo);
            }
            (nz, g, h)
        };
        let nch = self.chains.len();
        let (nz, g, h) = build(None);
        let mut c = vec![0.0; nz];
        c[nz - 1] = 1.0;
        let (z, lam) = match lp_max(nz, &g, &h, &c) {
            LpOut::Infeasible => return (None, None),
            LpOut::Opt { z, lam, .. } => (z, lam),
        };
        if !(z[nz - 1] > 1e-9) {
            prof::EMPTY_MARGIN.store(z[nz - 1].to_bits(), std::sync::atomic::Ordering::Relaxed);
            let kap: Vec<f64> = lam[..nch].iter().map(|&x| x.max(0.0)).collect();
            // sign: G = sum kap * slack + nu * (equality) is stationary with nu = -(dual of the equality)
            let nu: Vec<f64> = (0..neq).map(|e| -(lam[nch + 2 * e] - lam[nch + 2 * e + 1])).collect();
            return (None, Some((kap, nu)));
        }
        let mut u = vec![0.0; nu];
        u[..nz - 1].copy_from_slice(&z[..nz - 1]);
        if self.var_a {
            let w = self.ahi - self.alo;
            u[n] = u[n].max(self.alo + 0.05 * w).min(self.ahi - 0.05 * w);
            // When the auxiliary variable is in no equality (level 2) it meets nothing else in the program:
            // its row holds only its own two bounds, no pivot on another row touches it, and the pivots on the
            // other rows are those of the program without it.  The second program then returns the coordinates
            // of the first, so it is not solved.  CERTSEARCH_LP2=check solves it and compares bit for bit.
            let free_a = self.a.iter().all(|row| row[n] == 0.0);
            let mode = lp2_mode();
            if free_a && mode == 0 {
                return (Some(u), None);
            }
            let (nz2, g2, h2) = build(Some(u[n]));
            let mut c2 = vec![0.0; nz2];
            c2[nz2 - 1] = 1.0;
            match lp_max(nz2, &g2, &h2, &c2) {
                LpOut::Opt { z, .. } if z[nz2 - 1] > 1e-9 => {
                    if free_a && mode == 2 {
                        assert!(z[..n].iter().zip(&u[..n]).all(|(a, b)| a.to_bits() == b.to_bits() || (*a == 0.0 && *b == 0.0)), "LP2 differs from LP1: {:?} {:?}", &z[..n], &u[..n]);
                        prof::add(&prof::LP2SAME, 1);
                    }
                    u[..n].copy_from_slice(&z[..n])
                }
                _ => {
                    assert!(!(free_a && mode == 2), "LP2 fails where LP1 succeeded");
                    return (None, None);
                }
            }
        }
        (Some(u), None)
    }

    fn fvals(&self, u: &[f64], d: &mut [f64], f: &mut [f64]) {
        for r in 0..self.ri.len() {
            let j = self.rj[r];
            d[r] = u[self.ri[r]] - if j == NONE { 0.0 } else { u[j] } - self.rk[r];
        }
        for c in 0..self.p() {
            f[c] = self.konst[c] + sum_ln(&d[self.cstart[c]..self.cstart[c + 1]]);
        }
    }

    /// The value of every constraint at a point, and whether every factor has the sign the pattern declares.
    #[allow(dead_code)]
    pub fn values(&self, x: &[f64]) -> (Vec<f64>, bool) {
        let mut d = vec![0.0; self.ri.len()];
        let mut f = vec![0.0; self.p()];
        let mut u = x.to_vec();
        u.resize(self.nu, 0.0);
        self.fvals(&u, &mut d, &mut f);
        let ok = d.iter().zip(&self.rsg).all(|(&dv, &sg)| dv * sg as f64 > 0.0);
        (f, ok)
    }

    /// A usable start point: every factor strictly of its declared sign, the auxiliary variable strictly inside
    /// its interval, and the equalities met to rounding.  Any such point starts the barrier as well as the start
    /// program does (the barrier only needs strict interiority); soundness never depends on the start.
    pub fn seed_ok(&self, u: &[f64]) -> bool {
        if u.len() != self.nu || !u.iter().all(|x| x.is_finite()) {
            return false;
        }
        for r in 0..self.ri.len() {
            let j = self.rj[r];
            let dv = u[self.ri[r]] - if j == NONE { 0.0 } else { u[j] } - self.rk[r];
            if !(dv * self.rsg[r] as f64 > 0.0) {
                return false;
            }
        }
        if self.var_a && !(self.alo < u[self.n] && u[self.n] < self.ahi) {
            return false;
        }
        for e in 0..self.a.len() {
            let mut au = 0.0;
            let mut sc = self.b[e].abs();
            for a in 0..self.nu - 1 {
                au += self.a[e][a] * u[a];
                sc += (self.a[e][a] * u[a]).abs();
            }
            if (au - self.b[e]).abs() > 1e-11 * sc.max(1.0) {
                return false;
            }
        }
        true
    }

    /// The smallest constraint value at a point (level-2 extras included): positive means the point is feasible.
    pub fn min_value(&self, u: &[f64]) -> f64 {
        let mut d = vec![0.0; self.ri.len()];
        let mut f = vec![0.0; self.p()];
        self.fvals(u, &mut d, &mut f);
        let mut m = f.iter().cloned().fold(f64::INFINITY, f64::min);
        for (ev, _, _) in self.extras(u) {
            m = m.min(ev);
        }
        m
    }

    /// As `solve`, from a seed point (see `seed_ok`) instead of the start program.
    pub fn solve_seeded(&self, seed: Option<&[f64]>, mu0: f64, shrink: f64, mu_min: f64) -> Out {
        match seed {
            Some(u) if self.seed_ok(u) => {
                prof::add(&prof::SEEDED, 1);
                self.solve_core(Some(u), true, mu0, shrink, mu_min, false, true)
            }
            _ => self.solve(mu0, shrink, mu_min, false),
        }
    }

    /// The solve of one node of the search.  `seed`: a start point (see `seed_ok`), else the start program runs.
    /// `seed_mu`: the seed is the last point of this same pattern, from a solve that ended at this mu.
    /// `known`: the split of the pattern is already chosen, so the caller needs only "excluded or not"; the
    /// solve then reports Feasible at the first iterate where every constraint is positive.  Such a point
    /// shows that the node has no certificate, so this can not lose an exclusion.
    pub fn solve_node(&self, seed: Option<&[f64]>, seed_mu: Option<f64>, known: bool, mu0: f64, shrink: f64, mu_min: f64) -> Out {
        if !knobs().kern {
            return self.solve_seeded(seed, mu0, shrink, mu_min);
        }
        match seed {
            Some(u) if self.seed_ok(u) => {
                prof::add(&prof::SEEDED, 1);
                self.solve_core2(Some(u), true, mu0, shrink, mu_min, false, true, known, seed_mu)
            }
            _ => self.solve_core2(None, false, mu0, shrink, mu_min, false, true, known, None),
        }
    }

    /// A point of an earlier solve (of this pattern or of an ancestor) as a point of this model.  At level 1
    /// only a point of the same shape is taken, unchanged.  At level 2 the coordinates are taken and the
    /// auxiliary variable c2, which meets only its interval and the two moment constraints, is put between
    /// them where that is possible (kept if it already is).
    pub fn adapt_seed(&self, old: &[f64]) -> Option<Vec<f64>> {
        let l2 = match &self.lvl2 {
            Some(x) => x,
            None => return if old.len() == self.nu { Some(old.to_vec()) } else { None },
        };
        let n = self.n;
        if old.len() != n + 1 && old.len() != n + 2 {
            return None;
        }
        let mut u = vec![0.0; self.nu];
        u[..n].copy_from_slice(&old[..n]);
        if self.var_a {
            let (mut yy, mut ch) = (0.0, 0.0);
            for i in 0..self.tf {
                yy += u[i] * u[i];
                ch += (l2.ylo[i] + l2.yhi[i]) * u[i] - l2.ylo[i] * l2.yhi[i];
            }
            let (lo, hi) = (self.alo.max(l2.f2 + yy), self.ahi.min(ch + l2.f2));
            let w = self.ahi - self.alo;
            u[n] = if old.len() == n + 2 && lo < old[n] && old[n] < hi {
                old[n]
            } else if lo < hi {
                0.5 * (lo + hi)
            } else {
                (l2.f2 + 0.5 * (yy + ch)).max(self.alo + 0.05 * w).min(self.ahi - 0.05 * w)
            };
        }
        Some(u)
    }

    /// level 2: (value, gradient, diagonal of the Hessian) of  c2 - F2 - sum y^2  and  sum chord - c2 + F2
    fn extras(&self, u: &[f64]) -> Vec<(f64, Vec<f64>, Option<Vec<f64>>)> {
        let l2 = match &self.lvl2 {
            Some(x) => x,
            None => return vec![],
        };
        let (tf, n, nu) = (self.tf, self.n, self.nu);
        let c2 = if self.var_a { u[n] } else { l2.c2lo };
        let (mut g1, mut h1, mut g2) = (vec![0.0; nu], vec![0.0; nu], vec![0.0; nu]);
        let (mut yy, mut ch) = (0.0, 0.0);
        for i in 0..tf {
            g1[i] = -2.0 * u[i];
            h1[i] = -2.0;
            g2[i] = l2.ylo[i] + l2.yhi[i];
            yy += u[i] * u[i];
            ch += (l2.ylo[i] + l2.yhi[i]) * u[i] - l2.ylo[i] * l2.yhi[i];
        }
        if self.var_a {
            g1[n] = 1.0;
            g2[n] = -1.0;
        }
        vec![(c2 - l2.f2 - yy, g1, Some(h1)), (ch + l2.f2 - c2, g2, None)]
    }

    fn merit(&self, uu: &[f64], mu: f64, sgn: &[f64], d: &mut [f64], f: &mut [f64]) -> Option<f64> {
        prof::add(&prof::MERIT, 1);
        let s = uu[self.nu - 1];
        self.fvals(uu, d, f);
        for r in 0..d.len() {
            if d[r] * sgn[r] <= 0.0 {
                return None;
            }
        }
        let mut val = s;
        // sum of log h, with few calls of ln
        let mut prod = 1.0f64;
        let mut acc = 0.0;
        for c in 0..self.p() {
            let h = f[c] - s;
            if h <= 0.0 {
                return None;
            }
            prod *= h;
            if !(prod > 1e-200 && prod < 1e200) {
                acc += prod.ln();
                prod = 1.0;
            }
        }
        acc += prod.ln();
        val += mu * acc;
        for (ev, _, _) in self.extras(uu) {
            if ev - s <= 0.0 {
                return None;
            }
            val += mu * (ev - s).ln();
        }
        if self.var_a {
            let a = uu[self.n];
            if !(self.alo < a && a < self.ahi) {
                return None;
            }
            val += mu * ((a - self.alo).ln() + (self.ahi - a).ln());
        }
        Some(val)
    }

    /// Enclosing box of every variable except s: interval propagation over the cell's own inequalities
    /// (lo < hi), then over the equalities (rows with non-negative coefficients).  Used only to estimate the
    /// bound of a certificate before the judge sees it; a box that is too wide only delays the estimate.
    pub fn boxes(&self) -> &Vec<(f64, f64)> {
        self.bx.get_or_init(|| {
            let nb = self.nu - 1;
            let mut b = vec![(f64::NEG_INFINITY, f64::INFINITY); nb];
            if self.var_a {
                b[self.n] = (self.alo, self.ahi);
            }
            for _pass in 0..3 {
                for _ in 0..=self.n {
                    let mut ch = false;
                    for (lo, hi) in &self.chains {
                        match (*lo, *hi) {
                            (CT::C(c), CT::X(i)) if c > b[i].0 => {
                                b[i].0 = c;
                                ch = true;
                            }
                            (CT::X(i), CT::C(c)) if c < b[i].1 => {
                                b[i].1 = c;
                                ch = true;
                            }
                            // as the judge: the boxes of the roots of Q come from cut points only; the roots
                            // of W~ also get the ends of their neighbours' boxes
                            (CT::X(i), CT::X(j)) => {
                                if j >= self.tf && b[i].0 > b[j].0 {
                                    b[j].0 = b[i].0;
                                    ch = true;
                                }
                                if i >= self.tf && b[j].1 < b[i].1 {
                                    b[i].1 = b[j].1;
                                    ch = true;
                                }
                            }
                            _ => {}
                        }
                    }
                    if !ch {
                        break;
                    }
                }
                for (e, row) in self.a.iter().enumerate() {
                    if row[..nb].iter().any(|&c| c < 0.0) {
                        continue;
                    }
                    let idx: Vec<usize> = (0..nb).filter(|&i| row[i] > 0.0).collect();
                    let slo: f64 = idx.iter().map(|&i| row[i] * b[i].0).sum();
                    let shi: f64 = idx.iter().map(|&i| row[i] * b[i].1).sum();
                    for &k in &idx {
                        if k < self.tf || k >= self.n {
                            continue;
                        }
                        let ok = row[k];
                        if slo.is_finite() {
                            let hk = (self.b[e] - (slo - ok * b[k].0)) / ok;
                            if hk < b[k].1 {
                                b[k].1 = hk;
                            }
                        }
                        if shi.is_finite() {
                            let lk = (self.b[e] - (shi - ok * b[k].1)) / ok;
                            if lk > b[k].0 {
                                b[k].0 = lk;
                            }
                        }
                    }
                }
            }
            b
        })
    }

    /// status in Excluded, Feasible, Undecided, Empty; the same schedule as the Python search
    pub fn solve(&self, mu0: f64, shrink: f64, mu_min: f64, want_opt: bool) -> Out {
        self.solve_opts(None, mu0, shrink, mu_min, want_opt, !want_opt)
    }

    /// As `solve`; with `warm` the iteration starts at that point (a point of an earlier solve of this model)
    /// instead of the start program.  Deviation from the Python, which re-centres from the start program.
    pub fn solve_from(&self, warm: Option<&[f64]>, mu0: f64, shrink: f64, mu_min: f64, want_opt: bool) -> Out {
        self.solve_opts(warm, mu0, shrink, mu_min, want_opt, false)
    }

    /// `early`: stop as soon as the estimated bound of the current multipliers is below -EARLY (status
    /// Excluded, `Sol::early` set) and report Feasible as soon as every constraint is positive at the
    /// current point (deviations from the Python, which waits for its centring).
    pub fn solve_opts(&self, warm: Option<&[f64]>, mu0: f64, shrink: f64, mu_min: f64, want_opt: bool, early: bool) -> Out {
        self.solve_core(warm, false, mu0, shrink, mu_min, want_opt, early)
    }

    /// `seed`: `warm` is only a start point; the solve is otherwise a fresh one
    fn solve_core(&self, warm: Option<&[f64]>, seed: bool, mu0: f64, shrink: f64, mu_min: f64, want_opt: bool, early: bool) -> Out {
        if knobs().kern {
            return self.solve_core2(warm, seed, mu0, shrink, mu_min, want_opt, early, false, None);
        }
        let fresh = warm.is_none() || seed;
        let mut u = match warm {
            Some(w) => w.to_vec(),
            None => match self.start() {
                (Some(u), _) => u,
                (None, fark) => return Out { st: St::Empty, sol: None, farkas: fark },
            },
        };
        let (n, nu, p) = (self.n, self.nu, self.p());
        let nr = self.ri.len();
        let neq = self.a.len();
        let si = nu - 1;
        let mut d = vec![0.0; nr];
        let mut f = vec![0.0; p];
        self.fvals(&u, &mut d, &mut f);
        let mut smin = f.iter().cloned().fold(f64::INFINITY, f64::min);
        for (ev, _, _) in self.extras(&u) {
            smin = smin.min(ev);
        }
        if fresh || !(u[si] < smin) {
            u[si] = smin - 1.0;
        }
        let sgn: Vec<f64> = d.iter().map(|&x| if x > 0.0 { 1.0 } else if x < 0.0 { -1.0 } else { 0.0 }).collect();
        let nex = if self.lvl2.is_some() { 2 } else { 0 };
        let extra = if self.var_a { 2 } else { 0 };
        let nk = nu + neq;
        let mut w = vec![0.0; nr];
        let mut h = vec![0.0; p];
        let mut lam = vec![0.0; p];
        let mut gm = vec![0.0; p * nu];
        let mut grad = vec![0.0; nu];
        let mut hm = vec![0.0; nu * nu];
        let mut kkt = vec![0.0; nk * nk];
        let use_chol = knob("CERTSEARCH_CHOL");
        let feas_on = knobd("CERTSEARCH_FEAS", false);
        let early_on = knob("CERTSEARCH_EARLY");
        let mut lmat = vec![0.0; nu * nu];
        let mut dinv = vec![0.0; nu];
        let mut wmat = vec![0.0; neq * nu];
        let mut smat = vec![0.0; neq * neq];
        let mut sr = vec![0.0; neq];
        let mut mark = vec![false; nu];
        let mut nzl: Vec<usize> = Vec::with_capacity(nu);
        let mut rhs = vec![0.0; nk];
        let mut trial = vec![0.0; nu];
        let (mut d2, mut f2) = (vec![0.0; nr], vec![0.0; p]);
        let mut mu = mu0;
        // Deviation from the Python: a damped Newton step gains about mu in the objective, and a node starts
        // far below its optimum when its constraints are far below 0.  Start with mu scaled to that distance
        // (only for a fresh solve), so that the first stage reaches its centre in a few steps.
        let mscale = knobf("CERTSEARCH_MUSCALE", 1.0);
        let feast = knobf("CERTSEARCH_FEAST", 1e-7);
        if fresh && early && mscale > 0.0 {
            mu = mu.max(-smin * mscale / (p + extra + nex) as f64);
        }
        let trace = std::env::var_os("CERTSEARCH_TRACE").is_some();
        let (it0, sg0) = (prof::get(&prof::NEWTON), prof::get(&prof::STAGES));
        let outst;
        let mut stopped_early = false;
        let mut gx = vec![0.0; nu];
        // Deviation from the Python: a stage that uses all its iterations with every step accepted is not
        // stuck, it is far from its centre (the gain of one step is proportional to mu), and shrinking mu makes
        // that worse.  Such a stage is repeated with mu four times larger, at most BOOSTS times in one solve.
        const BOOSTS: usize = 8;
        let mut boosts = 0;
'outer: loop {
            let mut conv = false;
            let mut capped = false;
            prof::add(&prof::STAGES, 1);
            for _it in 0..60 {
                prof::add(&prof::NEWTON, 1);
                self.fvals(&u, &mut d, &mut f);
                let ex = self.extras(&u);
                if early && feas_on {
                    let mut fmin = f.iter().cloned().fold(f64::INFINITY, f64::min);
                    for (ev, _, _) in &ex {
                        fmin = fmin.min(*ev);
                    }
                    if fmin > feast {
                        u[si] = fmin;
                        if let Some(lg) = solvelog() {
                            use std::io::Write;
                            let _ = writeln!(lg.lock().unwrap(), "feas {} {} {:.6e} {:.3e} {} {}", prof::get(&prof::NEWTON) - it0, prof::get(&prof::STAGES) - sg0, fmin, mu, p, n);
                        }
                        return Out { st: St::Feasible, sol: Some(Sol { u, s: fmin, lam: vec![], nu: vec![], mu, lex: vec![], early: true }), farkas: None };
                    }
                }
                let s = u[si];
                for r in 0..nr {
                    w[r] = 1.0 / d[r];
                }
                gm.iter_mut().for_each(|x| *x = 0.0);
                hm.iter_mut().for_each(|x| *x = 0.0);
                grad.iter_mut().for_each(|x| *x = 0.0);
                grad[si] = 1.0;
                for c in 0..p {
                    h[c] = f[c] - s;
                    lam[c] = mu / h[c];
                    let g = &mut gm[c * nu..(c + 1) * nu];
                    let lc = lam[c];
                    for r in self.cstart[c]..self.cstart[c + 1] {
                        let (i, j, wr) = (self.ri[r], self.rj[r], w[r]);
                        g[i] += wr;
                        let q = lc * wr * wr;
                        hm[i * nu + i] -= q;
                        if j != NONE {
                            g[j] -= wr;
                            hm[j * nu + j] -= q;
                            hm[i * nu + j] += q;
                            hm[j * nu + i] += q;
                        }
                    }
                    g[si] = -1.0;
                    let lh = lc / h[c];
                    // the gradient of constraint c is sparse: its nonzeros are the coordinates of its factors and s
                    nzl.clear();
                    for r in self.cstart[c]..self.cstart[c + 1] {
                        let (i, j) = (self.ri[r], self.rj[r]);
                        if !mark[i] {
                            mark[i] = true;
                            nzl.push(i);
                        }
                        if j != NONE && !mark[j] {
                            mark[j] = true;
                            nzl.push(j);
                        }
                    }
                    nzl.push(si);
                    for &a in &nzl {
                        let ga = g[a];
                        grad[a] += lc * ga;
                        let q = lh * ga;
                        let row = &mut hm[a * nu..(a + 1) * nu];
                        for (x, gb) in row.iter_mut().zip(g.iter()) {
                            *x -= q * gb;
                        }
                    }
                    for &a in &nzl {
                        mark[a] = false;
                    }
                }
                if early && s < -EARLY && early_on {
                    // estimated bound of the multipliers at this point (what the judge would compute)
                    let mut tot: f64 = lam.iter().sum();
                    for (ev, _, _) in &ex {
                        tot += mu / (ev - s);
                    }
                    let mut lval = 0.0;
                    gx.iter_mut().for_each(|x| *x = 0.0);
                    for c in 0..p {
                        let lc = lam[c] / tot;
                        lval += lc * f[c];
                        let g = &gm[c * nu..(c + 1) * nu];
                        for i in 0..si {
                            gx[i] += lc * g[i];
                        }
                    }
                    for (ev, eg, _) in &ex {
                        let le = mu / (ev - s) / tot;
                        lval += le * ev;
                        for i in 0..si {
                            gx[i] += le * eg[i];
                        }
                    }
                    for e in 0..neq {
                        let idx = (0..n).filter(|&i| self.a[e][i] != 0.0);
                        let (mut sm, mut cnt) = (0.0, 0usize);
                        for i in idx {
                            sm += gx[i];
                            cnt += 1;
                        }
                        let nue = if cnt == 0 { 0.0 } else { -sm / cnt as f64 };
                        let mut au = -self.b[e];
                        for i in 0..si {
                            au += self.a[e][i] * u[i];
                            gx[i] += nue * self.a[e][i];
                        }
                        lval += nue * au;
                    }
                    let bx = self.boxes();
                    let mut est = lval;
                    for i in 0..si {
                        let gi = gx[i];
                        if gi > 0.0 {
                            est += gi * (bx[i].1 - u[i]);
                        } else if gi < 0.0 {
                            est += gi * (bx[i].0 - u[i]);
                        }
                    }
                    if est < -EARLY {
                        stopped_early = true;
                        outst = St::Excluded;
                        break 'outer;
                    }
                }
                for (ev, eg, eh) in ex {
                    let mut eg = eg;
                    let he = ev - s;
                    eg[si] -= 1.0;
                    for a in 0..nu {
                        grad[a] += (mu / he) * eg[a];
                        let q = (mu / (he * he)) * eg[a];
                        if q != 0.0 {
                            for b in 0..nu {
                                hm[a * nu + b] -= q * eg[b];
                            }
                        }
                    }
                    if let Some(eh) = eh {
                        for a in 0..nu {
                            hm[a * nu + a] += (mu / he) * eh[a];
                        }
                    }
                }
                if self.var_a {
                    let a = u[n];
                    grad[n] += mu * (1.0 / (a - self.alo) - 1.0 / (self.ahi - a));
                    hm[n * nu + n] -= mu * (1.0 / ((a - self.alo) * (a - self.alo)) + 1.0 / ((self.ahi - a) * (self.ahi - a)));
                }
                for a in 0..nu {
                    hm[a * nu + a] -= 1e-13;
                }
                let fill = |kkt: &mut [f64], rhs: &mut [f64], reg: f64| {
                    kkt.iter_mut().for_each(|x| *x = 0.0);
                    for a in 0..nu {
                        for b in 0..nu {
                            kkt[a * nk + b] = hm[a * nu + b];
                        }
                        kkt[a * nk + a] -= reg;
                        rhs[a] = -grad[a];
                    }
                    for e in 0..neq {
                        let mut au = 0.0;
                        for a in 0..nu {
                            kkt[(nu + e) * nk + a] = self.a[e][a];
                            kkt[a * nk + nu + e] = self.a[e][a];
                            au += self.a[e][a] * u[a];
                        }
                        kkt[(nu + e) * nk + nu + e] = reg;
                        rhs[nu + e] = self.b[e] - au;
                    }
                };
                let chol_ok = use_chol && {
                    // M = -H is positive definite away from degenerate points: Cholesky of M, and the equalities
                    // through their Schur complement  A M^-1 A^T  (neq is at most 2 or so)
                    for a in 0..nu {
                        for b in 0..=a {
                            lmat[a * nu + b] = -hm[a * nu + b];
                        }
                    }
                    let mut ok = chol(&mut lmat, nu, &mut dinv);
                    if ok {
                        rhs[..nu].copy_from_slice(&grad);
                        chol_solve(&lmat, &dinv, nu, &mut rhs[..nu]); // z = M^-1 grad
                        for e in 0..neq {
                            let wc = &mut wmat[e * nu..(e + 1) * nu];
                            wc.copy_from_slice(&self.a[e][..nu]);
                            chol_solve(&lmat, &dinv, nu, wc); // W = M^-1 A^T
                        }
                        if neq > 0 {
                            // S y = (b - A u) - A z
                            for e in 0..neq {
                                let ae = &self.a[e];
                                let mut au = 0.0;
                                let mut az = 0.0;
                                for a in 0..nu {
                                    au += ae[a] * u[a];
                                    az += ae[a] * rhs[a];
                                }
                                sr[e] = self.b[e] - au - az;
                                for e2 in 0..neq {
                                    let w2 = &wmat[e2 * nu..(e2 + 1) * nu];
                                    let mut sv = 0.0;
                                    for a in 0..nu {
                                        sv += ae[a] * w2[a];
                                    }
                                    smat[e * neq + e2] = sv;
                                }
                            }
                            if solve_lin(&mut smat, neq, &mut sr) {
                                for e in 0..neq {
                                    let y = sr[e];
                                    for a in 0..nu {
                                        rhs[a] += y * wmat[e * nu + a];
                                    }
                                }
                            } else {
                                ok = false;
                            }
                        }
                        if ok && !rhs[..nu].iter().all(|x| x.is_finite()) {
                            ok = false;
                        }
                    }
                    ok
                };
                if chol_ok {
                    // du in rhs[..nu]
                } else {
                fill(&mut kkt, &mut rhs, 0.0);
                if !solve_lin(&mut kkt, nk, &mut rhs) {
                    // singular (for example an equality with no variable): a small regularisation
                    fill(&mut kkt, &mut rhs, 1e-10);
                    if !solve_lin(&mut kkt, nk, &mut rhs) {
                        rhs.iter_mut().for_each(|x| *x = f64::NAN);
                    }
                }
                }
                let du = &rhs[..nu];
                let dec: f64 = grad.iter().zip(du).map(|(a, b)| a * b).sum();
                if trace {
                    let dmin = d.iter().map(|x| x.abs()).fold(f64::INFINITY, f64::min);
                    eprintln!("mu {:.3e} it {} s {:.9e} dec {:.6e} min|d| {:.3e} min h {:.3e}", mu, _it, s, dec, dmin, h.iter().cloned().fold(f64::INFINITY, f64::min));
                }
                if dec < 1e-11 * (mu * 1e3).max(1.0) {
                    conv = true;
                    break;
                }
                let m0 = match self.merit(&u, mu, &sgn, &mut d2, &mut f2) {
                    Some(m) => m,
                    None => break,
                };
                let mut step = 1.0;
                let mut ok = false;
                while step > 1e-14 {
                    for a in 0..nu {
                        trial[a] = u[a] + step * du[a];
                    }
                    if let Some(r) = self.merit(&trial, mu, &sgn, &mut d2, &mut f2) {
                        if r >= m0 + 1e-4 * step * dec {
                            ok = true;
                            break;
                        }
                    }
                    step *= 0.5;
                }
                if trace {
                    eprintln!("   step {:.3e} ok {}", step, ok);
                }
                if !ok {
                    break;
                }
                u.copy_from_slice(&trial);
                if u[si] > 1e-7 && !want_opt {
                    let s = u[si];
                    if let Some(lg) = solvelog() {
                        use std::io::Write;
                        let _ = writeln!(lg.lock().unwrap(), "feas {} {} {:.6e} {:.3e} {} {}", prof::get(&prof::NEWTON) - it0, prof::get(&prof::STAGES) - sg0, s, mu, p, n);
                    }
                    return Out { st: St::Feasible, sol: Some(Sol { u, s, lam: vec![], nu: vec![], mu, lex: vec![], early: false }), farkas: None };
                }
                capped = _it == 59;
            }
            let s = u[si];
            let gap = (p + extra + nex) as f64 * mu;
            if conv && s + gap < -MARGIN && !want_opt {
                outst = St::Excluded;
                break;
            }
            if capped && boosts < BOOSTS {
                boosts += 1;
                mu *= 4.0;
                continue;
            }
            if mu <= mu_min {
                outst = if s + gap >= -MARGIN { St::Undecided } else { St::Excluded };
                break;
            }
            mu = (mu * shrink).max(mu_min);
        }
        if let Some(lg) = solvelog() {
            use std::io::Write;
            let _ = writeln!(lg.lock().unwrap(), "{} {} {} {:.6e} {:.3e} {} {}", st_name(&outst), prof::get(&prof::NEWTON) - it0, prof::get(&prof::STAGES) - sg0, u[si], mu, p, n);
        }
        // multipliers at the final point
        self.fvals(&u, &mut d, &mut f);
        let s = u[si];
        let ex = self.extras(&u);
        let mut tot = 0.0;
        for c in 0..p {
            lam[c] = mu / (f[c] - s);
            tot += lam[c];
        }
        let mut lex: Vec<f64> = ex.iter().map(|(ev, _, _)| mu / (ev - s)).collect();
        tot += lex.iter().sum::<f64>();
        lam.iter_mut().for_each(|x| *x /= tot);
        lex.iter_mut().for_each(|x| *x /= tot);
        let mut gx = vec![0.0; n];
        for c in 0..p {
            for r in self.cstart[c]..self.cstart[c + 1] {
                let wr = lam[c] / d[r];
                gx[self.ri[r]] += wr;
                if self.rj[r] != NONE {
                    gx[self.rj[r]] -= wr;
                }
            }
        }
        for (z, (_, eg, _)) in lex.iter().zip(&ex) {
            for i in 0..n {
                gx[i] += z * eg[i];
            }
        }
        // least squares for  A[:, :n]^T nu = -gx; the rows of A are indicators of disjoint sets of coordinates
        let nuv: Vec<f64> = (0..neq)
            .map(|e| {
                let idx: Vec<usize> = (0..n).filter(|&i| self.a[e][i] != 0.0).collect();
                if idx.is_empty() {
                    0.0
                } else {
                    -idx.iter().map(|&i| gx[i]).sum::<f64>() / idx.len() as f64
                }
            })
            .collect();
        Out { st: outst, sol: Some(Sol { u, s, lam, nu: nuv, mu, lex, early: stopped_early }), farkas: None }
    }
}

/// run-time switches of the solver, read once
pub struct Knobs {
    pub chol: bool,
    pub feas: bool,
    pub early: bool,
    pub mscale: f64,
    pub feast: f64,
    pub trace: bool,
    /// CERTSEARCH_KERN=0: the Newton loop of before 2026-12-23 evening (`solve_core`), for comparisons
    pub kern: bool,
    /// CERTSEARCH_KNOWN=0: no shortcut for a pattern whose split is already chosen
    pub known: bool,
    /// CERTSEARCH_SEEDMU=1 (default off): a solve seeded with the last point of its own pattern starts at that point's mu
    pub seedmu: bool,
}
pub fn knobs() -> &'static Knobs {
    static K: std::sync::OnceLock<Knobs> = std::sync::OnceLock::new();
    K.get_or_init(|| Knobs {
        chol: knob("CERTSEARCH_CHOL"),
        feas: knobd("CERTSEARCH_FEAS", false),
        early: knob("CERTSEARCH_EARLY"),
        mscale: knobf("CERTSEARCH_MUSCALE", 1.0),
        feast: knobf("CERTSEARCH_FEAST", 1e-7),
        trace: std::env::var_os("CERTSEARCH_TRACE").is_some(),
        kern: knob("CERTSEARCH_KERN"),
        known: knob("CERTSEARCH_KNOWN"),
        seedmu: knobd("CERTSEARCH_SEEDMU", false),
    })
}

/// The factors of a model in the order the Newton loop wants them: per constraint first the factors
/// x_i - x_j, then the factors x_i - c.  A factor without x_j points at a padding entry of the point (index
/// nu, always 0), so that no loop branches on the kind of factor.
pub struct Kern {
    ki: Vec<usize>,
    kj: Vec<usize>,
    kk: Vec<f64>,
    /// position of the entry (max(i, j), min(i, j)) of the lower triangle, for the factors x_i - x_j
    koff: Vec<usize>,
    /// per constraint: first factor, end of the factors x_i - x_j, end of all factors
    cs: Vec<(usize, usize, usize)>,
    /// per constraint: the range lo..hi of coordinates that its factors touch
    rng: Vec<(usize, usize)>,
    /// the factors x_i - x_j in runs with one j and consecutive i: (first factor, length, j, first i,
    /// position of the first entry in the lower triangle, its stride)
    runs: Vec<(usize, usize, usize, usize, usize, usize)>,
    /// per constraint: its runs
    crun: Vec<(usize, usize)>,
    /// per equality: the coordinates with a non-zero coefficient
    eqidx: Vec<Vec<usize>>,
}

impl Kern {
    #[inline]
    fn dvals(&self, u: &[f64], d: &mut [f64]) {
        for (((dr, &i), &j), &k) in d.iter_mut().zip(&self.ki).zip(&self.kj).zip(&self.kk) {
            *dr = u[i] - u[j] - k;
        }
    }
    #[inline]
    fn fsum(&self, konst: &[f64], d: &[f64], f: &mut [f64]) {
        for (c, &(a, _, b)) in self.cs.iter().enumerate() {
            f[c] = konst[c] + sum_ln_w(&d[a..b]);
        }
    }
}

/// sum of log |d| over a slice with one call of ln per 32 factors (the factors lie in (0, 4), so the
/// product of 32 of them overflows never and underflows only next to a degenerate point)
#[inline]
fn sum_ln_w(d: &[f64]) -> f64 {
    let mut s = 0.0;
    for ch in d.chunks(32) {
        // four independent products: one chain of 32 multiplications would be bound by its latency
        let mut q = [1.0f64; 4];
        let mut it = ch.chunks_exact(4);
        for x in &mut it {
            q[0] *= x[0].abs();
            q[1] *= x[1].abs();
            q[2] *= x[2].abs();
            q[3] *= x[3].abs();
        }
        for x in it.remainder() {
            q[0] *= x.abs();
        }
        let p = (q[0] * q[1]) * (q[2] * q[3]);
        if p > 1e-280 && p < 1e280 {
            s += p.ln();
        } else {
            s += sum_ln(ch);
        }
    }
    s
}

/// mm += q v v^T on the lower triangle, for a vector v that is zero outside lo..hi and the entries `tails`
/// (ascending, all >= hi)
#[inline]
fn rank1(mm: &mut [f64], nu: usize, v: &[f64], q: f64, lo: usize, hi: usize, tails: &[usize]) {
    for a in lo..hi {
        let qa = q * v[a];
        let row = &mut mm[a * nu + lo..=a * nu + a];
        for (x, vb) in row.iter_mut().zip(&v[lo..=a]) {
            *x += qa * vb;
        }
    }
    for (ti, &t) in tails.iter().enumerate() {
        let qa = q * v[t];
        let row = &mut mm[t * nu + lo..t * nu + hi];
        for (x, vb) in row.iter_mut().zip(&v[lo..hi]) {
            *x += qa * vb;
        }
        for &t2 in &tails[..=ti] {
            mm[t * nu + t2] += qa * v[t2];
        }
    }
}

impl FModel {
    fn kern(&self) -> &Kern {
        self.kern.get_or_init(|| {
            let nu = self.nu;
            let mut k = Kern { ki: vec![], kj: vec![], kk: vec![], koff: vec![], cs: vec![], rng: vec![], runs: vec![], crun: vec![], eqidx: vec![] };
            for c in 0..self.p() {
                let (a, b) = (self.cstart[c], self.cstart[c + 1]);
                let s0 = k.ki.len();
                let mut s1 = s0;
                let (mut lo, mut hi) = (usize::MAX, 0usize);
                for pass in 0..2 {
                    for r in a..b {
                        let (i, j) = (self.ri[r], self.rj[r]);
                        if (j != NONE) != (pass == 0) {
                            continue;
                        }
                        assert!(i < self.n && (j == NONE || (j < self.n && j != i)));
                        lo = lo.min(i);
                        hi = hi.max(i + 1);
                        k.ki.push(i);
                        k.kk.push(self.rk[r]);
                        if j == NONE {
                            k.kj.push(nu);
                            k.koff.push(0);
                        } else {
                            lo = lo.min(j);
                            hi = hi.max(j + 1);
                            k.kj.push(j);
                            k.koff.push(i.max(j) * nu + i.min(j));
                        }
                    }
                    if pass == 0 {
                        s1 = k.ki.len();
                    }
                }
                k.cs.push((s0, s1, k.ki.len()));
                let run0 = k.runs.len();
                let mut r = s0;
                while r < s1 {
                    let (i0, j) = (k.ki[r], k.kj[r]);
                    let mut len = 1;
                    // a run stays on one side of j, so that its entries of the lower triangle have one stride
                    while r + len < s1 && k.kj[r + len] == j && k.ki[r + len] == i0 + len && (i0 > j) == (i0 + len > j) {
                        len += 1;
                    }
                    let (off, stride) = if i0 > j { (i0 * nu + j, nu) } else { (j * nu + i0, 1) };
                    k.runs.push((r, len, j, i0, off, stride));
                    r += len;
                }
                k.crun.push((run0, k.runs.len()));
                k.rng.push(if lo > hi { (0, 0) } else { (lo, hi) });
            }
            k.eqidx = self.a.iter().map(|row| (0..self.n).filter(|&i| row[i] != 0.0).collect()).collect();
            k
        })
    }

    /// level 2: the values of  c2 - F2 - sum y^2  and  sum chord - c2 + F2  (as `extras`, without the vectors)
    #[inline]
    fn extra_vals(&self, u: &[f64]) -> (usize, [f64; 2]) {
        let l2 = match &self.lvl2 {
            Some(x) => x,
            None => return (0, [0.0; 2]),
        };
        let c2 = if self.var_a { u[self.n] } else { l2.c2lo };
        let (mut yy, mut ch) = (0.0, 0.0);
        for i in 0..self.tf {
            yy += u[i] * u[i];
            ch += (l2.ylo[i] + l2.yhi[i]) * u[i] - l2.ylo[i] * l2.yhi[i];
        }
        (2, [c2 - l2.f2 - yy, ch + l2.f2 - c2])
    }

    /// the merit function of `merit` from the constraint values f at uu (the factors already have their signs)
    #[inline]
    fn merit_from(&self, uu: &[f64], f: &[f64], nex: usize, exv: &[f64; 2], mu: f64) -> Option<f64> {
        let s = uu[self.nu - 1];
        let mut val = s;
        let mut prod = 1.0f64;
        let mut acc = 0.0;
        for c in 0..self.p() {
            let h = f[c] - s;
            if h <= 0.0 {
                return None;
            }
            prod *= h;
            if !(prod > 1e-200 && prod < 1e200) {
                acc += prod.ln();
                prod = 1.0;
            }
        }
        acc += prod.ln();
        val += mu * acc;
        for x in 0..nex {
            if exv[x] - s <= 0.0 {
                return None;
            }
            val += mu * (exv[x] - s).ln();
        }
        if self.var_a {
            let a = uu[self.n];
            if !(self.alo < a && a < self.ahi) {
                return None;
            }
            val += mu * ((a - self.alo).ln() + (self.ahi - a).ln());
        }
        Some(val)
    }

    /// The Newton loop of `solve_core` with the same schedule, the same merit function and the same tests;
    /// only the arithmetic is arranged differently (so the iterates agree to rounding, not bit for bit):
    ///  - the constraint values of an accepted trial point are kept for the next step,
    ///  - the matrix is assembled as M = -H on its lower triangle only, rank-one terms over the range of
    ///    coordinates that a constraint touches,
    ///  - right-looking Cholesky, and one triangular solve for the gradient and the equality columns together.
    /// `feas_now`: report Feasible as soon as every constraint is positive at an iterate (for a pattern whose
    /// split is already chosen: the caller needs only "excluded or not" there).
    fn solve_core2(&self, warm: Option<&[f64]>, seed: bool, mu0: f64, shrink: f64, mu_min: f64, want_opt: bool, early: bool, feas_now: bool, seed_mu: Option<f64>) -> Out {
        let kb = knobs();
        let fresh = warm.is_none() || seed;
        let u0 = match warm {
            Some(w) => w.to_vec(),
            None => match self.start() {
                (Some(u), _) => u,
                (None, fark) => return Out { st: St::Empty, sol: None, farkas: fark },
            },
        };
        let k = self.kern();
        let (n, nu, p, tf) = (self.n, self.nu, self.p(), self.tf);
        let nr = k.ki.len();
        let neq = self.a.len();
        let si = nu - 1;
        let nup = nu + 1;
        // the point with its padding entry u[nu] = 0
        let mut u = vec![0.0; nup];
        u[..nu].copy_from_slice(&u0[..nu]);
        let mut d = vec![0.0; nr];
        let mut f = vec![0.0; p];
        k.dvals(&u, &mut d);
        k.fsum(&self.konst, &d, &mut f);
        let (nex, mut exv) = self.extra_vals(&u);
        let mut smin = f.iter().cloned().fold(f64::INFINITY, f64::min);
        for x in 0..nex {
            smin = smin.min(exv[x]);
        }
        if fresh || !(u[si] < smin) {
            u[si] = smin - 1.0;
        }
        let sgn: Vec<f64> = d.iter().map(|&x| if x > 0.0 { 1.0 } else if x < 0.0 { -1.0 } else { 0.0 }).collect();
        // a factor that is exactly 0 at the start: the merit function is undefined there, as in `merit`
        let start_bad = d.iter().any(|&x| !(x != 0.0));
        let extra = if self.var_a { 2 } else { 0 };
        let nk = nu + neq;
        let mut w = vec![0.0; nr];
        let mut h = vec![0.0; p];
        let mut lam = vec![0.0; p];
        let mut gm = vec![0.0; p * nup];
        let mut eg = vec![0.0; nup];
        let mut grad = vec![0.0; nu];
        let mut dg = vec![0.0; nup];
        let mut mm = vec![0.0; nu * nu];
        let mut lmat = vec![0.0; nu * nu];
        let mut dinv = vec![0.0; nu];
        let mut col = vec![0.0; nu];
        let mut col2 = vec![0.0; nu];
        let mut rr = vec![[0.0f64; 4]; nu];
        let mut smat = vec![0.0; neq * neq];
        let mut sr = vec![0.0; neq];
        let mut du = vec![0.0; nu];
        let mut trial = vec![0.0; nup];
        let (mut d2, mut f2) = (vec![0.0; nr], vec![0.0; p]);
        let mut gx = vec![0.0; nu];
        let ptot = (p + extra + nex) as f64;
        let mut mu = mu0;
        // A seed that is the last point of this same pattern lies near the central path at the mu where its
        // solve ended: start there instead of at mu0, and with s at the distance p * mu that the centre has.
        let own_mu = match seed_mu {
            Some(m) if seed && m > 0.0 => Some(m.max(mu_min).min(mu0)),
            _ => None,
        };
        if let Some(m) = own_mu {
            mu = m;
        }
        if fresh && early && kb.mscale > 0.0 {
            mu = mu.max(-smin * kb.mscale / ptot);
        }
        if own_mu.is_some() {
            u[si] = smin - (ptot * mu).min(1.0);
        }
        let (it0, sg0) = (prof::get(&prof::NEWTON), prof::get(&prof::STAGES));
        let outst;
        let mut stopped_early = false;
        const BOOSTS: usize = 8;
        let mut boosts = 0;
        let tails_log = [si];
        let tails_ex: &[usize] = if self.var_a { &[n, si] } else { &tails_log };
        'outer: loop {
            let mut conv = false;
            let mut capped = false;
            prof::add(&prof::STAGES, 1);
            for _it in 0..60 {
                prof::add(&prof::NEWTON, 1);
                // d, f and exv hold the values at u (from the start, or from the accepted trial point)
                if early && (kb.feas || feas_now) {
                    let mut fmin = f.iter().cloned().fold(f64::INFINITY, f64::min);
                    for x in 0..nex {
                        fmin = fmin.min(exv[x]);
                    }
                    if fmin > kb.feast {
                        u[si] = fmin;
                        prof::add(&prof::KNOWN, 1);
                        if let Some(lg) = solvelog() {
                            use std::io::Write;
                            let _ = writeln!(lg.lock().unwrap(), "feas {} {} {:.6e} {:.3e} {} {}", prof::get(&prof::NEWTON) - it0, prof::get(&prof::STAGES) - sg0, fmin, mu, p, n);
                        }
                        u.truncate(nu);
                        return Out { st: St::Feasible, sol: Some(Sol { u, s: fmin, lam: vec![], nu: vec![], mu, lex: vec![], early: true }), farkas: None };
                    }
                }
                let s = u[si];
                for (wr, dr) in w.iter_mut().zip(&d) {
                    *wr = 1.0 / dr;
                }
                gm.iter_mut().for_each(|x| *x = 0.0);
                mm.iter_mut().for_each(|x| *x = 0.0);
                dg.iter_mut().for_each(|x| *x = 0.0);
                grad.iter_mut().for_each(|x| *x = 0.0);
                grad[si] = 1.0;
                for c in 0..p {
                    h[c] = f[c] - s;
                    lam[c] = mu / h[c];
                    let lc = lam[c];
                    let g = &mut gm[c * nup..(c + 1) * nup];
                    let (a0, a1, a2) = k.cs[c];
                    let _ = a0;
                    let (ra, rb) = k.crun[c];
                    for &(r0, len, j, i0, off0, stride) in &k.runs[ra..rb] {
                        let (mut sw, mut sq) = (0.0, 0.0);
                        let mut off = off0;
                        for ((&wr, gi), di) in w[r0..r0 + len].iter().zip(&mut g[i0..i0 + len]).zip(&mut dg[i0..i0 + len]) {
                            *gi += wr;
                            sw += wr;
                            let q = lc * wr * wr;
                            *di += q;
                            sq += q;
                            mm[off] -= q;
                            off += stride;
                        }
                        g[j] -= sw;
                        dg[j] += sq;
                    }
                    for (&i, &wr) in k.ki[a1..a2].iter().zip(&w[a1..a2]) {
                        g[i] += wr;
                        dg[i] += lc * wr * wr;
                    }
                    g[si] = -1.0;
                    let lh = lc / h[c];
                    let (lo, hi) = k.rng[c];
                    rank1(&mut mm, nu, g, lh, lo, hi, &tails_log);
                    for (ga, x) in g[lo..hi].iter().zip(&mut grad[lo..hi]) {
                        *x += lc * ga;
                    }
                    grad[si] -= lc;
                }
                // level 2: the two constraints that are not logarithms
                let mut tot: f64 = lam.iter().sum();
                let mut lval = 0.0;
                for x in 0..nex {
                    let l2 = self.lvl2.as_ref().unwrap();
                    let he = exv[x] - s;
                    let le = mu / he;
                    tot += le;
                    lval += le * exv[x];
                    eg.iter_mut().for_each(|z| *z = 0.0);
                    if x == 0 {
                        for i in 0..tf {
                            eg[i] = -2.0 * u[i];
                            dg[i] += le * 2.0;
                        }
                        if self.var_a {
                            eg[n] = 1.0;
                        }
                    } else {
                        for i in 0..tf {
                            eg[i] = l2.ylo[i] + l2.yhi[i];
                        }
                        if self.var_a {
                            eg[n] = -1.0;
                        }
                    }
                    eg[si] = -1.0;
                    for a in 0..nu {
                        grad[a] += le * eg[a];
                    }
                    rank1(&mut mm, nu, &eg, mu / (he * he), 0, tf, tails_ex);
                }
                if early && s < -EARLY && kb.early {
                    // estimated bound of the multipliers at this point (what the judge would compute): the
                    // gradient of the normalised combination is grad / tot on every coordinate but s
                    for c in 0..p {
                        lval += lam[c] * f[c];
                    }
                    let mut lval = lval / tot;
                    for i in 0..si {
                        gx[i] = grad[i] / tot;
                    }
                    for e in 0..neq {
                        let idx = &k.eqidx[e];
                        let mut sm = 0.0;
                        for &i in idx {
                            sm += gx[i];
                        }
                        let nue = if idx.is_empty() { 0.0 } else { -sm / idx.len() as f64 };
                        let ae = &self.a[e];
                        let mut au = -self.b[e];
                        for i in 0..si {
                            au += ae[i] * u[i];
                            gx[i] += nue * ae[i];
                        }
                        lval += nue * au;
                    }
                    let bx = self.boxes();
                    let mut est = lval;
                    for i in 0..si {
                        let gi = gx[i];
                        if gi > 0.0 {
                            est += gi * (bx[i].1 - u[i]);
                        } else if gi < 0.0 {
                            est += gi * (bx[i].0 - u[i]);
                        }
                    }
                    if est < -EARLY {
                        stopped_early = true;
                        outst = St::Excluded;
                        break 'outer;
                    }
                }
                if self.var_a {
                    let a = u[n];
                    grad[n] += mu * (1.0 / (a - self.alo) - 1.0 / (self.ahi - a));
                    dg[n] += mu * (1.0 / ((a - self.alo) * (a - self.alo)) + 1.0 / ((self.ahi - a) * (self.ahi - a)));
                }
                for a in 0..nu {
                    mm[a * nu + a] += dg[a] + 1e-13;
                }
                let mut solved = false;
                if kb.chol && neq <= 3 {
                    lmat.copy_from_slice(&mm);
                    if chol_rl(&mut lmat, nu, &mut dinv, &mut col, &mut col2) {
                        // lane 0: L^-1 grad; lanes 1..: Y = L^-1 A^T.  Then  A M^-1 A^T = Y^T Y,
                        // A M^-1 grad = Y^T (L^-1 grad),  and the step is  L^-T (L^-1 grad + Y y)
                        for a in 0..nu {
                            let mut v = [grad[a], 0.0, 0.0, 0.0];
                            for e in 0..neq {
                                v[1 + e] = self.a[e][a];
                            }
                            rr[a] = v;
                        }
                        chol_fwd4(&lmat, &dinv, nu, &mut rr);
                        let mut ok = true;
                        for a in 0..nu {
                            du[a] = rr[a][0];
                        }
                        if neq > 0 {
                            // S y = (b - A u) - A z  with  S = A M^-1 A^T,  z = M^-1 grad
                            for e in 0..neq {
                                let ae = &self.a[e];
                                let (mut au, mut az) = (0.0, 0.0);
                                for a in 0..nu {
                                    au += ae[a] * u[a];
                                    az += rr[a][1 + e] * rr[a][0];
                                }
                                sr[e] = self.b[e] - au - az;
                                for e2 in 0..neq {
                                    let mut sv = 0.0;
                                    for a in 0..nu {
                                        sv += rr[a][1 + e] * rr[a][1 + e2];
                                    }
                                    smat[e * neq + e2] = sv;
                                }
                            }
                            if solve_lin(&mut smat, neq, &mut sr) {
                                for e in 0..neq {
                                    let y = sr[e];
                                    for a in 0..nu {
                                        du[a] += y * rr[a][1 + e];
                                    }
                                }
                            } else {
                                ok = false;
                            }
                        }
                        if ok {
                            chol_bwd(&lmat, &dinv, nu, &mut du);
                        }
                        solved = ok && du.iter().all(|x| x.is_finite());
                    }
                }
                if !solved {
                    // the full system by LU, as `solve_core` does when its Cholesky fails
                    let mut kkt = vec![0.0; nk * nk];
                    let mut rhs = vec![0.0; nk];
                    let fill = |kkt: &mut [f64], rhs: &mut [f64], reg: f64| {
                        kkt.iter_mut().for_each(|x| *x = 0.0);
                        for a in 0..nu {
                            for b in 0..=a {
                                kkt[a * nk + b] = -mm[a * nu + b];
                                kkt[b * nk + a] = -mm[a * nu + b];
                            }
                            kkt[a * nk + a] -= reg;
                            rhs[a] = -grad[a];
                        }
                        for e in 0..neq {
                            let mut au = 0.0;
                            for a in 0..nu {
                                kkt[(nu + e) * nk + a] = self.a[e][a];
                                kkt[a * nk + nu + e] = self.a[e][a];
                                au += self.a[e][a] * u[a];
                            }
                            kkt[(nu + e) * nk + nu + e] = reg;
                            rhs[nu + e] = self.b[e] - au;
                        }
                    };
                    fill(&mut kkt, &mut rhs, 0.0);
                    if !solve_lin(&mut kkt, nk, &mut rhs) {
                        fill(&mut kkt, &mut rhs, 1e-10);
                        if !solve_lin(&mut kkt, nk, &mut rhs) {
                            rhs.iter_mut().for_each(|x| *x = f64::NAN);
                        }
                    }
                    du.copy_from_slice(&rhs[..nu]);
                }
                let dec: f64 = grad.iter().zip(&du).map(|(a, b)| a * b).sum();
                if kb.trace {
                    let dmin = d.iter().map(|x| x.abs()).fold(f64::INFINITY, f64::min);
                    eprintln!("mu {:.3e} it {} s {:.9e} dec {:.6e} min|d| {:.3e} min h {:.3e}", mu, _it, s, dec, dmin, h.iter().cloned().fold(f64::INFINITY, f64::min));
                }
                if dec < 1e-11 * (mu * 1e3).max(1.0) {
                    conv = true;
                    break;
                }
                let m0 = if start_bad { None } else { self.merit_from(&u, &f, nex, &exv, mu) };
                let m0 = match m0 {
                    Some(m) => m,
                    None => break,
                };
                let mut step = 1.0;
                let mut ok = false;
                let mut exv2 = [0.0; 2];
                while step > 1e-14 {
                    for a in 0..nu {
                        trial[a] = u[a] + step * du[a];
                    }
                    prof::add(&prof::MERIT, 1);
                    k.dvals(&trial, &mut d2);
                    let bad = d2.iter().zip(&sgn).filter(|(a, b)| **a * **b <= 0.0).count();
                    if bad == 0 {
                        k.fsum(&self.konst, &d2, &mut f2);
                        exv2 = self.extra_vals(&trial).1;
                        if let Some(r) = self.merit_from(&trial, &f2, nex, &exv2, mu) {
                            if r >= m0 + 1e-4 * step * dec {
                                ok = true;
                                break;
                            }
                        }
                    }
                    step *= 0.5;
                }
                if kb.trace {
                    eprintln!("   step {:.3e} ok {}", step, ok);
                }
                if !ok {
                    break;
                }
                std::mem::swap(&mut u, &mut trial);
                std::mem::swap(&mut d, &mut d2);
                std::mem::swap(&mut f, &mut f2);
                exv = exv2;
                if u[si] > 1e-7 && !want_opt {
                    let s = u[si];
                    if let Some(lg) = solvelog() {
                        use std::io::Write;
                        let _ = writeln!(lg.lock().unwrap(), "feas {} {} {:.6e} {:.3e} {} {}", prof::get(&prof::NEWTON) - it0, prof::get(&prof::STAGES) - sg0, s, mu, p, n);
                    }
                    u.truncate(nu);
                    return Out { st: St::Feasible, sol: Some(Sol { u, s, lam: vec![], nu: vec![], mu, lex: vec![], early: false }), farkas: None };
                }
                capped = _it == 59;
            }
            let s = u[si];
            let gap = (p + extra + nex) as f64 * mu;
            if conv && s + gap < -MARGIN && !want_opt {
                outst = St::Excluded;
                break;
            }
            if capped && boosts < BOOSTS {
                boosts += 1;
                mu *= 4.0;
                continue;
            }
            if mu <= mu_min {
                outst = if s + gap >= -MARGIN { St::Undecided } else { St::Excluded };
                break;
            }
            mu = (mu * shrink).max(mu_min);
        }
        if let Some(lg) = solvelog() {
            use std::io::Write;
            let _ = writeln!(lg.lock().unwrap(), "{} {} {} {:.6e} {:.3e} {} {}", st_name(&outst), prof::get(&prof::NEWTON) - it0, prof::get(&prof::STAGES) - sg0, u[si], mu, p, n);
        }
        u.truncate(nu);
        self.final_out(u, mu, outst, stopped_early)
    }

    /// the normalised multipliers at the final point (the end of `solve_core`)
    fn final_out(&self, u: Vec<f64>, mu: f64, outst: St, stopped_early: bool) -> Out {
        let (n, p) = (self.n, self.p());
        let neq = self.a.len();
        let mut d = vec![0.0; self.ri.len()];
        let mut f = vec![0.0; p];
        let mut lam = vec![0.0; p];
        self.fvals(&u, &mut d, &mut f);
        let s = u[self.nu - 1];
        let ex = self.extras(&u);
        let mut tot = 0.0;
        for c in 0..p {
            lam[c] = mu / (f[c] - s);
            tot += lam[c];
        }
        let mut lex: Vec<f64> = ex.iter().map(|(ev, _, _)| mu / (ev - s)).collect();
        tot += lex.iter().sum::<f64>();
        lam.iter_mut().for_each(|x| *x /= tot);
        lex.iter_mut().for_each(|x| *x /= tot);
        let mut gx = vec![0.0; n];
        for c in 0..p {
            for r in self.cstart[c]..self.cstart[c + 1] {
                let wr = lam[c] / d[r];
                gx[self.ri[r]] += wr;
                if self.rj[r] != NONE {
                    gx[self.rj[r]] -= wr;
                }
            }
        }
        for (z, (_, eg, _)) in lex.iter().zip(&ex) {
            for i in 0..n {
                gx[i] += z * eg[i];
            }
        }
        let nuv: Vec<f64> = (0..neq)
            .map(|e| {
                let idx: Vec<usize> = (0..n).filter(|&i| self.a[e][i] != 0.0).collect();
                if idx.is_empty() {
                    0.0
                } else {
                    -idx.iter().map(|&i| gx[i]).sum::<f64>() / idx.len() as f64
                }
            })
            .collect();
        Out { st: outst, sol: Some(Sol { u, s, lam, nu: nuv, mu, lex, early: stopped_early }), farkas: None }
    }
}

/// Constraints of the full family that are not yet in the model: (value at the point, split that makes
/// the constraint available).
pub fn missing_root(pat: &Pat, fm: &FModel, rl: &Rules, groups: &[String], u: &[f64]) -> Vec<(f64, By)> {
    let tb = tab();
    let l = pat.cell.l as f64;
    let y = &u[..pat.tf];
    let v = pat.vvals(u);
    let by = |k: &str, a: String| (k.to_string(), a);
    let mut out: Vec<(f64, By)> = Vec::new();
    for j in 1..=3u8 {
        if !pat.key.cuts.contains(&P::S(j)) {
            let x: f64 = l * y.iter().map(|&yy| (yy - j as f64).abs()).product::<f64>();
            out.push(((x.max(1e-300) / rl.xmin[j as usize] as f64).ln(), by("cut", format!("s{}", j))));
        }
    }
    for j in 0..5 {
        let wm = match rl.wmin[j] {
            Some(w) => w,
            None => continue,
        };
        if fm.has(&format!("W{}", j)) {
            continue;
        }
        let wv: f64 = 2.0 * v.iter().map(|&vv| (vv - j as f64).abs()).product::<f64>();
        let p = P::S(j as u8);
        let kind = if pat.eidx(&p).is_none() { "cut" } else { "w" };
        out.push(((wv.max(1e-300) / wm as f64).ln(), by(kind, p.name())));
    }
    let logsum = |xs: &[f64], g: usize, base: f64| -> f64 {
        let pts = &tb.g[g].roots;
        let mut s = pts.len() as f64 * base.ln();
        for &x in xs {
            for &pt in pts {
                s += (x - pt).abs().max(1e-300).ln();
            }
        }
        s
    };
    for g in &rl.xg {
        if !fm.has(&format!("XG{}", g)) {
            let gi = gidx(g).unwrap();
            if let Some(p) = gpts(gi).into_iter().find(|p| pat.eidx(p).is_none()) {
                out.push((logsum(y, gi, l), by("cut", p.name())));
            }
        }
    }
    for g in &rl.wg {
        if !fm.has(&format!("WG{}", g)) {
            let gi = gidx(g).unwrap();
            let pts = gpts(gi);
            let split = match pts.iter().find(|p| pat.eidx(p).is_none()) {
                Some(p) => Some(by("cut", p.name())),
                None => pts
                    .iter()
                    .find(|p| !pat.key.wpos.contains_key(&p.name()) && pat.rootpos(p).is_none() && pat.cslot(p).is_none() && pat.wopts(p).len() > 1)
                    .map(|p| by("w", p.name())),
            };
            if let Some(b) = split {
                out.push((logsum(&v, gi, 2.0), b));
            }
        }
    }
    for g in groups {
        if !pat.key.gst.contains_key(g) {
            let gi = gidx(g).expect("unknown polynomial in the group list");
            out.push((logsum(y, gi, l).min(logsum(&v, gi, 2.0)), by("g", g.clone())));
        }
    }
    out
}

/// the smallest entry in the order of Python's sorted(): by value, then by the split
pub fn first_of(v: &[(f64, By)]) -> Option<&(f64, By)> {
    v.iter().min_by(|a, b| a.0.partial_cmp(&b.0).unwrap_or(std::cmp::Ordering::Equal).then_with(|| a.1.cmp(&b.1)))
}
