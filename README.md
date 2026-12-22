# HelixBridge v0.1

HelixBridge lets you, or an AI assistant such as Claude Code or Codex,
look inside Line 6 **Helix Floor** `.hlx` preset exports and save adjusted
**copies**. It works on files on your PC; you move presets with HX Edit as usual.

It never overwrites a file, changes the preset name or other metadata, or adds
blocks. This is an unofficial project, not affiliated with Line 6. It has **not
been tested on Helix hardware**, so back up your Helix in HX Edit before importing.

## Set up (Windows)

1. Install Python 3.11 or newer from [python.org](https://www.python.org/downloads/).
2. Put this folder somewhere permanent, such as `C:\HelixBridge`.
3. Double-click `setup.cmd`. It creates a private `.venv`, installs the MCP SDK
   (internet needed), then runs diagnostics and self-tests.

Open a terminal in the folder for the commands below. In PowerShell, type
`.\helix.cmd` instead of `helix.cmd`. Run `helix.cmd doctor` if anything misbehaves.

## Five-minute smoke test

The included `SYNTHETIC-demo.hlx` is made-up test data. **Do not import it.**

```bat
helix.cmd doctor
helix.cmd inspect SYNTHETIC-demo.hlx
helix.cmd edit SYNTHETIC-demo.hlx --set "dsp0.block0.Drive@2=0.62" --dry-run
helix.cmd edit SYNTHETIC-demo.hlx --set "dsp0.block0.Drive@2=0.62" --out demo-copy.hlx
helix.cmd compare SYNTHETIC-demo.hlx demo-copy.hlx
```

The comparison should show one difference, `0.5 -> 0.62`. Repeating the `--out`
command should refuse to overwrite the copy.

Then try a real preset:

1. Back up your Helix in HX Edit, then export one preset into `presets\`.
2. Inspect it, and compare a few values with what HX Edit shows.
3. Save a copy with one small change, and run `compare`.
4. Turn your monitors down, import the copy into an **empty** slot, and check
   it by eye and ear. It keeps the original preset name, so rename it in HX Edit.

## Editing

Each `--set` is one change; repeat it for several. If any is invalid, nothing is
written.

| Form | Meaning |
| --- | --- |
| `dsp0.block2.TempoSync1=false` | Set an on/off parameter |
| `dsp0.block0.Drive@2=0.62` | Change snapshot 2's stored value |
| `dsp0.block0.Drive@all=0.62` | Change the base and every existing snapshot value |
| `dsp0.block0.Tone=0.6[0..1]` | Supply a min and max you have checked |

- **Values are raw file values.** A knob shown as 6.2 may be stored as `0.62`.
- **Ranges are never invented.** If the file stores a controller min/max, that is
  enforced and can't be widened here. Otherwise you must supply `[min..max]`. To
  find one safely, set the control to each end in HX Edit, export both, and compare.
- **Snapshots:** a parameter with snapshot values needs `@1`-`@8` or `@all`. Editing
  the active snapshot also updates the matching base value.
- **Whole numbers** may be list choices such as a mic type, so decimals are
  refused unless you add `--allow-decimal`.

Add `--json` to `inspect`, `edit` or `compare` for full machine-readable output.
To use another folder: `helix.cmd --root "D:\My Presets" list`.

## Connect an AI assistant (MCP)

Adjust `C:\HelixBridge` to your folder. The assistant starts the server itself.
HelixBridge's MCP tools can only reach `presets\` and have no MIDI access by default. The
assistant may have other file tools of its own, governed by its own permissions.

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

## Optional: switch snapshots over USB MIDI

The CLI only sends a message when you add `--send`. Save any unsaved edits first.

```bat
helix.cmd midi list
helix.cmd midi snapshot 3 --device "EXACT NAME FROM THE LIST"
helix.cmd midi snapshot 3 --device "EXACT NAME FROM THE LIST" --send
```

The name must match exactly, be unique and contain "Helix". Enable MIDI over USB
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
The preview should return `B0 45 02` on channel 1 and `sent: false`. With live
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

MIDI tests use mocks and never send anything.

## Licence

[MIT](LICENSE)
