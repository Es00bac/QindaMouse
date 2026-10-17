# Holtek, Redragon RDCfg (`holtek-redragon`)

The 04d9 (Holtek) gaming mice configured by Redragon's multi-model tool
"REDRAGON Gaming Mouse" 1.0.58, `RDCfg.exe`. Driver:
`qindamouse/drivers/holtek_redragon.py`; specs: `qindamouse/devices/redragon-*.json`.

## Sources

| File | Identity |
|---|---|
| `REDRAGON Gaming Mouse.exe` (Inno Setup 5.5.7, FileVersion 1.0.58) | sha256 `7e6c76db8bf23796814972eab33cdb4c1bb6ff7a7a0f705ae847f7ab49e3ea26`; the M711 download (`REDRAGON_Gaming_Mouse_20220728_V1058.rar`) holds the same file |
| `app/RDCfg.exe` (PE32, Qt 5.11.2 Widgets, MinGW, hidapi) | sha256 `9e8c21b190a7a7e36016aabb5fa80126d13a085fb601cbb1441509cf78e11257`, built 2022-07-27 |
| `userappdata/REDRAGON Gaming Mouse/Config.ini` | `[Mouse_List]`: 54 models with VID, PID, two usage pages, bcdDevice range, name |
| `app/REDRAGON Gaming Mouse/<model>/Profile/DefaultProfile.prof` | each model's factory profile (button functions, DPI indices, polling, lighting) |
| `app/skin/mouse/<model>.png`, `<model>_Side.png` | pictures used only to pick art shells |

Addresses below are RDCfg.exe virtual addresses. Facts came from objdump,
Ghidra (through REA) and `tools/rdcfg_trace.py`, which interprets RDCfg's own
report builders over its disassembly with a model name filled in and records
the reports they hand to `hid_send_feature_report`. RDCfg keeps per-model data
(button slots, sensor, lighting table) in code branches on the model name, so
the per-model tables and the test vectors in
`tests/test_driver_holtek_redragon.py` are its output. Nothing was run on
Windows and no mouse was attached.

## Relation to the Venus MMO (`holtek`)

UtechSmart's `hid.exe` (Venus MMO, 04d9:fc55) and RDCfg drive the same
Holtek firmware family: report 02 of 16 bytes, F1/F2/F3/F5 commands, profile
bases 0x40/0x100/0x1b0/0x260/0x310, button records at base+0x42, DPI records
at base+4, lighting records at 0x448 + 8 x profile, the same mouse, keyboard,
DPI up/down and profile record codes. The record meanings differ, so this is
a separate family and `holtek.py` is unchanged:

| Item | Venus MMO driver (`holtek_protocol.py`) | RDCfg |
|---|---|---|
| F5 | session bracket, only `F5 00` and `F5 01` (hid.exe 0x410420) | session bracket, only `F5 00` and `F5 01` (0x4578d0, callers 0x45f260, 0x45f6d0) |
| Polling | per profile at 0x0032 + 2p, codes 08/04/02/01 (hid.exe 0x410230, 0x40f990) | per profile at 0x0032 + 2p, codes 08/04/02/01 (0x458350, 0x461420) |
| Active profile | 0x003d (bit 7 masked) | 0x002c (0x45aed0, 0x459160) |
| DPI record | `[01, dpi/200, colour index, 0, 0, 0]` | `[used, X code, X range, Y code, Y range, -]`, sensor register codes |
| Fire key | `[92, repeat, 01, 00]` | `[99, target, clicks, delay/10]` |
| Lighting bytes 4-7 | mode, brightness, speed, extra | mode, 9 - speed, flag, brightness |
| After writes | `F1 00 00` reset, re-enumeration | no reset; commits only |

