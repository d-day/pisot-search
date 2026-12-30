//! Group-level tests: the real binary on small record files.
//!
//! Each case was a way for the fast path to accept, or to misreport, a record that no honest checker should
//! accept (see rust/certcheck-fast/README.md). The records are the probes of ASTRA's review, rebuilt here by
//! hand (its probe script is not committed). Each must be refused (exit 1), in the mode
//! fast and in the mode both. `good_control` must pass, so a refusal is not just a broken harness.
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
fn run<M: AsRef<std::ffi::OsStr>>(name: &str, mode: M, recs: &[Value]) -> (i32, String, String) {
    run_env(name, mode, recs, &[])
}

/// The same, with more environment variables (the values may name `@DIR`, the temporary folder, as `@DIR/x`).
fn run_env<M: AsRef<std::ffi::OsStr>>(name: &str, mode: M, recs: &[Value], env: &[(&str, &str)]) -> (i32, String, String) {
    let dir = std::env::temp_dir().join(format!("certcheck-edge-{}-{}-{}", std::process::id(), name, mode.as_ref().to_string_lossy().replace(|c: char| !c.is_ascii_alphanumeric(), "_")));
    std::fs::create_dir_all(&dir).unwrap();
    let f = dir.join("records.jsonl");
    let text: String = recs.iter().map(|r| format!("{}\n", r)).collect();
    std::fs::write(&f, text).unwrap();
    let mut cmd = Command::new(env!("CARGO_BIN_EXE_certcheck-fast"));
    cmd.arg("--files").arg(&f).env("CERTCHECK_MODE", mode.as_ref());
    for (k, v) in env {
        if let Some(rest) = v.strip_prefix("@DIR/") {
            // a file the test writes next to the records: its content is the text after '=' in the name
            let (file, text) = rest.split_once('=').unwrap_or((rest, ""));
            std::fs::write(dir.join(file), text).unwrap();
            cmd.env(k, dir.join(file));
        } else {
            cmd.env(k, v);
        }
    }
    let o = cmd.output().unwrap();
    let _ = std::fs::remove_dir_all(&dir);
    (
        o.status.code().unwrap_or(-1),
        String::from_utf8_lossy(&o.stdout).into_owned(),
        String::from_utf8_lossy(&o.stderr).into_owned(),
    )
}

#[test]
fn good_control_passes() {
    // all four classes of the good leaf and a claim at A1 = 65: the run passes, so a refusal below is not a
    // broken harness. This claim is covered by empty patterns, with or without the leaves; the test
    // `a_claim_is_covered_because_of_its_leaves` shows a claim that needs them.
    let mut recs = all_classes(&good());
    recs.push(with(claim(), "range", json!([65, 65])));
    for m in ["fast", "both"] {
        let (rc, out, _) = run("good", m, &recs);
        assert_eq!(rc, 0, "{}: {}", m, out);
        assert!(out.contains("all certificates passed"), "{}", out);
        assert!(!out.contains("UNCOVERED"), "{}: {}", m, out);
    }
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
    for m in ["fast", "both"] {
        let (rc, out, err) = run("real", m, &recs);
        assert_eq!(rc, 0, "{}: {} {}", m, out, err);
        assert!(out.contains("all certificates passed"), "{}: {}", m, out);
        assert!(out.contains("26 checked, 0 failed"), "{}: {}", m, out);
        let (rc, out, _) = run("realdrop", m, &without);
        assert_eq!(rc, 1, "{}: {}", m, out);
        assert!(out.contains("UNCOVERED"), "{}: {}", m, out);
        assert!(!out.contains("all certificates passed"), "{}: {}", m, out);
    }
}

