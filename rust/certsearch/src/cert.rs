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

/// Exact candidates for an empty cell of one A_1: the multipliers are solved, not rounded.
///
/// `farkas_candidates` rounds the float dual and hopes that the rounded multipliers still cancel on every free
/// coordinate and still give a bound below zero.  When the largest minimal gap of the cell is exactly zero the
/// bound of an exact certificate is exactly zero, and any rounding that does not cancel exactly puts it above
/// zero, so the judge refuses every candidate.  Here the support of the float dual (the chains it uses) is kept
/// and the multipliers on it are the exact rational solution of the equations that the certificate must meet:
///
///   * every coordinate cancels:  nu(group of v) + sum of the multipliers of the chains that end at v
///     - sum of those that start at v = 0;
///   * every position that the chains name cancels: the multipliers of the chains that end at it minus those that start at it
///     are 0 (the judge keeps a position as a symbol, so a position that does not cancel costs the width of its enclosure);
///   * the rest of the bound is zero:  nu0 b0 + nu1 b1 = 0  (a second variant leaves this equation out and lets the judge decide);
///   * the multipliers of the chains add up to 1.
///
/// Positions are told apart by the value of their float; b0, b1 are the floats of the model turned into the nearest fraction with a
/// denominator below 10^9.
/// Whatever this returns is only a candidate: the judge decides.  Free unknowns of the system are taken from the
/// float dual, rounded to denominators up to 4096.  Only for one A_1 (lo == hi) and the two equations of level 1.
pub fn exact_candidates(n: usize, tf: usize, chains: &[(CT, CT)], b: &[f64], fark: &(Vec<f64>, Vec<f64>), lo: i64, hi: i64) -> Vec<Cert> {
    let (kap, nu) = fark;
    let tot: f64 = kap.iter().sum();
    if lo != hi || nu.len() != 2 || b.len() != 2 || !(tot > 0.0) || kap.len() > chains.len() {
        return Vec::new();
    }
    let support: Vec<usize> = (0..kap.len()).filter(|&i| kap[i] / tot > 1e-12).collect();
    let m = support.len() + 2;
    let constant = |c: &CT| -> Option<Rational> {
        match *c {
            CT::X(_) => Some(Rational::new()),
            CT::C(v) => limit_den(v, 1_000_000_000),
        }
    };
    let (b0, b1) = match (limit_den(b[0], 1_000_000_000), limit_den(b[1], 1_000_000_000)) {
        (Some(x), Some(y)) => (x, y),
        _ => return Vec::new(),
    };
    // the rows of the system, each with m coefficients and a right-hand side
    let mut stat: Vec<Vec<Rational>> = Vec::new();
    for v in 0..n {
        let mut row = vec![Rational::new(); m + 1];
        for (j, &i) in support.iter().enumerate() {
            let (l, h) = &chains[i];
            if let CT::X(w) = *h {
                if w == v {
                    row[j] += 1;
                }
            }
            if let CT::X(w) = *l {
                if w == v {
                    row[j] -= 1;
                }
            }
        }
        row[support.len() + if v < tf { 0 } else { 1 }] += 1;
        stat.push(row);
    }
    let mut obj = vec![Rational::new(); m + 1];
    for (j, &i) in support.iter().enumerate() {
        let (l, h) = &chains[i];
        match (constant(h), constant(l)) {
            (Some(ch), Some(cl)) => obj[j] = Rational::from(&ch - &cl),
            _ => return Vec::new(),
        }
    }
    obj[support.len()] = Rational::from(-&b0);
    obj[support.len() + 1] = Rational::from(-&b1);
    // one row for every position (value of a constant end) that the support names
    let mut pos_rows: Vec<Vec<Rational>> = Vec::new();
    {
        let mut seen: Vec<u64> = Vec::new();
        for &i in &support {
            for e in [&chains[i].0, &chains[i].1] {
                if let CT::C(v) = *e {
                    if !seen.contains(&v.to_bits()) {
                        seen.push(v.to_bits());
                        let mut row = vec![Rational::new(); m + 1];
                        for (j, &i2) in support.iter().enumerate() {
                            if let CT::C(w) = chains[i2].1 {
                                if w.to_bits() == v.to_bits() {
                                    row[j] += 1;
                                }
                            }
                            if let CT::C(w) = chains[i2].0 {
                                if w.to_bits() == v.to_bits() {
                                    row[j] -= 1;
                                }
                            }
                        }
                        pos_rows.push(row);
                    }
                }
            }
        }
    }
    let mut bnd = vec![Rational::new(); m + 1];
    bnd[support.len()] = Rational::from(-&b0);
    bnd[support.len() + 1] = Rational::from(-&b1);
    let mut norm = vec![Rational::new(); m + 1];
    for j in 0..support.len() {
        norm[j] = Rational::from(1);
    }
    norm[m] = Rational::from(1);
    let mut out: Vec<Cert> = Vec::new();
    for with_bound in [true, false] {
        let mut rows = stat.clone();
        rows.extend(pos_rows.iter().cloned());
        if with_bound {
            rows.push(bnd.clone());
        }
        rows.push(norm.clone());
        let sol = match reduce(rows, m) {
            Some(r) => r,
            None => {
                crate::model::prof::add(&crate::model::prof::EXACT_NOSOL, 1);
                continue;
            }
        };
        let free: Vec<usize> = (0..m).filter(|c| !sol.pivots.contains(c)).collect();
        let nu_free = free.iter().any(|&c| c >= support.len());
        for sign in if nu_free { vec![1i64, -1] } else { vec![1i64] } {
            let mut val = vec![Rational::new(); m];
            for &c in &free {
                let z = if c < support.len() { kap[support[c]] / tot } else { sign as f64 * nu[c - support.len()] / tot };
                match limit_den(z, 4096) {
                    Some(q) => val[c] = q,
                    None => return out,
                }
            }
            for (r, &c) in sol.pivots.iter().enumerate() {
                let mut v = sol.rows[r][m].clone();
                for &f in &free {
                    v -= Rational::from(&sol.rows[r][f] * &val[f]);
                }
                val[c] = v;
            }
            if val[..support.len()].iter().any(|q| *q < 0) {
                crate::model::prof::add(&crate::model::prof::EXACT_NEG, 1);
                continue;
            }
            let mut bound = Rational::new();
            for j in 0..m {
                bound += Rational::from(&obj[j] * &val[j]);
            }
            crate::model::prof::EXACT_BOUND.store(bound.to_f64().to_bits(), std::sync::atomic::Ordering::Relaxed);
            crate::model::prof::add(if with_bound { &crate::model::prof::EXACT_WITH } else { &crate::model::prof::EXACT_WITHOUT }, 1);
            let mut den = Integer::from(1);
            for q in &val {
                den = den.lcm(q.denom());
            }
            let lden = match den.to_i64() {
                Some(d) if d > 0 => d,
                _ => continue,
            };
            let scaled = |q: &Rational| -> Option<i64> { Integer::from(q.numer() * Integer::from(&den / q.denom())).to_i64() };
            let ints: Option<Vec<i64>> = val.iter().map(scaled).collect();
            let ints = match ints {
                Some(v) => v,
                None => continue,
            };
            let kapm: BTreeMap<String, i64> = support.iter().enumerate().filter(|(j, _)| ints[*j] > 0).map(|(j, &i)| (i.to_string(), ints[j])).collect();
            if kapm.is_empty() {
                continue;
            }
            let nu2 = [ints[support.len()], ints[support.len() + 1]];
            let cert = Cert { range: [lo, hi], den: 1, lden, lam: BTreeMap::new(), kap: Some(kapm), nu: nu2, x: vec![0; n], l2: None };
            if !out.iter().any(|c| c.lden == cert.lden && c.nu == cert.nu && c.kap == cert.kap) {
                out.push(cert);
            }
        }
    }
    out
}

