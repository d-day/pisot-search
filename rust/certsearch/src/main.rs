//! certsearch - the float search for root-coordinate certificates (part 2 of ops/PORT_BRIEF.md).
//!
//! A port of gen/rootgen.py and gen/leafgen.py.  It proves nothing: only the certificates it writes
//! count, and each one was accepted by the exact checker of part 1 before it was written.  A claim is
//! proved only when `certcheck` (and, for now, `recheck.py`) has verified the claim record against the files.
//!
//!   certsearch root T CASE L MASK CLS LO HI OUTDIR [MAXNODES] [GROUPS]   one job of drive2.py
//!   certsearch one  T CASE L MASK CLS A1 OUTFILE MAXNODES GROUPS         one attempt of fallback.py / push.py
//!   certsearch l2   T CASE L MASK CLS A1 OUTDIR MAXNODES GROUPS          one job of drive_l2.py
//!   certsearch leaf JOB.json                                             one chunk of leafdrive.py
//!   certsearch unit      UNITS.json [GROUPS] [I N]                       real-unit tests (must exclude nothing)
//!   certsearch unit2     UNITS.json [GROUPS] [I N]
//!   certsearch unitaux   UNITS.json POLYS [SETS [MAXNODES [I N]]]
//!   certsearch leafunit  UNITS.json [GROUPS]
//!   certsearch unitexact UNITS.json [GROUPS] [I N]                       the units of trace 2, searched with the exact judge
//!   certsearch selftest
//!
//! CLS is two digits (11, 10, 01, 00); GROUPS a comma list or "-".  T14CUTS_M3=1 allows residue splits.
mod cert;
mod leaf;
mod lp;
mod model;
mod pat;
mod pts;
mod search;
mod units;

use pat::*;
use search::*;
use serde_json::{json, Value};
use std::io::{BufWriter, Write};
use std::path::{Path, PathBuf};
use std::time::Instant;

fn groups_of(s: &str) -> Vec<String> {
    s.split(',').filter(|g| !g.is_empty() && *g != "-").map(|g| g.to_string()).collect()
}
fn cls_of(s: &str) -> (u8, u8) {
    let b = s.as_bytes();
    assert!(b.len() == 2 && b.iter().all(|c| *c == b'0' || *c == b'1'), "CLS must be two digits 0/1");
    (b[0] - b'0', b[1] - b'0')
}
fn num<T: std::str::FromStr>(s: &str, what: &str) -> T {
    s.parse().unwrap_or_else(|_| panic!("bad {}: {}", what, s))
}
fn slice_of(a: &[String], at: usize) -> Option<(usize, usize)> {
    if a.len() > at + 1 {
        Some((num(&a[at], "slice"), num(&a[at + 1], "slices")))
    } else {
        None
    }
}
fn write_json(path: &Path, v: &Value) {
    let tmp = PathBuf::from(format!("{}.tmp", path.display()));
    std::fs::write(&tmp, v.to_string()).expect("write result");
    std::fs::rename(&tmp, path).expect("rename result");
}
fn err_text(e: &SErr) -> String {
    match e {
        SErr::Run(s) | SErr::Num(s) => format!("RuntimeError('{}')", s),
    }
}
fn stats(s: &Search, sec: f64) -> Value {
    use model::prof as p;
    json!({"engine": "certsearch", "solve_sec": s.t_solve.as_secs_f64(), "judge_sec": s.t_judge.as_secs_f64(),
           "newton": p::get(&p::NEWTON), "merit": p::get(&p::MERIT), "stages": p::get(&p::STAGES), "lp": p::get(&p::LP), "pivots": lp::PIVOTS.load(std::sync::atomic::Ordering::Relaxed), "seeded": p::get(&p::SEEDED), "skipped": p::get(&p::SKIPPED), "lp2same": p::get(&p::LP2SAME), "known": p::get(&p::KNOWN), "lp_sec": p::get(&p::LP_NS) as f64 * 1e-9,
           "judged": s.njudge, "refused": s.nrefused, "refusals": s.refusals, "empty_margin": f64::from_bits(p::get(&p::EMPTY_MARGIN)),
           "exact": {"with_bound": p::get(&p::EXACT_WITH), "without_bound": p::get(&p::EXACT_WITHOUT), "no_solution": p::get(&p::EXACT_NOSOL), "negative": p::get(&p::EXACT_NEG), "bound": f64::from_bits(p::get(&p::EXACT_BOUND))}, "sec": sec})
}
fn survivors_json(surv: &[(i64, Value)]) -> Value {
    Value::Object(surv.iter().map(|(a, w)| (a.to_string(), w.clone())).collect())
}

