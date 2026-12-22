"""Assistant setup tests. They use temporary folders and never run a real CLI."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helixbridge import connect
from helixbridge.core import HelixError

SERVER = ["C:\\Helix Bridge\\python.exe", "C:\\Helix Bridge\\helix.py", "serve"]
ENTRY = {"command": SERVER[0], "args": SERVER[1:]}


def never(_):
    raise AssertionError("unexpected confirmation")


class DesktopTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name) / "Claude"
        self.folder.mkdir()
        self.path = self.folder / "claude_desktop_config.json"

    def files(self):
        return sorted(p.name for p in self.folder.iterdir())

    def load(self):
        return json.loads(self.path.read_text(encoding="utf-8"))

    def test_packaged_and_standard_paths_require_a_choice(self):
        local = self.folder.parent
        folder = local / "Packages/Claude_example/LocalCache/Roaming/Claude"
        folder.mkdir(parents=True)
        paths = connect.desktop_candidates({"APPDATA": str(local), "LOCALAPPDATA": str(local)})
        self.assertEqual(paths, [self.path, folder / self.path.name])
        with mock.patch("builtins.input", side_effect=["", "2"]), contextlib.redirect_stdout(io.StringIO()):
            self.assertIsNone(connect.choose_desktop(paths))
            self.assertEqual(connect.choose_desktop(paths), paths[1])
        self.assertFalse(paths[1].exists())

    def test_standard_path(self):
        path = connect.desktop_config_path({"APPDATA": str(self.folder.parent)})
        self.assertEqual(path, self.path)
        with self.assertRaisesRegex(HelixError, "APPDATA"):
            connect.desktop_config_path({})

    def test_creates_file(self):
        result = connect.configure_desktop(self.path, SERVER, never)
        self.assertEqual(result, ("added", None))
        self.assertEqual(self.load(), {"mcpServers": {"helixbridge": ENTRY}})
        self.assertEqual(self.files(), [self.path.name])

    def test_needs_claude_folder(self):
        with self.assertRaisesRegex(HelixError, "Install Claude Desktop"):
            connect.configure_desktop(self.folder / "no" / "c.json", SERVER, never)
        self.assertFalse((self.folder / "no").exists())

    def test_preserves_other_entries_and_backs_up(self):
        doc = {
            "theme": "caf\u00e9",
            "mcpServers": {"other": {"command": "x", "env": {"KEY": "secret"}}},
            "nested": {"list": [1, 2.5, None, True]},
        }
        original = b"\xef\xbb\xbf" + json.dumps(doc, ensure_ascii=False).encode()
        self.path.write_bytes(original)
        status, backup = connect.configure_desktop(self.path, SERVER, never)
        self.assertEqual(status, "added")
        self.assertEqual(backup.read_bytes(), original)
        doc["mcpServers"]["helixbridge"] = ENTRY
        self.assertEqual(self.load(), doc)
        self.assertEqual(len(self.files()), 2)

    def test_unchanged_is_a_no_op(self):
        connect.configure_desktop(self.path, SERVER, never)
        before = self.path.read_bytes()
        result = connect.configure_desktop(self.path, SERVER, never)
        self.assertEqual(result, ("unchanged", None))
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.files(), [self.path.name])

    def test_replacement_needs_confirmation(self):
        old = {"command": "old.exe", "args": ["secret-argument"], "env": {"KEY": "secret"}}
        original = json.dumps({"mcpServers": {"helixbridge": old}}).encode()
        self.path.write_bytes(original)
        confirm = mock.Mock(return_value=False)
        result = connect.configure_desktop(self.path, SERVER, confirm)
        self.assertEqual(result, ("declined", None))
        self.assertEqual(self.path.read_bytes(), original)
        question = confirm.call_args.args[0]
        self.assertIn("old.exe", question)
        self.assertNotIn("secret", question)

        confirm.return_value = True
        status, backup = connect.configure_desktop(self.path, SERVER, confirm)
        self.assertEqual(status, "replaced")
        self.assertEqual(backup.read_bytes(), original)
        self.assertEqual(self.load()["mcpServers"]["helixbridge"], ENTRY)

    def test_malformed_files_are_left_alone(self):
        for data in (
            b"", b"{", b"[]", b"\xff\xfe", b'{"a": 1, "a": 2}',
            b'{"mcpServers": []}', b'{"mcpServers": null}',
            b'{"a": NaN}', b'{"a": 1e999}', b'{"a": "\\ud800"}',
        ):  # fmt: skip
            with self.subTest(data=data):
                self.path.write_bytes(data)
                with self.assertRaises(HelixError):
                    connect.configure_desktop(self.path, SERVER, never)
                self.assertEqual(self.path.read_bytes(), data)
                self.assertEqual(self.files(), [self.path.name])

    def test_failed_write_keeps_original_and_cleans_up(self):
        self.path.write_bytes(b"{}")
        with mock.patch("helixbridge.connect.os.replace", side_effect=OSError(13, "Denied")):
            with self.assertRaisesRegex(HelixError, "Denied"):
                connect.configure_desktop(self.path, SERVER, never)
        self.assertEqual(self.path.read_bytes(), b"{}")
        self.assertFalse([name for name in self.files() if name.endswith(".tmp")])

    def test_concurrent_change_is_not_lost(self):
        self.path.write_bytes(b'{"mcpServers": {"helixbridge": {}}}')

        def confirm(_):
            self.path.write_bytes(b'{"changed": true}')
            return True

        with self.assertRaisesRegex(HelixError, "another program"):
            connect.configure_desktop(self.path, SERVER, confirm)
        self.assertEqual(self.load(), {"changed": True})

    def test_backups_never_overwrite_each_other(self):
        first = connect._backup(self.path, b"1")
        second = connect._backup(self.path, b"2")
        self.assertNotEqual(first, second)
        self.assertEqual(first.read_bytes(), b"1")


class CommandTests(unittest.TestCase):
    def test_server_command_needs_setup(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            with self.assertRaisesRegex(HelixError, "setup.cmd"):
                connect.server_command(root)
            python = root / ".venv" / "Scripts" / "python.exe"
            python.parent.mkdir(parents=True)
            python.touch()
            (root / "helix.py").touch()
            self.assertEqual(
                connect.server_command(root), [str(python), str(root / "helix.py"), "serve"]
            )

    def test_commands_use_actual_paths(self):
        self.assertEqual(
            connect.display(connect.register_command("claude-code", SERVER)),
            "claude mcp add --transport stdio --scope user helixbridge -- "
            '"C:\\Helix Bridge\\python.exe" "C:\\Helix Bridge\\helix.py" serve',
        )
        self.assertEqual(
            connect.register_command("codex", SERVER),
            ["codex", "mcp", "add", "helixbridge", "--", *SERVER],
        )

    def run_with(self, program, command, code=0):
        with (
            mock.patch("helixbridge.connect.shutil.which", return_value=program),
            mock.patch("helixbridge.connect.subprocess.run") as run,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            run.return_value.returncode = code
            try:
                connect.run_command(command)
            except HelixError as exc:
                return run, str(exc)
        return run, None

    def test_run(self):
        run, error = self.run_with("C:\\bin\\codex.exe", ["codex", *SERVER])
        self.assertIsNone(error)
        run.assert_called_once_with(["C:\\bin\\codex.exe", *SERVER], check=False)

    def test_run_failures(self):
        run, error = self.run_with(None, ["codex", *SERVER])
        self.assertIn("not found", error)
        run.assert_not_called()
        self.assertIn("exit code 3", self.run_with("codex.exe", ["codex"], 3)[1])
        run, error = self.run_with("codex.CMD", ["codex", "C:\\R&D\\helix.py"])
        self.assertIn("unsafe", error)
        run.assert_not_called()


class MenuTests(unittest.TestCase):
    def menu(self, *answers, target=None):
        out = io.StringIO()
        with (
            mock.patch("helixbridge.connect.server_command", return_value=SERVER),
            mock.patch("helixbridge.connect.run_command") as run,
            mock.patch("helixbridge.connect.configure_desktop") as desktop,
            mock.patch("builtins.input", side_effect=[*answers, EOFError]),
            mock.patch("helixbridge.connect.desktop_candidates", return_value=[Path("mock.json")]),
            contextlib.redirect_stdout(out),
        ):
            desktop.return_value = ("added", None)
            code = connect.main(target)
        return code, out.getvalue(), run, desktop

    def test_nothing_happens_without_explicit_choice(self):
        for answers in ((), ("q",), ("4", "q"), ("x", "q"), ("1", "", "2", "n", "3", "q")):
            with self.subTest(answers=answers):
                code, _, run, desktop = self.menu(*answers)
                self.assertEqual(code, 0)
                run.assert_not_called()
                desktop.assert_not_called()

    def test_explicit_choices(self):
        _, _, run, desktop = self.menu("1", "y", "2", "y", "3", "yes", "q")
        desktop.assert_called_once()
        self.assertEqual([c.args[0][0] for c in run.call_args_list], ["claude", "codex"])

    def test_desktop_retry_hint(self):
        _, output, _, _ = self.menu("1", "y", "q")
        self.assertIn("run connect.cmd again and choose the other folder", output)

    def test_show_target(self):
        _, out, run, _ = self.menu(target="show")
        self.assertIn("claude mcp add", out)
        self.assertIn("codex mcp add", out)
        self.assertIn('"mcpServers"', out)
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
