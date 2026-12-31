//! certcheck - exact checker for the root-coordinate certificates of DERIVATION2.md.
//!
//!     certcheck DIR [NPROC]          check a directory, grouped like recheck.py
//!     certcheck --files F [F ...]    check the given files as one group
//!     certcheck --selftest           verify the table of auxiliary polynomials and the logarithm bounds
//!
//! Written from DERIVATION2.md, not from certify2.py.  Exact rationals (GMP) everywhere; the only
//! transcendental quantity, the logarithm of a positive rational, is bounded from above by an integer
//! series with a proved remainder.  Floating point appears only in the printed "least negative bound".
mod fast;
mod fastq;
mod jsonfast;
mod leafmode;
mod num;
mod rootmode;
mod table;

use leafmode::*;
use rayon::prelude::*;
use rootmode::*;
use serde::Deserialize;
use std::collections::{BTreeMap, HashMap};
use std::io::Read;
use std::path::{Path, PathBuf};
use std::sync::Arc;
use rug::{Integer, Rational};

#[derive(Deserialize, Debug, Clone)]
#[serde(deny_unknown_fields)]
pub struct Rec {
    #[serde(rename = "type")]
    pub ty: String,
    pub t: i64,
    pub case: String,
    #[serde(rename = "L")]
    pub l: i64,
    pub mask: Option<i64>,
    pub cls: Option<[u8; 2]>,
    pub gst: Option<BTreeMap<String, String>>,
    pub cuts: Option<Vec<String>>,
    pub counts: Option<Vec<u32>>,
    pub wpos: Option<BTreeMap<String, u32>>,
    pub by: Option<(String, String)>,
    pub range: Option<[i64; 2]>,
    pub den: Option<i64>,
    pub lden: Option<i64>,
    pub lam: Option<BTreeMap<String, i64>>,
    pub kap: Option<BTreeMap<String, i64>>,
    pub nu: Option<[i64; 2]>,
    pub x: Option<Vec<i64>>,
    pub a2: Option<[i64; 2]>,
    pub mu2: Option<i64>,
    pub sg2: Option<i64>,
    #[serde(rename = "Q")]
    pub q: Option<Vec<i64>>,
    #[serde(rename = "A1")]
    pub a1: Option<i64>,
}

fn need<'a, X>(o: &'a Option<X>, name: &str) -> Result<&'a X, String> {
    o.as_ref().ok_or_else(|| format!("field {} is missing", name))
}
fn pat_of(r: &Rec) -> Result<Pat, String> {
    Ok(Pat {
        cls: *need(&r.cls, "cls")?,
        gst: need(&r.gst, "gst")?.clone(),
        cuts: need(&r.cuts, "cuts")?.clone(),
        counts: need(&r.counts, "counts")?.clone(),
        wpos: need(&r.wpos, "wpos")?.clone(),
    })
}
fn qpat_of(r: &Rec) -> Result<QPat, String> {
    Ok(QPat { gst: need(&r.gst, "gst")?.clone(), wpos: need(&r.wpos, "wpos")?.clone() })
}
fn cell_of(r: &Rec) -> Result<Cell, String> {
    Cell::new(r.t, &r.case, r.l, *need(&r.mask, "mask")?)
}

fn read_text(p: &Path) -> Result<String, String> {
    let mut f = std::fs::File::open(p).map_err(|e| format!("{}: {}", p.display(), e))?;
    let mut s = String::new();
    if p.extension().map_or(false, |x| x == "gz") {
        flate2::read::MultiGzDecoder::new(f).read_to_string(&mut s).map_err(|e| format!("{}: {}", p.display(), e))?;
    } else {
        f.read_to_string(&mut s).map_err(|e| format!("{}: {}", p.display(), e))?;
    }
    Ok(s)
}

/// The bound of a record accepted by the fast path, as the f64 that `Rational::to_f64` gives for the fast
/// upper bound w / (2^64 lden).  The exact path prints `to_f64` of the exact bound e <= w / (2^64 lden), and
/// `to_f64` is monotone, so this key is >= the number the exact path would print for the record.
fn fast_key(w: i128, lden: i64) -> f64 {
    Rational::from((Integer::from(w), Integer::from(lden) << 64u32)).to_f64()
}

#[derive(Default)]
struct Out {
    leaves: [usize; 2],
    claims: [usize; 2],
    claims2: [usize; 2],
    qclaims: [usize; 2],
    splits: usize,
    bad_records: usize,
    report_failed: bool,
    worst: Option<f64>,
    msgs: Vec<String>,
    table: Vec<String>,
    visited: usize,
    /// verified level-2 claims: (t, case, L, mask, A1, first A2, last A2)
    l2: Vec<(i64, String, i64, i64, i64, i64, i64)>,
}
impl Out {
    fn add(&mut self, o: Out) {
        for i in 0..2 {
            self.leaves[i] += o.leaves[i];
            self.claims[i] += o.claims[i];
            self.claims2[i] += o.claims2[i];
            self.qclaims[i] += o.qclaims[i];
        }
        self.splits += o.splits;
        self.bad_records += o.bad_records;
        self.report_failed |= o.report_failed;
        self.visited += o.visited;
        if let Some(w) = o.worst {
            self.worst = Some(self.worst.map_or(w, |x| x.max(w)));
        }
        self.msgs.extend(o.msgs);
        self.table.extend(o.table);
        self.l2.extend(o.l2);
    }
    fn failed(&self) -> bool {
        self.report_failed || self.leaves[1] + self.claims[1] + self.claims2[1] + self.qclaims[1] + self.bad_records > 0
    }
}

enum Item {
    /// fast: accepted by the fast path, `bound` is then an upper bound of the exact one (see fast.rs)
    Leaf { key: String, range: (i64, i64), a2: Option<(i64, i64)>, bound: f64, fast: bool },
    Split { key: String, by: (String, String) },
    QLeaf { key: String, bound: f64, fast: bool },
    QSplit { key: String, by: (String, String) },
    Claim(Rec),
    Fail(String),
    BadRecord(String),
}

