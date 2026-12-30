//! Exact arithmetic helpers: polynomials with integer coefficients (descending order), real-root
//! isolation, resultants, and upper bounds for logarithms of positive rationals.
//! No floating point is used anywhere in this file.
use rug::{Complete, Integer, Rational};

/// CERTCHECK_MODE: 0 fast (default), 1 exact (the original checker only), 2 both (fast and exact on every
/// record, disagreements counted in FASTBUGS and printed on stderr)
/// An unset or empty variable means fast; any value other than fast, exact or both is an error (it used to run
/// fast silently, so a misspelt "Both" gave a fast-only run that looked like a cross-check).
pub fn parse_mode(v: Option<&str>) -> Result<u8, String> {
    match v {
        None | Some("") | Some("fast") => Ok(0),
        Some("exact") => Ok(1),
        Some("both") => Ok(2),
        Some(o) => Err(format!("CERTCHECK_MODE={:?} is not one of fast, exact, both", o)),
    }
}
pub fn mode_name(m: u8) -> &'static str {
    ["fast", "exact", "both"][m as usize]
}
pub fn cc_mode() -> u8 {
    static M: std::sync::OnceLock<u8> = std::sync::OnceLock::new();
    *M.get_or_init(|| {
        // a value that is not valid UTF-8 is an unknown mode, not an unset one
        let parsed = match std::env::var("CERTCHECK_MODE") {
            Ok(s) => parse_mode(Some(&s)),
            Err(std::env::VarError::NotPresent) => parse_mode(None),
            Err(std::env::VarError::NotUnicode(o)) => {
                Err(format!("CERTCHECK_MODE={:?} is not valid UTF-8, so not one of fast, exact, both", o))
            }
        };
        match parsed {
            Ok(m) => m,
            Err(e) => {
                eprintln!("certcheck-fast: {}", e);
                std::process::exit(2)
            }
        }
    })
}

#[cfg(test)]
mod mode_tests {
    use super::*;
    #[test]
    fn known_modes_parse_and_unknown_ones_are_errors() {
        assert_eq!(parse_mode(None), Ok(0));
        assert_eq!(parse_mode(Some("")), Ok(0));
        assert_eq!(parse_mode(Some("fast")), Ok(0));
        assert_eq!(parse_mode(Some("exact")), Ok(1));
        assert_eq!(parse_mode(Some("both")), Ok(2));
        for bad in ["Both", "EXACT", "fats", " both", "both ", "1"] {
            assert!(parse_mode(Some(bad)).is_err(), "{:?} must be refused", bad);
        }
    }
    #[test]
    fn mode_names_match_the_codes() {
        assert_eq!(mode_name(0), "fast");
        assert_eq!(mode_name(1), "exact");
        assert_eq!(mode_name(2), "both");
    }
}
pub static FASTBUGS: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);


/// Fixed-point precision (bits) of the logarithm bounds.
pub const P: u32 = 256;
/// Width (bits) of the rational enclosures of irrational roots: hi - lo <= 2^-ENC.
pub const ENC: u32 = 90;

pub fn sgn(i: &Integer) -> i32 {
    match i.cmp0() {
        std::cmp::Ordering::Less => -1,
        std::cmp::Ordering::Equal => 0,
        std::cmp::Ordering::Greater => 1,
    }
}
pub fn sgnr(r: &Rational) -> i32 {
    match r.cmp0() {
        std::cmp::Ordering::Less => -1,
        std::cmp::Ordering::Equal => 0,
        std::cmp::Ordering::Greater => 1,
    }
}
/// ceil(a / b) for b > 0
pub fn cdiv(a: Integer, b: &Integer) -> Integer {
    debug_assert!(sgn(b) > 0);
    a.div_rem_ceil(b.clone()).0
}
/// floor(a / b) for b > 0
pub fn fdiv(a: Integer, b: &Integer) -> Integer {
    debug_assert!(sgn(b) > 0);
    a.div_rem_floor(b.clone()).0
}

pub fn ints(v: &[i64]) -> Vec<Integer> {
    v.iter().map(|&x| Integer::from(x)).collect()
}

