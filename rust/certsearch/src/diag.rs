//! Output-only diagnostics for `certsearch one`: what happened at the cell where a run stopped.
//!
//! Off unless CERTSEARCH_DIAG is set (and not 0).  Nothing here is read by the search: it does not change
//! which solves run, which certificates are asked about, or what is written to the certificate file.  It
//! writes one sidecar file, `<OUTFILE>.diag.json`, and rewrites it atomically at every heartbeat and every
//! event, so a run that is killed still leaves the last state.
//!
//!   events    one record per empty cell without a certificate or budget stop: the key, the verdict of the
//!             judge on every candidate (full refusal text), the largest gap, and `record`, a cell record
//!             that `certsearch node` replays
//!   samples   a heartbeat every CERTSEARCH_PROGRESS solves (default 5000)
use crate::pat::*;
use serde_json::{json, Value};
use std::collections::BTreeMap;
use std::io::Write;
use std::path::PathBuf;
use std::time::Instant;

const MAX_EVENTS: usize = 20;
const MAX_SAMPLES: usize = 400;
pub const REASON_CAP: usize = 400;

pub struct Diag {
    path: PathBuf,
    every: usize,
    next: usize,
    t0: Instant,
    pub depth: usize,
    pub maxdepth: usize,
    by_depth: BTreeMap<usize, usize>,
    events: Vec<Value>,
    dropped: usize,
    samples: Vec<Value>,
    last: Value,
    fin: Value,
}

/// the diagnostics are wanted: CERTSEARCH_DIAG is set and is not "" or "0"
pub fn wanted() -> bool {
    std::env::var("CERTSEARCH_DIAG").map(|v| !v.is_empty() && v != "0").unwrap_or(false)
}

impl Diag {
    pub fn from_env(path: &str) -> Option<Diag> {
        if !wanted() {
            return None;
        }
        let every = std::env::var("CERTSEARCH_PROGRESS").ok().and_then(|v| v.parse::<usize>().ok()).filter(|&n| n > 0).unwrap_or(5000);
        Some(Diag::new(PathBuf::from(path), every))
    }
    pub fn new(path: PathBuf, every: usize) -> Diag {
        Diag {
            path,
            every,
            next: every,
            t0: Instant::now(),
            depth: 0,
            maxdepth: 0,
            by_depth: BTreeMap::new(),
            events: vec![],
            dropped: 0,
            samples: vec![],
            last: Value::Null,
            fin: Value::Null,
        }
    }
    pub fn enter(&mut self) {
        self.depth += 1;
        self.maxdepth = self.maxdepth.max(self.depth);
    }
    pub fn leave(&mut self) {
        self.depth = self.depth.saturating_sub(1);
    }
    /// one solve at the current depth
    pub fn solved(&mut self) {
        *self.by_depth.entry(self.depth).or_insert(0) += 1;
    }
    pub fn sec(&self) -> f64 {
        self.t0.elapsed().as_secs_f64()
    }
    pub fn due(&self, nsolve: usize) -> bool {
        nsolve >= self.next
    }
    pub fn depth_hist(&self) -> Value {
        Value::Object(self.by_depth.iter().map(|(d, n)| (d.to_string(), json!(n))).collect())
    }
    pub fn tick(&mut self, nsolve: usize, snap: Value) {
        self.next = nsolve + self.every;
        if self.samples.len() < MAX_SAMPLES {
            self.samples.push(snap.clone());
        }
        self.last = snap;
        self.write(false, None);
    }
    pub fn event(&mut self, ev: Value) {
        if self.events.len() < MAX_EVENTS {
            self.events.push(ev);
        } else {
            self.dropped += 1;
        }
        self.write(false, None);
    }
    pub fn finish(&mut self, result: &str, snap: Value) {
        self.fin = snap;
        self.write(true, Some(result));
    }
    fn write(&self, done: bool, result: Option<&str>) {
        let v = json!({"version": 1, "done": done, "result": result, "events": self.events, "dropped_events": self.dropped,
                       "samples": self.samples, "last": self.last, "final": self.fin, "depth_hist": self.depth_hist()});
        let tmp = PathBuf::from(format!("{}.tmp", self.path.display()));
        // a diagnostic must never stop a search: a failed write is reported (if stderr can take it) and the search goes on
        if let Err(e) = std::fs::write(&tmp, v.to_string()).and_then(|_| std::fs::rename(&tmp, &self.path)) {
            let _ = writeln!(std::io::stderr(), "certsearch: diagnostics not written to {}: {}", self.path.display(), e);
        }
    }
}

/// a reason for a refusal, cut to a length that stays readable
pub fn cap(s: &str) -> String {
    s.chars().take(REASON_CAP).collect()
}