The F5 and polling rows were confirmed in `hid.exe` v1.3.4 and the Venus MMO
driver follows them now. Its one F5 builder (0x410420, `[02 f5 arg]` then
Sleep(100)) gets only 0 and 1: `F5 00`/`F5 01` around the read-all
(0x413830: 0x41384b, 0x41387e), the write-all on Apply (0x413430: 0x4135a0,
0x4137b0) and the macro upload (0x4142b0: 0x4142be, 0x4142d8). Polling is
written by 0x410230 as `02 f3 32 00 06 00 00 00 p0 00 p1 00 p2 00` and
`02 f3 38 00 04 00 00 00 p3 00 p4 00`, then `02 f1 02 08` when it runs alone
(message 0x4df, 0x410830); the UI, ldcfg.exe, maps 125/250/500/1000 Hz to
8/4/2/1 (0x40eac5). hid.exe also commits like RDCfg: `01` after the active
profile at 0x2c (0x410140; it reads it there at 0x40eef0), `02` after DPI
(0x40fb00, 0x40fc60), `04` after lighting (0x410940), `08` after polling,
`10` after the current stages. `holtek_protocol.py` names the commit bytes
differently (01 enter, 04 DPI, 08 lighting, 10 exit) and reads the active
profile at 0x3d; those are unchanged, since its sessions end with a reset.

## Transport

Interface 2 has two top-level collections (Config.ini `USAGEPAGE_0 = 0x000c`,
`USAGEPAGE_1 = 0xffa0`, usage 1; device paths `&mi_02&col01` / `&col02`,
0x4b20b0). RDCfg (0x456a50, 0x4577e0) opens both: every request goes to the
0xffa0 collection; it reads input reports from the consumer collection in a
thread (0x485b00: byte 1 = `ff`, byte 2 = `1f`..`26` refresh profile, DPI
stage, lighting or polling in the UI). QindaMouse matches interface 2 with
usage page 0xffa0 and a bcdDevice range when models share a PID.

Reports (ID first, then the bytes below, zero padded):

| Report | Size | Use |
|---|---|---|
| 02 | 16 | every request; get-feature 02 returns read data at offset 8 |
| 03 | 64 | RDCfg's scroll-speed write (0x458580) and some reads (0x45b3a0, 0x45b960) |
| 04 | 1024 | macro upload (0x45a9f0) |

The shipped HIDApi.dll passes buffers to `HidD_SetFeature` unpadded (0x10001bc0),
and RDCfg sends some report-03 requests with 16-byte buffers; QindaMouse uses report 02 for configuration reads and short writes, report
03 for scroll speed, and report 04 for macro slots. Short reads carry at most
8 data bytes. Report lengths include the report ID.

## Commands

| Bytes | Meaning | RDCfg |
|---|---|---|
| `02 f5 00` | start session | before every read pass and write pass |
| `02 f5 01` | end session | after them |
| `02 f2 lo hi n` | read `n` (1-8) bytes at `hi:lo`; get-feature 02, data at byte 8 | 0x45aed0, 0x45af80, 0x45b1f0 |
| `02 f3 lo hi n 00 00 00 d0..d7` | write `n` (1-8) bytes | all writers |
| `02 f1 02 m` | commit category `m` | see below |

Commits RDCfg sends: `01` after the active profile, `02` after DPI records and
current stages, `04` after per-profile lighting (0x459230), `08` after polling
and lift-off, `10` after the current stages and to close. Its full write
(0x45f260, the Apply button) ends with `f1 02 04`, `01`, `02`, `08`, `10`
(0x459c90). RDCfg never sends an F1 reset or any other F1 sub-command.

Examples (M908, from the builders):

    02 f5 00                                  start
    02 f3 9a 00 04 00 00 00 90 00 1e 00       profile 1 record 6 (side 1): key '1'
    02 f3 44 00 05 00 00 00 01 0b 00 0b 00    profile 1 DPI stage 1: 500 DPI (PMW3327)
    02 f3 32 00 06 00 00 00 02 00 02 00 02 00 polling of profiles 1-3: 500 Hz
    02 f3 46 04 02 00 00 00 00 00             lighting select
    02 f3 49 04 07 00 00 00 ff 00 00 02 04 00 02   profile 1 lighting: red wave, speed 5, brightness 2
    02 f1 02 04 / 01 / 02 / 08 / 10           commit
    02 f5 01                                  end

