//! Points on the real line (rationals and isolated algebraic numbers) with exact comparison, and the
//! table of auxiliary polynomials (DERIVATION2 section 7) with the exact verification of what
//! soundness needs: monic, irreducible, all roots real, simple and inside (0, 4).
use crate::num::*;
use rug::{Complete, Integer, Rational};
use std::cmp::Ordering;
use std::collections::{BTreeMap, HashMap};
use std::sync::{Arc, OnceLock};

#[derive(Clone, Debug, PartialEq, Eq, Hash)]
pub enum PtId {
    Rat(Rational),
    /// root number k (ascending) of table polynomial number c
    Aux(usize, usize),
    /// irrational root number i (ascending, among all roots) of the polynomial Q of a leaf-mode record
    QRoot(usize),
}
#[derive(Debug)]
pub struct PtData {
    pub id: PtId,
    /// lo <= value <= hi; lo == hi exactly for rational points
    pub lo: Rational,
    pub hi: Rational,
    /// for an irrational point: a polynomial of which it is the unique root in (lo, hi), and its sign at lo
    pub alg: Option<(Arc<Vec<Integer>>, i32)>,
    /// fast path only: (floor(lo * 2^64), ceil(hi * 2^64)), an enclosure of the point (and of lo and hi) in
    /// 64-bit fixed point; None if it does not fit an i128.  No decision depends on it alone: see fast.rs.
    pub fx: Option<(i128, i128)>,
}
pub type Pt = Arc<PtData>;

/// floor(r * 2^64) and ceil(r * 2^64) as i128, if they fit
pub fn fx_floor(r: &Rational) -> Option<i128> {
    let n = Integer::from(r.numer() << 64u32);
    n.div_rem_floor(r.denom().clone()).0.to_i128()
}
pub fn fx_ceil(r: &Rational) -> Option<i128> {
    let n = Integer::from(r.numer() << 64u32);
    n.div_rem_ceil(r.denom().clone()).0.to_i128()
}
fn fx_of(lo: &Rational, hi: &Rational) -> Option<(i128, i128)> {
    Some((fx_floor(lo)?, fx_ceil(hi)?))
}

pub fn pt_rat(r: Rational) -> Pt {
    let fx = fx_of(&r, &r);
    Arc::new(PtData { id: PtId::Rat(r.clone()), lo: r.clone(), hi: r, alg: None, fx })
}
/// The integer points 0..4 are built once (a point is identified by its value, not by its allocation).
pub fn pt_int(j: i64) -> Pt {
    static SMALL: OnceLock<Vec<Pt>> = OnceLock::new();
    if (0..=4).contains(&j) {
        return SMALL.get_or_init(|| (0..=4).map(|v| pt_rat(Rational::from(v))).collect())[j as usize].clone();
    }
    pt_rat(Rational::from(j))
}
pub fn pt_alg(id: PtId, iso: &Iso, poly: &Arc<Vec<Integer>>) -> Pt {
    if iso.sign_lo == 0 {
        return pt_rat(iso.lo.clone());
    }
    let fx = fx_of(&iso.lo, &iso.hi);
    Arc::new(PtData { id, lo: iso.lo.clone(), hi: iso.hi.clone(), alg: Some((poly.clone(), iso.sign_lo)), fx })
}

/// Ordering of the point p relative to the rational x (exact).
pub fn cmp_pt_rat(p: &Pt, x: &Rational) -> Ordering {
    match &p.alg {
        None => p.lo.cmp(x),
        Some((poly, sign_lo)) => {
            if *x <= p.lo {
                return Ordering::Greater;
            }
            if *x >= p.hi {
                return Ordering::Less;
            }
            let s = sgnr(&eval_rat(poly, x));
            if s == 0 {
                Ordering::Equal
            } else if s == *sign_lo {
                Ordering::Greater
            } else {
                Ordering::Less
            }
        }
    }
}
/// Exact ordering of two points.  Panics (the record is then rejected) if two different irrational
/// points cannot be separated by their enclosures; this cannot give a wrong answer.
pub fn cmp_pt(a: &Pt, b: &Pt) -> Ordering {
    // Prefilter: the fixed-point enclosures contain the rational ones, so if they are disjoint the order is
    // the true one, which every branch below also returns (and none of them would panic).
    if let (Some(x), Some(y)) = (a.fx, b.fx) {
        if x.1 < y.0 {
            return Ordering::Less;
        }
        if x.0 > y.1 {
            return Ordering::Greater;
        }
    }
    if a.id == b.id {
        return Ordering::Equal;
    }
    match (&a.id, &b.id) {
        (PtId::QRoot(i), PtId::QRoot(j)) => return i.cmp(j),
        (PtId::Aux(c, i), PtId::Aux(c2, j)) if c == c2 => return i.cmp(j),
        _ => {}
    }
    if a.alg.is_none() {
        return cmp_pt_rat(b, &a.lo).reverse();
    }
    if b.alg.is_none() {
        return cmp_pt_rat(a, &b.lo);
    }
    if a.hi < b.lo {
        Ordering::Less
    } else if a.lo > b.hi {
        Ordering::Greater
    } else {
        panic!("cannot separate two irrational points {:?} and {:?}", a.id, b.id)
    }
}