// ------------------------------------------------------------------ polynomials
/// den^deg * p(y / den), for p with descending integer coefficients.
pub fn eval_hom(c: &[Integer], y: &Integer, den: &Integer) -> Integer {
    let mut acc = Integer::new();
    let mut dp = Integer::from(1);
    for (j, cj) in c.iter().enumerate() {
        if j > 0 {
            acc *= y;
            dp *= den;
        }
        acc += (cj * &dp).complete();
    }
    acc
}
pub fn eval_int(c: &[Integer], y: i64) -> Integer {
    let mut acc = Integer::new();
    for cj in c {
        acc *= y;
        acc += cj;
    }
    acc
}
pub fn eval_rat(c: &[Integer], x: &Rational) -> Rational {
    let mut acc = Rational::new();
    for cj in c {
        acc *= x;
        acc += cj;
    }
    acc
}
pub fn deriv(c: &[Integer]) -> Vec<Integer> {
    let d = c.len() - 1;
    (0..d).map(|j| (&c[j] * Integer::from((d - j) as u64))).collect()
}
/// true if the monic polynomial b divides a exactly (integer coefficients).
pub fn divides_monic(b: &[Integer], a: &[Integer]) -> bool {
    assert!(b[0] == 1);
    if a.len() < b.len() {
        return a.iter().all(|x| sgn(x) == 0);
    }
    let mut r: Vec<Integer> = a.to_vec();
    for i in 0..=(a.len() - b.len()) {
        let f = r[i].clone();
        if sgn(&f) != 0 {
            for (j, bj) in b.iter().enumerate() {
                r[i + j] -= (&f * bj).complete();
            }
        }
    }
    r.iter().all(|x| sgn(x) == 0)
}

fn rtrim(mut v: Vec<Rational>) -> Vec<Rational> {
    let mut i = 0;
    while i < v.len() && sgnr(&v[i]) == 0 {
        i += 1;
    }
    v.drain(0..i);
    v
}
/// remainder of a by b over the rationals (b non-zero, leading coefficient non-zero)
fn rrem(a: &[Rational], b: &[Rational]) -> Vec<Rational> {
    let mut r: Vec<Rational> = a.to_vec();
    if a.len() >= b.len() {
        for i in 0..=(a.len() - b.len()) {
            if sgnr(&r[i]) != 0 {
                let f = (&r[i] / &b[0]).complete();
                for (j, bj) in b.iter().enumerate() {
                    let p = (&f * bj).complete();
                    r[i + j] -= p;
                }
            }
        }
    }
    rtrim(r)
}
/// Resultant of two polynomials with integer coefficients (exact, by the Euclidean algorithm over Q).
pub fn resultant(f: &[Integer], g: &[Integer]) -> Rational {
    let f: Vec<Rational> = f.iter().map(|x| Rational::from(x.clone())).collect();
    let g: Vec<Rational> = g.iter().map(|x| Rational::from(x.clone())).collect();
    res_rat(rtrim(f), rtrim(g))
}
fn rpow(x: &Rational, e: usize) -> Rational {
    let mut r = Rational::from(1);
    for _ in 0..e {
        r *= x;
    }
    r
}
fn res_rat(f: Vec<Rational>, g: Vec<Rational>) -> Rational {
    if f.is_empty() || g.is_empty() {
        return Rational::new();
    }
    let m = f.len() - 1;
    let n = g.len() - 1;
    if n == 0 {
        return rpow(&g[0], m);
    }
    if m < n {
        let r = res_rat(g, f);
        return if (m * n) % 2 == 1 { -r } else { r };
    }
    let r = rrem(&f, &g);
    if r.is_empty() {
        return Rational::new();
    }
    let dr = r.len() - 1;
    let lead = rpow(&g[0], m - dr);
    let sub = res_rat(g, r);
    let v = lead * sub;
    if (m * n) % 2 == 1 {
        -v
    } else {
        v
    }
}
/// |Res(f, g)| as an integer; panics if it is not an integer.
pub fn resultant_abs(f: &[Integer], g: &[Integer]) -> Integer {
    let r = resultant(f, g);
    assert!(*r.denom() == 1, "resultant of integer polynomials is not an integer");
    r.numer().clone().abs()
}

// ------------------------------------------------------------------ real roots
/// An isolated real root: the unique root of the polynomial in [lo, hi]; exact when lo == hi.
#[derive(Clone, Debug)]
pub struct Iso {
    pub lo: Rational,
    pub hi: Rational,
    /// sign of the polynomial at lo (0 when the root is exact)
    pub sign_lo: i32,
}

fn primitive(v: Vec<Rational>) -> Vec<Integer> {
    // multiply by a positive rational so that the coefficients are coprime integers (signs unchanged)
    let mut l = Integer::from(1);
    for x in &v {
        l = l.lcm(x.denom());
    }
    let mut out: Vec<Integer> = v.iter().map(|x| (x.numer() * (&l / x.denom()).complete())).collect();
    let mut g = Integer::new();
    for x in &out {
        g = g.gcd(x);
    }
    if sgn(&g) > 0 {
        for x in out.iter_mut() {
            *x = (&*x / &g).complete();
        }
    }
    out
}
fn sturm_chain(c: &[Integer]) -> Vec<Vec<Integer>> {
    let mut chain = vec![c.to_vec(), deriv(c)];
    loop {
        let k = chain.len();
        if chain[k - 1].len() <= 1 {
            break;
        }
        let a: Vec<Rational> = chain[k - 2].iter().map(|x| Rational::from(x.clone())).collect();
        let b: Vec<Rational> = chain[k - 1].iter().map(|x| Rational::from(x.clone())).collect();
        let r = rrem(&a, &b);
        if r.is_empty() {
            break;
        }
        let neg: Vec<Rational> = r.into_iter().map(|x| -x).collect();
        chain.push(primitive(neg));
    }
    chain
}
fn variations(chain: &[Vec<Integer>], a: &Integer, den: &Integer) -> i64 {
    let mut last = 0;
    let mut v = 0;
    for p in chain {
        let s = sgn(&eval_hom(p, a, den));
        if s != 0 {
            if last != 0 && s != last {
                v += 1;
            }
            last = s;
        }
    }
    v
}

