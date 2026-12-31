//! Fast path for the leaf certificates: the same tangent bound as `rootmode::check_leaf` and
//! `leafmode::check_qleaf`, evaluated with outward-rounded fixed-point arithmetic instead of GMP rationals.
//!
//! Contract (what keeps the verdicts identical to the exact checker):
//!   * `Some(b)` is returned only if every check of the exact function passes (the same checks, made with
//!     exact comparisons) and a rigorous upper bound U_fast of the number U_exact that the exact function
//!     compares with 0 is strictly negative.  Then U_exact <= U_fast < 0 and the exact function accepts.
//!   * `None` means "not decided here": the caller runs the exact function, which gives the verdict and the
//!     message.  Every doubt (an interval that contains 0, an overflow, a denominator that is not a power
//!     of two, a failed check, a panic) ends in `None`.  "An overflow" means the operations this file wraps
//!     in checked arithmetic.  Other arithmetic was not searched for wraps; release builds have overflow checks, so
//!     a wrap there panics, and the panic ends in `None` too; see the review section of rust/certcheck-fast/README.md.
//!
//! So this file can make the checker reject nothing and accept nothing that the exact checker does not.
//! What it needs to be right: every quantity below encloses the corresponding exact quantity.
//!
//! Numbers: `Fx` is an i128 with 64 fraction bits.  An interval `Iv` [lo, hi] encloses a real number.
//! The logarithm of a product of factors is taken once per term, on a mantissa interval (`Mp`); its upper
//! end exceeds the true value by at most a few units of 2^-60, and one extra unit covers the exact
//! function's own rounding (at most 2^-200, see `num::LogCtx`).
//!
//! Each factor of a constraint is written as a difference of two points: q(x) = prod (x - r_k) over the
//! roots of the monic table polynomial q (all real, simple, isolated in `table`), and in leaf mode
//! Q(x) = L prod (x - y_i) over the t roots of Q (isolated in `QInfo`).  The exact functions evaluate the
//! same numbers as den^deg q(x/den) and q'(x)/q(x) = sum 1/(x - r_k).
use crate::leafmode::*;
use crate::num::*;
use crate::rootmode::*;
use crate::table::*;
use rug::{Integer, Rational};
use std::cmp::Ordering;
use std::sync::OnceLock;

type Fx = i128;
const ONE: Fx = 1i128 << 64;
const M64: u128 = u64::MAX as u128;
/// results must stay below this (headroom for sums); anything larger means "not decided here"
const LIM: u128 = 1u128 << 125;

// ------------------------------------------------------------------ 128 x 128 bit products
/// (hi, lo) of the 256-bit product a * b
#[inline]
fn mul_wide(a: u128, b: u128) -> (u128, u128) {
    let (a1, a0) = (a >> 64, a & M64);
    let (b1, b0) = (b >> 64, b & M64);
    let p00 = a0 * b0;
    let p01 = a0 * b1;
    let p10 = a1 * b0;
    let p11 = a1 * b1;
    let mid = (p00 >> 64) + (p01 & M64) + (p10 & M64);
    let lo = (p00 & M64) | (mid << 64);
    let hi = p11 + (p01 >> 64) + (p10 >> 64) + (mid >> 64);
    (hi, lo)
}
/// floor (up = false) or ceil (up = true) of a * b / 2^64
#[inline]
fn mulf(a: Fx, b: Fx, up: bool) -> Option<Fx> {
    let neg = (a < 0) != (b < 0);
    let (hi, lo) = mul_wide(a.unsigned_abs(), b.unsigned_abs());
    if hi >> 64 != 0 {
        return None;
    }
    let q = (hi << 64) | (lo >> 64);
    let rem = lo & M64 != 0;
    if q >= LIM {
        return None;
    }
    let q = q as i128;
    Some(if !neg {
        q + (up && rem) as i128
    } else {
        -(q + (!up && rem) as i128)
    })
}
/// floor(n / d) and whether the division was exact, for d >= 1.
/// None if the quotient could reach 2^124 (the callers treat that as "not decided here").
#[inline]
fn divu(n: u128, d: u128) -> Option<(u128, bool)> {
    if d == 0 || d <= (n >> 124) {
        return None;
    }
    let q = n / d;
    Some((q, q * d == n))
}

/// a * k exactly for |k| < 2^63, None on overflow past LIM (avoids the slow generic i128 overflow check)
#[inline]
fn mulk(a: i128, k: i64) -> Option<i128> {
    let ua = a.unsigned_abs();
    let uk = k.unsigned_abs() as u128;
    let lo = (ua & M64) * uk;
    let hi = (ua >> 64) * uk;
    if hi >> 61 != 0 {
        return None;
    }
    let r = (hi << 64).checked_add(lo)?;
    if r >= LIM {
        return None;
    }
    Some(if (a < 0) != (k < 0) { -(r as i128) } else { r as i128 })
}