pub struct AuxPoly {
    pub name: String,
    pub c: Vec<Integer>,
    pub dc: Vec<Integer>,
    pub deg: usize,
    pub roots: Vec<Pt>,
    /// sum of the roots
    pub trace: Integer,
    /// sum of the squares of the roots
    pub p2: Integer,
    /// q(j) for j = 0..4
    pub val: [Integer; 5],
    /// usable in leaf mode (the first thirteen)
    pub leaf: bool,
}
pub struct Table {
    pub polys: Vec<AuxPoly>,
    pub idx: HashMap<String, usize>,
    /// |Res(q_a, q_b)|
    pub res: Vec<Vec<Integer>>,
    /// The polynomial whose roots are 4 - the roots of this one (itself, another polynomial of the table, or none): root k of
    /// this one and root deg-1-k of that one add up to 4, because y -> 4 - y reverses the order.  Proved exactly when the
    /// table is built.
    pub refl: Vec<Option<usize>>,
}

// The table is input data (certify2.py, header comment and table, lines 35-51): name, coefficients, leaf mode.
const RAW: &[(&str, &[i64], bool)] = &[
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

type Ival = (Rational, Rational);
fn imul(a: &Ival, b: &Ival) -> Ival {
    let p = [(&a.0 * &b.0).complete(), (&a.0 * &b.1).complete(), (&a.1 * &b.0).complete(), (&a.1 * &b.1).complete()];
    let lo = p.iter().min().unwrap().clone();
    let hi = p.iter().max().unwrap().clone();
    (lo, hi)
}
/// Proves that the monic integer polynomial c, whose roots are isolated in `roots`, is irreducible over Q.
/// A factor over Q of a monic integer polynomial is, up to a constant, a monic integer polynomial (Gauss),
/// and its roots are a subset of the roots.  For every subset of size 1..deg/2 the coefficients of
/// prod (y - r) are enclosed by interval arithmetic; if one enclosure contains no integer the subset is
/// not a factor; otherwise the only possible integer polynomial is tested by exact division.
fn prove_irreducible(c: &[Integer], roots: &[Iso]) -> Result<(), String> {
    let d = c.len() - 1;
    for mask in 1u32..(1u32 << d) {
        let k = mask.count_ones() as usize;
        if k > d / 2 {
            continue;
        }
        let mut poly: Vec<Ival> = vec![(Rational::from(1), Rational::from(1))];
        for (i, r) in roots.iter().enumerate() {
            if mask >> i & 1 == 1 {
                // poly * (y - r)
                let mr: Ival = ((-&r.hi).complete(), (-&r.lo).complete());
                let mut nw: Vec<Ival> = Vec::with_capacity(poly.len() + 1);
                for j in 0..=poly.len() {
                    let mut lo = Rational::new();
                    let mut hi = Rational::new();
                    if j < poly.len() {
                        lo += &poly[j].0;
                        hi += &poly[j].1;
                    }
                    if j > 0 {
                        let p = imul(&poly[j - 1], &mr);
                        lo += p.0;
                        hi += p.1;
                    }
                    nw.push((lo, hi));
                }
                poly = nw;
            }
        }
        let mut cand: Vec<Integer> = Vec::new();
        let mut possible = true;
        for (lo, hi) in &poly {
            let fl = lo.clone().ceil();
            let n = fl.numer().clone();
            if Rational::from(n.clone()) > *hi {
                possible = false;
                break;
            }
            if Rational::from((&n + Integer::from(1))) <= *hi {
                return Err("coefficient enclosure too wide for the irreducibility proof".into());
            }
            cand.push(n);
        }
        if possible && divides_monic(&cand, c) {
            return Err(format!("reducible: divisible by {:?}", cand));
        }
    }
    Ok(())
}

fn build_table() -> Table {
    let mut polys: Vec<AuxPoly> = Vec::new();
    let mut idx = HashMap::new();
    for (ci, (name, raw, leaf)) in RAW.iter().enumerate() {
        let c = ints(raw);
        assert!(c[0] == 1, "{}: not monic", name);
        assert!(c.len() >= 3, "{}: degree below 2", name);
        let iso = isolate_0_4(&c).unwrap_or_else(|e| panic!("{}: {}", name, e));
        for r in &iso {
            assert!(r.sign_lo != 0, "{}: rational root", name);
        }
        prove_irreducible(&c, &iso).unwrap_or_else(|e| panic!("{}: {}", name, e));
        let arc = Arc::new(c.clone());
        let roots: Vec<Pt> = iso.iter().enumerate().map(|(k, r)| pt_alg(PtId::Aux(ci, k), r, &arc)).collect();
        let trace = (-&c[1]).complete();
        let p2 = (&c[1] * &c[1]).complete() - (&c[2] * Integer::from(2));
        let val = [eval_int(&c, 0), eval_int(&c, 1), eval_int(&c, 2), eval_int(&c, 3), eval_int(&c, 4)];
        idx.insert(name.to_string(), ci);
        polys.push(AuxPoly { name: name.to_string(), dc: deriv(&c), deg: c.len() - 1, c, roots, trace, p2, val, leaf: *leaf });
    }
    // all roots of the table are pairwise separated by their enclosures (needed to sort cut points)
    let mut all: Vec<&Pt> = polys.iter().flat_map(|p| p.roots.iter()).collect();
    all.sort_by(|a, b| a.lo.cmp(&b.lo));
    for w in all.windows(2) {
        assert!(w[0].hi < w[1].lo, "two table roots are not separated: {:?} {:?}", w[0].id, w[1].id);
    }
    let n = polys.len();
    let mut res = vec![vec![Integer::new(); n]; n];
    for a in 0..n {
        for b in 0..n {
            if a != b {
                res[a][b] = resultant_abs(&polys[a].c, &polys[b].c);
                assert!(sgn(&res[a][b]) > 0);
            }
        }
    }
    let mut refl: Vec<Option<usize>> = vec![None; n];
    for a in 0..n {
        let m = mirror_poly(&polys[a].c);
        for b in 0..n {
            if polys[b].c == m {
                // an exact identity of integer polynomials; the roots are simple and separated, so the map y -> 4 - y
                // permutes the roots of b onto those of a in reverse order.  Check it against the enclosures.
                let d = polys[a].deg;
                for k in 0..d {
                    let (ra, rb) = (&polys[a].roots[k], &polys[b].roots[d - 1 - k]);
                    assert!(Rational::from(4) - &ra.hi <= rb.hi && Rational::from(4) - &ra.lo >= rb.lo, "{}.{} and {}.{} do not add up to 4", polys[a].name, k, polys[b].name, d - 1 - k);
                }
                refl[a] = Some(b);
            }
        }
    }
    Table { polys, idx, res, refl }
}

static TABLE: OnceLock<Table> = OnceLock::new();
pub fn table() -> &'static Table {
    TABLE.get_or_init(build_table)
}
static LOGS: OnceLock<LogCtx> = OnceLock::new();
pub fn logs() -> &'static LogCtx {
    LOGS.get_or_init(LogCtx::new)
}

