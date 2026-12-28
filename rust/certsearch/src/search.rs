//! Depth-first proof search in root mode (port of `Search` and `Search2` of gen/rootgen.py).
//!
//! Level 1: one (cell, mask, parity class); node(key, alo, ahi) decides whether the pattern is excluded
//! for every A_1 of the interval.  Level 2: one A_1 in addition; node(key, blo, bhi) decides the pattern
//! for every A_2 of the interval, and may cut the interval of a root of Q at a rational point.
//! Only the records written mean anything, and only after the checker has verified the claim built on them.
use crate::cert::*;
use crate::diag::{self, Diag};
use crate::model::*;
use crate::pat::*;
use crate::pts::*;
use serde_json::{json, Value};
use std::collections::{HashMap, HashSet};
use std::io::Write;
use std::time::{Duration, Instant};

#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Judge {
    /// every certificate is checked exactly by the checker of part 1 before it counts (the search proper)
    Exact,
    /// real-unit tests only: the float verdict "excluded" or "empty" counts at once.  Stricter than Exact
    /// for the question "does the search exclude this unit", and it works for any trace.
    Float,
}

pub enum SErr {
    /// a numerical failure of the float search: the interval is simply not decided
    Num(String),
    /// node budget, an empty cell without a certificate, a malformed pattern: the job stops
    Run(String),
}

#[derive(Default)]
struct Store {
    leaves: HashMap<Key, Vec<(i64, i64)>>,
    splits: HashMap<Key, By>,
    dead: HashSet<Key>,
}

pub struct Search {
    pub cell: Cell,
    pub cls: (u8, u8),
    pub groups: Vec<String>,
    stores: HashMap<(u8, u8), Store>,
    pub out: Option<Box<dyn Write>>,
    pub nrec: usize,
    pub nleaf: usize,
    pub nsolve: usize,
    pub maxnodes: usize,
    pub survivor: Option<Value>,
    /// level 2: (A_1, tolerance on the chord error)
    pub l2: Option<(i64, f64)>,
    pub judge: Judge,
    pub m3: bool,
    pub t_solve: Duration,
    pub t_judge: Duration,
    pub njudge: usize,
    pub nrefused: usize,
    /// reasons the judge gave for refusing, with digits removed, and how often
    pub refusals: std::collections::BTreeMap<String, usize>,
    /// start points for the barrier (efficiency only): the last point of each pattern, and the point of the
    /// nearest solved ancestor of the node being searched
    seeds: HashMap<((u8, u8), Key), (Vec<f64>, f64)>,
    parent: Option<Vec<f64>>,
    /// output-only diagnostics (CERTSEARCH_DIAG, `certsearch one`): never read by the search
    pub diag: Option<Diag>,
    /// tests only: the judge refuses every certificate of an empty cell, to reach the stop "empty cell without a certificate"
    #[cfg(test)]
    pub force_refuse: bool,
}

/// id of a rational cut point N/D with D not dividing L, strictly inside (lo, hi), away from both ends and
/// as near to the target as a small denominator allows; None if the interval is too narrow
fn knob_seed() -> bool {
    static K: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
    *K.get_or_init(|| std::env::var("CERTSEARCH_SEED").map(|v| v != "0").unwrap_or(true))
}

fn ratcut(l: i64, lo: f64, hi: f64, target: f64) -> Option<String> {
    let w = hi - lo;
    if w < 2e-5 {
        return None;
    }
    let (a, b) = (lo + 0.12 * w, hi - 0.12 * w);
    let target = target.max(a).min(b);
    for tol in [0.04, 0.1, 0.2, 0.5] {
        for d in 2i64..4000 {
            if l % d == 0 {
                continue;
            }
            let n = (target * d as f64).round_ties_even() as i64;
            for n2 in [n, n - 1, n + 1] {
                if n2 <= 0 || gcd(n2 as u64, d as u64) != 1 {
                    continue;
                }
                let r = n2 as f64 / d as f64;
                if a <= r && r <= b && (r - target).abs() <= tol * w {
                    let pid = format!("r{}/{}", n2, d);
                    if P::parse(&pid).is_some() {
                        return Some(pid);
                    }
                }
            }
        }
    }
    None
}