// ------------------------------------------------------------------ intervals
#[derive(Clone, Copy, Debug)]
pub struct Iv {
    pub lo: Fx,
    pub hi: Fx,
}
impl Iv {
    const ZERO: Iv = Iv { lo: 0, hi: 0 };
    #[inline]
    fn pt(v: Fx) -> Iv {
        Iv { lo: v, hi: v }
    }
    #[inline]
    fn add(self, o: Iv) -> Option<Iv> {
        Some(Iv { lo: self.lo.checked_add(o.lo)?, hi: self.hi.checked_add(o.hi)? })
    }
    #[inline]
    fn sub(self, o: Iv) -> Option<Iv> {
        Some(Iv { lo: self.lo.checked_sub(o.hi)?, hi: self.hi.checked_sub(o.lo)? })
    }
    #[inline]
    fn neg(self) -> Option<Iv> {
        Some(Iv { lo: self.hi.checked_neg()?, hi: self.lo.checked_neg()? })
    }
    /// times an exact integer
    #[inline]
    fn muli(self, k: i64) -> Option<Iv> {
        let a = mulk(self.lo, k)?;
        let b = mulk(self.hi, k)?;
        Some(if k >= 0 { Iv { lo: a, hi: b } } else { Iv { lo: b, hi: a } })
    }
    /// product of two intervals, rounded outward
    fn mul(self, o: Iv) -> Option<Iv> {
        let c = [(self.lo, o.lo), (self.lo, o.hi), (self.hi, o.lo), (self.hi, o.hi)];
        let mut lo = Fx::MAX;
        let mut hi = Fx::MIN;
        for (a, b) in c {
            lo = lo.min(mulf(a, b, false)?);
            hi = hi.max(mulf(a, b, true)?);
        }
        Some(Iv { lo, hi })
    }
    /// sign of every number in the interval: Some(1), Some(-1), Some(0) for [0, 0]; None if it contains 0 otherwise
    #[inline]
    fn sign(self) -> Option<i32> {
        if self.lo > 0 {
            Some(1)
        } else if self.hi < 0 {
            Some(-1)
        } else if self.lo == 0 && self.hi == 0 {
            Some(0)
        } else {
            None
        }
    }
}
/// enclosure of a rational
fn rat_iv(r: &Rational) -> Option<Iv> {
    Some(Iv { lo: fx_floor(r)?, hi: fx_ceil(r)? })
}
/// enclosure of a point
#[inline]
fn pt_iv(p: &Pt) -> Option<Iv> {
    p.fx.map(|(lo, hi)| Iv { lo, hi })
}
/// enclosure of 1/v for an interval v that does not contain 0
fn recip(v: Iv) -> Option<Iv> {
    if v.lo > 0 {
        // 2^128 / v:  floor((2^128 - 1) / v) <= 2^128 / v <= floor((2^128 - 1) / v) + 1
        let (a, _) = divu(u128::MAX, v.hi as u128)?;
        let (b, _) = divu(u128::MAX, v.lo as u128)?;
        if b + 1 >= LIM {
            return None;
        }
        Some(Iv { lo: a as i128, hi: b as i128 + 1 })
    } else if v.hi < 0 {
        recip(v.neg()?)?.neg()
    } else {
        None
    }
}
/// enclosure of 2^s / d for a non-zero integer d (the reciprocal of the difference d / 2^s of two coordinates)
#[inline]
fn recip_int(d: i128, s: u32) -> Option<Iv> {
    if d == 0 {
        return None;
    }
    let n = 1u128 << (64 + s);
    let (q, exact) = divu(n, d.unsigned_abs())?;
    if q + 1 >= LIM {
        return None;
    }
    let (lo, hi) = (q as i128, q as i128 + (!exact) as i128);
    Some(if d > 0 { Iv { lo, hi } } else { Iv { lo: -hi, hi: -lo } })
}

// ------------------------------------------------------------------ mantissa products and logarithms
/// An enclosure [ml 2^el, mh 2^eh] of a positive product; ml, mh in [2^63, 2^64).
pub struct Mp {
    ml: u64,
    el: i64,
    mh: u64,
    eh: i64,
}
#[inline]
fn norm_down(p: u128, e: i64) -> (u64, i64) {
    let b = 128 - p.leading_zeros() as i64;
    if b > 64 {
        ((p >> (b - 64)) as u64, e + b - 64)
    } else {
        ((p << (64 - b)) as u64, e - (64 - b))
    }
}
#[inline]
fn norm_up(p: u128, e: i64) -> (u64, i64) {
    let b = 128 - p.leading_zeros() as i64;
    if b > 64 {
        let sh = b - 64;
        let mut q = p >> sh;
        if p & ((1u128 << sh) - 1) != 0 {
            q += 1;
        }
        if q >> 64 != 0 {
            (1u64 << 63, e + sh + 1)
        } else {
            (q as u64, e + sh)
        }
    } else {
        ((p << (64 - b)) as u64, e - (64 - b))
    }
}
impl Mp {
    fn one() -> Mp {
        Mp { ml: 1 << 63, el: -63, mh: 1 << 63, eh: -63 }
    }
    /// times a factor enclosed by [a 2^ea, b 2^eb] (a, b > 0)
    #[inline]
    fn mul(&mut self, a: u128, ea: i64, b: u128, eb: i64) {
        let (fa, ga) = norm_down(a, ea);
        let (fb, gb) = norm_up(b, eb);
        let (ml, el) = norm_down(self.ml as u128 * fa as u128, self.el + ga);
        let (mh, eh) = norm_up(self.mh as u128 * fb as u128, self.eh + gb);
        *self = Mp { ml, el, mh, eh };
    }
    /// times an exact positive integer
    #[inline]
    fn mul_u(&mut self, v: u128) {
        self.mul(v, 0, v, 0);
    }
    /// times |v| for an exact non-zero big integer
    fn mul_big(&mut self, v: &Integer) -> Option<()> {
        let b = v.significant_bits();
        if b == 0 {
            return None;
        }
        if b <= 127 {
            self.mul_u(v.clone().abs().to_u128()?);
            return Some(());
        }
        let a = Integer::from(v.abs_ref());
        let sh = b - 127;
        let top = Integer::from(&a >> sh).to_u128()?;
        let exact = a.is_divisible_2pow(sh);
        self.mul(top, sh as i64, top + (!exact) as u128, sh as i64);
        Some(())
    }
    /// times |v| for an interval v (in Fx) that does not contain 0
    #[inline]
    fn mul_iv(&mut self, v: Iv) -> Option<()> {
        let (a, b) = if v.lo > 0 {
            (v.lo as u128, v.hi as u128)
        } else if v.hi < 0 {
            (v.hi.unsigned_abs(), v.lo.unsigned_abs())
        } else {
            return None;
        };
        self.mul(a, -64, b, -64);
        Some(())
    }
    /// enclosure of the natural logarithm
    fn ln(&self) -> Option<Iv> {
        let t = lntab();
        let lo = ln_m(self.ml, false, t)?.checked_add(ln2_times(self.el + 63, false, t)?)?;
        // one extra unit: the exact function's logarithm exceeds the true value by at most ~2^-200
        let hi = ln_m(self.mh, true, t)?.checked_add(ln2_times(self.eh + 63, true, t)?)?.checked_add(1)?;
        Some(Iv { lo, hi })
    }
}

