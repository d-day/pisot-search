//! A small dense simplex for the start point of a node (the Python search calls scipy's HiGHS here).
//!
//!     maximise  c.z   subject to  G z <= h,   z free
//!
//! is solved through its dual   minimise h.lam,  G^T lam = c,  lam >= 0   in standard form, by a
//! two-phase tableau simplex with Bland's rule.  The dual solution lam is a vertex, which is what the
//! rationalisation of an emptiness certificate needs; z is read off the simplex multipliers.
//! About 30 rows and 100 columns per node.

pub enum LpOut {
    /// no z satisfies G z <= h
    Infeasible,
    #[allow(dead_code)]
    Opt { z: Vec<f64>, lam: Vec<f64>, obj: f64 },
}

/// pivots of all linear programs of the process (profiling)
pub static PIVOTS: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);

const TOL: f64 = 1e-9;
/// smallest pivot element; smaller entries are rounding noise (the data are 0, +-1 and 1/L)
const PIV: f64 = 1e-7;

/// CERTSEARCH_LPRULE=dantzig: experiment, see `Tab::run`
fn dantzig() -> bool {
    static K: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
    *K.get_or_init(|| std::env::var("CERTSEARCH_LPRULE").map(|v| v == "dantzig").unwrap_or(false))
}

/// CERTSEARCH_LPWIDE=1: the tableau with the artificial columns (for comparisons)
fn wide() -> bool {
    static K: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
    *K.get_or_init(|| std::env::var("CERTSEARCH_LPWIDE").map(|v| v == "1").unwrap_or(false))
}

struct Tab {
    nr: usize,
    nc: usize, // all columns (structural + artificial), without the right-hand side
    t: Vec<f64>,
    rhs: Vec<f64>,
    basis: Vec<usize>,
    /// scratch of `pivot`: the pivot row and the columns where it is not zero
    prow: Vec<f64>,
    nzc: Vec<usize>,
}
impl Tab {
    #[inline]
    fn at(&self, i: usize, j: usize) -> f64 {
        self.t[i * self.nc + j]
    }
    fn pivot(&mut self, r: usize, j: usize, cost: &mut [f64], obj: &mut f64) {
        PIVOTS.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
        let nc = self.nc;
        let piv = self.t[r * nc + j];
        let inv = 1.0 / piv;
        for x in &mut self.t[r * nc..(r + 1) * nc] {
            *x *= inv;
        }
        self.rhs[r] *= inv;
        self.t[r * nc + j] = 1.0;
        // The pivot row is sparse for most pivots (the data are chains of two or three entries).  Entries
        // where it is zero do not change (x - f * 0 = x), so only the other columns are visited; the result
        // is the same number for number as the dense update.
        self.prow.clear();
        self.prow.extend_from_slice(&self.t[r * nc..(r + 1) * nc]);
        self.nzc.clear();
        for (c, &v) in self.prow.iter().enumerate() {
            if v != 0.0 {
                self.nzc.push(c);
            }
        }
        let prhs = self.rhs[r];
        let sparse = self.nzc.len() * 3 < nc;
        for i in 0..self.nr {
            if i == r {
                continue;
            }
            let f = self.t[i * nc + j];
            if f != 0.0 {
                let row = &mut self.t[i * nc..(i + 1) * nc];
                if sparse {
                    for &c in &self.nzc {
                        row[c] -= f * self.prow[c];
                    }
                } else {
                    for (x, p) in row.iter_mut().zip(&self.prow) {
                        *x -= f * p;
                    }
                }
                row[j] = 0.0;
                self.rhs[i] -= f * prhs;
            }
        }
        let f = cost[j];
        if f != 0.0 {
            if sparse {
                for &c in &self.nzc {
                    cost[c] -= f * self.prow[c];
                }
            } else {
                for (x, p) in cost.iter_mut().zip(&self.prow) {
                    *x -= f * p;
                }
            }
            cost[j] = 0.0;
            *obj += f * prhs;
        }
        self.basis[r] = j;
    }
    /// Bland's rule over the first `nstruct` columns; false if the objective is unbounded below
    fn run(&mut self, cost: &mut [f64], obj: &mut f64, nstruct: usize) -> bool {
        let mut guard = 0usize;
        loop {
            guard += 1;
            if guard > 200_000 {
                return true; // Bland cannot cycle; this only bounds the work on a numerically broken tableau
            }
            let j = if dantzig() && guard < 400 {
                // experiment: the most negative reduced cost (first of equals); Bland's rule after 400 pivots
                let mut bj: Option<usize> = None;
                let mut bv = -TOL;
                for j in 0..nstruct {
                    if cost[j] < bv {
                        bv = cost[j];
                        bj = Some(j);
                    }
                }
                bj
            } else {
                (0..nstruct).find(|&j| cost[j] < -TOL)
            };
            let j = match j {
                Some(j) => j,
                None => return true,
            };
            let mut best: Option<(usize, f64)> = None;
            for i in 0..self.nr {
                let a = self.at(i, j);
                if a > PIV {
                    let ratio = self.rhs[i].max(0.0) / a;
                    best = match best {
                        None => Some((i, ratio)),
                        Some((bi, br)) => {
                            if ratio < br - 1e-12 || ((ratio - br).abs() <= 1e-12 && self.basis[i] < self.basis[bi]) {
                                Some((i, ratio))
                            } else {
                                Some((bi, br))
                            }
                        }
                    };
                }
            }
            match best {
                None => return false,
                Some((r, _)) => self.pivot(r, j, cost, obj),
            }
        }
    }
}