/// A real number  c + sum of coef * (root of a table polynomial), kept exactly.  Other irrational points are
/// enclosed at once on the side that makes the number larger.
#[derive(Clone)]
pub struct LinForm {
    pub c: Rational,
    aux: BTreeMap<(usize, usize), Rational>,
}
impl LinForm {
    pub fn new() -> LinForm {
        LinForm { c: Rational::new(), aux: BTreeMap::new() }
    }
    /// adds coef * p
    pub fn add(&mut self, p: &Pt, coef: &Rational) {
        match (&p.id, &p.alg) {
            (PtId::Aux(ci, k), Some(_)) => {
                *self.aux.entry((*ci, *k)).or_insert_with(Rational::new) += coef;
            }
            _ => {
                let s = sgnr(coef);
                if s > 0 {
                    self.c += (coef * &p.hi).complete();
                } else if s < 0 {
                    self.c += (coef * &p.lo).complete();
                }
            }
        }
    }
    /// adds another form
    pub fn merge(&mut self, o: &LinForm) {
        self.c += &o.c;
        for (k, a) in &o.aux {
            *self.aux.entry(*k).or_insert_with(Rational::new) += a;
        }
    }
    /// An upper bound of the number.  Per polynomial, the part of the coefficients that is common to all its
    /// roots is replaced by the exact trace (DERIVATION2 section 9); the rest, which is >= 0, uses the upper
    /// ends of the enclosures.  So a full set of conjugates with equal coefficients is exact.
    /// Where the table holds a polynomial and its mirror image (y -> 4 - y, `Table::refl`), the roots of the two are
    /// the same numbers up to that map, and the form is also written with one polynomial of the pair eliminated; the
    /// least of the bounds is returned.  Every one of them is an upper bound of the same number, and `upper_plain`
    /// is among them, so this never exceeds `upper_plain`: nothing accepted before is refused now.   `upper_mirrored` is the bound with
    /// the mirror images alone.
    pub fn upper(&self) -> Rational {
        self.upper_mirrored().min(self.upper_plain())
    }
    /// The bound with the mirror images, whatever the old bound is: the least of the bounds described at `upper`.
    pub fn upper_mirrored(&self) -> Rational {
        let tab = table();
        let mut out = self.c.clone();
        let mut per: BTreeMap<usize, Vec<Rational>> = BTreeMap::new();
        for ((ci, k), a) in &self.aux {
            let v = per.entry(*ci).or_insert_with(|| vec![Rational::new(); tab.polys[*ci].deg]);
            v[*k] = a.clone();
        }
        let mut done: Vec<usize> = Vec::new();
        for (ci, vi) in &per {
            if done.contains(ci) {
                continue;
            }
            done.push(*ci);
            match tab.refl[*ci] {
                None => out += upper_part(tab, *ci, vi),
                Some(p) if p == *ci => {
                    // y_k = 4 - y_(d-1-k): every term of the polynomial written with the roots in the other order
                    let d = vi.len();
                    let w: Vec<Rational> = (0..d).map(|k| -vi[d - 1 - k].clone()).collect();
                    let shifted = Rational::from(4) * vi.iter().fold(Rational::new(), |s, x| s + x);
                    let mut best = upper_part(tab, *ci, vi).min(shifted + upper_part(tab, *ci, &w));
                    if d % 2 == 0 {
                        // every pair (k, d-1-k) written with the first root: a*y_k + b*(4 - y_k) = (a - b)*y_k + 4b, so only
                        // the first d/2 roots are free; each one is bounded by the end of its enclosure that its sign asks for
                        let h = d / 2;
                        let mut half = Rational::new();
                        for k in 0..h {
                            let b = &vi[d - 1 - k];
                            half += Rational::from(4) * b;
                            let z = (&vi[k] - b).complete();
                            let r = &tab.polys[*ci].roots[k];
                            half += if sgnr(&z) > 0 { (&z * &r.hi).complete() } else { (&z * &r.lo).complete() };
                        }
                        best = best.min(half);
                    }
                    out += best;
                }
                Some(p) => {
                    done.push(p);
                    let vj = per.get(&p).cloned().unwrap_or_else(|| vec![Rational::new(); tab.polys[p].deg]);
                    let d = vi.len();
                    let zero = || vec![Rational::new(); d];
                    // the root number m of p is 4 - the root number d-1-m of ci, and the other way round
                    let into_i: Vec<Rational> = (0..d).map(|k| (&vi[k] - &vj[d - 1 - k]).complete()).collect();
                    let into_j: Vec<Rational> = (0..d).map(|k| (&vj[k] - &vi[d - 1 - k]).complete()).collect();
                    let (si, sj) = (vi.iter().fold(Rational::new(), |s, x| s + x), vj.iter().fold(Rational::new(), |s, x| s + x));
                    let plain = upper_part(tab, *ci, vi) + upper_part(tab, p, &vj);
                    let only_i = Rational::from(4) * sj + upper_part(tab, *ci, &into_i) + upper_part(tab, p, &zero());
                    let only_j = Rational::from(4) * si + upper_part(tab, p, &into_j) + upper_part(tab, *ci, &zero());
                    out += plain.min(only_i).min(only_j);
                }
            }
        }
        out
    }
    /// The bound without the mirror images: the upper bound that the checker used before `upper` knew them.
    pub fn upper_plain(&self) -> Rational {
        let tab = table();
        let mut out = self.c.clone();
        let mut per: BTreeMap<usize, Vec<Rational>> = BTreeMap::new();
        for ((ci, k), a) in &self.aux {
            let v = per.entry(*ci).or_insert_with(|| vec![Rational::new(); tab.polys[*ci].deg]);
            v[*k] = a.clone();
        }
        for (ci, v) in &per {
            out += upper_part(tab, *ci, v);
        }
        out
    }
}

