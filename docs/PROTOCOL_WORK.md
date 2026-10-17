# Adding a chip family: the protocol workflow

How a mouse family is decoded from its vendor's Windows software and added to
QindaMouse. Read `docs/DESIGN.md` (the contract) and `docs/ART.md` (the
illustrations) first. `qindamouse/drivers/areson.py` and `holtek.py` with
`tests/test_driver_areson.py` / `test_driver_holtek.py` are the reference
implementations; copy their shape.

## Rules

- **Windows parity.** If the vendor's Windows software can do something with
  a model, QindaMouse must do it too (`docs/DESIGN.md`). Audit every model
  against its Windows software and implement everything it offers, not the
  easy subset: every button and binding type, macros and their play modes,
  DPI (stages, X/Y, colours), polling, every lighting zone, effect, colour
  count, speed and direction, onboard profiles, sensor and power settings,
  battery, pairing, calibration, restoring defaults. Record the audit in the
  spec's `windows` list; whatever is left must show up in `parity.gaps()`
  with the reason in your protocol document.

- **One library.** Drivers use the standard library and `self.transport` only.
  No hidapi, pyusb, D-Bus, daemons or external programs, at runtime or in tests.
- **Sources.** Protocols come from the vendor's own software (reverse engineered
  with REA/Ghidra, objdump, or by reading Electron JavaScript / .NET metadata
  and the tool's config files) and from vendor-published documentation. Never
  copy or closely follow code from other projects (libratbag, OpenRazer,
  ckb-next, Solaar, rivalcfg, OpenRGB, the Linux kernel, ...). Record where
  every fact comes from: spec `sources`, and `binary <file> 0xADDR` /
  `config <file>` / `vendor doc <name>` notes in the protocol document.
- **Hardware is optional.** Owning or testing a physical mouse is never a
  prerequisite for verifying or enabling its protocol. The vendor's utilities
  and drivers are the reference; use Ghidra/disassembly, tables, captures and
  offline emulation to establish exact behavior. Open real devices only for
  user-requested application use or testing. Never run vendor binaries (not
  under Wine either); isolated builder emulation is not running the utility.
- **Write correctness.** New specs are `"support": "decoded"`; that label records
  evidence provenance and does not impose hardware confirmation or opt-in.
  Reads only send the requests needed to read state
  (plus any non-destructive session start the vendor tool itself performs).
  Firmware records the driver cannot decode read as `{"kind": "default"}`, keep
  their raw bytes in the driver, and are written back unchanged; `plan` only
  writes what changed. Refuse anything not understood with `NotSupported`.
  Use spec `params` limits so the UI never offers values the firmware cannot
  store. User-facing actions the vendor software offers (pairing, surface
  calibration, a firmware reset when its "restore defaults" uses one) are
  `operations()`: gated, backed up first, with `confirm` text saying what
  happens. Prefer restoring defaults through the spec's `factory` values
  (written like any edit) over a reset command. Never send firmware-update,
  bootloader, DFU or factory/production calibration commands; note them as
  "do not send" without decoding them further, and list `firmware-update` in
  `windows` if the vendor software offers it (QindaMouse does not implement
  firmware updates).
- **No new software.** Don't install anything. If a tool is missing, say so in
  your report (installs go through Portage).

## Inputs on qinda

- Vendor utilities: `~/work_SPaC3/QindaMouse-vendor/<entry>/` (`unpacked/`,
  `_analysis.txt`), catalogue in `CATALOGUE.md` / `catalogue.json` there. The
  folder may be a symlink to `/mnt/storage/qindamouse-vendor`. Treat it as
  read-only: don't write into it.
- REA (`rea`, `dev-util/rea-agents`) and Ghidra (`/opt/ghidra`) are installed.
  Keep one warm REA session per agent with the helper in
  `~/work_SPaC3/QindaMouse-re/rea/` (see its README): name your daemon after
  your family, and stop it and delete `/mnt/storage/qindamouse-re/<name>/` when done.
- Cheaper routes first: config/INI/JSON/XML files often hold model tables,
  button lists and report layouts; `strings`, `objdump -d -M intel` + grep for
  report IDs and constants; Electron apps keep readable JavaScript in
  `resources/app.asar` (a JSON header + concatenated files; a 20-line Python
  reader is enough); .NET assemblies carry type/method names REA can list and
  decompile.
- Disk and memory: qinda's `/tmp` is a small, often full tmpfs; never write
  there. Scratch space goes under `/mnt/storage/qindamouse-re/<name>/` (dot-free:
  Ghidra rejects project paths with a dot-prefixed folder). At most one Ghidra import at a time per agent; delete Ghidra projects
  you no longer need.

## Deliverables (one branch per family)

Work in your own worktree from `origin/main`:

    git -C ~/work_space/QindaMouse fetch origin
    git -C ~/work_space/QindaMouse worktree add \
        ~/work_space/QindaMouse-<family> -b proto-<family> origin/main

1. `qindamouse/drivers/<family>.py` registered in `drivers/__init__.py`:
   `read`, pure `plan`, `execute` (only if the protocol must check replies; it
   must call `self.gate.check(self.spec)` first), `backup`/`restore` where a raw
   image can be read, `status` for battery/active profile if cheap,
   `operations`/`operation_steps` for pairing, calibration and the like, and
   `features` naming the parity features the driver itself provides
   (`battery`, `pairing`, `calibration`, ...).
2. `qindamouse/devices/<vendor>-<model>.json` per model: exact USB ids with the
   configuration interface (`interface` and/or `usage_page`), buttons with ids
   from the chosen art shell (`docs/ART.md`) and each button's record
   index/address in its `driver` data, real factory defaults, DPI/polling/
   lighting/macro capacities, `actions` and `params` limits, `settings`,
   `factory` values from the vendor's default profile, the `windows` list,
   `sources`.
   If no art shell fits a model, use the closest one, and describe the real
   layout (button count and positions) in your report so a shell can be drawn.
3. `docs/protocols/<family>.md`: framing, every command used (with example
   bytes), record formats, address maps, checksums, quirks, sources.
4. `tests/test_driver_<family>.py`: an emulated device behind
   `RecordingTransport` (see the Areson tests). Cover read, one plan per kind
   of edit compared against bytes taken from the vendor software (tables,
   captures, or disassembly), unknown-record preservation, and the gate.
   Keep it focused; no exhaustive suites.
5. Run `python3 tools/gen_udev_rules.py` and commit the regenerated
   `packaging/linux/70-qindamouse.rules`.
6. Run `QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software python3 -m unittest -q
   tests.test_core tests.test_hidraw tests.test_udev tests.test_art
   tests.test_ui tests.test_driver_<family>`; everything must pass.
7. Commit with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` as
   the last line, `git push origin proto-<family>`. Do not merge into main.

Do this work in the user's selected model. No subagents, model switching or
external model reviews without a fresh, direct user request. Neither a native
trace of every function nor a second-model review is a universal prerequisite.
Block a specific unsupported or incorrect operation until its protocol is
established; do not disable a whole mouse because hardware is unavailable.

## Report

Models added (id, USB ids, art shell, what works), the Windows parity of each
model (every feature the vendor software offers: done, or why not yet),
features decoded vs not, the evidence behind each protocol fact (one line
each), anything uncertain, art requests, test results, and tools you lacked.
