#!/usr/bin/env python3
"""Read the looking-glass Phase 0 sampler runs and print tree-size ratios.

Six runs sampled t = 14, L = 2..8 with three trees and two seed halves:
  prod  production Q search (enum_q v7, all cuts)            arm C
  raw   Q search, case-independent prunes only (ENUM_Q_MODE=RAW)  arm A
  comp  companion polynomial W~ (leading coeff 2, w1 from D1), RAW  arm B

Usage: python gen/lg_p0_analyse.py [data/lg_p0] [--json]

Totals are node-weighted (sums of sampled node counts), per quadrant group.
Standard errors add in quadrature across cells and quadrants; the two halves
are averaged. Production runs with the default seed record no per-quadrant SE,
so their quadrant SE is the cell's relative SE applied to each quadrant.
Reads files only; visits no cells.
"""
import glob
import json
import math
import os
import sys

ARMS = ("prod", "raw", "comp")
LABEL = {"prod": "C prod", "raw": "A raw", "comp": "B comp"}
GROUPS = (("case B", ("B0", "B1")), ("case A", ("A0", "A1")), ("all", ("A0", "A1", "B0", "B1")))


def load(root, run):
    out = {}
    for f in sorted(glob.glob(os.path.join(root, run, "cells", "*.json"))):
        with open(f) as fh:
            c = json.load(fh)
        s = c["sampled"]
        se = s.get("quadrant_se") or {q: s["se"] * v / s["mean"] for q, v in s["quadrants"].items()}
        out[c["L"]] = {q: (v, se[q]) for q, v in s["quadrants"].items()}
    return out


def lg(x):
    return math.log10(x) if x > 0 else float("-inf")


def analyse(root):
    runs = {(a, h): load(root, f"{a}-{h}") for a in ARMS for h in (1, 2)}
    Ls = sorted(runs[("prod", 1)])
    res = {}
    for name, qs in GROUPS:
        g = {"cells": {}, "total": {}}
        tot = {a: {"m": [0.0, 0.0], "v": [0.0, 0.0]} for a in ARMS}
        for L in Ls:
            row = {}
            for a in ARMS:
                h = []
                for i in (1, 2):
                    m = sum(runs[(a, i)][L][q][0] for q in qs)
                    v = sum(runs[(a, i)][L][q][1] ** 2 for q in qs)
                    h.append((m, v))
                    tot[a]["m"][i - 1] += m
                    tot[a]["v"][i - 1] += v
                row[a] = {"log10": lg((h[0][0] + h[1][0]) / 2), "halves": [lg(h[0][0]), lg(h[1][0])]}
            row["raw_over_comp"] = row["raw"]["log10"] - row["comp"]["log10"]
            row["prod_over_comp"] = row["prod"]["log10"] - row["comp"]["log10"]
            g["cells"][L] = row
        for a in ARMS:
            m1, m2 = tot[a]["m"]
            v1, v2 = tot[a]["v"]
            mean = (m1 + m2) / 2
            se = math.sqrt(v1 + v2) / 2
            z = abs(m1 - m2) / math.sqrt(v1 + v2) if v1 + v2 else 0.0
            g["total"][a] = {"log10": lg(mean), "halves": [lg(m1), lg(m2)],
                             "rel_se": se / mean, "halves_z": z}
        g["total"]["raw_over_comp"] = g["total"]["raw"]["log10"] - g["total"]["comp"]["log10"]
        g["total"]["prod_over_comp"] = g["total"]["prod"]["log10"] - g["total"]["comp"]["log10"]
        res[name] = g
    b = res["case B"]["total"]
    res["kill_rules"] = {
        "rule1_raw_over_comp_ge_2": b["raw_over_comp"] >= 2,
        "rule2_comp_below_prod_over_10": b["comp"]["log10"] < b["prod"]["log10"] - 1,
        "halves_within_2se": all(res[n]["total"][a]["halves_z"] <= 2 for n, _ in GROUPS for a in ARMS),
    }
    return res


def show(res):
    for name, _ in GROUPS:
        g = res[name]
        print(f"\n== {name}: log10 sampled nodes, mean of two halves (half 1 / half 2)")
        print("L  " + "  ".join(f"{LABEL[a]:>22}" for a in ARMS) + "    A/B    C/B")
        for L, r in g["cells"].items():
            cells = "  ".join(f"{r[a]['log10']:6.2f} ({r[a]['halves'][0]:5.2f}/{r[a]['halves'][1]:5.2f})" for a in ARMS)
            print(f"{L}  {cells}  {r['raw_over_comp']:+5.2f}  {r['prod_over_comp']:+5.2f}")
        t = g["total"]
        cells = "  ".join(f"{t[a]['log10']:6.2f} ({t[a]['halves'][0]:5.2f}/{t[a]['halves'][1]:5.2f})" for a in ARMS)
        print(f"Σ  {cells}  {t['raw_over_comp']:+5.2f}  {t['prod_over_comp']:+5.2f}")
        for a in ARMS:
            print(f"   {LABEL[a]}: relative SE {t[a]['rel_se']:.0%}, halves differ by {t[a]['halves_z']:.1f} SE")
    print("\nkill rules:", json.dumps(res["kill_rules"]))


def main(argv):
    args = [a for a in argv if not a.startswith("--")]
    root = args[0] if args else os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "lg_p0")
    res = analyse(root)
    if "--json" in argv:
        print(json.dumps(res, indent=1))
    else:
        show(res)


if __name__ == "__main__":
    main(sys.argv[1:])