/// A run error loses the whole range the call was deciding.  Every value of it is listed as a survivor with the
/// status "error ...": never as excluded, and never in neither list, so a reader that looks only at "excluded"
/// and "survivors" cannot take an undecided range for a decided one.  "err" is still written.
/// `a1` is Some at level 2 (the range is of A_2), None at level 1 (the range is of A_1).
fn error_survivors(lo: i64, hi: i64, err: &str, a1: Option<i64>) -> Vec<(i64, Value)> {
    let status = format!("error {}", err);
    let w = match a1 {
        Some(a1) => json!({"A1": a1, "A2": [lo, hi], "status": status, "s": 0.0, "slop": 0.0}),
        None => json!({"A1": [lo, hi], "status": status}),
    };
    (lo..=hi).map(|a| (a, w.clone())).collect()
}

fn cmd_root(a: &[String]) -> i32 {
    let (t, case, l, mask): (usize, &str, i64, u32) = (num(&a[0], "T"), &a[1], num(&a[2], "L"), num(&a[3], "MASK"));
    let cls = cls_of(&a[4]);
    let (lo, hi): (i64, i64) = (num(&a[5], "LO"), num(&a[6], "HI"));
    let outdir = Path::new(&a[7]);
    let maxnodes: usize = a.get(8).map_or(400_000, |s| num(s, "MAXNODES"));
    let groups = a.get(9).map_or(vec![], |s| groups_of(s));
    let name = format!("root_t{}_{}_L{}_m{}_c{}{}_{}_{}", t, case, l, mask, cls.0, cls.1, lo, hi);
    let resfile = outdir.join(format!("{}.res.json", name));
    if resfile.exists() {
        println!("{}", std::fs::read_to_string(&resfile).unwrap_or_default());
        return 0;
    }
    std::fs::create_dir_all(outdir).ok();
    let t0 = Instant::now();
    let fh = BufWriter::new(std::fs::File::create(outdir.join(format!("{}.jsonl", name))).expect("create output"));
    let cell = Cell::new(t, case, l, mask, 2).expect("bad cell");
    let mut s = Search::new(cell, cls, &groups, maxnodes, Some(Box::new(fh)));
    let (exc, surv, err) = match s.decide(lo, hi) {
        Ok((e, sv)) => (e, sv, None),
        Err(e) => {
            let t = err_text(&e);
            (vec![], error_survivors(lo, hi, &t, None), Some(t))
        }
    };
    if let Some(o) = s.out.as_mut() {
        o.flush().expect("flush");
    }
    let sec = (t0.elapsed().as_secs_f64() * 10.0).round() / 10.0;
    let res = json!({"case": case, "L": l, "mask": mask, "cls": [cls.0, cls.1], "lo": lo, "hi": hi, "groups": groups,
        "excluded": exc, "survivors": survivors_json(&surv), "err": err, "leaves": s.nleaf, "solves": s.nsolve, "sec": sec,
        "file": format!("{}.jsonl", name), "stats": stats(&s, sec)});
    write_json(&resfile, &res);
    println!("{}", res);
    0
}

