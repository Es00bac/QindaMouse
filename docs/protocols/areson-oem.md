# Areson OEM tool family ("OemDrv.exe")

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

The driver writes only polling, keys/definitions/macros, DPI records, stage
colours, the stage count and the current stage; it never writes the other
records. The tool hides the lighting page when both
ShowMainEffect and ShowLogoEffect are 0 (`0x43cdb0`), as for the Aria XD7,
so its spec has no lighting zone.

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
the stage's raw DPI byte in d1 (truncated to 8 bits); the driver does not
offer it and keeps such records as read. Macros use the Venus Pro slot
layout; the converter `0x411310` also has an extra event kind (status byte 05)
and no 3 ms minimum delay; the driver writes Venus Pro macros, which
the build reads the same way.

### Status and other commands

- `04` status: data[0] battery percent (0-100), data[1] charging
  (`0x4520d0`, "GetPower: nPower, bCharging").
- `0e` get current profile, `10 … 01 n` set current profile (`0x451330`,
  `0x4514d0`), `0f` link state (`0x451fd0`): not used by the driver, which
  configures whatever profile is active.

## Sources

- `config` the tools' `Cfg.ini` and `text.xml` under
  `~/work_SPaC3/QindaMouse-vendor/{redragon-m913,fantech-aria-xd7}/unpacked/`
  and `UtechSmart/Venus wireless/`.
- `binary` addresses refer to the image base 0x400000 of each `OemDrv.exe`
  (Venus Pro 28bab71d…, M913 670711b3…, XD7 3c8aabea…), decompiled with Ghidra
  12.1 headless; function pairing by normalised decompiled bodies.
- `capture` `usbcap/*.pcapng` string descriptors for the Venus Pro.