/// The cell as `certsearch node` reads it: the pattern, its parity class and the range of A_1.
pub fn node_record(cell: &Cell, cls: (u8, u8), key: &Key, range: (i64, i64)) -> Value {
    json!({"t": cell.t, "case": cell.case, "L": cell.l, "mask": cell.mask, "cls": [cls.0, cls.1],
           "gst": key.gst, "cuts": key.cuts.iter().map(|p| p.name()).collect::<Vec<_>>(), "counts": key.counts,
           "wpos": key.wpos, "range": [range.0, range.1]})
}

/// the pattern of a record of `node_record`
pub fn key_of_record(r: &Value) -> Result<Key, String> {
    let bad = |what: &str| format!("record has no usable {}", what);
    Ok(Key {
        gst: r["gst"].as_object().ok_or_else(|| bad("gst"))?.iter().map(|(k, v)| v.as_str().map(|s| (k.clone(), s.to_string())).ok_or_else(|| bad("gst"))).collect::<Result<_, _>>()?,
        cuts: r["cuts"]
            .as_array()
            .ok_or_else(|| bad("cuts"))?
            .iter()
            .map(|p| p.as_str().and_then(crate::pts::P::parse).ok_or_else(|| bad("cuts")))
            .collect::<Result<_, _>>()?,
        counts: r["counts"].as_array().ok_or_else(|| bad("counts"))?.iter().map(|c| c.as_u64().map(|c| c as u32).ok_or_else(|| bad("counts"))).collect::<Result<_, _>>()?,
        wpos: r["wpos"].as_object().ok_or_else(|| bad("wpos"))?.iter().map(|(k, v)| v.as_u64().map(|v| (k.clone(), v as u32)).ok_or_else(|| bad("wpos"))).collect::<Result<_, _>>()?,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tmp(name: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!("certsearch_diag_{}_{}", std::process::id(), name));
        let _ = std::fs::remove_file(&d);
        d
    }

    #[test]
    fn a_record_round_trips_to_the_same_pattern() {
        let cell = Cell::new(14, "A1", 2, 0, 2).unwrap();
        for key in initial_keys(cell.t, cell.mask).into_iter().take(3) {
            let r = node_record(&cell, (1, 1), &key, (8, 8));
            assert_eq!(key_of_record(&r).unwrap(), key);
            assert_eq!(r["range"], json!([8, 8]));
            assert_eq!((r["t"].as_u64(), r["case"].as_str(), r["L"].as_i64()), (Some(14), Some("A1"), Some(2)));
        }
    }

    #[test]
    fn a_bad_record_is_an_error_not_a_panic() {
        assert!(key_of_record(&json!({})).is_err());
        assert!(key_of_record(&json!({"gst": {"c5": 1}, "cuts": [], "counts": [], "wpos": {}})).is_err());
    }

    #[test]
    fn the_sidecar_is_written_at_each_heartbeat_and_at_the_end() {
        let p = tmp("sidecar.json");
        let mut d = Diag::new(p.clone(), 10);
        assert!(!d.due(9) && d.due(10));
        d.enter();
        d.enter();
        d.solved();
        d.tick(10, json!({"solves": 10}));
        assert!(!d.due(19) && d.due(20));
        let v: Value = serde_json::from_str(&std::fs::read_to_string(&p).unwrap()).unwrap();
        assert_eq!((v["done"].clone(), v["last"]["solves"].clone(), v["depth_hist"]["2"].clone()), (json!(false), json!(10), json!(1)));
        d.event(json!({"kind": "x"}));
        d.finish("excluded", json!({"solves": 12}));
        let v: Value = serde_json::from_str(&std::fs::read_to_string(&p).unwrap()).unwrap();
        assert_eq!((v["done"].clone(), v["result"].clone(), v["events"].as_array().unwrap().len()), (json!(true), json!("excluded"), 1));
        // the last heartbeat stays as it was; the end of the run is a record of its own
        assert_eq!((v["last"]["solves"].clone(), v["final"]["solves"].clone()), (json!(10), json!(12)));
        assert_eq!(d.maxdepth, 2);
        let _ = std::fs::remove_file(&p);
    }

    #[test]
    fn events_and_samples_are_capped() {
        let p = tmp("cap.json");
        let mut d = Diag::new(p.clone(), 1);
        for i in 0..(MAX_EVENTS + 5) {
            d.event(json!({"i": i}));
        }
        for i in 0..(MAX_SAMPLES + 5) {
            d.tick(i, json!({"i": i}));
        }
        let v: Value = serde_json::from_str(&std::fs::read_to_string(&p).unwrap()).unwrap();
        assert_eq!((v["events"].as_array().unwrap().len(), v["dropped_events"].clone()), (MAX_EVENTS, json!(5)));
        assert_eq!(v["samples"].as_array().unwrap().len(), MAX_SAMPLES);
        assert_eq!(v["last"]["i"], json!(MAX_SAMPLES + 4)); // the latest state is kept even when the list is full
        let _ = std::fs::remove_file(&p);
    }

    #[test]
    fn a_long_reason_is_cut() {
        assert_eq!(cap(&"x".repeat(1000)).len(), REASON_CAP);
        assert_eq!(cap("short"), "short");
    }
}
