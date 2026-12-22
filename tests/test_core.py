import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helixbridge.core import (
    DEFAULT_ROOT,
    MAX_BYTES,
    Edit,
    HelixError,
    Library,
    Preset,
    apply_edits,
    compare,
    inspect,
)

RAW = (DEFAULT_ROOT / "SYNTHETIC-demo.hlx").read_bytes()


def variant(change):
    doc = json.loads(RAW)
    change(doc)
    return Preset.parse(json.dumps(doc).encode())


class ParseTests(unittest.TestCase):
    def bad(self, data, message):
        with self.assertRaisesRegex(HelixError, message):
            Preset.parse(data)

    def test_malformed_inputs(self):
        self.bad(b"", "invalid JSON")
        self.bad(b"{", "invalid JSON")
        self.bad(b"\xff\xfe{", "UTF-8")
        self.bad(b"[]", "L6Preset")
        self.bad(b'{"schema":"L6Setlist"}', "L6Preset")
        self.bad(b'{"schema":"L6Preset","schema":"L6Preset"}', "duplicate")
        self.bad(b'{"schema":NaN}', "NaN")
        self.bad(b'{"schema":1e999}', "out of range")
        self.bad(b"[" * 200_000, "nested")
        self.bad(b"[" * 100 + b"]" * 100, "nested")
        self.bad(b" " * (MAX_BYTES + 1), "too large")

    def test_missing_structure(self):
        self.bad(b'{"schema":"L6Preset"}', "data.tone")
        self.bad(b'{"schema":"L6Preset","data":[]}', "data.tone")
        self.bad(b'{"schema":"L6Preset","data":{"tone":{}}}', "dsp0")
        self.bad(b'{"schema":"L6Preset","data":{"tone":{"dsp0":[]}}}', "dsp0")

    def test_unknown_device_and_version_warn(self):
        preset = variant(lambda d: (d["data"].update(device=1), d.update(version=99)))
        self.assertEqual(len(preset.warnings()), 2)


class InspectTests(unittest.TestCase):
    def test_details(self):
        data = inspect(Preset.parse(RAW))
        blocks = {b["location"]: b for b in data["blocks"]}
        drive = blocks["dsp0.block0"]["parameters"]["Drive"]
        self.assertEqual(drive["value"], 0.3)
        self.assertEqual(drive["file_range"], [0.0, 1.0])
        self.assertEqual(drive["snapshots"], {"1": 0.3, "2": 0.5, "3": 0.75, "4": 0.2})
        self.assertEqual(blocks["dsp0.block0"]["model"], "SYNTHETIC_Drive")
        self.assertEqual(
            blocks["dsp0.block3"]["parameters"]["UnknownText"]["type"], "unsupported"
        )
        self.assertEqual(data["current_snapshot"], 1)
        self.assertEqual(len(data["snapshots"]), 8)
        self.assertEqual(data["warnings"], [])

    def test_filter(self):
        preset = Preset.parse(RAW)
        self.assertEqual(len(inspect(preset, "dsp0.cab0")["blocks"]), 1)
        with self.assertRaises(HelixError):
            inspect(preset, "dsp0.nope")

    def test_tolerates_odd_sections(self):
        def change(doc):
            tone = doc["data"]["tone"]
            tone["dsp0"]["weird"] = 5
            tone["dsp0"]["block9"] = {"Mystery": 1}
            tone["snapshot0"] = "bad"
            tone["controller"] = []
            tone["global"] = None

        data = inspect(variant(change))
        self.assertIsNone(data["current_snapshot"])
        self.assertTrue(any("weird" in w for w in data["warnings"]))
        self.assertTrue(any(b["model"] is None for b in data["blocks"]))