struct LnTab {
    /// ln(1 + k/128), k = 0..127, enclosed
    c: Vec<Iv>,
    ln2: Iv,
    /// ln(d), d = 0..=24 (entry 0 unused)
    small: Vec<Iv>,
}
fn lntab() -> &'static LnTab {
    static T: OnceLock<LnTab> = OnceLock::new();
    T.get_or_init(|| {
        let lg = logs();
        let sh = P - 64;
        let to_fx = |num: i64, den: i64| -> Iv {
            // upper: ln_ub(num/den);  lower: -ln_ub(den/num);  both scaled by 2^P, rounded to 2^-64 outward
            let u = lg.ln_ub_scaled(&Integer::from(num), &Integer::from(den));
            let l = -lg.ln_ub_scaled(&Integer::from(den), &Integer::from(num));
            let d = Integer::from(1) << sh;
            let hi = u.div_rem_ceil(d.clone()).0.to_i128().unwrap();
            let lo = l.div_rem_floor(d).0.to_i128().unwrap();
            assert!(lo <= hi);
            Iv { lo, hi }
        };
        let c = (0..128).map(|k| to_fx(128 + k, 128)).collect();
        let (l2lo, l2hi) = lg.ln2_bounds();
        let d = Integer::from(1) << sh;
        let ln2 = Iv { lo: l2lo.div_rem_floor(d.clone()).0.to_i128().unwrap(), hi: l2hi.div_rem_ceil(d).0.to_i128().unwrap() };
        let small = (0..=24).map(|v| if v == 0 { Iv::ZERO } else { to_fx(v, 1) }).collect();
        LnTab { c, ln2, small }
    })
}
#[inline]
fn ln2_times(k: i64, up: bool, t: &LnTab) -> Option<Fx> {
    let f = if (k >= 0) == up { t.ln2.hi } else { t.ln2.lo };
    mulk(f, k)
}
/// lower (up = false) or upper bound of ln(m / 2^63) for m in [2^63, 2^64)
#[inline]
fn ln_m(m: u64, up: bool, t: &LnTab) -> Option<Fx> {
    // m / 2^63 = c (1 + ...), c = 1 + k/128;  ln(m/2^63) = ln c + 2 atanh(z),  z = (m - C)/(m + C) in [0, 1/257)
    let top = m >> 56;
    let k = (top - 128) as usize;
    let cc = (top << 56) as u128;
    let num = m as u128 - cc;
    let den = m as u128 + cc;
    let (zf, exact) = divu(num << 64, den)?;
    let z = if up { zf + (!exact) as u128 } else { zf };
    // atanh z = z + z^3/3 + z^5/5 + z^7/7 + tail, tail <= z^9 / (9 (1 - z^2)) < 2^-72
    let at = if up {
        let c = |a: u128, b: u128| -> u128 { (a * b + M64) >> 64 };
        let z2 = c(z, z);
        let z3 = c(z2, z);
        let z5 = c(z3, z2);
        let z7 = c(z5, z2);
        z + (z3 + 2) / 3 + (z5 + 4) / 5 + (z7 + 6) / 7 + 2
    } else {
        let f = |a: u128, b: u128| -> u128 { (a * b) >> 64 };
        let z2 = f(z, z);
        let z3 = f(z2, z);
        let z5 = f(z3, z2);
        let z7 = f(z5, z2);
        z + z3 / 3 + z5 / 5 + z7 / 7
    };
    let lc = if up { t.c[k].hi } else { t.c[k].lo };
    Some(lc + 2 * at as i128)
}

#[allow(dead_code)]
fn dbg() -> bool {
    static D: OnceLock<bool> = OnceLock::new();
    *D.get_or_init(|| std::env::var_os("CERTCHECK_DEBUG").is_some())
}
// ------------------------------------------------------------------ helpers shared by both modes
/// den = 2^s with s <= 60
fn pow2(den: i64) -> Option<u32> {
    if den >= 1 && den & (den - 1) == 0 && den.trailing_zeros() <= 60 {
        Some(den.trailing_zeros())
    } else {
        None
    }
}
/// the coordinate x / 2^s in Fx (exact)
fn coord_fx(x: i64, s: u32) -> Option<Fx> {
    let v = (x as i128).checked_mul(1i128 << (64 - s))?;
    if v.unsigned_abs() >= LIM {
        return None;
    }
    Some(v)
}
/// exact ordering of the point p against the coordinate x / 2^s (whose exact Fx value is xf)
fn cmp_px(p: &Pt, xf: Fx, x: i64, den: i64) -> Ordering {
    if let Some((lo, hi)) = p.fx {
        // lo <= p <= hi
        if xf < lo {
            return Ordering::Greater;
        }
        if xf > hi {
            return Ordering::Less;
        }
    }
    cmp_pt_rat(p, &Rational::from((x, den)))
}
/// exact ordering of two points (the result of table::cmp_pt).  Disjoint fixed-point enclosures decide it
/// (they contain the rational enclosures, so cmp_pt would not panic either); otherwise cmp_pt itself.
#[inline]
fn cmp_pp(a: &Pt, b: &Pt) -> Ordering {
    if let (Some(x), Some(y)) = (a.fx, b.fx) {
        if x.1 < y.0 {
            return Ordering::Less;
        }
        if x.0 > y.1 {
            return Ordering::Greater;
        }
    }
    cmp_pt(a, b)
}
/// enclosure of sum 2^s / d_k over non-zero integers d_k (|d_k| < 2^53), computed in binary64.
/// Each 1/d_k is correctly rounded (IEEE 754), so |fl(1/d) - 1/d| <= u |fl(1/d)| / (1 - u), u = 2^-53;
/// recursive summation of K terms errs by at most gamma_(K-1) * sum |r_k| (Higham, Accuracy and Stability,
/// (4.4)), and the computed sum of |r_k| is within the same factor of the true one.  For K < 2^20 the total
/// is below (K + 1) u 1.01 A, A the computed sum of |r_k|; (K + 2) u 1.02 A also covers the rounding of this
/// product.  The ends are then moved outward by one ulp each and scaled by 2^(64 + s) (exact).
struct FSum {
    s: f64,
    a: f64,
    k: u32,
}
impl FSum {
    #[inline]
    fn new() -> FSum {
        FSum { s: 0.0, a: 0.0, k: 0 }
    }
    #[inline]
    fn add(&mut self, d: i128) -> Option<()> {
        if d == 0 || d.unsigned_abs() >= 1u128 << 53 {
            return None;
        }
        let r = 1.0 / (d as i64 as f64);
        self.s += r;
        self.a += r.abs();
        self.k += 1;
        Some(())
    }
    fn iv(&self, s: u32) -> Option<Iv> {
        if self.k == 0 {
            return Some(Iv::ZERO);
        }
        if self.k >= 1 << 20 {
            return None;
        }
        let b = (self.k as f64 + 2.0) * 1.02 * f64::EPSILON * 0.5 * self.a;
        let lo = (self.s - b).next_down();
        let hi = (self.s + b).next_up();
        let sc = (2.0f64).powi(64 + s as i32);
        let (lo, hi) = ((lo * sc).floor(), (hi * sc).ceil());
        let lim = (2.0f64).powi(124);
        if !(lo.abs() < lim && hi.abs() < lim) {
            return None;
        }
        Some(Iv { lo: lo as i128, hi: hi as i128 })
    }
}
#[inline]
fn add_to(g: &mut Iv, v: Iv) -> Option<()> {
    *g = g.add(v)?;
    Some(())
}
/// lower bound of x * g for an exact x (in Fx) and an enclosure g
#[inline]
fn lower_gx(g: Iv, x: Fx) -> Option<Fx> {
    if x >= 0 {
        mulf(g.lo, x, false)
    } else {
        mulf(g.hi, x, false)
    }
}

