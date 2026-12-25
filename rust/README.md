# Rust tools

Status: **computed, unreviewed.**\
Nothing here feeds the proof, the caps or the verifier.

| Crate | What it is |
|---|---|
| `certcheck/` | Fable's exact checker for the root-coordinate certificates of `analysis/root_coordinate_cuts` (PR #184): GMP rationals, written from `DERIVATION2.md`.<br>Copied from its scratch folder on 2026-12-23, without its by-hand `deploy.sh`.<br>Its README mentions `../certsearch`, the Rust certificate search (next row). |
| `certcheck-fast/` | The same checker with a fast path in fixed-point interval arithmetic in front: about 18–53 times faster on a 128 MB sample, with the same output.<br>`CERTCHECK_MODE=exact` turns its fast path off for certificates and root isolation (point comparisons and claim coverage keep their enclosure prefilters, which fall back to exact arithmetic).<br>One review (Opus 5.5, not independent); see its README. |
| `certsearch/` | The float search that writes those certificates (`gen/rootgen.py`, `gen/leafgen.py` in Rust).<br>It proves nothing: its certificates count only after `certcheck` accepts them.<br>Tested by `rust/certsearch/suite.py`, a program job (below).<br>Unreviewed. |

`certcheck` and `certcheck-fast` run only through a test run: `cluster/ops/test.sh <node> start --certs <folder>`
(`docs/TEST_RUNS.md`, "Check a folder of certificates").\
The node builds the checker with
`rust/build.sh`, which installs a pinned Rust toolchain under its own folder the first time.

CI runs `make test-rust` on every pull request and every push to `main`.\
It runs the unit tests of the three crates.\
It then checks that both checkers accept the sample `certs/sample_t14_L8.tgz` and reject two broken copies of it:
one with a negated multiplier, and one with a certificate file removed.

To build by hand (WSL or Linux, needs `gcc` and `m4`):

```
bash rust/build.sh certcheck-fast ~/bin            # or: cd rust/certcheck-fast && cargo build --release
QDIR=<folder with leaf files> cargo test --release --lib -- --nocapture   # in rust/certcheck-fast
```

`certsearch` runs only as a program job: `suite.py` builds it with `rust/build.sh` and runs the real-unit gate
and a benchmark, with controls that must fail (`rust/certsearch/README.md`, "Running it under the harness").
