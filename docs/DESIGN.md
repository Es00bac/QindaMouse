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

**Windows parity.** If a mouse can do something with its vendor's Windows
software, it must be able to do it with QindaMouse: every button and binding
type, macros, DPI, polling, every lighting zone and effect, onboard
profiles, sensor and power settings, battery, pairing, calibration and
restoring factory settings. Features the Windows software performs itself
(software macros, per-application profiles) are QindaMouse's job too. Each
spec's `windows` list records what the vendor's software offers for that
model; `parity.gaps()` and the *Windows parity* column of `docs/DEVICES.md`
show what is still missing. A mouse counts as supported only when nothing
is. Firmware updates are the exception: they are listed where the vendor
offers them, but QindaMouse does not implement them (`docs/VERIFICATION.md`).

```
qindamouse/
  model.py        device spec (what a mouse has) and config (what it is set to)
  actions.py      the action vocabulary a button can be bound to
  driver.py       Driver interface, WriteStep, support levels, the write gate
  transport.py    transports: hidraw (real), recording (tests)
  registry.py     loads devices/*.json, matches connected hidraw nodes
  parity.py       a model's Windows features versus what QindaMouse covers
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

A USB entry can also specify `feature_report: [report_id, body_bytes]` when
the vendor selects its configuration collection by feature-report capability.
The runtime descriptor must match before the node is offered; the length
excludes the report-ID prefix used by Linux feature-report ioctls.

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
| `lighting` | `{zones: [{id, label, modes, color, brightness, speed, colors?, directions?}]}` or absent. `colors`: how many colours one effect takes (default 1); `directions`: the wave/flow directions the firmware stores (`model.LIGHTING_DIRECTIONS`) |
| `macros` | `{slots, max_events, delays, name_length}` or absent |
| `actions` | action kinds the firmware can encode (see `actions.py`) |
| `params` | per-parameter limits, `{"<kind>.<param>": {choices \| min/max \| mask}}`, e.g. `"key.mods": {"mask": 15}` when only left-hand modifiers fit |
| `layers` | second sets of bindings, `[{id, label}]` (Logitech G-shift, Razer Hypershift): active while a button bound to `layer-shift` is held. A layer binding is stored in `ProfileConfig.buttons` under `"<button id>@<layer id>"`; a button's `layer_defaults: {<layer id>: action}` gives its factory binding there (default `{"kind": "default"}`). `spec.binding(key)`, `binding_default(key)` and `binding_label(key)` resolve such keys |
| `settings` | stored settings besides the above, see below |
| `factory` | factory values: `{dpi?, polling?, lighting?, active_profile?, profiles?: [{dpi?, polling?, lighting?}]}` in config form; button defaults come from `buttons`, setting defaults from `settings`. With it, the Device page offers *Restore factory settings* |
| `windows` | every feature the vendor's Windows software offers for this model: `model.WINDOWS_FEATURES` names (`buttons`, `macros`, `dpi`, `dpi-xy`, `dpi-colors`, `polling`, `lighting`, `profiles`, `battery`, `pairing`, `calibration`, `reset`, `firmware-update`, `software-macros`, `app-profiles`, `layers`) and items `action:<kind>`, `setting:<id>`, `lighting:<mode>`, `zone:<id>`. An item may name something QindaMouse lacks; that is how a gap is recorded |
| `driver` | free-form, driver-private data (record addresses, index tables) |
| `sources` | where each fact came from: `capture`, `binary <file> 0xaddr`, `hardware` |

A button's `default` is an action (below). `driver` on a button carries the
driver's own index or address for it. The spec never contains code.

## Support levels and the write gate

Vendor utilities and drivers define the protocol. Hardware tests are optional
for every mouse; support labels record evidence rather than permission:

| Level | Reads | Writes |
|---|---|---|
| `verified` | yes | implemented vendor-verified operations |
| `read-verified` | yes | implemented vendor-derived operations |
| `decoded` | yes | implemented vendor-derived operations |

`driver.WriteGate` refuses concrete unresolved protocol defects, never a lack
of physical tests or a native trace of every function. Before the first
write of a session to a non-`verified` device, `MouseSession` stores the
driver's raw backup (`Driver.backup()`) under
`$XDG_DATA_HOME/qindamouse/backups/`, and `restore_backup()` writes it back.
Verification cites exact vendor behavior and independent offline comparisons
in `sources`; physical reports are optional additional evidence. Restore is
offered only where the driver implements the vendor's restore transaction.

## Actions

An action is `{"kind": ..., ...params}`; `actions.ACTION_KINDS` lists every
kind with its parameters, label and category. Drivers declare which kinds
(and which parameter values) their firmware can encode; the UI offers only
those. Key usages are USB HID Keyboard page codes, consumer usages are HID
Consumer page codes, modifiers are the HID bitmask (1 Ctrl, 2 Shift, 4 Alt,
8 GUI; right-hand modifiers are 0x10..0x80).

## Settings

A setting is anything the firmware stores outside buttons, DPI, polling and
lighting: lift-off distance, angle snapping, ripple control, motion sync,
debounce, sleep timers, wheel modes, wireless power modes. Each one is
`{id, label, type, default, scope?, group?, choices?, min?, max?, step?,
unit?, hint?, driver?}`:

- `type` `bool`, `choice` (`choices: [[value, label], ...]`) or `range`
  (whole numbers `min`..`max` in `step`, shown with `unit`);
- `scope` `device` (one value, `MouseConfig.settings`) or `profile` (one per
  onboard profile, `ProfileConfig.settings`);
- `group` heads its section on the Performance page (`Sensor`, `Buttons`,
  `Wheel`, `Power`, `Wireless`, ...).

Use these ids where they fit, so the same thing reads the same on every
mouse: `lod`, `angle-snapping`, `ripple-control`, `motion-sync`, `debounce`,
`sleep`, `deep-sleep`, `performance-mode`, `wheel-invert`, `smart-shift`,
`hires-wheel`. A setting change is a `Change("setting", profile or -1, id)`;
drivers plan it like any other change.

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
    def factory_config(self) -> MouseConfig       # what "restore defaults" sets
    def operations(self) -> list[Operation]       # pairing, calibration, ...
    def operation_steps(self, op_id) -> list[WriteStep]   # pure, like plan
    def run_operation(self, op_id, progress) -> str
    features: frozenset                           # parity features: battery, pairing, ...
    def software_steps(self, enable) -> list[WriteStep]   # hand buttons to the host
    def parse_input(self, report) -> dict | None  # raw report -> buttons pressed
```

