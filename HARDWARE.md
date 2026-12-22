# First Helix Floor check

Back up the Floor in HX Edit. Save unsaved changes, turn monitoring down and
use spare slots. Never import the synthetic demo or a copy of it.

- [ ] Export a real preset with delay and modulation. Ask the agent to change
  one familiar control, preview the difference and save a copy. Select an
  empty slot in HX Edit before importing the copy. Verify the intended knob moved.
- [ ] Play the same riff through both slots at low volume. Check that the change
  sounds as expected and the original is intact.
- [ ] Delay check. At a fixed tempo, compare two clearly different Time values
  with sync on, then off. Try changing the note division with sync on. Record
  which changes affect the repeats.
- [ ] Modulation check. Repeat with Speed or Rate on a synced chorus or phaser.
  Does sync override the knob? Record the model and result.
- [ ] In PowerShell run `.\\helix.cmd midi list`. Record the exact Helix output
  name. Confirm it appears only once and check the Floor's USB MIDI channel.
- [ ] Save edits and mute the monitors. Start on snapshot 1 of a test preset
  with two saved snapshots. Substitute the actual output name and channel below.
  Check the dry run first. Only then send and confirm the Floor shows snapshot 2.
  Repeat with 1 to return.

```powershell
.\\helix.cmd midi snapshot 2 --device "EXACT HELIX OUTPUT" --channel 1
.\\helix.cmd midi snapshot 2 --device "EXACT HELIX OUTPUT" --channel 1 --send
```

Record the firmware and HX Edit versions and any difference between the
preview and what you heard. Windows accepting a MIDI message does not confirm
that the Floor switched.
