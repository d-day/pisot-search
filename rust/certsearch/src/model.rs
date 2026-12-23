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
}

pub struct Sol {
    pub u: Vec<f64>,
    pub s: f64,
    pub lam: Vec<f64>,
    pub nu: Vec<f64>,
    pub mu: f64,
    pub lex: Vec<f64>,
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
            let (nz2, g2, h2) = build(Some(u[n]));
            let mut c2 = vec![0.0; nz2];
            c2[nz2 - 1] = 1.0;
            match lp_max(nz2, &g2, &h2, &c2) {
                LpOut::Opt { z, .. } if z[nz2 - 1] > 1e-9 => u[..n].copy_from_slice(&z[..n]),
                _ => return (None, None),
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

    /// status in Excluded, Feasible, Undecided, Empty; the same schedule as the Python search
    pub fn solve(&self, mu0: f64, shrink: f64, mu_min: f64, want_opt: bool) -> Out {
        self.solve_from(None, mu0, shrink, mu_min, want_opt)
    }

    /// As `solve`; with `warm` the iteration starts at that point (a point of an earlier solve of this model)
    /// instead of the start program.  Deviation from the Python, which re-centres from the start program.
    pub fn solve_from(&self, warm: Option<&[f64]>, mu0: f64, shrink: f64, mu_min: f64, want_opt: bool) -> Out {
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
        if warm.is_none() || !(u[si] < smin) {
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
        let mut rhs = vec![0.0; nk];
        let mut trial = vec![0.0; nu];
        let (mut d2, mut f2) = (vec![0.0; nr], vec![0.0; p]);
        let mut mu = mu0;
        let trace = std::env::var_os("CERTSEARCH_TRACE").is_some();
        let outst;
        // Deviation from the Python: a stage that uses all its iterations with every step accepted is not
        // stuck, it is far from its centre (the gain of one step is proportional to mu), and shrinking mu makes
        // that worse.  Such a stage is repeated with mu four times larger, at most BOOSTS times in one solve.
        const BOOSTS: usize = 8;
        let mut boosts = 0;
        loop {
            let mut conv = false;
            let mut capped = false;
            for _it in 0..60 {
                self.fvals(&u, &mut d, &mut f);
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
                    for a in 0..nu {
                        let ga = g[a];
                        if ga == 0.0 {
                            continue;
                        }
                        grad[a] += lc * ga;
                        let q = lh * ga;
                        let row = &mut hm[a * nu..(a + 1) * nu];
                        for b in 0..nu {
                            row[b] -= q * g[b];
                        }
                    }
                }
                for (ev, mut eg, eh) in self.extras(&u) {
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
                fill(&mut kkt, &mut rhs, 0.0);
                if !solve_lin(&mut kkt, nk, &mut rhs) {
                    // singular (for example an equality with no variable): a small regularisation
                    fill(&mut kkt, &mut rhs, 1e-10);
                    if !solve_lin(&mut kkt, nk, &mut rhs) {
                        rhs.iter_mut().for_each(|x| *x = f64::NAN);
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
                    return Out { st: St::Feasible, sol: Some(Sol { u, s, lam: vec![], nu: vec![], mu, lex: vec![] }), farkas: None };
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
        Out { st: outst, sol: Some(Sol { u, s, lam, nu: nuv, mu, lex }), farkas: None }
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
