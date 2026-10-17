# Areson OEM tool family ("OemDrv.exe")

## Configuration policy correction — 2026-10-17

The user's project-wide clarification supersedes the older audit restrictions
below: physical-device testing is never required. Vendor host code, captures
and focused offline comparisons establish the protocol. Missing complete
native trace coverage no longer blocks Venus Pro, M913 or XD7 configuration.
The shared Venus/M913 IDs retain the established Venus matching behavior;
they do not revoke the original Venus project's verified configuration paths.
Source-derived unknown encodings and unsupported raw restore remain refused
for their concrete protocol limitations. Other families follow the same rule.

## Historical audit checkpoint — 2026-10-17

This section supersedes conflicting candidate descriptions below. Further
documentation cleanup and independent re-review remain pending; the session
was curtailed to conserve the user's weekly quota.

- All three real specifications, including Venus Pro, now block hardware
  writes through `driver.write_verification`. M913 shares Venus USB IDs, so
  the Venus route must also enforce the unresolved proof restrictions.
- Real multi-profile read/backup inspects only the active profile, marks
  unread profiles, and never selects another profile without write
  authorization. Raw restore is unavailable. Synthetic selector tests are
  robustness checks only.
- Macro writes must use the slot corresponding to the physical button,
  within its profile. Unsupported event records remain opaque. Older Venus
  and M913 macro delays have a 3 ms minimum; XD7 permits zero.
- XD7 candidate DPI writes use the individual four-byte stage path at
  `0x451db7`, preserving physical slots and requiring an enabled prefix.
  The bulk examples below describe an alternative vendor path and do not
  establish candidate transaction parity. Older sensor tables are selected
  from the device revision; unsupported revisions and invalid DPI records
  are refused.
- XD7 indicator-off writes exactly `00 55` and preserves the remaining
  bytes. Native fixtures prove this two-byte field and one six-byte
  brightness field only; they do not prove complete HID transactions.
  Venus/M913 brightness uses the vendor's ten-entry lookup table.
- Negative acknowledgements are rejected. XD7 CID/MID is checked before
  the driver-active notification. The conservative response deadlines are
  2200 ms for Venus and 1200 ms for M913/XD7, not exact vendor timing.
- M913 factory data is unavailable rather than borrowed from Venus.
  Factory-field reapplication does not establish complete Windows reset
  behavior. Command 09 remains excluded.

The initial independent findings are retained in
`docs/verification/areson-astra-initial.json`. The fixes need a second
independent review and a final full-suite run before integration.

Several brands ship one generic Windows configuration tool, `OemDrv.exe`
(MFC, static, skins and a plain `Cfg.ini`), rebuilt per customer. The PDB
paths name the customer branches; they drive two unrelated protocols:

| Build | PDB | HID layer | Protocol | Models |
|---|---|---|---|---|
| UtechSmart Venus Pro | `d:\OEM\JM\Wireless\v30` | `Lowerdev.dll` 7c90f447… | Areson 17-byte EEPROM (`PROTOCOL.md`) | 25a7:fa07/fa08 |
| Redragon M913 | `d:\OEM\JM\REDDARGON` | the same `Lowerdev.dll` | the same | 25a7:fa07/fa08 |
| Fantech Aria XD7 | `d:\OEM\JM\高端版\v10` ("high-end") | HID.DLL in the exe | Areson, extended (below) | 25a7:fa7b/fa7c |
| Trust GXT 970 | `d:\OEM\Beiying\Src\Combo-8948\v105` | `Lowerdev.dll` f565b735… | Sinowealth (`sinowealth.md`) | 145f:02b9 |
| Glorious Model O / O- v1 | `d:\OEM\Beiying\Exe\Combo-8948\…\ModelO` | the same | Sinowealth | 258a:0036 (0027 before FW 1.0.9) |

The "JM" builds are the Areson family and run on `qindamouse/drivers/areson.py`;
this document covers them. The "Beiying Combo-8948" builds (class `CDrv8948`,
report IDs 4 and 5) are a different protocol in `sinowealth.md`.

Not this shell: the Alcatroz X-Craft Pro tool (`x_craft_pro.exe`, PDB
`…\Release\X-CRAFT PRO.pdb`, 18f8:1086/0fc0) has no `Cfg.ini`, `Lowerdev.dll`,
MenuEx/InitSetup or any OemDrv string (`WriteEEPROM`, `SendCMD`,
`keyinfo_to_hardware_code`, `GetComboKeyData`); it is a separate tool with its
own `config.ini` and skin files. **config, binary strings**

## Shared protocol

