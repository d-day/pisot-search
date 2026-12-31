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

// ---- folders: CERTCHECK_SKIP over several groups, and a failure that belongs to one group ---------------------

type Entry = (std::ffi::OsString, String);

/// Runs the checker on a folder that holds `entries` (a name ending in '/' is a subfolder), with `args` after the
/// folder and extra environment variables (`@DIR/name=text` writes that file into a scratch folder and passes its
/// path). Returns (exit code, stdout, stderr).
fn run_folder(name: &str, entries: &[Entry], args: &[&str], env: &[(&str, &str)]) -> (i32, String, String) {
    let root = std::env::temp_dir().join(format!("certcheck-folder-{}-{}", std::process::id(), name));
    let _ = std::fs::remove_dir_all(&root);
    let dir = root.join("certs");
    std::fs::create_dir_all(&dir).unwrap();
    for (n, text) in entries {
        let p = dir.join(n);
        if n.to_string_lossy().ends_with('/') {
            std::fs::create_dir_all(&p).unwrap();
        } else {
            std::fs::write(&p, text).unwrap();
        }
    }
    let mut cmd = Command::new(env!("CARGO_BIN_EXE_certcheck-fast"));
    cmd.arg(&dir).args(args);
    for (k, v) in env {
        if let Some(rest) = v.strip_prefix("@DIR/") {
            let (file, text) = rest.split_once('=').unwrap_or((rest, ""));
            std::fs::write(root.join(file), text).unwrap();
            cmd.env(k, root.join(file));
        } else {
            cmd.env(k, v);
        }
    }
    let o = cmd.output().unwrap();
    let _ = std::fs::remove_dir_all(&root);
    (
        o.status.code().unwrap_or(-1),
        String::from_utf8_lossy(&o.stdout).into_owned(),
        String::from_utf8_lossy(&o.stderr).into_owned(),
    )
}

fn text_of(recs: &[Value]) -> String {
    recs.iter().map(|r| format!("{}\n", r)).collect()
}

/// two groups: `leaf_t16_B1_L2_0001.jsonl` is good (a claim at A1 = 65 and its leaves), `..._0002.jsonl` is not
fn two_groups() -> Vec<Entry> {
    let mut ok = all_classes(&good());
    ok.push(with(claim(), "range", json!([65, 65])));
    let edge = with(with(base(), "nu", json!([-(1i64 << 58), 0])), "kap", json!({"1": 1i64 << 58}));
    let mut bad = all_classes(&edge);
    bad.push(claim());
    vec![
        ("leaf_t16_B1_L2_0001.jsonl".into(), text_of(&ok)),
        ("leaf_t16_B1_L2_0002.jsonl".into(), text_of(&bad)),
    ]
}

/// Some groups skipped and others checked: the run must say PARTIAL when the checked ones pass, and FAILED when a
/// checked one fails. Skipping the good group must not hide the bad one.
#[test]
fn a_partly_skipped_run_is_partial_or_failed_never_passed() {
    let skip = |g: &str| format!("@DIR/skip.txt=file {}\n", g);
    let (rc, out, err) = run_folder("p0", &two_groups(), &[], &[]);
    assert_eq!(rc, 1, "{} {}", out, err);
    let s = skip("leaf_t16_B1_L2_0002.jsonl");
    let (rc, out, err) = run_folder("p1", &two_groups(), &[], &[("CERTCHECK_SKIP", &s)]);
    assert_eq!(rc, 0, "{} {}", out, err);
    assert!(out.contains("RESULT: PARTIAL"), "{}", out);
    assert!(out.contains("the groups that were checked passed"), "{}", out);
    assert!(!out.contains("all certificates passed"), "{}", out);
    let s = skip("leaf_t16_B1_L2_0001.jsonl");
    let (rc, out, err) = run_folder("p2", &two_groups(), &[], &[("CERTCHECK_SKIP", &s)]);
    assert_eq!(rc, 1, "{} {}", out, err);
    assert!(out.contains("RESULT: FAILED"), "{}", out);
}

