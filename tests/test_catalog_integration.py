"""Exercise the packaged numeric catalogue without a device or controller mappings."""
import json
import unittest

from helixbridge.ranges import load_catalog
from helixbridge.core import Edit, HelixError, Preset, apply_edits


class CatalogIntegration(unittest.TestCase):
    def setUp(self):
        self.blocks = {
            "block0": {"@model": "HD2_ReverbPlate", "Mix": 0.25},
            "block1": {"@model": "HD2_AmpUSDoubleNrm", "Drive": 1},
            "block2": {"@model": "HD2_DelaySimpleDelay", "Feedback": 0},
            "block3": {"@model": "HD2_PhaserDeluxePhaser", "Feedback": 0.25},
        }
        self.doc = {
            "schema": "L6Preset", "version": 6,
            "data": {"device": 2162689, "tone": {"dsp0": self.blocks}},
        }

    def edit(self, *edits):
        return apply_edits(Preset.parse(json.dumps(self.doc).encode()), list(edits), load_catalog())

    def test_three_knobs_no_supplied_limits(self):
        raw, report = self.edit(
            Edit("dsp0", "block0", "Mix", 0.30),
            Edit("dsp0", "block1", "Drive", 0.9),
            Edit("dsp0", "block2", "Feedback", 0.05),
        )
        self.assertEqual(report["total"], 3)
        self.blocks["block0"]["Mix"] = 0.30
        self.blocks["block1"]["Drive"] = 0.9
        self.blocks["block2"]["Feedback"] = 0.05
        self.assertEqual(json.loads(raw), self.doc)

    def test_same_parameter_different_domains(self):
        self.edit(Edit("dsp0", "block3", "Feedback", -0.2))
        with self.assertRaises(HelixError):
            self.edit(Edit("dsp0", "block2", "Feedback", -0.2, min=-1, max=1))

    def test_no_fuzzy_matches(self):
        self.blocks["block0"]["@model"] += "_unknown"
        with self.assertRaises(HelixError):
            self.edit(Edit("dsp0", "block0", "Mix", 0.30))

    def test_five_knob_windows_regression(self):
        self.blocks.update({
            "block0": {"@model": "HD2_ReverbGanymede", "Mix": 0.2},
            "block2": {"@model": "HD2_DelayCosmosEcho", "Feedback": 0.38},
            "block3": {"@model": "HD2_DelayMultiPass", "Feedback": 0.45},
            "block4": {"@model": "HD2_ReverbParticle", "Mix": 0.2},
        })
        _, report = self.edit(
            Edit("dsp0", "block0", "Mix", 0.3),
            Edit("dsp0", "block1", "Drive", 0.8),
            Edit("dsp0", "block2", "Feedback", 0.42),
            Edit("dsp0", "block3", "Feedback", 0.5),
            Edit("dsp0", "block4", "Mix", 0.3),
        )
        self.assertEqual(report["total"], 5)

    def test_all_invalid_edits_reported(self):
        with self.assertRaises(HelixError) as error:
            self.edit(Edit("dsp0", "block0", "Mix", 2), Edit("dsp0", "block1", "Drive", -1))
        for name in ("block0.Mix", "block1.Drive"):
            self.assertIn(name, str(error.exception))

    def test_sync_warning_uses_final_batch(self):
        block = self.blocks["block0"]
        block.update({"@model": "HD2_DelayCosmosEcho", "Time": 0.4, "TempoSync1": True})
        time = Edit("dsp0", "block0", "Time", 0.6)
        off = Edit("dsp0", "block0", "TempoSync1", False)
        _, report = self.edit(time)
        warning = " ".join(report["warnings"])
        self.assertIn("TempoSync1", warning)
        self.assertIn("Turn sync off", warning)
        self.assertIn("note division", warning)
        for edits in ((time, off), (off, time)):
            self.assertEqual(self.edit(*edits)[1]["warnings"], [])
        block["TempoSync1"] = False
        self.assertEqual(self.edit(time)[1]["warnings"], [])

    def test_matching_sync_and_snapshot(self):
        self.blocks["block0"] = {
            "@model": "HD2_DelayCrissCross", "TimeA": 0.2, "TimeB": 0.3,
            "TempoSync1": False, "TempoSync2": True,
        }
        self.doc["data"]["tone"]["snapshot1"] = {"controllers": {"dsp0": {"block0": {
            "TimeB": {"@value": 0.3}, "TempoSync2": {"@value": False},
        }}}}
        _, report = self.edit(Edit("dsp0", "block0", "TimeA", 0.4),
                              Edit("dsp0", "block0", "TimeB", 0.4, snapshot=2))
        self.assertEqual(report["warnings"], [])
        _, report = self.edit(Edit("dsp0", "block0", "TimeB", 0.4, snapshot="all"))
        self.assertIn("TempoSync2", report["warnings"][0])

    def test_mono_stereo_and_unknown_modes(self):
        for model, high in (("SimpleDelay", 8), ("VintageDigital", 8),
                            ("DuckedDelay", 8), ("SweepEcho", 8),
                            ("ReverseDelay", 4), ("Heliosphere", 4)):
            block = {"@model": "HD2_Delay" + model, "Time": 0.4}
            self.blocks["block0"] = block
            for stereo in (None, True, False):
                with self.subTest(model=model, stereo=stereo):
                    if stereo is not None:
                        block["@stereo"] = stereo
                    limit = high if stereo is False else high / 2
                    self.edit(Edit("dsp0", "block0", "Time", limit))
                    with self.assertRaises(HelixError):
                        self.edit(Edit("dsp0", "block0", "Time", limit + 0.01))
