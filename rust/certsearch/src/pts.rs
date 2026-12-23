//! Points, auxiliary polynomials and small exact helpers of the search.
//!
//! This is the search's own table.  It shares no code with the checker (`certcheck`); the specification
//! is the Python search (`gen/rootgen.py`, `gen/leafgen.py`) and the parts of `certify2.py` it calls.
//! Points are used as `f64` here.  Exact arithmetic appears only where a tie would change the tree
//! (is a box empty?) and in the real-unit tests.
use rug::{Complete, Integer, Rational};
use std::collections::HashMap;
use std::sync::OnceLock;

/// name, coefficients (descending), usable in leaf mode
const GROUP_DEFS: &[(&str, &[i64], bool)] = &[
    ("c5", &[1, -3, 1], true),
    ("c8", &[1, -4, 2], true),
    ("c10", &[1, -5, 5], true),
    ("c12", &[1, -4, 1], true),
    ("c7", &[1, -5, 6, -1], true),
    ("c9", &[1, -6, 9, -1], true),
    ("c15", &[1, -9, 26, -24, 1], true),
    ("c16", &[1, -8, 20, -16, 2], true),
    ("c20", &[1, -8, 19, -12, 1], true),
    ("c24", &[1, -8, 20, -16, 1], true),
    ("c30", &[1, -7, 14, -8, 1], true),
    ("c11", &[1, -9, 28, -35, 15, -1], true),
    ("c13", &[1, -11, 45, -84, 70, -21, 1], true),
    ("c14", &[1, -7, 14, -7], false),
    ("c18", &[1, -6, 9, -3], false),
    ("c22", &[1, -11, 44, -77, 55, -11], false),
    ("c21", &[1, -13, 64, -146, 148, -48, 1], false),
    ("c26", &[1, -13, 65, -156, 182, -91, 13], false),
    ("c28", &[1, -12, 53, -104, 86, -24, 1], false),
    ("c36", &[1, -12, 54, -112, 105, -36, 1], false),
    ("c42", &[1, -11, 44, -78, 60, -16, 1], false),
    ("c17", &[1, -15, 91, -286, 495, -462, 210, -36, 1], false),
    ("c19", &[1, -17, 120, -455, 1001, -1287, 924, -330, 45, -1], false),
];

pub struct Group {
    pub name: &'static str,
    pub c: Vec<i64>,
    pub roots: Vec<f64>,
    pub leaf: bool,
}
impl Group {
    pub fn deg(&self) -> usize {
        self.c.len() - 1
    }
    /// sum of the roots
    pub fn trace(&self) -> i64 {
        -self.c[1]
    }
}

pub struct Tab {
    pub g: Vec<Group>,
    pub idx: HashMap<&'static str, usize>,
    /// the leaf-mode polynomials, sorted by name (as LEAF_GROUPS)
    pub leaf_sorted: Vec<usize>,
    /// log |Res(q_a, q_b)|
    pub logres: Vec<Vec<f64>>,
}

pub fn tab() -> &'static Tab {
    static T: OnceLock<Tab> = OnceLock::new();
    T.get_or_init(|| {
        let mut g = Vec::new();
        let mut idx = HashMap::new();
        for (i, (name, c, leaf)) in GROUP_DEFS.iter().enumerate() {
            let ci: Vec<Integer> = c.iter().map(|&x| Integer::from(x)).collect();
            let roots = real_roots(&ci, 0, 4).unwrap_or_else(|e| panic!("table polynomial {}: {}", name, e));
            g.push(Group { name, c: c.to_vec(), roots, leaf: *leaf });
            idx.insert(*name, i);
        }
        let mut leaf_sorted: Vec<usize> = (0..g.len()).filter(|&i| g[i].leaf).collect();
        leaf_sorted.sort_by(|&a, &b| g[a].name.cmp(g[b].name));
        let n = g.len();
        let mut logres = vec![vec![0.0; n]; n];
        for a in 0..n {
            for b in 0..n {
                if a != b {
                    let r = resultant(&ints(&g[a].c), &ints(&g[b].c));
                    assert!(r != 0, "two table polynomials share a root");
                    logres[a][b] = ln_abs(&r);
                }
            }
        }
        Tab { g, idx, leaf_sorted, logres }
    })
}

