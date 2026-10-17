# Sinowealth OEM protocol ("Combo-8948" tools)

Family id `sinowealth`, driver `qindamouse/drivers/sinowealth.py`. Decoded from
two builds of Beiying's OemDrv tool, whose device class is `CDrv8948`:

| Model | USB id | Tool | Sensor (settings byte 1) |
|---|---|---|---|
| Glorious Model O / O- (wired, v1) | `258a:0036` | `OemDrv.exe` 1.0.0.6 (software 1.0.9, PDB `...\Combo-8948\川东\ModelO\...`) | `06` PMW3360 |
| Trust GXT 970 Morfix | `145f:02b9` | `Trust GXT 970.exe` 1.0.0.7 (PDB `...\Combo-8948\v105\...`) | `0b` PMW3325 or `0e` PMW3327 |

Both tools load `Lowerdev.dll` (identical builds) and run the same `CDrv8948`
code paths (`Cfg.ini [OPT] MsFw=0x002`). The Glorious firmware updater names
the MCU (Sinowealth `SH68F073`, tool `SH25F273_MP_TOOL`). The OemDrv tool
shell is the one the Areson tools use, but the protocol shares nothing with
the Areson EEPROM protocol (`docs/protocols/areson-oem.md`).

Evidence is cited as `binary <build> 0xADDR` (MO = Model O `OemDrv.exe`,
GXT = `Trust GXT 970.exe`) and `config <file>`.

## Transport

The configuration collection is usage page `0xff00`, usage `0x0001`. The tool
opens two handles on it and tells them apart by feature report length
(`Lowerdev.dll OpenHidDevice` compares `HIDP_CAPS.UsagePage/Usage`; the
callbacks check the length): binary MO 0x412f60, 0x412f80.

| Report | Length (with id) | Use |
|---|---|---|
| `05` | 6 | short commands (set feature) and their answers (get feature) |
| `04` | 520 (`0x208`) | data blocks (set feature to write, get feature to read) |

On Linux both reports must be reachable on the matched hidraw node; the
driver refuses a node whose report descriptor lacks either id. No report in
this protocol carries a checksum. Set-feature success is the only
acknowledgement. Retries in the tool: three attempts, 200 ms apart.

### Short commands (report 05)

`[05, cmd, a, b, c, d]`; an answer is read with get-feature 05 after a pause
(MO: 40 ms, `CDrv8948` field 0x40 = 0x28; GXT: 20 ms, field 0x4c = 0x14 or
`[MS] WaitTm`). The answer is `[05, cmd, v0, v1, v2, v3]`.

| Command | Bytes | Answer / effect | Evidence |
|---|---|---|---|
| Product signature | `05 01 00 00 00 00` | `v0..v3`; MO compares them with `[MS] PSD=0x56,0x31,0x30,0x33` ("V103") and refuses a mismatch | binary MO 0x413050, GXT 0x413690 |
| Get mode | `05 02 00 00 00 00` | `v0` = key mode 1-3 | binary MO 0x413d90 |
| Set mode | `05 02 nn 00 00 00` | `nn` = mode + 1 | binary MO 0x413e00 |
| Read settings | `05 11 00 00 00 00` | then get-feature 04 (`21`/`31` for modes 2/3) | binary MO 0x413e50, GXT 0x4137d0 |
| Debounce | `05 1a nn 00 00 00` | set; MO also reads it back with `05 1a 00..` | binary MO 0x417730, GXT 0x417b5e |
| Lift-off distance | `05 1b nn 00 00 00` | set (`[MS] LODType=1` builds only) | binary GXT 0x417d78 |

### Data blocks (report 04)

`[04, cmd, len_hi, len_lo, 00, 00, 00, 00, payload...]`, zero padded to 520
bytes. Reads return the same layout; the tool copies the bytes from offset 8.

| Block | Header | Payload | Evidence |
|---|---|---|---|
| Settings, mode 1 | `04 11 00 7b 00 00 00 00` | `0x8c` bytes of the settings block (the length field says the firmware keeps `0x7b`) | binary MO 0x413f10, GXT 0x413890 |
| Button table, mode 1 | `04 12 00 50 00 00 00 00` | 20 records of 4 bytes | binary MO 0x413fc0, GXT 0x413940 |
| Macro buffer | `04 30 02 00 00 00 00 00` | buffer id (1-10; "bullet" macros 11+), then `0x1fe` bytes | binary MO 0x414060, GXT 0x4139f0 |
| Recoil ("gun") data | `04 32 00 25 00 00 00 00` | PUBG feature of the tool; not used | binary GXT 0x417710 |

