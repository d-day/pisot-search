//! Rounding a float solution to a certificate record, and the judge.
//!
//! The judge is the exact checker of part 1 (`certcheck`), called as a library on one record.  This
//! file is the only place where the search touches the checker.  The search never uses the checker's
//! patterns, rules or constraints to build its model; it hands over a finished record and gets back
//! "accepted" or the reason for the refusal.
use crate::model::{FModel, Sol, CT};
use crate::pat::{Cell, Key};
use rug::{Integer, Rational};
use serde_json::{json, Map, Value};
use std::collections::BTreeMap;

pub const DEN: i64 = 1 << 44;
pub const LDEN: i64 = 1 << 40;

#[derive(Clone, Debug)]
pub struct Cert {
    pub range: [i64; 2],
    pub den: i64,
    pub lden: i64,
    pub lam: BTreeMap<String, i64>,
    pub kap: Option<BTreeMap<String, i64>>,
    pub nu: [i64; 2],
    pub x: Vec<i64>,
    /// level 2: range of A_2, mu2, sg2
    pub l2: Option<([i64; 2], i64, i64)>,
}

fn rnd(z: f64, scale: i64) -> Result<i64, String> {
    let v = (z * scale as f64).round();
    if !v.is_finite() || v.abs() > 9.0e18 {
        return Err("a value of the solution is not a finite number".into());
    }
    Ok(v as i64)
}

/// multipliers on the 2^-40 grid, the point on the 2^-44 grid
pub fn to_cert(fm: &FModel, sol: &Sol, lo: i64, hi: i64) -> Result<Cert, String> {
    let mut lam = BTreeMap::new();
    for (nm, &l) in fm.names.iter().zip(&sol.lam) {
        let v = rnd(l, LDEN)?;
        if v > 0 {
            lam.insert(nm.clone(), v);
        }
    }
    let nu = if sol.nu.len() == 2 { [rnd(sol.nu[0], LDEN)?, rnd(sol.nu[1], LDEN)?] } else { [0, rnd(sol.nu[0], LDEN)?] };
    let x: Result<Vec<i64>, String> = sol.u[..fm.n].iter().map(|&z| rnd(z, DEN)).collect();
    Ok(Cert { range: [lo, hi], den: DEN, lden: LDEN, lam, kap: None, nu, x: x?, l2: None })
}

pub fn to_cert2(fm: &FModel, sol: &Sol, a1: i64, blo: i64, bhi: i64) -> Result<Cert, String> {
    let mut c = to_cert(fm, sol, a1, a1)?;
    c.l2 = Some(([blo, bhi], rnd(sol.lex[0], LDEN)?, rnd(sol.lex[1], LDEN)?));
    Ok(c)
}

/// the fraction with denominator at most `lim` closest to x (as Python's Fraction.limit_denominator)
fn limit_den(x: f64, lim: u64) -> Option<Rational> {
    let r = Rational::from_f64(x)?;
    let lim = Integer::from(lim);
    if *r.denom() <= lim {
        return Some(r);
    }
    let (mut p0, mut q0, mut p1, mut q1) = (Integer::from(0), Integer::from(1), Integer::from(1), Integer::from(0));
    let (mut n, mut d) = (r.numer().clone(), r.denom().clone());
    loop {
        let (a, rem) = n.clone().div_rem_floor(d.clone());
        let q2 = Integer::from(&q0 + Integer::from(&a * &q1));
        if q2 > lim {
            break;
        }
        let p2 = Integer::from(&p0 + Integer::from(&a * &p1));
        p0 = p1;
        q0 = q1;
        p1 = p2;
        q1 = q2;
        n = d;
        d = rem;
    }
    let k = Integer::from(&lim - &q0) / &q1;
    let b1 = Rational::from((Integer::from(&p0 + Integer::from(&k * &p1)), Integer::from(&q0 + Integer::from(&k * &q1))));
    let b2 = Rational::from((p1, q1));
    let d1 = Rational::from(&b1 - &r).abs();
    let d2 = Rational::from(&b2 - &r).abs();
    Some(if d2 <= d1 { b2 } else { b1 })
}

