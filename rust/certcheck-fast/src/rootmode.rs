//! Root mode: patterns of the roots of Q and W~ (DERIVATION2 sections 8-10, 13, 14).
use crate::num::*;
use crate::table::*;
use rug::{Complete, Integer, Rational};
use std::cmp::Ordering;
use std::collections::{BTreeMap, HashMap};

/// P = z^d + k z^(d-1) + ...; the search has k = 2.
pub const TRACE_K: i64 = 2;

pub fn case_ed(case: &str) -> Result<(usize, usize), String> {
    match case {
        "A0" => Ok((1, 0)),
        "A1" => Ok((1, 1)),
        "B0" => Ok((0, 0)),
        "B1" => Ok((0, 1)),
        _ => Err(format!("unknown case {}", case)),
    }
}

#[derive(Clone, Debug)]
pub struct Cell {
    pub t: usize,
    pub e: usize,
    pub d: usize,
    pub l: i64,
    pub mask: u32,
    /// J: the integer sites 1, 2, 3 at which Q vanishes
    pub sites: Vec<u8>,
    /// degree of W~ and of Q~
    pub m: usize,
    pub b0: bool,
    pub case: String,
}
impl Cell {
    pub fn new(t: i64, case: &str, l: i64, mask: i64) -> Result<Cell, String> {
        let (e, d) = case_ed(case)?;
        if !(1..=200).contains(&t) {
            return Err(format!("t = {} out of range", t));
        }
        if l < 1 {
            return Err(format!("L = {} is not positive", l));
        }
        if !(0..8).contains(&mask) {
            return Err(format!("mask = {} out of range", mask));
        }
        let sites: Vec<u8> = (1u8..=3).filter(|j| (mask >> (j - 1)) & 1 == 1).collect();
        let t = t as usize;
        if sites.len() > t {
            return Err("more sites than roots".into());
        }
        Ok(Cell { t, e, d, l, mask: mask as u32, sites, m: t + e + d, b0: e == 0 && d == 0, case: case.to_string() })
    }
    pub fn key(&self) -> String {
        format!("{}|{}|{}|{}|", self.t, self.case, self.l, self.mask)
    }
}