## Memory map

| Address | Bytes | Contents | Written by RDCfg |
|---|---|---|---|
| 0x0020 + 2p | 2 | scroll speed of profile p, `[v, 00]` (profile field +0x57) | 0x458580 (report 03) |
| 0x002a | 2 | lift-off distance (2903 3399/3395, 2935 3395, 2915, 2761-F) | 0x458e20, commit 08 |
| 0x002c | 2 | active profile `[p, 00]` | 0x459160, commit 01 |
| 0x0032 + 2p | 2 | polling code of profile p `[code, 00]` | 0x458350 |
| 0x003c | 1 | `1f` (`07` for 2713 3325: three profiles) | 0x45bf60 |
| 0x003e | 2 | `00 00` | 0x457970 |
| base | 2 | not written (base = 0x40, 0x100, 0x1b0, 0x260, 0x310) | - |
| base + 2 | 1 | current DPI stage 0-4 | 0x458670, commits 02, 10 |
| base + 4 + 6i | 5 of 6 | DPI stage i `[used, X lo, X range, Y lo, Y range]` | 0x4587c0 |
| base + 0x42 + 4r | 4 | button record r | 0x45d280 |
| 0x0446 | 2 | lighting select; `00 00` except lighting type 4 | 0x457a20 |
| 0x0448 + 8p | 8 | lighting of profile p; RDCfg writes bytes 1-7 | 0x457a20, 0x459230 |
| 0x0478 + 200n | 200 | macro n (report 04) | 0x45a9f0 |

QindaMouse reads and backs up 0x0000-0x0477 and only ever writes the
records in this table that RDCfg writes for a setting it changed: lighting
select and records, polling, current stages, DPI records, active profile,
button records, scroll speed and model-specific lift-off. It also backs up
macro slots referenced by button records and writes edited slots in report 04.
Addresses 0x3c and 0x3e are left alone.

## Button records

`[type, b1, b2, b3]`; RDCfg's function table at 0x4bb320 maps its menu ids to
records, the menu slot (0x4756d0) maps QActions to ids, 0x45d280 builds them.

| Record | Function (RDCfg id) | QindaMouse action |
|---|---|---|
| `00 00 00 00` | Button Off (0x10) | disabled |
| `81`/`82`/`83`/`85`/`84` | Left/Right/Middle/Forward/Back (1-5) | mouse |
| `90 00 uu 00` | Single key (6); uu = HID usage (0x430a70 converts) | key |
| `8f mm uu 00` | Combo key (7) and the Windows shortcuts (0x11-0x1e, e.g. `8f 01 1b` Cut); mm = Ctrl 1, Shift 2, Alt 4, Win 8 | key with mods |
| `8e 01 lo hi` | media and mail (0x26-0x2e): `cd`, `b7`, `b6`, `b5`, `e9`, `ea`, `e2`, `0183`, `018a` | consumer (those usages) |
| `8e 01 ff 1f`..`25` | browser home/back/forward/stop/refresh/search/favourites (0x1f-0x25) | consumer action; requires host dispatch (see gaps) |
| `88` / `8a` / `89` | DPI switch / DPI + / DPI - (0x2f-0x31) | dpi cycle/up/down |
| `97` / `98` | Rate + / Rate - (0x32, 0x33) | polling-up / polling-down |
| `8b` / `8c` | Scroll up / down (0x34, 0x35) | scroll up/down |
| `9b 04 00 00` | LED switch (0x36; `9b 08` on 2850 and lighting type 4) | lighting-cycle |
| `9a 01 xx yy` | Sniper (0x37): X/Y codes of the sniper DPI | dpi shift; model-specific values |
| `94` / `95` / `8d` | Profile + / - / switch (0x39-0x3b) | profile up/down/cycle |
| `99 tt cc dd` | Fire key (0x0c): target (`81` left, `82` right, `84` middle, or key usage), clicks, delay/10 ms; factory `99 81 03 00` | fire, 1-255 presses, 10-250 ms in 10 ms steps |
| `91 nn ll hh` | Macro (200): slot in low six bits; bit 7 hold / bit 6 toggle, otherwise 16-bit little-endian loop count (`ff ff` with a mode) | macro, 1-65535 repeats |
| `9d ...` | Gun file (0x1fe), same slot/play-mode fields as `91` | recoil macro |