/// Candidate certificates for an empty cell: multipliers of its own inequalities (duals of the start LP),
/// rationalised with growing denominators, with both signs of the equality multipliers.  The caller
/// keeps the first one the judge accepts.
/// Candidates for an emptiness certificate from the dual of the start program.  A candidate is stationary when
/// the multipliers cancel exactly on every free coordinate (the certificate is then a pure identity between
/// points and needs no box); stationary candidates are tried first.  `tf` is the number of free roots of Q
/// among the `n` variables, `chains` the cell's own inequalities lo < hi in certificate order.
pub fn farkas_candidates(n: usize, tf: usize, chains: &[(CT, CT)], fark: &(Vec<f64>, Vec<f64>), lo: i64, hi: i64) -> Vec<Cert> {
    let (kap, nu) = fark;
    let tot: f64 = kap.iter().sum();
    let mut out: Vec<(bool, Cert)> = Vec::new();
    if !(tot > 0.0) {
        return Vec::new();
    }
    for lim in [Some(64u64), Some(4096), Some(1_000_000), None] {
        let fr = |z: f64| -> Option<Rational> {
            match lim {
                Some(l) => limit_den(z, l),
                None => {
                    let v = (z * LDEN as f64).round();
                    if v.is_finite() {
                        Some(Rational::from((v as i64, LDEN)))
                    } else {
                        None
                    }
                }
            }
        };
        let ks: Option<Vec<Rational>> = kap.iter().map(|&k| if k / tot > 1e-12 { fr(k / tot) } else { Some(Rational::new()) }).collect();
        let ns: Option<Vec<Rational>> = nu.iter().map(|&z| fr(z / tot)).collect();
        let (ks, ns) = match (ks, ns) {
            (Some(a), Some(b)) => (a, b),
            _ => continue,
        };
        let mut den = Integer::from(1);
        for q in ks.iter().chain(&ns) {
            den = den.lcm(q.denom());
        }
        let lden = match den.to_i64() {
            Some(d) => d,
            None => continue,
        };
        let scaled = |q: &Rational| -> Option<i64> { Integer::from(q.numer() * Integer::from(&den / q.denom())).to_i64() };
        let kv: Option<Vec<i64>> = ks.iter().map(scaled).collect();
        let nv: Option<Vec<i64>> = ns.iter().map(scaled).collect();
        let (kv, nv) = match (kv, nv) {
            (Some(a), Some(b)) => (a, b),
            _ => continue,
        };
        for sign in [1i64, -1] {
            let kapm: BTreeMap<String, i64> = kv.iter().enumerate().filter(|(_, &k)| k > 0).map(|(i, &k)| (i.to_string(), k)).collect();
            let nu2 = if nv.len() == 1 { [0, sign * nv[0]] } else { [sign * nv[0], sign * nv[1]] };
            let mut g: Vec<i128> = (0..n).map(|i| if i < tf { nu2[0] as i128 } else { nu2[1] as i128 }).collect();
            for (i, &k) in kv.iter().enumerate() {
                if k > 0 {
                    if let Some((l, h)) = chains.get(i) {
                        if let CT::X(v) = *h {
                            g[v] += k as i128;
                        }
                        if let CT::X(v) = *l {
                            g[v] -= k as i128;
                        }
                    }
                }
            }
            let stationary = g.iter().all(|&v| v == 0);
            out.push((stationary, Cert { range: [lo, hi], den: 1, lden, lam: BTreeMap::new(), kap: Some(kapm), nu: nu2, x: vec![0; n], l2: None }));
        }
    }
    out.sort_by_key(|(st, _)| !*st);
    out.into_iter().map(|(_, c)| c).collect()
}

/// What the exact search for multipliers found.
#[derive(Debug)]
pub enum Exact {
    /// no multipliers meet the equations: the cell is not empty, or not provably so (the constants being the floats of the model)
    Infeasible,
    /// the pivot limit was reached
    GaveUp,
    /// a certificate to offer to the judge
    Found(Cert),
}