class EditTests(unittest.TestCase):
    def setUp(self):
        self.preset = Preset.parse(RAW)

    def apply(self, *edits, preset=None):
        data, report = apply_edits(preset or self.preset, list(edits))
        return data, {c["path"]: c["after"] for c in report["changes"]}, report

    def refuse(self, edit, message, preset=None):
        with self.assertRaisesRegex(HelixError, message):
            apply_edits(preset or self.preset, [edit])

    def test_only_the_value_bytes_change(self):
        data, _, _ = self.apply(Edit("dsp0", "block0", "Tone", 0.6, min=0, max=1))
        self.assertEqual(RAW.count(b'"Tone" : 0.550'), 1)
        self.assertEqual(data, RAW.replace(b'"Tone" : 0.550', b'"Tone" : 0.6'))

    def test_bom_and_crlf_survive(self):
        raw = b"\xef\xbb\xbf" + RAW.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        data, _, _ = self.apply(
            Edit("dsp0", "block2", "TempoSync1", False), preset=Preset.parse(raw)
        )
        self.assertEqual(
            data, raw.replace(b'"TempoSync1" : true', b'"TempoSync1" : false')
        )

    def test_multiple_edits(self):
        _, changes, _ = self.apply(
            Edit("dsp0", "block2", "TempoSync1", False),
            Edit("dsp0", "block2", "Time", 0.5, min=0, max=2),
            Edit("dsp0", "cab0", "Mic", 4, min=0, max=5),
        )
        self.assertEqual(
            changes,
            {
                "data.tone.dsp0.block2.TempoSync1": False,
                "data.tone.dsp0.block2.Time": 0.5,
                "data.tone.dsp0.cab0.Mic": 4,
            },
        )

    def test_inactive_snapshot_changes_only_override(self):
        _, changes, _ = self.apply(Edit("dsp0", "block0", "Drive", 0.62, 2))
        self.assertEqual(
            changes,
            {"data.tone.snapshot1.controllers.dsp0.block0.Drive.@value": 0.62},
        )

    def test_active_snapshot_keeps_base_in_sync(self):
        _, changes, _ = self.apply(Edit("dsp0", "block0", "Drive", 0.35, 1))
        self.assertEqual(
            set(changes),
            {
                "data.tone.dsp0.block0.Drive",
                "data.tone.snapshot0.controllers.dsp0.block0.Drive.@value",
            },
        )

    def test_all_snapshots(self):
        _, changes, _ = self.apply(Edit("dsp0", "block0", "Drive", 0.9, "all"))
        self.assertEqual(len(changes), 5)

    def test_snapshot_rules(self):
        self.refuse(Edit("dsp0", "block0", "Drive", 0.6), "snapshot overrides")
        self.refuse(Edit("dsp0", "block0", "Drive", 0.6, 5), "no existing override")
        self.refuse(Edit("dsp0", "block0", "Tone", 0.6, 1), "no existing override")
        for bad in (0, 9, True, "two"):
            self.refuse(Edit("dsp0", "block0", "Drive", 0.6, bad), "1-8")

    def test_bounds(self):
        self.refuse(Edit("dsp0", "block0", "Drive", 1.1, 2), "outside")
        # A supplied range cannot widen the one in the file.
        self.refuse(Edit("dsp0", "block0", "Drive", 1.1, 2, 0, 2), "outside")
        self.refuse(Edit("dsp0", "block0", "Tone", 0.6), "stores no range")
        self.refuse(Edit("dsp0", "block0", "Tone", 0.6, min=0), "both")
        self.refuse(Edit("dsp0", "block0", "Tone", 0.6, min=1, max=0), "greater")
        self.refuse(Edit("dsp0", "block0", "Tone", 0.8, min=0.7, max=1), "excludes")
        self.refuse(Edit("dsp0", "block0", "Tone", 2, min=0, max=1), "outside")
        self.refuse(Edit("dsp0", "block3", "Mix", 0.9), "outside")
        for bad in (float("nan"), float("inf"), 10**400):
            self.refuse(Edit("dsp0", "block0", "Tone", bad, min=0, max=1), "finite")

    def test_controller_warning(self):
        _, _, report = self.apply(Edit("dsp0", "block3", "Mix", 0.4))
        self.assertTrue(any("controller" in w for w in report["warnings"]))

    def test_warns_when_an_edit_affects_every_snapshot(self):
        _, _, report = self.apply(Edit("dsp0", "block0", "Tone", 0.6, min=0, max=1))
        self.assertTrue(any("every snapshot" in w for w in report["warnings"]))
        _, _, report = self.apply(Edit("dsp0", "block0", "Drive", 0.62, 2))
        self.assertEqual(report["warnings"], [])

        def only_one(doc):
            for number in range(1, 8):
                doc["data"]["tone"][f"snapshot{number}"]["@valid"] = False

        _, _, report = self.apply(
            Edit("dsp0", "block0", "Tone", 0.6, min=0, max=1), preset=variant(only_one)
        )
        self.assertEqual(report["warnings"], [])

    def test_types(self):
        self.refuse(Edit("dsp0", "block2", "TempoSync1", 0), "true or false")
        self.refuse(Edit("dsp0", "block2", "TempoSync1", False, min=0, max=1), "ranges")
        self.refuse(Edit("dsp0", "block0", "Tone", True, min=0, max=1), "finite")
        self.refuse(Edit("dsp0", "block3", "UnknownText", 1), "only numeric")
        self.refuse(Edit("dsp0", "cab0", "Mic", 3.5, min=0, max=5), "whole number")

    def test_explicit_decimal(self):
        data, _, _ = self.apply(
            Edit("dsp0", "block0", "Level", -1.5, min=-10, max=10, allow_decimal=True)
        )
        self.assertIn(b'"Level" : -1.5', data)

    def test_targets_must_exist_and_not_be_attributes(self):
        self.refuse(Edit("dsp0", "block0", "@enabled", False), "read-only")
        self.refuse(Edit("dsp0", "block0", "Nope", 1), "no such parameter")
        self.refuse(Edit("dsp0", "block99", "Drive", 1), "no such block")
        self.refuse(Edit("meta", "name", "x", 1), "dsp0 or dsp1")

    def test_inconsistent_override_type(self):
        def change(doc):
            snap = doc["data"]["tone"]["snapshot1"]["controllers"]["dsp0"]
            snap["block0"]["Drive"]["@value"] = "loud"

        self.refuse(
            Edit("dsp0", "block0", "Drive", 0.6, 2), "only numeric", variant(change)
        )

    def test_batch_rules(self):
        tone = Edit("dsp0", "block0", "Tone", 0.6, min=0, max=1)
        for edits, message in (
            ([], "No edits"),
            ([tone] * 101, "Too many"),
            ([tone, tone], "same value"),
            ([Edit("dsp0", "block0", "Tone", 0.55, min=0, max=1)], "Nothing"),
        ):
            with self.assertRaisesRegex(HelixError, message):
                apply_edits(self.preset, edits)