/// The part of the bound that belongs to polynomial number ci whose roots have the coefficients v: the common
/// part (the smallest coefficient) times the exact trace, and the rest, which is >= 0, times the upper ends.
fn upper_part(tab: &Table, ci: usize, v: &[Rational]) -> Rational {
    let a0 = v.iter().min().unwrap().clone();
    let mut out = (&a0 * &tab.polys[ci].trace).complete();
    for (k, a) in v.iter().enumerate() {
        let d = (a - &a0).complete();
        if sgnr(&d) > 0 {
            out += d * &tab.polys[ci].roots[k].hi;
        }
    }
    out
}

/// The coefficients of the monic polynomial whose roots are 4 - the roots of c: (-1)^d c(4 - y).
fn mirror_poly(c: &[Integer]) -> Vec<Integer> {
    let d = c.len() - 1;
    // Horner: acc <- acc * (4 - y) + coefficient, highest power first
    let mut acc: Vec<Integer> = vec![c[0].clone()];
    for a in &c[1..] {
        let mut nw: Vec<Integer> = vec![Integer::new(); acc.len() + 1];
        for (i, x) in acc.iter().enumerate() {
            nw[i] -= x;
            nw[i + 1] += Integer::from(x * 4);
        }
        *nw.last_mut().unwrap() += a;
        acc = nw;
    }
    if d % 2 == 1 {
        for x in acc.iter_mut() {
            *x = -x.clone();
        }
    }
    acc
}