/// Exact multipliers for an empty cell of one A_1, found by a rational simplex instead of by rounding the float dual.
///
/// `farkas_candidates` rounds the float dual and hopes that the rounded multipliers still cancel on every free coordinate and
/// still give a bound below zero.  When the cell's largest minimal gap is exactly zero, the bound of an exact certificate is zero
/// and any rounding that does not cancel exactly is refused by the judge.  Here the multipliers are looked for among ALL chains
/// of the cell, in exact arithmetic, with the equations the judge's bound needs:
///
///   * every coordinate cancels:  nu(group of v) + the multipliers of the chains that end at v - those that start at v = 0;
///   * every position (a constant end of a chain) cancels: the multipliers of the chains that end at it - those that start at it
///     = 0, because the judge keeps a position as a symbol and charges the width of its enclosure for what does not cancel;
///   * the rest of the bound is not positive:  nu0 b0 + nu1 b1 >= 0 (b0, b1: the equality constants of the model);
///   * the multipliers of the chains add up to 1.
///
/// Positions are told apart by the value of their float; b0 and b1 are the nearest fractions with a denominator below 10^9.
/// "Infeasible" says that no multipliers exist for these equations, which for a zero gap means the cell is not provably empty;
/// it is not a proof that the cell has a point.  Whatever is found is only a candidate: the judge decides.
/// Only for one A_1 (lo == hi) and the two equations of level 1.
pub fn exact_candidates(n: usize, tf: usize, chains: &[(CT, CT)], b: &[f64], lo: i64, hi: i64) -> Exact {
    if lo != hi || b.len() != 2 || chains.is_empty() {
        return Exact::GaveUp;
    }
    let nch = chains.len();
    let (b0, b1) = match (limit_den(b[0], 1_000_000_000), limit_den(b[1], 1_000_000_000)) {
        (Some(x), Some(y)) => (x, y),
        _ => return Exact::GaveUp,
    };
    // columns: the multiplier of every chain, nu0 as a difference of two, nu1 as a difference of two, the slack of the bound
    let (c_nu0p, c_nu0m, c_nu1p, c_nu1m, c_w) = (nch, nch + 1, nch + 2, nch + 3, nch + 4);
    let ncols = nch + 5;
    let mut rows: Vec<Vec<Rational>> = Vec::new();
    let mut rhs: Vec<Rational> = Vec::new();
    for v in 0..n {
        let mut row = vec![Rational::new(); ncols];
        for (i, (l, h)) in chains.iter().enumerate() {
            if let CT::X(w) = *h {
                if w == v {
                    row[i] += 1;
                }
            }
            if let CT::X(w) = *l {
                if w == v {
                    row[i] -= 1;
                }
            }
        }
        let (p, m) = if v < tf { (c_nu0p, c_nu0m) } else { (c_nu1p, c_nu1m) };
        row[p] += 1;
        row[m] -= 1;
        rows.push(row);
        rhs.push(Rational::new());
    }
    let mut seen: Vec<u64> = Vec::new();
    for (l, h) in chains {
        for e in [l, h] {
            if let CT::C(v) = *e {
                if !seen.contains(&v.to_bits()) {
                    seen.push(v.to_bits());
                    let mut row = vec![Rational::new(); ncols];
                    for (i, (l2, h2)) in chains.iter().enumerate() {
                        if let CT::C(w) = *h2 {
                            if w.to_bits() == v.to_bits() {
                                row[i] += 1;
                            }
                        }
                        if let CT::C(w) = *l2 {
                            if w.to_bits() == v.to_bits() {
                                row[i] -= 1;
                            }
                        }
                    }
                    rows.push(row);
                    rhs.push(Rational::new());
                }
            }
        }
    }
    let mut bound = vec![Rational::new(); ncols];
    bound[c_nu0p] = b0.clone();
    bound[c_nu0m] = Rational::from(-&b0);
    bound[c_nu1p] = b1.clone();
    bound[c_nu1m] = Rational::from(-&b1);
    bound[c_w] = Rational::from(-1);
    rows.push(bound);
    rhs.push(Rational::new());
    let mut norm = vec![Rational::new(); ncols];
    for x in norm.iter_mut().take(nch) {
        *x = Rational::from(1);
    }
    rows.push(norm);
    rhs.push(Rational::from(1));
    let x = match phase_one(rows, rhs, ncols, 20_000) {
        Ok(Some(x)) => x,
        Ok(None) => return Exact::Infeasible,
        Err(()) => return Exact::GaveUp,
    };
    let nu0 = Rational::from(&x[c_nu0p] - &x[c_nu0m]);
    let nu1 = Rational::from(&x[c_nu1p] - &x[c_nu1m]);
    let mut den = Integer::from(1);
    for q in x[..nch].iter().chain([&nu0, &nu1]) {
        den = den.lcm(q.denom());
    }
    let lden = match den.to_i64() {
        Some(d) if d > 0 => d,
        _ => return Exact::GaveUp,
    };
    let scaled = |q: &Rational| -> Option<i64> { Integer::from(q.numer() * Integer::from(&den / q.denom())).to_i64() };
    let ks: Option<Vec<i64>> = x[..nch].iter().map(scaled).collect();
    let (ks, n0, n1) = match (ks, scaled(&nu0), scaled(&nu1)) {
        (Some(k), Some(a), Some(c)) => (k, a, c),
        _ => return Exact::GaveUp,
    };
    let kapm: BTreeMap<String, i64> = ks.iter().enumerate().filter(|(_, &k)| k > 0).map(|(i, &k)| (i.to_string(), k)).collect();
    if kapm.is_empty() {
        return Exact::GaveUp;
    }
    Exact::Found(Cert { range: [lo, hi], den: 1, lden, lam: BTreeMap::new(), kap: Some(kapm), nu: [n0, n1], x: vec![0; n], l2: None })
}

