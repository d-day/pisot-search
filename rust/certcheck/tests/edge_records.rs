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
    let mut cmd = Command::new(env!("CARGO_BIN_EXE_certcheck"));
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
    let o = Command::new(env!("CARGO_BIN_EXE_certcheck")).args(["--selftest", "x"]).output().unwrap();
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
        let (rc, out, err) = run(name, &recs);
        assert_eq!(rc, 1, "{}: {} {}", name, out, err);
        assert!(out.contains(why), "{}: expected {:?} in {}", name, why, out);
        assert!(!out.contains("all certificates passed"), "{}: {}", name, out);
    }
}

/// A leaf whose cap from (5) on the last root of W~ lies below that root's lower end (t = 1, B0, L = 20:
/// cv = -10). `certify2.py` refuses it ('empty box'); the checker refuses it too, so the two agree.
#[test]
fn an_empty_cap_on_the_last_root_of_w_is_refused() {
    let r = json!({"t": 1, "case": "B0", "L": 20, "mask": 0, "type": "leaf", "cls": [0, 0], "gst": {}, "cuts": [],
                    "counts": [1], "wpos": {}, "den": 1, "lden": 1, "x": [2, 1], "lam": {}, "kap": {"0": 1},
                    "nu": [0, -1], "range": [0, 0]});
    let (rc, out, err) = run("emptycap", &[r]);
    assert_eq!(rc, 1, "{} {}", out, err);
    assert!(format!("{}{}", out, err).contains("cap from (5)"), "{} {}", out, err);
}

/// Neon's review of #837, finding 1: a pattern whose cap from (5) is below its lower end only by the mirrored
/// bound (by about 5e-31), while the plain bound that claim coverage uses does not make it empty.  The leaf
/// must not be refused for its cap, or the pattern could never be certified.
#[test]
fn a_cap_empty_only_by_the_mirrored_bound_is_not_refused() {
    let r = json!({"type": "leaf", "t": 4, "case": "B0", "L": 1, "mask": 0, "cls": [0, 0], "gst": {"c7": "n", "c14": "n"},
                    "cuts": ["r625000000000002/1000000000000003", "c14.0", "r875000000000006/1000000000000007", "c7.2"],
                    "counts": [0, 1, 1, 1, 1], "wpos": {}, "range": [1, 1], "den": 1, "lden": 1, "lam": {},
                    "kap": {"0": 1, "2": 1, "4": 1, "6": 1, "8": 1, "10": 1, "12": 1, "14": 1}, "nu": [0, -1],
                    "x": [1, 1, 2, 3, 1, 2, 3, 4]});
    let (rc, out, err) = run("mirrorcap", &[r]);
    assert!(!format!("{}{}", out, err).contains("cap from (5)"), "{} {}", out, err);
    assert_eq!(rc, 0, "{} {}", out, err);
}
