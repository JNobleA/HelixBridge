"""Optional live snapshot selection through Windows winmm. Dry run by default."""

from __future__ import annotations

import ctypes
import sys
from typing import Any

from .core import HelixError

SNAPSHOT_CC = 69  # Helix global MIDI CC: values 0-7 select snapshots 1-8


class _MidiOutCaps(ctypes.Structure):
    _fields_ = [
        ("wMid", ctypes.c_uint16),
        ("wPid", ctypes.c_uint16),
        ("vDriverVersion", ctypes.c_uint32),
        ("szPname", ctypes.c_wchar * 32),
        ("wTechnology", ctypes.c_uint16),
        ("wVoices", ctypes.c_uint16),
        ("wNotes", ctypes.c_uint16),
        ("wChannelMask", ctypes.c_uint16),
        ("dwSupport", ctypes.c_uint32),
    ]


class WinMM:
    """Minimal winmm output wrapper. Tests inject a fake dll."""

    def __init__(self, dll: Any = None) -> None:
        if dll is None:
            if sys.platform != "win32":
                raise HelixError("Live MIDI is only available on Windows.")
            try:
                # 0x800 = LOAD_LIBRARY_SEARCH_SYSTEM32
                dll = ctypes.WinDLL("winmm.dll", winmode=0x800)
            except OSError as exc:
                raise HelixError(f"Cannot load winmm: {exc}") from exc
        uint, word_ptr = ctypes.c_uint32, ctypes.c_size_t
        handle = ctypes.c_void_p
        signatures = {
            "midiOutGetNumDevs": [],
            "midiOutGetDevCapsW": [word_ptr, ctypes.POINTER(_MidiOutCaps), uint],
            "midiOutOpen": [ctypes.POINTER(handle), uint, word_ptr, word_ptr, uint],
            "midiOutShortMsg": [handle, uint],
            "midiOutClose": [handle],
        }
        for name, argtypes in signatures.items():
            function = getattr(dll, name)
            function.argtypes = argtypes
            function.restype = uint
        self._dll = dll

    @staticmethod
    def _check(code: int, action: str) -> None:
        if code:
            raise HelixError(f"Windows MIDI error {code} while {action}.")

    def outputs(self) -> list[str]:
        names = []
        for index in range(self._dll.midiOutGetNumDevs()):
            caps = _MidiOutCaps()
            code = self._dll.midiOutGetDevCapsW(
                index, ctypes.byref(caps), ctypes.sizeof(caps)
            )
            self._check(code, f"reading output {index}")
            names.append(caps.szPname)
        return names

    def send(self, index: int, message: tuple[int, int, int]) -> None:
        handle = ctypes.c_void_p()
        self._check(
            self._dll.midiOutOpen(ctypes.byref(handle), index, 0, 0, 0),
            "opening the output (is another program using it?)",
        )
        try:
            packed = message[0] | message[1] << 8 | message[2] << 16
            code = self._dll.midiOutShortMsg(handle, packed)
        finally:
            closed = self._dll.midiOutClose(handle)
        self._check(code, "sending")
        self._check(closed, "closing the output (the message was already sent)")


def snapshot_message(snapshot: int, channel: int = 1) -> tuple[int, int, int]:
    for what, value, high in (("Snapshot", snapshot, 8), ("Channel", channel, 16)):
        if type(value) is not int or not 1 <= value <= high:
            raise HelixError(f"{what} must be a whole number from 1 to {high}.")
    return (0xB0 | channel - 1, SNAPSHOT_CC, snapshot - 1)


def output_status(device: str, backend: Any = None) -> dict[str, Any]:
    """Check whether an output is listed, without opening it or sending anything.

    "ready" is True, False, or None when the check could not be made.
    """
    if backend is None and sys.platform != "win32":
        return {"ready": None, "detail": "not checked: live MIDI needs Windows"}
    try:
        count = (backend or WinMM()).outputs().count(device)
    except HelixError as exc:
        return {"ready": None, "detail": f"not checked: {exc}"}
    if count == 1:
        return {"ready": True, "detail": "Windows lists this output"}
    if count:
        return {"ready": False, "detail": f"{count} outputs share this exact name"}
    return {
        "ready": False,
        "detail": "no output has this exact name; see 'helix midi list'",
    }


def select_snapshot(
    snapshot: int,
    device: str,
    channel: int = 1,
    *,
    send: bool = False,
    check: bool = False,
    backend: Any = None,
) -> dict[str, Any]:
    """Build the snapshot message; transmit only when send is exactly True.

    With check, a dry run also reports whether the output is connected.
    """
    message = snapshot_message(snapshot, channel)
    if not isinstance(device, str) or "helix" not in device.lower():
        raise HelixError("Refusing: the output name must contain 'Helix'.")
    if send is True:
        backend = backend or WinMM()
        matches = [i for i, name in enumerate(backend.outputs()) if name == device]
        if len(matches) != 1:
            raise HelixError(
                f"Expected exactly one output named {device!r}, found {len(matches)}. "
                "Copy the exact name from 'helix midi list'."
            )
        backend.send(matches[0], message)
    result = {
        "sent": send is True,
        "device": device,
        "channel": channel,
        "snapshot": snapshot,
        "message": " ".join(f"{byte:02X}" for byte in message),
    }
    if check and send is not True:
        result["device_status"] = output_status(device, backend)
    return result