/// A record line: the strict fast parser where it applies, serde_json otherwise (see jsonfast.rs).
fn parse_line(l: &str) -> Result<Rec, String> {
    let md = mode();
    let fast = if md != Mode::Exact { jsonfast::parse_rec(l) } else { None };
    if md == Mode::Both {
        let sj = serde_json::from_str::<Rec>(l);
        if let Some(f) = &fast {
            let same = match &sj {
                Ok(r) => format!("{:?}", r) == format!("{:?}", f),
                Err(_) => false,
            };
            if !same {
                FASTSTAT[2].fetch_add(1, AO::Relaxed);
                eprintln!("FASTBUG parser: {} | fast {:?} | serde {:?}", trunc(l), f, sj.as_ref().map_err(|e| e.to_string()));
            }
        }
        return sj.map_err(|e| format!("{} in {}", e, trunc(l)));
    }
    match fast {
        Some(r) => Ok(r),
        None => serde_json::from_str::<Rec>(l).map_err(|e| format!("{} in {}", e, trunc(l))),
    }
}

fn trunc(s: &str) -> String {
    if s.len() > 300 {
        format!("{}...", &s[..300])
    } else {
        s.to_string()
    }
}

/// CERTCHECK_MODE: "fast" (default: fast path, exact function where it does not decide), "exact" (exact
/// function only, the original checker), "both" (both on every record; any disagreement is counted and printed
/// on stderr as FASTBUG; the verdict is the exact one).
#[derive(Clone, Copy, PartialEq, Eq)]
enum Mode {
    Fast,
    Exact,
    Both,
}
fn mode() -> Mode {
    static M: std::sync::OnceLock<Mode> = std::sync::OnceLock::new();
    *M.get_or_init(|| match num::cc_mode() {
        1 => Mode::Exact,
        2 => Mode::Both,
        _ => Mode::Fast,
    })
}
use std::sync::atomic::{AtomicU64, Ordering as AO};
/// [accepted by the fast path, left to the exact function, disagreements (mode both)]
static FASTSTAT: [AtomicU64; 3] = [AtomicU64::new(0), AtomicU64::new(0), AtomicU64::new(0)];
/// mode both: largest (fast bound - exact bound) * lden seen, as f64 bits
static FASTGAP: AtomicU64 = AtomicU64::new(0);
fn both_compare(src: &str, fastb: Option<(f64, i128)>, ex: &Result<Rational, String>, lden: i64) {
    match (fastb, ex) {
        (Some((f, _)), Err(e)) => {
            FASTSTAT[2].fetch_add(1, AO::Relaxed);
            eprintln!("FASTBUG {}: fast path accepted ({:e}), exact function: {}", src, f, e);
        }
        (Some((_, raw)), Ok(b)) => {
            // the fast bound (scaled by lden, exact) must not be below the exact one
            let gap = Rational::from((Integer::from(raw), Integer::from(1) << 64u32)) - Rational::from(b * Integer::from(lden));
            if gap < 0 {
                FASTSTAT[2].fetch_add(1, AO::Relaxed);
                eprintln!("FASTBUG {}: fast bound below exact bound by {:e} (scaled by lden)", src, -gap.to_f64());
            }
            let g = gap.to_f64().abs();
            if g > 1e-6 {
                eprintln!("GAP {:e} {}: fast {:e} exact {:e} (scaled)", g, src, raw as f64 / 18446744073709551616.0, b.to_f64() * lden as f64);
            }
            let _ = FASTGAP.fetch_update(AO::Relaxed, AO::Relaxed, |old| if g > f64::from_bits(old) { Some(g.to_bits()) } else { None });
        }
        _ => {}
    }
}

fn do_record(r: &Rec, qinfos: &HashMap<(i64, String, i64, Vec<i64>), Result<Arc<QInfo>, String>>) -> Item {
    do_record_m(r, qinfos, mode())
}
/// The same rules as `record_type` in certify2.py: a q record has `Q` and no root field; a root record has no `Q`;
/// only `leaf2` has `a2`, `mu2` and `sg2`; only `claim2` has `A1`. Other fields that do not belong to a record
/// (for example `cls` on a claim) are not refused here.
fn fields_ok(r: &Rec) -> Result<(), String> {
    if matches!(r.ty.as_str(), "qleaf" | "qsplit" | "qclaim") {
        if r.q.is_none() || r.mask.is_some() || r.cls.is_some() || r.cuts.is_some() || r.counts.is_some() || r.range.is_some() {
            return Err("expected a known-Q record".into());
        }
    } else if r.q.is_some() {
        return Err("invalid root record: it has a Q field".into());
    }
    if r.ty != "leaf2" && (r.a2.is_some() || r.mu2.is_some() || r.sg2.is_some()) {
        return Err("second moment fields require leaf2".into());
    }
    if r.a1.is_some() != (r.ty == "claim2") {
        return Err("A1 belongs to claim2".into());
    }
    Ok(())
}

