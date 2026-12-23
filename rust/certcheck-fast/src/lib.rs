//! Library face of the checker, added for part 2 of `ops/PORT_BRIEF.md`: the Rust search calls
//! `rootmode::check_leaf` and `leafmode::check_qleaf` as its judge.  The `certcheck` binary does not
//! use this file; `main.rs` declares the same four modules itself and is unchanged.
pub mod fast;
pub mod fastq;
pub mod leafmode;
pub mod num;
pub mod rootmode;
pub mod table;