impl Search {
    pub fn new(cell: Cell, cls: (u8, u8), groups: &[String], maxnodes: usize, out: Option<Box<dyn Write>>) -> Search {
        Search {
            cell,
            cls,
            groups: groups.to_vec(),
            stores: HashMap::new(),
            out,
            nrec: 0,
            nleaf: 0,
            nsolve: 0,
            maxnodes,
            survivor: None,
            l2: None,
            judge: Judge::Exact,
            m3: std::env::var("T14CUTS_M3").map(|v| !v.is_empty()).unwrap_or(false),
            t_solve: Duration::ZERO,
            t_judge: Duration::ZERO,
            njudge: 0,
            nrefused: 0,
            refusals: Default::default(),
            seeds: HashMap::new(),
            parent: None,
            diag: None,
            #[cfg(test)]
            force_refuse: false,
        }
    }
    pub fn level2(mut self, a1: i64, tol: Option<f64>) -> Search {
        // c2 moves by 2/L per step of A_2
        let tol = tol.unwrap_or(0.02 * 2.0 / self.cell.l as f64);
        self.l2 = Some((a1, tol));
        self
    }

    fn store(&mut self) -> &mut Store {
        self.stores.entry(self.cls).or_default()
    }

    fn emit(&mut self, rec: &Value, leaf: bool) -> Result<(), SErr> {
        self.nrec += 1;
        if leaf {
            self.nleaf += 1;
        }
        if let Some(o) = self.out.as_mut() {
            writeln!(o, "{}", rec).map_err(|e| SErr::Run(format!("write: {}", e)))?;
        }
        Ok(())
    }

    fn split_rec(&mut self, key: &Key, by: &By) -> Result<(), SErr> {
        self.store().splits.insert(key.clone(), by.clone());
        let rec = split_json(&self.cell, self.cls, key, by);
        self.emit(&rec, false)
    }

    /// The pattern under the parity class lab.  The class of a pattern is the class of its own U; after
    /// "q divides Q" with a q that is even at some integer site it can differ from the parent's, and the
    /// sub-tree is then searched, and recorded, under each possible class.
    fn under(&mut self, lab: (u8, u8), key: &Key, lo: i64, hi: i64) -> Result<bool, SErr> {
        let here = self.cls;
        self.cls = lab;
        let r = self.node(key, lo, hi);
        self.cls = here;
        r
    }

    /// a residue split that raises a lower bound in every child, or the cut it needs first
    fn m3_split(&self, key: &Key) -> Result<Option<By>, SErr> {
        if !self.m3 {
            return Ok(None);
        }
        let rl0 = match rules(&self.cell.case, self.cell.mask, &key.gst, self.cls) {
            Some(r) => r,
            None => return Ok(None),
        };
        for (arg, site) in [("m3a", Some(P::S(3))), ("m3b", Some(P::S(1))), ("m4", None)] {
            if key.gst.contains_key(arg) {
                continue;
            }
            if let Some(s) = site {
                if !key.cuts.contains(&s) {
                    return Ok(Some(("cut".into(), s.name())));
                }
            }
            let by: By = ("g".into(), arg.into());
            let mut gain = true;
            for kid in children(&self.cell, key, &by).map_err(SErr::Run)? {
                if let Some(rk) = rules(&self.cell.case, self.cell.mask, &kid.gst, self.cls) {
                    if rk.xmin == rl0.xmin {
                        gain = false;
                    }
                }
            }
            if gain {
                return Ok(Some(by));
            }
        }
        Ok(None)
    }

    fn accept(&mut self, key: &Key, c: &Cert) -> bool {
        self.accept_why(key, c).is_ok()
    }

    /// The judge's verdict on one certificate, with its refusal text.  The accounting is that of `accept`.
    fn accept_why(&mut self, key: &Key, c: &Cert) -> Result<(), String> {
        if self.judge == Judge::Float {
            return Ok(());
        }
        let t0 = Instant::now();
        let r = judge_root(&self.cell, self.cls, key, c);
        self.t_judge += t0.elapsed();
        self.njudge += 1;
        if let Err(e) = &r {
            self.nrefused += 1;
            let why: String = e.chars().filter(|c| !c.is_ascii_digit()).take(70).collect();
            *self.refusals.entry(why).or_insert(0) += 1;
        }
        r.map(|_| ())
    }

    /// The verdict on a certificate of an empty cell (a Farkas candidate).  In tests `force_refuse` makes the judge
    /// refuse these, counted as a refusal, to reach the stop "empty cell without a certificate".
    fn accept_farkas(&mut self, key: &Key, c: &Cert) -> Result<(), String> {
        #[cfg(test)]
        if self.force_refuse {
            self.njudge += 1;
            self.nrefused += 1;
            return Err("test: refused".to_string());
        }
        self.accept_why(key, c)
    }