/// A claim whose range is the whole of i64 has no honest width. It must be refused, not walked or wrapped,
/// for `claim` and for `claim2`.
#[test]
fn full_width_claim_range_is_refused() {
    let full = json!([i64::MIN, i64::MAX]);
    let c1 = with(claim(), "range", full.clone());
    let c2 = json!({"t": 16, "case": "B1", "L": 2, "mask": 0, "type": "claim2", "A1": 0, "range": full});
    for m in ["fast", "both"] {
        for (name, c) in [("full1", &c1), ("full2", &c2)] {
            let (rc, out, _) = run(name, m, &[good(), c.clone()]);
            assert_eq!(rc, 1, "{} {}: {}", name, m, out);
            assert!(!out.contains("all certificates passed"), "{} {}: {}", name, m, out);
        }
    }
}

/// b1 = 32 and nu_y * b1 = -2^63: negating its fixed-point encoding wrapped in i128 in leaf_fast. The four
/// edge leaves are not valid certificates for A1 = 5 and the claim for A1 = 5 must stay uncovered.
#[test]
fn edge_group_is_refused() {
    let edge = with(with(base(), "nu", json!([-(1i64 << 58), 0])), "kap", json!({"1": 1i64 << 58}));
    let mut recs = vec![good()];
    recs.extend(all_classes(&edge));
    recs.push(claim());
    for m in ["fast", "both"] {
        let (rc, out, _) = run("edge", m, &recs);
        assert_eq!(rc, 1, "{}: {}", m, out);
        assert!(out.contains("5 checked, 4 failed"), "{}: {}", m, out);
        assert!(out.contains("UNCOVERED"), "{}: {}", m, out);
        assert!(out.contains("the bound is not negative at A1 = 5"), "{}: {}", m, out);
    }
}

/// sg2 = 2^61 at level two: the moment terms overflowed. The record must fail, not be accepted.
#[test]
fn moment_edge_is_refused() {
    let leaf2 = json!({"t": 2, "case": "B1", "L": 1, "mask": 2, "type": "leaf2", "cls": [0, 0], "gst": {},
                       "cuts": ["r1/2", "s2"], "counts": [1, 0, 0], "wpos": {}, "den": 1, "lden": 1,
                       "x": [0, 0, 0, 0], "lam": {}, "nu": [0, 0], "range": [2, 2], "a2": [4, 4],
                       "mu2": 0, "sg2": 1i64 << 61});
    for m in ["fast", "both"] {
        let (rc, out, _) = run("moment", m, &[good(), leaf2.clone()]);
        assert_eq!(rc, 1, "{}: {}", m, out);
        assert!(out.contains("2 checked, 1 failed"), "{}: {}", m, out);
        assert!(out.contains("the bound is not negative at A1 = 2, A2 = 4"), "{}: {}", m, out);
    }
}

/// A level-2 claim for L = 2^60 has an admissible A2 range far outside i64. It used to read as "no admissible
/// A2" (closed). It must now be an error and the run must fail.
#[test]
fn huge_l_report_is_an_error_not_closed() {
    let c = json!({"t": 16, "case": "B1", "L": 1i64 << 60, "mask": 0, "type": "claim2", "A1": 0, "range": [0, 0]});
    for m in ["fast", "both"] {
        let (rc, out, _) = run("huge", m, &[c.clone()]);
        assert_eq!(rc, 1, "{}: {}", m, out);
        assert!(out.contains("outside i64"), "{}: {}", m, out);
        assert!(out.contains("Level-2 report incomplete"), "{}: {}", m, out);
    }
}

#[test]
fn unknown_mode_is_refused_and_named() {
    let (rc, _, err) = run("badmode", "Both", &[good()]);
    assert_eq!(rc, 2);
    assert!(err.contains("not one of fast, exact, both"), "{}", err);
}

/// A value that is not UTF-8 is an unknown mode. It used to read as unset and run the fast mode, exit 0.
#[cfg(unix)]
#[test]
fn non_utf8_mode_is_refused() {
    use std::os::unix::ffi::OsStrExt;
    let bad = std::ffi::OsStr::from_bytes(b"both\xff");
    let (rc, out, err) = run("nonutf8", bad, &[good()]);
    assert_eq!(rc, 2, "{} {}", out, err);
    assert!(err.contains("not valid UTF-8"), "{}", err);
    assert!(!out.contains("all certificates passed"), "{}", out);
}

