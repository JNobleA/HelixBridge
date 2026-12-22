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
