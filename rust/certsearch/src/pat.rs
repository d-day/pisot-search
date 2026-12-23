//! Root mode: the search's own model of a pattern (port of `rules`, `Pat`, `children`, `qlabels`,
//! `initial_keys` as the Python search uses them).  Floats, except for the emptiness tests.
use crate::pts::*;
use rug::Rational;
use std::collections::BTreeMap;

pub type Gst = BTreeMap<String, String>;

pub fn case_ed(case: &str) -> Result<(usize, usize), String> {
    match case {
        "A0" => Ok((1, 0)),
        "A1" => Ok((1, 1)),
        "B0" => Ok((0, 0)),
        "B1" => Ok((0, 1)),
        _ => Err(format!("unknown case {}", case)),
    }
}

/// residue states: name, the two sites, the modulus
pub const M3: [(&str, usize, usize, u32); 3] = [("m3a", 0, 3, 3), ("m3b", 1, 4, 3), ("m4", 0, 4, 4)];
pub fn m3_of(name: &str) -> Option<(usize, usize, u32)> {
    M3.iter().find(|x| x.0 == name).map(|x| (x.1, x.2, x.3))
}

#[derive(Clone, Debug)]
pub struct Cell {
    pub t: usize,
    pub case: String,
    pub e: usize,
    pub dl: usize,
    pub l: i64,
    pub mask: u32,
    /// the sites 1, 2, 3 at which Q vanishes
    pub j: Vec<u8>,
    /// the trace: P = z^d + k z^(d-1) + ...  (2 in the search; any value in the real-unit tests)
    pub k: i64,
}
impl Cell {
    pub fn new(t: usize, case: &str, l: i64, mask: u32, k: i64) -> Result<Cell, String> {
        let (e, dl) = case_ed(case)?;
        if t < 1 || l < 1 || mask > 7 {
            return Err("bad cell".into());
        }
        let j = (1u8..=3).filter(|j| (mask >> (j - 1)) & 1 == 1).collect();
        Ok(Cell { t, case: case.to_string(), e, dl, l, mask, j, k })
    }
    pub fn m(&self) -> usize {
        self.t + self.e + self.dl
    }
}

#[derive(Clone, Debug, PartialEq)]
pub struct Rules {
    pub xmin: [u32; 5],
    pub wmin: [Option<u32>; 5],
    /// polynomials with |Res(U, q)| >= 1, sorted by name
    pub xg: Vec<String>,
    /// polynomials with |Res(W~, q)| >= 1, sorted by name
    pub wg: Vec<String>,
}

