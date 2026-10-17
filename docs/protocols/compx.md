# CompX host configuration protocol

Driver: `qindamouse/drivers/compx.py`; 18 represented ATK/VXE, Delux and
Pulsar specs. All remain `decoded`. Every offered hardware write now
reproduces a record form the vendor's own code builds — ATK HUB's `Wt`
controller methods and record classes, and the Delux/Pulsar HIDUsb exports —
so `driver.write_verification.pending` holds only what no vendor source
establishes: the receiver-light effect bytes of command 18 on ATK/VXE.
The pending metadata names only `zone:receiver`; it must not gate mouse DPI
lighting or unrelated settings. `_rx_writes` also refuses receiver effect
edits directly. Physical tests, native replay and external reviews are not
prerequisites. Firmware updates are outside this work and remain unsupported.

Source-backed readback, live status and backup are enabled on all 18 specs.
ATK `Wt`/`Ot`/`ze`/`_e`/`Le` and the Qt parser/packetizer provide the required
host behavior without complete native replay. Four Qt profiles are represented
alongside the ATK four: Delux's valid one-byte selector reply exposes four
choices (`0x1400b47b0`, case 0e; UI selection `0x1400645f0`), with Pulsar's
corresponding controller at `0x14007a200`.

Raw backups remain inspectable snapshots. Raw restore is separately refused:
no vendor transaction establishes arbitrary changed ten-byte chunks through
`0x1aff`, crossing reserved bytes and field boundaries. Backup availability
is not a promise of an implemented complete rollback. Static vectors and
synthetic responders remain labelled as such.

## Sources and scope

Host-only evidence is on qinda under
`/mnt/storage/qindamouse-re/evidence/compx/`. Vendor code stays outside git.
The first independent Astra findings are preserved in
`docs/verification/compx-astra-first.json`.

| Source | Identity and scope |
|---|---|
| ATK HUB 3.2.28 | `static/filter-B6RHekbD.js`; exact SHA256 below; allowlisted configuration classes, two reset methods, and the `Wt` controller write paths with the `we`/`me`/`ae` enums they use |
| Delux Gaming Driver 1.0.1.2, `HIDUsb.dll` | SHA256 `abbc0a8175fe91471ae6e082abacd69137ac725f22079104478e6ff0b7a9e6e1`; named configuration exports and `ProtocolDataUpdate` worker 0x1800079c0 |
| Delux `DELUX Gaming Driver.exe` | SHA256 `fa2d44b7bc61e421970205ab3b4e80b3dd98602815751a9e9d25896154ff0a52`; configuration controls and local-byte macro-name parser |
| Pulsar Hub 1.32r2, `HIDUsb.dll` | SHA256 `4629f26b3d69aef37bdfffe44a0feef51421562e4897495e75dcfa00b014fe9b`; configuration records and packetizer |
| Pulsar `Pulsar.exe` | SHA256 `2c720dbef8ed531800e937e00f39f8abfda6a919db36f8e562158ef0b7046aba`; model-name branches beginning 0x14000e115 |
| Delux/Pulsar `usersetting/Config.ini` | base64-decoded model/MID, PID, sensor, stage count and DPIRange records exported separately |

The exact ATK source SHA256 is
`e62a7f70c49ed277fa7b4f850edd4c86cb88c824b48f6e79da997ff4c75fa3e6`.
The exported allowlisted configuration classes and reset methods went
through the source-VM review; the `Wt` controller methods and enums were
read statically from the same file for write forms and input decoding. The full module
initializer and all firmware/update paths are excluded. Tecknet, Venus
transport comparisons, installer equivalence and other-product claims are
outside this evidence review.

The vendors share substantial framing and EEPROM structure, but differ in
macro names, final packet lengths, reset sequences and some receiver
commands. Addresses below are Delux unless explicitly labelled otherwise.

## Framing

A configuration request is an output report, 17 bytes including ID 08:

```
08 cmd 00 addr_hi addr_lo len d0 d1 d2 d3 d4 d5 d6 d7 d8 d9 check
check = (0x55 - sum(bytes 0..15)) & 0xff
```

Delux checksum worker 0x18000f060, identify builder 0x18000f160 and writer 0x180012190,
plus ATK `Ke`, establish this framing. Input replies use ID 08. Delux matches
pending commands and compares all 17 bytes for write acknowledgements
(0x180011c8d–0x180011cc5). The driver also validates read address/length.

