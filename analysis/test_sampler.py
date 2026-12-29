"""Sampler core: aggregation math and validation against an exact cell."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sampler

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class AggregateTest(unittest.TestCase):
    def test_full_binary_tree(self):
        # Every path sees branching 2,2,2: widths 2,4,8, total 14.
        paths = [{"b": [2, 2, 2], "leaf": 1}] * 10
        est = sampler.aggregate(paths)
        self.assertEqual(est["nodes"]["mean"], 14)
        self.assertEqual(est["width_by_depth"], [2, 4, 8])
        self.assertEqual(est["solutions"]["mean"], 8)

    def test_dead_path(self):
        paths = [{"b": [3, 0, 0], "leaf": 0}]
        est = sampler.aggregate(paths)
        self.assertEqual(est["nodes"]["mean"], 3)
        self.assertEqual(est["solutions"]["mean"], 0)

    def test_parse(self):
        meta, paths = sampler.parse_paths(
            "SAMPLE t=8 L=4 paths=1 seed=7\nPATH 1 18 10 leaf=0\n")
        self.assertEqual(meta["t"], "8")
        self.assertEqual(paths[0]["b"], [1, 18, 10])


@unittest.skipUnless(shutil.which("gcc"), "needs gcc to build enum_q")
class ExactCellTest(unittest.TestCase):
    """B1 t=8 L=4 E1=46 enumerates to exactly 11,015 nodes."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.bin = os.path.join(cls.tmp, "enum_q")
        subprocess.run(
            ["gcc", "-O2", "-o", cls.bin,
             os.path.join(REPO, "muse-resume/pipeline/enum_q.c"), "-lm"],
            check=True, capture_output=True, text=True)

    def run_enum(self, env_extra):
        env = dict(os.environ, ENUM_Q_MODE="B1", **env_extra)
        return subprocess.run(
            [self.bin, "8", "4", "13", "1", "46", "46", "1", "0", "1", "0"],
            env=env, capture_output=True, text=True, check=True)

    def test_exact_unchanged(self):
        p = self.run_enum({})
        self.assertIn("nodes_total=11015", p.stderr)

    def test_sample_estimate_vs_exact(self):
        p = self.run_enum({"ENUM_Q_SAMPLE_PATHS": "2000",
                           "ENUM_Q_SAMPLE_SEED": "7"})
        meta, paths = sampler.parse_paths(p.stdout)
        est = sampler.aggregate(paths)
        self.assertEqual(len(paths), 2000)
        # Deterministic seed: estimate lands within 2 SE of exact.
        self.assertLess(abs(est["nodes"]["mean"] - 11015),
                        2 * est["nodes"]["se"] + 1)

    def test_deterministic_seed(self):
        env = {"ENUM_Q_SAMPLE_PATHS": "50", "ENUM_Q_SAMPLE_SEED": "7"}
        self.assertEqual(self.run_enum(env).stdout,
                         self.run_enum(env).stdout)

    def test_shadow_endpoint_dual(self):
        # Baseline excludes endpoint-dual; shadow saving should imply
        # the exact with-cut size (11,015) within sampling error.
        p = self.run_enum({"ENUM_Q_SAMPLE_PATHS": "2000",
                           "ENUM_Q_SAMPLE_SEED": "7",
                           "ENUM_Q_SHADOW": "endpoint-dual"})
        meta, paths = sampler.parse_paths(p.stdout)
        est = sampler.aggregate(paths, ["endpoint-dual"])
        sh = est["shadow"]["endpoint-dual"]
        self.assertGreater(sh["saved_frac"], 0.2)
        self.assertLess(sh["saved_frac"], 0.55)
        implied = est["nodes"]["mean"] - sh["mean"]
        self.assertLess(abs(implied - 11015), 0.15 * 11015)
        self.assertIsNotNone(sh["eval_ns_per_call"])

    def test_needs_fixed_e1(self):
        env = dict(os.environ, ENUM_Q_MODE="B1", ENUM_Q_SAMPLE_PATHS="10")
        p = subprocess.run([self.bin, "8", "4", "13", "1"],
                           env=env, capture_output=True, text=True)
        self.assertEqual(p.returncode, 2)
        self.assertIn("fixed E1", p.stderr)


if __name__ == "__main__":
    unittest.main()