/// Isolates the real roots of p in (0, 4) and proves that they are all the roots:
/// returns deg(p) pairwise disjoint intervals of width <= 2^-ENC, each one either an exact rational root
/// or an interval with a sign change of p.  deg(p) disjoint intervals with a root each means that all
/// roots are real, simple and inside (0, 4).  The Sturm sequence only steers the search; the returned
/// intervals are verified by sign evaluations alone.
pub fn isolate_0_4(c: &[Integer]) -> Result<Vec<Iso>, String> {
    let d = c.len() - 1;
    if d == 0 || sgn(&c[0]) == 0 {
        return Err("polynomial of degree 0".into());
    }
    let one = Integer::from(1);
    if sgn(&eval_int(c, 0)) == 0 || sgn(&eval_int(c, 4)) == 0 {
        return Err("a root at 0 or 4".into());
    }
    let chain = sturm_chain(c);
    if chain.last().unwrap().len() > 1 {
        return Err("not squarefree".into());
    }
    let cnt = |a: &Integer, s: u32| -> i64 { variations(&chain, a, &(one.clone() << s)) };
    let total = cnt(&Integer::new(), 0) - cnt(&Integer::from(4), 0);
    if total != d as i64 {
        return Err(format!("{} of {} roots in (0, 4)", total, d));
    }
    // intervals (a/2^s, b/2^s]
    let mut work = vec![(Integer::new(), Integer::from(4), 0u32, cnt(&Integer::new(), 0), cnt(&Integer::from(4), 0))];
    let mut leaves: Vec<(Integer, Integer, u32)> = Vec::new();
    while let Some((a, b, s, va, vb)) = work.pop() {
        let k = va - vb;
        if k == 0 {
            continue;
        }
        if k == 1 {
            leaves.push((a, b, s));
            continue;
        }
        if s > 4000 {
            return Err("root isolation did not terminate".into());
        }
        let mid = (&a + &b).complete();
        let vm = cnt(&mid, s + 1);
        work.push((a << 1u32, mid.clone(), s + 1, va, vm));
        work.push((mid, b << 1u32, s + 1, vm, vb));
    }
    let pv = |a: &Integer, s: u32| -> i32 { sgn(&eval_hom(c, a, &(one.clone() << s))) };
    let mut out: Vec<Iso> = Vec::new();
    for (mut a, mut b, mut s) in leaves {
        let mut exact: Option<(Integer, u32)> = None;
        let mut sa;
        loop {
            let sb = pv(&b, s);
            if sb == 0 {
                exact = Some((b.clone(), s));
                sa = 0;
                break;
            }
            sa = pv(&a, s);
            if sa != 0 {
                if sa == sb {
                    return Err("no sign change on an isolating interval".into());
                }
                break;
            }
            // a is a root that belongs to the neighbouring interval: move a to the right
            let mid = (&a + &b).complete();
            let vm = cnt(&mid, s + 1);
            let vb = cnt(&(b.clone() << 1u32), s + 1);
            if vm - vb == 1 {
                a = mid;
                b <<= 1u32;
            } else {
                a <<= 1u32;
                b = mid;
            }
            s += 1;
            if s > 4000 {
                return Err("root isolation did not terminate".into());
            }
        }
        if exact.is_none() {
            while s < ENC {
                let mid = (&a + &b).complete();
                let sm = pv(&mid, s + 1);
                s += 1;
                if sm == 0 {
                    exact = Some((mid, s));
                    break;
                } else if sm == sa {
                    a = mid;
                    b <<= 1u32;
                } else {
                    a <<= 1u32;
                    b = mid;
                }
            }
        }
        match exact {
            Some((r, s)) => {
                let v = Rational::from((r, one.clone() << s));
                out.push(Iso { lo: v.clone(), hi: v, sign_lo: 0 });
            }
            None => out.push(Iso {
                lo: Rational::from((a, one.clone() << s)),
                hi: Rational::from((b, one.clone() << s)),
                sign_lo: sa,
            }),
        }
    }
    out.sort_by(|x, y| x.lo.cmp(&y.lo));
    if out.len() != d {
        return Err("root count changed during isolation".into());
    }
    for i in 0..out.len() {
        if sgnr(&out[i].lo) < 0 || out[i].hi > 4 {
            return Err("isolating interval outside [0, 4]".into());
        }
        if i + 1 < out.len() && out[i].hi > out[i + 1].lo {
            return Err("isolating intervals overlap".into());
        }
        if i + 1 < out.len() && out[i].hi == out[i + 1].lo && out[i].sign_lo == 0 && out[i + 1].sign_lo == 0 {
            return Err("two exact roots coincide".into());
        }
    }
    Ok(out)
}

