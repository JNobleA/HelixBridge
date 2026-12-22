import unittest
from unittest import mock

from helixbridge.core import HelixError
from helixbridge.midi import WinMM, select_snapshot, snapshot_message

NAME = "Mock Helix"


def fake_dll(names=(NAME,), open_code=0, send_code=0):
    dll = mock.MagicMock()

    def caps(index, ref, _size):
        ref._obj.szPname = names[index]
        return 0

    def open_output(ref, *_):
        ref._obj.value = 1234
        return open_code

    dll.midiOutGetNumDevs.return_value = len(names)
    dll.midiOutGetDevCapsW.side_effect = caps
    dll.midiOutOpen.side_effect = open_output
    dll.midiOutShortMsg.return_value = send_code
    dll.midiOutClose.return_value = 0
    return dll


class MidiTests(unittest.TestCase):
    def test_messages(self):
        self.assertEqual(
            [snapshot_message(n) for n in range(1, 9)],
            [(0xB0, 69, value) for value in range(8)],
        )
        self.assertEqual(snapshot_message(1, 16), (0xBF, 69, 0))
        for args in ((0,), (9,), (True,), (1.0,), (1, 0), (1, 17)):
            with self.subTest(args=args), self.assertRaises(HelixError):
                snapshot_message(*args)

    def test_dry_run_never_touches_backend(self):
        backend = mock.MagicMock()
        result = select_snapshot(3, NAME, backend=backend)
        self.assertFalse(result["sent"])
        self.assertEqual(result["message"], "B0 45 02")
        self.assertEqual(backend.mock_calls, [])

    def test_send_packs_message_and_closes(self):
        dll = fake_dll(("Other", NAME))
        self.assertTrue(select_snapshot(3, NAME, send=True, backend=WinMM(dll))["sent"])
        self.assertEqual(dll.midiOutOpen.call_args.args[1], 1)
        handle, packed = dll.midiOutShortMsg.call_args.args
        self.assertEqual((handle.value, packed), (1234, 0x0245B0))
        dll.midiOutClose.assert_called_once()

    def test_name_must_be_exact_unique_helix(self):
        for names, device in (
            ((NAME,), "mock helix"),
            ((NAME,), "Helix"),
            ((NAME, NAME), NAME),
            (("Synth",), "Synth"),
            ((), NAME),
        ):
            dll = fake_dll(names)
            with self.subTest(names=names, device=device):
                with self.assertRaises(HelixError):
                    select_snapshot(1, device, send=True, backend=WinMM(dll))
                dll.midiOutOpen.assert_not_called()

    def test_errors(self):
        dll = fake_dll(open_code=4)
        with self.assertRaisesRegex(HelixError, "error 4"):
            select_snapshot(1, NAME, send=True, backend=WinMM(dll))
        dll.midiOutShortMsg.assert_not_called()

        dll = fake_dll(send_code=5)
        with self.assertRaisesRegex(HelixError, "error 5"):
            select_snapshot(1, NAME, send=True, backend=WinMM(dll))
        dll.midiOutClose.assert_called_once()

    def test_non_windows(self):
        with mock.patch("helixbridge.midi.sys.platform", "linux"):
            with self.assertRaisesRegex(HelixError, "Windows"):
                WinMM()


if __name__ == "__main__":
    unittest.main()
