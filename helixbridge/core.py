"""Offline .hlx parsing, inspection, editing and comparison.

Edits replace only the affected number/boolean tokens in the original text, so
every other byte of the export (metadata, unknown fields, number formatting)
survives unchanged.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from functools import cached_property
from json.decoder import scanstring
from pathlib import Path
from typing import Any, Iterable

from .ranges import Catalog, load_catalog

DEFAULT_ROOT = Path(__file__).resolve().parent.parent / "presets"
HELIX_FLOOR_DEVICE_ID = 2162689
KNOWN_VERSION = 6
MAX_BYTES = 8 * 1024 * 1024
MAX_DEPTH = 64
MAX_EDITS = 100
MAX_DIFFS = 500
DSPS = ("dsp0", "dsp1")
SNAPSHOTS = range(1, 9)
TONE = ("data", "tone")

_MISSING = object()
_BOM = b"\xef\xbb\xbf"
_WS = re.compile(r"[ \t\r\n]*")
_SNAPSHOT_KEY = re.compile(r"snapshot([0-7])")
_BAD_CHARS =re.compile(r'[<>:"|?*\x00-\x1f]')
_RESERVED = re.compile(r"(CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(COM|LPT)[0-9¹²³])", re.I)


class HelixError(Exception):
    """An expected failure with a message suitable for the user."""


# ---------------------------------------------------------------- helpers


def _get(node: Any, *keys: str) -> Any:
    for key in keys:
        if not isinstance(node, dict):
            return None
        node = node.get(key)
    return node


def _is_num(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _same(a: Any, b: Any) -> bool:
    """JSON equality that does not confuse true with 1."""
    return isinstance(a, bool) == isinstance(b, bool) and a == b


def _path(path: Iterable[str]) -> str:
    return ".".join(path)


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise HelixError(f"Malformed preset: duplicate JSON key {key!r}.")
        result[key] = value
    return result


def _finite_float(raw: str) -> float:
    value = float(raw)
    if not math.isfinite(value):
        raise HelixError("Malformed preset: number out of range.")
    return value


def _bad_constant(raw: str) -> Any:
    raise HelixError(f"Malformed preset: {raw} is not valid JSON.")


def _check_depth(doc: Any) -> None:
    level = [doc]
    for _ in range(MAX_DEPTH):
        level = [
            child
            for node in level
            if isinstance(node, (dict, list))
            for child in (node.values() if isinstance(node, dict) else node)
        ]
        if not level:
            return
    raise HelixError("Malformed preset: JSON is nested too deeply.")


def _leaves(node: Any, path: tuple[str, ...] = ()) -> dict[tuple[str, ...], Any]:
    if isinstance(node, (dict, list)) and node:
        items = node.items() if isinstance(node, dict) else enumerate(node)
        result: dict[tuple[str, ...], Any] = {}
        for key, value in items:
            result.update(_leaves(value, path + (str(key),)))
        return result
    return {path: node}


def _scalar_spans(text: str) -> dict[tuple[str, ...], tuple[int, int]]:
    """Locate each scalar value in text already known to be valid JSON."""
    spans: dict[tuple[str, ...], tuple[int, int]] = {}
    decoder = json.JSONDecoder()

    def skip(i: int) -> int:
        return _WS.match(text, i).end()  # type: ignore[union-attr]

    def walk(i: int, path: tuple[str, ...]) -> int:
        i = skip(i)
        opener = text[i]
        if opener not in "{[":
            _, end = decoder.raw_decode(text, i)
            spans[path] = (i, end)
            return end
        closer = "}" if opener == "{" else "]"
        i = skip(i + 1)
        if text[i] == closer:
            return i + 1
        index = 0
        while True:
            if opener == "{":
                key, i = scanstring(text, i + 1)
                i = skip(i) + 1  # step over the colon
            else:
                key = str(index)
                index += 1
            i = skip(walk(i, path + (key,)))
            if text[i] == closer:
                return i + 1
            i = skip(i + 1)  # step over the comma

    walk(0, ())
    return spans


# ---------------------------------------------------------------- preset


@dataclass(frozen=True)
class Preset:
    text: str
    bom: bool
    doc: dict[str, Any]

    @classmethod
    def parse(cls, data: bytes) -> Preset:
        if len(data) > MAX_BYTES:
            raise HelixError("Preset is too large (limit 8 MiB).")
        bom = data.startswith(_BOM)
        try:
            text = data[len(_BOM) if bom else 0 :].decode("utf-8")
            doc = json.loads(
                text,
                object_pairs_hook=_unique_object,
                parse_float=_finite_float,
                parse_constant=_bad_constant,
            )
        except UnicodeDecodeError as exc:
            raise HelixError("Malformed preset: not UTF-8 text.") from exc
        except RecursionError as exc:
            raise HelixError("Malformed preset: JSON is nested too deeply.") from exc
        except ValueError as exc:
            raise HelixError(f"Malformed preset: invalid JSON ({exc}).") from exc
        _check_depth(doc)
        if _get(doc, "schema") != "L6Preset":
            raise HelixError(
                'Unsupported file: expected a single-preset export with schema "L6Preset".'
            )
        tone = _get(doc, *TONE)
        if not isinstance(tone, dict):
            raise HelixError("Malformed preset: data.tone is missing or not an object.")
        present = [dsp for dsp in DSPS if dsp in tone]
        if not present or any(not isinstance(tone[dsp], dict) for dsp in present):
            raise HelixError("Malformed preset: missing or invalid dsp0/dsp1 section.")
        return cls(text, bom, doc)

    @property
    def tone(self) -> dict[str, Any]:
        return self.doc["data"]["tone"]

    @property
    def current_snapshot(self) -> int | None:
        index = _get(self.tone, "global", "@current_snapshot")
        return index + 1 if _is_num(index) and index in range(8) else None

    def warnings(self) -> list[str]:
        found = []
        device = _get(self.doc, "data", "device")
        if device != HELIX_FLOOR_DEVICE_ID:
            found.append(
                f"Device id {device!r} is not the id this tool associates with "
                f"Helix Floor ({HELIX_FLOOR_DEVICE_ID})."
            )
        if self.doc.get("version") != KNOWN_VERSION:
            found.append(f"Unrecognised preset version {self.doc.get('version')!r}.")
        return found

    def overrides(self, dsp: str, block: str, param: str) -> dict[int, Any]:
        found = {}
        for number in SNAPSHOTS:
            entry = _get(
                self.tone, f"snapshot{number - 1}", "controllers", dsp, block, param
            )
            if isinstance(entry, dict) and "@value" in entry:
                found[number] = entry["@value"]
        return found

    def controller(self, dsp: str, block: str, param: str) -> dict[str, Any] | None:
        entry = _get(self.tone, "controller", dsp, block, param)
        return entry if isinstance(entry, dict) else None

    def file_range(self, dsp: str, block: str, param: str) -> tuple[Any, Any] | None:
        """The @min/@max stored in this file; never a guessed model range."""
        entry = self.controller(dsp, block, param) or {}
        low, high = entry.get("@min"), entry.get("@max")
        if _is_num(low) and _is_num(high):
            return (min(low, high), max(low, high))
        return None

    def catalog_exclusion(self, model: Any = None) -> str | None:
        """Why the reviewed catalog must not be applied here, or None if it may."""
        if _get(self.doc, "data", "device") != HELIX_FLOOR_DEVICE_ID:
            return "the preset is not from a Helix Floor"
        application = _get(self.doc, "data", "meta", "application")
        for text in (application, model):
            if isinstance(text, str) and text.upper().startswith("SYNTHETIC"):
                return "the data is synthetic"
        return None


# ---------------------------------------------------------------- ranges

_SOURCE_NAMES = {
    "catalog": "reviewed catalog range",
    "controller": "range stored in the file",
    "user": "supplied range",
}


def _plausible(value: Any, low: Any, high: Any, kind: str) -> bool:
    """Could a stored value come from this range? Allows 32-bit float rounding."""
    if low <= value <= high:
        return True
    if kind == "int":
        return False
    try:
        return any(math.isclose(value, end, rel_tol=1e-6) for end in (low, high))
    except OverflowError:
        return False


def resolve_range(
    preset: Preset,
    catalog: Catalog,
    where: tuple[str, str, str],
    label: str,
    warnings: list[str],
    user: tuple[Any, Any] | None = None,
) -> dict[str, Any] | None:
    """Intersect the catalog, controller and user ranges for one parameter.

    Returns None when no source knows a range. Raises HelixError when sources
    contradict each other or the values already in the file.
    """
    dsp, block_name, parameter = where
    block = preset.tone[dsp][block_name]
    model, base = block.get("@model"), block[parameter]
    sources: dict[str, list[Any]] = {}
    kind = None

    entry = None
    if preset.catalog_exclusion(model) is None:
        entry = catalog.find(model, parameter, block.get("@stereo"))
    if entry:
        low, high, kind = entry
        stale = (
            f"The catalog entry for {model} may be stale or wrong for this preset, "
            "so the edit is refused."
        )
        if not _is_num(base):
            raise HelixError(
                f"{label}: the reviewed catalog lists a number, but the file stores "
                f"{json.dumps(base)}. {stale}"
            )
        for value in (base, *preset.overrides(*where).values()):
            if not _is_num(value):
                continue
            if kind == "int" and value != int(value):
                raise HelixError(
                    f"{label}: the reviewed catalog lists whole numbers, but the file "
                    f"stores {value}. {stale}"
                )
            if not _plausible(value, low, high, kind):
                raise HelixError(
                    f"{label}: the file stores {value}, outside the reviewed catalog "
                    f"range [{low}, {high}]. {stale}"
                )
        sources["catalog"] = [low, high]

    stored = preset.file_range(*where)
    if stored:
        sources["controller"] = list(stored)
        if entry and not all(_plausible(end, low, high, kind) for end in stored):
            warnings.append(
                f"{label}: the controller range [{stored[0]}, {stored[1]}] extends "
                f"beyond the reviewed catalog range [{low}, {high}]; only the overlap "
                "is allowed."
            )
    if user:
        sources["user"] = list(user)
    if not sources:
        return None

    bottom = max(ends[0] for ends in sources.values())
    top = min(ends[1] for ends in sources.values())
    if bottom > top:
        listed = "; ".join(
            f"{_SOURCE_NAMES[name]} [{ends[0]}, {ends[1]}]"
            for name, ends in sources.items()
        )
        raise HelixError(f"{label}: conflicting ranges with no overlap: {listed}.")
    return {"min": bottom, "max": top, "type": kind, "sources": sources}


def inspect(
    preset: Preset, block_filter: str | None = None, catalog: Catalog = Catalog()
) -> dict[str, Any]:
    """Describe a preset. block_filter is 'dsp0.block1' style."""
    warnings = preset.warnings()
    exclusion = preset.catalog_exclusion()
    if catalog.error and not exclusion:
        warnings.append(
            f"ranges.json is invalid, so it is ignored here and edits are refused: "
            f"{catalog.error}."
        )
    blocks = []
    for dsp in DSPS:
        for name, block in (preset.tone.get(dsp) or {}).items():
            if block_filter and block_filter != f"{dsp}.{name}":
                continue
            if not isinstance(block, dict):
                warnings.append(f"{dsp}.{name} is not an object; skipped.")
                continue
            attributes, parameters = {}, {}
            for key, value in block.items():
                if key.startswith("@"):
                    attributes[key] = value
                    continue
                info: dict[str, Any] = {"value": value}
                if isinstance(value, bool):
                    info["type"] = "bool"
                elif _is_num(value):
                    info["type"] = "number"
                else:
                    info["type"] = "unsupported"
                file_range = preset.file_range(dsp, name, key)
                if file_range:
                    info["file_range"] = list(file_range)
                if info["type"] != "unsupported":
                    try:
                        resolved = resolve_range(
                            preset,
                            catalog,
                            (dsp, name, key),
                            f"{dsp}.{name}.{key}",
                            warnings,
                        )
                        if info["type"] == "number":
                            info["range"] = resolved  # null means unknown
                    except HelixError as exc:
                        info["range_conflict"] = str(exc)
                controller = preset.controller(dsp, name, key)
                if controller:
                    info["controller"] = controller
                overrides = preset.overrides(dsp, name, key)
                if overrides:
                    info["snapshots"] = {str(n): v for n, v in overrides.items()}
                parameters[key] = info
            blocks.append(
                {
                    "location": f"{dsp}.{name}",
                    "model": block.get("@model"),
                    "attributes": attributes,
                    "parameters": parameters,
                }
            )
    if block_filter and not blocks:
        raise HelixError(f"No block at {block_filter!r}.")
    snapshots = []
    for number in SNAPSHOTS:
        snap = preset.tone.get(f"snapshot{number - 1}")
        if isinstance(snap, dict):
            snapshots.append(
                {
                    "number": number,
                    "name": snap.get("@name"),
                    "valid": snap.get("@valid"),
                    "blocks_enabled": snap.get("blocks"),
                }
            )
    return {
        "preset_name": _get(preset.doc, "data", "meta", "name"),
        "device": _get(preset.doc, "data", "device"),
        "device_version": _get(preset.doc, "data", "device_version"),
        "range_catalog": f"not used: {exclusion}" if exclusion else catalog.describe(),
        "current_snapshot": preset.current_snapshot,
        "snapshots": snapshots,
        "blocks": blocks,
        "warnings": warnings,
    }


def _diff(a: Preset, b: Preset) -> list[tuple[tuple[str, ...], Any, Any]]:
    left, right = _leaves(a.doc), _leaves(b.doc)
    return [
        (path, left.get(path, _MISSING), right.get(path, _MISSING))
        for path in dict.fromkeys([*left, *right])
        if path not in left or path not in right or not _same(left[path], right[path])
    ]


def compare(a: Preset, b: Preset) -> dict[str, Any]:
    changes = []
    differences = _diff(a, b)
    for path, before, after in differences[:MAX_DIFFS]:
        item: dict[str, Any] = {"path": _path(path), "kind": "changed"}
        # Paths keep the file's zero-based names; this is the number on the Helix.
        section = _SNAPSHOT_KEY.fullmatch(path[2]) if path[:2] == TONE and path[2:] else None
        if section:
            item["snapshot"] = int(section[1]) + 1
        if before is _MISSING:
            item["kind"] = "added"
        else:
            item["before"] = before
        if after is _MISSING:
            item["kind"] = "removed"
        else:
            item["after"] = after
        changes.append(item)
    return {
        "total": len(differences),
        "truncated": len(differences) > MAX_DIFFS,
        "changes": changes,
    }


# ---------------------------------------------------------------- editing


@dataclass(frozen=True)
class Edit:
    dsp: str
    block: str
    parameter: str
    value: bool | int | float
    snapshot: int | str | None = None  # 1-8, "all", or None for the base value
    min: int | float | None = None
    max: int | float | None = None
    allow_decimal: bool = False

    @property
    def label(self) -> str:
        suffix = "" if self.snapshot is None else f"@{self.snapshot}"
        return f"{self.dsp}.{self.block}.{self.parameter}{suffix}"


def _finite(value: Any, what: str) -> None:
    try:
        good = _is_num(value) and math.isfinite(value)
    except OverflowError:
        good = False
    if not good:
        raise HelixError(f"{what} must be a finite number.")


def _check_bounds(
    preset: Preset, edit: Edit, base: Any, catalog: Catalog, warnings: list[str]
) -> dict[str, Any]:
    _finite(edit.value, f"{edit.label}: value")
    if (edit.min is None) != (edit.max is None):
        raise HelixError(f"{edit.label}: give both min and max, or neither.")
    user = None
    if edit.min is not None:
        _finite(edit.min, f"{edit.label}: min")
        _finite(edit.max, f"{edit.label}: max")
        if edit.min > edit.max:
            raise HelixError(f"{edit.label}: min is greater than max.")
        user = (edit.min, edit.max)
    where = (edit.dsp, edit.block, edit.parameter)
    resolved = resolve_range(preset, catalog, where, edit.label, warnings, user)
    if resolved is None:
        model = preset.tone[edit.dsp][edit.block].get("@model")
        exclusion = preset.catalog_exclusion(model)
        if exclusion:
            reason = f"the reviewed catalog is not used because {exclusion}"
        elif not catalog.present:
            reason = "no reviewed catalog is installed"
        else:
            reason = f"the reviewed catalog has no entry for it under model {model!r}"
        raise HelixError(
            f"{edit.label}: this file stores no range for the parameter, and {reason} "
            f"(current raw value {base}). Supply min and max in raw file units "
            "that you have verified; do not guess. To find them, set the control to "
            "each end in HX Edit, export both presets and compare them."
        )
    if list(resolved["sources"]) == ["user"] and not edit.min <= base <= edit.max:
        raise HelixError(
            f"{edit.label}: the supplied range excludes the current value "
            f"{base}, so it is probably wrong."
        )
    for source, (low, high) in resolved["sources"].items():
        if not low <= edit.value <= high:
            raise HelixError(
                f"{edit.label}: {edit.value} is outside the "
                f"{_SOURCE_NAMES[source]} [{low}, {high}]."
            )
    return resolved


def _plan_edit(
    preset: Preset,
    edit: Edit,
    catalog: Catalog,
    warnings: list[str],
    validation: list[dict[str, Any]],
) -> dict[tuple[str, ...], bool | int | float]:
    if edit.dsp not in DSPS:
        raise HelixError(f"{edit.label}: dsp must be dsp0 or dsp1.")
    if edit.parameter.startswith("@"):
        raise HelixError(f"{edit.label}: '@' attributes are read-only.")
    block = _get(preset.tone, edit.dsp, edit.block)
    if not isinstance(block, dict):
        raise HelixError(f"{edit.label}: no such block.")
    if edit.parameter not in block:
        names = ", ".join(k for k in block if not k.startswith("@")) or "none"
        raise HelixError(f"{edit.label}: no such parameter. Existing: {names}.")

    where = (edit.dsp, edit.block, edit.parameter)
    base = block[edit.parameter]
    base_path = (*TONE, *where)
    overrides = preset.overrides(*where)
    paths = {
        n: (*TONE, f"snapshot{n - 1}", "controllers", *where, "@value")
        for n in overrides
    }

    if edit.snapshot is None:
        if overrides:
            raise HelixError(
                f"{edit.label}: has snapshot overrides, so changing only the base "
                "value may have no audible effect. Choose a snapshot 1-8 or 'all'."
            )
        old = {base_path: base}
        if preset.controller(*where):
            warnings.append(
                f"{edit.label}: assigned to a controller, which can override this value."
            )
        valid = [
            n
            for n in SNAPSHOTS
            if _get(preset.tone, f"snapshot{n - 1}", "@valid") is True
        ]
        if len(valid) > 1:
            warnings.append(
                f"{edit.label}: not stored per snapshot, so this changes the sound "
                "in every snapshot that uses this block."
            )
    elif edit.snapshot == "all":
        old = {base_path: base} | {paths[n]: v for n, v in overrides.items()}
    elif _is_num(edit.snapshot) and edit.snapshot in SNAPSHOTS:
        number = int(edit.snapshot)
        if number not in overrides:
            raise HelixError(
                f"{edit.label}: snapshot {number} has no existing override; "
                "HelixBridge does not create new ones."
            )
        old = {paths[number]: overrides[number]}
        # The base mirrors the active snapshot; keep that relationship intact.
        if preset.current_snapshot == number and _same(base, overrides[number]):
            old[base_path] = base
    else:
        raise HelixError(f"{edit.label}: snapshot must be 1-8 or 'all'.")

    if isinstance(base, bool):
        if not isinstance(edit.value, bool):
            raise HelixError(f"{edit.label}: needs true or false.")
        if edit.min is not None or edit.max is not None:
            raise HelixError(f"{edit.label}: ranges do not apply to true/false.")
        if not all(isinstance(v, bool) for v in old.values()):
            raise HelixError(f"{edit.label}: inconsistent value types in the file.")
        resolve_range(preset, catalog, where, edit.label, warnings)  # type conflicts
        validation.append({"edit": edit.label, "type": "bool", "range": None})
        return dict.fromkeys(old, edit.value)

    if not _is_num(base) or not all(_is_num(v) for v in old.values()):
        raise HelixError(f"{edit.label}: only numeric and true/false values are editable.")
    current = base
    if edit.snapshot not in (None, "all"):
        current = overrides[int(edit.snapshot)]
    resolved = _check_bounds(preset, edit, current, catalog, warnings)
    validation.append({"edit": edit.label, "type": "number", "range": resolved})
    value = edit.value
    integral = value == int(value)
    evidence = [base, *overrides.values(), *(preset.file_range(*where) or ())]
    if not integral and resolved["type"] == "int":
        raise HelixError(
            f"{edit.label}: the reviewed catalog lists this as a whole-number "
            f"parameter, so {value} is refused even if decimals are allowed."
        )
    if not integral and resolved["type"] is None and not edit.allow_decimal:
        if not any(isinstance(v, float) for v in evidence):
            raise HelixError(
                f"{edit.label}: stored as a whole number, so it may be a list "
                "choice. Allow decimals explicitly if you know it is continuous."
            )
    return {
        path: int(value) if integral and isinstance(before, int) else float(value)
        for path, before in old.items()
    }


_TIME_SYNC = {
    "Time": "TempoSync1", "TimeA": "TempoSync1", "TimeB": "TempoSync2",
    "Left Time": "TempoSync1", "Right Time": "TempoSync2",
    "LTime": "TempoSync1", "RTime": "TempoSync2", "Step Time": "TempoSync1",
}


def _sync_warnings(before: Preset, after: Preset, edits: list[Edit]) -> list[str]:
    """Check effective values after the full batch, including snapshot overrides."""
    warnings = []
    for edit in edits:
        sync = _TIME_SYNC.get(edit.parameter)
        if not sync:
            continue
        dsp, block = edit.dsp, edit.block
        old = before.tone[dsp][block]
        new = after.tone[dsp][block]
        old_times = before.overrides(dsp, block, edit.parameter)
        times = after.overrides(dsp, block, edit.parameter)
        synced = after.overrides(dsp, block, sync)
        targets = SNAPSHOTS if edit.snapshot in (None, "all") else [edit.snapshot]
        if any(
            synced.get(n, new.get(sync)) is True
            and not _same(old_times.get(n, old[edit.parameter]), times.get(n, new[edit.parameter]))
            for n in targets
        ):
            warnings.append(
                f"{edit.label}: {sync} is on. Tempo sync may override the delay time. "
                "Turn sync off or change the note division in HX Edit."
            )
    return warnings


def apply_edits(
    preset: Preset, edits: list[Edit], catalog: Catalog = Catalog()
) -> tuple[bytes, dict[str, Any]]:
    """Validate all edits, then return the new file content and a report.

    Library passes the installed catalog; the default is an empty one.
    """
    if not edits:
        raise HelixError("No edits given.")
    if len(edits) > MAX_EDITS:
        raise HelixError(f"Too many edits (limit {MAX_EDITS}).")
    if catalog.error and preset.catalog_exclusion() is None:
        raise HelixError(
            f"ranges.json is invalid, so edits are refused: {catalog.error}. "
            "Restore the file from the release, or remove it to supply ranges yourself."
        )
    warnings = preset.warnings()
    validation: list[dict[str, Any]] = []
    planned: dict[tuple[str, ...], bool | int | float] = {}
    errors = []
    for edit in edits:
        try:
            plan = _plan_edit(preset, edit, catalog, warnings, validation)
            if planned.keys() & plan.keys():
                raise HelixError(f"{edit.label}: two edits target the same value.")
            planned.update(plan)
        except HelixError as exc:
            errors.append(str(exc))
    if errors:
        raise HelixError("\n".join(errors))

    old = _leaves(preset.doc)
    planned = {p: v for p, v in planned.items() if not _same(old[p], v)}
    if not planned:
        raise HelixError("Nothing to change: every value is already set.")

    spans = _scalar_spans(preset.text)
    text = preset.text
    for path in sorted(planned, key=lambda p: spans[p][0], reverse=True):
        start, end = spans[path]
        text = text[:start] + json.dumps(planned[path]) + text[end:]
    data = (_BOM if preset.bom else b"") + text.encode("utf-8")

    result = Preset.parse(data)
    warnings.extend(_sync_warnings(preset, result, edits))
    actual = {path: after for path, _, after in _diff(preset, result)}
    if actual.keys() != planned.keys() or any(
        not _same(actual[p], planned[p]) for p in planned
    ):
        raise HelixError("Internal check failed: unexpected changes. Nothing written.")
    return data, {
        **compare(preset, result),
        "validation": validation,
        "warnings": warnings,
    }


# ---------------------------------------------------------------- files


class Library:
    """All file access, confined to one directory."""

    def __init__(
        self, root: Path | str = DEFAULT_ROOT, catalog: Catalog | None = None
    ) -> None:
        self.root = Path(root).resolve()
        if catalog is not None:
            self.catalog = catalog

    @cached_property
    def catalog(self) -> Catalog:
        """The installed ranges.json, read once on first use."""
        return load_catalog()

    def resolve(self, name: str) -> Path:
        if not isinstance(name, str) or not name:
            raise HelixError("A preset file name is required.")
        parts = name.replace("\\", "/").split("/")
        for part in parts:
            if (
                part in ("", ".", "..")
                or part[-1] in ". "
                or _BAD_CHARS.search(part)
                or _RESERVED.fullmatch(part.split(".")[0].rstrip())
            ):
                raise HelixError(
                    f"Unsafe path {name!r}: use a plain name relative to the presets folder."
                )
        if not parts[-1].lower().endswith(".hlx"):
            raise HelixError("Only .hlx files are supported.")
        try:
            path = self.root.joinpath(*parts).resolve()
        except (OSError, RuntimeError, ValueError) as exc:
            raise HelixError(f"Cannot resolve path {name!r}.") from exc
        if not path.is_relative_to(self.root):
            raise HelixError(f"Unsafe path {name!r}: it leaves the presets folder.")
        return path

    def list(self) -> list[str]:
        if not self.root.is_dir():
            raise HelixError("The presets folder does not exist.")
        return sorted(
            path.relative_to(self.root).as_posix()
            for path in self.root.rglob("*")
            if path.suffix.lower() == ".hlx"
            and path.is_file()
            and path.resolve().is_relative_to(self.root)
        )

    def load(self, name: str) -> Preset:
        path = self.resolve(name)
        if not path.is_file():
            raise HelixError(f"Preset not found: {name}")
        try:
            with path.open("rb") as handle:
                data = handle.read(MAX_BYTES + 1)
        except OSError as exc:
            raise HelixError(f"Cannot read {name}: {exc.strerror}") from exc
        return Preset.parse(data)

    def inspect(self, name: str, block: str | None = None) -> dict[str, Any]:
        return {"file": name, **inspect(self.load(name), block, self.catalog)}

    def compare(self, before: str, after: str) -> dict[str, Any]:
        return compare(self.load(before), self.load(after))

    def preview(self, source: str, edits: list[Edit]) -> dict[str, Any]:
        _, report = apply_edits(self.load(source), edits, self.catalog)
        return {"written": False, **report}

    def save_copy(self, source: str, output: str, edits: list[Edit]) -> dict[str, Any]:
        target = self.resolve(output)
        if not target.parent.is_dir():
            raise HelixError("The output folder does not exist.")
        data, report = apply_edits(self.load(source), edits, self.catalog)
        try:
            handle = target.open("xb")  # atomic refusal to overwrite
        except FileExistsError as exc:
            raise HelixError(f"Refusing to overwrite existing file: {output}") from exc
        except OSError as exc:
            raise HelixError(f"Cannot create {output}: {exc.strerror}") from exc
        try:
            with handle:
                handle.write(data)
        except OSError as exc:
            target.unlink(missing_ok=True)
            raise HelixError(f"Could not write {output}: {exc.strerror}") from exc
        return {"written": True, "output": output, **report}