    /// where the search is, for a heartbeat or the end of a run (diagnostics only)
    pub fn snapshot(&self, key: Option<&Key>, a1: i64) -> Value {
        let d = self.diag.as_ref();
        json!({"solves": self.nsolve, "depth": d.map_or(0, |d| d.depth), "maxdepth": d.map_or(0, |d| d.maxdepth), "a1": a1,
               "sec": d.map_or(0.0, |d| d.sec()), "leaves": self.nleaf, "records": self.nrec, "judged": self.njudge, "refused": self.nrefused,
               "key": key.map(key_json)})
    }

    /// the end of a `certsearch one` run: the last heartbeat and the result go to the sidecar
    pub fn diag_finish(&mut self, result: &str, a1: i64) {
        let snap = self.snapshot(None, a1);
        if let Some(d) = self.diag.as_mut() {
            d.finish(result, snap);
        }
    }

    /// True if the pattern is excluded on the whole interval (certificates emitted).
    pub fn node(&mut self, key: &Key, lo: i64, hi: i64) -> Result<bool, SErr> {
        if let Some(d) = self.diag.as_mut() {
            d.enter();
        }
        let r = self.node_inner(key, lo, hi);
        if let Some(d) = self.diag.as_mut() {
            d.leave();
        }
        r
    }

