//! Group-level tests: the real exact checker on small record files.
//!
//! These protect two repairs that rust/certcheck-fast/tests/edge_records.rs protects in the fast checker:
//! "undecided is not closed" (a level-2 report outside i64 is an error and fails the run) and the width limit
//! on claim ranges. Each case must be refused (exit 1). `good_control_passes` must pass, so a refusal is not
//! just a broken harness.
use serde_json::{json, Value};
use std::process::Command;

const CLASSES: [[i64; 2]; 4] = [[0, 0], [0, 1], [1, 0], [1, 1]];

fn base() -> Value {
    json!({"t": 16, "case": "B1", "L": 2, "mask": 0, "type": "leaf", "cls": [0, 0], "gst": {}, "cuts": [],
           "counts": [16], "wpos": {}, "den": 1, "lden": 1, "x": vec![0; 33], "lam": {}, "nu": [0, 0],
           "range": [5, 5]})
}
fn with(mut r: Value, k: &str, v: Value) -> Value {
    r[k] = v;
    r
}
fn good() -> Value {
    with(with(with(base(), "range", json!([65, 65])), "nu", json!([-1, 0])), "kap", json!({"0": 1}))
}
fn claim() -> Value {
    json!({"t": 16, "case": "B1", "L": 2, "mask": 0, "type": "claim", "range": [5, 5]})
}
fn all_classes(r: &Value) -> Vec<Value> {
    CLASSES.iter().map(|c| with(r.clone(), "cls", json!(c))).collect()
}

/// (exit code, stdout, stderr)
fn run(name: &str, recs: &[Value]) -> (i32, String, String) {
    let dir = std::env::temp_dir().join(format!("certcheck-exact-edge-{}-{}", std::process::id(), name));
    std::fs::create_dir_all(&dir).unwrap();
    let f = dir.join("records.jsonl");
    let text: String = recs.iter().map(|r| format!("{}\n", r)).collect();
    std::fs::write(&f, text).unwrap();
    let o = Command::new(env!("CARGO_BIN_EXE_certcheck")).arg("--files").arg(&f).output().unwrap();
    let _ = std::fs::remove_dir_all(&dir);
    (
        o.status.code().unwrap_or(-1),
        String::from_utf8_lossy(&o.stdout).into_owned(),
        String::from_utf8_lossy(&o.stderr).into_owned(),
    )
}

#[test]
fn good_control_passes() {
    // this claim is covered by empty patterns, with or without the leaves; the test
    // `a_claim_is_covered_because_of_its_leaves` shows a claim that needs them
    let mut recs = all_classes(&good());
    recs.push(with(claim(), "range", json!([65, 65])));
    let (rc, out, err) = run("good", &recs);
    assert_eq!(rc, 0, "{} {}", out, err);
    assert!(out.contains("all certificates passed"), "{}", out);
    assert!(!out.contains("UNCOVERED"), "{}", out);
}


/// 28 real records of the committed sample `analysis/root_coordinate_cuts/certs/sample_t14_L8.tgz`: the leaves and
/// splits of the cell t = 14, A0, L = 8, mask 0, for A1 = 57..59, all four classes.
const REAL: &str = include_str!("data/t14_A0_L8_m0_57_59.jsonl");

fn real_records() -> Vec<Value> {
    REAL.lines().map(|l| serde_json::from_str(l).unwrap()).collect()
}
fn real_claim() -> Value {
    json!({"type": "claim", "t": 14, "case": "A0", "L": 8, "mask": 0, "range": [57, 59]})
}

/// A claim that is covered only because of its leaves: with all four classes the run passes, and without the
/// records of one class the claim is uncovered. (The claim of `good_control_passes` is covered by empty patterns.)
#[test]
fn a_claim_is_covered_because_of_its_leaves() {
    let mut recs = real_records();
    recs.push(real_claim());
    let without: Vec<Value> = recs.iter().filter(|r| r.get("cls") != Some(&json!([1, 1]))).cloned().collect();
    assert!(without.len() < recs.len());
    let (rc, out, err) = run("real", &recs);
    assert_eq!(rc, 0, "{} {}", out, err);
    assert!(out.contains("all certificates passed"), "{}", out);
    assert!(out.contains("26 checked, 0 failed"), "{}", out);
    let (rc, out, _) = run("realdrop", &without);
    assert_eq!(rc, 1, "{}", out);
    assert!(out.contains("UNCOVERED"), "{}", out);
    assert!(!out.contains("all certificates passed"), "{}", out);
}