/// Upper bound of a LinForm (`table::LinForm`), with interval coefficients.
#[derive(Clone)]
struct FLin {
    /// upper bound of the constant part
    c: Fx,
    /// coefficients of roots of table polynomials, kept apart as in LinForm
    aux: Vec<((usize, usize), Iv)>,
}
impl FLin {
    fn new() -> FLin {
        FLin { c: 0, aux: Vec::new() }
    }
    fn addc(&mut self, v: Fx) -> Option<()> {
        self.c = self.c.checked_add(v)?;
        Some(())
    }
    /// adds coef * p (the cases of LinForm::add)
    fn add(&mut self, p: &Pt, coef: Iv) -> Option<()> {
        match (&p.id, &p.alg) {
            (PtId::Aux(ci, k), Some(_)) => {
                let key = (*ci, *k);
                match self.aux.iter_mut().find(|e| e.0 == key) {
                    Some(e) => e.1 = e.1.add(coef)?,
                    None => self.aux.push((key, coef)),
                }
                Some(())
            }
            _ => {
                // LinForm adds coef * hi (coef > 0) or coef * lo (coef < 0); both lie in the enclosure [a, b] of p.
                // For a >= 0 the largest coef * v over the two intervals is coef.hi * b (coef.hi >= 0) or coef.hi * a.
                let e = pt_iv(p)?;
                let v = if e.lo >= 0 {
                    if coef.hi >= 0 {
                        mulf(coef.hi, e.hi, true)?
                    } else {
                        mulf(coef.hi, e.lo, true)?
                    }
                } else {
                    coef.mul(e)?.hi
                };
                self.addc(v)
            }
        }
    }
    fn merge(&mut self, o: &FLin) -> Option<()> {
        self.addc(o.c)?;
        for (k, a) in &o.aux {
            match self.aux.iter_mut().find(|e| e.0 == *k) {
                Some(e) => e.1 = e.1.add(*a)?,
                None => self.aux.push((*k, *a)),
            }
        }
        Some(())
    }
    /// An upper bound of LinForm::upper_plain for every choice of the coefficients in their intervals.  LinForm::upper
    /// is the least of upper_plain and the bound with the mirror images, so this bounds it too.
    /// LinForm::upper_plain(a) = a0 T + sum (a_k - a0) hi_k with a0 = min a_k (0 for absent roots), T the trace.
    /// It equals max_k [ sum_{j != k} a_j hi_j + a_k (T - sum_{j != k} hi_j) ], and every coefficient there is
    /// positive (T - sum_{j != k} hi_j = r_k - sum_{j != k} (hi_j - r_j) > 0: the roots are > 0 and the
    /// enclosures are 2^-88 wide), so it is non-decreasing in every a_k: the upper ends of the intervals
    /// give an upper bound.  It is also non-decreasing in every hi_k, so ceil(hi_k 2^64) may replace hi_k.
    fn upper(&self) -> Option<Fx> {
        let tab = table();
        let mut out = self.c;
        let mut done: Vec<usize> = Vec::new();
        for ((ci, _), _) in &self.aux {
            if done.contains(ci) {
                continue;
            }
            done.push(*ci);
            let q = &tab.polys[*ci];
            let mut a: Vec<Fx> = vec![0; q.deg];
            for ((c2, k), v) in &self.aux {
                if c2 == ci {
                    a[*k] = v.hi;
                }
            }
            let a0 = *a.iter().min().unwrap();
            out = out.checked_add(a0.checked_mul(q.trace.to_i128()?)?)?;
            for (k, ak) in a.iter().enumerate() {
                let d = ak.checked_sub(a0)?;
                if d > 0 {
                    let hi = q.roots[k].fx?.1;
                    out = out.checked_add(mulf(d, hi, true)?)?;
                }
            }
        }
        Some(out)
    }
}

