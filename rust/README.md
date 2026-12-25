# Rust tools

This folder holds the Rust rewrites of the root-coordinate certificate checker and certificate searcher.\
Status: **computed, unreviewed.**\
Nothing here feeds the proof, the caps, or the verifier yet.

## Terms

These short names explain how the three Rust crates relate to the Python pipeline.

| Term | Meaning |
| :--- | :--- |
| Root-coordinate certificate | Machine-checkable rational inequality proving a search region contains no Pisot polynomial. |
| Exact checker | Program that verifies certificates using exact rational arithmetic (`GMP`) with no rounding shortcuts. |
| Fixed-point interval | Scaled integer range `[lo, hi]` with outward rounding so a fast check never accepts an invalid bound. |
| Program job | Managed cluster job (`docs/JOBS.md`) that builds and runs a script from a git commit on a node. |

## Crates

Each crate lives in its own subfolder and has its own README.

| Crate | Role | Review status |
| :--- | :--- | :--- |
| [`certcheck/`](certcheck/README.md) | Fable's exact GMP-rational checker written from `DERIVATION2.md` (`PR #184`); copied from its scratch folder on `2026-12-23` without its by-hand `deploy.sh`. | Unreviewed (same model family as derivation). |
| [`certcheck-fast/`](certcheck-fast/README.md) | Same checker with a fixed-point interval fast path (~18–53× faster on a 128 MB sample, identical output); `CERTCHECK_MODE=exact` disables the fast path for certificates and root isolation while point comparisons and claim coverage keep fallback prefilters. | Reviewed once (Opus 5.5, not independent). |
| [`certsearch/`](certsearch/README.md) | Float search that writes certificates (`gen/rootgen.py`, `gen/leafgen.py` in Rust); proves nothing until `certcheck` accepts its output; tested by `rust/certsearch/suite.py`. | Unreviewed. |

## Running under the harness and CI

Cluster runs must go through the test-run or job harness, never by-hand node scripts.\
CI runs `make test-rust` on every pull request and every push to `main`.

| Workflow | Command / entry point | What it does |
| :--- | :--- | :--- |
| Check certificates on a node | `cluster/ops/test.sh <node> start --certs <folder>` | Builds `certcheck` or `certcheck-fast` via `rust/build.sh` (installs pinned Rust toolchain on first run) and checks `<folder>` ([`docs/TEST_RUNS.md`](../docs/TEST_RUNS.md), "Check a folder of certificates"). |
| Run search gate and benchmarks | `rust/certsearch/suite.py` via `cluster/ops/job.py` | Program job that builds via `rust/build.sh`, runs the real-unit gate, benchmarks, and failing controls ([`rust/certsearch/README.md`](certsearch/README.md), "Running it under the harness"). |
| CI check | `make test-rust` | Runs unit tests for all three crates, verifies both checkers accept `certs/sample_t14_L8.tgz`, and confirms both reject two broken copies (negated multiplier and missing certificate file). |

## Local build

Use these commands in WSL or Linux (requires `gcc` and `m4` for GMP).

```bash
bash rust/build.sh certcheck-fast ~/bin                                # or: cd rust/certcheck-fast && cargo build --release
QDIR=<folder with leaf files> cargo test --release --lib -- --nocapture # in rust/certcheck-fast
```
