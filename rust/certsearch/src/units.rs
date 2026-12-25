//! The real-unit tests, run against this search (ports of gen/unit_test.py, unit_test2.py,
//! unit_test_aux.py and leaf_unit_test.py).  A real Pisot unit must never be excluded.
//!
//! The units of data/units1.json have traces k from -3 to 2.  The model takes k as a parameter; the
//! exact judge (the checker of part 1) knows k = 2 only.  So these tests run the search with the float
//! verdict as the judge: every node the float solver calls "excluded" or "empty" counts as an exclusion
//! at once, with no exact check to refuse it.  That is the stricter test: if the search with the exact
//! judge excludes a unit, every leaf of its tree was first called "excluded" by the float solver, and
//! the same deterministic search with the float judge excludes the unit too.  (The review found that this
//! argument does not hold when the two runs build different trees; `unit_test_exact` below therefore also
//! searches the units of trace 2 with the exact judge.)
use crate::leaf::*;
use crate::pat::*;
use crate::pts::*;
use crate::search::*;
use rayon::prelude::*;
use rug::{Integer, Rational};
use serde_json::Value;
use std::collections::BTreeMap;
use std::sync::atomic::{AtomicUsize, Ordering::Relaxed};
use std::sync::Mutex;

pub struct Unit {
    pub case: String,
    pub l: i64,
    pub t: usize,
    pub k: i64,
    pub q: Vec<i64>,
    pub wt: Vec<i64>,
    pub n: i64,
    pub p: String,
}

pub fn load(path: &str, slice: Option<(usize, usize)>) -> Vec<Unit> {
    let txt = std::fs::read_to_string(path).unwrap_or_else(|e| panic!("{}: {}", path, e));
    let v: Value = serde_json::from_str(&txt).expect("units file is not JSON");
    let ints = |x: &Value| -> Vec<i64> { x.as_array().unwrap().iter().map(|c| c.as_i64().unwrap()).collect() };
    let all: Vec<Unit> = v
        .as_array()
        .unwrap()
        .iter()
        .map(|u| Unit {
            case: u["case"].as_str().unwrap().to_string(),
            l: u["L"].as_i64().unwrap(),
            t: u["t"].as_u64().unwrap() as usize,
            k: u["k"].as_i64().unwrap(),
            q: ints(&u["Q"]),
            wt: ints(&u["Wt"]),
            n: u["n"].as_i64().unwrap(),
            p: u["P"].to_string(),
        })
        .collect();
    match slice {
        Some((i, n)) => all.into_iter().skip(i).step_by(n).collect(),
        None => all,
    }
}

fn pool() -> rayon::ThreadPool {
    let n = std::env::var("CERTSEARCH_THREADS").ok().and_then(|s| s.parse().ok()).unwrap_or(4);
    rayon::ThreadPoolBuilder::new().num_threads(n).stack_size(512 << 20).build().unwrap()
}

/// what Q alone fixes for the root-mode tests
struct Own {
    mask: u32,
    jj: Vec<i64>,
    u0: Vec<Integer>,
    cls0: (u8, u8),
    a1: i64,
}
fn par(x: &Integer) -> u8 {
    if x.is_odd() {
        1
    } else {
        0
    }
}
fn own(u: &Unit) -> Own {
    let qb = ints(&u.q);
    let jj: Vec<i64> = (1..=3).filter(|&j| pev_big(&qb, j) == 0).collect();
    let mask = jj.iter().map(|&j| 1u32 << (j - 1)).sum();
    let mut u0 = qb;
    for &j in &jj {
        u0 = pdivexact(&u0, &[1, -j]).expect("division by a site");
    }
    let cls0 = (par(&pev_big(&u0, 0)), par(&pev_big(&u0, 1)));
    Own { mask, jj, u0, cls0, a1: 2 * u.t as i64 * u.l + u.q[1] }
}

/// all real roots of an integer polynomial with real, simple roots
fn roots_any(c: &[i64]) -> Result<Vec<f64>, String> {
    let b = c.iter().map(|x| x.abs()).max().unwrap_or(0) / c[0].abs().max(1) + 2;
    real_roots(&ints(c), -b, b)
}
fn roots_big(c: &[Integer]) -> Result<Vec<f64>, String> {
    if c.len() <= 1 {
        return Ok(vec![]);
    }
    real_roots(c, 0, 4)
}