#[cfg(test)]
mod mirror_tests {
    use super::*;

    fn root(name: &str, k: usize) -> Pt {
        let t = table();
        t.polys[t.idx[name]].roots[k].clone()
    }
    fn int(v: i64) -> Rational {
        Rational::from(v)
    }

    /// which polynomials are the mirror image (y -> 4 - y) of which: an exact identity of integer polynomials
    #[test]
    fn the_mirror_images_in_the_table_are_these() {
        let t = table();
        let mut pairs: Vec<(String, String)> = Vec::new();
        let mut none: Vec<String> = Vec::new();
        for (a, p) in t.polys.iter().enumerate() {
            match t.refl[a] {
                Some(b) => pairs.push((p.name.clone(), t.polys[b].name.clone())),
                None => none.push(p.name.clone()),
            }
        }
        let want = |a: &str, b: &str| pairs.contains(&(a.to_string(), b.to_string()));
        for (a, b) in [("c5", "c10"), ("c7", "c14"), ("c9", "c18"), ("c11", "c22"), ("c13", "c26"), ("c15", "c30"), ("c21", "c42")] {
            assert!(want(a, b) && want(b, a), "{} and {} are mirror images", a, b);
        }
        for a in ["c8", "c12", "c16", "c20", "c24", "c28", "c36"] {
            assert!(want(a, a), "{} is its own mirror image", a);
        }
        assert_eq!(none, vec!["c17".to_string(), "c19".to_string()]);
        assert_eq!(pairs.len() + none.len(), t.polys.len());
    }

    #[test]
    fn mirror_poly_of_c7_is_c14_and_twice_is_the_identity() {
        let t = table();
        let c7 = &t.polys[t.idx["c7"]].c;
        assert_eq!(&mirror_poly(c7), &t.polys[t.idx["c14"]].c);
        assert_eq!(&mirror_poly(&mirror_poly(c7)), c7);
    }

    /// the two roots that must add up to 4 do so within their enclosures, for every pair of the table
    #[test]
    fn the_roots_of_a_mirror_pair_add_up_to_four() {
        let t = table();
        for (a, p) in t.polys.iter().enumerate() {
            let b = t.refl[a].map(|b| &t.polys[b]);
            if let Some(q) = b {
                for k in 0..p.deg {
                    let (x, y) = (&p.roots[k], &q.roots[p.deg - 1 - k]);
                    assert!(int(4) >= (&x.lo + &y.lo).complete() && int(4) <= (&x.hi + &y.hi).complete());
                }
            }
        }
    }