/// A level-2 claim for L = 2^60 has an admissible A2 range far outside i64. It used to read as "no admissible
/// A2" (closed). It must now be an error and the run must fail.
#[test]
fn huge_l_report_is_an_error_not_closed() {
    let c = json!({"t": 16, "case": "B1", "L": 1i64 << 60, "mask": 0, "type": "claim2", "A1": 0, "range": [0, 0]});
    let (rc, out, err) = run("huge", &[c]);
    assert_eq!(rc, 1, "{} {}", out, err);
    assert!(out.contains("outside i64"), "{} {}", out, err);
    assert!(out.contains("Level-2 report incomplete"), "{} {}", out, err);
    assert!(!out.contains("all certificates passed"), "{}", out);
}

/// A claim whose range is the whole of i64 has no honest width. It must be refused, not walked or wrapped,
/// for `claim` and for `claim2`.
#[test]
fn full_width_claim_range_is_refused() {
    let full = json!([i64::MIN, i64::MAX]);
    let c1 = with(claim(), "range", full.clone());
    let c2 = json!({"t": 16, "case": "B1", "L": 2, "mask": 0, "type": "claim2", "A1": 0, "range": full});
    for (name, c) in [("full1", &c1), ("full2", &c2)] {
        let (rc, out, err) = run(name, &[good(), c.clone()]);
        assert_eq!(rc, 1, "{}: {} {}", name, out, err);
        assert!(!out.contains("all certificates passed"), "{}: {}", name, out);
    }
}

/// An empty record file has proved nothing. It used to end with "all certificates passed".
#[test]
fn empty_record_file_fails() {
    let (rc, out, err) = run("empty", &[]);
    assert_eq!(rc, 1, "{} {}", out, err);
    assert!(out.contains("NOTHING CHECKED"), "{}", out);
    assert!(!out.contains("all certificates passed"), "{}", out);
}

// ---- folder mode and argument handling -------------------------------------------------------------------------

/// Runs the checker on a folder that holds `entries` (a name ending in '/' is a subfolder), with `args` after the
/// folder. Returns (exit code, stdout, stderr).
fn run_dir(name: &str, entries: &[(std::ffi::OsString, String)], args: &[&str]) -> (i32, String, String) {
    let dir = std::env::temp_dir().join(format!("certcheck-dir-{}-{}", std::process::id(), name));
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(&dir).unwrap();
    for (n, text) in entries {
        let p = dir.join(n);
        if n.to_string_lossy().ends_with('/') {
            std::fs::create_dir_all(&p).unwrap();
        } else {
            std::fs::write(&p, text).unwrap();
        }
    }
    let o = Command::new(env!("CARGO_BIN_EXE_certcheck")).arg(&dir).args(args).output().unwrap();
    let _ = std::fs::remove_dir_all(&dir);
    (
        o.status.code().unwrap_or(-1),
        String::from_utf8_lossy(&o.stdout).into_owned(),
        String::from_utf8_lossy(&o.stderr).into_owned(),
    )
}

fn lines(recs: &[Value]) -> String {
    recs.iter().map(|r| format!("{}\n", r)).collect()
}

fn good_folder() -> Vec<(std::ffi::OsString, String)> {
    let mut recs = all_classes(&good());
    recs.push(with(claim(), "range", json!([65, 65])));
    vec![("leaf_t16_B1_L2_0001.jsonl".into(), lines(&recs))]
}

#[test]
fn a_good_folder_passes() {
    let (rc, out, err) = run_dir("goodfolder", &good_folder(), &[]);
    assert_eq!(rc, 0, "{} {}", out, err);
    assert!(out.contains("all certificates passed"), "{}", out);
    assert!(!out.contains("IGNORED"), "{}", out);
}