/// Lower bounds forced by integrality and the parity link; None when the class cannot occur.
/// cls = (parity of U at the even sites, parity at the odd sites), 1 = odd.
pub fn rules(case: &str, mask: u32, gst: &Gst, cls: (u8, u8)) -> Option<Rules> {
    let t = tab();
    let (e, dl) = case_ed(case).unwrap();
    let jj: Vec<i64> = (1..=3).filter(|j| (mask >> (j - 1)) & 1 == 1).collect();
    let (par_e, par_o) = cls;
    let qs: Vec<usize> = gst.iter().filter(|(_, st)| st.as_str() == "q").map(|(g, _)| gidx(g).expect("unknown polynomial")).collect();
    let par = |j: usize| if j % 2 == 0 { par_e } else { par_o };
    let mut cof = [false; 5];
    for j in 0..5i64 {
        cof[j as usize] = jj.iter().all(|&s| (j - s).rem_euclid(2) != 0) && qs.iter().all(|&g| pev(&t.g[g].c, j).rem_euclid(2) != 0);
    }
    if case == "B0" && par_e == 1 && cof[0] {
        return None;
    }
    let mut xmin = [0u32; 5];
    for j in 0..5 {
        xmin[j] = if par(j) == 1 { 1 } else { 2 };
    }
    let mut conds: [Vec<(u32, u32)>; 5] = Default::default();
    for (name, a, b, m) in M3 {
        if let Some(st) = gst.get(name) {
            let d: Vec<u32> = st.bytes().map(|c| (c - b'0') as u32).collect();
            assert!(d.len() == 2 && d[0] < m && d[1] < m, "bad residue state");
            conds[a].push((m, d[0]));
            conds[b].push((m, d[1]));
        }
    }
    for site in 0..5 {
        if conds[site].is_empty() {
            continue;
        }
        match (1u32..25).find(|&v| v % 2 == xmin[site] % 2 && conds[site].iter().all(|&(m, r)| v % m == r)) {
            Some(v) => xmin[site] = v,
            None => return None,
        }
    }
    let in_j = |j: usize| jj.contains(&(j as i64));
    let qodd = |j: usize| !in_j(j) && par(j) == 1 && cof[j];
    let mut wmin: [Option<u32>; 5] = [None; 5];
    for &j in &jj {
        wmin[j as usize] = Some(if case == "B0" && j == 2 { 1 } else { 2 });
    }
    if dl == 1 {
        wmin[0] = Some(if case == "A1" { 2 } else if qodd(0) { 1 } else { 2 });
    }
    if e == 1 {
        wmin[4] = Some(if case == "A1" { 2 } else if qodd(4) { 1 } else { 2 });
    }
    for j in [1, 3] {
        if qodd(j) {
            wmin[j] = Some(1);
        }
    }
    if case == "A0" || case == "B1" {
        for j in [0, 2, 4] {
            if wmin[j].is_none() && qodd(j) {
                wmin[j] = Some(1);
            }
        }
    }
    let (mut xg, mut wg) = (Vec::new(), Vec::new());
    for (g, st) in gst {
        if m3_of(g).is_some() {
            continue;
        }
        assert!(gidx(g).is_some() && ["n", "q", "w"].contains(&st.as_str()), "bad state");
        if st != "q" {
            xg.push(g.clone());
        }
        if st != "w" {
            wg.push(g.clone());
        }
    }
    Some(Rules { xmin, wmin, xg, wg })
}

#[allow(dead_code)]
pub const CLASSES: [(u8, u8); 4] = [(1, 1), (1, 0), (0, 1), (0, 0)];

/// A pattern: states, cut points, free roots of Q per interval, positions of points among the roots of W~.
#[derive(Clone, Debug, PartialEq, Eq, Hash)]
pub struct Key {
    pub gst: Gst,
    pub cuts: Vec<P>,
    pub counts: Vec<u32>,
    /// point name -> number of roots of W~ below the point (ordered by name, as the chain numbering needs)
    pub wpos: BTreeMap<String, u32>,
}

#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Ent {
    C(P),
    Y(usize),
}
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum VEnt {
    C(P),
    X(usize),
}
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Term {
    X(usize),
    Pt(P),
}

pub enum PatErr {
    /// a polynomial in state q or w has a root that is not yet a cut
    Incomplete(P),
    Bad(String),
}

/// One factor of a constraint: x_i - x_j or x_i - c, with the sign the pattern gives it.
#[derive(Clone, Copy, Debug)]
pub struct Atom {
    pub i: usize,
    pub j: Option<usize>,
    pub c: f64,
    pub sg: i8,
}

pub struct Pat {
    pub cell: Cell,
    pub key: Key,
    pub strip: Vec<P>,
    pub tf: usize,
    pub m: usize,
    pub n: usize,
    pub nvv: usize,
    pub edges: Vec<P>,
    pub ent: Vec<Ent>,
    pub yint: Vec<usize>,
    pub vent: Vec<VEnt>,
    pub wpos: Vec<(P, usize)>,
    pub impossible: bool,
    vlo: Vec<P>,
    vhi: Vec<Option<P>>,
    pub cv: Rational,
    pub b1: Rational,
    pub cvf: Rational,
}

fn bad<T>(s: &str) -> Result<T, PatErr> {
    Err(PatErr::Bad(s.to_string()))
}