/// g: the rows of G as sparse lists (column, value); nz: the number of variables z.
/// The tableau carries the artificial columns to the end and reads z off them (the version of before
/// 2026-12-23 evening; `lp_max` falls back to it).
pub fn lp_max_wide(nz: usize, g: &[Vec<(usize, f64)>], h: &[f64], c: &[f64]) -> LpOut {
    let ns = g.len();
    let nc = ns + nz;
    let sign: Vec<f64> = c.iter().map(|&x| if x < 0.0 { -1.0 } else { 1.0 }).collect();
    let mut tb = Tab { nr: nz, nc, t: vec![0.0; nz * nc], rhs: vec![0.0; nz], basis: (0..nz).map(|i| ns + i).collect(), prow: Vec::with_capacity(nc), nzc: Vec::with_capacity(nc) };
    for (j, row) in g.iter().enumerate() {
        for &(i, v) in row {
            tb.t[i * nc + j] += sign[i] * v;
        }
    }
    for i in 0..nz {
        tb.t[i * nc + ns + i] = 1.0;
        tb.rhs[i] = c[i].abs();
    }
    // phase 1: minimise the sum of the artificial variables
    let mut cost = vec![0.0; nc];
    let mut obj = 0.0;
    for j in 0..ns {
        let mut s = 0.0;
        for i in 0..nz {
            s += tb.at(i, j);
        }
        cost[j] = -s;
    }
    let mut art: f64 = -tb.rhs.iter().sum::<f64>();
    tb.run(&mut cost, &mut art, ns);
    let left: f64 = (0..nz).filter(|&i| tb.basis[i] >= ns).map(|i| tb.rhs[i]).sum();
    if left > 1e-7 {
        return LpOut::Infeasible; // the dual has no feasible point: cannot happen for a bounded objective
    }
    // artificial variables still basic (at level zero) leave wherever a structural column can replace them
    let mut dummy = vec![0.0; nc];
    for i in 0..nz {
        if tb.basis[i] >= ns {
            if let Some(j) = (0..ns).find(|&j| tb.at(i, j).abs() > PIV) {
                tb.pivot(i, j, &mut dummy, &mut obj);
            }
        }
    }
    // phase 2
    let hb: Vec<f64> = tb.basis.iter().map(|&b| if b < ns { h[b] } else { 0.0 }).collect();
    let mut cost = vec![0.0; nc];
    for j in 0..nc {
        let mut s = 0.0;
        for i in 0..nz {
            s += hb[i] * tb.at(i, j);
        }
        cost[j] = (if j < ns { h[j] } else { 0.0 }) - s;
    }
    let mut obj = 0.0;
    if !tb.run(&mut cost, &mut obj, ns) {
        return LpOut::Infeasible;
    }
    let mut lam = vec![0.0; ns];
    let mut val = 0.0;
    for i in 0..nz {
        if tb.basis[i] < ns {
            lam[tb.basis[i]] = tb.rhs[i].max(0.0);
            val += h[tb.basis[i]] * tb.rhs[i];
        }
    }
    let mut z = vec![0.0; nz];
    for k in 0..nz {
        let mut s = 0.0;
        for i in 0..nz {
            if tb.basis[i] < ns {
                s += h[tb.basis[i]] * tb.at(i, ns + k);
            }
        }
        z[k] = sign[k] * s;
    }
    LpOut::Opt { z, lam, obj: val }
}