/// Row-reduced system: the rows in reduced echelon form (the zero rows dropped) and the pivot column of each.
struct Reduced {
    rows: Vec<Vec<Rational>>,
    pivots: Vec<usize>,
}

/// Exact Gauss-Jordan elimination of rows of m coefficients and a right-hand side; None if the system has no solution.
fn reduce(mut rows: Vec<Vec<Rational>>, m: usize) -> Option<Reduced> {
    let mut pivots: Vec<usize> = Vec::new();
    let mut r = 0;
    for c in 0..m {
        let p = match (r..rows.len()).find(|&i| rows[i][c].cmp0() != std::cmp::Ordering::Equal) {
            Some(p) => p,
            None => continue,
        };
        rows.swap(r, p);
        let piv = rows[r][c].clone();
        for x in rows[r].iter_mut() {
            *x /= &piv;
        }
        for i in 0..rows.len() {
            if i != r && rows[i][c].cmp0() != std::cmp::Ordering::Equal {
                let f = rows[i][c].clone();
                for k in 0..=m {
                    let d = Rational::from(&f * &rows[r][k]);
                    rows[i][k] -= d;
                }
            }
        }
        pivots.push(c);
        r += 1;
    }
    if rows[r..].iter().any(|row| row[m].cmp0() != std::cmp::Ordering::Equal) {
        return None;
    }
    rows.truncate(r);
    Some(Reduced { rows, pivots })
}