/// A level-2 claim whose A2 range does not fit i64 fails ITS group, so the progress line (which a stopped and
/// resumed run keeps) says failed; it must not be found only at the end of the run.
#[test]
fn a_level2_report_error_fails_its_group() {
    let c = json!({"t": 16, "case": "B1", "L": 1i64 << 60, "mask": 0, "type": "claim2", "A1": 0, "range": [0, 0]});
    let e = vec![("leaf_t16_B1_L2_0001.jsonl".into(), text_of(&[c]))];
    let (rc, out, err) = run_folder("l2group", &e, &[], &[("CERTCHECK_PROGRESS", "1")]);
    assert_eq!(rc, 1, "{} {}", out, err);
    assert!(out.contains("GROUP FAILED"), "{}", out);
    let line = err.lines().find(|l| l.starts_with("CERTCHECK_GROUP ")).unwrap_or("");
    assert!(line.contains("\"failed\":true"), "{}", err);
}

// ---- folder mode and argument handling -------------------------------------------------------------------------

fn good_folder() -> Vec<Entry> {
    let mut recs = all_classes(&good());
    recs.push(with(claim(), "range", json!([65, 65])));
    vec![("leaf_t16_B1_L2_0001.jsonl".into(), text_of(&recs))]
}

#[test]
fn a_good_folder_passes() {
    let (rc, out, err) = run_folder("goodfolder", &good_folder(), &[], &[]);
    assert_eq!(rc, 0, "{} {}", out, err);
    assert!(out.contains("all certificates passed"), "{}", out);
    assert!(!out.contains("IGNORED"), "{}", out);
}

/// `certcheck GOOD BAD` used to read only the first folder and say "all certificates passed".
#[test]
fn an_extra_argument_is_refused() {
    let (rc, out, err) = run_folder("extra", &good_folder(), &["2", "/no/such/second/folder"], &[]);
    assert_eq!(rc, 2, "{} {}", out, err);
    assert!(err.contains("unexpected argument"), "{}", err);
    assert!(!out.contains("all certificates passed"), "{}", out);
    let (rc, out, err) = run_folder("extra2", &good_folder(), &["/no/such/second/folder"], &[]);
    assert_eq!(rc, 2, "{} {}", out, err);
    assert!(err.contains("NPROC is not a number"), "{}", err);
    let (rc, out, err) = run_folder("extra3", &good_folder(), &["4097"], &[]);
    assert_eq!(rc, 2, "{} {}", out, err);
    assert!(err.contains("too large"), "{}", err);
}

#[test]
fn selftest_takes_no_argument() {
    let o = Command::new(env!("CARGO_BIN_EXE_certcheck-fast")).args(["--selftest", "x"]).output().unwrap();
    assert_eq!(o.status.code(), Some(2));
    assert!(String::from_utf8_lossy(&o.stderr).contains("takes no argument"));
}

/// Entries that are not certificate files are named (all of them), never silently dropped; the run still passes.
#[test]
fn ignored_entries_are_all_named() {
    let mut e = good_folder();
    for i in 0..8 {
        e.push((format!("log{}.txt", i).into(), "x".into()));
    }
    e.push(("late.JSONL".into(), "not read".into()));
    let (rc, out, err) = run_folder("ignored", &e, &[], &[]);
    assert_eq!(rc, 0, "{} {}", out, err);
    assert!(out.contains("IGNORED: 9 entries"), "{}", out);
    for n in ["log0.txt", "log7.txt", "late.JSONL"] {
        assert!(out.contains(n), "{}: {}", n, out);
    }
    assert!(out.contains("(9 entries not read)"), "{}", out);
}

/// A subfolder may hold certificates: the run fails instead of passing without them.
#[test]
fn a_subfolder_fails_the_run() {
    let mut e = good_folder();
    e.push(("more/".into(), String::new()));
    let (rc, out, err) = run_folder("subfolder", &e, &[], &[]);
    assert_eq!(rc, 1, "{} {}", out, err);
    assert!(out.contains("SUBFOLDERS NOT CHECKED"), "{}", out);
    assert!(out.contains("RESULT: FAILED"), "{}", out);
    assert!(!out.contains("all certificates passed"), "{}", out);
}