The last two serve the input service, which does on Linux what vendor
software does on the host in Windows (software macros, per-application
profiles). Most mice need neither: the service reads their normal input
events. They exist for mice whose vendor software switches them into a host
mode with raw button reports.

Operations are one-off actions the vendor software offers besides settings.
`MouseSession.run_operation` refuses while edits are staged, checks the gate,
backs up a non-verified mouse first, runs it, and reads the mouse again. An
operation without replies returns its steps from `operation_steps`; one that
waits for the mouse overrides `run_operation` and calls
`self.gate.check(self.spec)` before its first byte.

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
- pages for Performance (DPI stages, polling, settings), Lighting (effect,
  colours, brightness, speed, direction), Macros, Profiles, and Device
  (support level, Windows parity, experimental-write switch, backups, factory
  settings and operations, raw log).

`--demo <device-id>` runs any spec against an in-memory demo driver, which is
how screenshots and UI tests run without hardware.

The Buttons inspector has **On the mouse** and **Run by QindaMouse** targets.
The latter edits the selected physical button's host binding, either for all
applications or one application profile. Key capture, modifiers, media keys,
mouse actions, text, programs and host macros are available there. Removing
an application override returns to the all-applications binding. Host bindings
currently use the Normal layer; shifted layers show their onboard bindings
and do not allow host edits. Text uses the US keyboard layout. Program
arguments accept quoting and are passed directly to the program.

The Macros page switches between onboard slots and the host macro library.
Mice without onboard macros open the host library directly. Host macros can
be named and edited through key, mouse, media, pause and nested-macro events;
events can be replaced, reordered, deleted and given individual delays.
Cycles between macros are refused. Playback modes (once, counted, held or
toggled) belong to the button binding. The library is available independently
of the mouse's onboard capacity, and referenced macros cannot be deleted.

The Device page manages application ID/window-class patterns, labels and an
optional onboard profile to select while an application is focused. It also
shows input-service status, focus tracking and permission problems. These
controls stage configuration; they do not start the service or change system
permissions. Apply saves host files and writes the mouse only when an onboard
binding must change. Host-only edits remain usable when protocol proof blocks
device writes. `tests.test_ui_software` drives these workflows offscreen with
demo transports, including that separation.
