import contextlib
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helixbridge.cli import DEMO, main, parse_set
from helixbridge.core import DEFAULT_ROOT, Edit, HelixError


class CliTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        shutil.copyfile(DEFAULT_ROOT / DEMO, self.root / "a.hlx")

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(["--root", str(self.root), *args])
        return code, out.getvalue(), err.getvalue()

    def test_parse_set(self):
        self.assertEqual(
            parse_set("dsp0.block0.Drive@2=0.6"), Edit("dsp0", "block0", "Drive", 0.6, 2)
        )
        self.assertEqual(
            parse_set("dsp0.block0.Level=-1.5[-60..12]"),
            Edit("dsp0", "block0", "Level", -1.5, None, -60, 12),
        )
        self.assertEqual(parse_set("dsp1.b.Mix@all=1").snapshot, "all")
        self.assertIs(parse_set("dsp0.b.On=true").value, True)
        for bad in ("Drive=1", "dsp0.b.X", "dsp0.b.X=loud", "dsp0.b.X=null", "dsp2.b.X=1"):
            with self.subTest(bad=bad), self.assertRaises(HelixError):
                parse_set(bad)

    def test_list_and_inspect(self):
        self.assertEqual(self.run_cli("list")[1].strip(), "a.hlx")
        code, out, _ = self.run_cli("inspect", "a.hlx")
        self.assertEqual(code, 0)
        self.assertIn("2:0.5", out)
        data = json.loads(self.run_cli("inspect", "a.hlx", "--json")[1])
        self.assertEqual(data["current_snapshot"], 1)

    def test_edit_and_compare(self):
        change = ("--set", "dsp0.block0.Drive@2=0.62")
        code, out, _ = self.run_cli("edit", "a.hlx", *change, "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("nothing written", out)
        self.assertFalse((self.root / "b.hlx").exists())
        self.assertEqual(self.run_cli("edit", "a.hlx", *change, "--out", "b.hlx")[0], 0)
        self.assertIn("0.5 -> 0.62", self.run_cli("compare", "a.hlx", "b.hlx")[1])
        code, _, err = self.run_cli("edit", "a.hlx", *change, "--out", "b.hlx")
        self.assertEqual(code, 1)
        self.assertIn("overwrite", err)

    def test_edit_needs_destination(self):
        with self.assertRaises(SystemExit):
            self.run_cli("edit", "a.hlx", "--set", "dsp0.block0.Drive@2=0.62")

    def test_midi_is_dry_by_default(self):
        command = ("midi", "snapshot", "2", "--device", "Mock Helix")
        for platform, names, expected in (
            ("linux", [], "UNKNOWN"),
            ("win32", ["Mock Helix"], "Device check: OK"),
            ("win32", ["Other"], "NOT READY"),
        ):
            with (
                self.subTest(expected=expected),
                mock.patch("helixbridge.midi.sys.platform", platform),
                mock.patch("helixbridge.midi.WinMM") as backend,
            ):
                backend.return_value.outputs.return_value = names
                code, out, _ = self.run_cli(*command)
                self.assertEqual(code, 0)
                self.assertIn("DRY RUN", out)
                self.assertIn(expected, out)
                self.assertEqual(backend.called, platform == "win32")
                backend.return_value.send.assert_not_called()


if __name__ == "__main__":
    unittest.main()