/// A point x >= 0 with A x = b by the first phase of the simplex method in exact arithmetic, Bland's rule.
/// Ok(None): no such point.  Err(()): more than `max_pivots` pivots.
fn phase_one(mut a: Vec<Vec<Rational>>, mut b: Vec<Rational>, ncols: usize, max_pivots: usize) -> Result<Option<Vec<Rational>>, ()> {
    let nr = a.len();
    for i in 0..nr {
        if b[i] < 0 {
            for x in a[i].iter_mut() {
                *x = Rational::from(-&*x);
            }
            b[i] = Rational::from(-&b[i]);
        }
    }
    // tableau: columns 0..ncols the variables, ncols..ncols+nr the artificial ones, then the right-hand side
    let width = ncols + nr + 1;
    let mut t: Vec<Vec<Rational>> = (0..nr)
        .map(|i| {
            let mut row = a[i].clone();
            row.extend((0..nr).map(|j| Rational::from(if i == j { 1 } else { 0 })));
            row.push(b[i].clone());
            row
        })
        .collect();
    let mut basis: Vec<usize> = (0..nr).map(|i| ncols + i).collect();
    for _ in 0..max_pivots {
        // reduced cost of column j: -(sum of the rows whose basic variable is artificial)
        let mut enter = None;
        for j in 0..ncols + nr {
            if basis.contains(&j) {
                continue;
            }
            let mut r = Rational::new();
            for i in 0..nr {
                if basis[i] >= ncols {
                    r -= &t[i][j];
                }
            }
            let cj = if j >= ncols { 1 } else { 0 };
            r += cj;
            if r < 0 {
                enter = Some(j);
                break;
            }
        }
        let j = match enter {
            Some(j) => j,
            None => {
                let mut infeas = Rational::new();
                for i in 0..nr {
                    if basis[i] >= ncols {
                        infeas += &t[i][width - 1];
                    }
                }
                if infeas != 0 {
                    return Ok(None);
                }
                let mut x = vec![Rational::new(); ncols];
                for i in 0..nr {
                    if basis[i] < ncols {
                        x[basis[i]] = t[i][width - 1].clone();
                    }
                }
                return Ok(Some(x));
            }
        };
        let mut leave: Option<(usize, Rational)> = None;
        for i in 0..nr {
            if t[i][j] > 0 {
                let ratio = Rational::from(&t[i][width - 1] / &t[i][j]);
                let better = match &leave {
                    None => true,
                    Some((li, lr)) => ratio < *lr || (ratio == *lr && basis[i] < basis[*li]),
                };
                if better {
                    leave = Some((i, ratio));
                }
            }
        }
        let r = match leave {
            Some((r, _)) => r,
            None => return Ok(None),
        };
        let piv = t[r][j].clone();
        for x in t[r].iter_mut() {
            *x /= &piv;
        }
        for i in 0..nr {
            if i != r && t[i][j] != 0 {
                let f = t[i][j].clone();
                for k in 0..width {
                    let d = Rational::from(&f * &t[r][k]);
                    t[i][k] -= d;
                }
            }
        }
        basis[r] = j;
    }
    Err(())
}

#[cfg(test)]
mod exact_tests {
    use super::*;

    fn found(e: Exact) -> Cert {
        match e {
            Exact::Found(c) => c,
            other => panic!("expected a certificate, got {:?}", other),
        }
    }

    #[test]
    fn two_opposite_chains_give_the_exact_halves() {
        // x0 < x1 and x1 < x0: empty, with the multipliers 1/2 and 1/2
        let chains = vec![(CT::X(0), CT::X(1)), (CT::X(1), CT::X(0))];
        let c = found(exact_candidates(2, 2, &chains, &[0.0, 0.0], 7, 7));
        assert_eq!(c.lden, 2);
        assert_eq!((c.kap.as_ref().unwrap().get("0"), c.kap.as_ref().unwrap().get("1")), (Some(&1), Some(&1)));
        assert_eq!((c.nu[0], c.range), (0, [7, 7]));
    }