fn count_in(xs: &[f64], a: f64, b: f64) -> u32 {
    xs.iter().filter(|&&x| x > a && x < b).count() as u32
}

/// the constraint values of a model at a point, from its factors: (name, value) and whether the signs hold
fn eval_constraint(lf: f64, atoms: &[Atom], x: &[f64]) -> (f64, bool) {
    let mut val = lf;
    let mut ok = true;
    for a in atoms {
        let d = x[a.i] - a.j.map_or(a.c, |j| x[j]);
        if d * a.sg as f64 <= 0.0 {
            ok = false;
        } else {
            val += d.abs().ln();
        }
    }
    (val, ok)
}

fn search_unit(u: &Unit, o: &Own, groups: &[String], maxnodes: usize, a2: Option<i64>, judge: Judge) -> Result<bool, String> {
    let cell = Cell::new(u.t, &u.case, u.l, o.mask, u.k)?;
    let mut s = Search::new(cell, o.cls0, groups, maxnodes, None);
    s.judge = judge;
    let (lo, hi) = match a2 {
        Some(b) => {
            s = s.level2(o.a1, None);
            (b, b)
        }
        None => (o.a1, o.a1),
    };
    match s.decide(lo, hi) {
        Ok((exc, _)) => Ok(!exc.is_empty()),
        Err(SErr::Run(e)) | Err(SErr::Num(e)) => Err(e),
    }
}

