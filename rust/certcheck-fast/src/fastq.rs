//! Fast root isolation for the polynomials Q of leaf mode, with the same result as `num::isolate_0_4`.
//!
//! isolate_0_4 bisects dyadic intervals, starting from (0, 4], until each holds one root, then halves each
//! such interval, keeping the sign change, until it is 4 * 2^-ENC = 2^-G wide (G = ENC - 2).  When the roots
//! are irrational and no two lie in one aligned cell [k 2^-G, (k+1) 2^-G], its result is, for every root,
//! the aligned cell that contains it, with
//! the sign of the polynomial at the lower end.  (Each bisection interval is aligned; the cell of a root
//! holds no other root, so the tree reaches a single-root interval at a level <= ENC; halving keeps the
//! half with the sign change, which is the half that contains the root.)
//!
//! Here the roots are found numerically (Aberth in binary64, Newton in 192-bit fixed point), and the claim
//! is then proved exactly: deg(p) pairwise different cells inside [0, 4], each with non-zero values of
//! opposite signs at its two ends (exact integer evaluation).  That proves deg(p) roots, one in the open
//! interior of each cell, so all roots are real, simple, in (0, 4), none at a cell end, and the cells are
//! those of isolate_0_4.  If anything does not verify, None: the caller runs isolate_0_4.
use crate::num::*;
use rug::{Assign, Integer, Rational};

/// p(y / 2^e) * 2^(e deg), exactly (Horner with shifts instead of powers of the denominator)
fn eval_pow2(c: &[Integer], y: &Integer, e: u32) -> Integer {
    let mut acc = c[0].clone();
    for (j, cj) in c.iter().enumerate().skip(1) {
        acc *= y;
        acc += Integer::from(cj << (e * j as u32));
    }
    acc
}

/// Aberth-Ehrlich iteration on the real line (all roots of Q are real when Q is accepted): real starts stay
/// real.  None if it does not settle; then the complex iteration runs.
fn aberth_real(cf: &[f64]) -> Option<Vec<f64>> {
    let d = cf.len() - 1;
    let mut z: Vec<f64> = (0..d).map(|k| 2.0 - 2.0 * (std::f64::consts::PI * (k as f64 + 0.5) / d as f64).cos()).collect();
    let mut prev = f64::INFINITY;
    for _ in 0..80 {
        let mut maxw: f64 = 0.0;
        for k in 0..d {
            let x = z[k];
            let mut p = cf[0];
            let mut dp = 0.0;
            for &a in &cf[1..] {
                dp = dp * x + p;
                p = p * x + a;
            }
            if dp == 0.0 {
                return None;
            }
            let nw = p / dp;
            let mut s = 0.0;
            for j in 0..d {
                if j != k {
                    s += 1.0 / (x - z[j]);
                }
            }
            let w = nw / (1.0 - nw * s);
            if !w.is_finite() {
                return None;
            }
            z[k] = x - w;
            maxw = maxw.max(w.abs());
        }
        // binary64 evaluation noise limits the accuracy to roughly 1e-9; stop once the steps stall there
        if maxw < 1e-11 || (maxw < 1e-6 && maxw > 0.25 * prev) {
            z.sort_by(|a, b| a.partial_cmp(b).unwrap());
            return Some(z);
        }
        prev = maxw;
    }
    None
}

/// approximate roots by the Aberth-Ehrlich iteration (binary64); None if it does not settle on real roots
fn aberth(c: &[Integer]) -> Option<Vec<f64>> {
    let d = c.len() - 1;
    let cf: Vec<f64> = c.iter().map(|v| v.to_f64()).collect();
    if cf.iter().any(|v| !v.is_finite()) || cf[0] == 0.0 {
        return None;
    }
    if let Some(r) = aberth_real(&cf) {
        return Some(r);
    }
    let mut z: Vec<(f64, f64)> = (0..d)
        .map(|k| {
            let th = 2.0 * std::f64::consts::PI * k as f64 / d as f64 + 0.4;
            (2.0 + 2.1 * th.cos(), 2.1 * th.sin())
        })
        .collect();
    let cmul = |a: (f64, f64), b: (f64, f64)| (a.0 * b.0 - a.1 * b.1, a.0 * b.1 + a.1 * b.0);
    let cdiv = |a: (f64, f64), b: (f64, f64)| {
        let n = b.0 * b.0 + b.1 * b.1;
        ((a.0 * b.0 + a.1 * b.1) / n, (a.1 * b.0 - a.0 * b.1) / n)
    };
    for it in 0..200 {
        let mut maxw: f64 = 0.0;
        for k in 0..d {
            let x = z[k];
            let mut p = (cf[0], 0.0);
            let mut dp = (0.0, 0.0);
            for &a in &cf[1..] {
                dp = cmul(dp, x);
                dp.0 += p.0;
                dp.1 += p.1;
                p = cmul(p, x);
                p.0 += a;
            }
            if dp.0 == 0.0 && dp.1 == 0.0 {
                continue;
            }
            let nw = cdiv(p, dp);
            let mut s = (0.0, 0.0);
            for j in 0..d {
                if j != k {
                    let r = cdiv((1.0, 0.0), (x.0 - z[j].0, x.1 - z[j].1));
                    s.0 += r.0;
                    s.1 += r.1;
                }
            }
            let ns = cmul(nw, s);
            let w = cdiv(nw, (1.0 - ns.0, -ns.1));
            if !(w.0.is_finite() && w.1.is_finite()) {
                return None;
            }
            z[k] = (x.0 - w.0, x.1 - w.1);
            maxw = maxw.max((w.0 * w.0 + w.1 * w.1).sqrt());
        }
        // a start good to ~1e-8 is enough: Newton in fixed point and the exact check do the rest
        if maxw < 1e-10 || (it > 60 && maxw < 1e-6) {
            let mut r: Vec<f64> = z.iter().map(|v| v.0).collect();
            r.sort_by(|a, b| a.partial_cmp(b).unwrap());
            return Some(r);
        }
    }
    None
}