impl Pat {
    pub fn new(cell: &Cell, key: &Key) -> Result<Pat, PatErr> {
        let tb = tab();
        let (t, l) = (cell.t, cell.l);
        let cuts = &key.cuts;
        if cuts.iter().any(|c| matches!(c, P::S(0) | P::S(4))) {
            return bad("unknown cut point");
        }
        if cuts.windows(2).any(|w| !w[0].below(&w[1])) {
            return bad("cuts are not sorted");
        }
        if cell.j.iter().any(|&j| !cuts.contains(&P::S(j))) {
            return bad("a stripped site is not a cut");
        }
        for c in cuts {
            let ok = match *c {
                P::S(_) => true,
                P::G(g, _) => key.gst.contains_key(tb.g[g as usize].name),
                P::R(_, d) => l % d as i64 != 0,
            };
            if !ok {
                return bad("cut at a point where Q may vanish");
            }
        }
        let mut impossible = false;
        let mut strip: Vec<P> = cell.j.iter().map(|&j| P::S(j)).collect();
        let mut wfix: Vec<P> = Vec::new();
        for (g, st) in &key.gst {
            if m3_of(g).is_some() {
                continue;
            }
            let gi = match gidx(g) {
                Some(x) => x,
                None => return bad("unknown polynomial"),
            };
            if st == "q" || st == "w" {
                let pts = gpts(gi);
                if let Some(p) = pts.iter().find(|p| !cuts.contains(p)) {
                    return Err(PatErr::Incomplete(*p));
                }
                if st == "q" {
                    strip.extend(pts);
                } else {
                    wfix.extend(pts);
                }
            } else if st != "n" {
                return bad("bad state");
            }
        }
        if strip.len() > t {
            return bad("bad counts");
        }
        let tf = t - strip.len();
        if key.counts.len() != cuts.len() + 1 || key.counts.iter().map(|&c| c as usize).sum::<usize>() != tf {
            return bad("bad counts");
        }
        let m = cell.m();
        let mut edges = vec![P::S(0)];
        edges.extend(cuts.iter().copied());
        edges.push(P::S(4));
        let mut ent = Vec::with_capacity(m);
        let mut yint = Vec::with_capacity(tf);
        if cell.dl == 1 {
            ent.push(Ent::C(P::S(0)));
        }
        for (a, &c) in key.counts.iter().enumerate() {
            for _ in 0..c {
                ent.push(Ent::Y(yint.len()));
                yint.push(a);
            }
            if a < cuts.len() && strip.contains(&cuts[a]) {
                ent.push(Ent::C(cuts[a]));
            }
        }
        if cell.e == 1 {
            ent.push(Ent::C(P::S(4)));
        }
        if ent.len() != m {
            return bad("bad counts");
        }
        let mut pat = Pat {
            cell: cell.clone(),
            key: key.clone(),
            strip,
            tf,
            m,
            n: 0,
            nvv: 0,
            edges,
            ent,
            yint,
            vent: Vec::new(),
            wpos: Vec::new(),
            impossible: false,
            vlo: Vec::new(),
            vhi: Vec::new(),
            cv: Rational::new(),
            b1: Rational::new(),
            cvf: Rational::new(),
        };
        // roots of W~: slot k lies between ent[k] and ent[k+1]; a root fixed at a point occupies a slot
        let mut vent: Vec<Option<VEnt>> = vec![None; m];
        for p in &wfix {
            let nq = pat.below(p);
            if nq == 0 || vent[nq - 1].is_some() {
                impossible = true;
                continue;
            }
            vent[nq - 1] = Some(VEnt::C(*p));
        }
        let mut nv = 0;
        pat.vent = vent
            .into_iter()
            .map(|v| {
                v.unwrap_or_else(|| {
                    nv += 1;
                    VEnt::X(tf + nv - 1)
                })
            })
            .collect();
        pat.nvv = nv;
        pat.n = tf + nv;
        for (name, &v) in &key.wpos {
            let p = match P::parse(name) {
                Some(p) => p,
                None => return bad("W position at an unknown point"),
            };
            if !(cuts.contains(&p) || p == P::S(4)) {
                return bad("W position at a point that is not a cut");
            }
            if pat.rootpos(&p).is_some() || pat.cslot(&p).is_some() {
                return bad("W position at a root");
            }
            let nq = pat.below(&p);
            let v = v as usize;
            if !((v + 1 == nq || v == nq) && v <= m) {
                return bad("W position contradicts interlacing");
            }
            if !pat.wopts(&p).contains(&v) {
                impossible = true;
            }
            pat.wpos.push((p, v));
        }
        pat.impossible = impossible;
        // boxes of the roots of W~ (ends as points; the cap of the last root is handled in empty())
        let ent_lo = |en: &Ent| match *en {
            Ent::C(p) => p,
            Ent::Y(i) => pat.edges[pat.yint[i]],
        };
        let ent_hi = |en: &Ent| match *en {
            Ent::C(p) => p,
            Ent::Y(i) => pat.edges[pat.yint[i] + 1],
        };
        let mut vlo: Vec<P> = (0..m).map(|k| ent_lo(&pat.ent[k])).collect();
        let mut vhi: Vec<Option<P>> = (0..m).map(|k| if k + 1 < m { Some(ent_hi(&pat.ent[k + 1])) } else { None }).collect();
        for &(p, v) in &pat.wpos {
            for k in 0..m {
                if k < v {
                    vhi[k] = Some(match vhi[k] {
                        Some(h) if h.val() <= p.val() => h,
                        _ => p,
                    });
                } else if p.val() > vlo[k].val() {
                    vlo[k] = p;
                }
            }
        }
        for (k, ve) in pat.vent.iter().enumerate() {
            if let VEnt::C(p) = ve {
                vlo[k] = *p;
                vhi[k] = Some(*p);
            }
        }
        pat.vlo = vlo;
        pat.vhi = vhi;
        pat.cv = Rational::from(2 * t as i64 - cell.k + 3 * cell.e as i64 + cell.dl as i64) - Rational::from((l, 2));
        let mut b1 = Rational::from(2 * t as i64 - cell.j.iter().map(|&j| j as i64).sum::<i64>());
        let mut cvf = pat.cv.clone();
        for (g, st) in &key.gst {
            if let Some(gi) = gidx(g) {
                if st == "q" {
                    b1 -= tb.g[gi].trace();
                } else if st == "w" {
                    cvf -= tb.g[gi].trace();
                }
            }
        }
        pat.b1 = b1;
        pat.cvf = cvf;
        Ok(pat)
    }