    #[test]
    fn a_position_must_cancel_between_two_chains() {
        let chains = vec![(CT::X(0), CT::C(0.5)), (CT::C(0.5), CT::X(0))];
        let c = found(exact_candidates(1, 1, &chains, &[0.0, 0.0], 3, 3));
        assert_eq!((c.lden, c.kap.as_ref().unwrap().len()), (2, 2));
    }

    #[test]
    fn a_position_that_cannot_cancel_is_infeasible() {
        // x0 < 1/2 alone: the position 1/2 keeps the coefficient of the chain, whatever it is
        let chains = vec![(CT::X(0), CT::C(0.5))];
        assert!(matches!(exact_candidates(1, 1, &chains, &[1.0, 0.0], 3, 3), Exact::Infeasible));
    }

    #[test]
    fn the_multipliers_are_looked_for_among_all_chains() {
        // the chain x0 < 0.3 is useless; x0 < x1 and x1 < x0 are not, whatever a float dual would have used
        let chains = vec![(CT::X(0), CT::C(0.3)), (CT::X(0), CT::X(1)), (CT::X(1), CT::X(0))];
        let c = found(exact_candidates(2, 2, &chains, &[0.0, 0.0], 5, 5));
        let k = c.kap.as_ref().unwrap();
        assert_eq!((k.get("0"), k.get("1"), k.get("2")), (None, Some(&1), Some(&1)));
    }

    #[test]
    fn the_bound_must_not_be_positive() {
        // x0 < x1, x1 < x0 forces nu0 = 0; with b0 = 1 the bound nu0 b0 + nu1 b1 >= 0 is still met by nu1 = 0
        let chains = vec![(CT::X(0), CT::X(1)), (CT::X(1), CT::X(0))];
        assert!(matches!(exact_candidates(2, 2, &chains, &[1.0, 0.0], 7, 7), Exact::Found(_)));
    }

    #[test]
    fn an_interval_of_a_1_is_not_handled() {
        let chains = vec![(CT::X(0), CT::X(1)), (CT::X(1), CT::X(0))];
        assert!(matches!(exact_candidates(2, 2, &chains, &[0.0, 0.0], 7, 8), Exact::GaveUp));
    }

    #[test]
    fn the_simplex_finds_a_point_and_knows_when_there_is_none() {
        let r = |v: i64| Rational::from(v);
        // x + y = 2, x - y = 0  ->  x = y = 1
        let sol = phase_one(vec![vec![r(1), r(1)], vec![r(1), r(-1)]], vec![r(2), r(0)], 2, 100).unwrap().unwrap();
        assert_eq!((sol[0].clone(), sol[1].clone()), (r(1), r(1)));
        // x + y = -1 has no x, y >= 0
        assert_eq!(phase_one(vec![vec![r(1), r(1)]], vec![r(-1)], 2, 100), Ok(None));
    }
}

pub fn key_json(key: &Key) -> Value {
    json!([
        key.gst.iter().map(|(k, v)| json!([k, v])).collect::<Vec<_>>(),
        key.cuts.iter().map(|p| p.name()).collect::<Vec<_>>(),
        key.counts,
        key.wpos.iter().map(|(k, v)| json!([k, v])).collect::<Vec<_>>()
    ])
}

fn base(cell: &Cell, cls: (u8, u8), key: &Key) -> Map<String, Value> {
    let mut m = Map::new();
    m.insert("t".into(), json!(cell.t));
    m.insert("case".into(), json!(cell.case));
    m.insert("L".into(), json!(cell.l));
    m.insert("mask".into(), json!(cell.mask));
    m.insert("cls".into(), json!([cls.0, cls.1]));
    m.insert("gst".into(), json!(key.gst));
    m.insert("cuts".into(), json!(key.cuts.iter().map(|p| p.name()).collect::<Vec<_>>()));
    m.insert("counts".into(), json!(key.counts));
    m.insert("wpos".into(), json!(key.wpos));
    m
}

pub fn cert_fields(m: &mut Map<String, Value>, c: &Cert) {
    m.insert("den".into(), json!(c.den));
    m.insert("lden".into(), json!(c.lden));
    m.insert("lam".into(), json!(c.lam));
    if let Some(k) = &c.kap {
        m.insert("kap".into(), json!(k));
    }
    m.insert("nu".into(), json!(c.nu));
    m.insert("x".into(), json!(c.x));
}