    fn node_inner(&mut self, key: &Key, lo: i64, hi: i64) -> Result<bool, SErr> {
        let cell = self.cell.clone();
        let rl = match rules(&cell.case, cell.mask, &key.gst, self.cls) {
            Some(r) => r,
            None => return Ok(true),
        };
        let l2 = self.l2;
        {
            let st = self.store();
            if l2.is_some() && st.dead.contains(key) {
                return Ok(true);
            }
            if st.leaves.get(key).map_or(false, |v| v.iter().any(|&(a, b)| a <= lo && hi <= b)) {
                return Ok(true);
            }
        }
        let by: By;
        let mut point: Option<(Vec<f64>, Pat)> = None;
        match Pat::new(&cell, key) {
            Err(PatErr::Bad(s)) => return Err(SErr::Run(format!("malformed pattern: {}", s))),
            Err(PatErr::Incomplete(p)) => {
                by = match self.store().splits.get(key).cloned() {
                    Some(b) => b,
                    None => {
                        let b: By = ("cut".into(), p.name());
                        self.split_rec(key, &b)?;
                        b
                    }
                };
            }
            Ok(pat) => {
                let empty = match l2 {
                    Some((a1, _)) => pat.empty(a1),
                    None => (lo..=hi).all(|a| pat.empty(a)),
                };
                if empty {
                    return Ok(true);
                }
                self.nsolve += 1;
                if self.nsolve > self.maxnodes {
                    if self.diag.is_some() {
                        let ev = json!({"kind": "node budget exhausted", "solve": self.nsolve, "depth": self.diag.as_ref().map_or(0, |d| d.depth),
                                        "maxdepth": self.diag.as_ref().map_or(0, |d| d.maxdepth), "a1": lo, "range": [lo, hi], "key": key_json(key),
                                        "depth_hist": self.diag.as_ref().map(|d| d.depth_hist()), "record": diag::node_record(&cell, self.cls, key, (lo, hi))});
                        if let Some(d) = self.diag.as_mut() {
                            d.event(ev);
                        }
                    }
                    return Err(SErr::Run("node budget exhausted".into()));
                }
                if self.diag.is_some() {
                    if let Some(d) = self.diag.as_mut() {
                        d.solved();
                    }
                    if self.diag.as_ref().map_or(false, |d| d.due(self.nsolve)) {
                        let snap = self.snapshot(Some(key), lo);
                        if let Some(d) = self.diag.as_mut() {
                            d.tick(self.nsolve, snap);
                        }
                    }
                }
                let (a_lo, a_hi) = match l2 {
                    Some((a1, _)) => (a1, a1),
                    None => (lo, hi),
                };
                let fm = FModel::root(&pat, &rl, a_lo, a_hi, l2.map(|_| (lo, hi)));
                let t0 = Instant::now();
                let skey = (self.cls, key.clone());
                let o = if knob_seed() {
                    let kb = knobs();
                    let known = self.stores.get(&self.cls).map_or(false, |st| st.splits.contains_key(key));
                    // the last point of this pattern, and the point of the nearest solved ancestor, as points
                    // of this model (None when they are not strictly inside it)
                    let fit = |u: &Vec<f64>| if kb.known { fm.adapt_seed(u) } else { Some(u.clone()) }.filter(|u2| fm.seed_ok(u2));
                    let own: Option<(Vec<f64>, f64)> = self.seeds.get(&skey).and_then(|(u, m)| fit(u).map(|u2| (u2, *m)));
                    let par: Option<Vec<f64>> = if own.is_none() || kb.known { self.parent.as_ref().and_then(|u| fit(u)) } else { None };
                    // The pattern was split before, and a known point is strictly feasible here: the solve
                    // could only report Feasible, and the split is already chosen.
                    let mut skip: Option<(Vec<f64>, f64)> = None;
                    if known {
                        if let Some((u, _)) = &own {
                            let s = fm.min_value(u);
                            if s > 1e-7 {
                                skip = Some((u.clone(), s));
                            }
                        }
                        if skip.is_none() && kb.known {
                            if let Some(u) = &par {
                                let s = fm.min_value(u);
                                if s > 1e-7 {
                                    skip = Some((u.clone(), s));
                                }
                            }
                        }
                    }
                    match skip {
                        Some((u, s)) => {
                            prof::add(&prof::SKIPPED, 1);
                            Out { st: St::Feasible, sol: Some(Sol { u, s, lam: vec![], nu: vec![], mu: 0.0, lex: vec![], early: false }), farkas: None }
                        }
                        None => {
                            let smu = match &own {
                                Some((_, m)) if known && kb.seedmu => Some(*m),
                                _ => None,
                            };
                            fm.solve_node(own.as_ref().map(|x| &x.0[..]).or(par.as_deref()), smu, known && kb.known, 1.0, 0.15, 1e-10)
                        }
                    }
                } else {
                    fm.solve(1.0, 0.15, 1e-10, false)
                };
                self.t_solve += t0.elapsed();
                let mut st = o.st;
                if st == St::Empty {
                    if self.judge == Judge::Float {
                        return Ok(true);
                    }
                    let mut verdicts: Vec<Value> = vec![];
                    if let Some(fk) = &o.farkas {
                        for c in farkas_candidates(pat.n, pat.tf, &fm.chains, fk, a_lo, a_hi) {
                            match self.accept_farkas(key, &c) {
                                Ok(()) => {
                                    let rec = leaf_json(&cell, self.cls, key, &c);
                                    self.emit(&rec, true)?;
                                    if l2.is_some() {
                                        self.store().dead.insert(key.clone());
                                    } else {
                                        self.store().leaves.entry(key.clone()).or_default().push((lo, hi));
                                    }
                                    return Ok(true);
                                }
                                Err(why) => {
                                    if self.diag.is_some() {
                                        verdicts.push(json!({"lden": c.lden, "refused": diag::cap(&why)}));
                                    }
                                }
                            }
                        }
                    }
                    if l2.is_none() && lo < hi {
                        // degenerate over the interval: decide the integers one by one
                        let mid = (lo + hi).div_euclid(2);
                        return Ok(self.node(key, lo, mid)? && self.node(key, mid + 1, hi)?);
                    }
                    if self.diag.is_some() {
                        let margin = f64::from_bits(prof::get(&prof::EMPTY_MARGIN));
                        let ev = json!({"kind": "empty cell without a certificate", "solve": self.nsolve, "depth": self.diag.as_ref().map_or(0, |d| d.depth),
                                        "a1": a_lo, "range": [a_lo, a_hi], "key": key_json(key), "n": pat.n, "tf": pat.tf, "chains": fm.chains.len(),
                                        "farkas": o.farkas.is_some(), "candidates": verdicts.len(), "verdicts": verdicts, "margin": margin,
                                        "record": diag::node_record(&cell, self.cls, key, (a_lo, a_hi))});
                        if let Some(d) = self.diag.as_mut() {
                            d.event(ev);
                        }
                    }
                    return Err(SErr::Run(format!("empty cell without a certificate: {} A1={}", key_json(key), a_lo)));
                }
                let mut sol = o.sol.unwrap();
                if st == St::Excluded {
                    let mut attempts = 0;
                    loop {
                        let c = match l2 {
                            Some((a1, _)) => to_cert2(&fm, &sol, a1, lo, hi),
                            None => to_cert(&fm, &sol, lo, hi),
                        }
                        .map_err(SErr::Num)?;
                        if self.accept(key, &c) {
                            let rec = leaf_json(&cell, self.cls, key, &c);
                            self.emit(&rec, true)?;
                            self.store().leaves.entry(key.clone()).or_default().push((lo, hi));
                            return Ok(true);
                        }
                        let t0 = Instant::now();
                        if sol.early {
                            // the early stop did not give a certificate: go on with the ordinary schedule
                            let o2 = fm.solve_opts(Some(&sol.u), sol.mu, 0.15, 1e-10, false, false);
                            self.t_solve += t0.elapsed();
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
                        self.t_solve += t0.elapsed();
                        if o2.st != St::Excluded {
                            st = St::Undecided;
                            break;
                        }
                        sol = o2.sol.unwrap();
                    }
                }
                let u = sol.u.clone();
                if knob_seed() {
                    // the mu of the solve that gave the point (a skipped solve keeps the mu of the earlier one)
                    let mu = if sol.mu > 0.0 { sol.mu } else { self.seeds.get(&skey).map_or(0.0, |x| x.1) };
                    self.seeds.insert(skey, (u.clone(), mu));
                }
                by = match self.store().splits.get(key).cloned() {
                    Some(b) => b,
                    None => {
                        let miss = missing_root(&pat, &fm, &rl, &self.groups, &u);
                        let viol: Vec<(f64, By)> = miss.iter().filter(|m| m.0 < -1e-9).cloned().collect();
                        let status = if st == St::Undecided { "undecided" } else { "feasible" };
                        let mut chosen: Option<By> = None;
                        if let Some(v) = first_of(&viol) {
                            chosen = Some(v.1.clone());
                        } else if st == St::Undecided && !miss.is_empty() {
                            chosen = first_of(&miss).map(|m| m.1.clone());
                        } else if let Some((a1, tol)) = l2 {
                            // every constraint of level 1 is present: shrink the chord error
                            let lv = fm.lvl2.as_ref().unwrap();
                            let slop: Vec<f64> = (0..pat.tf).map(|i| (u[i] - lv.ylo[i]) * (lv.yhi[i] - u[i])).collect();
                            let total: f64 = slop.iter().sum();
                            let by3 = self.m3_split(key)?;
                            if by3.is_some() {
                                chosen = by3;
                            } else if pat.tf > 0 && total > tol {
                                let mut order: Vec<usize> = (0..pat.tf).collect();
                                order.sort_by(|&a, &b| slop[b].partial_cmp(&slop[a]).unwrap_or(std::cmp::Ordering::Equal));
                                for i in order {
                                    if let Some(rc) = ratcut(cell.l, lv.ylo[i], lv.yhi[i], u[i]) {
                                        if !pat.key.cuts.iter().any(|c| c.name() == rc) {
                                            chosen = Some(("cut".into(), rc));
                                            break;
                                        }
                                    }
                                }
                            }
                            if chosen.is_none() {
                                self.survivor = Some(json!({"key": key_json(key), "A1": a1, "A2": [lo, hi], "status": status, "s": sol.s,
                                    "slop": if pat.tf > 0 { total } else { 0.0 }, "y": &u[..pat.tf], "v": &u[pat.tf..pat.n]}));
                                return Ok(false);
                            }
                        } else {
                            chosen = self.m3_split(key)?;
                            if chosen.is_none() {
                                self.survivor = Some(json!({"key": key_json(key), "A1": [lo, hi], "status": status, "s": sol.s,
                                    "a": if fm.var_a { u[pat.n] } else { lo as f64 }, "y": &u[..pat.tf], "v": &u[pat.tf..pat.n]}));
                                return Ok(false);
                            }
                        }
                        let b = chosen.unwrap();
                        self.split_rec(key, &b)?;
                        b
                    }
                };
                point = Some((u, pat));
            }
        }
        let mut kids = children(&cell, key, &by).map_err(SErr::Run)?;
        if let Some((u, pat)) = &point {
            if by.0 != "g" {
                // most promising child first: the one that contains the current point
                let p = P::parse(&by.1).ok_or_else(|| SErr::Run("bad split point".into()))?;
                let pv = p.val();
                if by.0 == "cut" {
                    let a = key.cuts.iter().filter(|c| c.below(&p)).count();
                    let base: usize = key.counts[..a].iter().map(|&c| c as usize).sum();
                    let below = u[base..base + key.counts[a] as usize].iter().filter(|&&y| y < pv).count() as i64;
                    kids.sort_by_key(|k| (k.counts[a] as i64 - below).abs());
                } else {
                    let nb = pat.vvals(u).iter().filter(|&&v| v < pv).count() as i64;
                    kids.sort_by_key(|k| (k.wpos[&by.1] as i64 - nb).abs());
                }
            }
        }
        let saved = match &point {
            Some((u, _)) => self.parent.replace(u.clone()),
            None => self.parent.clone(),
        };
        let r = self.kids(&kids, &by, lo, hi);
        self.parent = saved;
        r
    }

    fn kids(&mut self, kids: &[Key], by: &By, lo: i64, hi: i64) -> Result<bool, SErr> {
        for k in kids {
            let labs = if by.0 == "g" && k.gst.get(&by.1).map(|s| s.as_str()) == Some("q") { qlabels(self.cls, &by.1) } else { vec![self.cls] };
            for lab in labs {
                if !self.under(lab, k, lo, hi)? {
                    return Ok(false);
                }
            }
        }
        Ok(true)
    }

    /// True if every initial pattern is excluded on the interval.
    fn interval(&mut self, lo: i64, hi: i64) -> Result<bool, SErr> {
        self.survivor = None;
        for key in initial_keys(self.cell.t, self.cell.mask) {
            match self.node(&key, lo, hi) {
                Ok(true) => {}
                Ok(false) => return Ok(false),
                Err(SErr::Num(e)) => {
                    self.survivor = Some(match self.l2 {
                        Some((a1, _)) => json!({"A1": a1, "A2": [lo, hi], "status": format!("error {}", e), "s": 0.0, "slop": 0.0}),
                        None => json!({"key": key_json(&key), "A1": [lo, hi], "status": format!("error {}", e)}),
                    });
                    return Ok(false);
                }
                Err(e) => return Err(e),
            }
        }
        Ok(true)
    }

    /// (excluded values, surviving value -> witness) by bisection of the interval: of A_1 at level 1,
    /// of A_2 at level 2.
    pub fn decide(&mut self, lo: i64, hi: i64) -> Result<(Vec<i64>, Vec<(i64, Value)>), SErr> {
        if self.interval(lo, hi)? {
            return Ok(((lo..=hi).collect(), vec![]));
        }
        if lo == hi {
            return Ok((vec![], vec![(lo, self.survivor.clone().unwrap_or(Value::Null))]));
        }
        let mid = (lo + hi).div_euclid(2);
        let (mut e1, mut s1) = self.decide(lo, mid)?;
        let (e2, s2) = self.decide(mid + 1, hi)?;
        e1.extend(e2);
        s1.extend(s2);
        Ok((e1, s1))
    }
}

#[cfg(test)]
mod diag_tests {
    use std::collections::BTreeMap;
    use super::*;
    use std::sync::{Arc, Mutex};