    pub fn eidx(&self, p: &P) -> Option<usize> {
        self.edges.iter().position(|q| q == p)
    }
    pub fn rootpos(&self, p: &P) -> Option<usize> {
        self.ent.iter().position(|e| *e == Ent::C(*p))
    }
    pub fn cslot(&self, p: &P) -> Option<usize> {
        self.vent.iter().position(|e| *e == VEnt::C(*p))
    }

    /// number of roots of Q~ strictly below the point p (a cut, s0 or s4)
    pub fn below(&self, p: &P) -> usize {
        let ip = self.eidx(p).expect("below: the point is not an edge");
        self.ent
            .iter()
            .filter(|en| match en {
                Ent::C(q) => q.below(p),
                Ent::Y(i) => self.yint[*i] < ip,
            })
            .count()
    }

    /// possible numbers of roots of W~ below a point that is a root of neither Q~ nor W~
    pub fn wopts(&self, p: &P) -> Vec<usize> {
        let nq = self.below(p);
        if nq == 0 {
            return vec![0];
        }
        match self.vent[nq - 1] {
            VEnt::C(q) => vec![nq - 1 + if q.below(p) { 1 } else { 0 }],
            VEnt::X(_) => vec![nq - 1, nq],
        }
    }

    /// +1 if the root of W~ in slot k lies above p, -1 if below, None if the pattern does not say
    pub fn vside(&self, k: usize, p: &P) -> Option<i8> {
        if let Some(rp) = self.rootpos(p) {
            return Some(if k >= rp { 1 } else { -1 });
        }
        if *p == P::S(0) {
            return Some(1);
        }
        self.eidx(p)?;
        let opts = self.wopts(p);
        let nv = if opts.len() == 1 { Some(opts[0]) } else { self.wpos.iter().find(|x| x.0 == *p).map(|x| x.1) };
        match nv {
            Some(nv) => Some(if k >= nv { 1 } else { -1 }),
            None => {
                let nq = self.below(p);
                if k >= nq {
                    Some(1)
                } else if k + 2 <= nq {
                    Some(-1)
                } else {
                    None
                }
            }
        }
    }

    pub fn ybox(&self, i: usize) -> (P, P) {
        (self.edges[self.yint[i]], self.edges[self.yint[i] + 1])
    }