pub fn leaf_json(cell: &Cell, cls: (u8, u8), key: &Key, c: &Cert) -> Value {
    let mut m = base(cell, cls, key);
    m.insert("type".into(), json!(if c.l2.is_some() { "leaf2" } else { "leaf" }));
    m.insert("range".into(), json!(c.range));
    cert_fields(&mut m, c);
    if let Some((a2, mu2, sg2)) = c.l2 {
        m.insert("a2".into(), json!(a2));
        m.insert("mu2".into(), json!(mu2));
        m.insert("sg2".into(), json!(sg2));
    }
    Value::Object(m)
}

pub fn split_json(cell: &Cell, cls: (u8, u8), key: &Key, by: &(String, String)) -> Value {
    let mut m = Map::new();
    m.insert("type".into(), json!("split"));
    m.extend(base(cell, cls, key));
    m.insert("by".into(), json!([by.0, by.1]));
    Value::Object(m)
}

fn guarded<F: FnOnce() -> Result<f64, String>>(f: F) -> Result<f64, String> {
    match std::panic::catch_unwind(std::panic::AssertUnwindSafe(f)) {
        Ok(r) => r,
        Err(_) => Err("the checker panicked on this record".into()),
    }
}

/// The exact check of one root-mode certificate by the checker of part 1.  Ok(proved bound).
/// CERTSEARCH_JUDGE=exact: skip the fast path of the judge (for comparisons)
#[cfg(feature = "fast-judge")]
fn exact_only() -> bool {
    static E: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
    *E.get_or_init(|| std::env::var("CERTSEARCH_JUDGE").map(|v| v == "exact").unwrap_or(false))
}

pub fn judge_root(cell: &Cell, cls: (u8, u8), key: &Key, c: &Cert) -> Result<f64, String> {
    assert!(cell.k == certcheck::rootmode::TRACE_K, "the exact judge knows the trace of the search only");
    guarded(|| {
        let jc = certcheck::rootmode::Cell::new(cell.t as i64, &cell.case, cell.l, cell.mask as i64)?;
        let jp = certcheck::rootmode::Pat {
            cls: [cls.0, cls.1],
            gst: key.gst.clone(),
            cuts: key.cuts.iter().map(|p| p.name()).collect(),
            counts: key.counts.clone(),
            wpos: key.wpos.clone(),
        };
        let jcert = certcheck::rootmode::Cert { range: c.range, den: c.den, lden: c.lden, lam: &c.lam, kap: c.kap.as_ref(), nu: c.nu, x: &c.x, l2: c.l2 };
        #[cfg(feature = "fast-judge")]
        if !exact_only() {
            if let Some((b, _)) = certcheck::fast::check_leaf_fast(&jc, &jp, &jcert) {
                return Ok(b);
            }
        }
        certcheck::rootmode::check_leaf(&jc, &jp, &jcert).map(|b| b.to_f64())
    })
}

/// The exact check of one leaf-mode certificate (Q known).
pub struct QJudge {
    qi: Result<certcheck::leafmode::QInfo, String>,
}
impl QJudge {
    pub fn new(t: usize, case: &str, l: i64, q: &[i64], k: i64) -> QJudge {
        assert!(k == certcheck::rootmode::TRACE_K, "the exact judge knows the trace of the search only");
        let qi = match std::panic::catch_unwind(|| certcheck::leafmode::QInfo::new(t as i64, case, l, q)) {
            Ok(r) => r,
            Err(_) => Err("the checker panicked on this Q".into()),
        };
        QJudge { qi }
    }
    pub fn check(&self, gst: &BTreeMap<String, String>, wpos: &BTreeMap<String, u32>, c: &Cert) -> Result<f64, String> {
        let qi = self.qi.as_ref().map_err(|e| e.clone())?;
        guarded(|| {
            let jp = certcheck::leafmode::QPat { gst: gst.clone(), wpos: wpos.clone() };
            let jcert = certcheck::leafmode::QCert { den: c.den, lden: c.lden, lam: &c.lam, kap: c.kap.as_ref(), nu: c.nu, x: &c.x };
            #[cfg(feature = "fast-judge")]
            if !exact_only() {
                if let Some((b, _)) = certcheck::fast::check_qleaf_fast(qi, &jp, &jcert) {
                    return Ok(b);
                }
            }
            certcheck::leafmode::check_qleaf(qi, &jp, &jcert).map(|b| b.to_f64())
        })
    }
}