    struct Sink(Arc<Mutex<Vec<u8>>>);
    impl Write for Sink {
        fn write(&mut self, b: &[u8]) -> std::io::Result<usize> {
            self.0.lock().unwrap().extend_from_slice(b);
            Ok(b.len())
        }
        fn flush(&mut self) -> std::io::Result<()> {
            Ok(())
        }
    }

    /// (result, solves, judged, refused, certificate bytes, search) of A1 = 8 of the cell `A1:2:0:00`
    fn run(groups: &[&str], maxnodes: usize, diag_at: Option<(&std::path::Path, usize)>) -> (String, usize, usize, usize, Vec<u8>, Search) {
        run_with(groups, maxnodes, diag_at, false)
    }

    fn run_with(groups: &[&str], maxnodes: usize, diag_at: Option<(&std::path::Path, usize)>, force_refuse: bool) -> (String, usize, usize, usize, Vec<u8>, Search) {
        let buf = Arc::new(Mutex::new(vec![]));
        let cell = Cell::new(14, "A1", 2, 0, 2).unwrap();
        let groups: Vec<String> = groups.iter().map(|g| g.to_string()).collect();
        let mut s = Search::new(cell, (0, 0), &groups, maxnodes, Some(Box::new(Sink(buf.clone()))));
        s.diag = diag_at.map(|(p, every)| Diag::new(p.to_path_buf(), every));
        s.force_refuse = force_refuse;
        let r = match s.decide(8, 8) {
            Ok((e, _)) => (if e.is_empty() { "survives" } else { "excluded" }).to_string(),
            Err(SErr::Run(e)) | Err(SErr::Num(e)) => format!("error {}", e),
        };
        s.diag_finish(&r, 8);
        let bytes = buf.lock().unwrap().clone();
        (r, s.nsolve, s.njudge, s.nrefused, bytes, s)
    }