#[derive(Clone, Debug)]
pub struct Pat {
    pub cls: [u8; 2],
    pub gst: BTreeMap<String, String>,
    pub cuts: Vec<String>,
    pub counts: Vec<u32>,
    pub wpos: BTreeMap<String, u32>,
}
impl Pat {
    pub fn key(&self) -> String {
        let mut s = String::with_capacity(160);
        s.push((b'0' + self.cls[0]) as char);
        s.push((b'0' + self.cls[1]) as char);
        s.push('|');
        for (k, v) in &self.gst {
            s.push_str(k);
            s.push('=');
            s.push_str(v);
            s.push(',');
        }
        s.push('|');
        for c in &self.cuts {
            s.push_str(c);
            s.push(',');
        }
        s.push('|');
        for c in &self.counts {
            s.push_str(&c.to_string());
            s.push(',');
        }
        s.push('|');
        for (k, v) in &self.wpos {
            s.push_str(k);
            s.push('=');
            s.push_str(&v.to_string());
            s.push(',');
        }
        s
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Kind {
    Site(u8),
    Aux(usize, usize),
    Rat,
}
/// Parses a point name: "s<j>" (integer site), "c<N>.<k>" (root k of q_N), "r<N>/<D>" (rational cut).
/// A rational point is accepted only in lowest terms with D >= 2, inside (0, 4) and with D not dividing L
/// (DERIVATION2 section 13: then it cannot be a root of Q).
pub fn parse_point(name: &str, l: i64) -> Result<(Pt, Kind), String> {
    let tab = table();
    let bad = || format!("bad point name {}", name);
    if let Some(r) = name.strip_prefix('s') {
        let j: u8 = r.parse().map_err(|_| bad())?;
        if j > 4 || format!("s{}", j) != name {
            return Err(bad());
        }
        Ok((pt_int(j as i64), Kind::Site(j)))
    } else if let Some(r) = name.strip_prefix('c') {
        let (a, b) = r.split_once('.').ok_or_else(bad)?;
        let ci = *tab.idx.get(&format!("c{}", a)).ok_or_else(bad)?;
        let k: usize = b.parse().map_err(|_| bad())?;
        if k >= tab.polys[ci].deg || format!("c{}.{}", a, k) != name {
            return Err(bad());
        }
        Ok((tab.polys[ci].roots[k].clone(), Kind::Aux(ci, k)))
    } else if let Some(r) = name.strip_prefix('r') {
        let (a, b) = r.split_once('/').ok_or_else(bad)?;
        let n: i64 = a.parse().map_err(|_| bad())?;
        let d: i64 = b.parse().map_err(|_| bad())?;
        if d < 2 || n < 1 || d.checked_mul(4).map_or(false, |q| n >= q) || format!("r{}/{}", n, d) != name {
            return Err(bad());
        }
        if Integer::from(n).gcd(&Integer::from(d)) != 1 {
            return Err(format!("rational cut {} is not in lowest terms", name));
        }
        if l % d == 0 {
            return Err(format!("rational cut {}: the denominator divides L = {}", name, l));
        }
        Ok((pt_rat(Rational::from((n, d))), Kind::Rat))
    } else {
        Err(bad())
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Role {
    Plain,
    /// a root of Q that is not a free root: a site of the mask or a root of a polynomial in state q
    QFix,
    /// a root of W~: a root of a polynomial in state w
    WFix,
}
pub struct Parsed {
    pub cls: [u8; 2],
    /// declared auxiliary polynomials: (table index, state b'n' | b'q' | b'w')
    pub st: Vec<(usize, u8)>,
    /// residue states m3a (sites 0, 3), m3b (sites 1, 4), m4 (sites 0, 4)
    pub res: [Option<(u8, u8)>; 3],
    pub cuts: Vec<(Pt, Kind, Role)>,
    pub counts: Vec<usize>,
    pub wpos: Vec<(String, Pt, Kind, usize)>,
}
impl Parsed {
    pub fn state(&self, ci: usize) -> Option<u8> {
        self.st.iter().find(|x| x.0 == ci).map(|x| x.1)
    }
}
pub const RES_NAMES: [&str; 3] = ["m3a", "m3b", "m4"];

pub fn parse_pat(cell: &Cell, pat: &Pat) -> Result<Parsed, String> {
    let tab = table();
    if pat.cls[0] > 1 || pat.cls[1] > 1 {
        return Err("parity class outside {0, 1}".into());
    }
    let mut st = Vec::new();
    let mut res = [None, None, None];
    for (k, v) in &pat.gst {
        if let Some(&ci) = tab.idx.get(k) {
            let s = match v.as_str() {
                "n" => b'n',
                "q" => b'q',
                "w" => b'w',
                _ => return Err(format!("unknown state {} of {}", v, k)),
            };
            st.push((ci, s));
        } else if let Some(ri) = RES_NAMES.iter().position(|x| x == k) {
            let b = v.as_bytes();
            let md = if ri == 2 { 4 } else { 3 };
            if b.len() != 2 || b[0] < b'0' || b[1] < b'0' || b[0] - b'0' >= md || b[1] - b'0' >= md {
                return Err(format!("bad residue state {} of {}", v, k));
            }
            res[ri] = Some((b[0] - b'0', b[1] - b'0'));
        } else {
            return Err(format!("unknown key {} in gst", k));
        }
    }
    let state = |ci: usize| st.iter().find(|x| x.0 == ci).map(|x| x.1);
    let mut cuts: Vec<(Pt, Kind, Role)> = Vec::new();
    for name in &pat.cuts {
        let (p, kind) = parse_point(name, cell.l)?;
        let role = match kind {
            Kind::Site(j) => {
                if !(1..=3).contains(&j) {
                    return Err(format!("cut at site {}", j));
                }
                if cell.sites.contains(&j) {
                    Role::QFix
                } else {
                    Role::Plain
                }
            }
            Kind::Aux(ci, _) => match state(ci) {
                Some(b'n') => Role::Plain,
                Some(b'q') => Role::QFix,
                Some(b'w') => Role::WFix,
                _ => return Err(format!("cut {} at a root of an undeclared polynomial", name)),
            },
            Kind::Rat => Role::Plain,
        };
        if let Some(last) = cuts.last() {
            if cmp_pt(&last.0, &p) != Ordering::Less {
                return Err("cut points are not strictly increasing".into());
            }
        }
        cuts.push((p, kind, role));
    }
    for j in &cell.sites {
        if !cuts.iter().any(|c| c.1 == Kind::Site(*j)) {
            return Err(format!("site {} of the mask is not a cut point", j));
        }
    }
    for (ci, s) in &st {
        if *s != b'n' {
            let k = cuts.iter().filter(|c| matches!(c.1, Kind::Aux(x, _) if x == *ci)).count();
            if k != tab.polys[*ci].deg {
                return Err(format!("{} is in state {} but not all its roots are cut points", tab.polys[*ci].name, *s as char));
            }
        }
    }
    if pat.counts.len() != cuts.len() + 1 {
        return Err("counts and cuts do not match".into());
    }
    let mut wpos = Vec::new();
    for (name, c) in &pat.wpos {
        let (p, kind) = parse_point(name, cell.l)?;
        match kind {
            Kind::Rat => return Err("a position of W~ at a rational point".into()),
            Kind::Site(0) => return Err("a position of W~ at site 0".into()),
            _ => {}
        }
        wpos.push((name.clone(), p, kind, *c as usize));
    }
    Ok(Parsed { cls: pat.cls, st, res, cuts, counts: pat.counts.iter().map(|&x| x as usize).collect(), wpos })
}

/// The lower bounds a pattern may assume (DERIVATION2 sections 5, 8, 14).
pub struct Rules {
    /// |U(j)| >= x[j], j = 0..4
    pub x: [u32; 5],
    /// |W~(j)| >= w[j] where a bound is forced
    pub w: [Option<u32>; 5],
}
/// Err(reason) means: the parity class (or a residue state) is impossible, the pattern holds no Pisot unit.
pub fn rules(cell: &Cell, pp: &Parsed) -> Result<Rules, String> {
    let tab = table();
    let in_j = |j: usize| cell.sites.contains(&(j as u8));
    let par_u = |j: usize| if j % 2 == 0 { pp.cls[0] } else { pp.cls[1] };
    // "Q(j) is odd": U(j) is odd and so is every stripped cofactor at j (Q = U * prod (y - j') * prod q)
    let q_odd = |j: usize| -> bool {
        if in_j(j) || par_u(j) == 0 {
            return false;
        }
        for &s in &cell.sites {
            if (j as i64 - s as i64) % 2 == 0 {
                return false;
            }
        }
        for (ci, s) in &pp.st {
            if *s == b'q' && tab.polys[*ci].val[j].is_even() {
                return false;
            }
        }
        true
    };
    if cell.b0 {
        // Theorem 3, case B0: Q(j) is even at even j
        for j in [0usize, 2, 4] {
            if q_odd(j) {
                return Err(format!("B0 with Q({}) odd", j));
            }
        }
    }
    let mut x = [0u32; 5];
    for j in 0..5usize {
        let mut cond: Vec<(u32, u32)> = vec![(2, par_u(j) as u32)];
        if let Some((a, b)) = pp.res[0] {
            if j == 0 {
                cond.push((3, a as u32));
            }
            if j == 3 {
                cond.push((3, b as u32));
            }
        }
        if let Some((a, b)) = pp.res[1] {
            if j == 1 {
                cond.push((3, a as u32));
            }
            if j == 4 {
                cond.push((3, b as u32));
            }
        }
        if let Some((a, b)) = pp.res[2] {
            if j == 0 {
                cond.push((4, a as u32));
            }
            if j == 4 {
                cond.push((4, b as u32));
            }
        }
        match (1u32..=24).find(|n| cond.iter().all(|(md, r)| n % md == *r)) {
            Some(n) => x[j] = n,
            None => return Err(format!("no integer |U({})| has the declared parity and residues", j)),
        }
    }
    let mut w = [None; 5];
    let (e, d) = (cell.e, cell.d);
    for j in 0..5usize {
        w[j] = if in_j(j) {
            Some(if cell.b0 && j == 2 { 1 } else { 2 })
        } else if j == 0 && d == 1 {
            if e == 1 {
                Some(2)
            } else {
                Some(if q_odd(0) { 1 } else { 2 })
            }
        } else if j == 4 && e == 1 {
            if d == 1 {
                Some(2)
            } else {
                Some(if q_odd(4) { 1 } else { 2 })
            }
        } else if j % 2 == 1 {
            if q_odd(j) {
                Some(1)
            } else {
                None
            }
        } else if (e == 1 && d == 0) || (e == 0 && d == 1) {
            if q_odd(j) {
                Some(1)
            } else {
                None
            }
        } else {
            None
        };
    }
    Ok(Rules { x, w })
}

/// A coordinate of the certificate point or a fixed point.
#[derive(Clone)]
pub enum T {
    X(usize),
    P(Pt),
}
pub struct Layout {
    /// number of free roots of Q (coordinates 0..n) and of free roots of W~ (coordinates n..n+nv)
    pub n: usize,
    pub nv: usize,
    /// open interval between two cut points that holds free root i of Q
    pub ybox: Vec<(Pt, Pt)>,
    /// the m roots of Q~ in ascending order
    pub yt: Vec<T>,
    /// the m roots of W~ in ascending order
    pub vt: Vec<T>,
    /// box of each free root of W~ (by its coordinate - n); the last root may have no upper end
    pub vbox: Vec<(Pt, Option<Pt>)>,
    /// (p, c): exactly c roots of W~ lie below p
    pub went: Vec<(Pt, usize)>,
    /// number of roots of Q~ strictly below cut point number i
    pub below: Vec<usize>,
    /// (4): sum of the free roots of Q = b1 - A1/L;  (5): sum of the free roots of W~ = cv
    pub b1: Rational,
    pub cv: Rational,
    /// sum of the squares of the roots of Q that are not free
    pub f2: Rational,
    pub qfix: Vec<usize>,
    pub wfix: Vec<usize>,
}
pub enum Built {
    Ok(Layout),
    /// the pattern contradicts the interlacing (3) by itself: it holds no Pisot unit
    Empty(String),
}

fn pmax(a: Pt, b: &Pt) -> Pt {
    if cmp_pt(&a, b) == Ordering::Less {
        b.clone()
    } else {
        a
    }
}
fn pmin(a: Pt, b: &Pt) -> Pt {
    if cmp_pt(&a, b) == Ordering::Greater {
        b.clone()
    } else {
        a
    }
}

pub fn build(cell: &Cell, pp: &Parsed) -> Result<Built, String> {
    let tab = table();
    let m = cell.m;
    let n: usize = pp.counts.iter().sum();
    let nq = pp.cuts.iter().filter(|c| c.2 == Role::QFix).count();
    if n + nq != cell.t {
        return Err(format!("{} free roots and {} fixed roots of Q, but t = {}", n, nq, cell.t));
    }
    let p0 = pt_int(0);
    let p4 = pt_int(4);
    let mut yt: Vec<T> = Vec::with_capacity(m);
    let mut ybox: Vec<(Pt, Pt)> = Vec::with_capacity(n);
    let mut below = vec![0usize; pp.cuts.len()];
    if cell.d == 1 {
        yt.push(T::P(p0.clone()));
    }
    for a in 0..pp.counts.len() {
        let lo = if a == 0 { p0.clone() } else { pp.cuts[a - 1].0.clone() };
        let hi = if a == pp.cuts.len() { p4.clone() } else { pp.cuts[a].0.clone() };
        for _ in 0..pp.counts[a] {
            yt.push(T::X(ybox.len()));
            ybox.push((lo.clone(), hi.clone()));
        }
        if a < pp.cuts.len() {
            below[a] = yt.len();
            if pp.cuts[a].2 == Role::QFix {
                yt.push(T::P(pp.cuts[a].0.clone()));
            }
        }
    }
    if cell.e == 1 {
        yt.push(T::P(p4.clone()));
    }
    assert!(yt.len() == m);
    // roots of W~ fixed by a state w: the root r with b roots of Q~ below it is v_b (1-based), by (3)
    let mut vfix: Vec<Option<Pt>> = vec![None; m];
    for (a, c) in pp.cuts.iter().enumerate() {
        if c.2 == Role::WFix {
            let b = below[a];
            if b == 0 {
                return Ok(Built::Empty("a root of W~ below every root of Q~".into()));
            }
            if vfix[b - 1].is_some() {
                return Ok(Built::Empty("two roots of W~ between two consecutive roots of Q~".into()));
            }
            vfix[b - 1] = Some(c.0.clone());
        }
    }
    let mut vt: Vec<T> = Vec::with_capacity(m);
    let mut vfree: Vec<usize> = Vec::new();
    for k in 0..m {
        match &vfix[k] {
            Some(p) => vt.push(T::P(p.clone())),
            None => {
                vt.push(T::X(n + vfree.len()));
                vfree.push(k);
            }
        }
    }
    let nv = vfree.len();
    // positions of W~
    let mut went: Vec<(Pt, usize)> = Vec::new();
    for (name, p, kind, c) in &pp.wpos {
        let (b, isroot) = if *kind == Kind::Site(4) {
            if cell.e == 1 {
                (m - 1, true)
            } else {
                (m, false)
            }
        } else {
            let a = match pp.cuts.iter().position(|x| x.1 == *kind) {
                Some(a) => a,
                None => return Err(format!("position of W~ at {}, which is not a cut point", name)),
            };
            match pp.cuts[a].2 {
                Role::WFix => return Err(format!("position of W~ at its own root {}", name)),
                Role::QFix => (below[a], true),
                Role::Plain => (below[a], false),
            }
        };
        let ok = if isroot { *c == b } else { *c == b || *c + 1 == b };
        if !ok {
            return Ok(Built::Empty(format!("{} roots of W~ below {} contradicts the interlacing", c, name)));
        }
        for k in 0..m {
            if let Some(r) = &vfix[k] {
                match cmp_pt(r, p) {
                    Ordering::Less => {
                        if k + 1 > *c {
                            return Ok(Built::Empty(format!("position of W~ at {} contradicts a fixed root", name)));
                        }
                    }
                    Ordering::Greater => {
                        if k < *c {
                            return Ok(Built::Empty(format!("position of W~ at {} contradicts a fixed root", name)));
                        }
                    }
                    Ordering::Equal => return Err(format!("position of W~ at its own root {}", name)),
                }
            }
        }
        went.push((p.clone(), *c));
    }
    // boxes of the free roots of W~
    let ylo = |k: usize| -> Pt {
        match &yt[k] {
            T::P(p) => p.clone(),
            T::X(i) => ybox[*i].0.clone(),
        }
    };
    let yhi = |k: usize| -> Pt {
        match &yt[k] {
            T::P(p) => p.clone(),
            T::X(i) => ybox[*i].1.clone(),
        }
    };
    let mut vbox: Vec<(Pt, Option<Pt>)> = Vec::with_capacity(nv);
    for &k in &vfree {
        let mut lo = ylo(k);
        let mut hi: Option<Pt> = if k + 1 < m { Some(yhi(k + 1)) } else { None };
        for (p, c) in &went {
            if k >= *c {
                lo = pmax(lo, p);
            } else {
                hi = Some(match hi {
                    Some(h) => pmin(h, p),
                    None => p.clone(),
                });
            }
        }
        for j in 0..m {
            if let Some(r) = &vfix[j] {
                if j < k {
                    lo = pmax(lo, r);
                } else {
                    hi = Some(match hi {
                        Some(h) => pmin(h, r),
                        None => r.clone(),
                    });
                }
            }
        }
        if let Some(h) = &hi {
            if cmp_pt(&lo, h) != Ordering::Less {
                return Ok(Built::Empty("a root of W~ has an empty interval".into()));
            }
        }
        vbox.push((lo, hi));
    }
    let mut b1 = Rational::from(2 * cell.t as i64);
    let mut f2 = Rational::new();
    for &j in &cell.sites {
        b1 -= Rational::from(j as i64);
        f2 += Rational::from((j as i64) * (j as i64));
    }
    let mut cv = Rational::from(2 * cell.t as i64 + 3 * cell.e as i64 + cell.d as i64 - TRACE_K) - Rational::from((cell.l, 2));
    let mut qfix = Vec::new();
    let mut wfix = Vec::new();
    for (ci, s) in &pp.st {
        if *s == b'q' {
            b1 -= Rational::from(tab.polys[*ci].trace.clone());
            f2 += Rational::from(tab.polys[*ci].p2.clone());
            qfix.push(*ci);
        } else if *s == b'w' {
            cv -= Rational::from(tab.polys[*ci].trace.clone());
            wfix.push(*ci);
        }
    }
    Ok(Built::Ok(Layout { n, nv, ybox, yt, vt, vbox, went, below, b1, cv, f2, qfix, wfix }))
}

/// A strict linear inequality of the pattern: pos - neg > 0.
pub struct Slack {
    pub pos: T,
    pub neg: T,
}
impl Layout {
    /// The strict linear inequalities of the pattern, in the numbering of the certificate files (field "kap"):
    /// for each free root of Q: above the lower end of its interval, below the upper end;
    /// for each root k of W~ (fixed ones included): above root k of Q~, below root k+1 of Q~   (interlacing (3));
    /// for each position (p, c), in the order of the keys: root c of W~ below p, root c+1 of W~ above p.
    /// An inequality between two fixed points gets no number.
    /// The numbering is not in DERIVATION2; it was recovered from the certificate files.  Soundness does not
    /// depend on it: every entry is a strict inequality that holds on the pattern.
    pub fn slacks(&self) -> Vec<Slack> {
        let m = self.yt.len();
        let mut v = Vec::new();
        for i in 0..self.n {
            v.push(Slack { pos: T::X(i), neg: T::P(self.ybox[i].0.clone()) });
            v.push(Slack { pos: T::P(self.ybox[i].1.clone()), neg: T::X(i) });
        }
        let mut cand = Vec::new();
        for k in 0..m {
            cand.push(Slack { pos: self.vt[k].clone(), neg: self.yt[k].clone() });
            if k + 1 < m {
                cand.push(Slack { pos: self.yt[k + 1].clone(), neg: self.vt[k].clone() });
            }
        }
        for (p, c) in &self.went {
            if *c >= 1 {
                cand.push(Slack { pos: T::P(p.clone()), neg: self.vt[*c - 1].clone() });
            }
            if *c < m {
                cand.push(Slack { pos: self.vt[*c].clone(), neg: T::P(p.clone()) });
            }
        }
        for s in cand {
            if matches!(s.pos, T::X(_)) || matches!(s.neg, T::X(_)) {
                v.push(s);
            }
        }
        v
    }
    /// true if the box of the free roots cannot meet (4) for this A1, or cannot meet (5).
    /// The boxes are open, so a sum of ends equal to the target is empty too; sums of conjugate cut points
    /// are exact (their trace), other irrational ends are enclosed on the side that keeps the pattern.
    pub fn empty_sums(&self, cell: &Cell, a1: i64) -> bool {
        let target = &self.b1 - Rational::from((a1, cell.l));
        if self.n == 0 {
            if sgnr(&target) != 0 {
                return true;
            }
        } else {
            let one = Rational::from(1);
            let mone = Rational::from(-1);
            // target - (sum of the lower ends) <= 0, or (sum of the upper ends) - target <= 0
            let mut f = LinForm::new();
            f.c += &target;
            for (a, _) in &self.ybox {
                f.add(a, &mone);
            }
            if sgnr(&f.upper_plain()) <= 0 {
                return true;
            }
            let mut f = LinForm::new();
            f.c -= &target;
            for (_, b) in &self.ybox {
                f.add(b, &one);
            }
            if sgnr(&f.upper_plain()) <= 0 {
                return true;
            }
        }
        self.empty_v()
    }
    /// The part of `empty_sums` that does not depend on A1, computed once per pattern.  LinForm::upper is
    /// c + (a term that does not depend on c), so upper(f0 + target) = upper(f0) + target exactly: the
    /// results of `SumsCtx::empty` and `empty_sums` are the same for every A1.  The two upper bounds are
    /// first enclosed in fixed point (`upper_enclosure`); the exact rationals are computed only when an
    /// enclosure does not decide.
    pub fn sums_ctx(&self, cell: &Cell) -> SumsCtx {
        let enc = if self.n > 0 {
            match (upper_enclosure(self.ybox.iter().map(|b| &b.0), -1), upper_enclosure(self.ybox.iter().map(|b| &b.1), 1), fx_floor(&self.b1), fx_ceil(&self.b1)) {
                (Some(lo), Some(hi), Some(b0), Some(b1)) => Some((lo, hi, (b0, b1))),
                _ => None,
            }
        } else {
            None
        };
        SumsCtx { n0: self.n == 0, b1: self.b1.clone(), l: cell.l, enc, ybox: self.ybox.clone(), exact: std::cell::OnceCell::new(), ev: self.empty_v_fast() }
    }
    /// The same as empty_v, with the two LinForm upper bounds first enclosed in fixed point.
    pub fn empty_v_fast(&self) -> bool {
        if self.nv == 0 {
            return sgnr(&self.cv) != 0;
        }
        let cv = match (fx_floor(&self.cv), fx_ceil(&self.cv)) {
            (Some(a), Some(b)) => (a, b),
            _ => return self.empty_v(),
        };
        // first test: upper(cv - sum of the lower ends) <= 0
        let t1 = match upper_enclosure(self.vbox.iter().map(|b| &b.0), -1) {
            Some(e) => {
                // checked: an overflow leaves the decision to the exact test
                match (e.0.checked_add(cv.0), e.1.checked_add(cv.1)) {
                    (Some(lo), Some(hi)) => {
                        if hi <= 0 {
                            Some(true)
                        } else if lo > 0 {
                            Some(false)
                        } else {
                            None
                        }
                    }
                    _ => None,
                }
            }
            None => None,
        };
        match t1 {
            Some(true) => return true,
            Some(false) => {}
            None => return self.empty_v(),
        }
        if self.vbox.iter().all(|b| b.1.is_some()) {
            match upper_enclosure(self.vbox.iter().map(|b| b.1.as_ref().unwrap()), 1) {
                Some(e) => {
                    let (lo, hi) = match (e.0.checked_sub(cv.1), e.1.checked_sub(cv.0)) {
                        (Some(lo), Some(hi)) => (lo, hi),
                        _ => return self.empty_v(),
                    };
                    if hi <= 0 {
                        return true;
                    } else if lo > 0 {
                        return false;
                    }
                    return self.empty_v();
                }
                None => return self.empty_v(),
            }
        }
        false
    }
    pub fn empty_v(&self) -> bool {
        if self.nv == 0 {
            return sgnr(&self.cv) != 0;
        }
        let one = Rational::from(1);
        let mone = Rational::from(-1);
        let mut f = LinForm::new();
        f.c += &self.cv;
        for (a, _) in &self.vbox {
            f.add(a, &mone);
        }
        if sgnr(&f.upper_plain()) <= 0 {
            return true;
        }
        if self.vbox.iter().all(|b| b.1.is_some()) {
            let mut f = LinForm::new();
            f.c -= &self.cv;
            for (_, b) in &self.vbox {
                f.add(b.as_ref().unwrap(), &one);
            }
            if sgnr(&f.upper_plain()) <= 0 {
                return true;
            }
        }
        false
    }
}

/// Fixed-point (2^-64) enclosure [lo, hi] of LinForm::upper of the form  sum coef * p  over the points, for
/// coef = +1 or -1 (the forms of empty_sums and empty_v).  LinForm::add puts a root of a table polynomial
/// into its own coefficient and adds coef * hi (coef > 0) or coef * lo (coef < 0) of any other point to the
/// constant; LinForm::upper then adds, per polynomial, a0 * trace + sum (a_k - a0) * hi_k with integer a_k.
/// Every rational lo, hi of a point is enclosed by the point's (floor(lo 2^64), ceil(hi 2^64)), and the
/// integer combinations are exact: the result encloses `LinForm::upper_plain`, the bound without the mirror images
/// (`Table::refl`), which the coverage of A1 by empty sums keeps using.  None if a point has no enclosure.
pub fn upper_enclosure<'a>(pts: impl Iterator<Item = &'a Pt>, coef: i64) -> Option<(i128, i128)> {
    let tab = table();
    let (mut lo, mut hi) = (0i128, 0i128);
    let mut aux: Vec<((usize, usize), i64)> = Vec::new();
    for p in pts {
        match (&p.id, &p.alg) {
            (PtId::Aux(ci, k), Some(_)) => match aux.iter_mut().find(|e| e.0 == (*ci, *k)) {
                Some(e) => e.1 += coef,
                None => aux.push(((*ci, *k), coef)),
            },
            _ => {
                let (a, b) = p.fx?;
                if coef > 0 {
                    lo = lo.checked_add(a)?;
                    hi = hi.checked_add(b)?;
                } else {
                    lo = lo.checked_sub(b)?;
                    hi = hi.checked_sub(a)?;
                }
            }
        }
    }
    let mut done: Vec<usize> = Vec::new();
    for ((ci, _), _) in &aux {
        if done.contains(ci) {
            continue;
        }
        done.push(*ci);
        let q = &tab.polys[*ci];
        let mut a = vec![0i64; q.deg];
        for ((c2, k), v) in &aux {
            if c2 == ci {
                a[*k] = *v;
            }
        }
        let a0 = *a.iter().min().unwrap();
        let t = (a0 as i128).checked_mul(q.trace.to_i128()?)?.checked_mul(1i128 << 64)?;
        lo = lo.checked_add(t)?;
        hi = hi.checked_add(t)?;
        for (k, ak) in a.iter().enumerate() {
            let d = (ak - a0) as i128;
            if d > 0 {
                let (rl, rh) = q.roots[k].fx?;
                lo = lo.checked_add(rl.checked_mul(d)?)?;
                hi = hi.checked_add(rh.checked_mul(d)?)?;
            }
        }
    }
    Some((lo, hi))
}

pub struct SumsCtx {
    n0: bool,
    b1: Rational,
    l: i64,
    /// enclosures of upper(-(sum of the lower ends)), of upper(sum of the upper ends), and of b1 (fixed point)
    enc: Option<((i128, i128), (i128, i128), (i128, i128))>,
    ybox: Vec<(Pt, Pt)>,
    /// the exact two upper bounds, computed only if an enclosure does not decide
    exact: std::cell::OnceCell<(Rational, Rational)>,
    ev: bool,
}
impl SumsCtx {
    fn exact(&self) -> &(Rational, Rational) {
        self.exact.get_or_init(|| {
            let one = Rational::from(1);
            let mone = Rational::from(-1);
            let mut f = LinForm::new();
            for (a, _) in &self.ybox {
                f.add(a, &mone);
            }
            let u_lo = f.upper_plain();
            let mut f = LinForm::new();
            for (_, b) in &self.ybox {
                f.add(b, &one);
            }
            (u_lo, f.upper_plain())
        })
    }
    /// the same as Layout::empty_sums(cell, a1)
    pub fn empty(&self, a1: i64) -> bool {
        if self.n0 {
            let target = &self.b1 - Rational::from((a1, self.l));
            if sgnr(&target) != 0 {
                return true;
            }
            return self.ev;
        }
        // target = b1 - a1/L, enclosed
        let dec = |x: (i128, i128)| -> Option<bool> {
            if x.1 <= 0 {
                Some(true)
            } else if x.0 > 0 {
                Some(false)
            } else {
                None
            }
        };
        let (t1, t2) = match &self.enc {
            Some((ulo, uhi, b1)) => {
                let num = (a1 as i128) << 64;
                let l = self.l as i128;
                let (qf, qc) = (num.div_euclid(l), num.div_euclid(l) + (num.rem_euclid(l) != 0) as i128);
                // checked: an overflow leaves the decision to the exact sums
                let ck = || -> Option<(Option<bool>, Option<bool>)> {
                    let target = (b1.0.checked_sub(qc)?, b1.1.checked_sub(qf)?);
                    Some((
                        dec((target.0.checked_add(ulo.0)?, target.1.checked_add(ulo.1)?)),
                        dec((uhi.0.checked_sub(target.1)?, uhi.1.checked_sub(target.0)?)),
                    ))
                };
                ck().unwrap_or((None, None))
            }
            None => (None, None),
        };
        let target = || &self.b1 - Rational::from((a1, self.l));
        let first = match t1 {
            Some(v) => v,
            None => sgnr(&Rational::from(&target() + &self.exact().0)) <= 0,
        };
        if first {
            return true;
        }
        let second = match t2 {
            Some(v) => v,
            None => sgnr(&Rational::from(&self.exact().1 - &target())) <= 0,
        };
        if second {
            return true;
        }
        self.ev
    }
}

/// sum of 1/d over the non-zero integers d
pub fn recip_sum(ds: &[Integer]) -> Rational {
    let mut num = Integer::new();
    let mut den = Integer::from(1);
    for d in ds {
        num = num * d + &den;
        den *= d;
    }
    Rational::from((num, den))
}

/// The certificate fields of a leaf record.
pub struct Cert<'a> {
    pub range: [i64; 2],
    pub den: i64,
    pub lden: i64,
    pub lam: &'a BTreeMap<String, i64>,
    pub kap: Option<&'a BTreeMap<String, i64>>,
    pub nu: [i64; 2],
    pub x: &'a [i64],
    /// level 2: range of A2 and the multipliers of (S-) and (S+)
    pub l2: Option<([i64; 2], i64, i64)>,
}

pub enum TermK {
    N,
    X(usize),
    W(usize),
    XG(usize),
    WG(usize),
}
pub fn parse_term(name: &str) -> Result<TermK, String> {
    let tab = table();
    if name == "n" {
        return Ok(TermK::N);
    }
    if let Some(r) = name.strip_prefix("XG") {
        return tab.idx.get(r).map(|&c| TermK::XG(c)).ok_or_else(|| format!("unknown constraint {}", name));
    }
    if let Some(r) = name.strip_prefix("WG") {
        return tab.idx.get(r).map(|&c| TermK::WG(c)).ok_or_else(|| format!("unknown constraint {}", name));
    }
    let b = name.as_bytes();
    if b.len() == 2 && (b[0] == b'X' || b[0] == b'W') && (b'0'..=b'4').contains(&b[1]) {
        let j = (b[1] - b'0') as usize;
        return Ok(if b[0] == b'X' { TermK::X(j) } else { TermK::W(j) });
    }
    Err(format!("unknown constraint {}", name))
}

pub fn c2_of(cell: &Cell, a1: i64, a2: i64) -> Rational {
    // Q = L y^t + q1 y^(t-1) + q2 y^(t-2) + ...;  A1 = 2tL + q1,  A2 = L C(2t,2) + (2t-2) q1 + q2
    let t = cell.t as i64;
    let l = Integer::from(cell.l);
    let q1 = Integer::from(a1) - Integer::from(2 * t) * &l;
    let q2 = Integer::from(a2) - Integer::from(t * (2 * t - 1)) * &l - Integer::from(2 * t - 2) * &q1;
    let r1 = Rational::from((q1, l.clone()));
    (&r1 * &r1).complete() - Rational::from((q2 * 2u32, l))
}

/// The cap from (5) on the last root of W~, when that root is free: v_m = cv - (sum of the other free roots of
/// W~) <= cv - (sum of their lower ends).  If this cap lies strictly below the lower end of v_m, no point of the
/// pattern meets (5); `certify2.py` puts the cap into the box and refuses such a pattern ('empty box'), and the
/// checkers refuse it too.  A cap equal to the lower end (v_m fixed at one point) is not refused: the bound stays
/// valid there, and in real patterns this equality is exact (`certify2.py` passes it through the width of its
/// enclosures).  Refused only when proved: an upper bound of cv - (sum of the lower ends of all free roots of
/// W~) is negative.  The bound is `upper_plain`, the same one `Layout::empty_v` uses, so a refused pattern is
/// always one that claim coverage counts as empty (Neon's review of #837, finding 1).  The mirrored bound
/// `upper` is tighter and could refuse a pattern that coverage still needs a certificate for.
pub fn last_root_cap_is_empty(lay: &Layout) -> bool {
    match lay.vt.last() {
        Some(T::X(_)) => {}
        _ => return false,
    }
    let minus_one = Rational::from(-1);
    let mut f = LinForm::new();
    for (lo, _) in &lay.vbox {
        f.add(lo, &minus_one);
    }
    f.c += &lay.cv;
    sgnr(&f.upper_plain()) < 0
}

/// Checks a leaf certificate (DERIVATION2 sections 9 and 13).  Ok(bound): the proved upper bound of G on the
/// pattern, maximal over the stated ranges; it is negative, or zero with a positive slack multiplier.
pub fn check_leaf(cell: &Cell, pat: &Pat, cert: &Cert) -> Result<Rational, String> {
    let tab = table();
    let lg = logs();
    let pp = parse_pat(cell, pat)?;
    let rl = rules(cell, &pp).map_err(|e| format!("the class is impossible ({}); a certificate for it is refused", e))?;
    let lay = match build(cell, &pp)? {
        Built::Ok(l) => l,
        Built::Empty(why) => return Err(format!("the pattern is empty by itself ({}); a certificate for it is refused", why)),
    };
    if last_root_cap_is_empty(&lay) {
        return Err("the cap from (5) on the last root of W~ is below its lower end: the pattern is empty (certify2.py: 'empty box'); a certificate for it is refused".into());
    }
    let (n, nv) = (lay.n, lay.nv);
    if cert.x.len() != n + nv {
        return Err(format!("the point has {} coordinates, the pattern has {} + {}", cert.x.len(), n, nv));
    }
    if cert.den < 1 || cert.lden < 1 {
        return Err("non-positive denominator".into());
    }
    if cert.range[0] > cert.range[1] {
        return Err("empty range".into());
    }
    let den = Integer::from(cert.den);
    let xi: Vec<Integer> = cert.x.iter().map(|&v| Integer::from(v)).collect();
    let xs: Vec<Rational> = xi.iter().map(|v| Rational::from((v.clone(), den.clone()))).collect();
    let mut terms: Vec<(TermK, Integer)> = Vec::new();
    for (name, v) in cert.lam {
        if *v < 0 {
            return Err(format!("negative multiplier of {}", name));
        }
        let tk = parse_term(name)?;
        if *v > 0 {
            terms.push((tk, Integer::from(*v)));
        }
    }
    let mut kaps: Vec<(usize, Integer)> = Vec::new();
    if let Some(kap) = cert.kap {
        for (name, v) in kap {
            if *v < 0 {
                return Err(format!("negative multiplier of slack {}", name));
            }
            let idx: usize = name.parse().map_err(|_| format!("bad slack index {}", name))?;
            if *v > 0 {
                kaps.push((idx, Integer::from(*v)));
            }
        }
    }
    let (mu2, sg2) = match cert.l2 {
        Some((a2, mu, sg)) => {
            if mu < 0 || sg < 0 {
                return Err("negative level-2 multiplier".into());
            }
            if a2[0] > a2[1] {
                return Err("empty range of A2".into());
            }
            if cert.range[0] != cert.range[1] {
                return Err("a level-2 certificate must be for one A1".into());
            }
            (Integer::from(mu), Integer::from(sg))
        }
        None => (Integer::new(), Integer::new()),
    };
    // The tangent bound of a constraint f needs the point x* in the convex set on which f is concave: every
    // factor |x - s| or |y - v| of f must have, at x*, the sign it has on the whole pattern.  (The files hold
    // points that are outside the pattern itself, on the wrong side of a cut that no used constraint sees.)
    let ypos: Vec<usize> = {
        let mut v = vec![0usize; n];
        for (a, t) in lay.yt.iter().enumerate() {
            if let T::X(i) = t {
                v[*i] = a;
            }
        }
        v
    };
    let vpos: Vec<usize> = {
        let mut v = vec![0usize; nv];
        for (a, t) in lay.vt.iter().enumerate() {
            if let T::X(i) = t {
                v[*i - n] = a;
            }
        }
        v
    };
    // coordinate i against the fixed point s: the box must lie on one side of s, and x* on the same side
    let side = |i: usize, s: &Pt, what: &str| -> Result<(), String> {
        let (lo, hi) = if i < n { (&lay.ybox[i].0, Some(&lay.ybox[i].1)) } else { (&lay.vbox[i - n].0, lay.vbox[i - n].1.as_ref()) };
        let want = if cmp_pt(lo, s) != Ordering::Less {
            Ordering::Greater
        } else if hi.map_or(false, |h| cmp_pt(h, s) != Ordering::Greater) {
            Ordering::Less
        } else {
            return Err(format!("{}: the sign of coordinate {} minus a fixed point is not fixed on the pattern", what, i));
        };
        if cmp_pt_rat(s, &xs[i]).reverse() != want {
            return Err(format!("{}: coordinate {} of the point is on the wrong side of a fixed point", what, i));
        }
        Ok(())
    };
    let mut g: Vec<Rational> = vec![Rational::new(); n + nv];
    // the constant of the bound; roots of table polynomials are kept exact until the end
    let mut cf = LinForm::new();
    // the factor |q(x_i)| of a coordinate, with its logarithmic derivative
    let poly_factor = |ci: usize, i: usize, num: &mut Integer, dexp: &mut usize, grad: &mut Vec<Rational>| -> Result<(), String> {
        let q = &tab.polys[ci];
        let h = eval_hom(&q.c, &xi[i], &den);
        if sgn(&h) == 0 {
            return Err("the point is on a singularity".into());
        }
        let hd = eval_hom(&q.dc, &xi[i], &den);
        grad[i] += Rational::from(((&hd * &den).complete(), h.clone()));
        *num *= h.abs();
        *dexp += q.deg;
        Ok(())
    };
    for (tk, lam) in &terms {
        let mut num = Integer::from(1);
        let mut dn = Integer::from(1);
        let mut dexp: usize = 0;
        let mut grad: Vec<Rational> = vec![Rational::new(); n + nv];
        match tk {
            TermK::N => {
                // n = 2^[B0] L^m prod |y_i - v_k| over all roots of Q and all roots of W~  (Theorem 4)
                if cell.b0 {
                    num *= 2u32;
                }
                for _ in 0..cell.m {
                    num *= cell.l;
                }
                for i in 0..n {
                    let ds: Vec<Integer> = (0..nv).map(|k| (&xi[i] - &xi[n + k]).complete()).collect();
                    for (k, d) in ds.iter().enumerate() {
                        // interlacing (3): root a of Q~ is below root b of W~ exactly if a <= b
                        let want = if ypos[i] <= vpos[k] { -1 } else { 1 };
                        if sgn(d) != want {
                            return Err(format!("n: coordinates {} and {} of the point are not in the order of the interlacing", i, n + k));
                        }
                    }
                    for &ci in &lay.wfix {
                        for r in &tab.polys[ci].roots {
                            side(i, r, "n")?;
                        }
                    }
                    grad[i] += recip_sum(&ds) * &den;
                    for d in ds {
                        num *= d.abs();
                        dexp += 1;
                    }
                    for &ci in &lay.wfix {
                        poly_factor(ci, i, &mut num, &mut dexp, &mut grad)?;
                    }
                }
                for k in 0..nv {
                    let mut ds: Vec<Integer> = (0..n).map(|i| (&xi[n + k] - &xi[i]).complete()).collect();
                    let own = ds.len();
                    for &j in &cell.sites {
                        side(n + k, &pt_int(j as i64), "n")?;
                        ds.push(&xi[n + k] - (&den * Integer::from(j)));
                    }
                    for &ci in &lay.qfix {
                        for r in &tab.polys[ci].roots {
                            side(n + k, r, "n")?;
                        }
                    }
                    grad[n + k] += recip_sum(&ds) * &den;
                    for d in ds.into_iter().skip(own) {
                        num *= d.abs();
                        dexp += 1;
                    }
                    for &ci in &lay.qfix {
                        poly_factor(ci, n + k, &mut num, &mut dexp, &mut grad)?;
                    }
                }
                for &j in &cell.sites {
                    for &ci in &lay.wfix {
                        num *= tab.polys[ci].val[j as usize].clone().abs();
                    }
                }
                for &a in &lay.qfix {
                    for &b in &lay.wfix {
                        num *= &tab.res[a][b];
                    }
                }
            }
            TermK::X(j) => {
                // |U(j)| = L prod |y_i - j| >= x_j
                for i in 0..n {
                    side(i, &pt_int(*j as i64), "X")?;
                }
                num *= cell.l;
                dn *= rl.x[*j];
                for i in 0..n {
                    let d = (&xi[i] - (&den * Integer::from(*j as u64)));
                    if sgn(&d) == 0 {
                        return Err("the point is on a singularity".into());
                    }
                    grad[i] += Rational::from((den.clone(), d.clone()));
                    num *= d.abs();
                    dexp += 1;
                }
            }
            TermK::W(j) => {
                // |W~(j)| = 2 prod |v_k - j| >= w_j
                let wj = match rl.w[*j] {
                    Some(v) => v,
                    None => return Err(format!("W{}: no lower bound is forced", j)),
                };
                for k in 0..nv {
                    side(n + k, &pt_int(*j as i64), "W")?;
                }
                num *= 2u32;
                dn *= wj;
                for k in 0..nv {
                    let d = (&xi[n + k] - (&den * Integer::from(*j as u64)));
                    if sgn(&d) == 0 {
                        return Err("the point is on a singularity".into());
                    }
                    grad[n + k] += Rational::from((den.clone(), d.clone()));
                    num *= d.abs();
                    dexp += 1;
                }
                for &ci in &lay.wfix {
                    num *= tab.polys[ci].val[*j].clone().abs();
                }
            }
            TermK::XG(ci) => {
                // |Res(U, q)| = L^deg prod |q(y_i)| >= 1 in the states n and w
                match pp.state(*ci) {
                    Some(b'n') | Some(b'w') => {}
                    _ => return Err(format!("XG{}: not available in this state", tab.polys[*ci].name)),
                }
                for r in &tab.polys[*ci].roots {
                    for i in 0..n {
                        side(i, r, "XG")?;
                    }
                }
                for _ in 0..tab.polys[*ci].deg {
                    num *= cell.l;
                }
                for i in 0..n {
                    poly_factor(*ci, i, &mut num, &mut dexp, &mut grad)?;
                }
            }
            TermK::WG(ci) => {
                // |Res(W~, q)| = 2^deg prod |q(v_k)| >= 1 in the states n and q
                match pp.state(*ci) {
                    Some(b'n') | Some(b'q') => {}
                    _ => return Err(format!("WG{}: not available in this state", tab.polys[*ci].name)),
                }
                for r in &tab.polys[*ci].roots {
                    for k in 0..nv {
                        side(n + k, r, "WG")?;
                    }
                }
                num <<= tab.polys[*ci].deg as u32;
                for k in 0..nv {
                    poly_factor(*ci, n + k, &mut num, &mut dexp, &mut grad)?;
                }
                for &b in &lay.wfix {
                    num *= &tab.res[b][*ci];
                }
            }
        }
        for _ in 0..dexp {
            dn *= &den;
        }
        let mut val = lg.ln_ub(&num, &dn);
        for i in 0..n + nv {
            if sgnr(&grad[i]) != 0 {
                val -= (&grad[i] * &xs[i]).complete();
                g[i] += (&grad[i] * lam).complete();
            }
        }
        cf.c += val * lam;
    }
    let mut strict = false;
    let slacks = if kaps.is_empty() { Vec::new() } else { lay.slacks() };
    for (idx, kap) in &kaps {
        let s = slacks.get(*idx).ok_or_else(|| format!("slack {} does not exist", idx))?;
        strict = true;
        match &s.pos {
            T::X(i) => g[*i] += kap,
            T::P(p) => cf.add(p, &Rational::from(kap)),
        }
        match &s.neg {
            T::X(i) => g[*i] -= kap,
            T::P(p) => cf.add(p, &Rational::from(-kap.clone())),
        }
    }
    let nu_y = Integer::from(cert.nu[0]);
    let nu_v = Integer::from(cert.nu[1]);
    for gi in g.iter_mut().take(n) {
        *gi += &nu_y;
    }
    for gi in g.iter_mut().skip(n) {
        *gi += &nu_v;
    }
    cf.c -= (&lay.b1 * &nu_y).complete();
    cf.c -= (&lay.cv * &nu_v).complete();
    let c_a1 = Rational::from((nu_y, Integer::from(cell.l)));
    // level 2: mu2 * (c2 - F2 - sum y^2) + sg2 * (sum ((lo+hi) y - lo hi) + F2 - c2)
    let c_c2 = Rational::from((&mu2 - &sg2).complete());
    if cert.l2.is_some() {
        for i in 0..n {
            let lo = &lay.ybox[i].0.lo;
            let hi = &lay.ybox[i].1.hi;
            g[i] -= (&xs[i] * &mu2).complete() * 2u32;
            cf.c += (&xs[i] * &xs[i]).complete() * &mu2;
            g[i] += (lo + hi).complete() * &sg2;
            cf.c -= (lo * hi).complete() * &sg2;
        }
        cf.c -= (&lay.f2 * &c_c2).complete();
    }
    // maximum of the linear part over the box, coordinate by coordinate
    for i in 0..n {
        let s = sgnr(&g[i]);
        if s > 0 {
            cf.add(&lay.ybox[i].1, &g[i]);
        } else if s < 0 {
            cf.add(&lay.ybox[i].0, &g[i]);
        }
    }
    // For the last root v_m of W~ there are two valid upper ends: the end of its box, if a position or a fixed
    // root gives it one, and the cap from (5), v_m = cv - (sum of the other free roots of W~) <= cv - (sum of
    // their lower ends).  Each gives a valid bound of the linear part; the smaller one is used.
    let mut alt: Option<(LinForm, LinForm)> = None;
    for k in 0..nv {
        let s = sgnr(&g[n + k]);
        if s > 0 {
            let mut cap = LinForm::new();
            cap.c += (&g[n + k] * &lay.cv).complete();
            let mg = (-&g[n + k]).complete();
            for k2 in 0..nv {
                if k2 != k {
                    cap.add(&lay.vbox[k2].0, &mg);
                }
            }
            match &lay.vbox[k].1 {
                Some(h) => {
                    if vpos[k] + 1 == cell.m {
                        let mut end = LinForm::new();
                        end.add(h, &g[n + k]);
                        alt = Some((end, cap));
                    } else {
                        cf.add(h, &g[n + k]);
                    }
                }
                None => cf.merge(&cap),
            }
        } else if s < 0 {
            cf.add(&lay.vbox[k].0, &g[n + k]);
        }
    }
    let c = match alt {
        None => cf.upper(),
        Some((end, cap)) => {
            let mut a = cf.clone();
            a.merge(&end);
            let mut b = cf.clone();
            b.merge(&cap);
            let (ua, ub) = (a.upper(), b.upper());
            if ua < ub {
                ua
            } else {
                ub
            }
        }
    };
    let mut worst: Option<Rational> = None;
    let a2s: Vec<Option<i64>> = match cert.l2 {
        Some((a2, _, _)) => vec![Some(a2[0]), Some(a2[1])],
        None => vec![None],
    };
    for a1 in [cert.range[0], cert.range[1]] {
        for a2 in &a2s {
            let mut ub = Rational::from(&c_a1 * Integer::from(a1)) + &c;
            if let Some(a2) = a2 {
                ub += (c2_of(cell, a1, *a2) * &c_c2);
            }
            let s = sgnr(&ub);
            if s > 0 || (s == 0 && !strict) {
                return Err(format!("the bound is not negative at A1 = {}{}", a1, a2.map_or(String::new(), |v| format!(", A2 = {}", v))));
            }
            if worst.as_ref().map_or(true, |w| ub > *w) {
                worst = Some(ub);
            }
        }
    }
    // the bound was computed for G scaled by lden > 0
    Ok(worst.unwrap() / Integer::from(cert.lden))
}

pub fn compositions(total: usize, parts: usize) -> Vec<Vec<u32>> {
    if parts == 1 {
        return vec![vec![total as u32]];
    }
    let mut out = Vec::new();
    for a in 0..=total {
        for mut rest in compositions(total - a, parts - 1) {
            let mut v = vec![a as u32];
            v.append(&mut rest);
            out.push(v);
        }
    }
    out
}

/// The children of a split (DERIVATION2 sections 10, 13, 14).  Every Pisot unit of the pattern lies in one child.
pub fn children(cell: &Cell, pat: &Pat, pp: &Parsed, lay: &Layout, rl: &Rules, by: &(String, String)) -> Result<Vec<Pat>, String> {
    let tab = table();
    let name = &by.1;
    match by.0.as_str() {
        "cut" => {
            if pat.cuts.contains(name) {
                return Err(format!("cut at {}, which is already a cut point", name));
            }
            let (p, kind) = parse_point(name, cell.l)?;
            match kind {
                Kind::Site(j) => {
                    // complete because Q(j) != 0 for a site outside the mask
                    if !(1..=3).contains(&j) || cell.sites.contains(&j) {
                        return Err(format!("cut at site {}", j));
                    }
                }
                Kind::Aux(ci, _) => {
                    // complete because q does not divide Q in state n
                    if pp.state(ci) != Some(b'n') {
                        return Err(format!("cut at {}: its polynomial is not in state n", name));
                    }
                }
                Kind::Rat => {} // complete because the denominator does not divide L (checked by parse_point)
            }
            let mut pos = 0;
            for c in &pp.cuts {
                match cmp_pt(&c.0, &p) {
                    Ordering::Less => pos += 1,
                    Ordering::Equal => return Err("cut at an existing cut point".into()),
                    Ordering::Greater => break,
                }
            }
            let cnt = pat.counts[pos];
            let mut out = Vec::new();
            for a in 0..=cnt {
                let mut ch = pat.clone();
                ch.cuts.insert(pos, name.clone());
                ch.counts[pos] = a;
                ch.counts.insert(pos + 1, cnt - a);
                out.push(ch);
            }
            Ok(out)
        }
        "w" => {
            if pat.wpos.contains_key(name) {
                return Err(format!("the position of W~ at {} is already known", name));
            }
            let (_p, kind) = parse_point(name, cell.l)?;
            // accepted only where W~(p) != 0 is forced
            match kind {
                Kind::Rat => return Err("a w split at a rational point".into()),
                Kind::Site(j) => {
                    if !(1..=4).contains(&j) || rl.w[j as usize].is_none() {
                        return Err(format!("w split at site {}: W~({}) != 0 is not forced", j, j));
                    }
                }
                Kind::Aux(ci, _) => match pp.state(ci) {
                    Some(b'n') | Some(b'q') => {}
                    _ => return Err(format!("w split at {}: its polynomial is not in state n or q", name)),
                },
            }
            let m = cell.m;
            let (b, isroot) = if kind == Kind::Site(4) {
                if cell.e == 1 {
                    (m - 1, true)
                } else {
                    (m, false)
                }
            } else {
                let a = pp.cuts.iter().position(|x| x.1 == kind).ok_or_else(|| format!("w split at {}, which is not a cut point", name))?;
                (lay.below[a], pp.cuts[a].2 == Role::QFix)
            };
            // with b roots of Q~ below p (p not one of them), v_1..v_(b-1) are below p and v_(b+1).. above: only v_b is in doubt
            let vals: Vec<usize> = if isroot || b == 0 { vec![b] } else { vec![b - 1, b] };
            Ok(vals
                .into_iter()
                .map(|c| {
                    let mut ch = pat.clone();
                    ch.wpos.insert(name.clone(), c as u32);
                    ch
                })
                .collect())
        }
        "g" => {
            if pat.gst.contains_key(name) {
                return Err(format!("{} is already declared", name));
            }
            if let Some(ri) = RES_NAMES.iter().position(|x| x == name) {
                // residue states (section 14)
                let nab: usize = match ri {
                    0 => {
                        let a = pat.cuts.iter().position(|x| x == "s3").ok_or("m3a needs a cut at site 3")?;
                        pp.counts[..=a].iter().sum()
                    }
                    1 => {
                        let a = pat.cuts.iter().position(|x| x == "s1").ok_or("m3b needs a cut at site 1")?;
                        pp.counts[a + 1..].iter().sum()
                    }
                    _ => pp.counts.iter().sum(),
                };
                let md: u8 = if ri == 2 { 4 } else { 3 };
                let mut out = Vec::new();
                for i in 0..md {
                    let j = if nab % 2 == 0 { i } else { (md - i) % md };
                    let mut ch = pat.clone();
                    ch.gst.insert(name.clone(), format!("{}{}", i, j));
                    out.push(ch);
                }
                return Ok(out);
            }
            let ci = *tab.idx.get(name).ok_or_else(|| format!("unknown polynomial {}", name))?;
            let q = &tab.polys[ci];
            // the interval of each root of q
            let mut where_: Vec<usize> = Vec::new();
            for r in &q.roots {
                let mut pos = 0;
                for c in &pp.cuts {
                    match cmp_pt(&c.0, r) {
                        Ordering::Less => pos += 1,
                        Ordering::Equal => return Err("a root of an undeclared polynomial is a cut point".into()),
                        Ordering::Greater => break,
                    }
                }
                where_.push(pos);
            }
            let mut out = Vec::new();
            // state n: q divides neither Q nor W~
            let mut ch = pat.clone();
            ch.gst.insert(name.clone(), "n".into());
            out.push(ch);
            // states q and w: the roots of q become cut points; the free roots are distributed around them in all ways
            let distribute = |st: &str, take: usize, clss: &[[u8; 2]], drop_res: bool, out: &mut Vec<Pat>| {
                let mut opts: Vec<(Vec<String>, Vec<Vec<u32>>)> = Vec::new();
                for a in 0..pat.counts.len() {
                    let names: Vec<String> = (0..q.deg).filter(|k| where_[*k] == a).map(|k| format!("{}.{}", name, k)).collect();
                    let g = names.len();
                    let cnt = pat.counts[a] as usize;
                    if cnt < g * take {
                        return; // "q divides Q" needs a free root at each root of q: impossible here
                    }
                    opts.push((names, compositions(cnt - g * take, g + 1)));
                }
                let mut choice = vec![0usize; opts.len()];
                loop {
                    let mut cuts = Vec::new();
                    let mut counts = Vec::new();
                    for a in 0..opts.len() {
                        let comp = &opts[a].1[choice[a]];
                        for (i, v) in comp.iter().enumerate() {
                            counts.push(*v);
                            if i < opts[a].0.len() {
                                cuts.push(opts[a].0[i].clone());
                            }
                        }
                        if a < pat.cuts.len() {
                            cuts.push(pat.cuts[a].clone());
                        }
                    }
                    for cl in clss {
                        let mut ch = pat.clone();
                        ch.cls = *cl;
                        ch.cuts = cuts.clone();
                        ch.counts = counts.clone();
                        ch.gst.insert(name.clone(), st.into());
                        if drop_res {
                            for rn in RES_NAMES {
                                ch.gst.remove(rn);
                            }
                        }
                        out.push(ch);
                    }
                    let mut a = 0;
                    loop {
                        if a == opts.len() {
                            return;
                        }
                        choice[a] += 1;
                        if choice[a] < opts[a].1.len() {
                            break;
                        }
                        choice[a] = 0;
                        a += 1;
                    }
                }
            };
            // state w: U is unchanged, the class stays
            distribute("w", 0, &[pat.cls], false, &mut out);
            // state q: U becomes U/q.  Where q(j) is odd the parity stays; where q(j) is even, U(j) is even:
            // a parent class "odd" is impossible there, otherwise both parities of (U/q)(j) must be covered.
            let opt = |par: u8, qeven: bool| -> Vec<u8> {
                if !qeven {
                    vec![par]
                } else if par == 1 {
                    vec![]
                } else {
                    vec![0, 1]
                }
            };
            let ev = opt(pat.cls[0], q.val[0].is_even());
            let od = opt(pat.cls[1], q.val[1].is_even());
            let mut clss = Vec::new();
            for a in &ev {
                for b in &od {
                    clss.push([*a, *b]);
                }
            }
            if !clss.is_empty() {
                distribute("q", 1, &clss, true, &mut out);
            }
            Ok(out)
        }
        other => Err(format!("unknown split {}", other)),
    }
}

// ------------------------------------------------------------------ coverage
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Bits {
    pub n: usize,
    pub w: Vec<u64>,
}
impl Bits {
    pub fn none(n: usize) -> Bits {
        Bits { n, w: vec![0; (n + 63) / 64] }
    }
    pub fn all(n: usize) -> Bits {
        let mut b = Bits::none(n);
        for i in 0..n {
            b.set(i);
        }
        b
    }
    pub fn set(&mut self, i: usize) {
        self.w[i / 64] |= 1 << (i % 64);
    }
    pub fn get(&self, i: usize) -> bool {
        self.w[i / 64] >> (i % 64) & 1 == 1
    }
    pub fn full(&self) -> bool {
        self.count() == self.n
    }
    pub fn empty(&self) -> bool {
        self.w.iter().all(|x| *x == 0)
    }
    pub fn or(&mut self, o: &Bits) {
        for (a, b) in self.w.iter_mut().zip(&o.w) {
            *a |= *b;
        }
    }
    pub fn and(&mut self, o: &Bits) {
        for (a, b) in self.w.iter_mut().zip(&o.w) {
            *a &= *b;
        }
    }
    pub fn count(&self) -> usize {
        self.w.iter().map(|x| x.count_ones() as usize).sum()
    }
    pub fn set_range(&mut self, lo: i64, hi: i64, base: i64) {
        // Clip in offset space. Even hi = i64::MAX has a representable exclusive end.
        let start = (i128::from(lo) - i128::from(base)).max(0);
        let end = (i128::from(hi) - i128::from(base) + 1).min(self.n as i128);
        for i in start..end {
            self.set(i as usize);
        }
    }
}

/// One bit per value per memoized pattern. Bound each bitset to 128 KiB
/// and apply the same limit before enumerating a level-two report.
#[derive(Clone, Copy, Debug)]
pub struct ClaimRange {
    pub lo: i64,
    pub hi: i64,
    len: usize,
}
impl ClaimRange {
    pub fn new(lo: i64, hi: i64) -> Result<Self, String> {
        const MAX_VALUES: i128 = 1 << 20;
        let len = i128::from(hi) - i128::from(lo) + 1;
        if !(1..=MAX_VALUES).contains(&len) {
            return Err(format!("unsupported range {}..{} (expected 1..={} values)", lo, hi, MAX_VALUES));
        }
        Ok(Self { lo, hi, len: len as usize })
    }
    pub fn len(self) -> usize {
        self.len
    }
}

/// The verified certificates and the declared splits of a group of files.
#[derive(Default)]
pub struct Db {
    /// pattern -> ranges of A1 of its verified leaf certificates
    pub leaves: HashMap<String, Vec<(i64, i64)>>,
    /// pattern -> (A1, range of A2) of its verified level-2 certificates
    pub leaves2: HashMap<String, Vec<(i64, i64, i64)>>,
    pub splits: HashMap<String, Vec<(String, String)>>,
}

pub struct Cover<'a> {
    pub cell: &'a Cell,
    pub db: &'a Db,
    /// level 1: the universe is A1 in [lo, hi].  level 2: A2 in [lo, hi] for the fixed a1.
    span: ClaimRange,
    pub a1: Option<i64>,
    pub memo: HashMap<String, Bits>,
    pub notes: Vec<String>,
    pub visited: usize,
}
impl<'a> Cover<'a> {
    pub fn new(cell: &'a Cell, db: &'a Db, span: ClaimRange, a1: Option<i64>) -> Cover<'a> {
        Cover { cell, db, span, a1, memo: HashMap::new(), notes: Vec::new(), visited: 0 }
    }
    /// The set of values (A1, or A2 at level 2) for which the pattern is shown to hold no Pisot unit.
    pub fn cover(&mut self, pat: &Pat) -> Bits {
        let key = format!("{}{}", self.cell.key(), pat.key());
        if let Some(b) = self.memo.get(&key) {
            return b.clone();
        }
        self.visited += 1;
        let nb = self.span.len();
        let mut s = Bits::none(nb);
        match self.a1 {
            None => {
                if let Some(rs) = self.db.leaves.get(&key) {
                    for (a, b) in rs {
                        s.set_range(*a, *b, self.span.lo);
                    }
                }
            }
            Some(a1) => {
                if let Some(rs) = self.db.leaves.get(&key) {
                    if rs.iter().any(|(a, b)| *a <= a1 && a1 <= *b) {
                        s = Bits::all(nb);
                    }
                }
                if let Some(rs) = self.db.leaves2.get(&key) {
                    for (a, lo2, hi2) in rs {
                        if *a == a1 {
                            s.set_range(*lo2, *hi2, self.span.lo);
                        }
                    }
                }
            }
        }
        if !s.full() {
            let r = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| self.expand(pat, &key, &mut s)));
            match r {
                Ok(Ok(())) => {}
                Ok(Err(e)) => self.notes.push(format!("pattern {}: {}", key, e)),
                Err(_) => self.notes.push(format!("pattern {}: internal error", key)),
            }
        }
        self.memo.insert(key, s.clone());
        s
    }
    /// Diagnostics only: the patterns that are not covered for value number i, down to the patterns at which
    /// the certificates stop (first open child of every split).
    pub fn why(&mut self, pat: &Pat, i: usize, depth: usize, out: &mut Vec<String>) {
        if out.len() >= 60 {
            return;
        }
        let key = format!("{}{}", self.cell.key(), pat.key());
        let sp = self.db.splits.get(&key).cloned().unwrap_or_default();
        let lv = self.db.leaves.get(&key).cloned().unwrap_or_default();
        out.push(format!("{}open: {}  leaves {:?}  splits {:?}", "  ".repeat(depth), pat.key(), lv, sp));
        let pp = match parse_pat(self.cell, pat) {
            Ok(p) => p,
            Err(e) => {
                out.push(format!("  {}", e));
                return;
            }
        };
        let (rl, lay) = match (rules(self.cell, &pp), build(self.cell, &pp)) {
            (Ok(r), Ok(Built::Ok(l))) => (r, l),
            _ => return,
        };
        for by in &sp {
            match children(self.cell, pat, &pp, &lay, &rl, by) {
                Ok(ch) => {
                    for c in ch {
                        if !self.cover(&c).get(i) {
                            self.why(&c, i, depth + 1, out);
                            break;
                        }
                    }
                }
                Err(e) => out.push(format!("{}split {:?} refused: {}", "  ".repeat(depth + 1), by, e)),
            }
        }
    }
    fn expand(&mut self, pat: &Pat, key: &str, s: &mut Bits) -> Result<(), String> {
        let nb = s.n;
        let pp = parse_pat(self.cell, pat)?;
        let trace = trace_on(key);
        let rl = match rules(self.cell, &pp) {
            Ok(r) => r,
            Err(e) => {
                if trace {
                    eprintln!("TRACE {}: no rule for the class ({})", key, e);
                }
                *s = Bits::all(nb); // the class is impossible
                return Ok(());
            }
        };
        let lay = match build(self.cell, &pp)? {
            Built::Ok(l) => l,
            Built::Empty(why) => {
                if trace {
                    eprintln!("TRACE {}: empty by itself ({})", key, why);
                }
                *s = Bits::all(nb);
                return Ok(());
            }
        };
        if trace {
            eprintln!("TRACE {}: from certificates {} of {}", key, s.count(), nb);
        }
        let sc = lay.sums_ctx(self.cell);
        match self.a1 {
            None => {
                for i in 0..nb {
                    if !s.get(i) && sc.empty(self.span.lo + i as i64) {
                        s.set(i);
                    }
                }
            }
            Some(a1) => {
                if sc.empty(a1) {
                    *s = Bits::all(nb);
                }
            }
        }
        if trace {
            eprintln!("TRACE {}: after the sums (4), (5): {} of {}", key, s.count(), nb);
        }
        if s.full() {
            return Ok(());
        }
        if let Some(sp) = self.db.splits.get(key) {
            for by in sp.clone() {
                let chr = children(self.cell, pat, &pp, &lay, &rl, &by);
                match chr {
                    Ok(ch) => {
                        let mut inter = Bits::all(nb);
                        for c in &ch {
                            let b = self.cover(c);
                            if trace {
                                eprintln!("TRACE {}: split {:?} child {} covers {} of {}", key, by, c.key(), b.count(), nb);
                            }
                            inter.and(&b);
                            if inter.empty() && !trace {
                                break;
                            }
                        }
                        s.or(&inter);
                    }
                    Err(e) => self.notes.push(format!("split {:?} of pattern {} refused: {}", by, key, e)),
                }
                if s.full() {
                    break;
                }
            }
        }
        Ok(())
    }
}