pub fn gidx(name: &str) -> Option<usize> {
    tab().idx.get(name).copied()
}

/// A point: an integer site, a root of an auxiliary polynomial, or a rational cut point N/D.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum P {
    S(u8),
    G(u8, u8),
    R(u32, u32),
}
impl P {
    pub fn val(&self) -> f64 {
        match *self {
            P::S(j) => j as f64,
            P::G(g, i) => tab().g[g as usize].roots[i as usize],
            P::R(n, d) => n as f64 / d as f64,
        }
    }
    pub fn name(&self) -> String {
        match *self {
            P::S(j) => format!("s{}", j),
            P::G(g, i) => format!("{}.{}", tab().g[g as usize].name, i),
            P::R(n, d) => format!("r{}/{}", n, d),
        }
    }
    pub fn parse(s: &str) -> Option<P> {
        let b = s.as_bytes();
        if b.len() == 2 && b[0] == b's' && (b'0'..=b'4').contains(&b[1]) {
            return Some(P::S(b[1] - b'0'));
        }
        if let Some(rest) = s.strip_prefix('r') {
            let (n, d) = rest.split_once('/')?;
            let (n, d): (u32, u32) = (n.parse().ok()?, d.parse().ok()?);
            if d < 2 || n == 0 || n as u64 >= 4 * d as u64 || gcd(n as u64, d as u64) != 1 || s != format!("r{}/{}", n, d) {
                return None;
            }
            return Some(P::R(n, d));
        }
        let (g, i) = s.split_once('.')?;
        let gi = gidx(g)?;
        let i: usize = i.parse().ok()?;
        if i >= tab().g[gi].deg() || s != format!("{}.{}", g, i) {
            return None;
        }
        Some(P::G(gi as u8, i as u8))
    }
    pub fn group(&self) -> Option<usize> {
        match *self {
            P::G(g, _) => Some(g as usize),
            _ => None,
        }
    }
    /// the exact value of a site or a rational point
    pub fn rat(&self) -> Option<Rational> {
        match *self {
            P::S(j) => Some(Rational::from(j as i64)),
            P::R(n, d) => Some(Rational::from((n, d))),
            P::G(..) => None,
        }
    }
    pub fn below(&self, o: &P) -> bool {
        self != o && self.val() < o.val()
    }
}

/// the points of the polynomial g, ascending
pub fn gpts(g: usize) -> Vec<P> {
    (0..tab().g[g].deg()).map(|i| P::G(g as u8, i as u8)).collect()
}

pub fn gcd(mut a: u64, mut b: u64) -> u64 {
    while b != 0 {
        let r = a % b;
        a = b;
        b = r;
    }
    a
}

/// A sum of points: exact rational part plus the float sum of algebraic points that are left.
#[derive(Clone, Debug)]
pub struct Mix {
    pub r: Rational,
    pub f: f64,
    pub alg: bool,
}
impl Mix {
    pub fn zero() -> Mix {
        Mix { r: Rational::new(), f: 0.0, alg: false }
    }
    pub fn add_point(&mut self, p: P) {
        match p.rat() {
            Some(r) => self.r += r,
            None => {
                self.f += p.val();
                self.alg = true;
            }
        }
    }
    pub fn val(&self) -> f64 {
        self.r.to_f64() + self.f
    }
    /// true only if the sum is certainly >= x: exactly when it is rational, by a margin otherwise
    pub fn surely_ge(&self, x: &Rational) -> bool {
        if self.alg {
            self.val() - x.to_f64() > 1e-9
        } else {
            self.r >= *x
        }
    }
    pub fn surely_le(&self, x: &Rational) -> bool {
        if self.alg {
            x.to_f64() - self.val() > 1e-9
        } else {
            self.r <= *x
        }
    }
}

