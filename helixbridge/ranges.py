"""Loader for the reviewed numeric range catalog, helixbridge/ranges.json.

Format: {model_id: {parameter_name: [min, max, "float" | "int"]}}

Delay Time rows may include a fourth value, the stereo maximum.
The file is optional. If any entry is invalid the whole catalog is rejected:
a partly trusted catalog is worse than none.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

CATALOG_PATH = Path(__file__).resolve().parent / "ranges.json"
MAX_CATALOG_BYTES = 8 * 1024 * 1024
KINDS = ("float", "int")

Entry = tuple[Any, Any, str]


@dataclass(frozen=True)
class Catalog:
    models: dict[str, dict[str, Entry]] = field(default_factory=dict)
    present: bool = False
    error: str | None = None

    stereo_max: dict[str, float] = field(default_factory=dict)

    def find(self, model: Any, parameter: str, stereo: Any = None) -> Entry | None:
        """Exact, case-sensitive lookup. No aliases and no fuzzy matching."""
        if not isinstance(model, str):
            return None
        entry = self.models.get(model, {}).get(parameter)
        if entry and parameter == "Time" and model in self.stereo_max:
            low, mono_max, kind = entry
            if stereo is not False:
                high = self.stereo_max[model]
                return low, high if stereo is True else min(high, mono_max), kind
        return entry

    def describe(self) -> str:
        if self.error:
            return f"invalid: {self.error}"
        if not self.present:
            return "not installed"
        count = sum(len(parameters) for parameters in self.models.values())
        return f"loaded: {len(self.models)} model(s), {count} parameter(s)"


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate key {key!r}")
        result[key] = value
    return result


def _constant(raw: str) -> Any:
    raise ValueError(f"{raw} is not allowed")


def _finite(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _entry(where: str, raw: Any) -> Entry:
    if not isinstance(raw, list) or len(raw) != 3:
        raise ValueError(f'{where}: expected [min, max, "float" or "int"]')
    low, high, kind = raw
    if kind not in KINDS:
        raise ValueError(f'{where}: type must be "float" or "int"')
    if not _finite(low) or not _finite(high):
        raise ValueError(f"{where}: min and max must be finite numbers")
    if not low < high:
        raise ValueError(f"{where}: min must be less than max")
    if kind == "int":
        if low != int(low) or high != int(high):
            raise ValueError(f"{where}: int limits must be whole numbers")
        low, high = int(low), int(high)
    return low, high, kind


def parse_catalog(data: bytes) -> Catalog:
    """Validate catalog bytes. Problems are returned in Catalog.error."""
    try:
        if len(data) > MAX_CATALOG_BYTES:
            raise ValueError("file is too large")
        raw = json.loads(
            data.decode("utf-8-sig"),
            object_pairs_hook=_unique,
            parse_constant=_constant,
        )
        if not isinstance(raw, dict):
            raise ValueError("the top level must be an object")
        models: dict[str, dict[str, Entry]] = {}
        stereo_max = {}
        for model, parameters in raw.items():
            if not model or not isinstance(parameters, dict):
                raise ValueError(f"model {model!r}: expected an object of parameters")
            for name in parameters:
                if not name or name.startswith("@"):
                    raise ValueError(f"{model}: {name!r} is not a parameter name")
            time = parameters.get("Time")
            if isinstance(time, list) and len(time) == 4:
                low, _, kind = _entry(model + ".Time", time[:3])
                if kind != "float" or not _finite(time[3]) or time[3] <= low:
                    raise ValueError(f"{model}.Time: invalid stereo maximum")
                stereo_max[model] = time[3]
                parameters["Time"] = time[:3]
            models[model] = {
                name: _entry(f"{model}.{name}", value)
                for name, value in parameters.items()
            }
    except RecursionError:
        return Catalog(present=True, error="JSON is nested too deeply")
    except ValueError as exc:  # includes JSON and UTF-8 errors
        return Catalog(present=True, error=str(exc))
    return Catalog(models, present=True, stereo_max=stereo_max)


def load_catalog(path: Path = CATALOG_PATH) -> Catalog:
    try:
        with path.open("rb") as handle:
            data = handle.read(MAX_CATALOG_BYTES + 1)
    except FileNotFoundError:
        return Catalog()
    except OSError as exc:
        return Catalog(present=True, error=f"cannot read the file: {exc.strerror}")
    return parse_catalog(data)
