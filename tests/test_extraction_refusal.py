"""Synthetic tests for pack/direction extraction, refusal log,
rewalk cleanup, and multi_daily settlement guards."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine import abc as abc_mod
from engine import commands as cmd
from engine import config as config_mod
from engine.cockpit import cockpit_checksum
from engine.refusal import run_refusal_list, run_refusal_log
from engine.store import Paths

DEMO = ROOT / "examples" / "demo"


def row(seg, date, scene, participants, adopted="normal"):
    return {
        "segment_id": seg,
        "date": date,
        "scene": scene,
        "participants": participants,
        "ceiling_tier": None,
        "adopted": adopted,
    }


class TestPrecedentSlice(unittest.TestCase):
    def test_intersection_scene_and_protagonist_only_excluded(self):
        rows = [
            row("D1-T1", "2026-01-01", "work", ["CHAR-001", "CHAR-002"]),
            row("D1-T2", "2026-01-01", "home", ["CHAR-001"]),
            row("D1-T3", "2026-01-02", "commute", ["CHAR-001", "CHAR-003"]),
            row("D1-T4", "2026-01-02", "work", ["CHAR-001", "CHAR-003"],
                adopted="open"),
        ]
        current = {"participants": ["CHAR-001", "CHAR-002"],
                   "activity": "commute"}
        sliced, summary = cmd._slice_precedent_index(rows, current)
        # CHAR-002 intersection (D1-T1) + scene match (D1-T3);
        # protagonist-only and unrelated rows stay out.
        self.assertEqual([r["segment_id"] for r in sliced],
                         ["D1-T1", "D1-T3"])
        self.assertEqual(summary["total_rows"], 4)
        self.assertEqual(summary["sliced_rows"], 2)
        self.assertEqual(summary["by_adopted"],
                         {"open": 1, "normal": 3, "conservative": 0})

    def test_limit_40_most_recent_by_date_chronological(self):
        rows = [
            row("D%d-T1" % i, "2026-01-%02d" % (i % 28 + 1), "work",
                ["CHAR-001", "CHAR-002"])
            for i in range(50)
        ]
        current = {"participants": ["CHAR-001", "CHAR-002"],
                   "activity": "work"}
        sliced, summary = cmd._slice_precedent_index(rows, current)
        self.assertEqual(len(sliced), 40)
        self.assertEqual(summary["sliced_rows"], 40)
        dates = [r["date"] for r in sliced]
        self.assertEqual(dates, sorted(dates))


class TestCompartmentExcerpt(unittest.TestCase):
    def setUp(self):
        config_mod.bind(DEMO)

    def tearDown(self):
        config_mod.bind(None)

    def test_digest_omitted_checksum_binds_full_record(self):
        record = {
            "character_id": "CHAR-001",
            "active_factors": [],
            "longterm_memory": {
                "people": {},
                "feeling": {"text": "calm", "updated": "2026-01-01"},
            },
            "narrative_digest": "a long private digest",
        }
        with tempfile.TemporaryDirectory() as td:
            comp_dir = Path(td) / "compartments"
            comp_dir.mkdir()
            (comp_dir / "CHAR-001.json").write_text(
                json.dumps(record), encoding="utf-8")
            section = cmd._direction_compartment_section(
                Paths(td), {"participants": ["CHAR-001", "CHAR-002"]})
        self.assertTrue(section["present"])
        self.assertTrue(section["record_excerpt"])
        self.assertEqual(section["omitted_fields"], ["narrative_digest"])
        self.assertNotIn("narrative_digest", section["record"])
        self.assertEqual(section["checksum"], cockpit_checksum(record))

    def test_absent_record_still_excerpt_marked(self):
        with tempfile.TemporaryDirectory() as td:
            section = cmd._direction_compartment_section(
                Paths(td), {"participants": ["CHAR-001"]})
        self.assertFalse(section["present"])
        self.assertIsNone(section["record"])
        self.assertIsNone(section["checksum"])
        self.assertTrue(section["record_excerpt"])


class TestRefusalLog(unittest.TestCase):
    def test_empty_list_no_file(self):
        with tempfile.TemporaryDirectory() as td:
            payload, _, _ = run_refusal_list(td)
        self.assertEqual(payload["entries"], [])
        self.assertEqual(payload["summary"]["refusal_rate"], 0)

    def test_log_append_and_list_summary_via_cli(self):
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "demo"
            shutil.copytree(DEMO, dest)
            for outcome, attempt in (("refused", 1), ("passed", 2)):
                out = subprocess.run(
                    [sys.executable, "engine.py", "refusal", "log",
                     str(dest), "--segment", "D1-T1", "--step", "beats",
                     "--channel", "executor-a", "--attempt", str(attempt),
                     "--outcome", outcome,
                     "--files-read", "pack.json, intent.json"],
                    cwd=ROOT, text=True, capture_output=True, check=True)
                self.assertTrue(json.loads(out.stdout)["ok"])
            out = subprocess.run(
                [sys.executable, "engine.py", "refusal", "list", str(dest)],
                cwd=ROOT, text=True, capture_output=True, check=True)
            payload = json.loads(out.stdout)
            self.assertEqual(len(payload["entries"]), 2)
            self.assertEqual(payload["entries"][0]["files_read"],
                             ["pack.json", "intent.json"])
            self.assertEqual(payload["summary"]["by_outcome"],
                             {"refused": 1, "passed": 1})
            self.assertEqual(payload["summary"]["refusal_rate"], 0.5)

    def test_segment_and_since_filters(self):
        with tempfile.TemporaryDirectory() as td:
            run_refusal_log(td, "D1-T1", "beats", "executor-a", 1, "refused")
            run_refusal_log(td, "D1-T2", "direction", "executor-b", 1,
                            "timeout")
            payload, _, _ = run_refusal_list(td, segment="D1-T2")
            self.assertEqual(len(payload["entries"]), 1)
            self.assertEqual(payload["entries"][0]["outcome"], "timeout")
            payload, _, _ = run_refusal_list(td, since="2999-01-01")
            self.assertEqual(payload["entries"], [])

    def test_bad_outcome_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(Exception):
                run_refusal_log(td, "D1-T1", "beats", "executor-a", 1,
                                "maybe")


class TestPackSlices(unittest.TestCase):
    def setUp(self):
        config_mod.bind(DEMO)

    def tearDown(self):
        config_mod.bind(None)

    def test_progression_actor_slice_own_row_only(self):
        section = {
            "scene_class": "work",
            "pairs": {"CHAR-002": {"band": 1}, "CHAR-003": {"band": 2}},
            "abc_coordinates": {"CHAR-002": {}, "CHAR-003": {}},
            "axis_s_coordinates": {"CHAR-002": "S1", "CHAR-003": "S2"},
            "scene_coordinates": {
                "work": {"CHAR-002": {"b": 1}, "CHAR-003": {"b": 2}},
                "home": {"CHAR-003": {"b": 1}},
            },
        }
        sliced = cmd._progression_actor_slice(section, "CHAR-002")
        self.assertEqual(list(sliced["pairs"]), ["CHAR-002"])
        self.assertEqual(list(sliced["axis_s_coordinates"]), ["CHAR-002"])
        self.assertEqual(sliced["scene_coordinates"],
                         {"work": {"CHAR-002": {"b": 1}}})
        self.assertEqual(sliced["scene_class"], "work")

    def test_abc_table_excerpt_spec_slicing(self):
        table, _sha = abc_mod.load_table(DEMO)
        whole = cmd._abc_table_excerpt(table)
        sliced = cmd._abc_table_excerpt(
            table, {"A1": {"b_lo": 1, "b_hi": 1, "c_cap": 0}})
        self.assertEqual(list(sliced), ["A1"])
        self.assertEqual(list(sliced["A1"]), ["1"])
        self.assertEqual(len(sliced["A1"]["1"]["rungs"]), 1)
        self.assertGreater(len(whole["A1"]), 1)

    def test_abc_actor_section_direction_columns_only(self):
        current = {
            "segment_id": "D1-T1",
            "participants": ["CHAR-001", "CHAR-002"],
            "direction": {"abc_columns": {"A1": {"b_ceiling": 1,
                                                 "c_target": 0}}},
        }
        section = cmd._abc_actor_section(Paths(DEMO), current, "CHAR-002")
        self.assertEqual(list(section["table"]), ["A1"])
        self.assertEqual(list(section["table"]["A1"]), ["0", "1"])
        self.assertEqual(len(section["table"]["A1"]["1"]["rungs"]), 1)

    def test_axes_actor_section_none_without_ceiling(self):
        current = {"segment_id": "D1-T1",
                   "participants": ["CHAR-001", "CHAR-002"],
                   "direction": {}}
        self.assertIsNone(
            cmd._axes_section(Paths(DEMO), current, actor="CHAR-002"))

    def test_axes_actor_section_sliced_to_ceiling(self):
        current = {
            "segment_id": "D1-T1",
            "participants": ["CHAR-001", "CHAR-002"],
            "direction": {"s_ceiling": {"CHAR-002": "S1"}},
        }
        section = cmd._axes_section(Paths(DEMO), current, actor="CHAR-002")
        self.assertIsNotNone(section)
        self.assertEqual([r["rung"] for r in section["axis_s_rungs"]],
                         ["S1"])
        self.assertNotIn("axis_z_rungs", section)
        self.assertEqual(list(section["axis_s_coordinates"]), ["CHAR-002"])


class TestMultiDailyGuards(unittest.TestCase):
    def setUp(self):
        config_mod.bind(DEMO)

    def tearDown(self):
        config_mod.bind(None)

    def _daily_datadir(self, td):
        dest = Path(td) / "demo"
        shutil.copytree(DEMO, dest)
        work = dest / "work" / "D1-T1"
        work.mkdir(parents=True, exist_ok=True)
        (work / "pipeline.json").write_text(
            json.dumps({"stage": "scripted",
                        "segment_class": "multi_daily"}),
            encoding="utf-8")
        (work / "stimulus.json").write_text(
            json.dumps({"facts": [], "claims": [],
                        "shame_events": [{"id": "h1"}]}),
            encoding="utf-8")
        return dest

    def test_stimulus_and_shame_reads_empty_for_daily(self):
        with tempfile.TemporaryDirectory() as td:
            dest = self._daily_datadir(td)
            paths = Paths(dest)
            current = {"segment_id": "D1-T1",
                       "participants": ["CHAR-001", "CHAR-002"]}
            self.assertEqual(
                cmd._read_stimulus_doc(paths, current, {}), ([], []))
            self.assertEqual(cmd._read_shame_events(paths, current), [])


class TestRewalkCleanup(unittest.TestCase):
    def test_apply_plan_deletes_stimulus_and_emptied_beats(self):
        writes, deletes = [], []

        class FakeTx:
            def write_json(self, rel, doc):
                writes.append(rel)

            def delete(self, rel):
                deletes.append(rel)

        plan = {
            "archive": {"perturbation_id": "P1"},
            "compartment_rewrites": {},
            "compartment_creates": {},
            "package_deletes": ["work/D1-T1/packages/CHAR-002__g1.json"],
            "stimulus_deletes": ["work/D1-T1/stimulus.json",
                                 "work/D1-T1/compute.json"],
            "beats_kept": [],
        }
        cmd._apply_rewalk_plan(FakeTx(), Paths(DEMO), "D1-T1", plan)
        self.assertIn("work/D1-T1/stimulus.json", deletes)
        self.assertIn("work/D1-T1/compute.json", deletes)
        self.assertIn("work/D1-T1/beats.json", deletes)


if __name__ == "__main__":
    unittest.main()