class CompareTests(unittest.TestCase):
    def test_added_removed_changed(self):
        def change(doc):
            block = doc["data"]["tone"]["dsp0"]["block2"]
            del block["Time"]
            block["New"] = 1
            block["TempoSync1"] = 1  # not the same as true

        result = compare(Preset.parse(RAW), variant(change))
        kinds = {c["path"].rsplit(".", 1)[1]: c["kind"] for c in result["changes"]}
        self.assertEqual(
            kinds, {"Time": "removed", "New": "added", "TempoSync1": "changed"}
        )

    def test_identical(self):
        self.assertEqual(compare(Preset.parse(RAW), Preset.parse(RAW))["total"], 0)


class LibraryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.outside = Path(temp.name)
        self.root = self.outside / "presets"
        self.root.mkdir()
        (self.root / "a.hlx").write_bytes(RAW)
        self.library = Library(self.root)
        self.edits = [Edit("dsp0", "block0", "Drive", 0.6, 2)]

    def test_unsafe_paths(self):
        for name in (
            "", "../a.hlx", "..\\a.hlx", "/a.hlx", "\\\\host\\share\\a.hlx",
            "C:\\a.hlx", "C:a.hlx", "sub/../../a.hlx", "./a.hlx", "a.hlx:stream.hlx",
            "NUL.hlx", "com1.x.hlx", "a.hlx.", "a.hlx ", "x\x00.hlx", "a.json",
        ):  # fmt: skip
            with self.subTest(name=name), self.assertRaises(HelixError):
                self.library.resolve(name)

    def test_symlink_escape(self):
        secret = self.outside / "secret.hlx"
        secret.write_bytes(RAW)
        try:
            os.symlink(secret, self.root / "link.hlx")
        except OSError:
            self.skipTest("symlinks not permitted")
        self.assertEqual(self.library.list(), ["a.hlx"])
        with self.assertRaisesRegex(HelixError, "leaves"):
            self.library.load("link.hlx")

    def test_copy_leaves_source_and_reports(self):
        result = self.library.save_copy("a.hlx", "b.hlx", self.edits)
        self.assertTrue(result["written"])
        self.assertEqual((self.root / "a.hlx").read_bytes(), RAW)
        self.assertEqual(self.library.compare("a.hlx", "b.hlx")["total"], 1)

    def test_no_overwrite(self):
        (self.root / "b.hlx").write_bytes(b"keep")
        for output in ("a.hlx", "b.hlx"):
            with self.assertRaisesRegex(HelixError, "overwrite"):
                self.library.save_copy("a.hlx", output, self.edits)
        self.assertEqual((self.root / "a.hlx").read_bytes(), RAW)
        self.assertEqual((self.root / "b.hlx").read_bytes(), b"keep")

    def test_failed_batch_writes_nothing(self):
        bad = [*self.edits, Edit("dsp0", "block0", "Drive", 5, 3)]
        with self.assertRaises(HelixError):
            self.library.save_copy("a.hlx", "b.hlx", bad)
        self.assertEqual(self.library.list(), ["a.hlx"])

    def test_failed_write_removes_partial_file(self):
        real_open = Path.open

        def fake_open(path, mode="r", *args, **kwargs):
            handle = real_open(path, mode, *args, **kwargs)
            if mode != "xb":
                return handle
            broken = mock.MagicMock()
            broken.write.side_effect = OSError(28, "No space left")
            broken.__exit__.side_effect = lambda *_: handle.close()
            return broken

        with mock.patch.object(Path, "open", fake_open):
            with self.assertRaisesRegex(HelixError, "No space"):
                self.library.save_copy("a.hlx", "b.hlx", self.edits)
        self.assertFalse((self.root / "b.hlx").exists())

    def test_preview_writes_nothing(self):
        self.assertFalse(self.library.preview("a.hlx", self.edits)["written"])
        self.assertEqual(self.library.list(), ["a.hlx"])

    def test_missing_files_and_folders(self):
        with self.assertRaisesRegex(HelixError, "not found"):
            self.library.load("none.hlx")
        with self.assertRaisesRegex(HelixError, "output folder"):
            self.library.save_copy("a.hlx", "none/b.hlx", self.edits)


if __name__ == "__main__":
    unittest.main()
