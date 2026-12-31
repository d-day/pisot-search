"""Sampler core: aggregation math and validation against an exact cell."""
import json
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

    def test_codename_is_optional_and_capped(self):
        sampler.validate_cut_box(self.box(codename="elbowroom"))
        with self.assertRaises(ValueError):
            sampler.validate_cut_box(self.box(codename="x" * 17))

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
        self.assertIn('fetchJson("sampler_data.json")', page)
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

class SoundingJobTest(unittest.TestCase):
    """analysis/sounding_job.py: the Sounding as a program job."""

    def setUp(self):
        import sounding_job
        import sounding_refresh
        self.sj, self.sr = sounding_job, sounding_refresh
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.exe = os.path.join(self.tmp, "fake_enum_q")
        with open(self.exe, "wb") as f:
            f.write(b"x")
        self.calls = []
        self._real = self.sr.sample_unit
        self.sr.sample_unit = self.fake
        self.addCleanup(setattr, self.sr, "sample_unit", self._real)
        self.sj.stop_requested = False
        self.addCleanup(setattr, self.sj, "stop_requested", False)

    def fake(self, enum_q, t, L, paths, shadow, workers=4, **kw):
        self.calls.append((t, L, workers))
        self.kw = kw
        s = {"mean": 1e6, "se": 1e4, "paths": paths, "width": [1.0] * t,
             "quadrants": {"A0": 1e6}}
        row = ({"t": t, "L": L, "saved_frac": {"cube-pair": 0.5}}
               if shadow and 4 <= L <= 7 else None)
        return s, row

    def run_job(self, *extra):
        out = os.path.join(self.tmp, "out")
        args = [out, "--enum-q", self.exe, "--t-min", "14", "--t-max", "14",
                "--l-min", "3", "--l-max", "5", "--workers", "7", *extra]
        return self.sj.main(args), out

    def test_done_merges_and_passes_workers(self):
        rc, out = self.run_job()
        self.assertEqual(rc, 0)
        self.assertEqual([c[:2] for c in self.calls], [(14, 3), (14, 4), (14, 5)])
        self.assertTrue(all(c[2] == 7 for c in self.calls))
        with open(os.path.join(out, "summary.json")) as f:
            self.assertEqual(json.load(f)["verdict"], "DONE")
        with open(os.path.join(out, "sampler_data.json")) as f:
            data = json.load(f)
        got = {(c["t"], c["L"]): c for c in data["cells"]}
        self.assertEqual(got[(14, 4)]["sampled_log10"], 6.0)
        self.assertEqual(data["sounding"]["where"], "fleet")
        self.assertIn("cube-pair", data["sounding"]["shadow_median_saved_frac"])

    def test_restart_skips_finished_cells(self):
        self.run_job()
        self.calls.clear()
        rc, out = self.run_job()
        self.assertEqual(rc, 0)
        self.assertEqual(self.calls, [])
        self.assertTrue(os.path.exists(os.path.join(out, "sampler_data.json")))

    def test_stop_request_keeps_finished_cell_and_exits_75(self):
        def stopping(enum_q, t, L, paths, shadow, workers=4, **kw):
            self.sj.stop_requested = True
            return self.fake(enum_q, t, L, paths, shadow, workers)
        self.sr.sample_unit = stopping
        rc, out = self.run_job()
        self.assertEqual(rc, 75)
        self.assertEqual(os.listdir(os.path.join(out, "cells")), ["t14_L03.json"])
        self.assertFalse(os.path.exists(os.path.join(out, "sampler_data.json")))

    def test_limit_ends_incomplete_and_merges_nothing(self):
        rc, out = self.run_job("--limit-min", "0")
        self.assertEqual(rc, 4)
        self.assertEqual(self.calls, [])
        with open(os.path.join(out, "summary.json")) as f:
            self.assertEqual(json.load(f)["verdict"], "INCOMPLETE")
        self.assertFalse(os.path.exists(os.path.join(out, "sampler_data.json")))

    def test_default_arm_is_prod(self):
        self.run_job()
        self.assertEqual(self.kw, {"arm": "prod", "seed_base": 1000})

    def test_comparison_arm_merges_nothing(self):
        rc, out = self.run_job("--arm", "companion", "--seed-base", "5000")
        self.assertEqual(rc, 0)
        self.assertEqual(self.kw, {"arm": "companion", "seed_base": 5000})
        self.assertFalse(os.path.exists(os.path.join(out, "sampler_data.json")))
        with open(os.path.join(out, "summary.json")) as f:
            summary = json.load(f)
        self.assertEqual((summary["verdict"], summary["arm"], summary["merged"]), ("DONE", "companion", False))

    def test_bad_arguments_exit_2(self):
        self.assertEqual(self.sj.main([self.tmp, "--arm", "nope"]), 2)
        self.assertEqual(self.sj.main([self.tmp, "--workers", "0"]), 2)
        self.assertEqual(self.sj.main([self.tmp, "--l-min", "9", "--l-max", "2"]), 2)

    def test_dry_run_writes_nothing(self):
        out = os.path.join(self.tmp, "dry")
        self.assertEqual(self.sj.main([out, "--dry-run"]), 0)
        self.assertFalse(os.path.exists(out))

    @unittest.skipUnless(shutil.which("gcc"), "needs gcc to build enum_q")
    def test_real_binary_companion_arm(self):
        self.sr.sample_unit = self._real
        out = os.path.join(self.tmp, "real-companion")
        rc = self.sj.main([out, "--t-min", "8", "--t-max", "8", "--l-min", "4",
                           "--l-max", "4", "--paths-per-slice", "20",
                           "--workers", "2", "--arm", "companion"])
        self.assertEqual(rc, 0)
        with open(os.path.join(out, "cells", "t08_L04.json")) as f:
            cell = json.load(f)
        self.assertEqual(cell["sampled"]["arm"], "companion")
        self.assertEqual(set(cell["sampled"]["quadrant_se"]), {"A0", "A1", "B0", "B1"})

    @unittest.skipUnless(shutil.which("gcc"), "needs gcc to build enum_q")
    def test_real_binary_one_small_cell(self):
        self.sr.sample_unit = self._real
        out = os.path.join(self.tmp, "real")
        rc = self.sj.main([out, "--t-min", "8", "--t-max", "8", "--l-min", "4",
                           "--l-max", "4", "--paths-per-slice", "20",
                           "--workers", "2", "--shadow", ""])
        self.assertEqual(rc, 0)
        with open(os.path.join(out, "cells", "t08_L04.json")) as f:
            cell = json.load(f)
        self.assertGreater(cell["sampled"]["mean"], 0)