    fn sidecar(p: &std::path::Path) -> Value {
        serde_json::from_str(&std::fs::read_to_string(p).unwrap()).unwrap()
    }

    #[test]
    fn the_diagnostics_change_nothing_the_search_does_and_say_where_it_stopped() {
        let p = std::env::temp_dir().join(format!("certsearch_diag_search_{}.json", std::process::id()));
        let _ = std::fs::remove_file(&p);
        // a run to the end, and a run that the budget stops half way
        let g = ["c5", "c7"];
        let full = run(&g, 100_000, None);
        assert!(full.1 >= 6, "the cell was meant to need several solves: {}", full.1);
        let full_on = run(&g, 100_000, Some((&p, 1_000_000)));
        assert_eq!((&full.0, full.1, full.2, full.3, &full.4), (&full_on.0, full_on.1, full_on.2, full_on.3, &full_on.4));
        let v = sidecar(&p);
        assert_eq!((v["done"].clone(), v["result"].clone(), v["events"].as_array().unwrap().len()), (json!(true), json!(full.0), 0));

        let stop = full.1 / 2;
        let off = run(&g, stop, None);
        let on = run(&g, stop, Some((&p, 200)));
        assert!(off.0.starts_with("error"), "a budget of {} solves was meant to stop this search: {}", stop, off.0);
        assert_eq!((&off.0, off.1, off.2, off.3, &off.4), (&on.0, on.1, on.2, on.3, &on.4));
        let v = sidecar(&p);
        assert_eq!((v["done"].clone(), v["result"].clone()), (json!(true), json!(on.0)));
        let ev = &v["events"][0];
        assert_eq!(ev["kind"], json!("node budget exhausted"));
        assert!(ev["depth"].as_u64().unwrap() >= 1 && ev["record"]["range"] == json!([8, 8]));
        assert!(!v["samples"].as_array().unwrap().is_empty(), "a heartbeat every 200 solves: {}", v["samples"]);
        // the record names the pattern that was being solved
        let key = diag::key_of_record(&ev["record"]).unwrap();
        assert_eq!(json!(key_json(&key)), ev["key"]);
        let _ = std::fs::remove_file(&p);
    }