/// unit_test.py: rules, the unit's own configuration, and the level-1 search at the unit's own A_1
pub fn unit_test(path: &str, groups: &[String], slice: Option<(usize, usize)>) -> bool {
    let units = load(path, slice);
    let (bad_rules, bad_point, searched, bad_search, errs) = (AtomicUsize::new(0), AtomicUsize::new(0), AtomicUsize::new(0), AtomicUsize::new(0), AtomicUsize::new(0));
    let minf: Mutex<BTreeMap<String, f64>> = Mutex::new(BTreeMap::new());
    let states: Mutex<BTreeMap<(String, char), usize>> = Mutex::new(BTreeMap::new());
    pool().install(|| {
        units.par_iter().for_each(|u| {
            let o = own(u);
            let (t, l) = (u.t, u.l);
            let absu = |j: i64| pev_big(&o.u0, j).abs();
            if (0..5).any(|j| par(&absu(j)) != if j % 2 == 0 { o.cls0.0 } else { o.cls0.1 }) {
                bad_rules.fetch_add(1, Relaxed);
                println!("PARITY of U not constant on the even or the odd sites {}", u.p);
            }
            let rl = match rules(&u.case, o.mask, &Gst::new(), o.cls0) {
                Some(r) => r,
                None => {
                    bad_rules.fetch_add(1, Relaxed);
                    println!("RULES: impossible class occurs {} {} {} {:?}", u.p, u.case, o.mask, o.cls0);
                    return;
                }
            };
            for g in groups {
                let q = ints(&tab().g[gidx(g).unwrap()].c);
                let st = if resultant(&ints(&u.q), &q) == 0 {
                    'q'
                } else if resultant(&ints(&u.wt), &q) == 0 {
                    'w'
                } else {
                    'n'
                };
                *states.lock().unwrap().entry((g.clone(), st)).or_insert(0) += 1;
            }
            let wtb = ints(&u.wt);
            let mut okr = u.n >= 1;
            for j in 0..5 {
                if absu(j as i64) < rl.xmin[j] {
                    okr = false;
                }
                if let Some(w) = rl.wmin[j] {
                    if pev_big(&wtb, j as i64).abs() < w {
                        okr = false;
                    }
                }
            }
            if !okr {
                bad_rules.fetch_add(1, Relaxed);
                println!("RULES violated {} {} L={} mask={} {:?}", u.p, u.case, l, o.mask, o.cls0);
            }
            // the unit's own configuration in its complete pattern
            if o.jj.iter().any(|&j| pev_big(&o.u0, j) == 0) {
                return;
            }
            let (yf, v) = match (roots_big(&o.u0), roots_any(&u.wt)) {
                (Ok(y), Ok(v)) => (y, v),
                (a, b) => {
                    bad_point.fetch_add(1, Relaxed);
                    println!("ROOTS of a real unit not found {} {:?} {:?}", u.p, a.err(), b.err());
                    return;
                }
            };
            let cell = Cell::new(t, &u.case, l, o.mask, u.k).unwrap();
            let counts: Vec<u32> = (0..4).map(|a| count_in(&yf, a as f64, a as f64 + 1.0)).collect();
            let mut key = Key { gst: Gst::new(), cuts: vec![P::S(1), P::S(2), P::S(3)], counts, wpos: BTreeMap::new() };
            let built = Pat::new(&cell, &key).and_then(|pat0| {
                for j in 0..5u8 {
                    if rl.wmin[j as usize].is_some() && j != 0 && pat0.rootpos(&P::S(j)).is_none() {
                        key.wpos.insert(format!("s{}", j), v.iter().filter(|&&x| x < j as f64).count() as u32);
                    }
                }
                Pat::new(&cell, &key)
            });
            let pat = match built {
                Ok(p) => p,
                Err(e) => {
                    bad_point.fetch_add(1, Relaxed);
                    let why = match e {
                        PatErr::Bad(s) => s,
                        PatErr::Incomplete(p) => format!("incomplete at {}", p.name()),
                    };
                    println!("PATTERN of a real unit rejected: {} {} {} {}", why, u.p, u.case, o.mask);
                    return;
                }
            };
            let mut x = yf.clone();
            x.extend(&v);
            if x.len() != pat.n || pat.impossible {
                bad_point.fetch_add(1, Relaxed);
                println!("PATTERN of a real unit: wrong number of free roots, or marked impossible {}", u.p);
                return;
            }
            let mut names: Vec<String> = vec!["n".into()];
            names.extend((0..5).map(|j| format!("X{}", j)));
            names.extend((0..5).filter(|&j| rl.wmin[j].is_some()).map(|j| format!("W{}", j)));
            for nm in &names {
                match pat.constraint(nm, &rl) {
                    Err(e) => {
                        bad_point.fetch_add(1, Relaxed);
                        println!("CONSTRAINT not available at a real unit {} {} {}", nm, e, u.p);
                    }
                    Ok((lf, atoms)) => {
                        let (val, ok) = eval_constraint(lf, &atoms, &x);
                        if !ok {
                            bad_point.fetch_add(1, Relaxed);
                            println!("SIGN wrong at a real unit {} {}", nm, u.p);
                        } else {
                            let mut mf = minf.lock().unwrap();
                            let e = mf.entry(nm.clone()).or_insert(9e9);
                            *e = e.min(val);
                            if val < -1e-6 {
                                bad_point.fetch_add(1, Relaxed);
                                println!("CONSTRAINT violated at a real unit {} {} {} {} L={} mask={}", nm, val, u.p, u.case, l, o.mask);
                            }
                        }
                    }
                }
            }
            let c1 = pat.b1.to_f64() - o.a1 as f64 / l as f64;
            if (pat.cv.to_f64() - v.iter().sum::<f64>()).abs() > 1e-6 || (c1 - yf.iter().sum::<f64>()).abs() > 1e-6 {
                bad_point.fetch_add(1, Relaxed);
                println!("EQUALITY wrong at a real unit {}", u.p);
            }
            if pat.empty(o.a1) {
                bad_point.fetch_add(1, Relaxed);
                println!("EMPTY claimed for a real unit {}", u.p);
            }
            if t - o.jj.len() < 1 {
                return;
            }
            searched.fetch_add(1, Relaxed);
            match search_unit(u, &o, groups, 200_000, None, Judge::Float) {
                Err(e) => {
                    errs.fetch_add(1, Relaxed);
                    println!("search error {} {}", e, u.p);
                }
                Ok(true) => {
                    bad_search.fetch_add(1, Relaxed);
                    println!("EXCLUDED A REAL UNIT {} {} L={} mask={} {:?} A1={}", u.p, u.case, l, o.mask, o.cls0, o.a1);
                }
                Ok(false) => {}
            }
        })
    });
    let (br, bp, bs) = (bad_rules.load(Relaxed), bad_point.load(Relaxed), bad_search.load(Relaxed));
    println!(
        "units {}: rule violations {}, own-configuration failures {}; searched {}, search errors {} (counted as not excluded), real units excluded {}",
        units.len(),
        br,
        bp,
        searched.load(Relaxed),
        errs.load(Relaxed),
        bs
    );
    println!("group states among the units: {:?}", states.lock().unwrap());
    println!("smallest constraint value at a real unit (>= 0 required): {:?}", minf.lock().unwrap());
    br + bp + bs == 0
}