class SamplerFeedTest(unittest.TestCase):
    """analysis/sampler_feed.py: the dashboard's cell files for a sampled run."""

    def setUp(self):
        import sounding_job
        import sounding_refresh
        self.sj, self.sr = sounding_job, sounding_refresh
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.out = os.path.join(self.tmp, "out")
        with open(os.path.join(self.tmp, "program.json"), "w") as f:
            f.write("{}")          # the program runner leaves this next to {out}
        self.exe = os.path.join(self.tmp, "fake_enum_q")
        with open(self.exe, "wb") as f:
            f.write(b"x")
        self.seen = []
        self._real = self.sr.sample_unit
        self.sr.sample_unit = self.fake
        self.addCleanup(setattr, self.sr, "sample_unit", self._real)
        self.sj.stop_requested = False
        self.addCleanup(setattr, self.sj, "stop_requested", False)

    def fake(self, enum_q, t, L, paths, shadow, workers=4, on_begin=None, on_done=None, **kw):
        for case, delta in sampler_feed_cases():
            on_begin(case, delta)
            # While a quadrant is sampled its checkpoint exists, and only its own.
            names = sorted(os.listdir(os.path.join(self.tmp, "ckpt")))
            self.seen.append((t, L, case, delta, names))
            on_done(case, delta, 0.5)
        s = {"mean": 1e6, "se": 1e4, "paths": paths, "width": [1.0] * t, "quadrants": {"A0": 1e6}}
        return s, None

    def job(self, *extra):
        return self.sj.main([self.out, "--enum-q", self.exe, "--t-min", "14", "--t-max", "14",
                             "--l-min", "3", "--l-max", "4", "--workers", "2", *extra])

    def read(self, name):
        with open(os.path.join(self.tmp, name)) as f:
            return json.load(f) if name.endswith(".json") else [json.loads(x) for x in f]

    def test_run_json_lists_four_quadrants_per_cell_and_says_sampled(self):
        self.assertEqual(self.job(), 0)
        run = self.read("run.json")
        self.assertEqual(run["work"], "program")
        self.assertIs(run["sampled"], True)
        self.assertEqual(len(run["cells"]), 8)
        self.assertEqual({tuple(c[:2]) for c in run["cells"]}, {("A", 14), ("B", 14)})
        self.assertEqual({c[3] for c in run["cells"]}, {3, 4})

    def test_each_quadrant_is_active_then_done_and_rows_say_sampled(self):
        self.assertEqual(self.job(), 0)
        self.assertEqual(len(self.seen), 8)
        for t, L, case, delta, names in self.seen:
            self.assertEqual(names, ["split_%s_%d_%d_%d.json" % (case, t, delta, L)])
        rows = self.read("results.jsonl")
        self.assertEqual(len(rows), 8)
        self.assertTrue(all(r["sampled"] is True and r["Q_count"] == 0 for r in rows))
        self.assertEqual(os.listdir(os.path.join(self.tmp, "ckpt")), [])
        st = self.read("stages.json")
        self.assertEqual((st["result"], st["done"], st["total"], st["cells_done"], st["cells"]),
                         ("passed", 2, 2, 8, 8))
        self.assertIs(st["sampled"], True)

    def test_restart_does_not_repeat_rows(self):
        self.job()
        self.job()
        self.assertEqual(len(self.read("results.jsonl")), 8)
        self.assertEqual(self.read("stages.json")["done"], 2)

    def test_stop_and_limit_are_said(self):
        self.assertEqual(self.job("--limit-min", "0"), 4)
        self.assertEqual(self.read("stages.json")["result"], "INCOMPLETE")
        shutil.rmtree(self.out)
        for f in ("results.jsonl", "run.json", "stages.json"):
            if os.path.exists(os.path.join(self.tmp, f)):
                os.remove(os.path.join(self.tmp, f))

        def stopping(*a, **k):
            self.sj.stop_requested = True
            return self.fake(*a, **k)
        self.sr.sample_unit = stopping
        self.assertEqual(self.job(), 75)
        self.assertEqual(self.read("stages.json")["result"], "stopped")

    def test_no_feed_outside_a_program_job(self):
        os.remove(os.path.join(self.tmp, "program.json"))
        self.sr.sample_unit = lambda *a, **k: self.fake_plain(*a)
        self.assertEqual(self.job(), 0)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "run.json")))

    def fake_plain(self, enum_q, t, L, paths, shadow, workers=4):
        return {"mean": 1e6, "se": 1e4, "paths": paths, "width": [1.0] * t, "quadrants": {}}, None

    def test_shadow_run_holds_back_b1(self):
        """B1 is done only after its shadow run, so the cell is not drawn finished too early."""
        events = []

        def fake_cell(enum_q, case, delta, t, L, paths, shadow="", workers=4, **kw):
            events.append(("cell", case, delta, bool(shadow)))
            slices = [{"mean": 10.0, "shadow": {"cube-pair": 0.5, "endpoint-dual": 0.25}}]
            return {"mean": 10.0, "se": 1.0, "paths": paths, "width": [1.0] * t, "slices": slices}
        real = self.sr.sounding_run.cell
        self.sr.sounding_run.cell = fake_cell
        self.addCleanup(setattr, self.sr.sounding_run, "cell", real)
        self._real(self.exe, 14, 5, 10, "cube-pair,endpoint-dual", 2,
                   on_begin=lambda c, d: events.append(("begin", c, d)),
                   on_done=lambda c, d, s: events.append(("done", c, d)))
        order = [e for e in events if e[0] != "cell" or e[3]]
        self.assertLess(events.index(("cell", "B", 1, True)), events.index(("done", "B", 1)))
        self.assertLess(events.index(("done", "A", 0)), events.index(("begin", "B", 1)))
        self.assertEqual(sum(1 for e in events if e == ("done", "B", 1)), 1)
        self.assertTrue(order)

    def test_marks_are_the_ones_suite_py_writes(self):
        import re
        with open(os.path.join(REPO, "rust", "certsearch", "suite.py"), encoding="utf-8") as f:
            block = re.search(r"^SHOWS = \{(.*?)\}", f.read(), re.S | re.M).group(1)
        want = {k: v == "True" for k, v in re.findall(r"'(\w+)': (True|False)", block)}
        import sampler_feed
        self.assertEqual(sampler_feed.SHOWS, want)


