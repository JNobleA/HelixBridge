import importlib.util
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helixbridge.core import DEFAULT_ROOT, HelixError, Library

HAS_MCP = importlib.util.find_spec("mcp") is not None
DEMO = "SYNTHETIC-demo.hlx"
TOOLS = {
    "list_presets", "inspect_preset", "preview_edits", "save_edited_copy", "compare_presets",
}  # fmt: skip


@unittest.skipUnless(HAS_MCP, "mcp SDK not installed")
class ServerTests(unittest.TestCase):
    def setUp(self):
        from helixbridge import server

        self.server = server
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        shutil.copyfile(DEFAULT_ROOT / DEMO, self.root / "a.hlx")

    def test_default_sandbox(self):
        self.assertEqual(self.server.library.root, DEFAULT_ROOT.resolve())

    def test_edit_roundtrip(self):
        spec = self.server.EditSpec(
            dsp="dsp0", block="block0", parameter="Drive", value=0.6, snapshot=2
        )
        with mock.patch.object(self.server, "library", Library(self.root)):
            self.assertFalse(self.server.preview_edits("a.hlx", [spec])["written"])
            self.server.save_edited_copy("a.hlx", "b.hlx", [spec])
            self.assertEqual(self.server.compare_presets("a.hlx", "b.hlx")["total"], 1)
            with self.assertRaises(HelixError):
                self.server.save_edited_copy("a.hlx", "../b.hlx", [spec])

    def test_reports_ranges(self):
        spec = self.server.EditSpec(
            dsp="dsp0", block="block0", parameter="Drive", value=0.6, snapshot=2
        )
        with mock.patch.object(self.server, "library", Library(self.root)):
            block = self.server.inspect_preset("a.hlx", "dsp0.block0")["blocks"][0]
            report = self.server.preview_edits("a.hlx", [spec])
        expected = {
            "min": 0.0, "max": 1.0, "type": None, "sources": {"controller": [0.0, 1.0]},
        }  # fmt: skip
        self.assertEqual(block["parameters"]["Drive"]["range"], expected)
        self.assertEqual(report["validation"][0]["range"], expected)
        self.assertEqual(report["changes"][0]["snapshot"], 2)
        for word in ("range_conflict", "validation", "never widen"):
            self.assertIn(word, self.server.mcp.instructions)

    def test_spec_is_strict(self):
        from pydantic import ValidationError

        good = {"dsp": "dsp0", "block": "b", "parameter": "p", "value": True}
        self.assertIs(self.server.EditSpec(**good).value, True)
        for change in ({"value": "0.5"}, {"dsp": "meta"}, {"extra": 1}, {"snapshot": "x"}):
            with self.subTest(change=change), self.assertRaises(ValidationError):
                self.server.EditSpec(**{**good, **change})


@unittest.skipUnless(HAS_MCP, "mcp SDK not installed")
class StdioTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_stdio_session(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        script = DEFAULT_ROOT.parent / "helix.py"
        params = StdioServerParameters(command=sys.executable, args=[str(script), "serve"])
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                listed = await session.list_tools()
                self.assertEqual({tool.name for tool in listed.tools}, TOOLS)
                result = await session.call_tool("inspect_preset", {"file": DEMO})
                self.assertFalse(result.isError)
                result = await session.call_tool("inspect_preset", {"file": "../x.hlx"})
                self.assertTrue(result.isError)



@unittest.skipUnless(HAS_MCP, "mcp SDK not installed")
class LiveToolsTests(unittest.IsolatedAsyncioTestCase):
    async def test_exact_output_and_explicit_send(self):
        from helixbridge.server import FastMCP, enable_live

        server = FastMCP("test")
        with mock.patch("helixbridge.midi.WinMM") as backend:
            enable_live(server, "Helix USB", 2)
            backend.assert_not_called()  # starting the server never touches MIDI
            with mock.patch("helixbridge.midi.output_status") as status:
                status.return_value = {"ready": True, "detail": "mock"}
                await server.call_tool("switch_snapshot", {"snapshot": 3})
                status.assert_called_once_with("Helix USB", None)
            backend.assert_not_called()
            backend.return_value.outputs.return_value = ["Other", "Helix USB"]
            await server.call_tool("switch_snapshot", {"snapshot": 3, "send": True})
            backend.return_value.send.assert_called_once_with(1, (0xB1, 69, 2))


if __name__ == "__main__":
    unittest.main()