/// As `lp_max_wide`, with the same pivots (Bland's rule never looks at an artificial column), but the
/// tableau has the structural columns only.  z comes from the optimal basis instead: the constraints of the
/// basic columns are tight, G_B z = h_B, and a coordinate whose artificial variable is still basic is 0.
/// The dual solution and the objective are the same numbers as before; z agrees to rounding.
pub fn lp_max(nz: usize, g: &[Vec<(usize, f64)>], h: &[f64], c: &[f64]) -> LpOut {
    if wide() {
        return lp_max_wide(nz, g, h, c);
    }
    let ns = g.len();
    let nc = ns;
    let sign: Vec<f64> = c.iter().map(|&x| if x < 0.0 { -1.0 } else { 1.0 }).collect();
    let mut tb = Tab { nr: nz, nc, t: vec![0.0; nz * nc], rhs: vec![0.0; nz], basis: (0..nz).map(|i| ns + i).collect(), prow: Vec::with_capacity(nc), nzc: Vec::with_capacity(nc) };
    for (j, row) in g.iter().enumerate() {
        for &(i, v) in row {
            tb.t[i * nc + j] += sign[i] * v;
        }
    }
    for i in 0..nz {
        tb.rhs[i] = c[i].abs();
    }
    let mut cost = vec![0.0; nc];
    for j in 0..ns {
        let mut s = 0.0;
        for i in 0..nz {
            s += tb.at(i, j);
        }
        cost[j] = -s;
    }
    let mut art: f64 = -tb.rhs.iter().sum::<f64>();
    tb.run(&mut cost, &mut art, ns);
    let left: f64 = (0..nz).filter(|&i| tb.basis[i] >= ns).map(|i| tb.rhs[i]).sum();
    if left > 1e-7 {
        return LpOut::Infeasible;
    }
    let mut dummy = vec![0.0; nc];
    let mut obj = 0.0;
    for i in 0..nz {
        if tb.basis[i] >= ns {
            if let Some(j) = (0..ns).find(|&j| tb.at(i, j).abs() > PIV) {
                tb.pivot(i, j, &mut dummy, &mut obj);
            }
        }
    }
    let hb: Vec<f64> = tb.basis.iter().map(|&b| if b < ns { h[b] } else { 0.0 }).collect();
    let mut cost = vec![0.0; nc];
    for j in 0..nc {
        let mut s = 0.0;
        for i in 0..nz {
            s += hb[i] * tb.at(i, j);
        }
        cost[j] = h[j] - s;
    }
    let mut obj = 0.0;
    if !tb.run(&mut cost, &mut obj, ns) {
        return LpOut::Infeasible;
    }
    let mut lam = vec![0.0; ns];
    let mut val = 0.0;
    for i in 0..nz {
        if tb.basis[i] < ns {
            lam[tb.basis[i]] = tb.rhs[i].max(0.0);
            val += h[tb.basis[i]] * tb.rhs[i];
        }
    }
    let mut m = vec![0.0; nz * nz];
    let mut z = vec![0.0; nz];
    for i in 0..nz {
        let b = tb.basis[i];
        if b < ns {
            for &(k, v) in &g[b] {
                m[i * nz + k] += v;
            }
            z[i] = h[b];
        } else {
            m[i * nz + (b - ns)] = 1.0;
        }
    }
    if !solve_lin(&mut m, nz, &mut z) || !z.iter().all(|x| x.is_finite()) {
        return lp_max_wide(nz, g, h, c);
    }
    LpOut::Opt { z, lam, obj: val }
}

/// Solves the square system a x = b in place (Gaussian elimination, partial pivoting); false if singular.
pub fn solve_lin(a: &mut [f64], n: usize, b: &mut [f64]) -> bool {
    for c in 0..n {
        let mut p = c;
        let mut best = a[c * n + c].abs();
        for r in c + 1..n {
            let v = a[r * n + c].abs();
            if v > best {
                best = v;
                p = r;
            }
        }
        if !(best > 0.0) || !best.is_finite() {
            return false;
        }
        if p != c {
            for k in 0..n {
                a.swap(c * n + k, p * n + k);
            }
            b.swap(c, p);
        }
        let inv = 1.0 / a[c * n + c];
        for r in c + 1..n {
            let f = a[r * n + c] * inv;
            if f != 0.0 {
                for k in c + 1..n {
                    a[r * n + k] -= f * a[c * n + k];
                }
                b[r] -= f * b[c];
            }
        }
    }
    for c in (0..n).rev() {
        let mut s = b[c];
        for k in c + 1..n {
            s -= a[c * n + k] * b[k];
        }
        b[c] = s / a[c * n + c];
    }
    true
}

/// dot product with four independent accumulators (the loops here are short and latency-bound)
#[inline]
pub fn dot(a: &[f64], b: &[f64]) -> f64 {
    let n = a.len().min(b.len());
    let (a, b) = (&a[..n], &b[..n]);
    let (mut s0, mut s1, mut s2, mut s3) = (0.0, 0.0, 0.0, 0.0);
    let mut ca = a.chunks_exact(4);
    let mut cb = b.chunks_exact(4);
    for (x, y) in (&mut ca).zip(&mut cb) {
        s0 += x[0] * y[0];
        s1 += x[1] * y[1];
        s2 += x[2] * y[2];
        s3 += x[3] * y[3];
    }
    for (x, y) in ca.remainder().iter().zip(cb.remainder()) {
        s0 += x * y;
    }
    (s0 + s1) + (s2 + s3)
}