/// unit_test2.py: the identities of level 2 in exact integers, and the level-2 search at the unit's own A_2
pub fn unit_test2(path: &str, groups: &[String], slice: Option<(usize, usize)>) -> bool {
    let units = load(path, slice);
    let (n, bad_id, searched, bad_search, errs) = (AtomicUsize::new(0), AtomicUsize::new(0), AtomicUsize::new(0), AtomicUsize::new(0), AtomicUsize::new(0));
    pool().install(|| {
        units.par_iter().for_each(|u| {
            let (t, l) = (u.t, u.l);
            if t < 2 {
                return;
            }
            n.fetch_add(1, Relaxed);
            // H_0 = z^t Q(2 + z + 1/z) = sum_k q_k z^k (z + 1)^(2(t - k)), descending
            let mut h = vec![0i128; 2 * t + 1];
            for (kq, &q) in u.q.iter().enumerate() {
                let mut term = vec![1i128];
                for _ in 0..2 * (t - kq) {
                    let mut nx = vec![0i128; term.len() + 1];
                    for (i, &c) in term.iter().enumerate() {
                        nx[i] += c;
                        nx[i + 1] += c;
                    }
                    term = nx;
                }
                for (i, &c) in term.iter().enumerate() {
                    h[kq + i] += q as i128 * c;
                }
            }
            let pal = h.iter().eq(h.iter().rev());
            let (a1, a2) = (h[1] as i64, h[2] as i64);
            let c2 = c2_of(t, l, a1, a2);
            let exact = Rational::from((u.q[1] * u.q[1], l * l)) - Rational::from((2 * u.q[2], l));
            let (bmin, bmax) = a2_range(t, l, a1);
            if !pal || h[0] != l as i128 || c2 != exact || !(bmin <= a2 && a2 <= bmax) {
                bad_id.fetch_add(1, Relaxed);
                println!("IDENTITY fails at a real unit {} A1={} A2={} c2={} exact={} range {}..{}", u.p, a1, a2, c2, exact, bmin, bmax);
                return;
            }
            let o = own(u);
            if a1 != o.a1 {
                bad_id.fetch_add(1, Relaxed);
                println!("IDENTITY A_1 = 2tL + q_1 fails at a real unit {}", u.p);
                return;
            }
            if t - o.jj.len() < 1 {
                return;
            }
            searched.fetch_add(1, Relaxed);
            match search_unit(u, &o, groups, 20_000, Some(a2), Judge::Float) {
                Err(e) => {
                    errs.fetch_add(1, Relaxed);
                    println!("search error {} {}", e, u.p);
                }
                Ok(true) => {
                    bad_search.fetch_add(1, Relaxed);
                    println!("EXCLUDED A REAL UNIT AT LEVEL 2 {} {} L={} mask={} {:?} A1={} A2={}", u.p, u.case, l, o.mask, o.cls0, a1, a2);
                }
                Ok(false) => {}
            }
        })
    });
    println!(
        "units {}: identity failures {}; searched {}, errors {} (counted as not excluded), real units excluded {}",
        n.load(Relaxed),
        bad_id.load(Relaxed),
        searched.load(Relaxed),
        errs.load(Relaxed),
        bad_search.load(Relaxed)
    );
    bad_id.load(Relaxed) + bad_search.load(Relaxed) == 0
}

/// H_0 = z^t Q(2 + z + 1/z) = sum_k q_k z^k (z + 1)^(2(t - k)), descending (as in unit_test2).
fn h_poly(u: &Unit) -> Vec<i128> {
    let t = u.t;
    let mut h = vec![0i128; 2 * t + 1];
    for (kq, &q) in u.q.iter().enumerate() {
        let mut term = vec![1i128];
        for _ in 0..2 * (t - kq) {
            let mut nx = vec![0i128; term.len() + 1];
            for (i, &c) in term.iter().enumerate() {
                nx[i] += c;
                nx[i + 1] += c;
            }
            term = nx;
        }
        for (i, &c) in term.iter().enumerate() {
            h[kq + i] += q as i128 * c;
        }
    }
    h
}

