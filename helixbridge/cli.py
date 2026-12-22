"""Command-line interface."""

from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
from importlib import metadata
from pathlib import Path
from typing import Any

from . import __version__
from .connect import TARGETS, main as connect
from .core import DEFAULT_ROOT, Edit, HelixError, Library
from .midi import WinMM, select_snapshot

DEMO = "SYNTHETIC-demo.hlx"
_SET = re.compile(
    r"(dsp[01])\.([^.=\[\]]+)\.([^=\[\]]+?)(?:@([1-8]|all))?"
    r"=([^=\[\]]+)(?:\[([^\[\]]+?)\.\.([^\[\]]+)\])?"
)


def _literal(raw: str) -> bool | int | float:
    try:
        value = json.loads(raw)
    except ValueError:
        value = None
    if not isinstance(value, (bool, int, float)):
        raise HelixError(f"{raw!r} is not a number, true or false.")
    return value


def parse_set(text: str, allow_decimal: bool = False) -> Edit:
    match = _SET.fullmatch(text.strip())
    if not match:
        raise HelixError(
            f"Cannot read {text!r}. Use dsp0.block0.Drive=0.6, "
            "dsp0.block0.Drive@2=0.6 or dsp0.block0.Drive=0.6[0..1]."
        )
    dsp, block, param, snapshot, value, low, high = match.groups()
    return Edit(
        dsp,
        block,
        param,
        _literal(value),
        int(snapshot) if snapshot and snapshot != "all" else snapshot,
        None if low is None else _literal(low),
        None if high is None else _literal(high),
        allow_decimal,
    )


def _range_text(known: dict[str, Any]) -> str:
    kind = f" {known['type']}" if known["type"] else ""
    return f"[{known['min']}..{known['max']}]{kind} from {'+'.join(known['sources'])}"


def _print_inspection(data: dict[str, Any]) -> None:
    print(f"{data['file']}: {data['preset_name']!r}  device={data['device']}")
    print(f"Reviewed range catalog: {data['range_catalog']}")
    print(f"Active snapshot: {data['current_snapshot']}")
    for snap in data["snapshots"]:
        note = "" if snap["valid"] is not False else " (not valid/unused)"
        print(f"  Snapshot {snap['number']}: {snap['name']!r}{note}")
    for block in data["blocks"]:
        enabled = block["attributes"].get("@enabled")
        state = "" if enabled is None else f" enabled={json.dumps(enabled)}"
        print(f"\n{block['location']}  model={block['model']!r}{state}")
        for key, info in block["parameters"].items():
            line = f"  {key} = {json.dumps(info['value'])}"
            if info.get("range"):
                line += f"  range {_range_text(info['range'])}"
            if "snapshots" in info:
                line += "  snapshots " + " ".join(
                    f"{n}:{json.dumps(v)}" for n, v in info["snapshots"].items()
                )
            elif "controller" in info:
                line += f"  controller={info['controller'].get('@controller')!r}"
            print(line)
            if "range_conflict" in info:
                print(f"    Not editable: {info['range_conflict']}")


def _snapshot_name(change: dict[str, Any], side: str) -> str:
    index = change.get(side)
    if type(index) is int and 0 <= index <= 7:
        return f"Snapshot {index + 1}"
    return "unknown"


def _print_changes(data: dict[str, Any]) -> None:
    for change in data["changes"]:
        before = json.dumps(change["before"]) if "before" in change else "(absent)"
        after = json.dumps(change["after"]) if "after" in change else "(absent)"
        where = f"[Snapshot {change['snapshot']}] " if "snapshot" in change else ""
        note = ""
        if change["path"] == "data.tone.global.@current_snapshot":
            sides = (_snapshot_name(change, side) for side in ("before", "after"))
            note = f" ({' -> '.join(sides)})"
        print(f"  {where}{change['path']}: {before} -> {after}{note}")
    more = " (list truncated)" if data["truncated"] else ""
    print(f"{data['total']} difference(s){more}")
    for item in data.get("validation", []):
        if item["range"]:
            print(f"  Checked {item['edit']}: {_range_text(item['range'])}")