/// The sum of a list of points.  A complete set of roots of one polynomial is replaced by its exact sum.
pub fn sum_points(ids: &[P]) -> Mix {
    let t = tab();
    let mut cnt: HashMap<P, i64> = HashMap::new();
    for p in ids {
        *cnt.entry(*p).or_insert(0) += 1;
    }
    let mut tot = Mix::zero();
    let groups: Vec<usize> = {
        let mut v: Vec<usize> = ids.iter().filter_map(|p| p.group()).collect();
        v.sort();
        v.dedup();
        v
    };
    for g in groups {
        let pts = gpts(g);
        let k = pts.iter().map(|p| cnt.get(p).copied().unwrap_or(0)).min().unwrap_or(0);
        if k > 0 {
            tot.r += Rational::from(k * t.g[g].trace());
            for p in &pts {
                *cnt.get_mut(p).unwrap() -= k;
            }
        }
    }
    let mut rest: Vec<(P, i64)> = cnt.into_iter().filter(|x| x.1 > 0).collect();
    rest.sort_by(|a, b| a.0.val().partial_cmp(&b.0.val()).unwrap());
    for (p, c) in rest {
        for _ in 0..c {
            tot.add_point(p);
        }
    }
    tot
}

// ----------------------------------------------------------------------------- exact helpers
pub fn ints(c: &[i64]) -> Vec<Integer> {
    c.iter().map(|&x| Integer::from(x)).collect()
}

pub fn pev(c: &[i64], x: i64) -> i128 {
    let mut r: i128 = 0;
    for &a in c {
        r = r * x as i128 + a as i128;
    }
    r
}

pub fn pev_big(c: &[Integer], x: i64) -> Integer {
    let mut r = Integer::new();
    for a in c {
        r = r * x + a;
    }
    r
}

/// a / b for integer polynomials with b monic; None unless the division is exact
pub fn pdivexact(a: &[Integer], b: &[i64]) -> Option<Vec<Integer>> {
    let mut a: Vec<Integer> = a.to_vec();
    let mut out = Vec::new();
    let mut pos = 0;
    while a.len() - pos >= b.len() {
        let c = a[pos].clone();
        for i in 0..b.len() {
            a[pos + i] -= (&c * b[i]).complete();
        }
        out.push(c);
        pos += 1;
    }
    if a[pos..].iter().all(|x| *x == 0) {
        Some(out)
    } else {
        None
    }
}

/// exact resultant by a fraction-free elimination of the Sylvester matrix
pub fn resultant(a: &[Integer], b: &[Integer]) -> Integer {
    let (m, n) = (a.len() - 1, b.len() - 1);
    let nn = m + n;
    if nn == 0 {
        return Integer::from(1);
    }
    let mut mat = vec![vec![Integer::new(); nn]; nn];
    for i in 0..n {
        for (j, c) in a.iter().enumerate() {
            mat[i][i + j] = c.clone();
        }
    }
    for i in 0..m {
        for (j, c) in b.iter().enumerate() {
            mat[n + i][i + j] = c.clone();
        }
    }
    let mut sign = 1;
    let mut prev = Integer::from(1);
    for k in 0..nn - 1 {
        if mat[k][k] == 0 {
            match (k + 1..nn).find(|&r| mat[r][k] != 0) {
                Some(r) => {
                    mat.swap(k, r);
                    sign = -sign;
                }
                None => return Integer::new(),
            }
        }
        for i in k + 1..nn {
            for j in k + 1..nn {
                let v = ((&mat[i][j] * &mat[k][k]).complete() - (&mat[i][k] * &mat[k][j]).complete()).div_exact(&prev);
                mat[i][j] = v;
            }
            mat[i][k] = Integer::new();
        }
        prev = mat[k][k].clone();
    }
    mat[nn - 1][nn - 1].clone() * sign
}

pub fn ln_abs(x: &Integer) -> f64 {
    // |x| can exceed the f64 range: split off a power of two
    let a = x.clone().abs();
    assert!(a != 0);
    let bits = a.significant_bits();
    if bits <= 1000 {
        a.to_f64().ln()
    } else {
        let sh = bits - 900;
        (a >> sh).to_f64().ln() + sh as f64 * std::f64::consts::LN_2
    }
}

/// sign of c at the dyadic point a / 2^k
fn sign_at(c: &[Integer], a: &Integer, k: u32) -> i32 {
    let mut r = c[0].clone();
    for (i, ci) in c.iter().enumerate().skip(1) {
        r = r * a + (ci.clone() << (k * i as u32));
    }
    match r.cmp0() {
        std::cmp::Ordering::Less => -1,
        std::cmp::Ordering::Equal => 0,
        std::cmp::Ordering::Greater => 1,
    }
}