    #[test]
    fn an_empty_cell_without_a_certificate_is_described_and_can_be_replayed() {
        // The cell `A1:2:0:00:8` with the set c5,c7,c14,c18 used to stop the retry because the exact checker did not
        // know that the roots of c7 and c14 mirror each other (y -> 4 - y).  It no longer does (see
        // `the_cell_that_stopped_the_retry_no_longer_stops_it` and `the_historical_zero_bound_certificate_is_accepted`).
        // So the stop is forced here by a judge that refuses every certificate of an empty cell.  The forced stop is at
        // an EARLIER node than the historical one (solve 183, without c14, against solve 886), so this test only covers
        // the shape of the event and the replay; the historical failure is covered by the test named above.
        let p = std::env::temp_dir().join(format!("certsearch_diag_empty_{}.json", std::process::id()));
        let _ = std::fs::remove_file(&p);
        let g = ["c5", "c7", "c14", "c18"];
        let off = run_with(&g, 100_000, None, true);
        let on = run_with(&g, 100_000, Some((&p, 500)), true);
        assert!(off.0.starts_with("error empty cell without a certificate"), "{}", off.0);
        assert_eq!((&off.0, off.1, off.2, off.3, &off.4), (&on.0, on.1, on.2, on.3, &on.4));
        let v = sidecar(&p);
        let ev = &v["events"][0];
        assert_eq!(ev["kind"], json!("empty cell without a certificate"));
        assert_eq!(ev["solve"], json!(on.1));
        // every refused candidate is listed with its own reason, and the counts agree with the judge's
        let n = ev["verdicts"].as_array().unwrap().len();
        assert_eq!(ev["candidates"], json!(n));
        assert!(ev["farkas"].as_bool().unwrap() || n == 0);
        assert!(ev["verdicts"].as_array().unwrap().iter().all(|x| x["refused"].as_str().map_or(false, |s| !s.is_empty())));
        assert!(ev["margin"].is_number() || ev["margin"].is_null());
        // the event key is the one of the error text, and the record gives the same pattern back
        assert!(off.0.contains(&ev["key"].to_string()), "{} / {}", off.0, ev["key"]);
        let key = diag::key_of_record(&ev["record"]).unwrap();
        assert_eq!(json!(key_json(&key)), ev["key"]);
        assert_eq!(ev["record"]["range"], json!([8, 8]));
        // the candidates the event lists were all refused by the judge, so they are among the refusals counted
        assert!(n <= on.3, "{} verdicts, {} refusals", n, on.3);
        // the record replays: the cell it names is empty again when solved from the start, as `certsearch node` does
        let r = &ev["record"];
        let cell = Cell::new(r["t"].as_u64().unwrap() as usize, r["case"].as_str().unwrap(), r["L"].as_i64().unwrap(), r["mask"].as_u64().unwrap() as u32, 2).unwrap();
        let cls = (r["cls"][0].as_u64().unwrap() as u8, r["cls"][1].as_u64().unwrap() as u8);
        let rl = rules(&cell.case, cell.mask, &key.gst, cls).expect("the class of the record is possible");
        let (lo, hi) = (r["range"][0].as_i64().unwrap(), r["range"][1].as_i64().unwrap());
        let pat = Pat::new(&cell, &key).ok().expect("the pattern of the record is complete");
        let fm = FModel::root(&pat, &rl, lo, hi, None);
        let o = fm.solve(1.0, 0.15, 1e-10, false);
        assert!(o.st == St::Empty, "the replayed cell is {:?}, not empty", o.st);
        assert_eq!(o.farkas.is_some(), ev["farkas"].as_bool().unwrap());
        // the real exact judge accepts a certificate of this cell (it refused all of them before it knew the mirror images)
        let cands = farkas_candidates(pat.n, pat.tf, &fm.chains, o.farkas.as_ref().unwrap(), lo, hi);
        assert_eq!(cands.len(), n, "the replay offers the candidates the event lists");
        let verdicts: Vec<Result<(), String>> = cands.iter().map(|c| judge_root(&cell, cls, &key, c).map(|_| ())).collect();
        assert!(verdicts.iter().any(|v| v.is_ok()), "the exact judge refused every candidate: {:?}", verdicts);
        let _ = std::fs::remove_file(&p);
    }