Delux uses an eight-clock-tick pause, normal timeout 1000 ms and reset timeout
5000 ms. Its writer counts **five sends without an intervening checksum-valid input packet** (initial plus
at most four resends); any such input resets that counter. QindaMouse bounds retries to three total attempts. ATK `Ot` sets a 3000-ms
normal deadline; Qt uses 1000 ms and reset uses 5000 ms. The 500-ms selector
settle and one-second/30-second pairing poll loop are conservative application
policies, not claims of exact vendor timing or requirements for native replay.

Static configuration constructors establish identify 01 (length 8 with four
challenge bytes), battery 04, pair 05/status 06, EEPROM write/read 07/08,
reset 09, get/set profile 0e/0f, version 12, simple receiver light 14/15 and
long-range 16/17. ATK receiver RGB uses 18/19. Delux receiver RGB 18 has six
colour/effect fields and an enable condition, without ATK's sleep field;
Delux slave-version is b3. These vendor differences must not be inferred from
one common class. Update/bootloader commands are deliberately omitted.

## Static record layout

Delux `MouseConfigParser` 0x180007060 and `ProtocolDataParser` 0x1800074a0
establish the following common locations. A scalar field is `[value, check]`;
a three-byte record appends `check`, so each complete record sums to 0x55.

| Address | Contents |
|---|---|
| 0x0000 | polling code field |
| 0x0002 / 0x0004 | stage count / current stage fields |
| 0x000a | lift-off field |
| 0x000c + 4i | eight DPI register records `[x,y,flags,check]` |
| 0x002c + 4i | eight stage colours `[r,g,b,check]` |
| 0x004c | DPI light mode/brightness/speed/enable, four scalar fields |
| 0x0060 + 4i | sixteen button records `[class,v1,v2,check]` |
| 0x00a0 / 0x00a7 | decoration light seven-byte record / enable field |
| 0x00a9..0x00b9 | debounce, motion sync, light timeout, angle snapping, ripple control, movement light suppression, sensor sleep enable/time, performance mode |
| 0x0100 + 0x20i | shortcut blocks |
| 0x0300 + 0x180i | sixteen macro slots |

`ProtocolDataUpdate` supports two-byte scalar and four-byte DPI/colour/button
writes in the Qt tools; that is the form their driver paths send. ATK HUB
instead writes complete records, and its controller `Wt` fixes each form:

- `setMouseFunction` → class `at`: one ten-byte write at 0xa9 (debounce,
  motion sync, light timeout, angle snapping, ripple control).
- `setMousePerformance` → class `st`: one six-byte write at 0xb5 (sensor
  sleep enable, sensor sleep time/10, sensor mode). The driver rebuilds
  either record from the staged values, keeping unknown neighbours as last
  read; ATK HUB's own `setMouseSleepTime` couples a light-time change to a
  forced sensor-sleep write, which QindaMouse does not imitate — both
  records are independently editable.
- `setMouseDpiValues`/`setMouseDpiColors` → classes `Je`/`et`: eight-byte
  pair writes at dpi1/dpi3/dpi5/dpi7 (0x0c/0x14/0x1c/0x24) and the matching
  colour addresses, absent stages written as zeros. `rt.createOne` writes a
  single button's four-byte record, and `setShortcutAction` pads the
  shortcut block into one or two ten-byte chunks.
- `setMouseReportRate`/`setMouseDpiConfig` → class `je`: one ten-byte write
  at 0x0000 carrying polling, stage count, current stage, bhop and button
  operation mode. The last four bytes are not in QindaMouse's config, so the
  driver preserves them from the last read and refuses such a change
  without one.

The ATK sensor sleep settings follow the `st` record and the Delux
`MouseConfigParser` (enable 0xb5, time 0xb7, defaults off and 60 s). ATK
`ct` builds the combined four-byte rotation/enable record at 0xbd; the
rotation settings are not implemented and remain Windows gaps.

Light timeout at 0xad, sensor timeout at 0xb7 and sensor-enable at 0xb5 are
independent settings; the ATK/VXE `sleep` UI changes only the light timeout.

The DPI-light mode checksum is validated. An invalid mode field uses the
vendor default breathing (2); other fields likewise use their documented
fallbacks. Delux brightness has ten levels and speed five; ATK has three.