def sampler_feed_cases():
    import sampler_feed
    return sampler_feed.CASES

class SamplerFeedWatcherTest(unittest.TestCase):
    """The dashboard's own reader (muse-resume/pipeline/watch_status.py) understands the files."""

    def test_watcher_sees_done_pending_and_active_cells(self):
        sys.path.insert(0, os.path.join(REPO, "muse-resume", "pipeline"))
        import sampler_feed
        import watch_status as ws
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        old = ws.TEST_DIR
        self.addCleanup(setattr, ws, "TEST_DIR", old)
        feed = sampler_feed.SamplerFeed(d, [(14, 2), (14, 3), (15, 2)])
        feed.start()
        for case, delta in sampler_feed.CASES:
            feed.begin(14, 2, case, delta)
            feed.done(14, 2, case, delta, 1.0)
        feed.unit_done(14, 2, 4.0)
        feed.begin(14, 3, "A", 0)
        ws.TEST_DIR = d
        ws._run_file["sig"] = None
        state = ws._test_run_state()
        self.assertEqual(state["run"]["work"], "program")
        self.assertIs(state["run"]["stages"]["sampled"], True)
        self.assertEqual((state["run"]["total"], state["run"]["done"]), (12, 4))
        rows = {r["t"]: r["cells"] for r in state["run"]["rows"]}
        self.assertEqual(rows[14]["A0"][:2], "dp")      # L=2 done, L=3 still to do
        self.assertEqual(rows[15]["B1"][:1], "p")
        self.assertEqual([(a["case"], a["t"], a["delta"], a["L"]) for a in state["work"]["active_tasks"]],
                         [("A", 14, 0, 3)])