// ------------------------------------------------------------------ root mode
/// The fast version of `rootmode::check_leaf`; see the contract at the top of this file.
/// Some(b): accepted, b >= the exact proved bound (as f64, for the summary only).
/// The second value is the bound scaled by lden, in Fx (exact), for the self-comparison of CERTCHECK_MODE=both.
pub fn check_leaf_fast(cell: &Cell, pat: &Pat, cert: &Cert) -> Option<(f64, i128)> {
    std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| leaf_fast(cell, pat, cert))).ok().flatten()
}
fn leaf_fast(cell: &Cell, pat: &Pat, cert: &Cert) -> Option<(f64, i128)> {
    let tab = table();
    let pp = parse_pat(cell, pat).ok()?;
    let rl = rules(cell, &pp).ok()?;
    let lay = match build(cell, &pp).ok()? {
        Built::Ok(l) => l,
        Built::Empty(_) => return None,
    };
    if last_root_cap_is_empty(&lay) {
        return None; // the exact function refuses it
    }
    let (n, nv) = (lay.n, lay.nv);
    if cert.x.len() != n + nv || cert.den < 1 || cert.lden < 1 || cert.range[0] > cert.range[1] {
        return None;
    }
    let s = pow2(cert.den)?;
    let den = cert.den;
    let xi: &[i64] = cert.x;
    let xf: Vec<Fx> = xi.iter().map(|&v| coord_fx(v, s)).collect::<Option<_>>()?;
    let mut terms: Vec<(TermK, i64)> = Vec::new();
    for (name, v) in cert.lam {
        if *v < 0 {
            return None;
        }
        let tk = parse_term(name).ok()?;
        if *v > 0 {
            terms.push((tk, *v));
        }
    }
    let mut kaps: Vec<(usize, i64)> = Vec::new();
    if let Some(kap) = cert.kap {
        for (name, v) in kap {
            if *v < 0 {
                return None;
            }
            let idx: usize = name.parse().ok()?;
            if *v > 0 {
                kaps.push((idx, *v));
            }
        }
    }
    let (mu2, sg2) = match cert.l2 {
        Some((a2, mu, sg)) => {
            if mu < 0 || sg < 0 || a2[0] > a2[1] || cert.range[0] != cert.range[1] {
                return None;
            }
            (mu, sg)
        }
        None => (0, 0),
    };
    let mut ypos = vec![0usize; n];
    for (a, t) in lay.yt.iter().enumerate() {
        if let T::X(i) = t {
            ypos[*i] = a;
        }
    }
    let mut vpos = vec![0usize; nv];
    for (a, t) in lay.vt.iter().enumerate() {
        if let T::X(i) = t {
            vpos[*i - n] = a;
        }
    }
    // the same test as `side` in check_leaf, with exact comparisons
    let side = |i: usize, p: &Pt| -> Option<()> {
        let (lo, hi) = if i < n { (&lay.ybox[i].0, Some(&lay.ybox[i].1)) } else { (&lay.vbox[i - n].0, lay.vbox[i - n].1.as_ref()) };
        let want = if cmp_pp(lo, p) != Ordering::Less {
            Ordering::Greater
        } else if hi.map_or(false, |h| cmp_pp(h, p) != Ordering::Greater) {
            Ordering::Less
        } else {
            return None;
        };
        if cmp_px(p, xf[i], xi[i], den).reverse() != want {
            return None;
        }
        Some(())
    };
    // the factor |q(x_i)| = prod |x_i - r_k| and its logarithmic derivative sum 1/(x_i - r_k)
    let poly_factor = |ci: usize, i: usize, mp: &mut Mp, grad: &mut [Iv]| -> Option<()> {
        for r in &tab.polys[ci].roots {
            let d = Iv::pt(xf[i]).sub(pt_iv(r)?)?;
            add_to(&mut grad[i], recip(d)?)?;
            mp.mul_iv(d)?;
        }
        Some(())
    };
    let mut g: Vec<Iv> = vec![Iv::ZERO; n + nv];
    let mut cf = FLin::new();
    let l = cell.l as u128;
    for (tk, lam) in &terms {
        let mut mp = Mp::one();
        // the small integer the product is divided by (x_j or w_j)
        let mut dsmall: usize = 1;
        let mut grad: Vec<Iv> = vec![Iv::ZERO; n + nv];
        match tk {
            TermK::N => {
                if cell.b0 {
                    mp.mul_u(2);
                }
                for _ in 0..cell.m {
                    mp.mul_u(l);
                }
                // pairs of differences are multiplied exactly (|d| < 2^53, so a product is < 2^106)
                let mut pend: u128 = 0;
                let mut push = |mp: &mut Mp, d: i128| {
                    let a = d.unsigned_abs();
                    if pend == 0 {
                        pend = a;
                    } else {
                        let p = pend * a;
                        mp.mul(p, -2 * s as i64, p, -2 * s as i64);
                        pend = 0;
                    }
                };
                for i in 0..n {
                    let mut fs = FSum::new();
                    for k in 0..nv {
                        let d = xi[i] as i128 - xi[n + k] as i128;
                        let want = if ypos[i] <= vpos[k] { -1 } else { 1 };
                        if d.signum() as i32 != want {
                            return None;
                        }
                        fs.add(d)?;
                        push(&mut mp, d);
                    }
                    for &ci in &lay.wfix {
                        for r in &tab.polys[ci].roots {
                            side(i, r)?;
                        }
                    }
                    add_to(&mut grad[i], fs.iv(s)?)?;
                    for &ci in &lay.wfix {
                        poly_factor(ci, i, &mut mp, &mut grad)?;
                    }
                }
                for k in 0..nv {
                    let mut fs = FSum::new();
                    for i in 0..n {
                        fs.add(xi[n + k] as i128 - xi[i] as i128)?;
                    }
                    for &j in &cell.sites {
                        side(n + k, &pt_int(j as i64))?;
                        let d = xi[n + k] as i128 - (den as i128) * (j as i128);
                        fs.add(d)?;
                        push(&mut mp, d);
                    }
                    add_to(&mut grad[n + k], fs.iv(s)?)?;
                    for &ci in &lay.qfix {
                        for r in &tab.polys[ci].roots {
                            side(n + k, r)?;
                        }
                    }
                    for &ci in &lay.qfix {
                        poly_factor(ci, n + k, &mut mp, &mut grad)?;
                    }
                }
                if pend != 0 {
                    mp.mul(pend, -(s as i64), pend, -(s as i64));
                }
                for &j in &cell.sites {
                    for &ci in &lay.wfix {
                        mp.mul_big(&tab.polys[ci].val[j as usize])?;
                    }
                }
                for &a in &lay.qfix {
                    for &b in &lay.wfix {
                        mp.mul_big(&tab.res[a][b])?;
                    }
                }
            }
            TermK::X(j) => {
                for i in 0..n {
                    side(i, &pt_int(*j as i64))?;
                }
                mp.mul_u(l);
                dsmall = rl.x[*j] as usize;
                for i in 0..n {
                    let d = xi[i] as i128 - (den as i128) * (*j as i128);
                    add_to(&mut grad[i], recip_int(d, s)?)?;
                    mp.mul(d.unsigned_abs(), -(s as i64), d.unsigned_abs(), -(s as i64));
                }
            }
            TermK::W(j) => {
                dsmall = rl.w[*j]? as usize;
                for k in 0..nv {
                    side(n + k, &pt_int(*j as i64))?;
                }
                mp.mul_u(2);
                for k in 0..nv {
                    let d = xi[n + k] as i128 - (den as i128) * (*j as i128);
                    add_to(&mut grad[n + k], recip_int(d, s)?)?;
                    mp.mul(d.unsigned_abs(), -(s as i64), d.unsigned_abs(), -(s as i64));
                }
                for &ci in &lay.wfix {
                    mp.mul_big(&tab.polys[ci].val[*j])?;
                }
            }
            TermK::XG(ci) => {
                match pp.state(*ci) {
                    Some(b'n') | Some(b'w') => {}
                    _ => return None,
                }
                for r in &tab.polys[*ci].roots {
                    for i in 0..n {
                        side(i, r)?;
                    }
                }
                for _ in 0..tab.polys[*ci].deg {
                    mp.mul_u(l);
                }
                for i in 0..n {
                    poly_factor(*ci, i, &mut mp, &mut grad)?;
                }
            }
            TermK::WG(ci) => {
                match pp.state(*ci) {
                    Some(b'n') | Some(b'q') => {}
                    _ => return None,
                }
                for r in &tab.polys[*ci].roots {
                    for k in 0..nv {
                        side(n + k, r)?;
                    }
                }
                mp.mul_u(1u128 << tab.polys[*ci].deg);
                for k in 0..nv {
                    poly_factor(*ci, n + k, &mut mp, &mut grad)?;
                }
                for &b in &lay.wfix {
                    mp.mul_big(&tab.res[b][*ci])?;
                }
            }
        }
        if dsmall == 0 || dsmall > 24 {
            return None;
        }
        // val = ln(num / dn) - sum grad_i x_i;  upper bound
        let lnv = mp.ln()?;
        let mut val = lnv.hi.checked_sub(lntab().small[dsmall].lo)?;
        for i in 0..n + nv {
            if grad[i].lo == 0 && grad[i].hi == 0 {
                continue;
            }
            val = val.checked_sub(lower_gx(grad[i], xf[i])?)?;
            add_to(&mut g[i], grad[i].muli(*lam)?)?;
        }
        cf.addc(mulk(val, *lam)?)?;
    }
    let strict = !kaps.is_empty();
    if strict {
        let slacks = lay.slacks();
        for (idx, kap) in &kaps {
            let sl = slacks.get(*idx)?;
            let k = Iv::pt((*kap as i128).checked_mul(ONE)?);
            match &sl.pos {
                T::X(i) => add_to(&mut g[*i], k)?,
                T::P(p) => cf.add(p, k)?,
            }
            match &sl.neg {
                T::X(i) => add_to(&mut g[*i], k.neg()?)?,
                T::P(p) => cf.add(p, k.neg()?)?,
            }
        }
    }
    let nu_y = cert.nu[0] as i128;
    let nu_v = cert.nu[1] as i128;
    for gi in g.iter_mut().take(n) {
        add_to(gi, Iv::pt(nu_y.checked_mul(ONE)?))?;
    }
    for gi in g.iter_mut().skip(n) {
        add_to(gi, Iv::pt(nu_v.checked_mul(ONE)?))?;
    }
    // cf.c -= b1 nu_y + cv nu_v  (exact rationals, then enclosed)
    let e = rat_iv(&(Rational::from(&lay.b1 * Integer::from(cert.nu[0])) + Rational::from(&lay.cv * Integer::from(cert.nu[1]))))?;
    cf.addc(e.lo.checked_neg()?)?;
    let c_c2 = mu2 as i128 - sg2 as i128;
    if cert.l2.is_some() {
        for i in 0..n {
            let lo = pt_iv(&lay.ybox[i].0)?; // encloses ybox[i].0.lo
            let hi = pt_iv(&lay.ybox[i].1)?; // encloses ybox[i].1.hi
            add_to(&mut g[i], Iv::pt(xf[i].checked_mul(2 * mu2 as i128)?).neg()?)?;
            cf.addc(mulf(xf[i], xf[i], true)?.checked_mul(mu2 as i128)?)?;
            add_to(&mut g[i], lo.add(hi)?.muli(sg2)?)?;
            cf.addc(lo.mul(hi)?.muli(sg2)?.lo.checked_neg()?)?;
        }
        let f2c = rat_iv(&Rational::from(&lay.f2 * Integer::from(c_c2)))?;
        cf.addc(f2c.lo.checked_neg()?)?;
    }
    for i in 0..n {
        match g[i].sign()? {
            1 => cf.add(&lay.ybox[i].1, g[i])?,
            -1 => cf.add(&lay.ybox[i].0, g[i])?,
            _ => {}
        }
    }
    let mut alt: Option<(FLin, FLin)> = None;
    let cv = rat_iv(&lay.cv)?;
    for k in 0..nv {
        let gk = g[n + k];
        match gk.sign()? {
            1 => {
                // the cap form (check_leaf builds it for every positive coefficient; it is used only here)
                let cap = || -> Option<FLin> {
                    let mut cap = FLin::new();
                    cap.addc(gk.mul(cv)?.hi)?;
                    for k2 in 0..nv {
                        if k2 != k {
                            cap.add(&lay.vbox[k2].0, gk.neg()?)?;
                        }
                    }
                    Some(cap)
                };
                match &lay.vbox[k].1 {
                    Some(h) => {
                        if vpos[k] + 1 == cell.m {
                            let mut end = FLin::new();
                            end.add(h, gk)?;
                            // check_leaf keeps only the last such pair
                            alt = Some((end, cap()?));
                        } else {
                            cf.add(h, gk)?;
                        }
                    }
                    None => cf.merge(&cap()?)?,
                }
            }
            -1 => cf.add(&lay.vbox[k].0, gk)?,
            _ => {}
        }
    }
    let c = match alt {
        None => cf.upper()?,
        Some((end, cap)) => {
            let mut a = cf.clone();
            a.merge(&end)?;
            let mut b = cf.clone();
            b.merge(&cap)?;
            a.upper()?.min(b.upper()?)
        }
    };
    let mut worst: Option<Fx> = None;
    let a2s: Vec<Option<i64>> = match cert.l2 {
        Some((a2, _, _)) => vec![Some(a2[0]), Some(a2[1])],
        None => vec![None],
    };
    for a1 in [cert.range[0], cert.range[1]] {
        for a2 in &a2s {
            // nu_y a1 / L, rounded up
            let num = nu_y.checked_mul(a1 as i128)?.checked_mul(ONE)?;
            let lq = cell.l as i128;
            let mut ub = num.div_euclid(lq) + (num.rem_euclid(lq) != 0) as i128;
            ub = ub.checked_add(c)?;
            if let Some(a2) = a2 {
                ub = ub.checked_add(rat_iv(&(c2_of(cell, a1, *a2) * Integer::from(c_c2)))?.hi)?;
            }
            if ub >= 0 {
                return None;
            }
            worst = Some(worst.map_or(ub, |w| w.max(ub)));
        }
    }
    let w = worst?;
    Some((w as f64 / ONE as f64 / cert.lden as f64, w))
}