/// The exact judge in the gate.  The tests above run with the float verdict because the exact judge (the checker
/// of part 1) knows the trace k = 2 only.  This one takes the units of that trace and searches each with
/// Judge::Exact, at level 1 (its own A_1) and at level 2 (its own A_2): an exclusion now needs a certificate the
/// exact checker accepted, as in production, and a real unit must still not be excluded.  A node where every
/// certificate is refused or the search errors out counts as not excluded, so such units are reported apart.
/// How many units it covers is printed: units1.json has few of trace 2, so this is a narrow test.
pub fn unit_test_exact(path: &str, groups: &[String], slice: Option<(usize, usize)>) -> bool {
    let all = load(path, slice);
    let in_file = all.len();
    let units: Vec<Unit> = all.into_iter().filter(|u| u.k == certcheck::rootmode::TRACE_K).collect();
    let n1 = (AtomicUsize::new(0), AtomicUsize::new(0), AtomicUsize::new(0)); // searched, errors, excluded
    let n2 = (AtomicUsize::new(0), AtomicUsize::new(0), AtomicUsize::new(0));
    pool().install(|| {
        units.par_iter().for_each(|u| {
            let o = own(u);
            if u.t < 1 || u.t < o.jj.len() + 1 {
                return;
            }
            n1.0.fetch_add(1, Relaxed);
            match search_unit(u, &o, groups, 200_000, None, Judge::Exact) {
                Err(e) => {
                    n1.1.fetch_add(1, Relaxed);
                    println!("search error {} {}", e, u.p);
                }
                Ok(true) => {
                    n1.2.fetch_add(1, Relaxed);
                    println!("EXCLUDED A REAL UNIT (exact judge) {} {} L={} mask={} {:?} A1={}", u.p, u.case, u.l, o.mask, o.cls0, o.a1);
                }
                Ok(false) => {}
            }
            // level 2 at the unit's own A_2, when the identities of unit_test2 hold (that test reports them)
            if u.t < 2 {
                return;
            }
            let h = h_poly(u);
            let (a1, a2) = (h[1] as i64, h[2] as i64);
            let (bmin, bmax) = a2_range(u.t, u.l, a1);
            if !h.iter().eq(h.iter().rev()) || h[0] != u.l as i128 || a1 != o.a1 || !(bmin <= a2 && a2 <= bmax) {
                return;
            }
            n2.0.fetch_add(1, Relaxed);
            match search_unit(u, &o, groups, 20_000, Some(a2), Judge::Exact) {
                Err(e) => {
                    n2.1.fetch_add(1, Relaxed);
                    println!("search error {} {}", e, u.p);
                }
                Ok(true) => {
                    n2.2.fetch_add(1, Relaxed);
                    println!("EXCLUDED A REAL UNIT AT LEVEL 2 (exact judge) {} {} L={} mask={} {:?} A1={} A2={}", u.p, u.case, u.l, o.mask, o.cls0, a1, a2);
                }
                Ok(false) => {}
            }
        })
    });
    println!(
        "exact-judge units {}: level 1 searched {}, search errors {} (counted as not excluded), real units excluded {}; level 2 searched {}, errors {}, real units excluded {}; trace {} only, {} units in the file",
        units.len(),
        n1.0.load(Relaxed),
        n1.1.load(Relaxed),
        n1.2.load(Relaxed),
        n2.0.load(Relaxed),
        n2.1.load(Relaxed),
        n2.2.load(Relaxed),
        certcheck::rootmode::TRACE_K,
        in_file
    );
    n1.2.load(Relaxed) + n2.2.load(Relaxed) == 0
}

