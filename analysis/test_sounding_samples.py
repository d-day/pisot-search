"""Sample library: immutable samples, index, metadata, migration shape."""
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sounding_refresh as sr

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def fake_meta(sid="2026-12-29-test", **kw):
    meta = {"id": sid, "date": "2026-12-29", "label": "test",
            "timestamp": "2026-12-29T00:00:00+00:00", "git_sha": "abc1234",
            "enum_q_version": 4, "settings": {"ENUM_Q_CUBE_PAIR": "0"},
            "paths_per_slice": 2000, "paths": 300,
            "seed": {"scheme": "1000+e1", "base": 1000},
            "scope": {"t_min": 14, "t_max": 14, "l_min": 2, "l_max": 3},
            "shadow": ["cube-pair"], "where": "local",
            "wall_sec": 3, "cpu_sec": None}
    meta.update(kw)
    return meta


def fake_sample(sid="2026-12-29-test", **kw):
    sampled = {(14, 2): {"mean": 1e8, "se": 1e6, "paths": 100,
                         "width": [10.0, 100.0],
                         "quadrants": {"A0": 1e7, "B1": 1e7}},
               (14, 3): {"mean": 1e9, "se": 1e7, "paths": 200,
                         "width": [10.0, 0.0], "quadrants": {"A0": 1e8}}}
    shadow = [{"t": 14, "L": 4, "saved_frac": {"cube-pair": 0.5}},
              {"t": 14, "L": 5, "saved_frac": {"cube-pair": 0.7}}]
    return sr.build_sample(fake_meta(sid, **kw), sampled, shadow)


class BuildSampleTest(unittest.TestCase):
    def test_cell_row_and_shadow_shape(self):
        s = fake_sample()
        cell = s["cells"][0]
        self.assertEqual((cell["t"], cell["L"], cell["log10"]), (14, 2, 8.0))
        self.assertEqual(cell["rel_se"], 0.01)
        self.assertEqual(cell["quadrants"], {"A0": 7.0, "B1": 7.0})
        self.assertEqual(cell["width_log10"], [1.0, 2.0])
        self.assertEqual(s["cells"][1]["width_log10"], [1.0, None])
        self.assertEqual(len(s["row_totals"]), 1)
        self.assertEqual(s["row_totals"][0]["paths"], 300)
        self.assertAlmostEqual(s["row_totals"][0]["log10"], 9.04, places=2)
        self.assertEqual(s["shadow"]["median_saved_frac"], {"cube-pair": 0.6})
        self.assertEqual(len(s["shadow"]["per_cell"]), 2)

    def test_metadata_carried_through(self):
        meta = fake_sample()["metadata"]
        for key in ("timestamp", "git_sha", "enum_q_version", "settings",
                    "paths_per_slice", "seed", "scope", "shadow", "where",
                    "wall_sec"):
            self.assertIn(key, meta)


class SettingsTest(unittest.TestCase):
    def test_parse_and_capture(self):
        self.assertEqual(sr.parse_settings(["ENUM_Q_CUBE_PAIR=0"]),
                         {"ENUM_Q_CUBE_PAIR": "0"})
        with self.assertRaises(ValueError):
            sr.parse_settings(["CUBE_PAIR=0"])
        with self.assertRaises(ValueError):
            sr.parse_settings(["ENUM_Q_CUBE_PAIR"])
        env = {"ENUM_Q_LAT": "0", "ENUM_Q_MODE": "B1",
               "ENUM_Q_SAMPLE_SEED": "7", "PATH": "/bin"}
        got = sr.capture_env_settings(env, {"ENUM_Q_CUBE_PAIR": "0"})
        # Per-slice vars sounding_run sets itself are not settings.
        self.assertEqual(got, {"ENUM_Q_CUBE_PAIR": "0", "ENUM_Q_LAT": "0"})

    def test_slug_and_id(self):
        self.assertEqual(sr.sample_id("2026-12-29", "Fleet 2000!"),
                         "2026-12-29-fleet-2000")
        with self.assertRaises(ValueError):
            sr.slugify("!!!")


class WriteSampleTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)

    def test_write_appends_index(self):
        path = sr.write_sample(self.dir, fake_sample(), pin_baseline=True)
        self.assertTrue(os.path.exists(path))
        index = sr.read_index(self.dir)
        self.assertEqual(len(index), 1)
        entry = index[0]
        self.assertEqual(entry["file"], "2026-12-29-test.json")
        self.assertEqual(entry["settings"], {"ENUM_Q_CUBE_PAIR": "0"})
        self.assertTrue(entry["pinned_baseline"])

    def test_immutable_second_write_refused_and_file_unchanged(self):
        path = sr.write_sample(self.dir, fake_sample())
        with open(path, "rb") as f:
            before = f.read()
        with self.assertRaises(FileExistsError):
            sr.write_sample(self.dir, fake_sample())
        with open(path, "rb") as f:
            self.assertEqual(f.read(), before)
        self.assertEqual(len(sr.read_index(self.dir)), 1)

    def test_index_only_entry_also_blocks(self):
        sr.write_sample(self.dir, fake_sample())
        os.remove(os.path.join(self.dir, "2026-12-29-test.json"))
        with self.assertRaises(FileExistsError):
            sr.write_sample(self.dir, fake_sample())

    def test_pinning_unpins_previous(self):
        sr.write_sample(self.dir, fake_sample(), pin_baseline=True)
        sr.write_sample(self.dir, fake_sample("2026-12-30-test2",
                                              date="2026-12-30", label="test2"),
                        pin_baseline=True)
        index = sr.read_index(self.dir)
        self.assertEqual([e["pinned_baseline"] for e in index],
                         [False, True])


class MigrationTest(unittest.TestCase):
    def fixture(self):
        return {
            "cells": [{"t": 14, "L": 2, "state": "ready",
                       "sampled_log10": 8.01, "sampled_rel_se": 0.057,
                       "paths": 122000, "width_log10": [1.72, None],
                       "quadrants": {"A0": 7.12}},
                      {"t": 8, "L": 2, "state": "measured"}],
            "progress": [{"t": 14, "current_log10": 12.94,
                          "rel_se": 0.039, "paths": 1974000}],
            "sounding": {"where": "fleet: oci-e5-ad1, job sampler-1",
                         "paths": 8922000, "paths_per_slice": 2000,
                         "wall_sec": 243, "cpu_sec": 1944,
                         "commit": "9b5df034",
                         "shadow_median_saved_frac": {"cube-pair": 0.745}}}

    def test_migration_copies_real_values_and_names_gaps(self):
        s = sr.sample_from_sampler_data(self.fixture(), "fleet-2000",
                                        "2026-12-29")
        self.assertEqual(s["id"], "2026-12-29-fleet-2000")
        self.assertEqual(len(s["cells"]), 1)  # unsampled cell left out
        self.assertEqual(s["cells"][0]["log10"], 8.01)
        self.assertEqual(s["row_totals"][0]["log10"], 12.94)
        self.assertEqual(s["shadow"]["median_saved_frac"],
                         {"cube-pair": 0.745})
        self.assertEqual(s["shadow"]["per_cell"], [])
        meta = s["metadata"]
        self.assertEqual(meta["git_sha"], "9b5df034")
        self.assertEqual(meta["settings"], {})
        self.assertTrue(any("not recorded" in n for n in meta["notes"]))

    def test_shipped_library_matches_sampler_data(self):
        with open(os.path.join(REPO, "docs/sampler_data.json")) as f:
            data = json.load(f)
        index = sr.read_index(os.path.join(REPO, "docs", "samples"))
        self.assertGreaterEqual(len(index), 1)
        entry = index[0]
        self.assertEqual(entry["id"], "2026-12-29-fleet-2000")
        self.assertTrue(entry["pinned_baseline"])
        with open(os.path.join(REPO, "docs", "samples", entry["file"])) as f:
            sample = json.load(f)
        real = {(c["t"], c["L"]): c for c in data["cells"]
                if "sampled_log10" in c}
        self.assertEqual(len(sample["cells"]), len(real))
        for cell in sample["cells"]:
            src = real[(cell["t"], cell["L"])]
            self.assertEqual(cell["log10"], src["sampled_log10"])
            self.assertEqual(cell["rel_se"], src["sampled_rel_se"])
            self.assertEqual(cell["quadrants"], src["quadrants"])
            self.assertEqual(cell["paths"], src["paths"])
        self.assertEqual(sample["metadata"]["paths"],
                         data["sounding"]["paths"])
        self.assertEqual(sample["metadata"]["git_sha"],
                         data["sounding"]["commit"])


if __name__ == "__main__":
    unittest.main()