/// `certcheck GOOD BAD` used to read only the first folder and say "all certificates passed".
#[test]
fn an_extra_argument_is_refused() {
    let (rc, out, err) = run_dir("extra", &good_folder(), &["2", "/no/such/second/folder"]);
    assert_eq!(rc, 2, "{} {}", out, err);
    assert!(err.contains("unexpected argument"), "{}", err);
    assert!(!out.contains("all certificates passed"), "{}", out);
    let (rc, out, err) = run_dir("extra2", &good_folder(), &["/no/such/second/folder"]);
    assert_eq!(rc, 2, "{} {}", out, err);
    assert!(err.contains("NPROC is not a number"), "{}", err);
}

/// Entries that are not certificate files, and subfolders, are named, never silently dropped.
#[test]
fn ignored_entries_are_named() {
    let mut e = good_folder();
    e.push(("notes.txt".into(), "x".into()));
    e.push(("hidden/".into(), String::new()));
    let (rc, out, err) = run_dir("ignored", &e, &[]);
    assert_eq!(rc, 0, "{} {}", out, err);
    assert!(out.contains("IGNORED: 2 entries"), "{}", out);
    assert!(out.contains("notes.txt") && out.contains("hidden/ (a folder)"), "{}", out);
    assert!(out.contains("(2 entries not read)"), "{}", out);
}

/// Two file names that are not UTF-8 and read the same once made printable used to replace each other, so one
/// file was never checked.
#[cfg(unix)]
#[test]
fn colliding_file_names_are_refused() {
    use std::os::unix::ffi::OsStringExt;
    let name = |b: u8| std::ffi::OsString::from_vec(vec![b'x', b, b'.', b'j', b's', b'o', b'n', b'l']);
    let e = vec![(name(0xff), lines(&all_classes(&good()))), (name(0xfe), "not json\n".to_string())];
    let (rc, out, err) = run_dir("collide", &e, &[]);
    assert_eq!(rc, 2, "{} {}", out, err);
    assert!(err.contains("two files have the group name"), "{}", err);
}

/// `--l2-report` with an argument that is not an integer used to read it as -1.
#[test]
fn l2_report_arguments_must_be_integers() {
    let f = std::env::temp_dir().join(format!("certcheck-l2arg-{}.jsonl", std::process::id()));
    std::fs::write(&f, lines(&all_classes(&good()))).unwrap();
    for bad in ["abc", "99999999999999999999"] {
        let o = Command::new(env!("CARGO_BIN_EXE_certcheck"))
            .args(["--l2-report", "16", "B1", "2", "0", bad])
            .arg(&f)
            .output()
            .unwrap();
        let (out, err) = (String::from_utf8_lossy(&o.stdout), String::from_utf8_lossy(&o.stderr));
        assert_eq!(o.status.code(), Some(2), "{}: {} {}", bad, out, err);
        assert!(err.contains("is not an integer"), "{}: {}", bad, err);
        assert!(!out.contains("all certificates passed"), "{}: {}", bad, out);
    }
    let _ = std::fs::remove_file(&f);
}

/// A record is exactly one kind of proof: fields of another kind are refused, not ignored.
#[test]
fn mixed_record_kinds_are_refused() {
    let leaf_a1 = with(good(), "A1", json!(3));
    let leaf_q = with(good(), "Q", json!([1, -2, 1]));
    let claim_a1 = with(claim(), "A1", json!(3));
    let claim_a2 = with(claim(), "a2", json!([1, 2]));
    let claim2_no_a1 = json!({"t": 16, "case": "B1", "L": 2, "mask": 0, "type": "claim2", "range": [65, 65]});
    let qleaf_mask = json!({"t": 16, "case": "B1", "L": 2, "type": "qleaf", "Q": [1, -2, 1], "mask": 0, "gst": {}, "wpos": {},
                            "den": 1, "lden": 1, "lam": {}, "nu": [0, 0], "x": []});
    for (name, r) in [("leafa1", leaf_a1), ("leafq", leaf_q), ("claima1", claim_a1), ("claima2", claim_a2),
                      ("claim2noa1", claim2_no_a1), ("qleafmask", qleaf_mask)] {
        let mut recs = all_classes(&good());
        recs.push(r.clone());
        let (rc, out, err) = run(name, &recs);
        assert_eq!(rc, 1, "{}: {} {}", name, out, err);
        assert!(!out.contains("all certificates passed"), "{}: {}", name, out);
    }
}