Framing, commands, checksums and the EEPROM map are the Areson part of
`PROTOCOL.md` (17-byte feature report 08 on usage page 0xff02, answers as
input report 09 on 0xff01, `sum(report) & 0xff == 0x55`, commands 01
challenge, 02 driver state, 03 ready, 04 status, 07 write, 08 read). Every
JM build sends writes through the same `WriteEEPROM` routine (07, big-endian
address, length, at most 10 data bytes per report) and reads through
`ReadEEPROM` (08). **binary** Venus `0x440120`/`0x4403d0`, M913
`0x4404d0`/`0x4407f0`, XD7 `0x4515b0`/`0x451910`

Do not send: **09 factory reset** (erases settings and macros; Venus
`0x40b190` flag 0x100 → `SendCMD(9)`, XD7 `0x412309` `mov ebx,9`). No JM build
has a firmware-update protocol: their "firmware update" entry only opens a web
page (`ShowFWUpdate`, `ShellExecuteW`; Venus `0x401ab0`). No bootloader id
appears in their files.

## Redragon M913 (Impact Elite)

Same firmware interface as the Venus Pro, so the M913 spec uses the Venus
Pro's driver data unchanged.

- `Lowerdev.dll`, `MenuEx.dll`, `InitSetup.dll` are byte-identical to the
  Venus Pro's. **binary sha256**
- The protocol functions of the M913 `OemDrv.exe` decompile to the Venus
  Pro's: `keyinfo_to_hardware_code` (`0x40a1f0` = Venus `0x40a6e0`), the macro
  and key-data converters (`0x40a980`, `0x40a480`), challenge (`0x4400c0`),
  EEPROM-to-RGB (`0x40a0c0`). Apply `0x40acc0` writes the same addresses and
  lengths as Venus `0x40b190`: polling 0x00/2, stage count 0x02/2, DPI
  0x0c (8-byte chunks), DPI colours 0x2c, DPI effect 0x4c/6, logo 0x54/8,
  logo off 0x58/2, speed 0x5c/2, keys 0x60, main LED 0xa0/7. Read `0x409950`
  reads 0x00-0x9f, 0x100-0x2ff and the macro names like Venus `0x409dd0`.
  Differences are retries on failed requests (`nRetry`), UI text, and an
  extra DPI table for a sensor id 0x4090 that its `Cfg.ini` never selects;
  the bcdDevice sensor choice (`0x43faa9`) is the Venus one. **binary**
- `Cfg.ini`: the same K tuples per hardware index as the Venus Pro (only the
  UI order of K13-K16 differs: left, right, wheel, fire), the same
  [SENSOR_2] 0x3335 defaults 1000/2000/4000/8000/16000, DR=0x125,
  ShowLogoEffect=1, ShowMainEffect=0, ShowProSw=0. **config**