/// Cholesky factorisation in place of a symmetric positive definite matrix (row-major n x n; the lower
/// triangle is read and replaced by L with M = L L^T); false if a pivot is not positive.
/// `dinv` receives the reciprocals of the diagonal of L.
pub fn chol(a: &mut [f64], n: usize, dinv: &mut [f64]) -> bool {
    for i in 0..n {
        for j in 0..=i {
            let (top, rest) = a.split_at_mut(i * n);
            let ri = &mut rest[..n];
            let s = if j < i {
                let rj = &top[j * n..j * n + j];
                ri[j] - dot(&ri[..j], rj)
            } else {
                ri[i] - dot(&ri[..i], &ri[..i])
            };
            if i == j {
                if !(s > 0.0) || !s.is_finite() {
                    return false;
                }
                ri[i] = s.sqrt();
                dinv[i] = 1.0 / ri[i];
            } else {
                ri[j] = s * dinv[j];
            }
        }
    }
    true
}

/// Solves L L^T x = b in place, with L from `chol`.
pub fn chol_solve(l: &[f64], dinv: &[f64], n: usize, b: &mut [f64]) {
    for i in 0..n {
        let s = b[i] - dot(&l[i * n..i * n + i], &b[..i]);
        b[i] = s * dinv[i];
    }
    for i in (0..n).rev() {
        let bi = b[i] * dinv[i];
        b[i] = bi;
        let row = &l[i * n..i * n + i];
        for (bk, lk) in b[..i].iter_mut().zip(row) {
            *bk -= lk * bi;
        }
    }
}

/// Cholesky as `chol`, right-looking and two columns at a time: when columns j and j+1 are final, each
/// trailing row gets one contiguous update y = (y - a x) - b z, which the compiler vectorises without
/// reordering any sum.  `c0`, `c1` are scratch of length n.
pub fn chol_rl(a: &mut [f64], n: usize, dinv: &mut [f64], c0: &mut [f64], c1: &mut [f64]) -> bool {
    let mut j = 0;
    while j < n {
        let s = a[j * n + j];
        if !(s > 0.0) || !s.is_finite() {
            return false;
        }
        let l = s.sqrt();
        a[j * n + j] = l;
        let di = 1.0 / l;
        dinv[j] = di;
        for i in j + 1..n {
            let v = a[i * n + j] * di;
            a[i * n + j] = v;
            c0[i] = v;
        }
        if j + 1 == n {
            break;
        }
        let j1 = j + 1;
        let c01 = c0[j1];
        for i in j1..n {
            a[i * n + j1] -= c0[i] * c01;
        }
        let s = a[j1 * n + j1];
        if !(s > 0.0) || !s.is_finite() {
            return false;
        }
        let l = s.sqrt();
        a[j1 * n + j1] = l;
        let di = 1.0 / l;
        dinv[j1] = di;
        for i in j1 + 1..n {
            let v = a[i * n + j1] * di;
            a[i * n + j1] = v;
            c1[i] = v;
        }
        for i in j + 2..n {
            let (p, q) = (c0[i], c1[i]);
            let row = &mut a[i * n + j + 2..=i * n + i];
            for ((x, y), z) in row.iter_mut().zip(&c0[j + 2..=i]).zip(&c1[j + 2..=i]) {
                *x = (*x - p * y) - q * z;
            }
        }
        j += 2;
    }
    true
}

/// Forward half of a solve with L from `chol_rl`: b <- L^-1 b, for four right-hand sides at once (the lanes
/// of each entry of b).
pub fn chol_fwd4(l: &[f64], dinv: &[f64], n: usize, b: &mut [[f64; 4]]) {
    for i in 0..n {
        let mut acc = b[i];
        let row = &l[i * n..i * n + i];
        for (lk, bk) in row.iter().zip(&b[..i]) {
            for t in 0..4 {
                acc[t] -= lk * bk[t];
            }
        }
        for t in 0..4 {
            acc[t] *= dinv[i];
        }
        b[i] = acc;
    }
}

/// Backward half: b <- L^-T b.
pub fn chol_bwd(l: &[f64], dinv: &[f64], n: usize, b: &mut [f64]) {
    for i in (0..n).rev() {
        let bi = b[i] * dinv[i];
        b[i] = bi;
        let row = &l[i * n..i * n + i];
        for (bk, lk) in b[..i].iter_mut().zip(row) {
            *bk -= lk * bi;
        }
    }
}