/// Diagnostics only: CERTCHECK_TRACE=TEXT prints how every pattern whose key contains TEXT is covered.
fn trace_on(key: &str) -> bool {
    static T: std::sync::OnceLock<Option<String>> = std::sync::OnceLock::new();
    match T.get_or_init(|| std::env::var("CERTCHECK_TRACE").ok()) {
        Some(t) => key.contains(t.as_str()),
        None => false,
    }
}

/// All initial patterns of a cell: every parity class and every distribution of the free roots over the
/// intervals between the sites of the mask.
pub fn initial_patterns(cell: &Cell) -> Vec<Pat> {
    let mut out = Vec::new();
    let cuts: Vec<String> = cell.sites.iter().map(|j| format!("s{}", j)).collect();
    for e in 0..2u8 {
        for o in 0..2u8 {
            for comp in compositions(cell.t - cell.sites.len(), cell.sites.len() + 1) {
                out.push(Pat { cls: [e, o], gst: BTreeMap::new(), cuts: cuts.clone(), counts: comp, wpos: BTreeMap::new() });
            }
        }
    }
    out
}

/// The admissible A2 for a given A1 (section 13): p1^2/t <= c2 < 4 p1.
pub fn a2_admissible(cell: &Cell, a1: i64, a2: i64) -> bool {
    let p1 = Rational::from(2 * cell.t as i64) - Rational::from((a1, cell.l));
    let c2 = c2_of(cell, a1, a2);
    (&p1 * &p1).complete() / Integer::from(cell.t as u64) <= c2 && c2 < p1 * 4u32
}

