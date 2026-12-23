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
    Table { polys, idx, res }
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
    pub fn upper(&self) -> Rational {
        let tab = table();
        let mut out = self.c.clone();
        let mut per: BTreeMap<usize, Vec<Rational>> = BTreeMap::new();
        for ((ci, k), a) in &self.aux {
            let v = per.entry(*ci).or_insert_with(|| vec![Rational::new(); tab.polys[*ci].deg]);
            v[*k] = a.clone();
        }
        for (ci, v) in &per {
            let a0 = v.iter().min().unwrap().clone();
            out += (&a0 * &tab.polys[*ci].trace).complete();
            for (k, a) in v.iter().enumerate() {
                let d = (a - &a0).complete();
                if sgnr(&d) > 0 {
                    out += d * &tab.polys[*ci].roots[k].hi;
                }
            }
        }
        out
    }
}