fn cmd_one(a: &[String]) -> i32 {
    let (t, case, l, mask): (usize, &str, i64, u32) = (num(&a[0], "T"), &a[1], num(&a[2], "L"), num(&a[3], "MASK"));
    let cls = cls_of(&a[4]);
    let a1: i64 = num(&a[5], "A1");
    let maxnodes: usize = num(&a[7], "MAXNODES");
    let groups = groups_of(&a[8]);
    let t0 = Instant::now();
    let fh = BufWriter::new(std::fs::File::create(&a[6]).expect("create output"));
    let cell = Cell::new(t, case, l, mask, 2).expect("bad cell");
    let mut s = Search::new(cell, cls, &groups, maxnodes, Some(Box::new(fh)));
    let r = match s.decide(a1, a1) {
        Ok((e, _)) => (if e.is_empty() { "survives" } else { "excluded" }).to_string(),
        Err(e) => format!("error {}", err_text(&e)),
    };
    if let Some(o) = s.out.as_mut() {
        o.flush().expect("flush");
    }
    let sec = t0.elapsed().as_secs_f64();
    println!("{}", json!({"result": r, "solves": s.nsolve, "leaves": s.nleaf, "records": s.nrec, "survivor": s.survivor, "stats": stats(&s, sec)}));
    0
}

fn cmd_l2(a: &[String]) -> i32 {
    let (t, case, l, mask): (usize, &str, i64, u32) = (num(&a[0], "T"), &a[1], num(&a[2], "L"), num(&a[3], "MASK"));
    let cls = cls_of(&a[4]);
    let a1: i64 = num(&a[5], "A1");
    let outdir = std::env::var("T14CUTS_L2OUT").unwrap_or_else(|_| a[6].clone());
    let outdir = Path::new(&outdir);
    let maxnodes: usize = num(&a[7], "MAXNODES");
    let groups = groups_of(&a[8]);
    let name = format!("l2_t{}_{}_L{}_m{}_c{}{}_{}", t, case, l, mask, cls.0, cls.1, a1);
    std::fs::create_dir_all(outdir).ok();
    let resfile = outdir.join(format!("{}.res.json", name));
    if resfile.exists() {
        println!("{}", std::fs::read_to_string(&resfile).unwrap_or_default());
        return 0;
    }
    let t0 = Instant::now();
    let (bmin, bmax) = a2_range(t, l, a1);
    let fh = BufWriter::new(std::fs::File::create(outdir.join(format!("{}.jsonl", name))).expect("create output"));
    let cell = Cell::new(t, case, l, mask, 2).expect("bad cell");
    let mut s = Search::new(cell, cls, &groups, maxnodes, Some(Box::new(fh))).level2(a1, None);
    let (mut exc, surv, err) = match s.decide(bmin, bmax) {
        Ok((e, sv)) => (e, sv, None),
        Err(e) => {
            let t = err_text(&e);
            (vec![], error_survivors(bmin, bmax, &t, Some(a1)), Some(t))
        }
    };
    if let Some(o) = s.out.as_mut() {
        o.flush().expect("flush");
    }
    exc.sort();
    let mut sv: Vec<i64> = surv.iter().map(|x| x.0).collect();
    sv.sort();
    let wit: serde_json::Map<String, Value> = surv
        .iter()
        .filter(|(_, w)| !w.is_null())
        .map(|(b, w)| (b.to_string(), json!({"s": w["s"], "slop": w["slop"], "status": w["status"]})))
        .collect();
    let sec = (t0.elapsed().as_secs_f64() * 10.0).round() / 10.0;
    let res = json!({"t": t, "case": case, "L": l, "mask": mask, "cls": [cls.0, cls.1], "A1": a1, "groups": groups, "bmin": bmin, "bmax": bmax,
        "excluded": exc, "survivors": sv, "err": err, "solves": s.nsolve, "records": s.nrec, "wit": wit, "sec": sec, "stats": stats(&s, sec)});
    write_json(&resfile, &res);
    println!("{}", res);
    0
}

