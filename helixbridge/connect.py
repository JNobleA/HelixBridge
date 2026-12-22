"""Interactive helper that registers HelixBridge with AI assistants.

Nothing is changed until the user picks an option. Claude Desktop is set up by
editing its config file; Claude Code and Codex through their own commands.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Mapping

from .core import DEFAULT_ROOT, HelixError

NAME = "helixbridge"
PROJECT = DEFAULT_ROOT.parent
TARGETS = ("desktop", "claude-code", "codex", "show")
_BATCH_UNSAFE = set('&|<>^%!"\r\n')

Confirm = Callable[[str], bool]


# ---------------------------------------------------------------- commands


def server_command(project: Path = PROJECT) -> list[str]:
    python = project / ".venv" / "Scripts" / "python.exe"
    script = project / "helix.py"
    for path in (python, script):
        if not path.is_file():
            raise HelixError(f"Missing {path}. Run setup.cmd first.")
    return [str(python), str(script), "serve"]


def register_command(target: str, server: list[str]) -> list[str]:
    if target == "claude-code":
        options = ["claude", "mcp", "add", "--transport", "stdio", "--scope", "user"]
        return [*options, NAME, "--", *server]
    return ["codex", "mcp", "add", NAME, "--", *server]


def display(command: list[str]) -> str:
    """Format for pasting into Command Prompt, always quoting paths."""
    return " ".join(
        f'"{part}"' if set(part) & set(" \t\\/&^()%!") else part for part in command
    )


def run_command(command: list[str]) -> None:
    program = shutil.which(command[0])
    if program is None:
        raise HelixError(
            f"{command[0]!r} was not found on PATH. Install it, or run the command "
            "above in a window where it works."
        )
    # Batch shims are parsed by cmd.exe, which would interpret these characters.
    if program.lower().endswith((".cmd", ".bat")) and any(
        set(part) & _BATCH_UNSAFE for part in command[1:]
    ):
        raise HelixError(
            "The folder path contains a character that is unsafe to pass "
            "automatically. Move HelixBridge to a simpler path, such as C:\\HelixBridge."
        )
    print(f"Running {program} ...")
    try:
        code = subprocess.run([program, *command[1:]], check=False).returncode
    except OSError as exc:
        raise HelixError(f"Could not start {command[0]}: {exc}") from exc
    if code:
        raise HelixError(
            f"{command[0]} reported exit code {code}. If {NAME} is already registered, "
            f"remove the old entry with '{command[0]} mcp remove {NAME}' and try again."
        )


# ---------------------------------------------------------------- Claude Desktop


def desktop_config_path(environ: Mapping[str, str] = os.environ) -> Path:
    appdata = environ.get("APPDATA")
    if not appdata:
        raise HelixError("APPDATA is not set; Claude Desktop setup needs Windows.")
    return Path(appdata) / "Claude" / "claude_desktop_config.json"


def desktop_candidates(environ: Mapping[str, str] = os.environ) -> list[Path]:
    standard = desktop_config_path(environ)
    candidates = [standard] if standard.parent.is_dir() else []
    local = environ.get("LOCALAPPDATA")
    if local:
        packages = Path(local) / "Packages"
        for folder in sorted(packages.glob("Claude_*/LocalCache/Roaming/Claude")):
            path = folder / standard.name
            if folder.is_dir() and path.resolve() not in [p.resolve() for p in candidates]:
                candidates.append(path)
    return candidates


def choose_desktop(paths: list[Path]) -> Path | None:
    if not paths:
        raise HelixError("No Claude folder found. Open Claude Desktop first, then try again.")
    if len(paths) == 1:
        return paths[0]
    print("Multiple Claude folders found. Open Claude Desktop > Settings > Developer > "
          "Edit Config to check the path, then fully quit Claude Desktop.")
    for i, path in enumerate(paths, 1):
        print(f"{i}. {path}")
    try:
        choice = input("Select the matching path by number, or Enter to cancel: ").strip()
    except EOFError:
        return None
    return dict(zip(map(str, range(1, len(paths) + 1)), paths)).get(choice)


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate keys")
    return result


def _read(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise HelixError(f"Cannot read {path}: {exc.strerror}") from exc


def _parse(path: Path, data: bytes) -> dict[str, Any]:
    try:
        doc = json.loads(data.decode("utf-8-sig"), object_pairs_hook=_unique)
        if not isinstance(doc, dict):
            raise ValueError("the top level is not an object")
        if not isinstance(doc.get("mcpServers", {}), dict):
            raise ValueError("mcpServers is not an object")
    except (ValueError, RecursionError) as exc:
        raise HelixError(
            f"{path} is not valid ({exc}). It was left unchanged; fix it first."
        ) from exc
    return doc


def _backup(path: Path, data: bytes) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    for number in range(100):
        suffix = f"-{number}" if number else ""
        target = path.with_name(f"{path.name}.{stamp}{suffix}.bak")
        try:
            with target.open("xb") as handle:
                handle.write(data)
            return target
        except FileExistsError:
            continue
    raise HelixError("Could not choose a backup file name. Nothing was changed.")


def _replace(path: Path, data: bytes, expected: bytes | None) -> None:
    """Atomically replace path, unless it changed since it was read."""
    descriptor, name = tempfile.mkstemp(
        dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if _read(path) != expected:
            raise HelixError(
                f"{path} was changed by another program, so it was left alone. "
                "Quit Claude Desktop fully and try again."
            )
        os.replace(name, path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise


def _summary(entry: Any) -> str:
    """Hide existing arguments and environment values."""
    if not isinstance(entry, dict):
        return "(unrecognised entry)"
    return json.dumps({"command": entry.get("command")})


def configure_desktop(
    path: Path, server: list[str], confirm: Confirm
) -> tuple[str, Path | None]:
    """Add our entry. Returns (added|replaced|unchanged|declined, backup path)."""
    if not path.parent.is_dir():
        raise HelixError(
            f"{path.parent} does not exist. Install Claude Desktop, open it once, "
            "then try again."
        )
    path = path.resolve()  # update a linked config rather than replacing the link
    original = _read(path)
    doc = {} if original is None else _parse(path, original)
    servers = doc.setdefault("mcpServers", {})
    entry = {"command": server[0], "args": server[1:]}
    status = "added"
    if NAME in servers:
        if servers[NAME] == entry:
            return "unchanged", None
        status = "replaced"
        if not confirm(
            f"Claude Desktop already has a {NAME} entry:\n"
            f"  current: {_summary(servers[NAME])}\n"
            f"  new:     {json.dumps(entry)}\n"
            "Any other settings on the current entry will also be replaced. Replace it?"
        ):
            return "declined", None
    servers[NAME] = entry
    try:
        text = json.dumps(doc, indent=2, ensure_ascii=False, allow_nan=False)
        data = (text + "\n").encode("utf-8")
    except ValueError as exc:
        raise HelixError(
            f"{path} contains a value that cannot be saved safely ({exc}). "
            "It was left unchanged."
        ) from exc
    try:
        backup = None if original is None else _backup(path, original)
        _replace(path, data, original)
    except OSError as exc:
        raise HelixError(f"Could not update {path}: {exc.strerror}") from exc
    return status, backup


# ---------------------------------------------------------------- interface


def _ask(question: str) -> bool:
    try:
        return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def _show(server: list[str]) -> None:
    print("\nPaste these into Command Prompt.")
    for title, target in (("Claude Code", "claude-code"), ("Codex CLI", "codex")):
        print(f"\n{title}:\n  {display(register_command(target, server))}")
    entry = {"mcpServers": {NAME: {"command": server[0], "args": server[1:]}}}
    print("\nClaude Desktop (merge into claude_desktop_config.json):")
    print(json.dumps(entry, indent=2, ensure_ascii=False))


def connect(target: str, server: list[str]) -> None:
    if target == "show":
        _show(server)
    elif target == "desktop":
        path = choose_desktop(desktop_candidates())
        if path is None:
            print("Nothing changed.")
            return
        print(f"\nConfig file: {path}")
        print("Quit Claude Desktop fully first (tray icon > Quit).")
        if not _ask("Update this file?"):
            print("Nothing changed.")
            return
        status, backup = configure_desktop(path, server, _ask)
        if backup:
            print(f"Backup: {backup}")
        if status in ("added", "replaced"):
            print(f"Entry {status}. Restart Claude Desktop and check that HelixBridge appears in its tools.")
        else:
            print("Already set up." if status == "unchanged" else "Nothing changed.")
        if status != "declined":
            print("If HelixBridge doesn't appear after restarting Claude Desktop, "
                  "run connect.cmd again and choose the other folder if available.")
    else:
        command = register_command(target, server)
        print(f"\n  {display(command)}")
        if target == "codex":
            print(f"This may replace an existing {NAME} entry in Codex.")
        if _ask("Run this command now?"):
            run_command(command)
            print("Done. Restart the assistant if it is open.")
        else:
            print("Not run. You can paste it into Command Prompt yourself.")


def main(target: str | None = None) -> int:
    server = server_command()
    if target:
        connect(target, server)
        return 0
    choices = dict(zip("1234", TARGETS))
    failed = False
    while True:
        print(
            "\nConnect HelixBridge to:\n"
            "  1. Claude Desktop (updates its config file, with a backup)\n"
            "  2. Claude Code\n"
            "  3. Codex CLI\n"
            "  4. Just show me the commands\n"
            "  Q. Quit"
        )
        try:
            choice = input("Choose: ").strip().lower()
        except EOFError:
            return int(failed)
        if choice in ("q", "quit"):
            return int(failed)
        if choice not in choices:
            print("Please type 1, 2, 3, 4 or Q.")
            continue
        try:
            connect(choices[choice], server)
            failed = False
        except HelixError as exc:
            failed = True
            print(f"Error: {exc}")
