//! Leaf mode: Q is known, only the roots of W~ are unknown (DERIVATION2 section 11).
use crate::num::*;
use crate::rootmode::{case_ed, parse_point, parse_term, Kind, TermK, T, TRACE_K};
use crate::table::*;
use rug::{Complete, Integer, Rational};
use std::cmp::Ordering;
use std::collections::{BTreeMap, HashMap, HashSet};
use std::sync::Arc;

/// Everything that is read off a complete Q.
pub struct QInfo {
    pub t: usize,
    pub e: usize,
    pub d: usize,
    pub m: usize,
    pub b0: bool,
    pub l: i64,
    pub case: String,
    pub q: Vec<i64>,
    pub c: Vec<Integer>,
    pub dc: Vec<Integer>,
    /// the m roots of Q~ in ascending order (0 if delta = 1, the roots of Q, 4 if e = 1)
    pub yt: Vec<Pt>,
    /// the sites 1, 2, 3 at which Q vanishes
    pub sites: Vec<u8>,
    /// Q(j), j = 0..4
    pub qv: [Integer; 5],
    /// per table polynomial: does it divide Q
    pub div: Vec<bool>,
    /// per table polynomial (leaf mode ones), per root: the point, the number of roots of Q~ strictly below it,
    /// and whether it is itself a root of Q~
    pub aux: Vec<Vec<(Pt, usize, bool)>>,
    /// |Res(q, Q)| per table polynomial (0 for those that divide Q or are not used in leaf mode), computed on
    /// first use: only the exact function needs the integer (the fast path encloses prod |Q(r)| instead)
    res: Vec<std::sync::OnceLock<Integer>>,
}
impl QInfo {
    pub fn new(t: i64, case: &str, l: i64, q: &[i64]) -> Result<QInfo, String> {
        let tab = table();
        let (e, d) = case_ed(case)?;
        if t < 1 || q.len() as i64 != t + 1 {
            return Err("Q does not have degree t".into());
        }
        if l < 1 || q[0] != l {
            return Err("the leading coefficient of Q is not L > 0".into());
        }
        let t = t as usize;
        let c = ints(q);
        // all t roots real, simple and inside (0, 4), or no Pisot unit has this Q (Theorem 1); such a Q is refused
        // the fast isolation has the same result as isolate_0_4 whenever it returns one (see fastq.rs)
        let iso = match cc_mode() {
            1 => isolate_0_4(&c),
            2 => {
                let ex = isolate_0_4(&c);
                if let Some(f) = crate::fastq::isolate_fast(&c) {
                    if format!("{:?}", ex) != format!("{:?}", Ok::<_, String>(f)) {
                        FASTBUGS.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
                        eprintln!("FASTBUG isolation of Q = {:?}", q);
                    }
                }
                ex
            }
            _ => match crate::fastq::isolate_fast(&c) {
                Some(f) => Ok(f),
                None => isolate_0_4(&c),
            },
        }
        .map_err(|e| format!("Q is refused: {}", e))?;
        let arc = Arc::new(c.clone());
        let roots: Vec<Pt> = iso.iter().enumerate().map(|(i, r)| pt_alg(PtId::QRoot(i), r, &arc)).collect();
        let mut yt: Vec<Pt> = Vec::new();
        if d == 1 {
            yt.push(pt_int(0));
        }
        yt.extend(roots.iter().cloned());
        if e == 1 {
            yt.push(pt_int(4));
        }
        let m = t + e + d;
        let qv = [eval_int(&c, 0), eval_int(&c, 1), eval_int(&c, 2), eval_int(&c, 3), eval_int(&c, 4)];
        let sites: Vec<u8> = (1u8..=3).filter(|j| sgn(&qv[*j as usize]) == 0).collect();
        let mut div = Vec::new();
        let mut aux = Vec::new();
        let mut res = Vec::new();
        for p in &tab.polys {
            res.push(std::sync::OnceLock::new());
            if !p.leaf {
                div.push(false);
                aux.push(Vec::new());
                continue;
            }
            let dv = divides_monic(&p.c, &c);
            let mut locs = Vec::new();
            for r in &p.roots {
                if dv {
                    // r is a root of Q; it is the one root of Q whose enclosure meets the enclosure of r
                    let cand: Vec<usize> = (0..yt.len()).filter(|&k| yt[k].alg.is_some() && !(yt[k].hi < r.lo || yt[k].lo > r.hi)).collect();
                    if cand.len() != 1 {
                        return Err("cannot identify a root of a divisor of Q".into());
                    }
                    locs.push((yt[cand[0]].clone(), cand[0], true));
                } else {
                    let b = yt.iter().filter(|y| cmp_pt(y, r) == Ordering::Less).count();
                    locs.push((r.clone(), b, false));
                }
            }
            div.push(dv);
            aux.push(locs);
        }
        Ok(QInfo { t, e, d, m, b0: e == 0 && d == 0, l, case: case.to_string(), q: q.to_vec(), dc: deriv(&c), c, yt, sites, qv, div, aux, res })
    }
    pub fn key(&self) -> String {
        format!("{}|{}|{}|{:?}|", self.t, self.case, self.l, self.q)
    }
    /// |Res(q_ci, Q)|, 0 if q_ci divides Q or is not a leaf-mode polynomial (computed once, exactly)
    pub fn res(&self, ci: usize) -> &Integer {
        self.res[ci].get_or_init(|| {
            let p = &table().polys[ci];
            if !p.leaf || self.div[ci] {
                Integer::new()
            } else {
                resultant_abs(&p.c, &self.c)
            }
        })
    }
    /// number of roots of Q~ strictly below the integer j, and whether j is one
    fn loc_int(&self, j: i64) -> (usize, bool) {
        let x = Rational::from(j);
        let mut b = 0;
        let mut isroot = false;
        for y in &self.yt {
            match cmp_pt_rat(y, &x) {
                Ordering::Less => b += 1,
                Ordering::Equal => isroot = true,
                Ordering::Greater => {}
            }
        }
        (b, isroot)
    }
    /// |W~(j)| >= w[j] where forced (the rules of section 8 with the parities of Q read off Q).
    /// Err: impossible (case B0 with Q odd at an even integer).
    pub fn rules(&self) -> Result<[Option<u32>; 5], String> {
        let in_j = |j: usize| self.sites.contains(&(j as u8));
        let q_odd = |j: usize| self.qv[j].is_odd();
        if self.b0 {
            for j in [0usize, 2, 4] {
                if q_odd(j) {
                    return Err(format!("B0 with Q({}) odd", j));
                }
            }
        }
        let (e, d) = (self.e, self.d);
        let mut w = [None; 5];
        for j in 0..5usize {
            w[j] = if in_j(j) {
                Some(if self.b0 && j == 2 { 1 } else { 2 })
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
        Ok(w)
    }
    pub fn initial(&self) -> QPat {
        let tab = table();
        let mut gst = BTreeMap::new();
        for (ci, p) in tab.polys.iter().enumerate() {
            if p.leaf && self.div[ci] {
                gst.insert(p.name.clone(), "q".to_string());
            }
        }
        QPat { gst, wpos: BTreeMap::new() }
    }
}

#[derive(Clone, Debug)]
pub struct QPat {
    pub gst: BTreeMap<String, String>,
    pub wpos: BTreeMap<String, u32>,
}
impl QPat {
    pub fn key(&self) -> String {
        let mut s = String::new();
        for (k, v) in &self.gst {
            s.push_str(k);
            s.push('=');
            s.push_str(v);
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

pub struct QLayout {
    pub nv: usize,
    pub vt: Vec<T>,
    /// index among the m roots of W~ of each free one
    pub vfree: Vec<usize>,
    pub vbox: Vec<(Pt, Option<Pt>)>,
    pub went: Vec<(Pt, usize)>,
    pub cv: Rational,
    pub st: Vec<(usize, u8)>,
    pub wfix: Vec<usize>,
}
pub enum QBuilt {
    Ok(QLayout),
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

/// location of a named point among the roots of Q~: (point, number of roots strictly below, is a root)
fn locate(qi: &QInfo, st: &[(usize, u8)], name: &str) -> Result<(Pt, usize, bool, Kind), String> {
    let (p, kind) = parse_point(name, 1)?;
    match kind {
        Kind::Site(j) => {
            if !(1..=4).contains(&j) {
                return Err(format!("a position of W~ at site {}", j));
            }
            let (b, r) = qi.loc_int(j as i64);
            Ok((p, b, r, kind))
        }
        Kind::Aux(ci, k) => {
            if !st.iter().any(|x| x.0 == ci) {
                return Err(format!("{}: its polynomial is not declared", name));
            }
            let (pt, b, r) = &qi.aux[ci][k];
            Ok((pt.clone(), *b, *r, kind))
        }
        Kind::Rat => Err("a rational point in leaf mode".into()),
    }
}

pub fn qbuild(qi: &QInfo, pat: &QPat) -> Result<QBuilt, String> {
    let tab = table();
    let m = qi.m;
    let mut st: Vec<(usize, u8)> = Vec::new();
    for (k, v) in &pat.gst {
        let ci = *tab.idx.get(k).ok_or_else(|| format!("unknown key {} in gst (leaf mode)", k))?;
        if !tab.polys[ci].leaf {
            return Err(format!("{} is not available in leaf mode", k));
        }
        let s = match v.as_str() {
            "n" => b'n',
            "q" => b'q',
            "w" => b'w',
            _ => return Err(format!("unknown state {} of {}", v, k)),
        };
        if qi.div[ci] != (s == b'q') {
            return Err(format!("state {} of {} contradicts Q", v, k));
        }
        st.push((ci, s));
    }
    for (ci, p) in tab.polys.iter().enumerate() {
        if p.leaf && qi.div[ci] && !st.iter().any(|x| x.0 == ci) {
            return Err(format!("{} divides Q: its state must be declared", p.name));
        }
    }
    let mut vfix: Vec<Option<Pt>> = vec![None; m];
    let mut wfix = Vec::new();
    for (ci, s) in &st {
        if *s == b'w' {
            wfix.push(*ci);
            for (p, b, _) in &qi.aux[*ci] {
                if *b == 0 {
                    return Ok(QBuilt::Empty("a root of W~ below every root of Q~".into()));
                }
                if vfix[*b - 1].is_some() {
                    return Ok(QBuilt::Empty("two roots of W~ between two consecutive roots of Q~".into()));
                }
                vfix[*b - 1] = Some(p.clone());
            }
        }
    }
    let mut vt = Vec::with_capacity(m);
    let mut vfree = Vec::new();
    for k in 0..m {
        match &vfix[k] {
            Some(p) => vt.push(T::P(p.clone())),
            None => {
                vt.push(T::X(vfree.len()));
                vfree.push(k);
            }
        }
    }
    let mut went: Vec<(Pt, usize)> = Vec::new();
    for (name, c) in &pat.wpos {
        let c = *c as usize;
        let (p, b, isroot, kind) = locate(qi, &st, name)?;
        if let Kind::Aux(ci, _) = kind {
            if st.iter().any(|x| x.0 == ci && x.1 == b'w') {
                return Err(format!("position of W~ at its own root {}", name));
            }
        }
        let ok = if isroot { c == b } else { c == b || c + 1 == b };
        if !ok {
            return Ok(QBuilt::Empty(format!("{} roots of W~ below {} contradicts the interlacing", c, name)));
        }
        for k in 0..m {
            if let Some(r) = &vfix[k] {
                match cmp_pt(r, &p) {
                    Ordering::Less => {
                        if k + 1 > c {
                            return Ok(QBuilt::Empty(format!("position of W~ at {} contradicts a fixed root", name)));
                        }
                    }
                    Ordering::Greater => {
                        if k < c {
                            return Ok(QBuilt::Empty(format!("position of W~ at {} contradicts a fixed root", name)));
                        }
                    }
                    Ordering::Equal => return Err(format!("position of W~ at its own root {}", name)),
                }
            }
        }
        went.push((p, c));
    }
    let mut vbox = Vec::with_capacity(vfree.len());
    for &k in &vfree {
        let mut lo = qi.yt[k].clone();
        let mut hi: Option<Pt> = if k + 1 < m { Some(qi.yt[k + 1].clone()) } else { None };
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
                return Ok(QBuilt::Empty("a root of W~ has an empty interval".into()));
            }
        }
        vbox.push((lo, hi));
    }
    let mut cv = Rational::from(2 * qi.t as i64 + 3 * qi.e as i64 + qi.d as i64 - TRACE_K) - Rational::from((qi.l, 2));
    for &ci in &wfix {
        cv -= Rational::from(tab.polys[ci].trace.clone());
    }
    Ok(QBuilt::Ok(QLayout { nv: vfree.len(), vt, vfree, vbox, went, cv, st, wfix }))
}

impl QLayout {
    /// true if the boxes of the free roots of W~ cannot meet (5)
    pub fn empty_v(&self) -> bool {
        if self.nv == 0 {
            return sgnr(&self.cv) != 0;
        }
        let mut lo = Rational::new();
        let mut hi = Rational::new();
        let mut bounded = true;
        for (a, b) in &self.vbox {
            lo += &a.lo;
            match b {
                Some(b) => hi += &b.hi,
                None => bounded = false,
            }
        }
        self.cv <= lo || (bounded && self.cv >= hi)
    }
}

pub struct QCert<'a> {
    pub den: i64,
    pub lden: i64,
    pub lam: &'a BTreeMap<String, i64>,
    pub kap: Option<&'a BTreeMap<String, i64>>,
    pub nu: [i64; 2],
    pub x: &'a [i64],
}

/// Checks a leaf-mode certificate.  Ok(bound): the proved upper bound of G on the pattern; it is negative.
pub fn check_qleaf(qi: &QInfo, pat: &QPat, cert: &QCert) -> Result<Rational, String> {
    let tab = table();
    let lg = logs();
    let w = qi.rules().map_err(|e| format!("Q is impossible ({}); a certificate for it is refused", e))?;
    let lay = match qbuild(qi, pat)? {
        QBuilt::Ok(l) => l,
        QBuilt::Empty(why) => return Err(format!("the pattern is empty by itself ({}); a certificate for it is refused", why)),
    };
    let nv = lay.nv;
    let m = qi.m;
    if cert.x.len() != nv {
        return Err(format!("the point has {} coordinates, the pattern has {}", cert.x.len(), nv));
    }
    if cert.den < 1 || cert.lden < 1 {
        return Err("non-positive denominator".into());
    }
    if let Some(k) = cert.kap {
        if !k.is_empty() {
            return Err("slack multipliers are not supported in leaf mode".into());
        }
    }
    if cert.nu[0] != 0 {
        return Err("the multiplier of (4) must be 0 in leaf mode".into());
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
    // The tangent bound of a constraint needs the point on the side of every point the constraint sees
    // (roots of Q for n, the site for Wj, the roots of q for WGq) on which the whole pattern lies.
    let state = |ci: usize| lay.st.iter().find(|x| x.0 == ci).map(|x| x.1);
    let side = |k: usize, s: &Pt, what: &str| -> Result<(), String> {
        let (lo, hi) = (&lay.vbox[k].0, lay.vbox[k].1.as_ref());
        let want = if cmp_pt(lo, s) != Ordering::Less {
            Ordering::Greater
        } else if hi.map_or(false, |h| cmp_pt(h, s) != Ordering::Greater) {
            Ordering::Less
        } else {
            return Err(format!("{}: the sign of coordinate {} minus a fixed point is not fixed on the pattern", what, k));
        };
        if cmp_pt_rat(s, &xs[k]).reverse() != want {
            return Err(format!("{}: coordinate {} of the point is on the wrong side of a fixed point", what, k));
        }
        Ok(())
    };
    // roots of Q~ that are roots of Q (the poles 0 and 4 of Q~ are not)
    let is_qroot = |a: usize| -> bool { !(a == 0 && qi.d == 1) && !(a + 1 == m && qi.e == 1) };
    let mut g: Vec<Rational> = vec![Rational::new(); nv];
    let mut c = Rational::new();
    for (tk, lam) in &terms {
        let mut num = Integer::from(1);
        let mut dn = Integer::from(1);
        let mut dexp: usize = 0;
        let mut grad: Vec<Rational> = vec![Rational::new(); nv];
        match tk {
            TermK::N => {
                // n = 2^[B0] prod |Q(v_k)| over all roots of W~
                if qi.b0 {
                    num *= 2u32;
                }
                for k in 0..nv {
                    // by (3), root number kk of W~ lies above the roots 0..kk of Q~ and below the others
                    let kk = lay.vfree[k];
                    if let Some(a) = (0..=kk).rev().find(|&a| is_qroot(a)) {
                        if cmp_pt_rat(&qi.yt[a], &xs[k]) != Ordering::Less {
                            return Err(format!("n: coordinate {} of the point is not in the order of the interlacing", k));
                        }
                    }
                    if let Some(a) = (kk + 1..m).find(|&a| is_qroot(a)) {
                        if cmp_pt_rat(&qi.yt[a], &xs[k]) != Ordering::Greater {
                            return Err(format!("n: coordinate {} of the point is not in the order of the interlacing", k));
                        }
                    }
                    let h = eval_hom(&qi.c, &xi[k], &den);
                    if sgn(&h) == 0 {
                        return Err("the point is on a singularity".into());
                    }
                    let hd = eval_hom(&qi.dc, &xi[k], &den);
                    grad[k] += Rational::from(((&hd * &den).complete(), h.clone()));
                    num *= h.abs();
                    dexp += qi.t;
                }
                for &ci in &lay.wfix {
                    num *= qi.res(ci);
                }
            }
            TermK::W(j) => {
                let wj = match w[*j] {
                    Some(v) => v,
                    None => return Err(format!("W{}: no lower bound is forced", j)),
                };
                for k in 0..nv {
                    side(k, &pt_int(*j as i64), "W")?;
                }
                num *= 2u32;
                dn *= wj;
                for k in 0..nv {
                    let d = (&xi[k] - (&den * Integer::from(*j as u64)));
                    if sgn(&d) == 0 {
                        return Err("the point is on a singularity".into());
                    }
                    grad[k] += Rational::from((den.clone(), d.clone()));
                    num *= d.abs();
                    dexp += 1;
                }
                for &ci in &lay.wfix {
                    num *= tab.polys[ci].val[*j].clone().abs();
                }
            }
            TermK::WG(ci) => {
                match state(*ci) {
                    Some(b'n') | Some(b'q') => {}
                    _ => return Err(format!("WG{}: not available in this state", tab.polys[*ci].name)),
                }
                for (p, _, _) in &qi.aux[*ci] {
                    for k in 0..nv {
                        side(k, p, "WG")?;
                    }
                }
                let q = &tab.polys[*ci];
                num <<= q.deg as u32;
                for k in 0..nv {
                    let h = eval_hom(&q.c, &xi[k], &den);
                    if sgn(&h) == 0 {
                        return Err("the point is on a singularity".into());
                    }
                    let hd = eval_hom(&q.dc, &xi[k], &den);
                    grad[k] += Rational::from(((&hd * &den).complete(), h.clone()));
                    num *= h.abs();
                    dexp += q.deg;
                }
                for &b in &lay.wfix {
                    num *= &tab.res[b][*ci];
                }
            }
            TermK::X(_) | TermK::XG(_) => return Err("a constraint on the roots of Q in leaf mode".into()),
        }
        for _ in 0..dexp {
            dn *= &den;
        }
        let mut val = lg.ln_ub(&num, &dn);
        for k in 0..nv {
            if sgnr(&grad[k]) != 0 {
                val -= (&grad[k] * &xs[k]).complete();
                g[k] += (&grad[k] * lam).complete();
            }
        }
        c += val * lam;
    }
    let nu_v = Integer::from(cert.nu[1]);
    for gk in g.iter_mut() {
        *gk += &nu_v;
    }
    c -= (&lay.cv * &nu_v).complete();
    for k in 0..nv {
        let s = sgnr(&g[k]);
        if s > 0 {
            // the cap from (5): v = cv - (sum of the other free roots of W~) <= cv - (sum of their lower ends)
            let mut cap = lay.cv.clone();
            for k2 in 0..nv {
                if k2 != k {
                    cap -= &lay.vbox[k2].0.lo;
                }
            }
            match &lay.vbox[k].1 {
                // the last root of W~ has two valid upper ends; the smaller one is used (as in root mode)
                Some(h) if lay.vfree[k] + 1 == qi.m && cap < h.hi => c += (&g[k] * &cap).complete(),
                Some(h) => c += (&g[k] * &h.hi).complete(),
                None => c += (&g[k] * &cap).complete(),
            }
        } else if s < 0 {
            c += (&g[k] * &lay.vbox[k].0.lo).complete();
        }
    }
    if sgnr(&c) >= 0 {
        return Err("the bound is not negative".into());
    }
    Ok(c / Integer::from(cert.lden))
}

pub fn qchildren(qi: &QInfo, pat: &QPat, lay: &QLayout, w: &[Option<u32>; 5], by: &(String, String)) -> Result<Vec<QPat>, String> {
    let tab = table();
    let name = &by.1;
    match by.0.as_str() {
        "w" => {
            if pat.wpos.contains_key(name) {
                return Err(format!("the position of W~ at {} is already known", name));
            }
            let (_p, b, isroot, kind) = locate(qi, &lay.st, name)?;
            match kind {
                Kind::Site(j) => {
                    if w[j as usize].is_none() {
                        return Err(format!("w split at site {}: W~({}) != 0 is not forced", j, j));
                    }
                }
                Kind::Aux(ci, _) => {
                    if lay.st.iter().any(|x| x.0 == ci && x.1 == b'w') {
                        return Err(format!("w split at {}: a root of W~", name));
                    }
                }
                Kind::Rat => return Err("a w split at a rational point".into()),
            }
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
            let ci = *tab.idx.get(name).ok_or_else(|| format!("unknown polynomial {}", name))?;
            if !tab.polys[ci].leaf {
                return Err(format!("{} is not available in leaf mode", name));
            }
            if qi.div[ci] {
                return Err(format!("{} divides Q", name));
            }
            // q does not divide Q: the states are n and w
            let mut out = Vec::new();
            for st in ["n", "w"] {
                let mut ch = pat.clone();
                ch.gst.insert(name.clone(), st.into());
                out.push(ch);
            }
            Ok(out)
        }
        other => Err(format!("unknown split {} in leaf mode", other)),
    }
}

#[derive(Default)]
pub struct QDb {
    pub leaves: HashSet<String>,
    pub splits: HashMap<String, Vec<(String, String)>>,
}

pub fn qcover(qi: &QInfo, pat: &QPat, db: &QDb, memo: &mut HashMap<String, bool>, notes: &mut Vec<String>) -> bool {
    let key = format!("{}{}", qi.key(), pat.key());
    if let Some(b) = memo.get(&key) {
        return *b;
    }
    let mut ok = db.leaves.contains(&key);
    if !ok {
        let r = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| -> Result<bool, String> {
            let w = match qi.rules() {
                Ok(w) => w,
                Err(_) => return Ok(true),
            };
            let lay = match qbuild(qi, pat)? {
                QBuilt::Ok(l) => l,
                QBuilt::Empty(_) => return Ok(true),
            };
            if lay.empty_v() {
                return Ok(true);
            }
            if let Some(sp) = db.splits.get(&key) {
                for by in sp {
                    match qchildren(qi, pat, &lay, &w, by) {
                        Ok(ch) => {
                            if ch.iter().all(|c| qcover(qi, c, db, memo, notes)) {
                                return Ok(true);
                            }
                        }
                        Err(e) => notes.push(format!("split {:?} of pattern {} refused: {}", by, key, e)),
                    }
                }
            }
            Ok(false)
        }));
        match r {
            Ok(Ok(b)) => ok = b,
            Ok(Err(e)) => notes.push(format!("pattern {}: {}", key, e)),
            Err(_) => notes.push(format!("pattern {}: internal error", key)),
        }
    }
    memo.insert(key, ok);
    ok
}