// ------------------------------------------------------------------ leaf mode
/// The fast version of `leafmode::check_qleaf`; see the contract at the top of this file.
pub fn check_qleaf_fast(qi: &QInfo, pat: &QPat, cert: &QCert) -> Option<(f64, i128)> {
    std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| qleaf_fast(qi, pat, cert))).ok().flatten()
}
fn qleaf_fast(qi: &QInfo, pat: &QPat, cert: &QCert) -> Option<(f64, i128)> {
    let tab = table();
    let w = qi.rules().ok()?;
    let lay = match qbuild(qi, pat).ok()? {
        QBuilt::Ok(l) => l,
        QBuilt::Empty(_) => return None,
    };
    let nv = lay.nv;
    let m = qi.m;
    if cert.x.len() != nv || cert.den < 1 || cert.lden < 1 {
        return None;
    }
    if let Some(k) = cert.kap {
        if !k.is_empty() {
            return None;
        }
    }
    if cert.nu[0] != 0 {
        return None;
    }
    let s = pow2(cert.den)?;
    let den = cert.den;
    let xi: &[i64] = cert.x;
    let xf: Vec<Fx> = xi.iter().map(|&v| coord_fx(v, s)).collect::<Option<_>>()?;
    let mut terms: Vec<(TermK, i64)> = Vec::new();
    for (name, v) in cert.lam {
        if *v < 0 {
            return None;
        }
        let tk = parse_term(name).ok()?;
        if *v > 0 {
            terms.push((tk, *v));
        }
    }
    let state = |ci: usize| lay.st.iter().find(|x| x.0 == ci).map(|x| x.1);
    let side = |k: usize, p: &Pt| -> Option<()> {
        let (lo, hi) = (&lay.vbox[k].0, lay.vbox[k].1.as_ref());
        let want = if cmp_pp(lo, p) != Ordering::Less {
            Ordering::Greater
        } else if hi.map_or(false, |h| cmp_pp(h, p) != Ordering::Greater) {
            Ordering::Less
        } else {
            return None;
        };
        if cmp_px(p, xf[k], xi[k], den).reverse() != want {
            return None;
        }
        Some(())
    };
    let is_qroot = |a: usize| -> bool { !(a == 0 && qi.d == 1) && !(a + 1 == m && qi.e == 1) };
    // the t roots of Q
    let qroots: Vec<&Pt> = (0..m).filter(|&a| is_qroot(a)).map(|a| &qi.yt[a]).collect();
    if qroots.len() != qi.t {
        return None;
    }
    let mut g: Vec<Iv> = vec![Iv::ZERO; nv];
    let mut c: Fx = 0;
    let l = qi.l as u128;
    for (tk, lam) in &terms {
        let mut mp = Mp::one();
        let mut dsmall: usize = 1;
        let mut grad: Vec<Iv> = vec![Iv::ZERO; nv];
        match tk {
            TermK::N => {
                if qi.b0 {
                    mp.mul_u(2);
                }
                for k in 0..nv {
                    let kk = lay.vfree[k];
                    if let Some(a) = (0..=kk).rev().find(|&a| is_qroot(a)) {
                        if cmp_px(&qi.yt[a], xf[k], xi[k], den) != Ordering::Less {
                            return None;
                        }
                    }
                    if let Some(a) = (kk + 1..m).find(|&a| is_qroot(a)) {
                        if cmp_px(&qi.yt[a], xf[k], xi[k], den) != Ordering::Greater {
                            return None;
                        }
                    }
                    // |Q(x_k)| = L prod |x_k - y_i|,  Q'/Q (x_k) = sum 1/(x_k - y_i)
                    mp.mul_u(l);
                    for y in &qroots {
                        let d = Iv::pt(xf[k]).sub(pt_iv(y)?)?;
                        add_to(&mut grad[k], recip(d)?)?;
                        mp.mul_iv(d)?;
                    }
                }
                // |Res(q, Q)| = prod over the roots r of q (monic) of |Q(r)| = L prod_i |r - y_i|
                for &ci in &lay.wfix {
                    for r in &tab.polys[ci].roots {
                        mp.mul_u(l);
                        for y in &qroots {
                            mp.mul_iv(pt_iv(r)?.sub(pt_iv(y)?)?)?;
                        }
                    }
                }
            }
            TermK::W(j) => {
                dsmall = w[*j]? as usize;
                for k in 0..nv {
                    side(k, &pt_int(*j as i64))?;
                }
                mp.mul_u(2);
                for k in 0..nv {
                    let d = xi[k] as i128 - (den as i128) * (*j as i128);
                    add_to(&mut grad[k], recip_int(d, s)?)?;
                    mp.mul(d.unsigned_abs(), -(s as i64), d.unsigned_abs(), -(s as i64));
                }
                for &ci in &lay.wfix {
                    mp.mul_big(&tab.polys[ci].val[*j])?;
                }
            }
            TermK::WG(ci) => {
                match state(*ci) {
                    Some(b'n') | Some(b'q') => {}
                    _ => return None,
                }
                for (p, _, _) in &qi.aux[*ci] {
                    for k in 0..nv {
                        side(k, p)?;
                    }
                }
                let q = &tab.polys[*ci];
                mp.mul_u(1u128 << q.deg);
                for k in 0..nv {
                    for r in &q.roots {
                        let d = Iv::pt(xf[k]).sub(pt_iv(r)?)?;
                        add_to(&mut grad[k], recip(d)?)?;
                        mp.mul_iv(d)?;
                    }
                }
                for &b in &lay.wfix {
                    mp.mul_big(&tab.res[b][*ci])?;
                }
            }
            TermK::X(_) | TermK::XG(_) => return None,
        }
        if dsmall == 0 || dsmall > 24 {
            return None;
        }
        let lnv = mp.ln()?;
        let mut val = lnv.hi.checked_sub(lntab().small[dsmall].lo)?;
        for k in 0..nv {
            if grad[k].lo == 0 && grad[k].hi == 0 {
                continue;
            }
            val = val.checked_sub(lower_gx(grad[k], xf[k])?)?;
            add_to(&mut g[k], grad[k].muli(*lam)?)?;
        }
        c = c.checked_add(mulk(val, *lam)?)?;
    }
    let nu_v = cert.nu[1] as i128;
    for gk in g.iter_mut() {
        add_to(gk, Iv::pt(nu_v.checked_mul(ONE)?))?;
    }
    let cv = rat_iv(&lay.cv)?;
    c = c.checked_sub(cv.muli(cert.nu[1])?.lo)?;
    for k in 0..nv {
        match g[k].sign()? {
            1 => {
                // cap = cv - sum of the other lower ends (exact rationals in check_qleaf)
                let mut cap = cv;
                for k2 in 0..nv {
                    if k2 != k {
                        cap = cap.sub(pt_iv(&lay.vbox[k2].0)?)?;
                    }
                }
                let term = match &lay.vbox[k].1 {
                    Some(h) if lay.vfree[k] + 1 == qi.m => {
                        // check_qleaf uses cap if cap < h.hi, else h.hi: decide that comparison exactly
                        let hi = pt_iv(h)?;
                        let use_cap = if cap.hi < hi.lo {
                            true
                        } else if cap.lo > hi.hi {
                            false
                        } else {
                            let mut capx = lay.cv.clone();
                            for k2 in 0..nv {
                                if k2 != k {
                                    capx -= &lay.vbox[k2].0.lo;
                                }
                            }
                            capx < h.hi
                        };
                        if use_cap {
                            g[k].mul(cap)?
                        } else {
                            g[k].mul(hi)?
                        }
                    }
                    Some(h) => g[k].mul(pt_iv(h)?)?,
                    None => g[k].mul(cap)?,
                };
                c = c.checked_add(term.hi)?;
            }
            -1 => c = c.checked_add(g[k].mul(pt_iv(&lay.vbox[k].0)?)?.hi)?,
            _ => {}
        }
    }
    if c >= 0 {
        return None;
    }
    Some((c as f64 / ONE as f64 / cert.lden as f64, c))
}