/// A claim for a cell with no certificate files is reported and fails the run.
#[test]
fn claims_without_certificate_files_fail_the_run() {
    let mut e = good_folder();
    e.push(("claims_t16.jsonl".into(), text_of(&[claim()])));
    let (rc, out, err) = run_folder("orphan", &e, &[], &[]);
    assert_eq!(rc, 1, "{} {}", out, err);
    assert!(out.contains("CLAIMS WITHOUT CERTIFICATE FILES"), "{}", out);
}

/// A failure in one group (here a level-2 report that cannot be made) fails the run, also when it is not the last.
#[test]
fn a_failed_group_fails_the_run_wherever_it_is() {
    let huge = json!({"t": 16, "case": "B1", "L": 1i64 << 60, "mask": 0, "type": "claim2", "A1": 0, "range": [0, 0]});
    let mut e = good_folder();
    e.insert(0, ("leaf_t16_B1_L2_0000.jsonl".into(), text_of(&[huge])));
    let (rc, out, err) = run_folder("firstbad", &e, &[], &[]);
    assert_eq!(rc, 1, "{} {}", out, err);
    assert!(out.contains("Level-2 report incomplete"), "{}", out);
    assert!(!out.contains("all certificates passed"), "{}", out);
}

/// A name with a newline could print lines that look like the checker's own result.
#[cfg(unix)]
#[test]
fn a_file_name_with_a_control_character_is_refused() {
    let e = vec![(std::ffi::OsString::from("x\nRESULT: all certificates passed.jsonl"), text_of(&all_classes(&good())))];
    let (rc, out, err) = run_folder("newline", &e, &[], &[]);
    assert_eq!(rc, 2, "{} {}", out, err);
    assert!(err.contains("control character"), "{}", err);
    assert!(!out.contains("all certificates passed"), "{}", out);
}

/// Two file names that are not UTF-8 and read the same once made printable used to replace each other, so one
/// file was never checked.
#[cfg(unix)]
#[test]
fn colliding_file_names_are_refused() {
    use std::os::unix::ffi::OsStringExt;
    let name = |b: u8| std::ffi::OsString::from_vec(vec![b'x', b, b'.', b'j', b's', b'o', b'n', b'l']);
    let e = vec![(name(0xff), text_of(&all_classes(&good()))), (name(0xfe), "not json\n".to_string())];
    let (rc, out, err) = run_folder("collide", &e, &[], &[]);
    assert_eq!(rc, 2, "{} {}", out, err);
    assert!(err.contains("two files have the group name"), "{}", err);
}