    /// True if the open cell cannot meet the two linear equalities (box sums only).  Ties are decided
    /// exactly when every end is rational; with algebraic ends the answer is "not empty" unless the
    /// margin is clear, so that the search never skips a pattern the checkers would want covered.
    pub fn empty(&self, a1: i64) -> bool {
        if self.impossible {
            return true;
        }
        let c1 = (&self.b1 - Rational::from((a1, self.cell.l))).into();
        if self.tf == 0 {
            if c1 != 0 {
                return true;
            }
        } else {
            let lo: Vec<P> = self.yint.iter().map(|&a| self.edges[a]).collect();
            let hi: Vec<P> = self.yint.iter().map(|&a| self.edges[a + 1]).collect();
            if sum_points(&lo).surely_ge(&c1) || sum_points(&hi).surely_le(&c1) {
                return true;
            }
        }
        for k in 0..self.m {
            if let (VEnt::X(_), Some(h)) = (self.vent[k], self.vhi[k]) {
                let l = self.vlo[k];
                if l == h {
                    if l.rat().is_some() {
                        return true;
                    }
                } else if l.val() >= h.val() {
                    return true;
                }
            }
        }
        let mut s = Mix::zero();
        for p in &self.vlo {
            s.add_point(*p);
        }
        s.surely_ge(&self.cv)
    }

    /// strict inequalities lo < hi that hold in the cell, in the order the certificates number them
    pub fn chains(&self) -> Vec<(Term, Term)> {
        let tm = |en: &Ent| match *en {
            Ent::C(p) => Term::Pt(p),
            Ent::Y(i) => Term::X(i),
        };
        let tv = |ve: &VEnt| match *ve {
            VEnt::C(p) => Term::Pt(p),
            VEnt::X(i) => Term::X(i),
        };
        let mut ch = Vec::new();
        for (i, &a) in self.yint.iter().enumerate() {
            ch.push((Term::Pt(self.edges[a]), Term::X(i)));
            ch.push((Term::X(i), Term::Pt(self.edges[a + 1])));
        }
        for k in 0..self.m {
            let vx = matches!(self.vent[k], VEnt::X(_));
            if vx || matches!(self.ent[k], Ent::Y(_)) {
                ch.push((tm(&self.ent[k]), tv(&self.vent[k])));
            }
            if k + 1 < self.m && (vx || matches!(self.ent[k + 1], Ent::Y(_))) {
                ch.push((tv(&self.vent[k]), tm(&self.ent[k + 1])));
            }
        }
        for &(p, nv) in &self.wpos {
            if nv >= 1 {
                if let VEnt::X(i) = self.vent[nv - 1] {
                    ch.push((Term::X(i), Term::Pt(p)));
                }
            }
            if nv < self.m {
                if let VEnt::X(i) = self.vent[nv] {
                    ch.push((Term::Pt(p), Term::X(i)));
                }
            }
        }
        ch
    }

    fn wgroups(&self) -> Vec<usize> {
        self.key.gst.iter().filter(|(_, st)| st.as_str() == "w").filter_map(|(g, _)| gidx(g)).collect()
    }