Modes 2 and 3 use `21/22` and `31/32`. `[SENSOR_n] MDNUM=3` means one key
mode (`MDNUM` 3/6/9 = 1/2/3 modes: sensor-section parser binary MO 0x473f60,
GXT 0x474330), so both mice have a single profile and only `11`/`12` are
used.

## Reading state

The vendor tool reads only the product signature (when `PSD` is configured),
the key mode, the debounce value (MO) and the settings block (binary MO
0x413050). It never reads the button table or the macro buffers back: it
keeps its own copy in `pro.dct`. QindaMouse therefore reads the settings block
and reports every button as Factory default and no macros.

## Settings block

Offsets into the payload (report byte 8 onward):

| Offset | Meaning | Evidence |
|---|---|---|
| `00` | `0x64`; the tool refuses a block without it ("Get general data 0x64!=General_Data[0]") | binary MO 0x413050, 0x4158f0 |
| `01` | sensor code, low 6 bits (`06` PMW3360, `0b` PMW3325, `0e` PMW3327, ...) | binary GXT 0x470290, MO 0x4700a0 |
| `02` | low nibble polling: `1` 125, `2` 250, `3` 500, `4` 1000 Hz; bit 7 per-axis DPI records | binary MO 0x4158f0 |
| `03` | low nibble enabled stage count; high nibble current stage, counted among enabled stages from 1 | binary MO 0x4158f0, 0x413050 |
| `04` | disabled-stage mask, bit n = slot n | binary MO 0x4158f0 |
| `05-14` | eight DPI records: one raw byte per slot (`05-0c`, the rest zero) or X,Y pairs when bit 7 of `02` is set | binary MO 0x4158f0 |
| `15-2c` | eight stage colours, R,G,B | binary MO 0x4158f0, GXT 0x415410 (`DPIRGBIndex`, default 0,1,2) |
| `2d` | selected lighting effect code | binary MO 0x415e70, GXT 0x415b50 |
| `2e`, `2f` | effect 1: `brightness<<4 \| speed`; direction flag | same |
| `30-33` | effect 2: brightness in the high nibble (low nibble kept); one colour | same |
| `34-4a` | effect 3: `brightness<<4 \| speed`, colour count, up to seven colours | same |
| `4b`, `4c` | effects 4 and 5: `brightness<<4 \| speed` | same |
| `4d-65` | effect 6: brightness nibble, eight colours (`ColorfulSteadyIndex` order) | same |
| `6c-72` | effect 7: `brightness<<4 \| speed`, two colours | same |
| `73`, `74` | effects 8 and 9: `brightness<<4 \| speed` | same |
| `75-78` | effect 10: speed in the low nibble; one colour (MO build) | binary MO 0x415e70 |
| `79` | lift-off distance level (written from the tool's LOD control) | binary MO 0x417730 |
| `7a` | `0`, or the tool's `LedOffVal` when the selected effect is `0` (MO default 3, GXT `Cfg.ini` 0) | binary MO 0x415e70, GXT 0x415b50 |

Effect colours are stored in `[MS] RGBIndex` order: MO `RGBIndex=0,2,1`
stores R,B,G; GXT has none (R,G,B). The nibble roles come from the tool's
effect options (`LedOpt` fields 2/3 = speed/brightness shown, and the fill
writing only the high nibble for the one-colour static effect and only the
low nibble for effect 10); their scales are not decoded, so QindaMouse keeps
both nibbles as read.

Effect codes and the tools' names (`LedOpt1-9` in MO's `Cfg.ini` and
`[MS]` loader binary MO 0x474a90; the `tc_ms_led` texts; the GXT build's
built-in effect list for `MsFw` 2, codes 1-9 then 10 and 0, in its `[MS]`
loader binary GXT 0x4751e0):

