# CompX mouse protocol

Driver: `qindamouse/drivers/compx.py` (family `compx`). Mice built on CompX
controllers (USB vendor 3554, CompX dongles CX52650N/CX52660) and on Nordic
nRF52840 or WCH CH32V305 parts running the same firmware family: ATK and VXE
(vendor ids 3554 and 373b), Delux (3554), Pulsar (3710), Tecknet (260d) and
others.

Three vendor tools were compared and agree on everything below:

| Tool | What was read |
|---|---|
| ATK HUB 3.2.28 (Electron) | `resources/main/app.asar` → `static/filter-B6RHekbD.js`: command enum `Me`, address enum `we.Address`, frame class `Ke`, record classes, the CompX mouse controller `Wt` (base `Ot`), filter tables. `static/demoMode.store-CXKd1LXo.js`: key menus, combination encoder, report-rate options. |
| Delux Gaming Driver 1.0.1.2 (Qt5) | `Sys64/HIDUsb.dll` (Jiangmeng "game driver" 1.0.0.32, decompiled with REA/Ghidra), `Sys64/*.obj` (the tool's own object files, with symbols), `usersetting/Config.ini` (base64 values), `driver_sensor.h`. |
| Pulsar Hub 1.32r2 (Qt5) | `Sys64/HIDUsb.dll` 1.0.0.47 (a superset of the Delux one), `Sys64/Pulsar.exe` (model names), `usersetting/Config.ini`. |

The Tecknet TK-GM001 tool (.NET) links the same Jiangmeng library statically
(`CS_UsbFinder_*`, `BufferToShortcutKey`, `MacroKeyToBuffer` ...), so it uses
this protocol too; no spec was added for it.

The UtechSmart Venus Pro (Areson driver, `PROTOCOL.md`) speaks the same
command set over a different transport (feature report 08 out, input report
09 back) with the same EEPROM layout for buttons (0x0060), key definitions
(0x0100) and macros (0x0300); the CompX parts add 8 DPI records with colours,
the DPI indicator record and per-field check bytes.

## Transport

The configuration interface is a vendor collection: usage page `ff04`, usage
2 (ATK HUB WebHID filters), USB interface 1, collection 5 (Delux and Pulsar
`Config.ini` `InterfaceId=1`, `DeviceId=5`, used as `mi_01&col05` by
`UsbFinder_FindHidDevicesByDeviceId`, binary HIDUsb.dll 0x18000b910). On Linux
that is the hidraw node of interface 1.

Requests are **output** reports (hidraw `write`), 17 bytes with the report ID:

    08 cmd 00 addr_hi addr_lo len  d0 d1 d2 d3 d4 d5 d6 d7 d8 d9  check
    check = (0x55 - sum(bytes 0..15)) & 0xff        (report ID included)

- ATK HUB: `Ke.toUint8Array` (`85 - sum([8, ...first 15 bytes])`), sent with
  `sendReport(8, data)` by `Ot.transferForResultAsync`.
- Delux/Pulsar: `FUN_18000f060` (binary HIDUsb.dll 0x18000f060) computes the
  check; `UsbReaderWriterServer` (0x180012190 in the Delux DLL) sends each
  queued frame with `WriteFile(.., 17)` after waiting 8 ms, waits up to 1 s
  for the reply (5 s for command 09) and resends up to 5 times. ATK HUB gives
  up after 3 tries.

Replies are input report 08, 17 bytes, same layout; the reply check covers the
report ID too (HIDUsb verifies `check(reply[0..15]) == reply[16]` before
`FUN_180011a40` handles it). A reply belongs to the pending request with the
same command byte (`Ot.handleInputReport`, `FUN_180011a40`):

- **07 write**: the reply is an exact echo of the request (HIDUsb compares
  all 17 bytes before accepting it).
- **08 read**: report ID 08, command 08, same address; `len` and the data
  bytes carry the EEPROM contents.
- **0a** arrives unsolicited when DPI, polling, profile, lights or battery
  change on the mouse (`Ye.mouseStatusChanged`: bits 01 DPI, 02 rate, 04
  profile, 08 DPI light, 10 logo light, 20 strip, 40 battery); the driver
  skips it.

`len` bit 7 (`0x80`) is only set by the keyboard variant of the library
(`UsbServer_KeyboardStart`, 0x18000f960); mice never set it.

## Commands

Names are ATK HUB's `Me` enum; Delux/Pulsar export names in brackets.

| Cmd | Name | Used | Request data → reply data |
|---|---|---|---|
| 01 | DownLoadData [ReadEncryption, ReadCidMid] | read, probe | len 8, four random bytes → transformed bytes (4), CID, MID, link |
| 02 | DownLoadDriverStatus [SetPCDriverStatus] | no | len 1, 0/1: tells the firmware a PC tool is open |
| 03 | GetWirelessMouseOnline [ReadOnLine] | no | → online (1), RF id (3) |
| 04 | GetBatteryLevel [ReadBatteryLevel] | read, status | → percent, charging, millivolts (big-endian) |
| 07 | SetEEPROM | writes | address, len 1-10, data → echo |
| 08 | GetEEPROM [ReadFalshData] | reads | address, len 1-10 → data |
| 0e | GetCurrentConfig [ReadConfig] | read (info) | → onboard profile, 0-based (ATK HUB labels it `板载 ${e+1}`) |
| 0f | SetCurrentConfig | selector / write | len 1, profile: switches the onboard profile |
| 10 | GetMouseCIDMID | no | → CID, MID, …, unique id (4) |
| 12 | GetMouseVersion [ReadVersion] | read (info) | → major, minor (shown as `%x.%02x`) |
| 16/17, 18/19, 14/15, 1d | far-distance mode, dongle light, 4K dongle RGB, dongle version | no | |

**Do not send:** update mode 0d, production/MTK command 11, unused pairing
exit 13, serial-number or production-calibration commands. Known recovery
USB ids remain excluded in `registry.BOOTLOADERS`; update paths are outside
this audit. User pairing (05/06) and factory reset (09) are explicit gated
operations, described below.

Example, identify (01) with challenge `11 22 33 44`:

    → 08 01 00 00 00 08 11 22 33 44 00 00 00 00 00 00 9a
    ← 08 01 00 00 00 08 t0 t1 t2 t3 CID MID LINK .. .. ..  check

ATK HUB reads CID at data[4], MID at data[5], link at data[6] (`ze`). The
link byte (ATK HUB `connectType`): 0 1K receiver, 1 4K receiver, 2 cable 1K,
3 cable 8K, 4 2K receiver, 5 8K receiver, 6 cable 2K, 7 cable 4K, 8 NearLink.
ATK HUB offers 125-1000 Hz on every link, adds 2000-8000 Hz on an 8K receiver,
an 8K cable or NearLink, 2000-4000 on a 4K receiver and 2000 on a 2K receiver
(`demoMode.store` report-rate list `L`); the driver refuses other rates.

## Identification and receivers

CID identifies the customer firmware, MID the model, both decimal in the
vendor files: ATK/VXE use CID 1 or 2 (`mouseCidMid` in every ATK HUB filter,
e.g. `"2,11"` VXE R1), Delux CID 93 with MID 1-6, Pulsar CID 87 with MID
1-132 (`Config.ini` values parsed with `QString::toInt(.., 10)`, Delux
`worker.obj`). Receivers (ATK `CompxDongleFilters`, Delux `Wireless_PID`,
`Wireless8_PID`) and some wired ids (ATK flag `identifyByCidMid`, e.g. 3554:f58f
for VXE R1, R1 SE and R1 SE+) are shared by several models: the tools read
CID/MID and look the model up (`hye()` in demoMode.store, ATK
`CompxFiltersCustomMap`). Specs list such ids with `"receiver": true`;
`CompxDriver.probe` sends 01 and keeps the specs whose `driver.models` holds
the reply's `"cid,mid"`. A receiver whose mouse does not answer keeps every
candidate.

## EEPROM map

Reads and writes act on the active onboard profile (ATK HUB switches with 0f
and reads everything again). Most one-byte settings are stored as
`[value, 0x55 - value]` ("field"); three-byte records end in
`0x55 - (a + b + c)`. A field whose check fails is unset: the tools then use
their default (HIDUsb `MouseConfigParser` 0x180007060 /
`ProtocolDataParser` 0x1800074a0 defaults in brackets).

| Address | Size | Contents |
|---|---|---|
| 0x0000 | 2 | polling code: 01 1000, 02 500, 04 250, 08 125, 10 2000, 20 4000, 40 8000 Hz [1] |
| 0x0002 | 2 | number of DPI stages [6] |
| 0x0004 | 2 | current DPI stage, 0-based, < count [2] |
| 0x0006 | 2 | ATK "bhop" (time / 10 ms) [0] |
| 0x0008 | 2 | ATK button operation mode: bit 7 DPI toggle, bits 0/1 fast trigger [0] |
| 0x000a | 2 | lift-off ("silent height") [0] |
| 0x000c | 8 × 4 | DPI stages `[x, y, ex, check]` |
| 0x002c | 8 × 4 | DPI stage colours `[r, g, b, check]` |
| 0x004c | 8 | DPI indicator: mode (1 steady, 2 breathing), brightness (16/128/255), speed (1/3/5), enable (0/1), each a field [2, 0x80, 3, 1] |
| 0x0054 | 12 | "article lamp" (light strip) colour, effect, brightness, speed, energy saving |
| 0x0060 | 16 × 4 | button records |
| 0x00a0 | 7 + 2 | decoration light / logo bar: mode, r, g, b, speed, brightness, check of 6; field at 0x00a7 |
| 0x00a9 | 2 each | debounce [8], motion sync (0x00ab) [1], light-off time ×10 (0x00ad) [6], angle snapping (0x00af), ripple control (0x00b1), lights off when moving (0x00b3), sensor sleep (0x00b5), sensor time (0x00b7) [6], sensor mode (0x00b9) |
| 0x00bb | 2 | RF transmit time; 0x00bd angle, 0x00e3 wheel delay (ATK) |
| 0x0100 | 16 × 0x20 | shortcut blocks (one per button record) |
| 0x0300 | 16 × 0x180 | macro slots |
| 0x1b00 | 8 × 6 | PAW3955 DPI records; then dynamic sensitivity (0x1b30), sensor centre (0x1b48, 0x1b50), fast-trigger debounce (0x1b4c) |

The driver reads 0x0000-0x00c7, extending Delux's `UsbServer_ReadAllFlashData`
0x0000-0x00bf range to include the ATK angle fields
(Pulsar reads 0x0000-0x00ff), plus the shortcut block of each button bound to a
key, and the used macro slots. Backups read 0x0000-0x1aff for every onboard profile. Only the fields
the driver decodes are ever written.

### Button records (0x0060 + 4 × index)

`[class, v1, v2, check]`. The record index is the button: ATK HUB `buttonKeys`
left 0, right 1, middle 2, side 1 (back) 3, side 2 (forward) 4, bottom (DPI)
5; Tecknet's `KeyParamN` lists `index, class, v1, v2` the same way.

| Class | v1, v2 | Meaning |
|---|---|---|
| 00 | 0, 0 | disabled (Delux/Pulsar "Disable": `SetKeyFunction(i, 0, 0, 0)`) |
| 01 | mask, 0 | mouse button: 1 left, 2 right, 4 middle, 8 back, 16 forward; mask 0 is ATK HUB's "disable" |
| 02 | 1/2/3, 0 | DPI cycle / up / down |
| 03 | 1/2, 0 | wheel tilt left / right |
| 04 | interval ms, count | fire key (count 0: while held); ATK HUB interval 3-255 |
| 05 | 0, 0 | play the shortcut block of this button (key, key combination, media key) |
| 06 | slot, mode | macro: mode 0xfe repeat while held, 0xfd until pressed again, 0xff until any key, 1-252 that many times |
| 07 | 0, 0 | polling-rate cycle (Delux/Pulsar) |
| 08 | 0/1/3/4, 0 | lights on/off: all, DPI indicator, logo, strip (Delux/Pulsar) |
| 09 | v, 0 | onboard profile: 0xa1-0xa4 profile 1-4, 0xff cycle (ATK HUB); 00 cycle (Delux/Pulsar "Profile Switch") |
| 0a | raw, 0 | DPI lock: DPI / 50 - 1, for x50/Ultra sensors; limited to 50-12800 in 50s |
| 0b | 1/2, 0 | wheel up / down |

Factory records: left 01 01 00, right 01 02 00, middle 01 04 00, back 01 08
00, forward 01 10 00, DPI 02 01 00 (ATK HUB `Kt.buttonKeysValue`). ATK HUB's Restore sends command 09 and clears 16 macro slots; the driver
reproduces this only as a gated operation. Delux/Pulsar use command 09 alone.

### Shortcut blocks (0x0100 + 0x20 × index)

`count, count × [state | type, v1, v2], check` with `check = 0x55 - sum(count,
events)`. State: 0x80 down, 0x40 up. Type: 0 modifier (v1 = modifier bit,
1 Ctrl ... 8 GUI, 0x10-0x80 right-hand), 1 key (v1 = HID usage), 2 media key
(v1, v2 = consumer usage, little-endian), 3 power key, 4 mouse button
(v1 = mask). Count 1-6 (HIDUsb accepts 2-6). ATK HUB writes:

- a key: key down, key up;
- a combination (`saveCombineKey`, at most two modifiers): every modifier
  down, key down, every modifier up, key up;
- a media key: media down, media up;

as 10-byte EEPROM writes at block+0 and block+10, zero-padded. Example,
back (index 3) → Ctrl+Shift+A:

    08 07 00 01 60 0a 06 80 01 00 80 02 00 81 04 00 4d
    08 07 00 01 6a 0a 40 01 00 40 02 00 41 04 00 ff 0a
    08 07 00 00 6c 04 05 00 00 50 00 00 00 00 00 00 81

(ATK HUB writes the record first; the driver writes the block first so the
button never plays a half-written block.)

### Macro slots (0x0300 + 0x180 × slot)

| Offset | Contents |
|---|---|
| 0x00 | name: length in bytes, then UTF-16 (Delux `MacroKeyToBuffer`); ATK HUB always writes `08 02×8 ff×22` |
| 0x1f | event count, 1-70 (HIDUsb `BufferToMacroKey` 0x180009970 accepts 2-70) |
| 0x20 | count × `[state | type, v1, v2, delay hi, delay lo]` (types as above, 6 scroll) |
| 0x20 + 5n | check: `0x55 - sum(bytes 0x1f .. 0x1f + 5n)` |

Delays are milliseconds after the event; ATK HUB stores at least 1. ATK HUB
writes the image in 10-byte writes from the slot start, the last one padded
with zeros, and clears a slot by writing the name field and count 0
(`_resetMacro`). ATK HUB uses slots 0-11; HIDUsb parses 16 slots (Delux, Pulsar).

### DPI records

`[x, y, ex, check]`; the low nibble of `ex` belongs to x, the high nibble to y
(same layout per axis). Per sensor (ATK HUB `de`/`ue`):

| Sensor | Encoding (per axis) |
|---|---|
| PAW3395, PAW3395 Ultra, PAW3950, PAW3950DM | `raw = dpi / 50 - 1` (10 bits: bits 8-9 in ex bits 2-3); above 30000 (ATK) `raw = dpi / 100 - 1` with ex bit 0 (doubled) |
| PAW3950 Ultra, Pulsar XS1 | up to 10000: `raw = dpi / 10 - 1`; above: ex bit 1 and `raw = (dpi - 10050) / 50`; above 30000 also ex bit 0 and `dpi / 2` |
| PAW3395SE, PAW3311 | table `le` (200 entries, 50-10000 DPI in 50s); 10100-18000 = an entry 5050-9000 doubled with ex bit 1 |
| PAW3955 | separate 6-byte records at 0x1b00: x and y as `dpi - 1` (16 bits), doubled above 40000 (not in the driver) |

Delux `DPIRange` lines give the same encodings: PAW3395 `50, 4000, 50, 4050,
26000, 50, 0x00`; PAW3950 `50, 26000, 50, 26100, 30000, 100, 0x11` (Delux
doubles from 26100); Pulsar XS1 `10, 10000, 10, 10050, 30000, 50, 30100,
32000, 100, 0x33` (flags 0x22/0x33 = the Ultra coarse and double bits).
Spec `driver.double_above` holds the vendor's threshold.

Example, PAW3395, stages 400 / 800 / 1600×3200 / 26000 (ATK HUB
`setMouseDpiValues`, two records per write):

    08 07 00 00 0c 08 07 07 00 47 0f 0f 00 37 00 00 88
    08 07 00 00 14 08 1f 3f 00 f7 07 07 88 bf 00 00 80

The driver writes the records that change one at a time, then the stage count
and current stage as fields (Delux's `ProtocolDataUpdate` field writes).
Polling 500 Hz, the same way:

    08 07 00 00 00 02 02 53 00 00 00 00 00 00 00 00 ef

(ATK HUB writes polling, count, current stage, bhop and button mode together
as one 10-byte record at 0x0000, zeroing the last two when it has no value
for them; the driver does not.)

### DPI indicator (0x004c)

ATK HUB `tt.create`: `[mode, chk, brightness, chk, speed, chk, enable, chk]`,
written whole. Off writes mode `00 00` and enable 0:

    08 07 00 00 4c 08 02 53 ff 56 05 50 01 54 00 00 9e     breathing, high, fast
    08 07 00 00 4c 08 00 00 80 d5 03 52 00 55 00 00 f3     off

Stage colours sit at 0x002c (`setMouseDpiColors`). Models with ATK HUB flag
`noDpiRGB` have no DPI indicator.

## Vendor differences (spec `driver`)

| Key | ATK HUB | Delux / Pulsar |
|---|---|---|
| `disabled` | `[1, 0, 0]` | `[0, 0, 0]` |
| `profile_cycle` | 255 (and select 1-4 = 0xa1-0xa4) | 0 |
| `double_above` | 30000 | Delux 26000, Pulsar 30000 |
| `models` | `"cid,mid"` → name, sensor | same |
| `dpi_led` | lighting zone that drives 0x004c | same |

Both decodings of "disabled" and "profile cycle" read correctly on any model.

## Test vectors

`tests/test_driver_compx.py` compares plans with frames produced by ATK HUB
itself: `filter-B6RHekbD.js` imported under node, the CompX controller `Wt`
constructed on a fake WebHID device that echoes writes, and
`setKey`/`setShortcutAction`/`setMouseDpiValues`/`setMouseDpiColors`/
`setMouseReportRate`/`setLightConfig`/`setMacro`/`_resetMacro` called with
the edits named in the test. The DPI encoders were also compared with ATK
HUB's `de`/`ue` for every value from 10 to 42000 DPI in 10s for PAW3395,
PAW3950, PAW3950 Ultra, PAW3395SE, PAW3311 and PAW3395 Ultra: identical bytes
for every value ATK HUB can store, and the same set of storable values.

## Profile selection, settings and operations

Reads visit the active profile first, then each remaining profile with
`0f` and a 500 ms settle delay, then restore the original profile in a
`finally` block. This temporarily selects each onboard profile, as ATK HUB's
profile preview does; it does not edit any stored record. A selection is
tracked before sending, so a lost reply still causes restoration to be
attempted. A transport failure can also prevent restoration and is reported
as a read error. Backup uses the same selector discipline. Plans select each
edited profile, write only changed records, and finish on the requested
active profile. Backups contain one raw image per profile and the original
active selector; old one-profile backups remain readable.

ATK/VXE specs offer sensor mode, lift-off, motion sync, angle snapping,
ripple control, debounce and sleep controls. Model-dependent rotation,
scroll guard and Competitive MAX are gated by the model/firmware tables in
ATK HUB, with settings and value gates stored in the spec. Ordinary settings
are independent `[value, 55-value]` fields (Delux ProtocolDataUpdate
0x1800079c0). Sleep writes light-off time at 0xad, sensor time at 0xb7 and
sensor-enable 1 at 0xb5. Angle at 0xbd is signed; enable is at 0xbf. Wheel
delay is at 0xe3. Receiver long-range mode uses 16/17. Commands 14/15 set/get
a single status LED; 18/19 carry mode,R,G,B,speed,brightness,sleep for an RGB
receiver. RGB brightness/speed use 0/5/9, and sleep uses 1/5/10 minutes.
The receiver type depends on the actual PID and link; a wired connection
cannot set receiver lighting. Its shared state is shown in each profile.

Pairing sends 05 with CID/MID on ATK, or Delux/Pulsar's CID-only layout,
then polls 06 every second for up to 30 seconds: status 3 succeeds, 2 fails
(Delux PairingUsbDataReceived 0x140087ef0). Pairing checks the write gate
before any byte. Reset uses command 09; ATK then clears all 16 macro slots
through its `_resetMacro` builder, while the Qt-tool specs send 09 alone.
Both operations are subject to the session backup and experimental write
opt-in, and have confirmation text explaining their effects.

## Windows parity and remaining gaps

All 18 represented specs now carry an audit. The 14 ATK/VXE specs cover the
settings recorded in their Windows lists; application profile automation and
firmware updates remain gaps. The two Delux grouped specs and two Pulsar
CrazyLight grouped specs cover the existing buttons/macros/DPI/polling,
sensor booleans, battery, pairing and reset. Their lift-off, debounce, sleep
and sensor-mode controls remain explicit gaps pending complete per-model
UI bounds and reference traces. Grouped models keep each CID/MID and sensor
entry; their retail names and differing top/bottom DPI key layouts are not
asserted more precisely than the vendor tables establish.

PAW3955 DPI and dynamic sensitivity, PAW3320 encoding, the article light at
0x54, and unrepresented models remain outside these specs. Generic
`CORE26K`/PAW3315 codecs are present but have no added model specs. The
Delux decoration light at 0xa0 is implemented by the driver but is not
advertised on models whose physical zones have not been established. Unknown
records and fields are preserved. Firmware updates remain unsupported.
No spec is promoted above `decoded` without hardware confirmation.

## Verification facts and lab cases

Host evidence is exported to `/mnt/storage/qindamouse-re/evidence/compx/`
on qinda. Firmware and update-related material are outside this audit.
`static` is an inspected host listing/table; `traced` identifies source-class
or native host emulation, never a real device result.

| Fact | Vendor evidence | Test / independent oracle | Status |
|---|---|---|---|
| output/input ID 08, 17 bytes, checksum includes ID | ATK `Ke.toUint8Array`; HIDUsb 0x18000f060, writer 0x180012190 | JS VM source class and literal frame tests | traced |
| write echo validation / read address matching | HIDUsb 0x180011a40; ATK input handler | recording transport tests | static |
| CID/MID/link and model/PID filters | ATK `ze`, host filter tables; vendor Config.ini | probe tests; exported config tables | static |
| selector 0f, 0-based index, payload length 1 | ATK `Le.create`; HIDUsb SetCurrentConfig 0x180010db0 | source VM trace and distinct-profile/error tests | traced |
| button records, key blocks, macro modes | ATK `Ae/rt/Ue`; HIDUsb shortcut/macro functions | JS class record traces; historical vendor vectors in tests | traced/static |
| DPI register encodings and colours | ATK `de/ue/Je/et`, vendor DPIRange config | original vendor byte vectors; codec tests | static |
| DPI light mode/brightness/speed | ATK `tt`; Delux UI 0x1400f5fb0/0x1400f61b0 | source VM DPI-light trace; field-level tests | traced |
| sensor field offsets/check bytes | ATK `at/st/ct/Ze/ht`; HIDUsb MouseConfigParser, ProtocolDataUpdate | source VM composite field traces; setting tests | traced/static |
| receiver RGB, simple LED, long range | ATK `Ne/Xe/Ge`, Delux HIDUsb corresponding exports | source VM traces; receiver link checks | traced |
| pairing request and status | ATK `Dt/Tt`; Delux EnterDonglePairOnlyCid, PairingUsbDataReceived | VM source request traces; operation tests | traced/static |
| reset 09 and ATK-only macro clear sequence | ATK `resetDevice/_resetMacro`; HIDUsb SetClearSetting | exact VM reset sequence vs operation plan | traced |
| multi-profile backup and unknown record preservation | host EEPROM map and selector | backup/restore and unknown-record tests | static |

`tools/compx_trace.js` evaluates only allowlisted, verbatim report classes
and reset methods from the pinned ATK source file in a JS VM with no imports,
network or HID API. The fixture stores source SHA256, exact class/method
ranges, input values and captured full reports. Symbolic UI enums are stubbed;
the wire bytes remain the vendor class constants. It does not execute the
vendor module initializer or updater code. These are source VM traces,
distinct from native Ghidra p-code traces. Composite records reproduce field
encodings; they do not independently prove the driver's shorter field-write
sequence, whose second host source is Delux's ProtocolDataUpdate listing.
Recipes are in `lab/cases/compx-js.json`; fixtures in
`tests/fixtures/compx/atk-report-classes.json`. The original literal ATK
vectors are retained with their historical provenance and do not acquire
native p-code provenance merely by being moved into this branch.

## Sources

- config atk-hub 3.2.28 `resources/main/app.asar` (extracted):
  `static/filter-B6RHekbD.js` (enums `Me`, `we`; classes `Ke`, `Ae`, `Ue`,
  `Oe`, `je`, `Je`, `Qe`, `et`, `tt`, `rt`, `it`, `ot`, `ze`, `Fe`, `Ve`,
  `Le`, `_e`; controllers `Ot`, `Wt`; tables `le`, `ge`; filters incl.
  `CompxDongleFilters`, `CompxRecoveryFilter`); `static/mouse-skins-CT80ml3O.js`
  (sensor DPI ranges, macro modes); `static/demoMode.store-CXKd1LXo.js` (key
  menus `FF`, combination encoder `Ye`, report rates by link, onboard index).
- binary delux-gaming-driver `Sys64/HIDUsb.dll`: 0x18000f060 check,
  0x18000fe50 `UsbServer_ReadFalshData`, 0x18000f160 01 frame,
  0x180012190 `UsbReaderWriterServer` (WriteFile 17 bytes at 0x18001264e),
  0x180011a40 reply handler, 0x1800074a0 `ProtocolDataParser`, 0x180007060
  `MouseConfigParser`, 0x180009790 `BufferToShortcutKey`, 0x1800096b0
  `ShortcutKeyToBuffer`, 0x180009970 `BufferToMacroKey`, 0x180009890
  `MacroKeyToBuffer`, 0x1800079c0 field writes, 0x18000b910 interface match,
  0x1800106f0/0x180010bd0/0x180010eb0 commands 09/0d/11.
- binary delux-gaming-driver `Sys64/buttoninterface.obj`, `functionset.obj`,
  `worker.obj` (key functions per button, CID/MID parsing).
- config delux-gaming-driver `usersetting/Config.ini`, `Sys64/driver_sensor.h`,
  `Picture/Buttoninterface/mouse0..5.png`.
- binary pulsar-hub `Sys64/Pulsar.exe` 0x14000e115 (model name by MID),
  `Sys64/HIDUsb.dll` 1.0.0.47 0x180012420 (`UsbServer_ReadAllFlashData`);
  config pulsar-hub `usersetting/Config.ini`.
- binary tecknet-tk-gm001 `Mouse Drive Beta.exe` (statically linked
  `CS_UsbFinder_*`, `BufferToShortcutKey`; `Config.ini` `KeyParamN` indices).