    /// The certificate of the empty sub-cell where the retry of `A1:2:0:00:8` with the set c5,c7,c14,c18 used to stop
    /// (solve 886 on the code before the mirror images), written out by hand, not by the solver: den 1, lden 15,
    /// every slack of the 15 that matter with weight 1, nu = (1, -1).  Its numerator is c14.0 + c7.2 - 4, whose exact value
    /// is 0 (c14.0 = 4 - c7.2), so the bound is exactly 0 and the judge accepts it only with the mirror images.
    /// Reconstructed independently by ASTRA (review of PR #625) from `Layout::slacks`; the slack numbers are theirs.
    #[test]
    fn the_historical_zero_bound_certificate_is_accepted() {
        let rec: Value = serde_json::from_str(
            r#"{"gst":{"c14":"n","c5":"q","c7":"w"},"cuts":["c7.0","c5.0","c14.0","c7.1","s2","c14.1","c5.1","c7.2","c14.2"],
                "counts":[0,2,2,0,3,2,0,1,2,0],"wpos":{}}"#,
        )
        .unwrap();
        let key = diag::key_of_record(&rec).unwrap();
        let cell = Cell::new(14, "A1", 2, 0, 2).unwrap();
        let pat = Pat::new(&cell, &key).ok().expect("the pattern is complete");
        assert_eq!(pat.n, 25, "the certificate below is written for 25 coordinates");
        let kap: BTreeMap<String, i64> = [7, 19, 25, 27, 29, 31, 35, 37, 39, 41, 43, 45, 49, 51, 53].iter().map(|i| (i.to_string(), 1)).collect();
        let good = Cert { range: [8, 8], den: 1, lden: 15, lam: Default::default(), kap: Some(kap), nu: [1, -1], x: vec![0; 25], l2: None };
        let r = judge_root(&cell, (0, 0), &key, &good);
        assert!(r.is_ok(), "the exact judge refused the historical certificate: {:?}", r);
        // with no multipliers the same pattern proves nothing
        let none = Cert { kap: Some(Default::default()), nu: [0, 0], ..good.clone() };
        assert!(judge_root(&cell, (0, 0), &key, &none).is_err());
    }

    /// The cell that stopped the retry (A1 L=2 mask 0 class 00, A1 = 8, set c5,c7,c14,c18) no longer does: the empty
    /// sub-cell it stopped at has the exact bound 0 because c7(4 - y) = -c14(y), and the exact judge accepts its
    /// certificate now.  The whole cell still survives this set (a feasible pattern with c5,c7 only); the retry
    /// driver goes on to the next set, where before it stopped at the error.
    #[test]
    fn the_cell_that_stopped_the_retry_no_longer_stops_it() {
        let r = run(&["c5", "c7", "c14", "c18"], 100_000, None);
        assert_eq!(r.0, "survives", "{} (judged {}, refused {})", r.0, r.2, r.3);
        assert!(r.5.survivor.is_some());
    }

    #[test]
    fn the_judge_verdict_of_accept_why_matches_accept() {
        let cell = Cell::new(14, "A1", 2, 0, 2).unwrap();
        let mut s = Search::new(cell, (0, 0), &[], 10, None);
        s.judge = Judge::Float;
        let key = initial_keys(14, 0).remove(0);
        let c = Cert { range: [8, 8], den: 1, lden: 1, lam: Default::default(), kap: None, nu: [0, 0], x: vec![], l2: None };
        assert!(s.accept(&key, &c) && s.accept_why(&key, &c).is_ok());
        assert_eq!((s.njudge, s.nrefused), (0, 0)); // the float judge counts nothing
    }
}