| Code | Glorious name | Trust name | QindaMouse |
|---|---|---|---|
| `0` | LED OFF | LED OFF | off |
| `1` | Glorious Mode | Rainbow wave | cycle |
| `2` | Single Color | Static | steady (colour at `31`) |
| `3` | Breathing (7 colours) | Breathing | GXT breathing: colour list of one at `35-38` |
| `4` | Tail | Tail | custom |
| `5` | Seamless Breathing (RGB) | Neon | neon |
| `6` | not offered | Rainbow (eight colours; `Cfg.ini LedOpt6` replaces this entry) | custom |
| `7` | Rave (2 colours) | Flicker | custom |
| `8` | not offered | Random | custom |
| `9` | Wave | Wave | wave |
| `10` | Breathing (Single Color) | listed with `ShowReaction=1`, name not resolved | MO breathing (colour at `76`) |

An effect without a QindaMouse mode reads as `custom` and stays as read.

### DPI tables

DPI values are table indexes, not formulas:

* MO: `[SENSOR_1] DPISET` 400-12000 in 100s = `DPIHW` 3-119 (config `Cfg.ini`).
* GXT PMW3325: `DPISET` 200-5000 in 100s and 5500-10000 in 500s = `DPIHW` 1-59
  (config `Cfg.ini`; the same as the tool's built-in list).
* GXT PMW3327: built-in list 200-6200 in 100s, 6500-12000 in 500s, 12400 =
  raw 1-74 (binary GXT 0x46dc50; a list without `DPIHW` gets raw = index + 1).

The driver snaps a requested value to the nearest table entry.

## Button table

20 records, slot n at bytes `4(n-1)..4(n-1)+3`; unused slots hold `50 01 00 00`
(binary MO 0x415650). Records from the tools' converter (binary MO 0x4147c0,
GXT 0x414180):

| Record | Meaning |
|---|---|
| `11 mm 00 00` | mouse button, mask `01` left, `02` right, `04` middle, `08` back, `10` forward |
| `31 01 32 02`, `31 01 32 03` | double / triple click (left, 50 ms) |
| `31 mm ii cc` | fire: mouse mask, interval, loop count (`32 kk ii cc` key, `33 mm ii cc` modifier) |
| `12 01 00 00`, `12 ff 00 00` | wheel up / down |
| `13 ff 00 00`, `13 01 00 00` | scroll left / right (GXT build only) |
| `21 mm kk k2` | keyboard: modifier byte (HID bits), usage, second usage |
| `22 b1 b2 b3` | media bitmap (binary MO 0x4145e0): b1 `01` B5, `02` B6, `04` B7, `08` CD, `10` E2, `40` E9, `80` EA; b2 `01` 183, `02` 194, `10` 18A, `20` 192; b3 `01` 221, `02` 223, `04` 224, `08` 225, `10` 226, `20` 227, `40` 22A |
| `41 00`, `41 01`, `41 02` | DPI cycle, up, down |
| `42 rr` | DPI lock at raw value `rr` (`DPILK` table) |
| `50 01` | no function; `50 02` lighting on/off; `50 04` polling rate switch; `50 06/07/08/09` other tool functions |
| `70 id mm cc` | macro buffer `id`; mode `01` repeat `cc` times, `02` toggle, `04` while held |
| `60 id+80 mm cc` | "bullet" macro |

Factory tables from `Cfg.ini` (`Kn_1 = type, code, param, slot`, `KM/2` keys):

* MO: slots 1-6 = left, right, middle, back (`0x15`), forward (`0x14`), DPI cycle.
* GXT: slots 1-5 = left, right, middle, DPI+, DPI-; side keys S1-S9 = keys
  1-9 in slots 14, 7, 8, 6, 13, 12, 9, 10, 11.

## Macro buffers

`0x1fe` bytes: event count (big-endian 16-bit), then three bytes per event
(binary MO 0x414e80):

```text
[class << 4 | delay >> 8 & 0x0f | 0x80 if pressed, delay & 0xff (0 -> 1), code]
class 1 mouse (mask), 5 key (HID usage), 6 modifier (1 Ctrl, 2 Shift, 4 Alt, 8 GUI;
right-hand keys collapse to these), 2/3/4 pointer and wheel movement
```