A record is decoded only if encoding the decoded action gives the same four
bytes; anything else reads as factory default and is written back unchanged.
A spec button whose factory record has no exact action (for example the 0 ms fire key)
carries it as `driver.factory`.

The per-model writer 0x45e2f0 sends profile slot s (0-41 in the .prof) to a
record index; 0x45d280 remaps a few positions per model (e.g. M719: fire 5,
forward 3, back 4; Legend: side keys at 8-23). The resulting indices are in
each spec's buttons and in the table at the end.

## DPI

Five records per profile; byte 0 is 1 when the stage is in the cycle (DPI-ON
in RDCfg), the current stage is base + 2. RDCfg works in slider indices; the
index range per sensor is set in 0x437960, index to DPI in 0x432cb0, and the
writer 0x4587c0 turns an index into register code and range bytes. The
sensor comes from the model name (0x431fd0; the ids are the PixArt part
numbers):

| Sensor | Index | DPI | X code (`lo`, `range`) |
|---|---|---|---|
| 3325 | 1-75 | v x 100 to 5000, then +200 to 10000 | table 0x4bb2df[v], 0; above 50: [v-25], 1 |
| 3327 | 1-92 (Mammoth 106) | (v+1) x 100 to 6200, +200 to 12400, +300 to 16200, 16400 | table 0x4bb1dc[v], 0; [v-31], 1; [v-52], 4 |
| 3360 | 1-180 | v x 100 to 12000, +200 to 24000 | v-1, 0; above 120: v-61, 1 |
| 3389 | 2-480 | v x 50 to 16000, +100 to 32000 | v (16 bit); above 320: v-160 with bit 7 of the high byte |
| 3399 | 0-599 | (v+1) x 50 to 20000, +100 to 40000 | v; from 400: v-200, bit 7 (Y from 401) |
| 3395 | 0-779 | (v+1) x 50 to 26000, +100 to 52000 | v; from 520: v-260, bit 7 (Y from 521) |
| 3212, 3104, 3335, 3333 | | | not supported: rounded display values, X/Y swapped (3104), X only with duplicate codes (3335) |

The Y code uses the same rule; the 3399/3395 writers switch Y to the high
range one index later than X, and the driver reproduces that. A requested
DPI snaps to the nearest table value. Undecodable codes read as the nearest
value and are rewritten only if that stage is edited.

## Polling