#[cfg(test)]
mod bench {
    use super::*;
    #[test]
    fn prims() {
        let n = 2_000_000u64;
        let t = std::time::Instant::now();
        let mut acc = 0i128;
        for i in 0..n {
            let d = (1i128 << 40) + (i as i128) * 7919 + 13;
            acc = acc.wrapping_add(recip_int(d, 44).unwrap().lo);
        }
        eprintln!("recip_int {:.1} ns ({})", t.elapsed().as_nanos() as f64 / n as f64, acc & 1);
        let t = std::time::Instant::now();
        for i in 0..n {
            let v = (1i128 << 60) + (i as i128) * 7919 + 13;
            acc = acc.wrapping_add(recip(Iv { lo: v, hi: v + 3 }).unwrap().lo);
        }
        eprintln!("recip {:.1} ns ({})", t.elapsed().as_nanos() as f64 / n as f64, acc & 1);
        let t = std::time::Instant::now();
        let mut mp = Mp::one();
        for i in 0..n {
            let d = (1u128 << 40) + (i as u128) * 7919 + 13;
            mp.mul(d, -44, d, -44);
        }
        eprintln!("mp.mul {:.1} ns ({})", t.elapsed().as_nanos() as f64 / n as f64, mp.ml & 1);
        let t = std::time::Instant::now();
        let mut s = 0u128;
        for i in 0..n {
            let d = (1u128 << 40) + (i as u128) * 7919 + 13;
            s = s.wrapping_add((1u128 << 108) / d);
        }
        eprintln!("u128 div {:.1} ns ({})", t.elapsed().as_nanos() as f64 / n as f64, s & 1);
        let t = std::time::Instant::now();
        let mut f = 0f64;
        for i in 0..n {
            let d = ((1u64 << 40) + i * 7919 + 13) as f64;
            f += 1.0 / d;
        }
        eprintln!("f64 recip {:.1} ns ({})", t.elapsed().as_nanos() as f64 / n as f64, f);
        // correctness of divu against u128 division
        let mut x = 0x9E3779B97F4A7C15u64 as u128;
        for _ in 0..200000 {
            x = x.wrapping_mul(6364136223846793005).wrapping_add(1442695040888963407);
            let nn = x | (1u128 << 100);
            let dd = (x >> 70) | 1;
            if let Some((q, e)) = divu(nn, dd) {
                assert_eq!(q, nn / dd);
                assert_eq!(e, nn % dd == 0);
            }
            let dd2 = (x >> 3) | 1;
            if let Some((q, e)) = divu(u128::MAX, dd2) {
                assert_eq!(q, u128::MAX / dd2);
                assert_eq!(e, u128::MAX % dd2 == 0);
            }
        }
    }
}

#[cfg(test)]
mod neg_tests {
    use super::*;

    #[test]
    fn negating_the_smallest_value_is_refused() {
        assert!(Iv { lo: i128::MIN, hi: 0 }.neg().is_none());
        assert!(Iv { lo: 0, hi: i128::MIN }.neg().is_none());
        let n = Iv { lo: -3, hi: 5 }.neg().unwrap();
        assert_eq!((n.lo, n.hi), (-5, 3));
    }
}