- Layout (`skins/mouse_nr.png` with `Mark13..16`): 12-key side grid, left
  (13), right (14), wheel (15) and the narrow key on the left button's outer
  edge (16, hardware index 11, the Venus Pro's fire key). The two keys behind
  the wheel are not in the key table. **config**

Telling it apart from a Venus Pro: not possible from the vendor files. Both
tools have `MatchStr = 0` and no `USBString` key (the loader reads both,
Venus `0x43aaa0`), so the vendor tool never compares product strings; no
product string exists in any M913 file. The Venus Pro's captured strings are
the controller's generic ones (manufacturer "Compx", "2.4G Wireless
Receiver", "2.4G Dual Mode Mouse"; `usbcap/*.pcapng`). The M913 spec
therefore lists no USB ids: a connected M913 is driven through the Venus Pro
spec. `UsbMatch.product` exists for this case; once an owner reports the
M913's product string, adding it to 25a7:fa07/fa08 entries makes the M913
spec outrank the Venus Pro's.

## High-end build (Fantech Aria XD7)

Same framing, commands, record formats and key, definition and macro areas.
The differences, all switched on by spec `driver` data in `areson.py`:

### Startup and identification (`identify`)

Psd_Thread (`0x40d950`) after `FindDev` (`0x40deb0`):

1. `03` ready; the answer's data[0] is 1 when the mouse is connected
   (GetConnectStatus `0x450b90`).
2. `01` with **length 8**: four random bytes 1-100, four zero bytes
   (`0x450cd0`):

       08 01 00 00 00 08 r0 r1 r2 r3 00 00 00 00 00 00 cs

   The answer's data bytes 4 and 5 are the model's CID and MID (Aria XD7:
   04 03, `Cfg.ini [DEV_1] CID/MID`). The tool does not check the challenge
   transform. A mouse with other ids is refused ("unsupport dev").
3. `02 01` driver active (TellDrvStatus, `0x451270`), as on the Venus Pro.

The tool keeps one `[DEV_n]` section per model behind the same PIDs and picks
it by CID/MID, so other JM high-end models can share 25a7:fa7b/fa7c.

### Settings block

Read `0x40fdc0` reads 0x00-0xbd (19 reads of 10 bytes), the definitions and
the macro names. Two-byte records are `[value, 0x55 - value]`:

| Address | Record | Writer (apply `0x411640` flag) |
|---:|---|---|
| 0x00 | polling code (01/02/04/08 = 1000/500/250/125 Hz) | 0x20, `0x451f70` |
| 0x02 | enabled stage count 1-8 | 0x80 |
| 0x04 | current DPI stage (0-based) | 0x10 |
| 0x0a | lift-off distance | 0x200 |
| 0x0c | 8 DPI records `[x, y, flags, chk]` | 0x04, `0x451ba0` |
| 0x2c | 8 stage colours `[r, g, b, chk]` | 0x40, `0x451a80` |
| 0x4c | DPI LED effect (6 bytes) | LED 0x04 |
| 0x54 | logo effect (10 bytes; off: 0x58) | LED 0x01 |
| 0x60 | 16 key records | 0x01 |
| 0xa0 | main LED (7 bytes) | LED 0x02 |
| 0xa9 | debounce | 0x1000 |
| 0xab | an on/off option (read as a flag) | 0x2000 |
| 0xad | sleep time / 10 | 0x4000 |
| 0xaf | angle snapping ("FixLine") | 0x400 |
| 0xb1 | ripple control | 0x800 |
| 0xb3 | light off while moving | 0x10000 |
| 0xb5, 0xb7 | two more option records | 0x40000, 0x20000 |

The candidate also models the per-profile LOD, angle snapping, ripple
control, debounce, motion sync and sleep settings. Each stores a checked
two-byte record at its spec's `setting.driver.address`, in the apply
function's flag order (`0x411640`). Undecoded option records are not offered.
The tool hides its main/logo lighting page when both ShowMainEffect and
ShowLogoEffect are 0 (`0x43cdb0`), as on the Aria XD7; its separate DPI
indicator remains configurable.

The DPI indicator at `0x4c` stores `[mode, check, brightness, check, speed,
check]`. The high-end apply's LED flag 4 writes it; modes off/steady/breathing
come from combo items at `0x4384c3..0x438595`. Brightness is selected from
the ten-value table at `0x5de578` (10%, 20%, ... 100% in the QindaMouse UI,
not measured light output); speed uses the vendor's raw levels 1..5.
An unknown record remains unchanged. All these new write paths remain
unavailable pending independent reference execution.

### DPI records (`dpi_step`)

For sensor 0x3395 (encoder `0x40d1c0`, decoder `0x40d590`, table builder
`0x40ca90`): `raw = dpi / 50 - 1` (50-26000 in steps of 50; Sensor3395Max
in Cfg.ini caps it); above 26000 a doubling flag would select 100-DPI
units. Record:

    [x & 0xff, y & 0xff, (x >> 8) << 2 | (y >> 8) << 6 | doubling, chk]

with the doubling flag in bits 0 and 4. The reader (`0x40fdc0`) takes X bits
8-9 from flag bits 2-3, Y bits 8-9 from bits 6-7 and doubling from bit 4.
Examples: 400 → `07 07 00 47`, 1600 → `1f 1f 00 17`, 26000 → `07 07 88 bf`.

Quirk: the tool's all-stages writer (`0x451c6f`) puts the X high bits in
flag bits 0-1 instead of 2-3 (no `add dl,dl`); its single-stage writer
(`0x451db7`) and its reader use bits 2-3. The driver follows the reader. The
two differ only above 12800 DPI.

The tool writes all stage records in one `WriteEEPROM` with 8-byte chunks
(two records per report), then the colours, the count and the current
stage. Example, stages 400/26000/1600 with stage 2 recoloured to 01 02 03 and
stage 3 current:

    08 07 00 00 0c 08 07 07 00 47 07 07 88 bf 00 00 cs
    08 07 00 00 14 04 1f 1f 00 17 00 00 00 00 00 00 cs
    08 07 00 00 30 04 01 02 03 4f 00 00 00 00 00 00 cs
    08 07 00 00 02 02 03 52 00 00 00 00 00 00 00 00 cs
    08 07 00 00 04 02 02 53 00 00 00 00 00 00 00 00 cs

### Keys, definitions, macros

Key records at `0x60 + 4 * index` and definitions at `0x100 + 0x20 * index`
use the Venus Pro formats (key-data converter `0x410de0`); the matrix index
is `Cfg.ini K` field 4 minus 1. Aria XD7: left 0, right 1, wheel 2, back 3,
forward 4, DPI 5 (`K1_1..K6_1`; K7-K10 are unused slots written disabled).
The converter `0x410b40` adds UI code 0xa6 "DPI Lock" → record type 0x0a with
the stage's raw DPI byte in d1 (truncated to 8 bits); the candidate limits
this action to 50..12800 DPI to avoid wrapping that byte. Macros use the Venus Pro slot
layout; the converter `0x411310` also has an extra event kind (status byte 05)
and no 3 ms minimum delay; the driver writes Venus Pro macros, which
the build reads the same way.

### Status and other commands

- `04` status: data[0] battery percent (0-100), data[1] charging
  (`0x4520d0`, "GetPower: nPower, bCharging").
- `0e` get current profile, `10 … 01 n` set current profile (`0x451330`,
  `0x4514d0`): the candidate reads the four profiles selected by the model's
  configuration data. EEPROM addresses expose only the active profile;
  reading another profile temporarily selects it. The original selection
  is restored in `finally`, including a failed first read or a lost selector
  acknowledgement. A partial failed write also attempts to restore it.
- `0f` link state (`0x451fd0`) is not used.

Each profile has 16 macro slots. The library's global slot `16p + s` names
profile `p`'s local slot `s`; a button may play only its own profile's slots.
The backup contains every profile's full `0x0000..0x1aff` image, and its
active selector. Restore validates every profile key and the active index
before sending a request. Invalid, negative, aliased and out-of-range
selectors are refused. The read/backup/write restoration tests inject
failures after profile selection; these are software robustness checks,
not a claim about physical mouse behavior.

## Candidate verification and parity

`parity-small-families` carries the candidate additions. The original
Venus Pro's established captured writes remain available; its unconfirmed
key-combination action remains a Windows gap. M913 and XD7 writes are
unavailable through `driver.write_verification`, including after experimental
opt-in, until their report-builder and complete transport paths have
independent execution evidence. Read-only use, demo inspection and pure
plans remain available. No hardware support level has been promoted.

| Protocol fact/path | Host evidence | Offline check | Status |
|---|---|---|---|
| Framing/checksum/read-write chunks | Venus `0x440120`, `0x4403d0`; XD7 `0x4515b0`, `0x451910` | `test_driver_areson`, literal OEM vectors and historical Venus captures | captured baseline; candidate paths static |
| XD7 challenge/CID/MID | `0x450cd0`, `Cfg.ini [DEV_1]` | OEM startup and wrong-ID refusal tests | static |
| Key/chord/DPI-lock records | XD7 `0x410b40`, `0x410de0`; Venus/M913 addresses above | OEM literal record/definition tests, unknown-record preservation | static |
| DPI and per-axis flag positions | XD7 `0x40d1c0`, `0x40d590`, single-stage writer `0x451db7` | OEM high-DPI vectors | static; all-stage writer discrepancy recorded above |
| Settings/DPI-indicator records | XD7 `0x411640`, `0x5de578`, `0x4384c3` | OEM apply-order and lighting tests | static |
| Profile selectors | XD7 `0x451330`, `0x4514d0` | Selector vectors, read/backup/write failure recovery | static |
| Profile-local macro slots | XD7 converter `0x411310`, Venus slot layout | Cross-profile slot refusal and multi-image backup tests | static |
| Factory defaults | Model `Cfg.ini`, XD7 default initialization `0x44e400` | Factory and read fixtures | static |

Listings for the cited host functions are exported on qinda under
`/mnt/storage/qindamouse-re/evidence/areson/`. Literal fixtures described
as static above are not Ghidra execution traces. Complete Windows parity
is not claimed while proof or alternate paths remain pending.

## Sources

- `config` the tools' `Cfg.ini` and `text.xml` under
  `~/work_SPaC3/QindaMouse-vendor/{redragon-m913,fantech-aria-xd7}/unpacked/`
  and `UtechSmart/Venus wireless/`.
- `binary` addresses refer to the image base 0x400000 of each `OemDrv.exe`
  (Venus Pro 28bab71d…, M913 670711b3…, XD7 3c8aabea…), decompiled with Ghidra
  12.1 headless; function pairing by normalised decompiled bodies.
- `capture` `usbcap/*.pcapng` string descriptors for the Venus Pro.