Code per profile at 0x0032 + 2p: `08` 125 Hz, `04` 250, `02` 500, `01` 1000
(RDCfg's refresh 0x461420). RDCfg writes profiles 1-3 (6 bytes at 0x32) and
4-5 (4 bytes at 0x38), then commit 08.

## Lighting

One record per profile at 0x0448 + 8p; RDCfg writes bytes 1-7
`[R, G, B, mode, 9 - speed, flag, brightness]` with speed 1-8 and brightness
1-3 (0x43be80 sliders), and writes `00 00` to 0x0446 first. Speed byte is 0
for full lighted and off. The mode bytes depend on the model's lighting type
(0x432550) and the effect menu (0x43b6f0):

| Effect (RDCfg index) | Type 0 / 2: mode, flag | Type 3: mode, flag | QindaMouse |
|---|---|---|---|
| Breathing (0) | 2, 1 | 1, 4 | breathing |
| Rainbow (1) | 3, 1 | 1, 8 | cycle |
| Full lighted (2) | 1, 1 | 1, 2 | steady |
| Wave (3) | 5, 1 (type 2 menu) | 2, 0 | wave |
| Go without trace (4) | - | 6, 0 | trail |
| Reactive (5) | - | 7, 0 | reactive |
| Flash (6) | 4, 1 | 1, 0x10 | flash |
| Off (7) | 0, 0 | 0, 0 | off |
| 7-colour breathing (8) | 2, 3 (type 0 menu) | - | spectrum-breathing |

Lighting type 4 (2928, 2931-A V1) keeps one record per effect at 0x448..0x46f
and selects it with a bit mask at 0x0446. The driver supports breathing,
cycle, steady, flash and off there. One lighting state is shared across all
five profiles; conflicting edits are refused. Inactive effect records are
preserved. The 2850 has its own branch and remains outside these specs.

## Macros

Report 04 (1024 bytes including ID): `04 f3 lo hi c8 00 00 00`, followed by
200 slot bytes at 0x0478 + 200 x slot, then zero padding (RDCfg 0x45a9f0).
The slot has triples `[type, lo, hi]` until a zero type:

| Type | Fields |
|---|---|
| 84 / 04 | key down / up, HID usage in lo, hi = 0 |
| 81 / 01 | mouse button down / up, mask 1/2/4/8/16 in lo |
| 02 | signed movement X/Y, one signed byte each |
| 06 | delay in 10 ms units, little-endian 16-bit |

The macro editor (0x443700, 0x445e80, 0x446750) permits 62 steps with
pauses or 40 without. When none is a pause, the writer inserts `06 01 00`
after every fourth step and at the end, including a second pause after an
exact multiple of four. Macro names remain host metadata. Counts of 300
and above use both count bytes (`91 05 2c 01` = slot 5, 300 repeats).
The macro-limit table (0x47806c/0x477e55) gives 7 or 20 slots per model;
the spec records it. Read and backup fetch only referenced slots. Unknown
slots remain raw and untouched. The writer's clear argument (`0x45a9f0(macro, 1)`) writes a zeroed 200-byte
slot; this is independently reproduced by the native Ghidra p-code fixture.

## Settings and remaining parity gaps

Scroll speed is a profile setting, range 1-20 (factory 1), written for all
five profiles in one 64-byte report 03 at 0x20 (0x458580). Lift-off is a
device setting on 2903 3399/3395, 2935 3395 and 2915: 0 = 3 mm, 1 = 2 mm,
2 = 1 mm (0x458e20), followed by commit 08. Other models expose no lift-off.
Reset reloads each model's vendor DefaultProfile.prof through ordinary
configuration writes. Every spec remains `decoded` pending hardware checks.

All 35 represented models retain `software-macros` and
`setting:pointer-speed` and `action:browser` in `windows` as gaps. RDCfg's host-side macro mode
and Windows pointer-speed adjustment have no completed Linux implementation
in this family branch. Browser records produce consumer-collection reports
`[id, ff, 1f..25]`; `host_action` decodes them, but a consumer report reader
and host dispatch are required to make those bindings work. Browser usages
are omitted from the offered consumer choices until that integration is ready.
Encoding the
record alone does not establish end-to-end browser parity. No family is
claimed fully supported on that basis.

## Verification facts

The vendor evidence is exported under
`/mnt/storage/qindamouse-re/evidence/holtek-redragon/` on qinda. Firmware,
update images and updater validation are outside this audit. `static` means
a host listing or config was inspected; `traced` means a host builder ran
under an instruction interpreter with captured output, not on a device.

| Fact | Vendor evidence | Independent check | Status |
|---|---|---|---|
| report 02 / F2 address, length, reply data at 8 | RDCfg 0x45aed0, 0x45af80, 0x45b1f0 | emulated read tests; Astra review | static |
| F5 session begin/end; F1 category order 04/01/02/08/10 | 0x4578d0, 0x459c90, 0x45f260 | literal session/commit tests, exported listings | static |
| model VID/PID/release and button remap | Config.ini; 0x45e2f0, 0x45d280 | model export and registry tests | traced |
| button classes, 16-bit repeat count, sniper and fire | 0x45d280, 0x4664a0, 0x4860b0 | strict `vectors` fixture; binding tests | traced |
| DPI record sizes, registers and X/Y range boundaries | 0x4587c0; tables 0x4bb2df/0x4bb1dc; 0x432cb0 | sensor table tests; model source export | traced |
| poll codes 8/4/2/1 and grouped writes | 0x458350; default profiles | literal byte vectors and model export | traced |
| scroll report 03, 64 bytes, five speeds | 0x458580 | strict `vectors` fixture plus native Ghidra p-code fixture | traced |
| lift-off allowed models and codes; commit 08 | 0x458e20 | strict `vectors` fixture | traced |
| lighting types 0/2/3/4, field maps and masks | 0x457a20, 0x459230, 0x432550 | strict `vectors` fixture and lighting tests | traced |
| macro report 04, 1024 bytes, slot 200, padding and clear | 0x45a9f0; macro editor 0x443700/0x445e80/0x446750 | strict `vectors` fixture, native clear trace, and macro tests | traced |
| browser functions are host actions | 0x485b00, 0x45f940 | host_action tests; host service integration remains a gap | static |
| factory values / reset | each model DefaultProfile.prof | model exports, factory and backup tests | static |

## Lab cases

`tests/fixtures/holtek-redragon/rdcfg-vectors.json` contains the strict
instruction-interpreter captures and vendor binary SHA256. It is generated
without importing the driver. `tools/rdcfg_trace.py` pins the binary digest
and fails on unknown instructions or dependencies. Explicit stubs cover
model lookup, Qt comparisons/colour access, memcpy, strlen, macro lookup,
HID capture and host-only logging/path/lifetime calls. The latter do not
supply HID bytes; native Ghidra p-code cases provide another implementation
of the interpreter for selected builders. Input setups are in
`lab/cases/holtek-redragon-x86.json` and native p-code cases in
`lab/cases/holtek-redragon.json`. None opens a device or executes native
vendor code. Byte fixtures remain protocol data; vendor code stays out of git.

## Do not send

RDCfg has no firmware update or factory-reset protocol operation. Its
"Reset" reloads DefaultProfile.prof and writes it like Apply. The Venus
reset `f1 00 00` is not used here. Known Holtek ISP USB id 04d9:8022 stays
excluded by `registry.BOOTLOADERS`; no bootloader or update path is examined.

## Other tools checked

- Havit HV-MS735 (`HV-MS735.exe`, Qt4/QML1): 9-byte feature reports
  (0x4039d0), a `GetSecrecyCode` handshake and command codes 00H-14H / 80H-94H.
  Different protocol, not added.
- Sharkoon Skiller SGM1 (`SkillerSGM1.exe`, 04d9:a116): 8-byte feature
  reports `[cmd, 6 data, ~sum]`, reads with commands from 0x80 (0x438564).
  Different protocol, not added.
- Cougar 700M (060b:700a, `700MHID.exe`): button records such as `02 f2`,
  `05 00 xx 22`, `04 00 00 f4` (0x409f45-0x40a095), unlike RDCfg's.
  Different protocol, not added.
- Redragon M913 is an Areson mouse (OemDrv.exe, 25a7:fa07/fa08); M601, M686
  and M612 are not in RDCfg's model list under those names.

## Models

From `rdcfg_trace.py models` (record = function and index; "N keys a-b" are
single-key side buttons). Spec ids are under `qindamouse/devices/`.

| RDCfg model | PID | bcdDevice | Sensor | Light | Records | Spec |
|---|---|---|---|---|---|---|
| IMPACT | fc4d | any | 3327 | 3 | L0 R1 M2 Fire3 DPI+4 DPI-5, 12 keys 6-17, wheel 22/23 | redragon-m908-impact |
| LEGEND | fc41 | 0100-01ff | 3360 | 3 | L0 R1 M2 Fire3 DPI+4 DPI-5 LED6, 16 keys 8-23, wheel 24/25 | redragon-m990-legend |
| LEGEND2 | fc41 | 0200-02ff | 3389 | 3 | as LEGEND | redragon-legend-2 |
| INVADER | fc4f | 0100-01ff | 3325 | 2 | L0 R1 M2 Fwd3 Back4 Fire5 DPI6 LED7, wheel 10/11 | redragon-m719-invader |
| 2776 3327 | fc4f | 0300-03ff | 3327 | 2 | as INVADER | redragon-2776-3327 |
| M711 | fc30 | 0001-02ff | 3325 | 3 | L0 R1 M2 Fwd3 Back4 DPI+5 DPI-6 LED7, wheel 10/11 | redragon-m711-cobra |
| M711-FPS-1 | fc30 | 0300-05ff | 3360 | 3 | as M711, wheel 22/23 | redragon-m711-cobra-fps |
| M711-FPS-2 | fc30 | 0600-06ff | 3389 | 3 | as M711-FPS-1 | redragon-m711-cobra-fps-2 |
| 2710-H | fc30 | 0700-07ff | 3327 | 3 | as M711-FPS-1 | redragon-2710-h |
| 2710-G | fc62 | 0200-02ff | 3389 | 3 | as M711-FPS-1 | redragon-2710-g |
| M808-RGB | fc5f | 0100-01ff | 3327 | 3 | as M711-FPS-1 | redragon-m808-rgb |
| M998-RGB | fc5f | 0200-02ff | 3389 | 3 | as M711-FPS-1 | redragon-m998-rgb |
| PERDITION | fc40 | 0001-01ff | 3360 | 0 | as IMPACT | redragon-perdition |
| PERDITION3 | fc40 | 0200-02ff | 3327 | 0 | as IMPACT | redragon-perdition-3 |
| 2858 | fc5e | any | 3327 | 3 | L0 R1 M2 Fire3 DPI+4 DPI-5 LED6, 12 keys 7-18, wheel 22/23 | redragon-2858 |
| RANGER | fc49 | 0300-03ff | 3327 | 3 | L0 R1 M2 Fwd3 Back4 Fire5 DPI+6 DPI-7 LED8, wheel 22/23 | redragon-m910-ranger |
| M721-RGB | fc5c | 0200-02ff | 3325 | 3 | as RANGER | redragon-m721-rgb |
| 2819 | fc5c | 0700-07ff | 3327 | 3 | as RANGER | redragon-2819 |
| 2890 | fc65 | 0200-02ff | 3399 | 3 | as RANGER | redragon-2890 |
| M716 | fc3a | any | 3325 | 3 | L0 R1 M2 Fwd3 Back4 DPI+5 DPI-6, wheel 10/11 | redragon-m716 |
| EMPEROR | fc4c | any | 3327 | 2 | as M716 | redragon-emperor |
| 2866 3327 | fc60 | 0200-02ff | 3327 | 2 | as M716 | redragon-2866-3327 |
| 2732 3327 | fc3b | 0300-03ff | 3327 | 2 | as M716 | redragon-2732-3327 |
| M720-RGB | fc5d | any | 3325 | 3 | as M716, Off7, wheel 22/23 | redragon-m720-rgb |
| 2915 | fc75 | 0100-01ff | 3327 | 3 | as M716, wheel 22/23 | redragon-2915 |
| M715 | fc39 | 0100-01ff | 3325 | 3 | L0 R1 M2 Fwd3 Back4 DPI5 LED6 Fire7, wheel 10/11 | redragon-m715 |
| LAVAWOLF | fc3e | any | 3325 | 3 | L0 R1 M2 Fwd3 Back4 DPI5 LED6, wheel 10/11 | redragon-lavawolf |
| TIGER | fc2a | any | 3325 | 0 | L0 R1 M2 DPI4 Fwd6 Back7, wheel 20/21 | redragon-tiger |
| 2903-1 | fc69 | 0100-01ff | 3327 | 2 | L0 R1 M2 Fwd3 Back4 DPI5, wheel 10/11 | redragon-2903-1 |
| 2903 3389 | fc6b | 0200-02ff | 3389 | 3 | as 2903-1, wheel 22/23 | redragon-2903-3389 |
| 2903 3399 | fc6b | 0300-03ff | 3399 | 3 | as 2903 3389 | redragon-2903-3399 |
| 2903 3395 | fc6b | 0500-05ff | 3395 | 3 | as 2903 3389 | redragon-2903-3395 |
| 2935 3395 | fc71 | 0200-02ff | 3395 | 0 | as 2903 3389 | redragon-2935-3395 |
| 2928 | fc6e | 0200-02ff | 3327 | 4 | as 2903-1 | redragon-2928 |
| 2931-A V1 | fc70 | 0100-01ff | 3327 | 4 | as 2903-1 | redragon-2931-a-v1 |
| TITANOBOA2/3/4 | fc42 | 0001-02ff / 0300-03ff / 0400-04ff | 3360 / 3333 / 3389 | 3 | L0 R1 M2 Alt3 Ctrl4 Shift5 Fire6 DPI+7 DPI-8 LED9 | - (three extra keys, no shell) |
| MAMMOTH | fc56 | 0100-01ff | 3327 | 0 | L0 R1 M2 Alt3 Ctrl4 Shift5 Fire6 DPI+7 DPI-8 | - (same) |
| M912-RGB, 2805-P3333 | fc58 | 0200-02ff / 0500-05ff | 3327 / 3333 | 3 | L0 R1 M2 Fire3 Alt4 Ctrl5 Shift6 DPI+7 DPI-8 | - (same) |
| 2805 | fc58 | 0300-03ff | 3335 | 3 | as M912-RGB | - (sensor) |
| SAMSARA2 | fc3f | any | 3327 | 3 | L0 R1 M2 Fire3 Vol+4 Vol-5 DPI+6 DPI-7 Alt8 Ctrl9 Shift10 Fwd11 Back12 | - (layout) |
| INSPIRIT2 | fc3c | 0600-06ff | 3327 | 3 | L0 R1 M2 Fwd3 Back4 DPI+5 DPI-6 Fire7 | - (layout) |
| PHOENIX | fc2f | any | 3325 | 3 | L0 R1 M2 Fwd3 Back4 Fwd5 Back6 DPI+7 DPI-8 LED9 | - (four thumb keys) |
| 2722 3327 | fc39 | 0700-07ff | 3327 | 3 | as M715 plus Profile8 | - (layout) |
| 2913-A | fc6d | 0100-01ff | 3327 | 3 | as M716, 8 keys 8-15 | - (8-key panel) |
| 2713 3325 | fc6f | 0100-01ff | 3325 | 2 | L0 R1 M2 Fwd3 Back4 DPI5 LED6 | - (three profiles, four stages) |
| GRIFFIN | fc38 | any | 3212 | 3 | L0 R1 M2 Fwd3 Back4 DPI5 LED7 | - (sensor) |
| M721-PRO | fc5c | 0001-01ff | 3335 | 3 | as RANGER | - (sensor) |
| M721-RGB2, 2761-F | fc5c / fc49 | 0600-06ff / 0400-04ff | 3104 | 3 / 2 | as RANGER | - (sensor) |
| 2850 | fc61 | any | 3104 | 0 | L0 R1 M2 Fire3 Fwd4 Back5 DPI+6 DPI-7 LED8 | - (sensor, lighting) |
| 2825-A | fc66 | 0100-01ff | 3104 | 0 | (no DefaultProfile.prof) | - |

Display names: RDCfg's own names, with Redragon's retail numbers where the
name is the product (Impact M908, Invader M719, Cobra M711, Legend M990,
Ranger M910, and the M7xx/M8xx/M9xx names RDCfg carries).

## Reproducing

    python3 tools/rdcfg_trace.py models app/RDCfg.exe "app/REDRAGON Gaming Mouse" \
        "userappdata/REDRAGON Gaming Mouse/Config.ini" > models.json
    python3 tools/rdcfg_trace.py sensors app/RDCfg.exe > sensors.json
