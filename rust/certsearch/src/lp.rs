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

const TOL: f64 = 1e-9;
/// smallest pivot element; smaller entries are rounding noise (the data are 0, +-1 and 1/L)
const PIV: f64 = 1e-7;

struct Tab {
    nr: usize,
    nc: usize, // all columns (structural + artificial), without the right-hand side
    t: Vec<f64>,
    rhs: Vec<f64>,
    basis: Vec<usize>,
}
impl Tab {
    #[inline]
    fn at(&self, i: usize, j: usize) -> f64 {
        self.t[i * self.nc + j]
    }
    fn pivot(&mut self, r: usize, j: usize, cost: &mut [f64], obj: &mut f64) {
        let nc = self.nc;
        let piv = self.t[r * nc + j];
        let inv = 1.0 / piv;
        for x in &mut self.t[r * nc..(r + 1) * nc] {
            *x *= inv;
        }
        self.rhs[r] *= inv;
        self.t[r * nc + j] = 1.0;
        let prow: Vec<f64> = self.t[r * nc..(r + 1) * nc].to_vec();
        let prhs = self.rhs[r];
        for i in 0..self.nr {
            if i == r {
                continue;
            }
            let f = self.t[i * nc + j];
            if f != 0.0 {
                let row = &mut self.t[i * nc..(i + 1) * nc];
                for (x, p) in row.iter_mut().zip(&prow) {
                    *x -= f * p;
                }
                row[j] = 0.0;
                self.rhs[i] -= f * prhs;
            }
        }
        let f = cost[j];
        if f != 0.0 {
            for (x, p) in cost.iter_mut().zip(&prow) {
                *x -= f * p;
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
            let j = match (0..nstruct).find(|&j| cost[j] < -TOL) {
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
pub fn lp_max(nz: usize, g: &[Vec<(usize, f64)>], h: &[f64], c: &[f64]) -> LpOut {
    let ns = g.len();
    let nc = ns + nz;
    let sign: Vec<f64> = c.iter().map(|&x| if x < 0.0 { -1.0 } else { 1.0 }).collect();
    let mut tb = Tab { nr: nz, nc, t: vec![0.0; nz * nc], rhs: vec![0.0; nz], basis: (0..nz).map(|i| ns + i).collect() };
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
