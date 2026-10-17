# QindaMouse design

QindaMouse is a fork of Venus Pro Config that configures many gaming and MMO
mice from one QindaTK window. Every mouse is described by data (a device
spec and an SVG illustration); every controller chip family has one driver.
The window builds itself from the spec, so adding a mouse whose chip is
already supported needs no UI code.

**One library, nothing external.** `qindamouse` implements every protocol
itself, major brands included (Logitech, Razer, Corsair, SteelSeries, ...).
It does not use or require libratbag, OpenRazer, ckb-next, Solaar, hidapi,
pyusb, or any daemon or command-line tool: it talks to the kernel's hidraw
nodes directly (`hidraw.py`: sysfs enumeration and hidraw ioctls). Protocols
come from vendors' published documentation and from reverse engineering the
vendors' own Windows software (REA/Ghidra). Code from other Linux projects is
never copied.

```
qindamouse/
  model.py        device spec (what a mouse has) and config (what it is set to)
  actions.py      the action vocabulary a button can be bound to
  driver.py       Driver interface, WriteStep, support levels, the write gate
  transport.py    transports: hidraw (real), recording (tests)
  registry.py     loads devices/*.json, matches connected hidraw nodes
  art.py          loads and validates the SVG illustrations
  session.py      MouseSession: discover, connect, read, stage, plan, commit, backup
  hidraw.py       sysfs enumeration, report descriptors, hidraw ioctls
  drivers/        one module per chip family (areson, holtek, logitech-hidpp, ...)
  devices/        <device-id>.json, one per mouse model
  art/            <art-id>.svg, one per body shape
  ui/             QindaTK QML scene and its QObject backend
docs/protocols/   one decoded protocol per chip family
```

The core (`model`, `actions`, `driver`, `registry`, `art`, `session`) is
Qt-free and covered by offline tests. Only `ui/` imports PyQt6.

## Device specs

`qindamouse/devices/<id>.json` describes one model. Fields:

| Field | Meaning |
|---|---|
| `id` | stable kebab-case id, also the file name |
| `name`, `vendor` | shown in the UI |
| `family` | driver id (`areson`, `holtek`, `logitech-hidpp`, ...) |
| `support` | `verified`, `read-verified`, `decoded` (see below) |
| `usb` | list of `{vid, pid, interface?, usage_page?, usage?, receiver?, product?, release?, label?}`; hex strings. `receiver: true` marks a wireless receiver PID several models share: the family's `Driver.probe` confirms which model is paired. `product` is a case-insensitive substring of the USB product string; an entry with one outranks entries matching the same mouse by ids only (rebrands sharing a controller's ids). `release: [min, max]` limits an entry to a bcdDevice range (models sharing a PID that differ by revision). Bootloader ids (`registry.BOOTLOADERS`) are never allowed |
| `art` | SVG file id in `qindamouse/art/` |
| `buttons` | list of `{id, label, view, group?, default, driver?}` |
| `dpi` | `{min, max, step, stages, per_axis, stage_colors}` or absent |
| `polling` | list of Hz values, or absent |
| `profiles` | number of onboard profiles (1 when there is no switching) |
| `lighting` | `{zones: [{id, label, modes, color, brightness, speed}]}` or absent |
| `macros` | `{slots, max_events, delays, name_length}` or absent |
| `actions` | action kinds the firmware can encode (see `actions.py`) |
| `params` | per-parameter limits, `{"<kind>.<param>": {choices \| min/max \| mask}}`, e.g. `"key.mods": {"mask": 15}` when only left-hand modifiers fit |
| `driver` | free-form, driver-private data (record addresses, index tables) |
| `sources` | where each fact came from: `capture`, `binary <file> 0xaddr`, `hardware` |

A button's `default` is an action (below). `driver` on a button carries the
driver's own index or address for it. The spec never contains code.

## Support levels and the write gate

Most new mice are decoded from vendor software without the hardware on the
desk. A wrong write can leave a mouse with dead buttons until the vendor tool
resets it, so writes are gated:

| Level | Reads | Writes |
|---|---|---|
| `verified` | yes | yes. An owner tested reads and writes on hardware. |
| `read-verified` | yes | only after the user enables experimental writes for that device |
| `decoded` | yes | only after the user enables experimental writes for that device |

`driver.WriteGate` enforces this in the core, not the UI. Before the first
write of a session to a non-`verified` device, `MouseSession` stores the
driver's raw backup (`Driver.backup()`) under
`$XDG_DATA_HOME/qindamouse/backups/`, and `restore_backup()` writes it back.
A spec is promoted only with a hardware report (issue or PR) cited in
`sources`.

## Actions

An action is `{"kind": ..., ...params}`; `actions.ACTION_KINDS` lists every
kind with its parameters, label and category. Drivers declare which kinds
(and which parameter values) their firmware can encode; the UI offers only
those. Key usages are USB HID Keyboard page codes, consumer usages are HID
Consumer page codes, modifiers are the HID bitmask (1 Ctrl, 2 Shift, 4 Alt,
8 GUI; right-hand modifiers are 0x10..0x80).

## Drivers

```python
class Driver:
    family: str
    def open(self, node: HidNode) -> None
    def close(self) -> None
    def read(self) -> MouseConfig                 # full current state
    def plan(self, old: MouseConfig, new: MouseConfig) -> list[WriteStep]   # pure
    def execute(self, steps: list[WriteStep], progress) -> None
    def backup(self) -> dict | None               # raw image for restore
    def restore(self, image: dict) -> None
```

`plan` is pure: it turns a config diff into transport operations without any
I/O. Offline tests compare plans against bytes taken from vendor software or
captures, and the UI can show a plan before it is sent. `execute` only sends
what `plan` produced, through the transport, behind the gate.

Wireless receivers can carry different mice behind one receiver PID; such a
family's driver can probe a matched node to say which spec is really
present. Transport operations a driver may plan: `feature`, `output`,
`get-feature`, `delay`, and `call` (in-process only, such as the demo).

## SVG illustrations

Original line art, one file per body shape, shared by models with the same
shell. Never traced from vendor photos or artwork. Rules:

- `viewBox` set; one `<g id="view-<name>">` per view (`top`, `left`, `right`).
- Every bindable button is one element with `id="btn-<button id>"`, a
  `<path>`, `<rect>`, `<circle>` or `<ellipse>`, inside its view group.
- Lighting zones are elements with `id="zone-<zone id>"`.
- Static shell parts use any ids not starting with `btn-`/`zone-`.
- No `transform` attributes, no `<use>`, no CSS, no text, no raster images:
  the loader converts each element to path data for QtQuick Shapes and the UI
  colours them from the theme (`art.py` validates this).

`tests/test_specs.py` checks every spec against its art: each button id has
an element in the view it names, and each lighting zone has an element.

## UI

The window builds from the connected (or demo) device's spec:

- device switcher (connected and demo devices), profile switcher, apply bar
  showing staged changes and the write plan;
- the mouse illustration with clickable buttons: hover highlights, selection,
  a pulse when a binding changes, and live lighting colours on its zones;
- inspector for the selected button with the action picker limited to the
  driver's kinds, key capture and modifiers;
- pages for Performance (DPI stages, polling), Lighting, Macros, Profiles,
  and Device (support level, experimental-write switch, backups, raw log).

`--demo <device-id>` runs any spec against an in-memory demo driver, which is
how screenshots and UI tests run without hardware.