/// unit_test_aux.py: per auxiliary polynomial, the unit's own configuration in the pattern that declares
/// it, with every constraint value compared with the same quantity in exact integers; the residue states;
/// then the search with each set of polynomials.
pub fn unit_test_aux(path: &str, polys: &[String], sets: &[Vec<String>], maxnodes: usize, slice: Option<(usize, usize)>) -> bool {
    let units = load(path, slice);
    let names = ["rules", "pattern", "sign", "value", "equality", "empty", "label", "m3"];
    let bad: Vec<AtomicUsize> = names.iter().map(|_| AtomicUsize::new(0)).collect();
    let hit = |what: &str| {
        bad[names.iter().position(|n| *n == what).unwrap()].fetch_add(1, Relaxed);
    };
    let (nconf, nm3) = (AtomicUsize::new(0), AtomicUsize::new(0));
    let worst = Mutex::new(0.0f64);
    let states: Mutex<BTreeMap<(String, char), usize>> = Mutex::new(BTreeMap::new());
    const TOL: f64 = 1e-7; // f64 here; the Python test compares in 60-digit arithmetic with 1e-18
    pool().install(|| {
        units.par_iter().for_each(|u| {
            let o = own(u);
            let (t, l) = (u.t, u.l);
            let cell = Cell::new(t, &u.case, l, o.mask, u.k).unwrap();
            let wtb = ints(&u.wt);
            let v = match roots_any(&u.wt) {
                Ok(v) => v,
                Err(e) => {
                    hit("pattern");
                    println!("ROOTS of W~ of a real unit not found {} {}", e, u.p);
                    return;
                }
            };
            // residue states: exact integers.  The unit's own state must be a child of the split, and the
            // lower bounds that the rules attach to it must hold.
            let y0 = roots_big(&o.u0).unwrap_or_default();
            let cnt0: Vec<u32> = (0..4).map(|a| count_in(&y0, a as f64, a as f64 + 1.0)).collect();
            for (arg, a, b, md) in M3 {
                let (ua, ub) = (pev_big(&o.u0, a as i64), pev_big(&o.u0, b as i64));
                let res = |x: &Integer| -> u32 { Integer::from(x.abs_ref()).mod_u(md) };
                let st3 = format!("{}{}", res(&ua), res(&ub));
                nm3.fetch_add(1, Relaxed);
                if Integer::from(&ua - &ub).mod_u(md) != 0 {
                    hit("m3");
                    println!("M3: U(a) != U(b) modulo {} {} {}", md, u.p, arg);
                }
                let mut g3 = Gst::new();
                g3.insert(arg.to_string(), st3.clone());
                match rules(&u.case, o.mask, &g3, o.cls0) {
                    Some(r) if ua.clone().abs() >= r.xmin[a] && ub.clone().abs() >= r.xmin[b] => {}
                    _ => {
                        hit("m3");
                        println!("M3: bound violated at a real unit {} {} mask={} {} {}", u.p, u.case, o.mask, arg, st3);
                    }
                }
                let key0 = Key { gst: Gst::new(), cuts: vec![P::S(1), P::S(2), P::S(3)], counts: cnt0.clone(), wpos: BTreeMap::new() };
                let kids = children(&cell, &key0, &("g".to_string(), arg.to_string())).unwrap_or_default();
                if cnt0.iter().sum::<u32>() as usize != t - o.jj.len() || !kids.iter().any(|k| k.gst[arg] == st3) {
                    hit("m3");
                    println!("M3: the state of a real unit is not a child of the split {} {} mask={} {} {}", u.p, u.case, o.mask, arg, st3);
                }
            }
            for g in polys {
                let gi = gidx(g).expect("unknown polynomial");
                let qc = &tab().g[gi].c;
                let q = ints(qc);
                if qc.len() - 1 > t + 2 {
                    continue;
                }
                let st = if resultant(&o.u0, &q) == 0 {
                    'q'
                } else if resultant(&wtb, &q) == 0 {
                    'w'
                } else {
                    'n'
                };
                *states.lock().unwrap().entry((g.clone(), st)).or_insert(0) += 1;
                let uu = if st == 'q' { pdivexact(&o.u0, qc).expect("exact division") } else { o.u0.clone() };
                let cls = (par(&pev_big(&uu, 0)), par(&pev_big(&uu, 1)));
                if st == 'q' && !qlabels(o.cls0, g).contains(&cls) {
                    hit("label");
                    println!("LABEL: class of U/q not among the labels {} {} {:?} {:?}", u.p, g, o.cls0, cls);
                }
                let mut gst = Gst::new();
                gst.insert(g.clone(), st.to_string());
                let rl = match rules(&u.case, o.mask, &gst, cls) {
                    Some(r) => r,
                    None => {
                        hit("rules");
                        println!("RULES: impossible class occurs {} {} mask={} {} {} {:?}", u.p, u.case, o.mask, g, st, cls);
                        continue;
                    }
                };
                let wf = if st == 'w' { pdivexact(&wtb, qc).expect("exact division") } else { wtb.clone() };
                let yf = roots_big(&uu);
                let bw = u.wt.iter().map(|x| x.abs()).max().unwrap() + 2;
                let vf = if wf.len() > 1 { real_roots(&wf, -bw, bw) } else { Ok(vec![]) };
                let (yf, vf) = match (yf, vf) {
                    (Ok(a), Ok(b)) => (a, b),
                    _ => {
                        hit("pattern");
                        println!("ROOTS of a real unit not found {} {} {}", u.p, g, st);
                        continue;
                    }
                };
                let mut cuts = vec![P::S(1), P::S(2), P::S(3)];
                cuts.extend(gpts(gi));
                cuts.sort_by(|a, b| a.val().partial_cmp(&b.val()).unwrap());
                let mut edges = vec![0.0];
                edges.extend(cuts.iter().map(|p| p.val()));
                edges.push(4.0);
                let counts: Vec<u32> = edges.windows(2).map(|w| count_in(&yf, w[0], w[1])).collect();
                let mut key = Key { gst: gst.clone(), cuts, counts, wpos: BTreeMap::new() };
                let built = Pat::new(&cell, &key).and_then(|pat0| {
                    for j in 1..5u8 {
                        if rl.wmin[j as usize].is_some() && pat0.rootpos(&P::S(j)).is_none() {
                            key.wpos.insert(format!("s{}", j), v.iter().filter(|&&x| x < j as f64).count() as u32);
                        }
                    }
                    if st == 'n' {
                        for p in gpts(gi) {
                            key.wpos.insert(p.name(), v.iter().filter(|&&x| x < p.val()).count() as u32);
                        }
                    }
                    Pat::new(&cell, &key)
                });
                let pat = match built {
                    Ok(p) if !p.impossible => p,
                    Ok(_) => {
                        hit("pattern");
                        println!("PATTERN of a real unit marked impossible {} {} mask={} {} {}", u.p, u.case, o.mask, g, st);
                        continue;
                    }
                    Err(e) => {
                        hit("pattern");
                        let why = match e {
                            PatErr::Bad(s) => s,
                            PatErr::Incomplete(p) => format!("incomplete at {}", p.name()),
                        };
                        println!("PATTERN of a real unit rejected: {} {} {} mask={} {} {}", why, u.p, u.case, o.mask, g, st);
                        continue;
                    }
                };
                nconf.fetch_add(1, Relaxed);
                let mut x = yf.clone();
                x.extend(&vf);
                if x.len() != pat.n {
                    hit("pattern");
                    println!("PATTERN: wrong number of free roots {} {} {} {} {}", u.p, g, st, x.len(), pat.n);
                    continue;
                }
                // the exact values: integers, divided by the lower bound of the rules
                let mut exact: Vec<(String, Integer, u32)> = vec![("n".into(), Integer::from(u.n.abs()), 1)];
                for j in 0..5 {
                    exact.push((format!("X{}", j), pev_big(&uu, j as i64).abs(), rl.xmin[j]));
                }
                for j in 0..5 {
                    if let Some(w) = rl.wmin[j] {
                        exact.push((format!("W{}", j), pev_big(&wtb, j as i64).abs(), w));
                    }
                }
                if rl.xg.contains(g) {
                    exact.push((format!("XG{}", g), resultant(&uu, &q).abs(), 1));
                }
                if rl.wg.contains(g) {
                    exact.push((format!("WG{}", g), resultant(&wtb, &q).abs(), 1));
                }
                for (nm, ex, low) in &exact {
                    if *ex < *low {
                        hit("value");
                        println!("EXACT value below its bound at a real unit {} {} {} {} L={} mask={} {} {}", nm, ex, u.p, u.case, l, o.mask, g, st);
                        continue;
                    }
                    match pat.constraint(nm, &rl) {
                        Err(e) => {
                            hit("value");
                            println!("CONSTRAINT not available at a real unit {} {} {} {} {}", nm, e, u.p, g, st);
                        }
                        Ok((lf, atoms)) => {
                            let (val, ok) = eval_constraint(lf, &atoms, &x);
                            if !ok {
                                hit("sign");
                                println!("SIGN wrong at a real unit {} {} {} L={} mask={} {} {}", nm, u.p, u.case, l, o.mask, g, st);
                                continue;
                            }
                            let want = ln_abs(ex) - (*low as f64).ln();
                            let dev = (val - want).abs();
                            {
                                let mut w = worst.lock().unwrap();
                                *w = w.max(dev);
                            }
                            if dev > TOL * (1.0 + val.abs()) {
                                hit("value");
                                println!("VALUE differs from the exact one {} {} {} {} {} L={} mask={} {} {}", nm, val, want, u.p, u.case, l, o.mask, g, st);
                            }
                        }
                    }
                }
                let nyf = yf.len();
                let c1 = pat.b1.to_f64() - o.a1 as f64 / l as f64;
                if (pat.cvf.to_f64() - x[nyf..].iter().sum::<f64>()).abs() > 1e-9 || (c1 - x[..nyf].iter().sum::<f64>()).abs() > 1e-9 {
                    hit("equality");
                    println!("EQUALITY wrong at a real unit {} {} {}", u.p, g, st);
                }
                if pat.empty(o.a1) {
                    hit("empty");
                    println!("EMPTY claimed for a real unit {} {} {}", u.p, g, st);
                }
            }
        })
    });
    let fails: Vec<String> = names.iter().zip(&bad).map(|(n, b)| format!("{}: {}", n, b.load(Relaxed))).collect();
    println!("units {}, polynomials {}", units.len(), polys.join(","));
    println!(
        "own configurations checked {}, residue states checked {}; failures {{{}}}; largest |value - exact| {:.2e}",
        nconf.load(Relaxed),
        nm3.load(Relaxed),
        fails.join(", "),
        *worst.lock().unwrap()
    );
    println!("states met (polynomial, state): {:?}", states.lock().unwrap());
    let mut ok = bad.iter().all(|b| b.load(Relaxed) == 0);
    for gs in sets {
        let (searched, excl, undec) = (AtomicUsize::new(0), AtomicUsize::new(0), AtomicUsize::new(0));
        pool().install(|| {
            units.par_iter().for_each(|u| {
                let o = own(u);
                if u.t - o.jj.len() < 1 {
                    return;
                }
                searched.fetch_add(1, Relaxed);
                match search_unit(u, &o, gs, maxnodes, None, Judge::Float) {
                    Err(_) => {
                        undec.fetch_add(1, Relaxed);
                    }
                    Ok(true) => {
                        excl.fetch_add(1, Relaxed);
                        println!("EXCLUDED A REAL UNIT {} {} L={} mask={} {:?} A1={} set {:?}", u.p, u.case, u.l, o.mask, o.cls0, o.a1, gs);
                    }
                    Ok(false) => {}
                }
            })
        });
        println!(
            "search with {}: searched {}, not decided within {} nodes {}, REAL UNITS EXCLUDED {}",
            if gs.is_empty() { "(none)".to_string() } else { gs.join(",") },
            searched.load(Relaxed),
            maxnodes,
            undec.load(Relaxed),
            excl.load(Relaxed)
        );
        ok &= excl.load(Relaxed) == 0;
    }
    ok
}

/// leaf_unit_test.py: the leaf search at every real unit's own (t, case, L, Q) must not return "killed"
pub fn leaf_unit_test(path: &str, groups: &[String]) -> bool {
    let units = load(path, None);
    let cnt: Mutex<BTreeMap<String, usize>> = Mutex::new(BTreeMap::new());
    pool().install(|| {
        units.par_iter().filter(|u| u.t >= 1).for_each(|u| {
            let mut s = LeafSearch::new(u.t, &u.case, u.l, &u.q, u.k, groups, 4000);
            s.judge = Judge::Float;
            let r = s.run();
            let k = r.split(':').next().unwrap().to_string();
            if k != "survives" {
                println!("NOT survives: {} {} {} L={} t={} k={} solves {}", r, u.p, u.case, u.l, u.t, u.k, s.nsolve);
            }
            *cnt.lock().unwrap().entry(k).or_insert(0) += 1;
        })
    });
    let c = cnt.lock().unwrap();
    let killed = c.get("killed").copied().unwrap_or(0);
    println!("leaf unit test, groups {:?}: {} units, {:?}, REAL UNITS KILLED {}", groups, c.values().sum::<usize>(), *c, killed);
    killed == 0
}