## Shortcuts and macros

Shortcut blocks are `[count, count*3 event bytes, check]`. State/type masks,
three-byte events and check placement are statically supported by Delux
0x1800096b0/0x180009790. ATK HUB's `setShortcutAction` pads the block into
ten-byte chunks (one chunk up to nine event bytes, otherwise two, the second
carrying image bytes 9+ at data offset 1) — exactly the ten/twenty-byte
padding the driver sends — while the Qt tools send the actual `3n+2` length:
Delux 0x180007830/0x180007720 and Pulsar 0x180008120/0x180008010 preserve
the actual final remainder. For forward→B, the static Qt report is
`0807000180080281050041050087000068`.

Macros have a 31-byte name field, count at 0x1f, five-byte events
`[state|type,v1,v2,delay_hi,delay_lo]`, then check over count and events.
Delux 0x180009890/0x180009970 copy name bytes without Unicode conversion;
the UI reads them with `QString::fromLocal8Bit` (30 bytes, DELUX.exe
0x14004a790 case 6). QindaMouse maps Qt-tool names through latin-1: every
byte of a vendor name round-trips exactly and stays editable, and only
characters beyond U+00FF are refused. ATK HUB's `setMacro` always writes its
constant 31-byte header `[08, 02×8, ff×22]` — its macro names (M1..M12)
never reach the mouse — so the ATK codec stores no names and treats any
other name field as not vendor form.

Qt tools accept 2–70 encoded events and preserve zero delays. ATK's `setMacro`
builds 1–70 events with a per-sensor minimum delay on non-final events and a
possible zero on the final one; QindaMouse keeps a one-millisecond minimum
everywhere, so zero-delay finals decode opaque rather than lossy. Qt macro
packet tails use actual `5n+0x21` length; ATK pads the tail to whole
ten-byte chunks, as `ot.create` and `_resetMacro` do. Unequal-delay scroll
pairs stay opaque instead of losing the first delay. Unknown names/events
are not decoded into an editable slot and are not rewritten by an unrelated
edit.

The source-class fixture takes already-encoded button triples, but the
vendor's own controller code settles the semantics it cannot: ATK HUB
`Wt` (filter-B6RHekbD.js) builds every record from user-level actions, and
the `we` enums give the tables — `ButtonKeyClass` (Close 0, Mouse 1, Dpi 2,
RollSideToSide 3, FirepowerKey 4, ShortcutKey 5, Macro 6, ReportRate 7,
Chandeliers 8, ConfigFile 9, DpiLock 10, Wheel 11), mouse masks
(1/2/4/8/16), DPI cycle/plus/minus (1/2/3), roll and wheel values (1/2),
macro stop modes (254/253/255, count passed through as the plain repeat
number), profile select 0xa1+n and cycle 0xff, and `Address` (every EEPROM
location above, key0..15 at 96+4i, keyShortcuts at 256+32i, macro0..15 at
768+0x180i, rollingDelay 227). `Wt.getMacro` and `setMacro` take no profile parameter and operate on one
12-slot library separately from `getDeviceData`/`setProfile`; Qt
`ProtocolDataParser` walks the sixteen fixed macro/shortcut addresses.
QindaMouse follows that single-library API: read and upload on the original
selector before any profile traversal. Raw backup retains each selected image;
this is not a claim that physical storage is identical across selectors.

## Identification, DPI and profile selectors

The reviewed Delux/Pulsar Config.ini files establish their represented PIDs,
MID-to-sensor assignments and six-stage limits. Pulsar DPIRange contains
10-DPI values through 10000, then 50/100-DPI ranges. Its UI bounds now start
at 10 with step 10; the codec validates the piecewise encodable values and
rejects unsupported intermediate values.