/// An empty record file has proved nothing. It used to end with "all certificates passed".
#[test]
fn empty_record_file_fails() {
    for m in ["fast", "both"] {
        let (rc, out, _) = run("empty", m, &[]);
        assert_eq!(rc, 1, "{}: {}", m, out);
        assert!(out.contains("NOTHING CHECKED"), "{}: {}", m, out);
        assert!(!out.contains("all certificates passed"), "{}: {}", m, out);
    }
}

/// Records that fail, in a group that CERTCHECK_SKIP leaves out, must not end in "all certificates passed".
#[test]
fn a_skipped_group_is_never_reported_as_passed() {
    let edge = with(with(base(), "nu", json!([-(1i64 << 58), 0])), "kap", json!({"1": 1i64 << 58}));
    let mut recs = all_classes(&edge);
    recs.push(claim());
    for m in ["fast", "both"] {
        let (rc, out, _) = run_env("skip", m, &recs, &[("CERTCHECK_SKIP", "@DIR/skip.txt=files\n")]);
        assert!(!out.contains("all certificates passed"), "{}: {}", m, out);
        assert!(out.contains("SKIPPED: 1 groups"), "{}: {}", m, out);
        assert!(out.contains("RESULT: PARTIAL"), "{}: {}", m, out);
        assert!(out.contains("no group was checked in this run"), "{}: {}", m, out);
        assert_eq!(rc, 0, "{}: {}", m, out); // the test-run driver reads the exit code of the groups it asked for
    }
    // the same records without the skip fail
    let (rc, out, _) = run("noskip", "fast", &recs);
    assert_eq!(rc, 1, "{}", out);
}

/// A name in CERTCHECK_SKIP that is not a group does not skip anything, and is said so.
#[test]
fn skip_of_an_unknown_group_changes_nothing() {
    let (rc, out, err) = run_env("skipunk", "fast", &[good()], &[("CERTCHECK_SKIP", "@DIR/skip.txt=nosuch\n")]);
    assert!(err.contains("no such group: nosuch"), "{}", err);
    assert!(!out.contains("PARTIAL"), "{}", out);
    assert_eq!(rc == 0, out.contains("all certificates passed"), "{} {}", out, err);
}

/// CERTCHECK_WORST_START must be 0 or less (recorded runs print a bound of exactly 0e0, and the test-run driver
/// carries it over when it resumes); a value that is carried over is named in the output.
#[test]
fn worst_start_is_at_most_zero_and_is_named() {
    for bad in ["0.5", "5", "x", "NaN", "inf"] {
        let (rc, out, err) = run_env("ws", "fast", &[good()], &[("CERTCHECK_WORST_START", bad)]);
        assert_eq!(rc, 2, "{}: {} {}", bad, out, err);
        assert!(err.contains("not a number that is 0 or less"), "{}: {}", bad, err);
    }
    let mut recs = all_classes(&good());
    recs.push(with(claim(), "range", json!([65, 65])));
    for ok in ["-3", "0", "0e0", "-0.0"] {
        let (rc, out, _) = run_env("wsok", "fast", &recs, &[("CERTCHECK_WORST_START", ok)]);
        assert_eq!(rc, 0, "{}: {}", ok, out);
        assert!(out.contains(&format!("NOTE: the bound below starts from CERTCHECK_WORST_START={}", ok)), "{}: {}", ok, out);
    }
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
    let o = Command::new(env!("CARGO_BIN_EXE_certcheck-fast")).arg(&dir).args(args).output().unwrap();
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
        let o = Command::new(env!("CARGO_BIN_EXE_certcheck-fast"))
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
        let (rc, out, err) = run(name, "fast", &recs);
        assert_eq!(rc, 1, "{}: {} {}", name, out, err);
        assert!(!out.contains("all certificates passed"), "{}: {}", name, out);
    }
}