/// The integers A2 that are admissible for A1, as an inclusive range (None if there is none).
pub fn a2_range(cell: &Cell, a1: i64) -> Result<Option<ClaimRange>, String> {
    let t = cell.t as i64;
    let l = Integer::from(cell.l);
    let q1 = Integer::from(a1) - Integer::from(2 * t) * &l;
    let k = Integer::from(t * (2 * t - 1)) * &l + Integer::from(2 * t - 2) * &q1;
    let r1 = Rational::from((q1, l.clone()));
    let p1 = Rational::from(2 * t) - Rational::from((a1, cell.l));
    let r1sq = (&r1 * &r1).complete();
    let half_l = Rational::from((l, Integer::from(2)));
    // c2 = r1^2 - 2 q2 / L with q2 = A2 - k:   c2 >= p1^2/t  <=>  q2 <= (L/2)(r1^2 - p1^2/t);   c2 < 4 p1  <=>  q2 > (L/2)(r1^2 - 4 p1)
    let cs: Rational = (&p1 * &p1).complete() / Integer::from(t);
    let four_p1: Rational = (&p1 * &Integer::from(4)).complete();
    let top: Rational = Rational::from(&r1sq - &cs) * &half_l;
    let bot: Rational = Rational::from(&r1sq - &four_p1) * &half_l;
    let hi: Integer = Integer::from(top.floor_ref()) + &k;
    let lo: Integer = Integer::from(bot.floor_ref()) + &k + 1u32;
    if lo > hi {
        return Ok(None);
    }
    let lo = lo.to_i64().ok_or("lower endpoint outside i64")?;
    let hi = hi.to_i64().ok_or("upper endpoint outside i64")?;
    let span = ClaimRange::new(lo, hi)?;
    assert!(a2_admissible(cell, a1, lo) && a2_admissible(cell, a1, hi));
    assert!(lo == i64::MIN || !a2_admissible(cell, a1, lo - 1));
    assert!(hi == i64::MAX || !a2_admissible(cell, a1, hi + 1));
    Ok(Some(span))
}

#[cfg(test)]
mod input_tests {
    use super::*;

    #[test]
    fn claim_range_rejects_unsupported_widths() {
        assert!(ClaimRange::new(i64::MIN, i64::MAX).is_err());
        assert!(ClaimRange::new(6, 5).is_err());
        assert!(ClaimRange::new(0, (1 << 20) - 1).is_ok());
        assert!(ClaimRange::new(0, 1 << 20).is_err());
        assert_eq!(ClaimRange::new(5, 5).unwrap().len(), 1);
    }

    #[test]
    fn set_range_at_the_integer_maximum_does_not_overflow() {
        let mut b = Bits::none(4);
        b.set_range(i64::MAX - 1, i64::MAX, i64::MAX - 3);
        assert!(!b.get(0) && !b.get(1) && b.get(2) && b.get(3));
        let mut c = Bits::none(4);
        c.set_range(i64::MIN, i64::MAX, 0);
        assert!(c.full());
    }
}