/// `--l2-report` with an argument that is not an integer used to read it as -1.
#[test]
fn l2_report_arguments_must_be_integers() {
    let f = std::env::temp_dir().join(format!("certcheck-l2arg-{}.jsonl", std::process::id()));
    std::fs::write(&f, text_of(&all_classes(&good()))).unwrap();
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

/// Fields of another proof kind are refused (see `fields_ok`): each of these is covered at A1 = 65 or would fail
/// on its own only through the field, so the refusal is what makes the run fail.
#[test]
fn mixed_record_kinds_are_refused() {
    let covered = || with(claim(), "range", json!([65, 65]));
    let cases = [
        ("leafa1", with(good(), "A1", json!(3)), "A1 belongs to claim2"),
        ("leafq", with(good(), "Q", json!([1, -2, 1])), "Q field"),
        ("leafa2", with(good(), "a2", json!([1, 2])), "second moment"),
        ("leafmu2", with(good(), "mu2", json!(1)), "second moment"),
        ("leafsg2", with(good(), "sg2", json!(1)), "second moment"),
        ("claima1", with(covered(), "A1", json!(3)), "A1 belongs to claim2"),
        ("claima2", with(covered(), "a2", json!([1, 2])), "second moment"),
        ("claimq", with(covered(), "Q", json!([1, -2, 1])), "Q field"),
        ("claim2noa1", json!({"t": 16, "case": "B1", "L": 2, "mask": 0, "type": "claim2", "range": [65, 65]}),
         "A1 belongs to claim2"),
        ("qleafmask", json!({"t": 16, "case": "B1", "L": 2, "type": "qleaf", "Q": [1, -2, 1], "mask": 0, "gst": {},
                             "wpos": {}, "den": 1, "lden": 1, "lam": {}, "nu": [0, 0], "x": []}), "known-Q record"),
        ("qclaimmask", json!({"t": 16, "case": "B1", "L": 2, "type": "qclaim", "Q": [1, -2, 1], "mask": 0}), "known-Q record"),
        ("qclaimnoq", json!({"t": 16, "case": "B1", "L": 2, "type": "qclaim"}), "known-Q record"),
        ("qclaimcls", json!({"t": 16, "case": "B1", "L": 2, "type": "qclaim", "Q": [1, -2, 1], "cls": [0, 0]}), "known-Q record"),
        ("qclaimcuts", json!({"t": 16, "case": "B1", "L": 2, "type": "qclaim", "Q": [1, -2, 1], "cuts": []}), "known-Q record"),
        ("qclaimcounts", json!({"t": 16, "case": "B1", "L": 2, "type": "qclaim", "Q": [1, -2, 1], "counts": [16]}), "known-Q record"),
        ("qclaimrange", json!({"t": 16, "case": "B1", "L": 2, "type": "qclaim", "Q": [1, -2, 1], "range": [65, 65]}), "known-Q record"),
    ];
    for (name, r, why) in cases {
        let mut recs = all_classes(&good());
        recs.push(r);
        let (rc, out, err) = run(name, "fast", &recs);
        assert_eq!(rc, 1, "{}: {} {}", name, out, err);
        assert!(out.contains(why), "{}: expected {:?} in {}", name, why, out);
        assert!(!out.contains("all certificates passed"), "{}: {}", name, out);
    }
}

/// A leaf whose cap from (5) on the last root of W~ lies below that root's lower end (t = 1, B0, L = 20:
/// cv = -10). `certify2.py` refuses it ('empty box'); the fast path leaves it to the exact function, which
/// refuses it, in every mode.
#[test]
fn an_empty_cap_on_the_last_root_of_w_is_refused() {
    for m in ["fast", "both", "exact"] {
        let r = json!({"t": 1, "case": "B0", "L": 20, "mask": 0, "type": "leaf", "cls": [0, 0], "gst": {}, "cuts": [],
                    "counts": [1], "wpos": {}, "den": 1, "lden": 1, "x": [2, 1], "lam": {}, "kap": {"0": 1},
                    "nu": [0, -1], "range": [0, 0]});
        let (rc, out, err) = run("emptycap", m, &[r]);
        assert_eq!(rc, 1, "{}: {} {}", m, out, err);
        assert!(format!("{}{}", out, err).contains("cap from (5)"), "{}: {} {}", m, out, err);
    }
}

/// Neon's review of #837, finding 1: a pattern whose cap from (5) is below its lower end only by the mirrored
/// bound (by about 5e-31), while the plain bound that claim coverage uses does not make it empty.  The leaf
/// must not be refused for its cap, or the pattern could never be certified.
#[test]
fn a_cap_empty_only_by_the_mirrored_bound_is_not_refused() {
    for m in ["fast", "both", "exact"] {
        let r = json!({"type": "leaf", "t": 4, "case": "B0", "L": 1, "mask": 0, "cls": [0, 0], "gst": {"c7": "n", "c14": "n"},
                    "cuts": ["r625000000000002/1000000000000003", "c14.0", "r875000000000006/1000000000000007", "c7.2"],
                    "counts": [0, 1, 1, 1, 1], "wpos": {}, "range": [1, 1], "den": 1, "lden": 1, "lam": {},
                    "kap": {"0": 1, "2": 1, "4": 1, "6": 1, "8": 1, "10": 1, "12": 1, "14": 1}, "nu": [0, -1],
                    "x": [1, 1, 2, 3, 1, 2, 3, 4]});
        let (rc, out, err) = run("mirrorcap", m, &[r]);
        assert!(!format!("{}{}", out, err).contains("cap from (5)"), "{}: {} {}", m, out, err);
        assert_eq!(rc, 0, "{}: {} {}", m, out, err);
    }
}