fn sturm_chain(c: &[Integer]) -> Vec<Vec<Integer>> {
    let n = c.len() - 1;
    let der: Vec<Rational> = c[..n].iter().enumerate().map(|(i, x)| Rational::from(x * Integer::from(n - i))).collect();
    let mut ch: Vec<Vec<Rational>> = vec![c.iter().map(|x| Rational::from(x)).collect(), der];
    while ch[ch.len() - 1].len() > 1 {
        let mut a = ch[ch.len() - 2].clone();
        let b = ch[ch.len() - 1].clone();
        while a.len() >= b.len() {
            let f = (&a[0] / &b[0]).complete();
            for i in 0..b.len() {
                let d = (&f * &b[i]).complete();
                a[i] -= d;
            }
            a.remove(0);
        }
        while !a.is_empty() && a[0] == 0 {
            a.remove(0);
        }
        if a.is_empty() {
            break;
        }
        ch.push(a.into_iter().map(|x| -x).collect());
    }
    // positive multiples with integer coefficients: the signs are unchanged
    ch.into_iter()
        .map(|p| {
            let mut l = Integer::from(1);
            for x in &p {
                l = l.lcm(x.denom());
            }
            p.iter().map(|x| (x * &l).complete().numer().clone()).collect()
        })
        .collect()
}

fn changes(ch: &[Vec<Integer>], a: &Integer, k: u32) -> i64 {
    let mut last = 0;
    let mut n = 0;
    for p in ch {
        let s = sign_at(p, a, k);
        if s != 0 {
            if last != 0 && s != last {
                n += 1;
            }
            last = s;
        }
    }
    n
}

/// The roots of c, ascending, as f64 (each correct to about 2^-60 before rounding).
/// Err unless c has deg c simple real roots, all strictly inside (lo, hi).
pub fn real_roots(c: &[Integer], lo: i64, hi: i64) -> Result<Vec<f64>, String> {
    let n = c.len() - 1;
    if n == 0 {
        return Ok(vec![]);
    }
    const K: u32 = 64;
    let ch = sturm_chain(c);
    if ch[ch.len() - 1].len() != 1 {
        return Err("repeated root".into());
    }
    let a0 = Integer::from(lo) << K;
    let b0 = Integer::from(hi) << K;
    if sign_at(c, &a0, K) == 0 || sign_at(c, &b0, K) == 0 {
        return Err("a root at an end of the interval".into());
    }
    let (c0, c4) = (changes(&ch, &a0, K), changes(&ch, &b0, K));
    if c0 - c4 != n as i64 {
        return Err(format!("not all roots are real and inside ({}, {})", lo, hi));
    }
    let width = Integer::from(16); // 2^-60
    let mut out: Vec<f64> = Vec::new();
    let to_f = |a: &Integer| Rational::from((a.clone(), Integer::from(1) << K)).to_f64();
    let mut stack = vec![(a0, b0, c0, c4)];
    while let Some((mut a, mut b, ca, cb)) = stack.pop() {
        if ca == cb {
            continue;
        }
        if ca - cb == 1 {
            let sa = sign_at(c, &a, K);
            let mut exact = None;
            while (&b - &a).complete() > width {
                let mid: Integer = (&a + &b).complete() >> 1;
                let v = sign_at(c, &mid, K);
                if v == 0 {
                    exact = Some(mid);
                    break;
                }
                if v == sa {
                    a = mid;
                } else {
                    b = mid;
                }
            }
            out.push(match exact {
                Some(m) => to_f(&m),
                None => to_f(&a),
            });
            continue;
        }
        let mut mid: Integer = (&a + &b).complete() >> 1;
        while sign_at(c, &mid, K) == 0 {
            let step: Integer = (&b - &mid).complete() / 3;
            if step == 0 {
                return Err("roots too close to separate".into());
            }
            mid += step;
        }
        if mid <= a || mid >= b {
            return Err("roots too close to separate".into());
        }
        let cm = changes(&ch, &mid, K);
        stack.push((a, mid.clone(), ca, cm));
        stack.push((mid, b, cm, cb));
    }
    out.sort_by(|x, y| x.partial_cmp(y).unwrap());
    if out.len() != n {
        return Err("root count".into());
    }
    Ok(out)
}
