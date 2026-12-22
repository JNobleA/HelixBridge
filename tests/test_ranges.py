"""Catalog tests. Model ids and limits here are MOCK data, not real Helix ranges."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helixbridge.cli import main
from helixbridge.core import (
    HELIX_FLOOR_DEVICE_ID,
    Edit,
    HelixError,
    Library,
    Preset,
    apply_edits,
    inspect,
)
from helixbridge.ranges import Catalog, load_catalog, parse_catalog

MOCK_RANGES = {
    "HD2_MockDrive": {
        "Drive": [0.0, 1.0, "float"],
        "Tone": [0, 1, "float"],
        "Level": [-60.0, 12.0, "float"],
    },
    "HD2_MockCab": {"Mic": [0, 15, "int"], "LowCut": [19.9, 500.0, "float"]},
    "HD2_MockDelay": {"Mix": [0.0, 1.0, "float"], "SyncSelect1": [0, 18, "int"]},
}
SINGLE = 0.33000001311302185  # how exports store 0.33


def catalog(models=MOCK_RANGES):
    result = parse_catalog(json.dumps(models).encode())
    assert result.error is None, result.error
    return result


def document():
    """The shape of an ordinary export: few parameters carry a controller range."""

    def snapshot(drive, valid=True):
        return {
            "@name": "SNAP",
            "@valid": valid,
            "blocks": {"dsp0": {"block0": True, "block1": True}},
            "controllers": {
                "dsp0": {"block0": {"Drive": {"@fs_enabled": False, "@value": drive}}}
            },
        }

    return {
        "schema": "L6Preset",
        "version": 6,
        "data": {
            "device": HELIX_FLOOR_DEVICE_ID,
            "device_version": 58720256,
            "meta": {"application": "HX Edit", "name": "Lead"},
            "tone": {
                "global": {"@current_snapshot": 0, "@model": "@global_params"},
                "controller": {
                    "dsp0": {
                        "block0": {
                            "Drive": {"@controller": 19, "@min": 0.0, "@max": 1.0}
                        },
                        "block1": {"Mix": {"@controller": 2, "@min": 0.1, "@max": 0.6}},
                    }
                },
                "dsp0": {
                    "block0": {
                        "@model": "HD2_MockDrive",
                        "@enabled": True,
                        "@position": 0,
                        "Drive": SINGLE,
                        "Tone": 0.5,
                        "Level": 0,
                        "Unlisted": 0.5,
                        "Bright": True,
                    },
                    "block1": {
                        "@model": "HD2_MockDelay",
                        "@enabled": True,
                        "Mix": 0.25,
                        "SyncSelect1": 6,
                    },
                    "cab0": {"@model": "HD2_MockCab", "Mic": 3, "LowCut": 80.0},
                },
                "dsp1": {"block0": {"@model": "HD2_MockUnknown", "Drive": 0.5}},
                "snapshot0": snapshot(SINGLE),
                "snapshot1": snapshot(0.5),
                "snapshot2": snapshot(0.75),
            },
        },
    }


def preset(change=None):
    doc = document()
    if change:
        change(doc["data"], doc["data"]["tone"])
    return Preset.parse(json.dumps(doc, indent=1).encode())


class LoaderTests(unittest.TestCase):
    def test_valid(self):
        loaded = catalog()
        self.assertEqual(loaded.find("HD2_MockDrive", "Drive"), (0.0, 1.0, "float"))
        self.assertIn("3 model(s), 7 parameter(s)", loaded.describe())
        self.assertIsNone(parse_catalog(b"\xef\xbb\xbf{}").error)
        self.assertEqual(
            catalog({"M": {"P": [0.0, 5.0, "int"]}}).find("M", "P"), (0, 5, "int")
        )

    def test_exact_lookup_only(self):
        loaded = catalog()
        for model in ("hd2_mockdrive", "HD2_MockDrive ", "HD2_MockDriveMono", None, 5, []):
            with self.subTest(model=model):
                self.assertIsNone(loaded.find(model, "Drive"))
        self.assertIsNone(loaded.find("HD2_MockDrive", "drive"))

    def test_invalid_files(self):
        for data in (
            b"", b"{", b"[]", b"\xff", b"[" * 100_000,
            b'{"M": {}, "M": {}}',
            b'{"M": {"P": [0, 1, "int"], "P": [0, 2, "int"]}}',
            b'{"M": []}', b'{"": {}}',
            b'{"M": {"@enabled": [0, 1, "int"]}}',
            b'{"M": {"P": [0, 1]}}',
            b'{"M": {"P": [0, 1, "bool"]}}',
            b'{"M": {"P": [0, 1, []]}}',
            b'{"M": {"P": [1, 0, "float"]}}',
            b'{"M": {"P": [1, 1, "float"]}}',
            b'{"M": {"P": [false, true, "int"]}}',
            b'{"M": {"P": ["0", "1", "int"]}}',
            b'{"M": {"P": [null, 1, "float"]}}',
            b'{"M": {"P": [0, NaN, "float"]}}',
            b'{"M": {"P": [0, 1e999, "float"]}}',
            b'{"M": {"P": [0, 1' + b"0" * 400 + b', "int"]}}',
            b'{"M": {"P": [0.5, 3, "int"]}}',
        ):  # fmt: skip
            with self.subTest(data=data[:50]):
                loaded = parse_catalog(data)
                self.assertTrue(loaded.error)
                self.assertEqual(loaded.models, {})

    def test_load_from_disk(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "ranges.json"
            self.assertFalse(load_catalog(path).present)
            path.write_text(json.dumps(MOCK_RANGES), encoding="utf-8")
            self.assertEqual(load_catalog(path), catalog())
            path.write_text("oops", encoding="utf-8")
            self.assertIn("invalid", load_catalog(path).describe())

    def test_library_loads_lazily_and_once(self):
        with mock.patch("helixbridge.core.load_catalog", return_value=catalog()) as load:
            library = Library()
            load.assert_not_called()
            self.assertIs(library.catalog, library.catalog)
            load.assert_called_once_with()

    def test_installed_catalog_is_valid(self):
        """Passes without ranges.json; checks its format once it is supplied."""
        self.assertIsNone(load_catalog().error)


class InspectRangeTests(unittest.TestCase):
    def parameters(self, source=None, models=None):
        data = inspect(source or preset(), catalog=models or catalog())
        return data, {b["location"]: b["parameters"] for b in data["blocks"]}

    def test_provenance_and_type(self):
        data, blocks = self.parameters()
        self.assertIn("loaded", data["range_catalog"])
        self.assertEqual(
            blocks["dsp0.block0"]["Tone"]["range"],
            {"min": 0, "max": 1, "type": "float", "sources": {"catalog": [0, 1]}},
        )
        self.assertEqual(
            blocks["dsp0.block1"]["Mix"]["range"],
            {
                "min": 0.1,
                "max": 0.6,
                "type": "float",
                "sources": {"catalog": [0.0, 1.0], "controller": [0.1, 0.6]},
            },
        )
        self.assertEqual(blocks["dsp0.cab0"]["Mic"]["range"]["type"], "int")
        self.assertIsNone(blocks["dsp0.block0"]["Unlisted"]["range"])
        self.assertIsNone(blocks["dsp1.block0"]["Drive"]["range"])
        self.assertNotIn("range", blocks["dsp0.block0"]["Bright"])
        self.assertEqual(data["warnings"], [])

    def test_controller_only_range_has_unknown_type(self):
        _, blocks = self.parameters(models=Catalog())
        known = blocks["dsp0.block1"]["Mix"]["range"]
        self.assertIsNone(known["type"])
        self.assertEqual(list(known["sources"]), ["controller"])

    def test_conflict_is_reported_without_failing(self):
        _, blocks = self.parameters(preset(lambda d, t: t["dsp0"]["cab0"].update(Mic=99)))
        self.assertIn("stale", blocks["dsp0.cab0"]["Mic"]["range_conflict"])
        self.assertNotIn("range", blocks["dsp0.cab0"]["Mic"])

    def test_invalid_catalog_warns(self):
        data, blocks = self.parameters(models=parse_catalog(b"{"))
        self.assertIn("invalid", data["range_catalog"])
        self.assertEqual(sum("ranges.json" in w for w in data["warnings"]), 1)
        self.assertIsNone(blocks["dsp0.block0"]["Tone"]["range"])


class EditRangeTests(unittest.TestCase):
    def apply(self, *edits, source=None, models=None):
        _, report = apply_edits(source or preset(), list(edits), models or catalog())
        return {c["path"]: c["after"] for c in report["changes"]}, report

    def refuse(self, edit, message, source=None, models=None):
        with self.assertRaisesRegex(HelixError, message):
            apply_edits(source or preset(), [edit], models or catalog())

    def test_catalog_supplies_the_range(self):
        changes, report = self.apply(Edit("dsp0", "block0", "Tone", 0.6))
        self.assertEqual(changes, {"data.tone.dsp0.block0.Tone": 0.6})
        self.assertEqual(
            report["validation"],
            [
                {
                    "edit": "dsp0.block0.Tone",
                    "type": "number",
                    "range": {
                        "min": 0,
                        "max": 1,
                        "type": "float",
                        "sources": {"catalog": [0, 1]},
                    },
                }
            ],
        )
        self.refuse(Edit("dsp0", "block0", "Tone", 1.01), "outside the reviewed catalog")
        self.apply(Edit("dsp0", "block0", "Tone", 1))  # limits are inclusive

    def test_float_accepts_decimals_where_file_has_whole_number(self):
        changes, _ = self.apply(Edit("dsp0", "block0", "Level", -1.5))
        self.assertEqual(changes, {"data.tone.dsp0.block0.Level": -1.5})

    def test_int_refuses_decimals_even_when_allowed(self):
        self.refuse(Edit("dsp0", "cab0", "Mic", 3.5), "whole-number")
        self.refuse(Edit("dsp0", "cab0", "Mic", 3.5, allow_decimal=True), "whole-number")
        self.refuse(Edit("dsp0", "cab0", "Mic", 16), "outside")
        changes, _ = self.apply(Edit("dsp0", "cab0", "Mic", 4.0))
        self.assertIs(type(changes["data.tone.dsp0.cab0.Mic"]), int)

    def test_int_keeps_float_storage(self):
        source = preset(lambda d, t: t["dsp0"]["cab0"].update(Mic=3.0))
        changes, _ = self.apply(Edit("dsp0", "cab0", "Mic", 4), source=source)
        self.assertIs(type(changes["data.tone.dsp0.cab0.Mic"]), float)

    def test_controller_range_is_intersected(self):
        self.apply(Edit("dsp0", "block1", "Mix", 0.5))
        self.refuse(Edit("dsp0", "block1", "Mix", 0.9), "stored in the file")

    def test_wider_controller_range_cannot_widen_catalog(self):
        def widen(_, tone):
            tone["controller"]["dsp0"]["block0"]["Drive"]["@max"] = 2.0

        source = preset(widen)
        self.refuse(Edit("dsp0", "block0", "Drive", 1.5, 2), "catalog", source)
        _, report = self.apply(Edit("dsp0", "block0", "Drive", 0.9, 2), source=source)
        self.assertEqual(report["validation"][0]["range"]["max"], 1.0)
        self.assertTrue(any("beyond" in w for w in report["warnings"]))

    def test_user_range_narrows_but_never_widens(self):
        self.refuse(Edit("dsp0", "block0", "Tone", 1.5, min=0, max=2), "catalog")
        self.refuse(Edit("dsp0", "block0", "Tone", 0.9, min=0, max=0.8), "supplied")
        _, report = self.apply(Edit("dsp0", "block0", "Tone", 0.7, min=-5, max=0.8))
        known = report["validation"][0]["range"]
        self.assertEqual((known["min"], known["max"]), (0, 0.8))
        self.assertEqual(set(known["sources"]), {"catalog", "user"})

    def test_disjoint_ranges_are_explained(self):
        self.refuse(Edit("dsp0", "block0", "Tone", 5, min=4, max=6), "no overlap")

        def disjoint(_, tone):
            tone["controller"]["dsp0"]["block1"]["Mix"].update({"@min": 5, "@max": 9})

        self.refuse(Edit("dsp0", "block1", "Mix", 0.5), "no overlap", preset(disjoint))

    def test_stale_base_value(self):
        source = preset(lambda d, t: t["dsp0"]["block0"].update(Tone=7.0))
        self.refuse(Edit("dsp0", "block0", "Tone", 0.5), "stale", source)
        # Supplying a range does not bypass the conflict.
        self.refuse(Edit("dsp0", "block0", "Tone", 7.5, min=0, max=10), "stale", source)

    def test_stale_value_in_another_snapshot(self):
        def change(_, tone):
            entry = tone["snapshot2"]["controllers"]["dsp0"]["block0"]["Drive"]
            entry["@value"] = 7.0

        self.refuse(Edit("dsp0", "block0", "Drive", 0.6, 2), "stale", preset(change))

    def test_type_conflicts(self):
        source = preset(lambda d, t: t["dsp0"]["cab0"].update(Mic=3.5))
        self.refuse(Edit("dsp0", "cab0", "Mic", 4), "whole numbers", source)
        models = catalog({"HD2_MockDrive": {"Bright": [0, 1, "int"]}})
        self.refuse(Edit("dsp0", "block0", "Bright", False), "true", models=models)

    def test_single_precision_rounding_is_not_stale(self):
        models = catalog({"HD2_MockDrive": {"Drive": [0.0, 0.6, "float"]}})

        def change(_, tone):
            tone["controller"] = {}
            for number, value in enumerate((0.6000000238418579, 0.5, 0.5)):
                entry = tone[f"snapshot{number}"]["controllers"]["dsp0"]["block0"]
                entry["Drive"]["@value"] = value

        source = preset(change)
        self.apply(Edit("dsp0", "block0", "Drive", 0.4, 2), source=source, models=models)
        self.refuse(
            Edit("dsp0", "block0", "Drive", 0.6000001, 2), "outside", source, models
        )

    def test_enormous_stored_value_is_refused_cleanly(self):
        source = preset(lambda d, t: t["dsp0"]["block0"].update(Tone=10**400))
        self.refuse(Edit("dsp0", "block0", "Tone", 0.5), "stale", source)

    def test_unlisted_parameters_keep_conservative_rules(self):
        self.refuse(Edit("dsp0", "block0", "Unlisted", 0.6), "no entry")
        self.refuse(Edit("dsp1", "block0", "Drive", 0.6), "HD2_MockUnknown")
        self.refuse(
            Edit("dsp0", "block0", "Unlisted", 0.8, min=0.7, max=1), "excludes"
        )
        _, report = self.apply(Edit("dsp0", "block0", "Unlisted", 0.6, min=0, max=1))
        self.assertIsNone(report["validation"][0]["range"]["type"])

        whole = Edit("dsp0", "block1", "SyncSelect1", 6.5, min=0, max=18)
        self.refuse(whole, "whole number", models=Catalog())

    def test_not_used_for_other_devices_or_synthetic_data(self):
        edit = Edit("dsp0", "block0", "Tone", 0.6)

        def synthetic_model(_, tone):
            tone["dsp0"]["block0"]["@model"] = "SYNTHETIC_Drive"

        models = catalog({**MOCK_RANGES, "SYNTHETIC_Drive": {"Tone": [0, 1, "float"]}})
        for change, reason in (
            (lambda d, t: d.update(device=1), "not from a Helix Floor"),
            (lambda d, t: d["meta"].update(application="SYNTHETIC FIXTURE"), "synthetic"),
            (synthetic_model, "synthetic"),
            (lambda d, t: t["dsp0"]["block0"].pop("@model"), "no entry"),
        ):
            with self.subTest(reason=reason):
                self.refuse(edit, reason, preset(change), models)

    def test_missing_catalog(self):
        self.refuse(
            Edit("dsp0", "block0", "Tone", 0.6), "no reviewed catalog", models=Catalog()
        )

    def test_invalid_catalog_refuses_edits(self):
        broken = parse_catalog(b"{")
        edit = Edit("dsp0", "block0", "Tone", 0.6, min=0, max=1)
        self.refuse(edit, "ranges.json is invalid", models=broken)
        # A preset the catalog never applies to is unaffected.
        self.apply(edit, source=preset(lambda d, t: d.update(device=1)), models=broken)

    def test_batch_reports_each_edit(self):
        _, report = self.apply(
            Edit("dsp0", "block0", "Drive", 0.9, "all"),
            Edit("dsp0", "block0", "Bright", False),
            Edit("dsp0", "cab0", "Mic", 5),
        )
        self.assertEqual(
            [item["edit"] for item in report["validation"]],
            ["dsp0.block0.Drive@all", "dsp0.block0.Bright", "dsp0.cab0.Mic"],
        )
        self.assertEqual(report["validation"][1]["type"], "bool")

    def test_changes_carry_snapshot_number_and_raw_path(self):
        _, report = self.apply(Edit("dsp0", "block0", "Drive", 0.9, 2))
        (change,) = report["changes"]
        self.assertEqual(change["snapshot"], 2)
        self.assertTrue(change["path"].startswith("data.tone.snapshot1."))
        _, report = self.apply(Edit("dsp0", "block0", "Tone", 0.9))
        self.assertNotIn("snapshot", report["changes"][0])


class RangeCliTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "a.hlx").write_bytes(json.dumps(document()).encode())
        patcher = mock.patch("helixbridge.core.load_catalog", return_value=catalog())
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(["--root", str(self.root), *args])
        return code, out.getvalue(), err.getvalue()

    def test_inspect(self):
        code, out, _ = self.run_cli("inspect", "a.hlx")
        self.assertEqual(code, 0)
        self.assertIn("range [0..15] int from catalog", out)
        self.assertIn("range [0.1..0.6] float from catalog+controller", out)

    def test_edit_then_compare(self):
        change = ("--set", "dsp0.block0.Drive@2=0.62")
        code, out, _ = self.run_cli("edit", "a.hlx", *change, "--out", "b.hlx")
        self.assertEqual(code, 0)
        self.assertIn("[Snapshot 2] data.tone.snapshot1.controllers", out)
        self.assertIn("Checked dsp0.block0.Drive@2: [0.0..1.0] float", out)
        self.assertIn("[Snapshot 2]", self.run_cli("compare", "a.hlx", "b.hlx")[1])

    def test_active_snapshot_index_is_explained(self):
        doc = document()
        doc["data"]["tone"]["global"]["@current_snapshot"] = 2
        (self.root / "c.hlx").write_bytes(json.dumps(doc).encode())
        out = self.run_cli("compare", "a.hlx", "c.hlx")[1]
        self.assertIn("@current_snapshot: 0 -> 2 (Snapshot 1 -> Snapshot 3)", out)

    def test_refusal(self):
        code, _, err = self.run_cli(
            "edit", "a.hlx", "--set", "dsp0.cab0.Mic=3.5", "--allow-decimal", "--dry-run"
        )
        self.assertEqual(code, 1)
        self.assertIn("whole-number", err)


if __name__ == "__main__":
    unittest.main()