fn do_record_m(r: &Rec, qinfos: &HashMap<(i64, String, i64, Vec<i64>), Result<Arc<QInfo>, String>>, md: Mode) -> Item {
    let res = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| -> Result<Item, String> {
        fields_ok(r)?;
        match r.ty.as_str() {
            "leaf" | "leaf2" => {
                let cell = cell_of(r)?;
                let pat = pat_of(r)?;
                let range = *need(&r.range, "range")?;
                let l2 = if r.ty == "leaf2" {
                    Some((*need(&r.a2, "a2")?, *need(&r.mu2, "mu2")?, *need(&r.sg2, "sg2")?))
                } else {
                    if r.a2.is_some() || r.mu2.is_some() || r.sg2.is_some() {
                        return Err("level-2 fields in a leaf record".into());
                    }
                    None
                };
                let cert = Cert {
                    range,
                    den: *need(&r.den, "den")?,
                    lden: *need(&r.lden, "lden")?,
                    lam: need(&r.lam, "lam")?,
                    kap: r.kap.as_ref(),
                    nu: *need(&r.nu, "nu")?,
                    x: need(&r.x, "x")?,
                    l2,
                };
                let key = format!("{}{}", cell.key(), pat.key());
                let a2 = l2.map(|x| (x.0[0], x.0[1]));
                let fastb = if md != Mode::Exact { fast::check_leaf_fast(&cell, &pat, &cert) } else { None };
                if md == Mode::Fast {
                    if let Some((_, w)) = fastb {
                        FASTSTAT[0].fetch_add(1, AO::Relaxed);
                        return Ok(Item::Leaf { key, range: (range[0], range[1]), a2, bound: fast_key(w, cert.lden), fast: true });
                    }
                    FASTSTAT[1].fetch_add(1, AO::Relaxed);
                }
                let ex = check_leaf(&cell, &pat, &cert);
                if md == Mode::Both {
                    FASTSTAT[if fastb.is_some() { 0 } else { 1 }].fetch_add(1, AO::Relaxed);
                    both_compare(&format!("{} {}", r.ty, key), fastb, &ex, cert.lden);
                }
                let b = ex?;
                Ok(Item::Leaf { key, range: (range[0], range[1]), a2, bound: b.to_f64(), fast: false })
            }
            "split" => {
                let cell = cell_of(r)?;
                let pat = pat_of(r)?;
                Ok(Item::Split { key: format!("{}{}", cell.key(), pat.key()), by: need(&r.by, "by")?.clone() })
            }
            "qleaf" | "qsplit" => {
                let q = need(&r.q, "Q")?;
                let qi = match qinfos.get(&(r.t, r.case.clone(), r.l, q.clone())) {
                    Some(Ok(qi)) => qi.clone(),
                    Some(Err(e)) => return Err(e.clone()),
                    None => return Err("internal: Q not prepared".into()),
                };
                let pat = qpat_of(r)?;
                let key = format!("{}{}", qi.key(), pat.key());
                if r.ty == "qsplit" {
                    return Ok(Item::QSplit { key, by: need(&r.by, "by")?.clone() });
                }
                let cert = QCert {
                    den: *need(&r.den, "den")?,
                    lden: *need(&r.lden, "lden")?,
                    lam: need(&r.lam, "lam")?,
                    kap: r.kap.as_ref(),
                    nu: *need(&r.nu, "nu")?,
                    x: need(&r.x, "x")?,
                };
                let fastb = if md != Mode::Exact { fast::check_qleaf_fast(&qi, &pat, &cert) } else { None };
                if md == Mode::Fast {
                    if let Some((_, w)) = fastb {
                        FASTSTAT[0].fetch_add(1, AO::Relaxed);
                        return Ok(Item::QLeaf { key, bound: fast_key(w, cert.lden), fast: true });
                    }
                    FASTSTAT[1].fetch_add(1, AO::Relaxed);
                }
                let ex = check_qleaf(&qi, &pat, &cert);
                if md == Mode::Both {
                    FASTSTAT[if fastb.is_some() { 0 } else { 1 }].fetch_add(1, AO::Relaxed);
                    both_compare(&format!("{} {}", r.ty, key), fastb, &ex, cert.lden);
                }
                let b = ex?;
                Ok(Item::QLeaf { key, bound: b.to_f64(), fast: false })
            }
            "claim" | "claim2" | "qclaim" => Ok(Item::Claim(r.clone())),
            other => Err(format!("unknown record type {}", other)),
        }
    }));
    match res {
        Ok(Ok(it)) => it,
        Ok(Err(e)) => match r.ty.as_str() {
            "leaf" | "leaf2" | "qleaf" => Item::Fail(e),
            _ => Item::BadRecord(e),
        },
        Err(p) => {
            let msg = p.downcast_ref::<String>().cloned().or_else(|| p.downcast_ref::<&str>().map(|s| s.to_string())).unwrap_or_else(|| "panic".into());
            match r.ty.as_str() {
                "leaf" | "leaf2" | "qleaf" => Item::Fail(format!("internal: {}", msg)),
                _ => Item::BadRecord(format!("internal: {}", msg)),
            }
        }
    }
}

fn ranges_of(b: &Bits, base: i64) -> String {
    let mut out: Vec<String> = Vec::new();
    let mut i = 0;
    while i < b.n {
        if b.get(i) {
            let s = i;
            while i + 1 < b.n && b.get(i + 1) {
                i += 1;
            }
            out.push(if s == i { format!("{}", base + s as i64) } else { format!("{}..{}", base + s as i64, base + i as i64) });
        }
        i += 1;
    }
    out.join(",")
}