At most 168 events (the encoder stops at offset `0x1fa`); a delay is the
pause after its event, up to 4095 ms. Example, Ctrl+A with a 300 ms hold:
`00 04  e0 14 01  d0 1e 04  51 2c 04  60 03 01`.

## Write order and timing

The tool writes macro buffers, the button table, then reads the settings
block, edits it and writes it back (binary GXT 0x417710; MO 0x417730 reads
first). Pauses after each write: MO 22 ms (20 after settings), GXT 38 ms
(`WaitTm`, default `0x26`). The driver uses the same order and gaps and
changes only the settings bytes of what was edited.

## Do not send

* `05 45 45 45 45 ee` (report 05 filled with `0x45`, byte 5 `0xee`): the
  Glorious updater's switch to its update mode (binary `Glorious Model O and
  O minus FM 1-0-9 UPDATE.exe` 0x492eb3, sent at 0x492eca).
* Anything to `0603:1021`: the updater's target in update mode, usage page
  `0xff00` with `0x802`-byte feature reports (same binary 0x48cb36).
* The recoil ("gun") block `04 32 ...` and the tool's reset path, which
  rewrites every mode with defaults.

## Unknowns

* The scales of the brightness and speed nibbles.
* Settings bytes `66-6b`, `7b-8b` (sent, beyond the stored length).
* Whether a Linux node exposes both reports: the vendor sees two collections
  with the same usage; the report descriptor is not in the vendor files.
* The Model O's pre-1.0.9 PID (the README says it changed; the tool also
  accepts `258a:1007` and `258a:0028`, compiled in, binary MO 0x413050).

## Candidate Windows audit and verification

The two specs now record the Windows controls described by the host
configuration sources above. This is a static audit: no native execution
trace of these builders has been committed. Every hardware write remains
unavailable through `driver.write_verification`, even after experimental
opt-in. Reading and demo inspection remain available. Support stays decoded.

The unavailable Windows controls include key chords, repeats targeting a
key or a non-left button, DPI lock, debounce, lift-off distance, brightness,
speed, effect direction/palettes, the additional Tail/Rave effects and
restore defaults. The Trust audit also records Random lighting and its
host-tool recoil function; neither is implemented. The Model O firmware
update remains an explicit unsupported gap, based only on the historical
package/documentation identification already recorded above; update paths
are not examined as part of this continuation.

Although the existing candidate can construct button/macro packets, the
mouse does not expose their prior contents to the vendor's reader.
`backup()` therefore cannot promise to undo replacement of those tables.
The blocked write status also prevents that incomplete rollback from being
presented as a complete backup. Resolving this needs an independently
established readable or owner-supplied initial state and an explicit,
source-backed replacement path. It cannot be solved by a guessed read
command or by treating Factory default as a decoded record.

| Fact/path | Vendor host evidence | Offline check | Status |
|---|---|---|---|
| Report IDs, sizes and settings header | MO `0x412f60`, `0x412f80`, `0x413f10` | `test_driver_sinowealth.ReadTests`, literal settings report | static |
| Settings offsets, DPI tables and colours | MO `0x4158f0`, both `Cfg.ini` files; GXT `0x46dc50` | DPI/per-axis/stage-colour vectors and sensor tests | static |
| Button table and encodings | MO `0x413fc0`, `0x4147c0`; GXT `0x414180` | Literal full-table vectors | static, prior contents unreadable |
| Macro buffer and event encoding | MO `0x414060`, `0x414e80` | Literal macro vectors | static, prior contents unreadable |
| Lighting effect fields and colour order | MO `0x415e70`; GXT `0x415b50`; `Cfg.ini` | Lighting vectors, unknown settings retained | static; unimplemented controls stay gaps |
| Polling/settings transaction | MO `0x417730`; GXT `0x417710` | Existing candidate write-order/timing tests | static; complete independent execution pending |
| Debounce/LOD controls | MO `0x417730`; GXT `0x417b5e`, `0x417d78` | No implemented setting or trace | gap |

Evidence exports belong under
`/mnt/storage/qindamouse-re/evidence/sinowealth/` on qinda. The literal
expected bytes in the tests are static vectors, not vendor execution
fixtures. No claim of complete Windows parity or verified hardware writes
is made.
