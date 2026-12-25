//! Leaf mode (Q known): only the free roots of W~ are variables (port of gen/leafgen.py and of the
//! `LeafPat` it uses).  The search's own model again; the checker is called as the judge only.
use crate::cert::*;
use crate::model::*;
use crate::pat::{case_ed, rules, Atom, By, Gst, Rules};
use crate::pts::*;
use rug::{Integer, Rational};
use serde_json::{json, Map, Value};
use std::collections::BTreeMap;

/// What is fixed by Q alone.
pub struct QCtx {
    pub t: usize,
    pub case: String,
    pub e: usize,
    pub dl: usize,
    pub l: i64,
    pub k: i64,
    #[allow(dead_code)]
    pub q: Vec<i64>,
    pub j: Vec<u8>,
    pub mask: u32,
    /// the leaf-mode polynomials that divide Q (names, sorted)
    pub qdiv: Vec<String>,
    /// roots of U = Q / (sites, dividing polynomials), ascending
    pub uroots: Vec<f64>,
    pub cls: (u8, u8),
    /// log |Res(q_g, Q)| per table polynomial (leaf-mode ones)
    logres: Vec<f64>,
}

impl QCtx {
    /// Err: Q is not admissible (wrong shape, a root outside (0, 4), a repeated root)
    pub fn new(t: usize, case: &str, l: i64, q: &[i64], k: i64) -> Result<QCtx, String> {
        let tb = tab();
        let (e, dl) = case_ed(case)?;
        if q.len() != t + 1 || q[0] != l || l < 1 {
            return Err("Q has the wrong shape".into());
        }
        let qb = ints(q);
        let j: Vec<u8> = (1u8..=3).filter(|&j| pev_big(&qb, j as i64) == 0).collect();
        let mask = j.iter().map(|&j| 1u32 << (j - 1)).sum();
        let mut u = qb.clone();
        for &s in &j {
            u = pdivexact(&u, &[1, -(s as i64)]).ok_or("internal: division by a site")?;
        }
        let mut qdiv = Vec::new();
        for &g in &tb.leaf_sorted {
            if let Some(v) = pdivexact(&u, &tb.g[g].c) {
                u = v;
                qdiv.push(g);
            }
        }
        // the roots of U must be simple, inside (0, 4), and away from the sites and the divided-out roots
        for s in 0..=4 {
            if pev_big(&u, s) == 0 {
                return Err("points are not separated (a repeated root at a site, or a root at 0 or 4)".into());
            }
        }
        for &g in &qdiv {
            if pdivexact(&u, &tb.g[g].c).is_some() {
                return Err("points are not separated (a repeated factor)".into());
            }
        }
        let uroots = real_roots(&u, 0, 4)?;
        let par = |x: Integer| -> u8 { if x.is_odd() { 1 } else { 0 } };
        let cls = (par(pev_big(&u, 0)), par(pev_big(&u, 1)));
        let mut logres = vec![0.0; tb.g.len()];
        for &g in &tb.leaf_sorted {
            let r = resultant(&ints(&tb.g[g].c), &qb);
            logres[g] = if r == 0 { f64::NEG_INFINITY } else { ln_abs(&r) };
        }
        Ok(QCtx { t, case: case.to_string(), e, dl, l, k, q: q.to_vec(), j, mask, qdiv: qdiv.iter().map(|&g| tb.g[g].name.to_string()).collect(), uroots, cls, logres })
    }
    pub fn m(&self) -> usize {
        self.t + self.e + self.dl
    }
}

/// a root of Q~: a table point or a root of U
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum LP {
    T(P),
    R(usize),
}

#[derive(Clone, Debug, PartialEq, Eq, Hash)]
pub struct LKey {
    pub gst: Gst,
    pub wpos: BTreeMap<String, u32>,
}

