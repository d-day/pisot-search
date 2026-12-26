//! Depth-first proof search in root mode (port of `Search` and `Search2` of gen/rootgen.py).
//!
//! Level 1: one (cell, mask, parity class); node(key, alo, ahi) decides whether the pattern is excluded
//! for every A_1 of the interval.  Level 2: one A_1 in addition; node(key, blo, bhi) decides the pattern
//! for every A_2 of the interval, and may cut the interval of a root of Q at a rational point.
//! Only the records written mean anything, and only after the checker has verified the claim built on them.
use crate::cert::*;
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
        if self.judge == Judge::Float {
            return true;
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
        r.is_ok()
    }

    /// True if the pattern is excluded on the whole interval (certificates emitted).
    pub fn node(&mut self, key: &Key, lo: i64, hi: i64) -> Result<bool, SErr> {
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
                    return Err(SErr::Run("node budget exhausted".into()));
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
                    if let Some(fk) = &o.farkas {
                        // the rounded multipliers first; the exact ones only when the judge refused every rounded one
                        let mut cands = farkas_candidates(pat.n, pat.tf, &fm.chains, fk, a_lo, a_hi);
                        let mut accepted: Option<Cert> = None;
                        for c in cands.drain(..) {
                            if self.accept(key, &c) {
                                accepted = Some(c);
                                break;
                            }
                        }
                        if accepted.is_none() {
                            match exact_candidates(pat.n, pat.tf, &fm.chains, &fm.b, a_lo, a_hi) {
                                Exact::Found(c) => {
                                    prof::add(&prof::EXACT_FOUND, 1);
                                    cands.push(c)
                                }
                                Exact::Infeasible => prof::add(&prof::EXACT_INFEASIBLE, 1),
                                Exact::GaveUp => prof::add(&prof::EXACT_GAVEUP, 1),
                            }
                        }
                        if accepted.is_none() {
                            if let Some(c) = cands.pop() {
                                if self.accept(key, &c) {
                                    accepted = Some(c);
                                }
                            }
                        }
                        if let Some(c) = accepted {
                            let rec = leaf_json(&cell, self.cls, key, &c);
                            self.emit(&rec, true)?;
                            if l2.is_some() {
                                self.store().dead.insert(key.clone());
                            } else {
                                self.store().leaves.entry(key.clone()).or_default().push((lo, hi));
                            }
                            return Ok(true);
                        }
                    }
                    if l2.is_none() && lo < hi {
                        // degenerate over the interval: decide the integers one by one
                        let mid = (lo + hi).div_euclid(2);
                        return Ok(self.node(key, lo, mid)? && self.node(key, mid + 1, hi)?);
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