/// JOB.json: {"name", "t", "case", "L", "Qs": [[...], ...], "outdir", "groups": [[...], ...]}
fn cmd_leaf(a: &[String]) -> i32 {
    let job: Value = serde_json::from_str(&std::fs::read_to_string(&a[0]).expect("read job")).expect("job is not JSON");
    let name = job["name"].as_str().unwrap();
    let (t, case, l) = (job["t"].as_u64().unwrap() as usize, job["case"].as_str().unwrap(), job["L"].as_i64().unwrap());
    let outdir = Path::new(job["outdir"].as_str().unwrap());
    let gsets: Vec<Vec<String>> = job["groups"].as_array().unwrap().iter().map(|g| g.as_array().unwrap().iter().map(|x| x.as_str().unwrap().to_string()).collect()).collect();
    let resfile = outdir.join(format!("{}.res.json", name));
    if resfile.exists() {
        println!("{}", std::fs::read_to_string(&resfile).unwrap_or_default());
        return 0;
    }
    std::fs::create_dir_all(outdir).ok();
    let t0 = Instant::now();
    let mut cnt: std::collections::BTreeMap<String, usize> = Default::default();
    let mut surv: Vec<Value> = Vec::new();
    let mut nrec = 0;
    let mut fh = BufWriter::new(std::fs::File::create(outdir.join(format!("{}.jsonl", name))).expect("create output"));
    let qs = job["Qs"].as_array().unwrap();
    for qv in qs {
        let q: Vec<i64> = qv.as_array().unwrap().iter().map(|c| c.as_i64().unwrap()).collect();
        let mut k = String::new();
        let mut stage = 0;
        let mut records = Vec::new();
        for (st, gs) in gsets.iter().enumerate() {
            // cheapest set first; a later set only if the leaf survives
            let mut s = leaf::LeafSearch::new(t, case, l, &q, 2, gs, 4000);
            let r = s.run();
            k = r.split(':').next().unwrap().to_string();
            stage = st;
            records = s.records;
            if k == "killed" || k == "invalid" {
                break;
            }
        }
        if k == "killed" {
            *cnt.entry(format!("killed@{}", stage)).or_insert(0) += 1;
            for rec in &records {
                writeln!(fh, "{}", rec).expect("write");
                nrec += 1;
            }
        } else {
            surv.push(json!([k, q]));
        }
        *cnt.entry(k).or_insert(0) += 1;
    }
    fh.flush().expect("flush");
    let sec = (t0.elapsed().as_secs_f64() * 10.0).round() / 10.0;
    let res = json!({"name": name, "t": t, "case": case, "L": l, "n": qs.len(), "counts": cnt, "records": nrec, "sec": sec, "not_killed": surv, "engine": "certsearch"});
    write_json(&resfile, &res);
    println!("{}", res);
    0
}