    /// (log of the constant factor, factors) of the constraint  f = log(factor * prod |factor_i|) >= 0.
    /// Err if the constraint is not available in this pattern.
    pub fn constraint(&self, name: &str, rl: &Rules) -> Result<(f64, Vec<Atom>), String> {
        let tb = tab();
        let (tf, m, l) = (self.tf, self.m, self.cell.l as f64);
        if self.impossible {
            return Err("impossible pattern".into());
        }
        let mut atoms: Vec<Atom> = Vec::new();
        let wgroups = self.wgroups();
        let site_of = |name: &str| -> Option<usize> {
            let b = name.as_bytes();
            if b.len() == 2 && (b'0'..=b'4').contains(&b[1]) {
                Some((b[1] - b'0') as usize)
            } else {
                None
            }
        };
        if name == "n" {
            // n = L^m 2^[B0] prod |y - v| over the roots y of Q and v of W~
            let mut lf = m as f64 * l.ln() + if self.cell.case == "B0" { std::f64::consts::LN_2 } else { 0.0 };
            for (p0, en) in self.ent.iter().enumerate() {
                if let Ent::C(val) = en {
                    if !self.strip.contains(val) {
                        continue; // the poles 0 and 4 of Q~ are not roots of Q
                    }
                }
                for (kk, ve) in self.vent.iter().enumerate() {
                    let vv = match ve {
                        VEnt::X(i) => *i,
                        VEnt::C(_) => continue,
                    };
                    let sg: i8 = if kk >= p0 { 1 } else { -1 };
                    match *en {
                        Ent::Y(i) => atoms.push(Atom { i: vv, j: Some(i), c: 0.0, sg }),
                        Ent::C(val) => match val.group() {
                            None => atoms.push(Atom { i: vv, j: None, c: val.val(), sg }),
                            Some(g) => {
                                if val == P::G(g as u8, 0) {
                                    for p in gpts(g) {
                                        let rp = self.rootpos(&p).expect("root of a divisor of Q");
                                        atoms.push(Atom { i: vv, j: None, c: p.val(), sg: if kk >= rp { 1 } else { -1 } });
                                    }
                                }
                            }
                        },
                    }
                }
                match *en {
                    Ent::Y(i) => {
                        for &g in &wgroups {
                            for p in gpts(g) {
                                let ip = self.eidx(&p).expect("root of a divisor of W~");
                                atoms.push(Atom { i, j: None, c: p.val(), sg: if self.yint[i] >= ip { 1 } else { -1 } });
                            }
                        }
                    }
                    Ent::C(val) => match val {
                        P::S(j) => {
                            for &g in &wgroups {
                                lf += (pev(&tb.g[g].c, j as i64).unsigned_abs() as f64).ln();
                            }
                        }
                        P::G(g0, 0) => {
                            for &g in &wgroups {
                                lf += tb.logres[g0 as usize][g];
                            }
                        }
                        _ => {}
                    },
                }
            }
            return Ok((lf, atoms));
        }
        if let Some(g) = name.strip_prefix("XG") {
            // |Res(U, q_g)| = L^deg prod |q_g(y_i)| >= 1
            if !rl.xg.iter().any(|x| x == g) {
                return Err(format!("{} is not available in this state", name));
            }
            let gi = gidx(g).unwrap();
            let pts = gpts(gi);
            let ips: Option<Vec<usize>> = pts.iter().map(|p| self.eidx(p)).collect();
            let ips = ips.ok_or_else(|| format!("{} needs cuts at all points of the group", name))?;
            for i in 0..tf {
                for (p, &ip) in pts.iter().zip(&ips) {
                    atoms.push(Atom { i, j: None, c: p.val(), sg: if self.yint[i] >= ip { 1 } else { -1 } });
                }
            }
            return Ok((pts.len() as f64 * l.ln(), atoms));
        }
        if let Some(g) = name.strip_prefix("WG") {
            // |Res(W~, q_g)| = 2^deg prod |q_g(v_k)| >= 1
            if !rl.wg.iter().any(|x| x == g) {
                return Err(format!("{} is not available in this state", name));
            }
            let gi = gidx(g).unwrap();
            let pts = gpts(gi);
            let mut lf = pts.len() as f64 * std::f64::consts::LN_2;
            for (kk, ve) in self.vent.iter().enumerate() {
                if let VEnt::X(vv) = ve {
                    for p in &pts {
                        let sg = self.vside(kk, p).ok_or_else(|| format!("{} needs the positions of the group among the roots of W~", name))?;
                        atoms.push(Atom { i: *vv, j: None, c: p.val(), sg });
                    }
                }
            }
            for &g2 in &wgroups {
                lf += tb.logres[g2][gi];
            }
            return Ok((lf, atoms));
        }
        if let (Some(b'X'), Some(j)) = (name.bytes().next(), site_of(name)) {
            // |U(j)| = L prod |y_i - j| >= xmin_j
            let ip = self.eidx(&P::S(j as u8)).ok_or_else(|| format!("{} needs a cut at the site", name))?;
            for i in 0..tf {
                atoms.push(Atom { i, j: None, c: j as f64, sg: if self.yint[i] >= ip { 1 } else { -1 } });
            }
            return Ok((l.ln() - (rl.xmin[j] as f64).ln(), atoms));
        }
        if let (Some(b'W'), Some(j)) = (name.bytes().next(), site_of(name)) {
            // |W~(j)| = 2 prod |v_k - j| >= wmin_j
            let w = rl.wmin[j].ok_or_else(|| format!("{} is not forced in this parity class", name))?;
            let p = P::S(j as u8);
            let mut lf = std::f64::consts::LN_2 - (w as f64).ln();
            for (kk, ve) in self.vent.iter().enumerate() {
                if let VEnt::X(vv) = ve {
                    let sg = self.vside(kk, &p).ok_or_else(|| format!("{} needs the position of the site among the roots of W~", name))?;
                    atoms.push(Atom { i: *vv, j: None, c: j as f64, sg });
                }
            }
            for &g in &wgroups {
                lf += (pev(&tb.g[g].c, j as i64).unsigned_abs() as f64).ln();
            }
            return Ok((lf, atoms));
        }
        Err(format!("unknown constraint {}", name))
    }