class CutBoxTest(unittest.TestCase):
    def box(self, **kw):
        base = {"name": "Test cut", "status": "proposed", "owner": "Astra",
                "rows": ["short row"], "note": "short note"}
        base.update(kw)
        return base

    def test_valid_box(self):
        sampler.validate_cut_box(self.box())

    def test_name_too_long_fails_loudly(self):
        with self.assertRaises(ValueError):
            sampler.validate_cut_box(self.box(name="x" * 25))

    def test_row_too_long_fails_loudly(self):
        with self.assertRaises(ValueError):
            sampler.validate_cut_box(self.box(rows=["x" * 29]))

    def test_too_many_rows_fails(self):
        with self.assertRaises(ValueError):
            sampler.validate_cut_box(self.box(rows=["a", "b", "c", "d"]))

    def test_note_too_long_fails(self):
        with self.assertRaises(ValueError):
            sampler.validate_cut_box(self.box(note="x" * 33))

    def test_unknown_status_fails(self):
        with self.assertRaises(ValueError):
            sampler.validate_cut_box(self.box(status="maybe"))

    def test_shipped_inventory_valid(self):
        import json
        with open(os.path.join(REPO, "docs/sampler_data.json")) as f:
            data = json.load(f)
        sampler.validate_cut_boxes(data["boxes"])
        statuses = {b["status"] for b in data["boxes"]}
        self.assertTrue({"active", "waiting-verify", "waiting-astra",
                         "merged-off", "failed"} <= statuses)


class CutboardUiTest(unittest.TestCase):
    def test_page_fetches_data_not_embedded(self):
        import json
        with open(os.path.join(REPO, "docs/sampler.html")) as f:
            page = f.read()
        with open(os.path.join(REPO, "docs/sampler_data.json")) as f:
            data = json.load(f)
        # One source of truth: fetched JSON, no embedded copy to drift.
        self.assertIn('fetch("sampler_data.json"', page)
        self.assertIn("data failed to load", page)
        self.assertNotIn("const DATA = {", page)
        self.assertNotIn(json.dumps(data["validation"]["cell"]), page)
        for token in ("LIMITS = {name:24, rows:3, row:28, note:32}",
                      "waiting-verify", "merged-off", "pinned.size>=4",
                      "without ", "heat-row"):
            self.assertIn(token, page)
        # Schema the page relies on.
        for key in ("generated", "honesty", "validation", "t14_verdict",
                    "boxes", "cells", "progress", "sounding"):
            self.assertIn(key, data)

    def test_dashboard_links_cutboard(self):
        with open(os.path.join(REPO, "docs/dashboard.html")) as f:
            page = f.read()
        # Scissor-only label: the word pushed the top bar onto a second row.
        self.assertIn('href="sampler.html"', page)
        self.assertIn('aria-label="Cutboard">✂️</a>', page)


class SoundingRefreshTest(unittest.TestCase):
    def test_merge_preserves_hand_maintained(self):
        import sounding_refresh as sr
        data = {"boxes": [{"name": "X"}], "validation": {"cell": "c"},
                "t14_verdict": {"headline": "h"},
                "cells": [{"t": 14, "L": 2, "state": "ready"},
                          {"t": 14, "L": 9, "state": "excluded"}],
                "progress": [{"t": 14, "current_log10": 1.0}]}
        sampled = {(14, 2): {"mean": 1e8, "se": 1e6, "paths": 100,
                             "width": [10.0, 100.0],
                             "quadrants": {"A0": 1e7}}}
        meta = {"generated": "2026-12-29 sounding-refresh",
                "label": "sampled-refresh", "where": "local",
                "paths": 100, "paths_per_slice": 2000, "wall_sec": 3,
                "t_min": 14, "t_max": 14, "l_min": 2, "l_max": 8}
        sr.merge(data, sampled, [], meta)
        self.assertEqual(data["boxes"], [{"name": "X"}])
        self.assertEqual(data["cells"][0]["state"], "ready")
        self.assertEqual(data["cells"][0]["sampled_log10"], 8.0)
        self.assertEqual(data["cells"][1]["state"], "excluded")
        self.assertIn("sampled", data["honesty"])

    def test_dry_run_plan(self):
        import sounding_refresh as sr
        p = sr.plan(14, 17, 2, 8, 2000, "cube-pair,endpoint-dual")
        self.assertEqual(p["cells"], 28)
        self.assertGreater(p["paths"], 1000000)
        self.assertIn("modelled", p["basis"])


class SoundingPlanTest(unittest.TestCase):
    def test_estimate_arithmetic(self):
        import sounding_plan
        plan = sounding_plan.estimate(
            slices=100, paths_per_slice=2000, sec_per_path=0.001,
            cores=10, rate_per_hour=1.0)
        self.assertEqual(plan["paths"], 200000)
        self.assertAlmostEqual(plan["core_hours"], 200 / 3600)
        self.assertIn("modelled", plan["basis"])

    def test_cap_breach_reported_not_trimmed(self):
        import sounding_plan
        plan = sounding_plan.estimate(1000, 2000, 1.0, 1, 10.0)
        check = sounding_plan.check_caps({"aws": plan}, {"aws": 1.0})
        self.assertFalse(check["aws"]["ok"])
        self.assertGreater(check["aws"]["modelled_dollars"], 1.0)