def doctor(library: Library) -> int:
    failed = False

    def report(level: str, message: str) -> None:
        nonlocal failed
        failed = failed or level == "FAIL"
        print(f"[{level}] {message}")

    good = sys.version_info >= (3, 11)
    report("OK" if good else "FAIL", f"Python {sys.version.split()[0]} (3.11+ needed)")
    try:
        from mcp.server.fastmcp import FastMCP  # noqa: F401

        report("OK", f"mcp SDK {metadata.version('mcp')}")
    except Exception as exc:  # diagnostics must report any broken install
        report("FAIL", f"mcp SDK unavailable: {exc}. Run setup.cmd again.")
    try:
        report("OK", f"{len(library.list())} preset file(s) in {library.root}")
        with tempfile.TemporaryFile(dir=library.root):
            pass
        report("OK", "Presets folder is writable")
    except (HelixError, OSError) as exc:
        report("FAIL", f"Presets folder: {exc}")
    try:
        Library().inspect(DEMO)
        report("OK", "Synthetic demo preset parses")
    except HelixError as exc:
        report("WARN", f"Synthetic demo preset: {exc}")
    level = "FAIL" if library.catalog.error else "OK" if library.catalog.present else "WARN"
    report(level, f"Reviewed range catalog {library.catalog.describe()}")
    if sys.platform == "win32":
        try:
            names = WinMM().outputs()
            report("OK", f"MIDI outputs (optional): {names or 'none'}")
        except HelixError as exc:
            report("WARN", f"MIDI (optional): {exc}")
    else:
        report("WARN", "Not Windows: live MIDI unavailable, offline tools still work")
    return int(failed)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="helix", description="HelixBridge")
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument(
        "--root", type=Path, default=DEFAULT_ROOT, help="presets folder (not for serve)"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="list presets")
    commands.add_parser("doctor", help="check this installation")
    server = commands.add_parser("serve", help="run the MCP stdio server")
    server.add_argument("--live-device", help="enable live snapshot selection for this exact Helix MIDI output")
    server.add_argument("--channel", type=int, choices=range(1, 17), default=1)

    command = commands.add_parser("connect", help="set up an AI assistant")
    command.add_argument(
        "target", nargs="?", choices=TARGETS, help="omit to choose from a menu"
    )

    command = commands.add_parser("inspect",help="show blocks and parameters")
    command.add_argument("file")
    command.add_argument("--block", help="for example dsp0.block1")
    command.add_argument("--json", action="store_true")

    command = commands.add_parser("compare", help="compare two presets")
    command.add_argument("before")
    command.add_argument("after")
    command.add_argument("--json", action="store_true")

    command = commands.add_parser("edit", help="write an edited copy")
    command.add_argument("source")
    command.add_argument(
        "--set",
        dest="edits",
        action="append",
        required=True,
        metavar="EDIT",
        help="dsp.block.Param[@snapshot|@all]=value[min..max]; repeatable. "
        "[min..max] is only needed when inspect shows no range, and can't widen one",
    )
    command.add_argument(
        "--allow-decimal",
        action="store_true",
        help="allow decimals for whole numbers of unknown type (never for int)",
    )
    command.add_argument("--json", action="store_true")
    target = command.add_mutually_exclusive_group(required=True)
    target.add_argument("--out", help="new file name inside the presets folder")
    target.add_argument("--dry-run", action="store_true")

    midi = commands.add_parser("midi", help="optional live MIDI (Windows)")
    actions = midi.add_subparsers(dest="action", required=True)
    actions.add_parser("list", help="list MIDI outputs")
    command = actions.add_parser("snapshot", help="select a snapshot (dry run default)")
    command.add_argument("number", type=int)
    command.add_argument("--device", required=True, help="exact output name")
    command.add_argument("--channel", type=int, default=1)
    command.add_argument("--send", action="store_true", help="actually transmit")
    return parser


def _run(args: argparse.Namespace) -> int:
    if args.command == "serve":
        try:
            from .server import main as serve
        except ImportError as exc:
            raise HelixError(f"mcp SDK unavailable ({exc}). Run setup.cmd.") from exc
        serve(args.live_device, args.channel)
        return 0
    if args.command == "connect":
        return connect(args.target)
    if args.command == "midi":
        if args.action == "list":
            print("\n".join(WinMM().outputs()) or "No MIDI outputs found.")
            return 0
        result = select_snapshot(
            args.number, args.device, args.channel, send=args.send, check=True
        )
        status = "SENT" if result["sent"] else "DRY RUN (add --send to transmit)"
        print(
            f"{status}: snapshot {result['snapshot']} -> {result['device']!r}, "
            f"channel {result['channel']}, bytes {result['message']}"
        )
        if "device_status" in result:
            state = {True: "OK", False: "NOT READY", None: "UNKNOWN"}
            found = result["device_status"]
            print(f"Device check: {state[found['ready']]} ({found['detail']})")
        return 0

    library = Library(args.root)
    if args.command == "doctor":
        return doctor(library)
    if args.command == "list":
        print("\n".join(library.list()) or "No .hlx files found.")
        return 0
    if args.command == "inspect":
        data = library.inspect(args.file, args.block)
        show = _print_inspection
    elif args.command == "compare":
        data = library.compare(args.before, args.after)
        show = _print_changes
    else:
        edits = [parse_set(text, args.allow_decimal) for text in args.edits]
        if args.dry_run:
            data = library.preview(args.source, edits)
        else:
            data = library.save_copy(args.source, args.out, edits)
        show = _print_changes
    if args.json:
        print(json.dumps(data, indent=2))
        return 0
    show(data)
    for warning in data.get("warnings", []):
        print(f"Warning: {warning}")
    if args.command == "edit":
        print(f"Saved copy: {args.out}" if data["written"] else "Dry run: nothing written.")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command != "serve" and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")
        sys.stderr.reconfigure(errors="backslashreplace")
    try:
        return _run(args)
    except HelixError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