fn process_group(files: &[PathBuf], claim_lines: &[String], report: Option<&(Cell, i64)>, m_glob: Option<f64>) -> Out {
    let mut out = Out::default();
    // (source, text of the line)
    let mut lines: Vec<(String, String)> = Vec::new();
    for f in files {
        match read_text(f) {
            Ok(s) => {
                let name = f.file_name().unwrap().to_string_lossy().to_string();
                for (i, l) in s.lines().enumerate() {
                    if !l.trim().is_empty() {
                        lines.push((format!("{}:{}", name, i + 1), l.to_string()));
                    }
                }
            }
            Err(e) => {
                out.bad_records += 1;
                out.msgs.push(format!("BAD FILE {}", e));
            }
        }
    }
    for (i, l) in claim_lines.iter().enumerate() {
        lines.push((format!("claims:{}", i + 1), l.clone()));
    }
    let recs: Vec<(String, Result<Rec, String>)> =
        lines.into_par_iter().map(|(src, l)| (src, parse_line(&l))).collect();
    // leaf mode: prepare each Q once
    let mut qkeys: Vec<(i64, String, i64, Vec<i64>)> = Vec::new();
    {
        let mut seen = std::collections::HashSet::new();
        for (_, r) in &recs {
            if let Ok(r) = r {
                if let Some(q) = &r.q {
                    let k = (r.t, r.case.clone(), r.l, q.clone());
                    if seen.insert(k.clone()) {
                        qkeys.push(k);
                    }
                }
            }
        }
    }
    let qinfos: HashMap<(i64, String, i64, Vec<i64>), Result<Arc<QInfo>, String>> = qkeys
        .into_par_iter()
        .map(|k| {
            let r = std::panic::catch_unwind(|| QInfo::new(k.0, &k.1, k.2, &k.3));
            let v = match r {
                Ok(Ok(q)) => Ok(Arc::new(q)),
                Ok(Err(e)) => Err(e),
                Err(_) => Err("internal error while preparing Q".to_string()),
            };
            (k, v)
        })
        .collect();
    let items: Vec<(String, Item)> = recs
        .par_iter()
        .map(|(src, r)| match r {
            Ok(r) => {
                let it = do_record(r, &qinfos);
                (src.clone(), it)
            }
            Err(e) => (src.clone(), Item::BadRecord(format!("unreadable record: {}", e))),
        })
        .collect();
    // The printed "least negative proved bound" is the exact one.  m: the largest exact bound known (earlier
    // groups and the exact-path records of this group).  Records accepted by the fast path are taken by
    // decreasing key (fast_key >= what the exact path would print) and recomputed exactly while the key exceeds
    // m; a record that is not recomputed has key <= m, so it cannot raise the maximum.  The final maximum is
    // therefore the one the exact checker prints.
    let mut m: Option<f64> = m_glob;
    let mut fast_items: Vec<(f64, usize)> = Vec::new();
    for (i, (_, it)) in items.iter().enumerate() {
        match it {
            Item::Leaf { bound, fast, .. } | Item::QLeaf { bound, fast, .. } => {
                if *fast {
                    fast_items.push((*bound, i));
                } else {
                    m = Some(m.map_or(*bound, |x: f64| x.max(*bound)));
                }
            }
            _ => {}
        }
    }
    fast_items.sort_by(|a, b| b.0.total_cmp(&a.0));
    for (key, i) in fast_items {
        if let Some(mv) = m {
            if key <= mv {
                break;
            }
        }
        let e = match &recs[i].1 {
            Ok(r) => match do_record_m(r, &qinfos, Mode::Exact) {
                Item::Leaf { bound, .. } | Item::QLeaf { bound, .. } => Some(bound),
                _ => None,
            },
            Err(_) => None,
        };
        match e {
            Some(e) => {
                m = Some(m.map_or(e, |x: f64| x.max(e)));
                out.worst = Some(out.worst.map_or(e, |x: f64| x.max(e)));
            }
            None => {
                // cannot happen if fast.rs keeps its contract; then the run must not pass
                out.bad_records += 1;
                out.msgs.push(format!("INTERNAL: {}: a record accepted by the fast path was refused by the exact function", recs[i].0));
            }
        }
    }
    drop(recs);
    let mut db = Db::default();
    let mut qdb = QDb::default();
    let mut claims: Vec<(String, Rec)> = Vec::new();
    for (src, it) in items {
        match it {
            Item::Leaf { key, range, a2, bound, fast } => {
                out.leaves[0] += 1;
                if !fast {
                    out.worst = Some(out.worst.map_or(bound, |x: f64| x.max(bound)));
                }
                match a2 {
                    None => db.leaves.entry(key).or_default().push(range),
                    Some(a2) => db.leaves2.entry(key).or_default().push((range.0, a2.0, a2.1)),
                }
            }
            Item::QLeaf { key, bound, fast } => {
                out.leaves[0] += 1;
                if !fast {
                    out.worst = Some(out.worst.map_or(bound, |x: f64| x.max(bound)));
                }
                qdb.leaves.insert(key);
            }
            Item::Split { key, by } => {
                out.splits += 1;
                db.splits.entry(key).or_default().push(by);
            }
            Item::QSplit { key, by } => {
                out.splits += 1;
                qdb.splits.entry(key).or_default().push(by);
            }
            Item::Claim(r) => claims.push((src, r)),
            Item::Fail(e) => {
                out.leaves[0] += 1;
                out.leaves[1] += 1;
                out.msgs.push(format!("FAIL {}: {}", src, e));
            }
            Item::BadRecord(e) => {
                out.bad_records += 1;
                out.msgs.push(format!("BAD RECORD {}: {}", src, e));
            }
        }
    }
    if let Some((cell, a1)) = report {
        // diagnostics only, no verdict: per parity class, the A2 on which every initial pattern is excluded
        match a2_range(cell, *a1) {
            Err(e) => {
                out.report_failed = true;
                println!("ERROR: admissible A_2 for A1 = {}: {}", a1, e);
            }
            Ok(None) => println!("no admissible A2"),
            Ok(Some(span)) => {
                let (lo, hi) = (span.lo, span.hi);
                println!("admissible A2 for A1 = {}: {}..{}", a1, lo, hi);
                for e in 0..2u8 {
                    for o in 0..2u8 {
                        let mut cv = Cover::new(cell, &db, span, Some(*a1));
                        let mut all = Bits::all(span.len());
                        for p in initial_patterns(cell).into_iter().filter(|p| p.cls == [e, o]) {
                            let b = cv.cover(&p);
                            all.and(&b);
                        }
                        let mut miss = Bits::none(all.n);
                        for i in 0..all.n {
                            if !all.get(i) {
                                miss.set(i);
                            }
                        }
                        println!("class [{}, {}]: excluded {} of {}; open: {}", e, o, all.count(), all.n, ranges_of(&miss, lo));
                        for n in cv.notes.iter().take(5) {
                            println!("  NOTE {}", trunc(n));
                        }
                    }
                }
            }
        }
    }
    let results: Vec<Out> = claims
        .par_iter()
        .map(|(src, r)| {
            let mut o = Out::default();
            match r.ty.as_str() {
                "claim" => {
                    o.claims[0] += 1;
                    let res = (|| -> Result<(), String> {
                        let cell = cell_of(r)?;
                        let range = *need(&r.range, "range")?;
                        let mut cv = Cover::new(&cell, &db, ClaimRange::new(range[0], range[1])?, None);
                        let mut bad: Vec<String> = Vec::new();
                        let detail = std::env::var_os("CERTCHECK_DETAIL").is_some();
                        let mut open_by_class: BTreeMap<(i64, [u8; 2]), ()> = BTreeMap::new();
                        for p in initial_patterns(&cell) {
                            let b = cv.cover(&p);
                            if detail {
                                for i in 0..b.n {
                                    if !b.get(i) {
                                        open_by_class.insert((range[0] + i as i64, p.cls), ());
                                    }
                                }
                            }
                            if !b.full() {
                                let mut miss = Bits::all(b.n);
                                for i in 0..b.n {
                                    if b.get(i) {
                                        miss.w[i / 64] &= !(1u64 << (i % 64));
                                    }
                                }
                                if bad.len() < 3 {
                                    bad.push(format!("class {:?} counts {:?} open at A1 = {}", p.cls, p.counts, ranges_of(&miss, range[0])));
                                }
                                if bad.len() == 1 {
                                    let i = (0..b.n).find(|i| !b.get(*i)).unwrap();
                                    let mut lines = Vec::new();
                                    cv.why(&p, i, 0, &mut lines);
                                    for line in lines {
                                        o.msgs.push(format!("  PATH (A1 = {}) {}", range[0] + i as i64, line));
                                    }
                                }
                            }
                        }
                        o.visited += cv.visited;
                        for n in cv.notes.iter().take(5) {
                            o.msgs.push(format!("NOTE {}: {}", src, trunc(n)));
                        }
                        // with CERTCHECK_DETAIL: one line per (A1, class) that has an open initial pattern
                        for ((a1, cls), _) in &open_by_class {
                            o.msgs.push(format!("OPEN t={} {} L={} mask={} A1={} class=({}, {})", cell.t, cell.case, cell.l, cell.mask, a1, cls[0], cls[1]));
                        }
                        if bad.is_empty() {
                            o.table.push(format!("  t={} {} L={} excluded: mask {} A1 {}..{}", cell.t, cell.case, cell.l, cell.mask, range[0], range[1]));
                            Ok(())
                        } else {
                            Err(bad.join("; "))
                        }
                    })();
                    if let Err(e) = res {
                        o.claims[1] += 1;
                        o.msgs.push(format!("UNCOVERED {} claim t={} {} L={} mask={:?} range={:?}: {}", src, r.t, r.case, r.l, r.mask, r.range, e));
                    }
                }
                "claim2" => {
                    o.claims2[0] += 1;
                    let res = (|| -> Result<(), String> {
                        let cell = cell_of(r)?;
                        // fields as written by gen/collect_l2.py: "A1", and "range" for A2
                        let a1 = *need(&r.a1, "A1")?;
                        let a2 = *need(&r.range, "range")?;
                        if r.a2.is_some() {
                            return Err("field a2 in a level-2 claim (its range of A2 is the field range)".into());
                        }
                        let mut cv = Cover::new(&cell, &db, ClaimRange::new(a2[0], a2[1])?, Some(a1));
                        let mut bad: Vec<String> = Vec::new();
                        for p in initial_patterns(&cell) {
                            let b = cv.cover(&p);
                            if !b.full() && bad.len() < 3 {
                                bad.push(format!("class {:?} counts {:?}: {} of {} values of A2 covered", p.cls, p.counts, b.count(), b.n));
                            }
                        }
                        o.visited += cv.visited;
                        for n in cv.notes.iter().take(5) {
                            o.msgs.push(format!("NOTE {}: {}", src, trunc(n)));
                        }
                        if bad.is_empty() {
                            // the admissible A_2 range must be readable now, so that this group fails (and the
                            // failure is saved with it), not only the report at the end of the run
                            if let Err(e) = rootmode::a2_range(&cell, a1) {
                                o.report_failed = true;
                                o.msgs.push(format!("ERROR {}: admissible A_2: {}", src, trunc(&e)));
                            }
                            o.l2.push((r.t, r.case.clone(), r.l, cell.mask as i64, a1, a2[0], a2[1]));
                            Ok(())
                        } else {
                            Err(bad.join("; "))
                        }
                    })();
                    if let Err(e) = res {
                        o.claims2[1] += 1;
                        o.msgs.push(format!("UNCOVERED {} claim2 t={} {} L={} mask={:?} A1={:?} a2={:?}: {}", src, r.t, r.case, r.l, r.mask, r.a1, r.range, e));
                    }
                }
                _ => {
                    o.qclaims[0] += 1;
                    let res = (|| -> Result<(), String> {
                        let q = need(&r.q, "Q")?;
                        let qi = match qinfos.get(&(r.t, r.case.clone(), r.l, q.clone())) {
                            Some(Ok(qi)) => qi.clone(),
                            Some(Err(e)) => return Err(e.clone()),
                            None => return Err("internal: Q not prepared".into()),
                        };
                        let mut memo = HashMap::new();
                        let mut notes = Vec::new();
                        let ok = qcover(&qi, &qi.initial(), &qdb, &mut memo, &mut notes);
                        o.visited += memo.len();
                        for n in notes.iter().take(5) {
                            o.msgs.push(format!("NOTE {}: {}", src, trunc(n)));
                        }
                        if ok {
                            Ok(())
                        } else {
                            Err("not covered".into())
                        }
                    })();
                    if let Err(e) = res {
                        o.qclaims[1] += 1;
                        o.msgs.push(format!("UNCOVERED {} leaf claim t={} {} L={} Q={:?}: {}", src, r.t, r.case, r.l, r.q, e));
                    }
                }
            }
            o
        })
        .collect();
    for o in results {
        out.add(o);
    }
    // one table line per cell, its claims joined (the layout of recheck.py, so that the two tables can be compared as text)
    let mut joined: Vec<String> = Vec::new();
    for l in std::mem::take(&mut out.table) {
        let merged = match (l.split_once(" excluded: "), joined.last_mut()) {
            (Some((head, tail)), Some(last)) if last.starts_with(head) && last[head.len()..].starts_with(" excluded: ") && !l.contains("level 2") => {
                last.push_str(", ");
                last.push_str(tail);
                true
            }
            _ => false,
        };
        if !merged {
            joined.push(l);
        }
    }
    out.table = joined;
    out
}

