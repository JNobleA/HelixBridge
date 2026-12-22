"""Reproduce the reviewed Floor subset from the pinned data in THIRD_PARTY.md."""
import hashlib
import json
import sys
from pathlib import Path

DIGEST = "025bdb96b063480799091ae8fb33b92ae04226cfcf4b6ee0a36a1ae77b548a18"
FLOAT = {
    "time_ms_0_2000", "time_ms_0_8000", "time_ms_20_1800", "time_ms_20_300",
    "time_ms_20_500", "q_knob", "eq_low_cut", "eq_high_cut", "percent_braced",
    "generic_knob", "percent", "percent_feedback", "volume", "volume_eq",
    "frequency", "pan", "time_ms", "raw_knob", "mod_low_cut", "mod_high_cut",
    "cab_low_cut", "cab_high_cut", "cab_mic_distance", "time_ms_reverb",
    "time_ms_0_4000", "dynamix_flanger_mix",
}
INTEGER = {"integer_slider", "integer_slider_signed"}


def build(raw):
    if hashlib.sha256(raw).hexdigest() != DIGEST:
        raise ValueError("Unexpected input. Review new control types before updating the pin.")
    # Parse data only. Never execute the JavaScript wrapper.
    data, _ = json.JSONDecoder().raw_decode(raw.decode().split("window.HX_DB = ", 1)[1])
    result = {}
    for model, item in sorted(data["models"].items()):
        if 2162689 not in item.get("d", [2162689]):
            continue
        controls = {}
        for key, _, display, low, high, default, *extra in item["p"]:
            # A different stereo default does not change the valid range.
            if any(set(row) - {"defs"} for row in extra) or display not in FLOAT | INTEGER:
                continue  # skip stereo variants, enumerations and unknown display types
            kind = float if display in FLOAT else int
            if type(low) is not kind or type(high) is not kind or not low <= default <= high:
                raise ValueError((model, key, low, default, high))
            if extra and not low <= extra[0]["defs"] <= high:
                raise ValueError((model, key, extra))
            if low < high:
                controls[key] = [low, high, kind.__name__]
        if controls:
            result[model] = controls
    return result


if __name__ == "__main__":
    ranges = build(Path(sys.argv[1]).read_bytes())
    target = Path(__file__).resolve().parents[1] / "helixbridge" / "ranges.json"
    lines = [json.dumps(k) + ": " + json.dumps(v, sort_keys=True) for k, v in ranges.items()]
    target.write_bytes(("{\n  " + ",\n  ".join(lines) + "\n}\n").encode())
    print(len(ranges), "models,", sum(map(len, ranges.values())), "controls")
