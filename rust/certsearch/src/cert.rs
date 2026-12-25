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