    /// the value of every root of W~ (free ones from u)
    pub fn vvals(&self, u: &[f64]) -> Vec<f64> {
        self.vent
            .iter()
            .map(|ve| match ve {
                VEnt::X(i) => u[*i],
                VEnt::C(p) => p.val(),
            })
            .collect()
    }
}

/// a declared split: ("cut" | "w" | "g", point or polynomial or residue name)
pub type By = (String, String);

/// the complete list of sub-patterns of a pattern under a split
pub fn children(cell: &Cell, key: &Key, by: &By) -> Result<Vec<Key>, String> {
    let tb = tab();
    let (kind, arg) = (by.0.as_str(), by.1.as_str());
    let mut out = Vec::new();
    if kind == "g" {
        if let Some((_, _, md)) = m3_of(arg) {
            // residues of |U| at a pair of sites: U(a) = U(b) modulo b - a, and the sign of U(a) U(b) is
            // (-1)^(number of free roots between the two sites)
            if key.gst.contains_key(arg) {
                return Err("bad residue split".into());
            }
            let nb: u32 = if arg == "m4" {
                key.counts.iter().sum()
            } else {
                let site = if arg == "m3a" { P::S(3) } else { P::S(1) };
                let a = key.cuts.iter().position(|c| *c == site).ok_or("the residue split needs the cut at the site")?;
                if arg == "m3a" {
                    key.counts[..=a].iter().sum()
                } else {
                    key.counts[a + 1..].iter().sum()
                }
            };
            for i in 0..md {
                let mut k2 = key.clone();
                k2.gst.insert(arg.to_string(), format!("{}{}", i, if nb % 2 == 0 { i } else { (md - i) % md }));
                out.push(k2);
            }
            return Ok(out);
        }
        let gi = gidx(arg).ok_or("bad group split")?;
        if key.gst.contains_key(arg) {
            return Err("bad group split".into());
        }
        for st in ["n", "q", "w"] {
            let mut k2 = key.clone();
            k2.gst.insert(arg.to_string(), st.to_string());
            if st == "q" {
                // the roots of Q at the points of the polynomial stop being free; U changes, so what was
                // known about its residues is dropped
                for (name, _, _, _) in M3 {
                    k2.gst.remove(name);
                }
                let mut cn: Vec<i64> = key.counts.iter().map(|&c| c as i64).collect();
                for p in gpts(gi) {
                    let a = key.cuts.iter().filter(|c| c.below(&p)).count();
                    cn[a] -= 1;
                }
                if cn.iter().any(|&c| c < 0) {
                    continue;
                }
                k2.counts = cn.iter().map(|&c| c as u32).collect();
            }
            out.push(k2);
        }
        let _ = tb;
        return Ok(out);
    }
    if kind == "cut" {
        let p = P::parse(arg).ok_or("bad cut")?;
        if key.cuts.contains(&p) || matches!(p, P::S(0) | P::S(4)) {
            return Err("bad cut".into());
        }
        let ok = match p {
            P::S(_) => true,
            P::G(g, _) => key.gst.contains_key(tb.g[g as usize].name),
            P::R(_, d) => cell.l % d as i64 != 0,
        };
        if !ok {
            return Err("bad cut".into());
        }
        let a = key.cuts.iter().filter(|c| c.below(&p)).count();
        for sp in 0..=key.counts[a] {
            let mut k2 = key.clone();
            k2.cuts.insert(a, p);
            k2.counts[a] = sp;
            k2.counts.insert(a + 1, key.counts[a] - sp);
            out.push(k2);
        }
        return Ok(out);
    }
    if kind == "w" {
        if key.wpos.contains_key(arg) {
            return Err("bad W split".into());
        }
        let pat = match Pat::new(cell, key) {
            Ok(p) => p,
            Err(PatErr::Incomplete(p)) => return Err(format!("W split on an incomplete pattern ({})", p.name())),
            Err(PatErr::Bad(s)) => return Err(s),
        };
        let p = P::parse(arg).ok_or("bad W split")?;
        if !(key.cuts.contains(&p) || p == P::S(4)) {
            return Err("bad W split".into());
        }
        for nv in pat.wopts(&p) {
            let mut k2 = key.clone();
            k2.wpos.insert(arg.to_string(), nv as u32);
            out.push(k2);
        }
        return Ok(out);
    }
    Err("unknown split".into())
}