const F: u32 = 192;
/// the cells of isolate_0_4 are 4 * 2^-ENC = 2^-G wide
const G: u32 = ENC - 2;

/// Newton steps in fixed point 2^-F from x; returns the last iterate
fn newton(c: &[Integer], cs: &[Integer], x: &mut Integer, steps: usize) -> Option<()> {
    for _ in 0..steps {
        // p and p' by Horner (rounding errors are harmless: the result is verified exactly afterwards)
        let mut p = cs[0].clone();
        let mut dp = Integer::new();
        for cj in &cs[1..] {
            dp *= &*x;
            dp >>= F;
            dp += &p;
            p *= &*x;
            p >>= F;
            p += cj;
        }
        if dp.is_zero() {
            return None;
        }
        p <<= F;
        p /= &dp;
        *x -= p;
    }
    let _ = c;
    Some(())
}

/// sign of p(y / 2^G), from the coefficients pre-shifted by cg[j] = c[j] << (G j)
fn sgn_at(cg: &[Integer], y: &Integer, acc: &mut Integer) -> i32 {
    acc.assign(&cg[0]);
    for cj in &cg[1..] {
        *acc *= y;
        *acc += cj;
    }
    sgn(acc)
}

/// The result of isolate_0_4(c), or None (then the caller runs isolate_0_4).
///
/// Besides cells, a root may be an exact dyadic rational m/2^j (j <= 8 <= G), proved by p(m/2^j) = 0.
/// isolate_0_4 returns such a root as the exact point [r, r] (sign 0): the bisection reaches r either as
/// the right end of a leaf interval or as a midpoint at a level <= G + 2 = ENC.  The proof that the list is
/// complete is the same as for cells: d items, pairwise disjoint (each exact root lies outside the closed
/// cells and differs from the other exact roots), each holding a root.
pub fn isolate_fast(c: &[Integer]) -> Option<Vec<Iso>> {
    let d = c.len() - 1;
    if d == 0 || c[0].is_zero() {
        return None;
    }
    let approx = aberth(c)?;
    let cs: Vec<Integer> = c.iter().map(|v| Integer::from(v << F)).collect();
    let cg: Vec<Integer> = c.iter().enumerate().map(|(j, v)| Integer::from(v << (G * j as u32))).collect();
    let top = Integer::from(4) << G;
    let mut acc = Integer::new();
    let mut cells: Vec<(Integer, i32)> = Vec::with_capacity(d);
    let mut exact: Vec<(Integer, u32)> = Vec::new();
    for r in approx {
        if !(r > -0.5 && r < 4.5) {
            return None;
        }
        // an exact dyadic root m/2^8 (for example 2 when x - 2 divides Q)
        let m8 = (r * 256.0).round();
        if (r * 256.0 - m8).abs() < 1e-4 && m8 > 0.0 && m8 < 1024.0 {
            let m = Integer::from(m8 as i64);
            if eval_pow2(c, &m, 8).is_zero() {
                exact.push((m, 8));
                continue;
            }
        }
        let mut x = Integer::from_f64((r * 2f64.powi(52)).round())? << (F - 52);
        newton(c, &cs, &mut x, 2)?;
        let mut ok = None;
        for _ in 0..6 {
            let k = Integer::from(&x >> (F - G));
            if k >= 0 && Integer::from(&k + 1u32) <= top {
                let sa = sgn_at(&cg, &k, &mut acc);
                let sb = sgn_at(&cg, &Integer::from(&k + 1u32), &mut acc);
                if sa != 0 && sb != 0 && sa != sb {
                    ok = Some((k, sa));
                    break;
                }
            }
            newton(c, &cs, &mut x, 1)?;
        }
        cells.push(ok?);
    }
    cells.sort_by(|a, b| a.0.cmp(&b.0));
    for w in cells.windows(2) {
        if w[0].0 == w[1].0 {
            return None;
        }
    }
    let den = Integer::from(1) << G;
    let mut out: Vec<Iso> = cells
        .into_iter()
        .map(|(k, sa)| {
            let k1 = Integer::from(&k + 1u32);
            Iso { lo: Rational::from((k, den.clone())), hi: Rational::from((k1, den.clone())), sign_lo: sa }
        })
        .collect();
    if !exact.is_empty() {
        let mut ex: Vec<Rational> = exact.into_iter().map(|(m, j)| Rational::from((m, Integer::from(1) << j))).collect();
        ex.sort();
        for w in ex.windows(2) {
            if w[0] == w[1] {
                return None;
            }
        }
        for v in &ex {
            if *v <= 0 || *v >= 4 || out.iter().any(|iv| iv.lo <= *v && *v <= iv.hi) {
                return None;
            }
        }
        out.extend(ex.into_iter().map(|v| Iso { lo: v.clone(), hi: v, sign_lo: 0 }));
        out.sort_by(|x, y| x.lo.cmp(&y.lo));
    }
    Some(out)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn real_q() {
        let dir = match std::env::var("QDIR") {
            Ok(d) => d,
            Err(_) => return,
        };
        let mut qs: Vec<Vec<i64>> = Vec::new();
        let mut seen = std::collections::HashSet::new();
        for e in std::fs::read_dir(&dir).unwrap() {
            let p = e.unwrap().path();
            let s = std::fs::read_to_string(&p).unwrap();
            for l in s.lines() {
                if let Some(i) = l.find("\"Q\":[") {
                    let r = &l[i + 5..];
                    let j = r.find(']').unwrap();
                    let q: Vec<i64> = r[..j].split(',').map(|x| x.trim().parse().unwrap()).collect();
                    if seen.insert(q.clone()) {
                        qs.push(q);
                    }
                }
            }
        }
        let (mut ok, mut none, mut bad) = (0, 0, 0);
        let (mut tf, mut te, mut ta, mut tr, mut nreal) = (0u128, 0u128, 0u128, 0u128, 0usize);
        let mut bydeg: std::collections::BTreeMap<usize, (usize, u128)> = Default::default();
        for q in &qs {
            let c = ints(q);
            let t = std::time::Instant::now();
            let a = aberth(&c);
            ta += t.elapsed().as_nanos();
            let cf: Vec<f64> = c.iter().map(|v| v.to_f64()).collect();
            let t = std::time::Instant::now();
            if aberth_real(&cf).is_some() { nreal += 1; }
            tr += t.elapsed().as_nanos();
            let t = std::time::Instant::now();
            let f = isolate_fast(&c);
            tf += t.elapsed().as_nanos();
            let t = std::time::Instant::now();
            let e = if std::env::var("NOEXACT").is_ok() { match &f { Some(v) => Ok(v.clone()), None => Err(String::new()) } } else { isolate_0_4(&c) };
            te += t.elapsed().as_nanos();
            bydeg.entry(q.len() - 1).or_insert((0usize, 0u128)).0 += 1;
            match f {
                Some(f) => {
                    if format!("{:?}", Ok::<_, String>(f.clone())) == format!("{:?}", e) {
                        ok += 1
                    } else {
                        bad += 1;
                        if bad < 2 {
                            let e = e.unwrap();
                            for (a, b) in f.iter().zip(e.iter()) {
                                eprintln!("fast lo {} hi {} s {}\nexact lo {} hi {} s {}", a.lo, a.hi, a.sign_lo, b.lo, b.hi, b.sign_lo);
                            }
                        }
                    }
                }
                None => {
                    none += 1;
                    if none < 4 {
                        eprintln!("none: {:?} aberth {:?}", q, a);
                    }
                }
            }
        }
        let n = qs.len() as f64;
        eprintln!("aberth_real: {} settled, {:.0} us", nreal, tr as f64 / qs.len() as f64 / 1e3);
        eprintln!("degrees {:?}", bydeg.iter().map(|(k, v)| (*k, v.0)).collect::<Vec<_>>());
        eprintln!("{} Q: ok {} none {} bad {}; aberth {:.0} us, fast {:.0} us, exact {:.0} us", qs.len(), ok, none, bad, ta as f64 / n / 1e3, tf as f64 / n / 1e3, te as f64 / n / 1e3);
        assert_eq!(bad, 0);
    }
}
