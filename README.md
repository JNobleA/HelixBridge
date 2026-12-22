# HelixBridge

**Tell Claude or Codex what you want to hear.** Your AI agent reads your
Line 6 Helix Floor preset, finds the controls that shape your sound and
explains what it would change. You get an edited copy to try alongside the
original.

> My lead sounds muddy when I play with the band. Can you make it cut through
> without changing my clean snapshot? Show me what you'd change and why.

## From a chat to your pedal

1. **Export a tone you already play.** After [setup](#set-up-windows), use
   HX Edit to export one preset into the HelixBridge `presets` folder.
2. **Describe the change in your usual Claude or Codex chat.** Your agent
   can inspect the amps, effects and snapshots, check parameter limits and
   preview the edits. If a control is shared across snapshots, ask the agent
   to leave it alone or explain the trade-off.
3. **Ask for a copy.** Once you're happy with the plan, ask your agent to
   save a new `.hlx` file and show you exactly what changed.
4. **Plug in and play.** Back up your Helix, then import the copy into a
   spare slot in HX Edit. Compare it with the original and tell your agent
   what you hear. Try “The lead is clearer now. Keep that, but give the
   delay one or two more repeats.”

HelixBridge edits existing controls. It doesn't listen to your guitar or
add new effects. Your original file stays untouched. [Live snapshot switching](#optional-switch-snapshots-over-usb-midi)
is optional and off by default.

**Preview release.** This unofficial project is independent of Line 6.
Testing on a physical Helix Floor is still pending.

## Set up (Windows)

1. Install Python 3.11 or newer from [python.org](https://www.python.org/downloads/).
2. On the release page, download `HelixBridge-0.2.1.zip`, not "Source code".
   Right-click it and choose **Extract All**. `setup.cmd` won't work from inside the zip.
3. Move the extracted `HelixBridge` folder somewhere permanent, such as
   `C:\HelixBridge`. If you move it later, connect your assistant again.
4. Double-click `setup.cmd`. It creates a private `.venv`, installs the MCP SDK
   (internet needed), then runs diagnostics and self-tests. It takes about a minute
   and ends with **Setup complete**. Windows may warn about a file from the internet;
   continue only if you downloaded it from this project's release page.
5. To use an AI assistant, double-click `connect.cmd` (see
   [below](#connect-an-ai-assistant-mcp)).

For the commands below, open the folder in File Explorer, right-click an empty
area and choose **Open in Terminal**. Run `.\helix.cmd doctor` if anything
misbehaves, or run `setup.cmd` again: it repairs a broken installation.

## Five-minute smoke test

The included `SYNTHETIC-demo.hlx` is made-up test data. **Do not import it.**

```bat
.\helix.cmd doctor
.\helix.cmd inspect SYNTHETIC-demo.hlx
.\helix.cmd edit SYNTHETIC-demo.hlx --set "dsp0.block0.Drive@2=0.62" --dry-run
.\helix.cmd edit SYNTHETIC-demo.hlx --set "dsp0.block0.Drive@2=0.62" --out demo-copy.hlx
.\helix.cmd compare SYNTHETIC-demo.hlx demo-copy.hlx
```

The comparison should show one difference, `0.5 -> 0.62`, marked `[Snapshot 2]`. The raw
path beside it says `snapshot1` because the file counts from 0. Repeating the `--out`
command should refuse to overwrite the copy.

Then try a real preset:

1. Back up your Helix in HX Edit. In the Presets list, select your source
   preset, choose **Export** and save the single `.hlx` file into `presets\`.
2. Inspect it, and compare a few values with what HX Edit shows.
3. Save a copy with one small change, and run `compare`.
4. Turn your monitors down. Select a spare **empty** slot in HX Edit and
   choose **Import**. Choose the edited file. Import replaces the selected slot,
   so check the destination before confirming. The copy keeps the original
   preset name. Rename it in HX Edit and check each affected snapshot.

## Editing

`inspect` shows the names to use. `dsp0` and `dsp1` are the two processors (Path 1
and Path 2). `block0` is the block's label in the file, not always its place on
screen, so check the `model` shown beside it. `@2` means snapshot 2. The **base**
value is the one stored on the block itself.

Each `--set` is one change; repeat it for several. If any is invalid, nothing is
written.

| Form | Meaning |
| --- | --- |
| `dsp0.block2.TempoSync1=false` | Set an on/off parameter |
| `dsp0.block0.Drive@2=0.62` | Change snapshot 2's stored value |
| `dsp0.block0.Drive@all=0.62` | Change the base and every existing snapshot value |
| `dsp0.block0.Tone=0.6[0..1]` | Supply a min and max you have checked, if `inspect` shows none |

- **Values are raw file values.** A knob shown as 6.2 may be stored as `0.62`.
- **Ranges are never invented.** `inspect` shows each known range, its type and where
  it came from. If it shows none, you must supply `[min..max]`. To find one safely, set
  the control to each end in HX Edit, export both, and compare. See
  [Where ranges come from](#where-ranges-come-from).
- **Delay time:** tempo sync may override a `Time` edit. Turn sync off in the
  same batch or change the note division in HX Edit.
- **Snapshots:** a parameter with snapshot values needs `@1`-`@8` or `@all`. Editing
  the active snapshot also updates the matching base value.
- **Whole numbers** may be list choices such as a mic type. Decimals are always refused
  for type `int` and always fine for type `float`. If the type is unknown and the file
  stores a whole number, they are refused unless you add `--allow-decimal`.

### Where ranges come from

The bundled [numeric catalogue and source notice](THIRD_PARTY.md) cover 4,581
model and parameter combinations across 668 models. Verify changes in HX Edit,
especially when using older firmware.

| Source | Meaning |
| --- | --- |
| `catalog` | The reviewed catalog, `helixbridge\ranges.json`, for this exact model |
| `controller` | The controller min/max stored in the preset |
| `user` | The `[min..max]` you typed |

When several apply, only values inside **all** of them are allowed, so typing a range
can narrow the limits but never widen them. The catalog is used only for real Helix
Floor presets, not the synthetic demo or other devices. Models and parameters it
doesn't list follow the rules above.

If the catalog disagrees with a value already in your preset, `inspect` shows
**Not editable** with the reason and the edit is refused, because the catalog entry may be
out of date. If `ranges.json` itself is damaged, `doctor` reports it and edits to real
Floor presets are refused until you restore or remove it.

Add `--json` to `inspect`, `edit` or `compare` for full machine-readable output.
To use another folder: `.\helix.cmd --root "D:\My Presets" list`.

## Connect an AI assistant (MCP)

Run `setup.cmd` first, then double-click `connect.cmd` and choose:

- **Claude Desktop:** use Settings > Developer > Edit Config to check the
  config location, then fully quit the app. The helper checks both the usual
  `%APPDATA%\Claude` folder and the packaged Windows app folder. If it finds
  both, select the matching path. Cancel if unsure. After restarting, verify
  HelixBridge appears in the tools menu. **If HelixBridge doesn't appear after
  restarting Claude Desktop, run `connect.cmd` again and choose the other folder**
  if available. The helper keeps your other entries, saves a
  dated `.bak` copy beside the file, asks before replacing an existing HelixBridge entry,
  and won't touch a file it can't read properly. Backups contain everything the
  original did, including any keys, so delete them once you no longer need them.
- **Claude Code** or **Codex CLI:** the helper shows the command with your actual
  paths, and runs it only if you say yes.
- **Just show me the commands:** changes nothing.

The assistant starts the server itself. HelixBridge's MCP tools can only reach `presets\` and have no MIDI access by default. The
assistant may have other file tools of its own, governed by its own permissions.

### Connect by hand

Adjust `C:\HelixBridge` to your folder, and put both paths in double quotes if the
folder name contains a space.

**Claude Code**

```bat
claude mcp add --transport stdio --scope user helixbridge -- C:\HelixBridge\.venv\Scripts\python.exe C:\HelixBridge\helix.py serve
```

Check it with `claude mcp list`, or `/mcp` inside Claude Code.

**Codex CLI** users can register from the installation directory in PowerShell.

```powershell
codex mcp add helixbridge -- "$PWD\.venv\Scripts\python.exe" "$PWD\helix.py" serve
```

Alternatively, add this to `%USERPROFILE%\.codex\config.toml`, then restart Codex:

```toml
[mcp_servers.helixbridge]
command = 'C:\HelixBridge\.venv\Scripts\python.exe'
args = ['C:\HelixBridge\helix.py', 'serve']
```

Something to try:

> Use helixbridge to inspect SYNTHETIC-demo.hlx. Preview raising the block0 Drive
> in snapshot 2 to 0.62. Show me the changes and wait for my OK before saving a copy.

Preset contents you ask about are sent to your AI provider.

## Update or remove

- **Update:** extract the new version to a new folder, copy your `presets\` files
  across, run its `setup.cmd`, then its `connect.cmd`. For Claude Code, remove the old
  entry first with the command below.
- **Remove:** save your `presets\` files, run `claude mcp remove helixbridge -s user`
  or `codex mcp remove helixbridge`, or delete the `helixbridge` entry from the Claude
  Desktop config file. Then delete the folder.

## Optional: switch snapshots over USB MIDI

The CLI only sends a message when you add `--send`. Save any unsaved edits first.

```bat
.\helix.cmd midi list
.\helix.cmd midi snapshot 3 --device "EXACT NAME FROM THE LIST"
.\helix.cmd midi snapshot 3 --device "EXACT NAME FROM THE LIST" --send
```

The name must match exactly, be unique and contain "Helix". On Windows
the dry run also checks that the output is listed, without opening it or sending
anything. `Device check: OK` does not prove the Helix will respond. Enable MIDI over USB
in the Helix global settings and match its MIDI channel (`--channel`, default 1).
The command sends CC 69 with value 0-7. "Sent" means Windows accepted the message;
the Helix does not confirm it. Mute your monitors for the first try.

### Allow your assistant to switch snapshots

First confirm the CLI works with your Floor. To opt in, append
`--live-device "EXACT NAME FROM THE LIST" --channel 1` after `serve` when
registering the server in Claude Code. For Codex, extend the args line like this.

```toml
args = ['C:\HelixBridge\helix.py', 'serve', '--live-device', 'EXACT NAME FROM THE LIST', '--channel', '1']
```

Restart your assistant. Ask it to preview snapshot 3 with `switch_snapshot`.
The preview should return `B0 45 02` on channel 1, `sent: false` and a `device_status`. With live
mode enabled the assistant can set `send=true` to switch immediately. Keep tool
approvals on, save edits first and monitor at low volume. Remove the extra
arguments and restart to disable live access.

## Limitations

- Single-preset `.hlx` files only: no setlists, bundles or other device formats.
  Files with another device id produce a warning.
- The `.hlx` format has no public specification that this project relies on. Unknown
  data is shown raw and preserved, and a valid edit is not proof the Helix will accept it.
- No bypass, model, routing, tempo, name or controller-assignment edits, and no new
  snapshot overrides.
- Parameter names are raw keys; there is no display-unit conversion.
- Live MIDI only selects snapshots. It can't read or change parameters.

## Developer tests

```bat
.venv\Scripts\python.exe -m unittest discover -s tests -t . -v
```

MIDI tests use mocks and never send anything. Range tests use synthetic presets and both mock and bundled limits,
and setup-helper tests use temporary folders.

## Licence

[MIT](LICENSE)