#[cfg(test)]
mod exact_tests {
    use super::*;

    #[test]
    fn noisy_multipliers_of_two_opposite_chains_become_exact_halves() {
        // x0 < x1 and x1 < x0: empty, with the multipliers 1/2 and 1/2; the float dual is off by 1e-7
        let chains = vec![(CT::X(0), CT::X(1)), (CT::X(1), CT::X(0))];
        let fark = (vec![0.5000001, 0.4999999], vec![0.0, 0.0]);
        let cs = exact_candidates(2, 2, &chains, &[0.0, 0.0], &fark, 7, 7);
        assert!(!cs.is_empty());
        let c = &cs[0];
        assert_eq!(c.lden, 2);
        assert_eq!(c.kap.as_ref().unwrap().get("0"), Some(&1));
        assert_eq!(c.kap.as_ref().unwrap().get("1"), Some(&1));
        assert_eq!(c.nu[0], 0);
        assert_eq!(c.range, [7, 7]);
    }

    #[test]
    fn a_bound_of_zero_with_constants_fixes_the_multipliers() {
        // x0 < 1/2 and 1/2 < x0: the bound is zero only for equal multipliers; the float dual is off by 1e-7
        let chains = vec![(CT::X(0), CT::C(0.5)), (CT::C(0.5), CT::X(0))];
        let fark = (vec![0.4999999, 0.5000001], vec![0.0, 0.0]);
        let cs = exact_candidates(1, 1, &chains, &[0.0, 0.0], &fark, 3, 3);
        assert!(!cs.is_empty());
        for c in &cs {
            let k = c.kap.as_ref().unwrap();
            assert_eq!((c.lden, k.get("0"), k.get("1"), c.nu[0]), (2, Some(&1), Some(&1), 0));
        }
    }

    #[test]
    fn a_position_that_does_not_cancel_gives_no_candidate() {
        // x0 < 1/2 alone: the position 1/2 would be left with the coefficient k, which the judge pays for with an enclosure
        let chains = vec![(CT::X(0), CT::C(0.5))];
        let fark = (vec![1.0], vec![0.0, 0.0]);
        assert!(exact_candidates(1, 1, &chains, &[1.0, 0.0], &fark, 3, 3).is_empty());
    }

    #[test]
    fn the_bound_equation_on_the_equality_constants_picks_the_variant() {
        // nu0 b0 = 0 with b0 = 1 forces nu0 = 0; the stationarity x0 < x1, x1 < x0 allows it. With b0 = 1 the first variant still
        // gives the halves, and no multiplier on the equality
        let chains = vec![(CT::X(0), CT::X(1)), (CT::X(1), CT::X(0))];
        let fark = (vec![0.5, 0.5], vec![0.0, 0.0]);
        let cs = exact_candidates(2, 2, &chains, &[1.0, 0.0], &fark, 7, 7);
        assert!(!cs.is_empty());
        assert!(cs.iter().all(|c| c.nu[0] == 0));
    }

    #[test]
    fn an_interval_of_a_1_is_not_handled() {
        let chains = vec![(CT::X(0), CT::X(1)), (CT::X(1), CT::X(0))];
        let fark = (vec![0.5, 0.5], vec![0.0, 0.0]);
        assert!(exact_candidates(2, 2, &chains, &[0.0, 0.0], &fark, 7, 8).is_empty());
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