    /// the case of the cells that stopped without a certificate: c14.0 + c7.2 - 4 is exactly 0
    #[test]
    fn a_pair_of_mirror_roots_is_exact() {
        let mut f = LinForm::new();
        f.add(&root("c14", 0), &int(1));
        f.add(&root("c7", 2), &int(1));
        f.c -= int(4);
        assert!(sgnr(&f.upper_plain()) > 0, "the bound without the mirror images is above 0");
        assert_eq!(f.upper_mirrored(), Rational::new());
        let mut g = LinForm::new();
        g.add(&root("c14", 2), &int(1));
        g.add(&root("c7", 0), &int(1));
        g.c -= int(4);
        assert_eq!(g.upper_mirrored(), Rational::new());
    }

    /// all three indices, mixed signs, either side: the sum is exactly 4 times the sum of the coefficients
    #[test]
    fn all_indices_with_mixed_signs() {
        for x in [[3i64, -2, 5], [-1, -1, -1], [0, 7, -7], [2, 2, 2]] {
            let total: i64 = x.iter().sum();
            for sign in [1i64, -1] {
                let mut f = LinForm::new();
                for j in 0..3 {
                    f.add(&root("c14", j), &int(sign * x[j]));
                    f.add(&root("c7", 2 - j), &int(sign * x[j]));
                }
                assert_eq!(f.upper_mirrored(), int(4 * sign * total), "x = {:?}, sign {}", x, sign);
            }
        }
    }

    /// a polynomial that is its own mirror image: y_k + y_(d-1-k) = 4
    #[test]
    fn a_self_mirrored_polynomial() {
        let mut f = LinForm::new();
        f.add(&root("c16", 0), &int(1));
        f.add(&root("c16", 3), &int(1));
        f.c -= int(4);
        assert_eq!(f.upper_mirrored(), Rational::new());
        let mut g = LinForm::new();
        g.add(&root("c16", 1), &int(-2));
        g.add(&root("c16", 2), &int(-2));
        assert_eq!(g.upper_mirrored(), int(-8));
    }

    /// two roots that are not mirror images are not combined: the bound stays above the number (soundness), and not above
    /// what it was
    #[test]
    fn a_wrong_pairing_is_not_collapsed() {
        let mut f = LinForm::new();
        f.add(&root("c14", 0), &int(1));
        f.add(&root("c7", 0), &int(1));
        f.c -= int(4);
        let lower = lower_value(&f);
        assert!(f.upper_mirrored() >= lower && f.upper_mirrored() <= f.upper_plain());
        assert!(sgnr(&f.upper_mirrored()) < 0, "0.75 + 0.19 - 4 is negative; it is only not 0 - 4 + 4");
    }

    /// a lower bound of the value of the form from the enclosures
    fn lower_value(f: &LinForm) -> Rational {
        let t = table();
        let mut v = f.c.clone();
        for ((ci, k), a) in &f.aux {
            let r = &t.polys[*ci].roots[*k];
            v += if sgnr(a) > 0 { (a * &r.lo).complete() } else { (a * &r.hi).complete() };
        }
        v
    }

    /// random forms over the whole table: never above the old bound, never below the number
    #[test]
    fn random_forms_stay_between_the_number_and_the_old_bound() {
        let t = table();
        let mut s: u64 = 0x9E3779B97F4A7C15;
        let mut next = move || {
            s ^= s << 13;
            s ^= s >> 7;
            s ^= s << 17;
            s
        };
        let mut improved = 0;
        for _ in 0..400 {
            let mut f = LinForm::new();
            f.c = Rational::from((next() % 9) as i64 - 4);
            for _ in 0..(next() % 14) {
                let ci = (next() % t.polys.len() as u64) as usize;
                let k = (next() % t.polys[ci].deg as u64) as usize;
                // half of the terms come with their mirror image, with a related coefficient
                let a = (next() % 7) as i64 - 3;
                f.add(&t.polys[ci].roots[k], &int(a));
                if next() % 2 == 0 {
                    if let Some(b) = t.refl[ci] {
                        f.add(&t.polys[b].roots[t.polys[ci].deg - 1 - k], &int(a));
                    }
                }
            }
            let (u, p, l) = (f.upper_mirrored(), f.upper_plain(), lower_value(&f));
            assert!(u <= p, "the bound grew");
            assert!(u >= l, "the bound is below the number");
            if u < p {
                improved += 1;
            }
        }
        assert!(improved > 20, "only {} of 400 forms improved: the test does not exercise the mirror images", improved);
    }
}