/// (t, case, L, mask) of a root-mode file name  root_|fb_|l2_ t<T>_<case>_L<L>_m<mask>_...
fn cell_of_name(b: &str) -> Option<(i64, String, i64, i64)> {
    let rest = b.strip_prefix("root_").or_else(|| b.strip_prefix("fb_")).or_else(|| b.strip_prefix("l2_"))?;
    let mut it = rest.split('_');
    let t: i64 = it.next()?.strip_prefix('t')?.parse().ok()?;
    let case = it.next()?.to_string();
    if !["A0", "A1", "B0", "B1"].contains(&case.as_str()) {
        return None;
    }
    let l: i64 = it.next()?.strip_prefix('L')?.parse().ok()?;
    let m: i64 = it.next()?.strip_prefix('m')?.parse().ok()?;
    it.next()?;
    Some((t, case, l, m))
}

fn selftest() -> bool {
    let tab = table::table();
    println!("table: {} auxiliary polynomials verified (monic, irreducible, all roots real, simple, in (0, 4))", tab.polys.len());
    for p in &tab.polys {
        let par: Vec<String> = p.val.iter().map(|v| if v.is_even() { "even".to_string() } else { "odd".to_string() }).collect();
        println!("  {:4} degree {}  q(0..4) = {:?}  parity {}", p.name, p.deg, p.val.iter().map(|v| v.to_string()).collect::<Vec<_>>(), par.join(","));
    }
    let lg = table::logs();
    let (lo, hi) = lg.ln2_bounds();
    let gap = rug::Integer::from(&hi - &lo);
    println!("ln 2: upper - lower bound = {} * 2^-{}", gap, num::P);
    let mut ok = gap >= 0 && gap < 1000;
    // ln(a/b) + ln(b/a) >= 0 and tiny, for a few pairs
    for (a, b) in [(3i64, 2i64), (1, 1), (7, 1000000007), (123456789, 1), (5, 4)] {
        let u1 = lg.ln_ub_scaled(&rug::Integer::from(a), &rug::Integer::from(b));
        let u2 = lg.ln_ub_scaled(&rug::Integer::from(b), &rug::Integer::from(a));
        let s = rug::Integer::from(&u1 + &u2);
        let fl = (a as f64 / b as f64).ln();
        let approx = rug::Rational::from((u1.clone(), rug::Integer::from(1) << num::P)).to_f64();
        println!("ln({}/{}) <= {:.15}  (float {:.15}); ub(x) + ub(1/x) = {} * 2^-{}", a, b, approx, fl, s, num::P);
        ok &= s >= 0 && s < 100000 && (approx - fl).abs() < 1e-12;
    }
    ok
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    if args.is_empty() {
        eprintln!("usage: certcheck DIR [NPROC] | certcheck --files F [F ...] | certcheck --l2-report T CASE L MASK A1 F [F ...] | certcheck --selftest");
        std::process::exit(2);
    }
    std::panic::set_hook(Box::new(|_| {}));
    // refuse an unknown CERTCHECK_MODE before any work, and say which mode runs
    eprintln!("certcheck-fast: CERTCHECK_MODE={}", num::mode_name(num::cc_mode()));
    if args[0] == "--selftest" {
        if args.len() > 1 {
            eprintln!("certcheck --selftest takes no argument: {:?}", &args[1..]);
            std::process::exit(2);
        }
        let ok = std::panic::catch_unwind(selftest).unwrap_or(false);
        println!("RESULT: {}", if ok { "self-test passed" } else { "SELF-TEST FAILED" });
        std::process::exit(if ok { 0 } else { 1 });
    }
    let t0 = std::time::Instant::now();
    let mut groups: BTreeMap<String, (Vec<PathBuf>, Vec<String>)> = BTreeMap::new();
    let mut orphan: Vec<String> = Vec::new();
    let mut nproc = 0usize;
    let mut report: Option<(Cell, i64)> = None;
    // entries of the folder that are not certificate files: named in the output, never read
    let mut ignored: Vec<String> = Vec::new();
    // subfolders could hold certificates: the run fails instead of passing without them
    let mut subfolders: Vec<String> = Vec::new();
    if args[0] == "--files" {
        groups.insert("files".into(), (args[1..].iter().map(PathBuf::from).collect(), Vec::new()));
    } else if args[0] == "--l2-report" {
        // certcheck --l2-report T CASE L MASK A1 FILE...   (diagnostics: what the level-2 certificates of the files exclude)
        if args.len() < 7 {
            eprintln!("usage: certcheck --l2-report T CASE L MASK A1 FILE [FILE ...]");
            std::process::exit(2);
        }
        // an argument that is not an integer is an error, not -1
        let num = |i: usize| -> i64 {
            args[i].parse().unwrap_or_else(|_| {
                eprintln!("certcheck --l2-report: argument {} is not an integer: {}", i, args[i]);
                std::process::exit(2)
            })
        };
        match Cell::new(num(1), &args[2], num(3), num(4)) {
            Ok(c) => report = Some((c, num(5))),
            Err(e) => {
                eprintln!("{}", e);
                std::process::exit(2);
            }
        }
        groups.insert("files".into(), (args[6..].iter().map(PathBuf::from).collect(), Vec::new()));
    } else {
        let dir = PathBuf::from(&args[0]);
        // a second folder (or any other extra argument) would be ignored and its files never checked
        if args.len() > 2 {
            eprintln!("certcheck: unexpected argument(s) after NPROC: {:?}", &args[2..]);
            std::process::exit(2);
        }
        if args.len() > 1 {
            nproc = args[1].parse().unwrap_or_else(|_| {
                eprintln!("certcheck: NPROC is not a number: {}", args[1]);
                std::process::exit(2)
            });
        }
        let mut names: Vec<PathBuf> = match std::fs::read_dir(&dir) {
            // an entry that cannot be read is an error, not a file that is not there
            Ok(rd) => rd
                .map(|e| match e {
                    Ok(e) => e.path(),
                    Err(e) => {
                        eprintln!("{}: {}", dir.display(), e);
                        std::process::exit(2)
                    }
                })
                .collect(),
            Err(e) => {
                eprintln!("{}: {}", dir.display(), e);
                std::process::exit(2);
            }
        };
        names.sort();
        let mut claims: BTreeMap<String, Vec<String>> = BTreeMap::new();
        for p in names {
            let b = p.file_name().unwrap().to_string_lossy().to_string();
            // a name with a control character (a newline) could print lines that look like the checker's own
            if b.chars().any(|c| c.is_control()) {
                eprintln!("certcheck: a file name has a control character: {:?}", b);
                std::process::exit(2);
            }
            if p.is_dir() {
                subfolders.push(b);
                continue;
            }
            if !(b.ends_with(".jsonl") || b.ends_with(".jsonl.gz")) {
                ignored.push(b);
                continue;
            }
            if let Some((t, case, l, m)) = cell_of_name(&b) {
                groups.entry(format!("cell {} {} {} {}", t, case, l, m)).or_default().0.push(p);
            } else if b.starts_with("claims") {
                match read_text(&p) {
                    Ok(s) => {
                        for line in s.lines() {
                            if line.trim().is_empty() {
                                continue;
                            }
                            // only the four cell fields are read here; the record itself is checked in its group
                            let key = match serde_json::from_str::<serde_json::Value>(line) {
                                Ok(v) => format!(
                                    "cell {} {} {} {}",
                                    v["t"].as_i64().unwrap_or(-1),
                                    v["case"].as_str().unwrap_or("?"),
                                    v["L"].as_i64().unwrap_or(-1),
                                    v["mask"].as_i64().unwrap_or(-1)
                                ),
                                Err(_) => "cell unreadable".to_string(),
                            };
                            claims.entry(key).or_default().push(line.to_string());
                        }
                    }
                    Err(e) => orphan.push(e),
                }
            } else {
                // two file names that read the same once made printable (not UTF-8) must not replace each other
                if groups.insert(format!("file {}", b), (vec![p], Vec::new())).is_some() {
                    eprintln!("certcheck: two files have the group name {:?}; one would not be checked", b);
                    std::process::exit(2);
                }
            }
        }
        for (k, v) in claims {
            match groups.get_mut(&k) {
                Some(g) => g.1 = v,
                None => orphan.push(format!("{} ({} claims)", k, v.len())),
            }
        }
    }
    if nproc > 4096 {
        eprintln!("certcheck: NPROC {} is too large (at most 4096)", nproc);
        std::process::exit(2);
    }
    let pool = if nproc > 0 {
        rayon::ThreadPoolBuilder::new().num_threads(nproc).stack_size(64 << 20).build_global()
    } else {
        rayon::ThreadPoolBuilder::new().stack_size(64 << 20).build_global()
    };
    if let Err(e) = pool {
        eprintln!("certcheck: cannot start the worker threads: {}", e);
        std::process::exit(2);
    }
    // the table is verified before anything is checked
    if std::panic::catch_unwind(|| {
        table::table();
        table::logs();
    })
    .is_err()
    {
        println!("RESULT: FAILED (the table of auxiliary polynomials did not verify)");
        std::process::exit(1);
    }
    // For the test-run driver (cluster/ops/test.sh --certs): CERTCHECK_SKIP names groups already done in an
    // earlier part of the run (one per line), CERTCHECK_WORST_START is the least negative bound found there.
    // CERTCHECK_PROGRESS=1 writes one JSON line per group to stderr.  CERTCHECK_SKIP leaves groups unchecked,
    // so a run that skipped any group never prints "all certificates passed" (see RESULT below).
    let mut skipped = 0usize;
    if let Ok(p) = std::env::var("CERTCHECK_SKIP") {
        match std::fs::read_to_string(&p) {
            Ok(s) => {
                for name in s.lines() {
                    if name.trim().is_empty() {
                        continue;
                    }
                    if groups.remove(name.trim()).is_some() {
                        skipped += 1;
                    } else {
                        eprintln!("CERTCHECK_SKIP {}: no such group: {}", p, name.trim());
                    }
                }
            }
            Err(e) => {
                eprintln!("CERTCHECK_SKIP {}: {}", p, e);
                std::process::exit(2);
            }
        }
    }
    let progress = std::env::var_os("CERTCHECK_PROGRESS").is_some();
    let mut tot = Out::default();
    let mut carried: Option<String> = None;
    if let Ok(w) = std::env::var("CERTCHECK_WORST_START") {
        match w.trim().parse::<f64>() {
            // a proved bound is at most 0 (a strict multiplier admits exactly 0, and recorded runs print 0e0); a
            // carried value above 0 would stop the exact recheck of every fast-accepted record, so it is refused
            Ok(v) if v.is_finite() && v <= 0.0 => {
                tot.worst = Some(v);
                carried = Some(w.trim().to_string());
            }
            _ => {
                eprintln!("CERTCHECK_WORST_START: not a number that is 0 or less: {}", w);
                std::process::exit(2);
            }
        }
    }
    let ng = groups.len();
    if progress {
        let list: Vec<serde_json::Value> = groups
            .iter()
            .map(|(name, (files, cl))| {
                let bytes: u64 = files.iter().map(|f| std::fs::metadata(f).map(|m| m.len()).unwrap_or(0)).sum();
                serde_json::json!({"name": name, "files": files.len(), "bytes": bytes, "claims": cl.len()})
            })
            .collect();
        eprintln!("CERTCHECK_GROUPS {}", serde_json::json!({"groups": list, "threads": rayon::current_num_threads()}));
    }
    // number of messages printed per group (diagnostics; the verdict does not depend on it)
    let max_msgs: usize = std::env::var("CERTCHECK_MSGS").ok().and_then(|v| v.parse().ok()).unwrap_or(40);
    for (name, (files, cl)) in &groups {
        let tg = std::time::Instant::now();
        let o = process_group(files, cl, report.as_ref(), tot.worst);
        if o.failed() {
            println!("GROUP FAILED {}", name);
        }
        for m in o.msgs.iter().take(max_msgs) {
            println!("{}", m);
        }
        if o.msgs.len() > max_msgs {
            println!("... {} more messages in this group (set CERTCHECK_MSGS=N to see more)", o.msgs.len() - max_msgs);
        }
        let line = progress.then(|| {
            serde_json::json!({
                "name": name, "failed": o.failed(), "certs": o.leaves[0], "certs_failed": o.leaves[1],
                "claims": o.claims[0] + o.claims2[0], "claims_uncovered": o.claims[1] + o.claims2[1],
                "claims2": o.claims2[0], "leaf_claims": o.qclaims[0], "leaf_claims_uncovered": o.qclaims[1],
                "splits": o.splits, "bad_records": o.bad_records, "messages": o.msgs.len(),
                "sec": (tg.elapsed().as_secs_f64() * 1000.0).round() / 1000.0,
            })
        });
        tot.add(o);
        if let Some(mut line) = line {
            // the least negative bound over this group and every group before it (exact, see process_group)
            line["worst_so_far"] = tot.worst.map_or(serde_json::Value::Null, |w| serde_json::Value::String(format!("{:e}", w)));
            eprintln!("CERTCHECK_GROUP {}", line);
        }
    }
    // level 2, per (cell, mask, A1): the admissible A2 and those that the checked claims leave open (section 13).
    // The line has the layout of the Python checker, so that the two tables can be compared as text.
    let mut table = tot.table.clone();
    let mut l2line: Option<String> = None;
    if !tot.l2.is_empty() {
        let mut per: BTreeMap<(i64, String, i64, i64, i64), Vec<(i64, i64)>> = BTreeMap::new();
        for (t, case, l, mask, a1, lo, hi) in &tot.l2 {
            per.entry((*t, case.clone(), *l, *mask, *a1)).or_default().push((*lo, *hi));
        }
        let (mut closed, mut adm, mut open) = (0usize, 0usize, 0usize);
        for ((t, case, l, mask, a1), runs) in &per {
            let cell = match rootmode::Cell::new(*t, case, *l, *mask) {
                Ok(c) => c,
                Err(_) => continue,
            };
            let mut left: Vec<String> = Vec::new();
            match rootmode::a2_range(&cell, *a1) {
                Err(e) => {
                    tot.report_failed = true;
                    table.push(format!("ERROR: t={} {} L={} mask={} A1={}: admissible A_2: {}", t, case, l, mask, a1, e));
                    continue;
                }
                Ok(Some(span)) => {
                    let (lo, hi) = (span.lo, span.hi);
                    for i in 0..span.len() {
                        let v = lo + i as i64;
                        adm += 1;
                        if !runs.iter().any(|(a, b)| *a <= v && v <= *b) {
                            left.push(v.to_string());
                        }
                    }
                    table.push(format!(
                        "  t={} {} L={} mask={} A1={}: admissible A_2 {}..{} ({} values), open A_2: {}",
                        t,
                        case,
                        l,
                        mask,
                        a1,
                        lo,
                        hi,
                        span.len(),
                        if left.is_empty() { "none".to_string() } else { left.join(",") }
                    ));
                }
                Ok(None) => table.push(format!("  t={} {} L={} mask={} A1={}: no admissible A_2", t, case, l, mask, a1)),
            }
            open += left.len();
            if left.is_empty() {
                closed += 1;
            }
        }
        l2line = Some(format!("level 2: {} (cell, mask, A_1) with checked claims; {} closed completely; (A_1, A_2) pairs {} admissible, {} left open", per.len(), closed, adm, open));
    }
    table.sort();
    for l in &table {
        println!("{}", l);
    }
    // "root claims" counts the claims of both levels, as recheck.py does
    println!(
        "groups {}; certificates: {} checked, {} failed; root claims: {} checked, {} uncovered; leaf claims: {} checked, {} uncovered",
        ng,
        tot.leaves[0],
        tot.leaves[1],
        tot.claims[0] + tot.claims2[0],
        tot.claims[1] + tot.claims2[1],
        tot.qclaims[0],
        tot.qclaims[1]
    );
    if tot.report_failed {
        println!("Level-2 report incomplete");
    } else if let Some(l) = &l2line {
        println!("{}", l);
    }
    println!(
        "of the root claims, level-2 claims: {} checked, {} uncovered; split records: {}; unusable records: {}; patterns visited by the claims: {}",
        tot.claims2[0], tot.claims2[1], tot.splits, tot.bad_records, tot.visited
    );
    if let Some(w) = &carried {
        println!("NOTE: the bound below starts from CERTCHECK_WORST_START={}, which was carried from an earlier part of the run and not recomputed here", w);
    }
    println!(
        "least negative proved bound: {};  wall {:.1} s on {} threads",
        tot.worst.map_or("None".to_string(), |w| format!("{:e}", w)),
        t0.elapsed().as_secs_f64(),
        rayon::current_num_threads()
    );
    eprintln!(
        "fast path: {} accepted, {} left to the exact function; disagreements (CERTCHECK_MODE=both): {}; largest fast-exact gap (scaled by lden): {:e}",
        FASTSTAT[0].load(AO::Relaxed),
        FASTSTAT[1].load(AO::Relaxed),
        FASTSTAT[2].load(AO::Relaxed) + num::FASTBUGS.load(AO::Relaxed),
        f64::from_bits(FASTGAP.load(AO::Relaxed))
    );
    let mut rc = tot.failed();
    if !orphan.is_empty() {
        rc = true;
        println!("CLAIMS WITHOUT CERTIFICATE FILES: {:?}", &orphan[..orphan.len().min(5)]);
    }
    // a run that read no certificate and no claim has proved nothing (an empty file or folder), unless every
    // group was left out by CERTCHECK_SKIP
    let nothing = tot.leaves[0] + tot.claims[0] + tot.claims2[0] + tot.qclaims[0] == 0;
    if nothing && skipped == 0 {
        rc = true;
        println!("NOTHING CHECKED: no certificate and no claim was read");
    }
    if skipped > 0 {
        println!("SKIPPED: {} groups named in CERTCHECK_SKIP were not checked in this run", skipped);
    }
    if !subfolders.is_empty() {
        rc = true;
    }
    let result = if rc {
        "FAILED".to_string()
    } else if skipped > 0 && nothing {
        format!("PARTIAL: {} groups skipped (CERTCHECK_SKIP) were not checked here; no group was checked in this run", skipped)
    } else if skipped > 0 {
        format!("PARTIAL: {} groups skipped (CERTCHECK_SKIP) were not checked here; the groups that were checked passed", skipped)
    } else {
        "all certificates passed, all claims covered".to_string()
    };
    if !ignored.is_empty() {
        let names: Vec<String> = ignored.iter().take(50).map(|n| format!("{:?}", n)).collect();
        let more = if ignored.len() > 50 { format!(" ... and {} more", ignored.len() - 50) } else { String::new() };
        println!("IGNORED: {} entries are not certificate files and were not read: {}{}", ignored.len(), names.join(", "), more);
    }
    if !subfolders.is_empty() {
        rc = true;
        let names: Vec<String> = subfolders.iter().take(50).map(|n| format!("{:?}", n)).collect();
        println!("SUBFOLDERS NOT CHECKED: {} subfolders may hold certificates and were not read: {}", subfolders.len(), names.join(", "));
    }
    let note = if ignored.is_empty() || rc { String::new() } else { format!(" ({} entries not read)", ignored.len()) };
    println!("RESULT: {}{}", result, note);
    std::process::exit(if rc { 1 } else { 0 });
}

#[cfg(test)]
mod read_tests {
    use super::*;
    use std::io::Write;

    fn gz(s: &str) -> Vec<u8> {
        let mut e = flate2::write::GzEncoder::new(Vec::new(), flate2::Compression::default());
        e.write_all(s.as_bytes()).unwrap();
        e.finish().unwrap()
    }

    #[test]
    fn every_member_of_a_concatenated_gzip_file_is_read() {
        let mut bytes = gz("first\n");
        bytes.extend(gz("second\n"));
        let p = std::env::temp_dir().join(format!("certcheck-two-members-{}.gz", std::process::id()));
        std::fs::write(&p, &bytes).unwrap();
        let text = read_text(&p);
        std::fs::remove_file(&p).ok();
        assert_eq!(text.unwrap(), "first\nsecond\n");
    }
}