ATK's pinned source contains the model and receiver tables (`CompxFilters`,
`CompxDongleFilters`, `CompxFiltersCustomMap`). Every CID/MID in the fourteen
represented ATK/VXE specs occurs in those tables. `Wt.getMouseInfo` uses `ze`
(command01, eight-byte payload): CID/MID/link are raw offsets9/10/11 excluding
the report ID, or wire offsets10/11/12. `Wt.getMouseCidMid` uses its separate
`Fe` query, not the challenge reply decoder. Discovery can therefore filter
candidates with the source-backed challenge result. A silent receiver keeps
candidates unresolved rather than inventing an identity. The DPI conversion functions and tables `de`,
`ue`, `le`, `ge` are in the vendor source, and the driver's PAW3395SE and
PAW3315 tables match `le`/`ge` byte for byte (plain targets 50–10000,
doubled entries 10100–17900); `de`'s PAW3950/3950Ultra/CORE26K branches
match the driver's x50/ultra/core codecs with constants 10000/30000/10050.
`_e.version` establishes hexadecimal major/minor formatting for ATK;
Qt uses decimal major and hexadecimal minor. Driver checks reject incomplete
version/battery/RGB records instead of decoding padded zero bytes.

Selector 0f/index framing is supported by the record classes and Delux
SetCurrentConfig 0x180010db0. The earlier offline traversal now requires a
valid original selector before visiting any profile; failure or an out-of-
range reply raises without switching. It records an attempted switch before
sending and restores the original selector in `finally`, including a lost
selection reply. `Wt.getProfile`/`setProfile` use `Le.get/create`; `Ot.transferForResult`
replaces the record raw DataView with the returned packet, and its dispatcher
matches the command. Qt's `UsbServer_ReadConfig/SetCurrentConfig` agree.
Selection is explicitly restored, so it need not be transient. Read, backup
and partial-write failures restore the original selector even after a lost
selection acknowledgement; these failure checks describe driver behavior.

## Verification facts and lab cases

`static` means a host listing/table was inspected. `source VM` means the
allowlisted JavaScript builder ran with captured input/output. Neither means
a device result or native Ghidra execution. Their provenance is separate from
availability; source analysis and offline checks establish configuration paths.

| Fact | Evidence | Actual execution coverage |
|---|---|---|
| output frame/check | ATK Ke; Delux checksum/writer | Ke source VM; static input framing |
| exact write echo and address matching | Delux writer | static; synthetic reply tests only |
| selector, pairing request, long-range/simple receiver builders | Le/Dt/Tt/Ge/Xe | source VM serialization only |
| receiver RGB payload ordering | Ne | source VM ATK form only; Qt differs; effect values unproved |
| button four-byte serialization | Ae/rt | source VM with pre-encoded triples; semantics from Wt |
| ATK controller write forms (setKey, setShortcutAction, setMouseDpiValues/Colors, setMouseFunction/Performance, setMouseReportRate, setMacro) and the we enums | Wt and enums in filter-B6RHekbD.js (sha-pinned above) | static source read; driver bytes compared in tests |
| ATK DPI tables le/ge, conversion de | filter-B6RHekbD.js | static source read; driver tables byte-identical |
| composite settings and DPI light | at/st/ct/tt/Ze/ht | source VM builder only; driver reproduces the complete records |
| reset09 + sixteen ATK slot clears | resetDevice/_resetMacro | exact 65-report source VM capture; controller/device effects unproved |
| Qt record maps, names, count/delay rules and tails | named HIDUsb exports and ProtocolDataUpdate | two isolated native encoder/queue paths and regression tests; other branches static |
| Qt per-field setting writes incl. sensor sleep switch/time | Delux FunctionSet setters 0x1400eeab0/0x1400eeb10 → ProtocolDataUpdate | static |
| ATK model filters, identification/version/profile decoding and single-library macro API | pinned Wt/Ot/ze/_e/Le source and model tables | static source audit; registered read/status/backup and selector-failure tests |
| receiver-light mode byte values (command 18) | no vendor source | pending on every ATK/VXE spec |
| read/backup and setting Apply | vendor readers/packetizer/Wt setters | available; static/offline checks |
| raw restore | former arbitrary changed-chunk replay | unavailable: no field-specific restore transaction |

`tools/compx_trace.js` evaluates only allowlisted verbatim configuration
classes and two reset methods from the pinned source in a JS VM, with no
imports, network or HID API. Inputs, class/method source ranges, hashes and
reports are stored in `tests/fixtures/compx/atk-report-classes.json`; recipe
`lab/cases/compx-js.json`. Symbolic UI enums are stubbed. Module initializers
and updater code never run. These are source-VM captures, distinct from native
Ghidra p-code traces. The original literal vectors have no retained execution
provenance and are labelled static regression data.

## Windows parity and review corrections

