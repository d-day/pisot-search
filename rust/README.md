# Rust tools

Status: **computed, unreviewed.**\
Nothing here feeds the proof, the caps or the verifier.

| Crate | What it is |
|---|---|
| `certcheck/` | Fable's exact checker for the root-coordinate certificates of `analysis/root_coordinate_cuts` (PR #184): GMP rationals, written from `DERIVATION2.md`.<br>Copied from its scratch folder on 2026-12-23, without its by-hand `deploy.sh`.<br>Its README mentions `../certsearch`, the Rust certificate search, which is not in the repository. |
| `certcheck-fast/` | The same checker with a fast path in fixed-point interval arithmetic in front: about 18–53 times faster on a 128 MB sample, with the same output.<br>`CERTCHECK_MODE=exact` turns its fast path off for certificates and root isolation (point comparisons and claim coverage keep their enclosure prefilters, which fall back to exact arithmetic).<br>One review (Opus 5.5, not independent); see its README. |

Both run only through a test run: `cluster/ops/test.sh <node> start --certs <folder>`
(`docs/TEST_RUNS.md`, "Check a folder of certificates").\
The node builds the checker with
`rust/build.sh`, which installs a pinned Rust toolchain under its own folder the first time.

To build by hand (WSL or Linux, needs `gcc` and `m4`):

```
bash rust/build.sh certcheck-fast ~/bin            # or: cd rust/certcheck-fast && cargo build --release
QDIR=<folder with leaf files> cargo test --release --lib -- --nocapture   # in rust/certcheck-fast
```