/// Diagnostic: one node.  FILE.json holds a record (t, case, L, mask, cls, gst, cuts, counts, wpos, range,
/// optional a2); prints what the solver finds and what the judge says about each attempt.
fn cmd_node(a: &[String]) -> i32 {
    use model::*;
    let r: Value = serde_json::from_str(&std::fs::read_to_string(&a[0]).expect("read")).expect("not JSON");
    let cell = Cell::new(r["t"].as_u64().unwrap() as usize, r["case"].as_str().unwrap(), r["L"].as_i64().unwrap(), r["mask"].as_u64().unwrap() as u32, 2).unwrap();
    let cls = (r["cls"][0].as_u64().unwrap() as u8, r["cls"][1].as_u64().unwrap() as u8);
    let key = Key {
        gst: r["gst"].as_object().unwrap().iter().map(|(k, v)| (k.clone(), v.as_str().unwrap().to_string())).collect(),
        cuts: r["cuts"].as_array().unwrap().iter().map(|p| pts::P::parse(p.as_str().unwrap()).expect("point")).collect(),
        counts: r["counts"].as_array().unwrap().iter().map(|c| c.as_u64().unwrap() as u32).collect(),
        wpos: r["wpos"].as_object().unwrap().iter().map(|(k, v)| (k.clone(), v.as_u64().unwrap() as u32)).collect(),
    };
    let (lo, hi) = (r["range"][0].as_i64().unwrap(), r["range"][1].as_i64().unwrap());
    let l2 = r.get("a2").map(|x| (x[0].as_i64().unwrap(), x[1].as_i64().unwrap()));
    let rl = match rules(&cell.case, cell.mask, &key.gst, cls) {
        Some(x) => x,
        None => {
            println!("the class is impossible");
            return 0;
        }
    };
    let pat = match Pat::new(&cell, &key) {
        Ok(p) => p,
        Err(PatErr::Incomplete(p)) => {
            println!("incomplete at {}", p.name());
            return 0;
        }
        Err(PatErr::Bad(s)) => {
            println!("malformed: {}", s);
            return 1;
        }
    };
    println!("n {} tf {} impossible {} empty {:?}", pat.n, pat.tf, pat.impossible, (lo..=hi).map(|x| pat.empty(x)).collect::<Vec<_>>());
    let fm = FModel::root(&pat, &rl, lo, hi, l2);
    println!("constraints {:?}; chains {}", fm.names, fm.chains.len());
    let mut o = fm.solve(1.0, 0.15, 1e-10, false);
    for attempt in 0..4 {
        println!("attempt {}: status {:?}", attempt, o.st);
        let sol = match &o.sol {
            Some(s) => s,
            None => {
                println!("  farkas {:?}", o.farkas);
                if let Some(fk) = &o.farkas {
                    for c in cert::farkas_candidates(pat.n, pat.tf, &fm.chains, fk, lo, hi) {
                        println!("  candidate lden {} kap {:?} nu {:?}: {:?}", c.lden, c.kap, c.nu, cert::judge_root(&cell, cls, &key, &c));
                    }
                }
                return 0;
            }
        };
        println!("  s {:.6e} mu {:.3e}", sol.s, sol.mu);
        if sol.lam.is_empty() {
            println!("  u {:?}", sol.u);
            return 0;
        }
        println!("  lam {:?}", fm.names.iter().zip(&sol.lam).filter(|x| *x.1 > 1e-9).map(|(n, l)| format!("{}={:.4}", n, l)).collect::<Vec<_>>());
        println!("  nu {:?} lex {:?}", sol.nu, sol.lex);
        println!("  y {:?}", &sol.u[..pat.tf]);
        println!("  v {:?}", &sol.u[pat.tf..pat.n]);
        let c = match l2 {
            Some((blo, bhi)) => cert::to_cert2(&fm, sol, lo, blo, bhi),
            None => cert::to_cert(&fm, sol, lo, hi),
        }
        .unwrap();
        println!("  judge: {:?}", cert::judge_root(&cell, cls, &key, &c));
        if a.len() > 1 {
            println!("{}", cert::leaf_json(&cell, cls, &key, &c));
        }
        let (mu, wu) = (sol.mu, sol.u.clone());
        o = fm.solve_from(Some(&wu), mu, 0.1, (mu * 1e-2).max(1e-11), true);
    }
    0
}

fn selftest() -> i32 {
    let tb = pts::tab();
    let mut all: Vec<(f64, String)> = (0..5).map(|j| (j as f64, format!("s{}", j))).collect();
    for g in &tb.g {
        for (i, r) in g.roots.iter().enumerate() {
            all.push((*r, format!("{}.{}", g.name, i)));
        }
    }
    all.sort_by(|a, b| a.0.partial_cmp(&b.0).unwrap());
    let gap = all.windows(2).map(|w| w[1].0 - w[0].0).fold(f64::INFINITY, f64::min);
    println!("table: {} polynomials, {} points, smallest gap between two points {:.3e}", tb.g.len(), all.len(), gap);
    // a small linear program with a known answer: max s, x - 0 >= s, 1 - x >= s  ->  s = 1/2
    let g = vec![vec![(0usize, -1.0), (1usize, 1.0)], vec![(0, 1.0), (1, 1.0)]];
    let ok = match lp::lp_max(2, &g, &[0.0, 1.0], &[0.0, 1.0]) {
        lp::LpOut::Opt { z, .. } => (z[1] - 0.5).abs() < 1e-12 && (z[0] - 0.5).abs() < 1e-12,
        _ => false,
    };
    println!("linear program: {}", if ok { "ok" } else { "WRONG" });
    if gap > 1e-6 && ok {
        0
    } else {
        1
    }
}