class SamplerArmTest(unittest.TestCase):
    """analysis/sounding_run.py arms (looking-glass phase 0): what each slice asks enum_q for."""

    def slice_call(self, arm, case="B", delta=1, t=14, L=6, e1=60, seed_base=1000):
        import sounding_run
        seen = {}

        def fake_run(argv, env=None, **kw):
            seen["argv"], seen["env"] = argv, env
            raise RuntimeError("stop after the call")
        real = sounding_run.subprocess.run
        sounding_run.subprocess.run = fake_run
        try:
            with self.assertRaises(RuntimeError):
                sounding_run.run_slice(("enum_q", case, delta, t, L, e1, 10, "", arm, seed_base))
        finally:
            sounding_run.subprocess.run = real
        return seen["argv"][1:], seen["env"]

    def test_prod_unchanged(self):
        argv, env = self.slice_call("prod")
        self.assertEqual(argv, ["14", "6", "24", "1", "60", "60", "1", "0", "1", "0"])
        self.assertEqual((env["ENUM_Q_MODE"], env["ENUM_Q_SAMPLE_SEED"]), ("B1", "1060"))

    def test_old_eight_field_job_is_prod(self):
        import sounding_run
        seen = {}

        def fake_run(argv, env=None, **kw):
            seen["env"] = env
            raise RuntimeError("stop")
        real = sounding_run.subprocess.run
        sounding_run.subprocess.run = fake_run
        try:
            with self.assertRaises(RuntimeError):
                sounding_run.run_slice(("enum_q", "A", 0, 14, 6, 60, 10, ""))
        finally:
            sounding_run.subprocess.run = real
        self.assertEqual(seen["env"]["ENUM_Q_MODE"], "A0")

    def test_raw_same_slice_raw_mode(self):
        argv, env = self.slice_call("raw", seed_base=5000)
        self.assertEqual(argv, ["14", "6", "24", "1", "60", "60", "1", "0", "1", "0"])
        self.assertEqual((env["ENUM_Q_MODE"], env["ENUM_Q_SAMPLE_SEED"]), ("RAW", "5060"))

    def test_companion_slice(self):
        argv, env = self.slice_call("companion", case="A", delta=0, t=14, L=6, e1=None)
        m, e1 = 15, 4 * 15 + 2 - 6 - 4
        self.assertEqual(argv, [str(m), "2", str(e1 + 1), "2", str(e1), str(e1), "1", "0", "1", "0"])
        self.assertEqual((env["ENUM_Q_MODE"], env["ENUM_Q_SAMPLE_SEED"]), ("RAW", str(1000 + e1)))

    def test_companion_slice_matches_real_units(self):
        """D1 on the 937 units: W~ has degree m, leading 2, and -w_1 = E1 + 4 - 2k (E1 is the k = 2 value)."""
        import sounding_run
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "root_coordinate_cuts", "data", "units1.json")
        with open(path, encoding="utf-8-sig") as f:
            units = json.load(f)
        self.assertEqual(len(units), 937)
        for u in units:
            m, e1 = sounding_run.companion_slice(u["case"][0], int(u["case"][1]), u["t"], u["L"])
            self.assertEqual((len(u["Wt"]) - 1, u["Wt"][0], -u["Wt"][1]), (m, 2, e1 + 4 - 2 * u["k"]), u["case"])

    def test_unknown_arm_refused(self):
        import sounding_run
        with self.assertRaises(ValueError):
            sounding_run.cell("enum_q", "B", 1, 14, 6, 10, arm="nope")