// ------------------------------------------------------------------ logarithms
/// Upper and lower bounds for ln 2, scaled by 2^P.
pub struct LogCtx {
    ln2_ub: Integer,
    ln2_lb: Integer,
    one: Integer,
}
const NTERMS: u32 = 96;

impl LogCtx {
    pub fn new() -> LogCtx {
        let one = Integer::from(1) << P;
        let mut ctx = LogCtx { ln2_ub: Integer::new(), ln2_lb: Integer::new(), one };
        // ln 2 = 2 atanh(1/3)
        let zu = cdiv(ctx.one.clone(), &Integer::from(3));
        let zl = fdiv(ctx.one.clone(), &Integer::from(3));
        ctx.ln2_ub = ctx.atanh_ub(&zu) * 2u32;
        ctx.ln2_lb = ctx.atanh_lb(&zl) * 2u32;
        ctx
    }
    /// upper bound of 2^P * atanh(z / 2^P), for 0 <= z <= 2^P / 3 + 1
    fn atanh_ub(&self, z: &Integer) -> Integer {
        assert!(sgn(z) >= 0 && (z * Integer::from(3)) <= (&self.one + Integer::from(3)));
        let z2 = cdiv((z * z).complete(), &self.one);
        // z2 / 2^P >= z^2 and z2 / 2^P <= 1/8
        assert!((&z2 * Integer::from(8)) <= self.one);
        let mut term = z.clone();
        let mut sum = Integer::new();
        for i in 0..NTERMS {
            sum += cdiv(term.clone(), &Integer::from(2 * i + 1));
            term = cdiv(term * &z2, &self.one);
        }
        // tail: sum_{i >= N} z^(2i+1)/(2i+1) <= z^(2N+1) / ((2N+1)(1 - z^2)) <= term * (8/7) / (2N+1)
        sum += cdiv(term * 8u32, &Integer::from(7 * (2 * NTERMS + 1)));
        sum + 1u32
    }
    /// lower bound of 2^P * atanh(z / 2^P), for 0 <= z
    fn atanh_lb(&self, z: &Integer) -> Integer {
        assert!(sgn(z) >= 0);
        let z2 = fdiv((z * z).complete(), &self.one);
        let mut term = z.clone();
        let mut sum = Integer::new();
        for i in 0..NTERMS {
            sum += fdiv(term.clone(), &Integer::from(2 * i + 1));
            term = fdiv(term * &z2, &self.one);
        }
        sum
    }
    /// An integer U with U / 2^P >= ln(num / den), for num, den > 0.
    pub fn ln_ub_scaled(&self, num: &Integer, den: &Integer) -> Integer {
        assert!(sgn(num) > 0 && sgn(den) > 0);
        let bn = num.significant_bits() as i64;
        let bd = den.significant_bits() as i64;
        let s = P as i64 + 2 - (bn - bd);
        // q / 2^s >= num / den
        let q = if s >= 0 {
            cdiv(num.clone() << (s as u32), den)
        } else {
            cdiv(num.clone(), &(den.clone() << ((-s) as u32)))
        };
        let b = q.significant_bits() as i64;
        // q / 2^s = 2^(b-1-s) * mm with mm = q / 2^(b-1) in [1, 2);  ln mm = 2 atanh((mm-1)/(mm+1))
        let h = Integer::from(1) << ((b - 1) as u32);
        let zn = (&q - &h).complete();
        let zd = q + h;
        let z = cdiv(zn << P, &zd);
        let at = self.atanh_ub(&z) * 2u32;
        let k = b - 1 - s;
        let l2 = if k >= 0 { (&self.ln2_ub * Integer::from(k)) } else { (&self.ln2_lb * Integer::from(k)) };
        at + l2
    }
    /// A rational U >= ln(num / den).
    pub fn ln_ub(&self, num: &Integer, den: &Integer) -> Rational {
        Rational::from((self.ln_ub_scaled(num, den), self.one.clone()))
    }
    /// (lower, upper) bounds of ln 2 scaled by 2^P, for the self-test.
    pub fn ln2_bounds(&self) -> (Integer, Integer) {
        (self.ln2_lb.clone(), self.ln2_ub.clone())
    }
}