fn run(args: Vec<String>) -> i32 {
    if args.len() < 2 {
        eprintln!("usage: see the head of src/main.rs or README.md");
        return 2;
    }
    let a = &args[2..];
    match args[1].as_str() {
        "root" if a.len() >= 8 => cmd_root(a),
        "one" if a.len() >= 9 => cmd_one(a),
        "l2" if a.len() >= 9 => cmd_l2(a),
        "leaf" if !a.is_empty() => cmd_leaf(a),
        "unit" if !a.is_empty() => {
            let gr = a.get(1).map_or(vec![], |s| groups_of(s));
            !units::unit_test(&a[0], &gr, slice_of(a, 2)) as i32
        }
        "unit2" if !a.is_empty() => {
            let gr = a.get(1).map_or(vec![], |s| groups_of(s));
            !units::unit_test2(&a[0], &gr, slice_of(a, 2)) as i32
        }
        "unitaux" if a.len() >= 2 => {
            let polys: Vec<String> = if a[1] == "all" {
                let mut v: Vec<String> = pts::tab().g.iter().map(|g| g.name.to_string()).collect();
                v.sort();
                v
            } else {
                groups_of(&a[1])
            };
            let sets: Vec<Vec<String>> = a.get(2).map_or(vec![], |s| {
                s.split(';').filter(|x| !x.is_empty() && *x != "-").map(|x| x.split(',').filter(|g| !g.is_empty() && *g != "none").map(|g| g.to_string()).collect()).collect()
            });
            let mx: usize = a.get(3).map_or(3000, |s| num(s, "MAXNODES"));
            !units::unit_test_aux(&a[0], &polys, &sets, mx, slice_of(a, 4)) as i32
        }
        "leafunit" if !a.is_empty() => {
            let gr = a.get(1).map_or(vec![], |s| groups_of(s));
            !units::leaf_unit_test(&a[0], &gr) as i32
        }
        "unitexact" if !a.is_empty() => {
            let gr = a.get(1).map_or(vec![], |s| groups_of(s));
            !units::unit_test_exact(&a[0], &gr, slice_of(a, 2)) as i32
        }
        "node" if !a.is_empty() => cmd_node(a),
        "selftest" => selftest(),
        _ => {
            eprintln!("usage: see the head of src/main.rs or README.md");
            2
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn an_error_lists_its_whole_range_as_survivors() {
        let s = error_survivors(48, 58, "RuntimeError('node budget')", None);
        assert_eq!(s.iter().map(|x| x.0).collect::<Vec<_>>(), (48..=58).collect::<Vec<_>>());
        for (_, w) in &s {
            assert!(w["status"].as_str().unwrap().starts_with("error "));
            assert_eq!(w["A1"], json!([48, 58]));
        }
        // the result file lists every value of the range under "survivors", so none is in neither list
        let j = survivors_json(&s);
        assert_eq!(j.as_object().unwrap().len(), 11);
        assert!(j.as_object().unwrap().contains_key("48") && j.as_object().unwrap().contains_key("58"));
    }

    #[test]
    fn an_error_at_level_2_keeps_the_shape_of_a_level_2_witness() {
        let s = error_survivors(-3, 2, "RuntimeError('x')", Some(32));
        assert_eq!(s.len(), 6);
        assert_eq!(s[0].1["A1"], json!(32));
        assert_eq!(s[0].1["A2"], json!([-3, 2]));
        assert!(s[0].1["status"].as_str().unwrap().starts_with("error "));
        assert!(s[0].1["s"].is_number() && s[0].1["slop"].is_number());
    }
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    // the search is recursive (one frame per split on the current path): give it a deep stack
    let h = std::thread::Builder::new().stack_size(2 << 30).spawn(move || run(args)).expect("thread");
    std::process::exit(h.join().unwrap_or(101));
}