pub struct LeafPat<'a> {
    pub ctx: &'a QCtx,
    pub key: LKey,
    pub ent: Vec<LP>,
    pub strip: Vec<P>,
    /// slot -> fixed point or variable index
    pub vent: Vec<Result<usize, P>>,
    pub wpos: Vec<(P, usize)>,
    pub n: usize,
    pub impossible: bool,
    vlo: Vec<LP>,
    vhi: Vec<Option<LP>>,
    pub cv: Rational,
    pub cvf: Rational,
}

impl<'a> LeafPat<'a> {
    fn val(&self, p: &LP) -> f64 {
        match *p {
            LP::T(q) => q.val(),
            LP::R(i) => self.ctx.uroots[i],
        }
    }

    pub fn new(ctx: &'a QCtx, key: &LKey) -> Result<LeafPat<'a>, String> {
        let tb = tab();
        for (g, st) in &key.gst {
            let gi = gidx(g).ok_or("unknown polynomial")?;
            if !tb.g[gi].leaf || !["n", "q", "w"].contains(&st.as_str()) {
                return Err("bad state".into());
            }
            if (st == "q") != ctx.qdiv.contains(g) {
                return Err(format!("state of {} contradicts Q", g));
            }
        }
        if ctx.qdiv.iter().any(|g| !key.gst.contains_key(g)) {
            return Err("the state of a divisor of Q must be declared".into());
        }
        let mut strip: Vec<P> = ctx.j.iter().map(|&j| P::S(j)).collect();
        for g in &ctx.qdiv {
            strip.extend(gpts(gidx(g).unwrap()));
        }
        let mut ent: Vec<LP> = Vec::new();
        if ctx.dl == 1 {
            ent.push(LP::T(P::S(0)));
        }
        ent.extend(strip.iter().map(|p| LP::T(*p)));
        ent.extend((0..ctx.uroots.len()).map(LP::R));
        if ctx.e == 1 {
            ent.push(LP::T(P::S(4)));
        }
        let m = ctx.m();
        if ent.len() != m {
            return Err("wrong number of roots".into());
        }
        let mut pat = LeafPat {
            ctx,
            key: key.clone(),
            ent: Vec::new(),
            strip,
            vent: Vec::new(),
            wpos: Vec::new(),
            n: 0,
            impossible: false,
            vlo: Vec::new(),
            vhi: Vec::new(),
            cv: Rational::new(),
            cvf: Rational::new(),
        };
        ent.sort_by(|a, b| pat.val(a).partial_cmp(&pat.val(b)).unwrap());
        pat.ent = ent;
        let mut vent: Vec<Option<P>> = vec![None; m];
        let mut taken = vec![false; m];
        let mut impossible = false;
        for (g, st) in &key.gst {
            if st == "w" {
                for p in gpts(gidx(g).unwrap()) {
                    let nq = pat.below(&p);
                    if nq == 0 || taken[nq - 1] {
                        impossible = true;
                        continue;
                    }
                    taken[nq - 1] = true;
                    vent[nq - 1] = Some(p);
                }
            }
        }
        let mut nv = 0;
        pat.vent = vent
            .into_iter()
            .map(|v| match v {
                Some(p) => Err(p),
                None => {
                    nv += 1;
                    Ok(nv - 1)
                }
            })
            .collect();
        pat.n = nv;
        for (name, &v) in &key.wpos {
            let p = P::parse(name).ok_or("W position at an unknown point")?;
            let known = match p {
                P::S(_) => true,
                P::G(g, _) => tb.g[g as usize].leaf,
                P::R(..) => false,
            };
            if !known || pat.rootpos(&p).is_some() || pat.cslot(&p).is_some() {
                return Err("W position at a root".into());
            }
            let nq = pat.below(&p);
            let v = v as usize;
            if !((v + 1 == nq || v == nq) && v <= m) {
                return Err("W position contradicts interlacing".into());
            }
            if !pat.wopts(&p).contains(&v) {
                impossible = true;
            }
            pat.wpos.push((p, v));
        }
        pat.impossible = impossible;
        let mut vlo: Vec<LP> = pat.ent.clone();
        let mut vhi: Vec<Option<LP>> = (0..m).map(|k| if k + 1 < m { Some(pat.ent[k + 1]) } else { None }).collect();
        for &(p, v) in &pat.wpos {
            for k in 0..m {
                if k < v {
                    vhi[k] = Some(match vhi[k] {
                        Some(h) if pat.val(&h) <= p.val() => h,
                        _ => LP::T(p),
                    });
                } else if p.val() > pat.val(&vlo[k]) {
                    vlo[k] = LP::T(p);
                }
            }
        }
        for (k, ve) in pat.vent.iter().enumerate() {
            if let Err(p) = ve {
                vlo[k] = LP::T(*p);
                vhi[k] = Some(LP::T(*p));
            }
        }
        pat.vlo = vlo;
        pat.vhi = vhi;
        pat.cv = Rational::from(2 * ctx.t as i64 - ctx.k + 3 * ctx.e as i64 + ctx.dl as i64) - Rational::from((ctx.l, 2));
        let mut cvf = pat.cv.clone();
        for (g, st) in &key.gst {
            if st == "w" {
                cvf -= tb.g[gidx(g).unwrap()].trace();
            }
        }
        pat.cvf = cvf;
        Ok(pat)
    }

    pub fn rootpos(&self, p: &P) -> Option<usize> {
        self.ent.iter().position(|e| *e == LP::T(*p))
    }
    pub fn cslot(&self, p: &P) -> Option<usize> {
        self.vent.iter().position(|e| *e == Err(*p))
    }
    pub fn below(&self, p: &P) -> usize {
        let pv = p.val();
        self.ent.iter().filter(|e| **e != LP::T(*p) && self.val(e) < pv).count()
    }
    pub fn wopts(&self, p: &P) -> Vec<usize> {
        let nq = self.below(p);
        if nq == 0 {
            return vec![0];
        }
        match self.vent[nq - 1] {
            Err(q) => vec![nq - 1 + if q.below(p) { 1 } else { 0 }],
            Ok(_) => vec![nq - 1, nq],
        }
    }
    pub fn vside(&self, k: usize, p: &P) -> Option<i8> {
        if let Some(rp) = self.rootpos(p) {
            return Some(if k >= rp { 1 } else { -1 });
        }
        if *p == P::S(0) {
            return Some(1);
        }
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

    pub fn empty(&self) -> bool {
        if self.impossible {
            return true;
        }
        for k in 0..self.ctx.m() {
            if let (Ok(_), Some(h)) = (self.vent[k], self.vhi[k]) {
                let l = self.vlo[k];
                if l != h && self.val(&l) >= self.val(&h) {
                    return true;
                }
                if l == h && matches!(l, LP::T(p) if p.rat().is_some()) {
                    return true;
                }
            }
        }
        let mut s = Mix::zero();
        for p in &self.vlo {
            match *p {
                LP::T(q) => s.add_point(q),
                LP::R(i) => {
                    s.f += self.ctx.uroots[i];
                    s.alg = true;
                }
            }
        }
        s.surely_ge(&self.cv)
    }

    pub fn chains(&self) -> Vec<(CT, CT)> {
        let m = self.ctx.m();
        let mut ch = Vec::new();
        for k in 0..m {
            if let Ok(i) = self.vent[k] {
                ch.push((CT::C(self.val(&self.ent[k])), CT::X(i)));
                if k + 1 < m {
                    ch.push((CT::X(i), CT::C(self.val(&self.ent[k + 1]))));
                }
            }
        }
        for &(p, nv) in &self.wpos {
            if nv >= 1 {
                if let Ok(i) = self.vent[nv - 1] {
                    ch.push((CT::X(i), CT::C(p.val())));
                }
            }
            if nv < m {
                if let Ok(i) = self.vent[nv] {
                    ch.push((CT::C(p.val()), CT::X(i)));
                }
            }
        }
        ch
    }

    fn wgroups(&self) -> Vec<usize> {
        self.key.gst.iter().filter(|(_, st)| st.as_str() == "w").filter_map(|(g, _)| gidx(g)).collect()
    }

    pub fn constraint(&self, name: &str, rl: &Rules) -> Result<(f64, Vec<Atom>), String> {
        let tb = tab();
        if self.impossible {
            return Err("impossible pattern".into());
        }
        let wgroups = self.wgroups();
        let mut atoms = Vec::new();
        const LN2: f64 = std::f64::consts::LN_2;
        if name == "n" {
            // n = 2^[B0] prod_v |Q(v)|,   |Q(v)| = L prod_i |v - y_i|
            let mut lf = if self.ctx.case == "B0" { LN2 } else { 0.0 };
            for (kk, ve) in self.vent.iter().enumerate() {
                if let Ok(vv) = ve {
                    lf += (self.ctx.l as f64).ln();
                    for (p0, en) in self.ent.iter().enumerate() {
                        let pole = matches!(en, LP::T(P::S(0)) | LP::T(P::S(4)));
                        if pole && !matches!(en, LP::T(p) if self.strip.contains(p)) {
                            continue;
                        }
                        atoms.push(Atom { i: *vv, j: None, c: self.val(en), sg: if kk >= p0 { 1 } else { -1 } });
                    }
                }
            }
            for &g in &wgroups {
                lf += self.ctx.logres[g];
            }
            return Ok((lf, atoms));
        }
        if let Some(g) = name.strip_prefix("WG") {
            if !rl.wg.iter().any(|x| x == g) {
                return Err(format!("{} is not available in this state", name));
            }
            let gi = gidx(g).unwrap();
            let pts = gpts(gi);
            let mut lf = pts.len() as f64 * LN2;
            for (kk, ve) in self.vent.iter().enumerate() {
                if let Ok(vv) = ve {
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
        let b = name.as_bytes();
        if b.len() == 2 && b[0] == b'W' && (b'0'..=b'4').contains(&b[1]) {
            let j = (b[1] - b'0') as usize;
            let w = rl.wmin[j].ok_or_else(|| format!("{} is not forced in this parity class", name))?;
            let p = P::S(j as u8);
            let mut lf = LN2 - (w as f64).ln();
            for (kk, ve) in self.vent.iter().enumerate() {
                if let Ok(vv) = ve {
                    let sg = self.vside(kk, &p).ok_or_else(|| format!("{} needs the position of the site among the roots of W~", name))?;
                    atoms.push(Atom { i: *vv, j: None, c: j as f64, sg });
                }
            }
            for &g in &wgroups {
                lf += (pev(&tb.g[g].c, j as i64).unsigned_abs() as f64).ln();
            }
            return Ok((lf, atoms));
        }
        Err(format!("constraint not available at a leaf: {}", name))
    }

    pub fn vvals(&self, u: &[f64]) -> Vec<f64> {
        self.vent
            .iter()
            .map(|ve| match ve {
                Ok(i) => u[*i],
                Err(p) => p.val(),
            })
            .collect()
    }
}

pub fn leaf_model(pat: &LeafPat, rl: &Rules) -> FModel {
    let n = pat.n;
    let mut fm = FModel::empty_model(n, 0, false);
    let mut cand: Vec<String> = vec!["n".into()];
    cand.extend((0..5).filter(|&j| rl.wmin[j].is_some()).map(|j| format!("W{}", j)));
    cand.extend(rl.wg.iter().map(|g| format!("WG{}", g)));
    for nm in &cand {
        if let Ok((lf, atoms)) = pat.constraint(nm, rl) {
            fm.add_constraint(nm, lf, &atoms);
        }
    }
    let mut a = vec![vec![0.0; fm.nu]; 1];
    for i in 0..n {
        a[0][i] = 1.0;
    }
    fm.a = a;
    fm.b = vec![pat.cvf.to_f64()];
    fm.chains = pat.chains();
    fm
}

fn missing_leaf(pat: &LeafPat, fm: &FModel, rl: &Rules, groups: &[String], u: &[f64]) -> Vec<(f64, By)> {
    let tb = tab();
    let v = pat.vvals(u);
    let mut out: Vec<(f64, By)> = Vec::new();
    for j in 0..5 {
        if let Some(wm) = rl.wmin[j] {
            if !fm.has(&format!("W{}", j)) {
                let wv: f64 = 2.0 * v.iter().map(|&x| (x - j as f64).abs()).product::<f64>();
                out.push(((wv.max(1e-300) / wm as f64).ln(), ("w".into(), format!("s{}", j))));
            }
        }
    }
    let nw = |g: usize| -> f64 {
        let pts = &tb.g[g].roots;
        let mut s = pts.len() as f64 * std::f64::consts::LN_2;
        for &x in &v {
            for &pt in pts {
                s += (x - pt).abs().max(1e-300).ln();
            }
        }
        s
    };
    for g in &rl.wg {
        if !fm.has(&format!("WG{}", g)) {
            let gi = gidx(g).unwrap();
            if let Some(p) = gpts(gi).into_iter().find(|p| !pat.key.wpos.contains_key(&p.name()) && pat.rootpos(p).is_none() && pat.wopts(p).len() > 1) {
                out.push((nw(gi), ("w".into(), p.name())));
            }
        }
    }
    for g in groups {
        if !pat.key.gst.contains_key(g) {
            out.push((nw(gidx(g).expect("unknown polynomial in the group list")), ("g".into(), g.clone())));
        }
    }
    out
}

fn leaf_children(pat: &LeafPat, key: &LKey, by: &By) -> Result<Vec<LKey>, String> {
    let mut out = Vec::new();
    if by.0 == "g" {
        let gi = gidx(&by.1).ok_or("bad group split")?;
        if !tab().g[gi].leaf || key.gst.contains_key(&by.1) || pat.ctx.qdiv.contains(&by.1) {
            return Err("bad group split".into());
        }
        for st in ["n", "w"] {
            let mut k2 = key.clone();
            k2.gst.insert(by.1.clone(), st.into());
            out.push(k2);
        }
    } else {
        let p = P::parse(&by.1).ok_or("bad W split")?;
        if by.0 != "w" || key.wpos.contains_key(&by.1) || matches!(p, P::R(..)) {
            return Err("bad W split".into());
        }
        for nv in pat.wopts(&p) {
            let mut k2 = key.clone();
            k2.wpos.insert(by.1.clone(), nv as u32);
            out.push(k2);
        }
    }
    Ok(out)
}

pub struct LeafSearch {
    pub t: usize,
    pub case: String,
    pub l: i64,
    pub q: Vec<i64>,
    pub k: i64,
    pub groups: Vec<String>,
    pub maxnodes: usize,
    pub records: Vec<Value>,
    pub nsolve: usize,
    pub survivor: Option<Value>,
    pub judge: crate::search::Judge,
}

impl LeafSearch {
    pub fn new(t: usize, case: &str, l: i64, q: &[i64], k: i64, groups: &[String], maxnodes: usize) -> LeafSearch {
        LeafSearch { t, case: case.into(), l, q: q.to_vec(), k, groups: groups.to_vec(), maxnodes, records: vec![], nsolve: 0, survivor: None, judge: crate::search::Judge::Exact }
    }

    fn rec(&self, key: &LKey, ty: &str) -> Map<String, Value> {
        let mut m = Map::new();
        m.insert("t".into(), json!(self.t));
        m.insert("case".into(), json!(self.case));
        m.insert("L".into(), json!(self.l));
        m.insert("Q".into(), json!(self.q));
        m.insert("gst".into(), json!(key.gst));
        m.insert("wpos".into(), json!(key.wpos));
        m.insert("type".into(), json!(ty));
        m
    }

    fn accept(&self, jq: &Option<QJudge>, key: &LKey, c: &Cert) -> bool {
        match jq {
            None => true,
            Some(j) => j.check(&key.gst, &key.wpos, c).is_ok(),
        }
    }

    fn node(&mut self, ctx: &QCtx, jq: &Option<QJudge>, key: &LKey) -> Result<bool, String> {
        let pat = LeafPat::new(ctx, key)?;
        let rl = match rules(&ctx.case, ctx.mask, &key.gst, ctx.cls) {
            Some(r) => r,
            None => return Ok(true),
        };
        if pat.empty() {
            return Ok(true);
        }
        self.nsolve += 1;
        if self.nsolve > self.maxnodes {
            return Err("node budget exhausted".into());
        }
        let fm = leaf_model(&pat, &rl);
        let o = fm.solve(1.0, 0.15, 1e-10, false);
        let mut st = o.st;
        if st == St::Empty {
            if jq.is_none() {
                return Ok(true);
            }
            if let Some(fk) = &o.farkas {
                for c in farkas_candidates(pat.n, 0, &fm.chains, fk, 0, 0) {
                    if self.accept(jq, key, &c) {
                        let mut m = self.rec(key, "qleaf");
                        cert_fields(&mut m, &c);
                        self.records.push(Value::Object(m));
                        return Ok(true);
                    }
                }
            }
            return Err("empty cell without a certificate".into());
        }
        let mut sol = o.sol.unwrap();
        if st == St::Excluded {
            let mut attempts = 0;
            loop {
                let c = to_cert(&fm, &sol, 0, 0)?;
                if self.accept(jq, key, &c) {
                    let mut m = self.rec(key, "qleaf");
                    cert_fields(&mut m, &c);
                    self.records.push(Value::Object(m));
                    return Ok(true);
                }
                if sol.early {
                    let o2 = fm.solve_opts(Some(&sol.u), sol.mu, 0.15, 1e-10, false, false);
                    st = o2.st;
                    sol = o2.sol.unwrap();
                    if st != St::Excluded {
                        break;
                    }
                    continue;
                }
                attempts += 1;
                if attempts > 3 {
                    st = St::Undecided;
                    break;
                }
                let o2 = fm.solve_from(Some(&sol.u), sol.mu, 0.1, (sol.mu * 1e-2).max(1e-11), true);
                if o2.st != St::Excluded {
                    st = St::Undecided;
                    break;
                }
                sol = o2.sol.unwrap();
            }
        }
        let miss = missing_leaf(&pat, &fm, &rl, &self.groups, &sol.u);
        let viol: Vec<(f64, By)> = miss.iter().filter(|m| m.0 < -1e-9).cloned().collect();
        let by = if let Some(v) = first_of(&viol) {
            v.1.clone()
        } else if st == St::Undecided && !miss.is_empty() {
            first_of(&miss).unwrap().1.clone()
        } else {
            self.survivor = Some(json!({"status": if st == St::Undecided { "undecided" } else { "feasible" }, "s": sol.s}));
            return Ok(false);
        };
        let mut m = self.rec(key, "qsplit");
        m.insert("by".into(), json!([by.0, by.1]));
        self.records.push(Value::Object(m));
        for k in leaf_children(&pat, key, &by)? {
            if !self.node(ctx, jq, &k)? {
                return Ok(false);
            }
        }
        Ok(true)
    }

    /// "killed" (the records hold a complete certificate tree), "survives", "invalid" (Q has a root
    /// outside (0, 4) or a repeated root: not a certificate, reported separately) or "error: ..."
    pub fn run(&mut self) -> String {
        let ctx = match QCtx::new(self.t, &self.case, self.l, &self.q, self.k) {
            Ok(c) => c,
            Err(_) => return "invalid".into(),
        };
        let jq = if self.judge == crate::search::Judge::Exact { Some(QJudge::new(self.t, &self.case, self.l, &self.q, self.k)) } else { None };
        let key = LKey { gst: ctx.qdiv.iter().map(|g| (g.clone(), "q".to_string())).collect(), wpos: BTreeMap::new() };
        match self.node(&ctx, &jq, &key) {
            Err(e) => format!("error: {}", e),
            Ok(true) => {
                self.records.push(json!({"type": "qclaim", "t": self.t, "case": self.case, "L": self.l, "Q": self.q}));
                "killed".into()
            }
            Ok(false) => "survives".into(),
        }
    }
}