All 18 models retain a Windows audit, including firmware-update and
application-profile gaps. The four Qt grouped specs additionally retain
lift-off, debounce, sleep and performance-mode as unimplemented audit items, and grouped Delux buttons use the neutral label
“DPI button” because some model entries place it on top and others
underneath. Legend-like assumptions or unrepresented hardware are not
inferred from a shared USB identifier.

The first Astra review identified six critical codec/read defects and twelve
major evidence/availability issues. Corrected code now separates Qt name and
packet rules, preserves Qt zero delays, refuses one-event Qt macros, preserves
unequal scroll delays as opaque, validates DPI-light mode check and refuses
an unknown original selector. Raw restore and short rotation writes are
unavailable. Independent sleep fields are no longer coupled. No spec is
promoted above `decoded`; support labels impose no hardware-confirmation opt-in.
Specific unimplemented Windows features remain visible.

Under the corrected pending policy — pending keeps only actual unresolved
protocol problems; source-derived layouts covered by offline tests are
verified, and missing hardware traces are provenance notes — the pending
lists were re-audited: every ATK/VXE write now follows the vendor's own
record forms, leaving only the command-18 receiver-light effect values
pending; the Qt specs' lists are empty. Sensor sleep (switch and delay) is
implemented from the `st` record on all ATK/VXE models, and Qt macro names
round-trip every byte. The support levels stay `decoded`; hardware availability is not a write prerequisite.

## Native Qt encoder cases

`lab/cases/compx.json` runs the Delux DLL's own x86-64 instructions in the
strict Ghidra p-code runner. `qt-shortcut-final-eight-bytes` observes the
17-byte frame at offset 3 of a preallocated host queue record built by
0x180007720. `qt-macro-final-three-bytes` exercises that same helper for the
last three macro bytes at 0x328. Vendor checksum 0x18000f060 executes in both.
`qt-macro-ascii-ab-zero-delays` executes MacroKeyToBuffer 0x180009890 with
ASCII name AB, key A down/up and zero delays, observing its 43-byte image.
Only memcpy and the post-construction MSVC cookie check are stubbed.

Fixtures under `tests/fixtures/compx/` record the binary and canonical case
SHA256, ABI inputs, Ghidra version, instruction count, helper calls and bytes.
These are encoder/queue **record** observations, not HID sink captures or
complete transactions. No device, worker thread or native vendor code runs.
They independently reproduce the corrected Qt name/delay and final-length
examples; they cover the named record paths only. The separate static controller audit
establishes model filters, selector handling, macro API usage and write forms;
it is not relabelled as native execution.

The third review snapshot had restricted registered ATK candidate plans
(short DPI/colour writes, short composite-setting writes, shortcut padding
and populated macro name/tail paths refused pending caller proof). The
vendor's own controller code has since supplied that proof — the Wt write
forms above — so those plans now reproduce the vendor records instead of
being refused. Discovery now uses the pinned source model tables and decoder; all eighteen
specs permit read/status/backup, and four Qt onboard profiles are represented.
Receiver RGB effect changes remain refused for their unresolved numeric values.

A selector reply must declare exactly one payload byte. Lossy macro forms
(including nonzero second values on keys) remain opaque, and an editable
macro must reproduce its captured name/event prefix byte for byte. Qt version
major bytes format in decimal, minor in hexadecimal (Delux reply handler);
ATK uses hexadecimal major/minor as `_e.version` specifies.

The frame diagram and native queue cases cover the unflagged length branch.
Delux 0x1800077ac/0x18000f188 and the Pulsar equivalent can set length bit 7
under another host configuration flag. Its meaning and controller path remain
unresolved; no mode is inferred from that bit.

## Controller audit continuation — 2026-10-17

`docs/verification/compx-controller-resolution.json` records the source identity,
method offsets/hashes, resolutions and focused tests. Historical Astra files
are snapshots and their recommendations requiring complete native replay are
superseded by the project policy. No device, vendor native executable, updater
or firmware path was used during this continuation.

Receiver command18 effect values remain unresolved. Its read state is shown
as custom, and effect/color/speed/brightness edits are refused. The seven-field
`Ne` layout does establish sleep-only edits: retain the exact first six bytes,
change only byte6 and preserve the mode without naming it. Unrelated writes
no longer re-encode a guessed receiver mode into the driver's cache.