/// Parity classes that U / q_g can have when U has class cls and q_g divides U.
pub fn qlabels(cls: (u8, u8), g: &str) -> Vec<(u8, u8)> {
    let c = &tab().g[gidx(g).unwrap()].c;
    let mut opts: [Vec<u8>; 2] = [vec![], vec![]];
    for tau in 0..2 {
        let own = if tau == 0 { cls.0 } else { cls.1 };
        if pev(c, tau as i64).rem_euclid(2) == 1 {
            opts[tau] = vec![own];
        } else if own == 1 {
            return vec![];
        } else {
            opts[tau] = vec![0, 1];
        }
    }
    let mut out = Vec::new();
    for &a in &opts[0] {
        for &b in &opts[1] {
            out.push((a, b));
        }
    }
    out
}

pub fn initial_keys(t: usize, mask: u32) -> Vec<Key> {
    let jj: Vec<u8> = (1u8..=3).filter(|j| (mask >> (j - 1)) & 1 == 1).collect();
    fn comp(total: u32, parts: usize, cur: &mut Vec<u32>, out: &mut Vec<Vec<u32>>) {
        if parts == 1 {
            cur.push(total);
            out.push(cur.clone());
            cur.pop();
            return;
        }
        for a in 0..=total {
            cur.push(a);
            comp(total - a, parts - 1, cur, out);
            cur.pop();
        }
    }
    let mut all = Vec::new();
    comp((t - jj.len()) as u32, jj.len() + 1, &mut Vec::new(), &mut all);
    all.into_iter()
        .map(|c| Key { gst: Gst::new(), cuts: jj.iter().map(|&j| P::S(j)).collect(), counts: c, wpos: BTreeMap::new() })
        .collect()
}

/// The admissible A_1 of a cell (certify2.a1_range); the drivers still take it from the Python.
#[allow(dead_code)]
pub fn a1_range(t: usize, case: &str, l: i64, k: i64) -> (i64, i64) {
    let (e, dl) = case_ed(case).unwrap();
    (l * (k + e as i64 - dl as i64) + (l * l) / 2 + 1, 2 * t as i64 * l - 1)
}

/// sum of the squares of the t roots of Q, from the first two coefficients A_1 = a, A_2 = b of H_0
pub fn c2_of(t: usize, l: i64, a: i64, b: i64) -> Rational {
    let t = t as i64;
    let q1 = a - 2 * t * l;
    let q2 = b - l * t * (2 * t - 1) - (2 * t - 2) * q1;
    Rational::from((q1 * q1, l * l)) - Rational::from((2 * q2, l))
}

/// all integers b that can be the A_2 of a Q with t roots in (0, 4) and first coefficient a
pub fn a2_range(t: usize, l: i64, a: i64) -> (i64, i64) {
    let p1 = Rational::from((2 * t as i64 * l - a, l));
    let c0 = c2_of(t, l, a, 0);
    let lo: Rational = (c0.clone() - Rational::from(4) * &p1) * Rational::from((l, 2));
    let hi: Rational = (c0 - p1.clone() * &p1 / Rational::from(t as i64)) * Rational::from((l, 2));
    let fl = |r: &Rational| -> i64 { rug::Integer::from(r.floor_ref()).to_i64().expect("A_2 out of range") };
    (fl(&lo) + 1, fl(&hi))
}
