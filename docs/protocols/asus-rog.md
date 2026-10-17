# ASUS ROG and TUF mice (USB 0b05)

Decoded from ASUS's own software, without the hardware. Driver:
`qindamouse/drivers/asus_rog.py` (family `asus-rog`). The ROG mice do **not**
share one protocol: the Armoury II modules speak two, and the driver carries
both, chosen per spec by `driver.protocol`. Vendor CIL, native wrappers and
offline byte-reference tests verify the decoded paths. Runtime descriptors
select collection report IDs and lengths; unsupported formats are refused:

| Protocol | Mice (spec ids) |
|---|---|
| `rog64` | Gladius II (`asus-rog-gladius-ii`), Gladius II Origin / COD / PNK LTD (`asus-rog-gladius-ii-origin[-cod/-pnk]`), Gladius II Core, Gladius II Wireless, Pugio, Pugio II, Strix Impact II, Strix Carry, TUF Gaming M3, TUF Gaming M5 |
| `spatha` | Spatha wired (`asus-rog-spatha`, 0b05:181c) and wireless (`asus-rog-spatha-wireless`, 0b05:1824) |

Within `rog64` the command family and many key codes are shared; PNK has a
distinct nine-byte lighting-area format, and what differs is per-model data, kept in each spec's `driver` block:
button codes and reply slots, the performance item numbers, the DPI encoding,
lighting areas and effect codes. See "Mice not added" for the other ROG mice in
the package.

## Sources

ROG Armoury II v3.00.44 (`asus-rog-armoury-ii`, ROG Armoury.exe 3.0.1.6) unless
noted. One .NET module per mouse under `Mouse/<model>/`; the modules keep their
type and method names, so the methods below were read as CIL (REA lists the
managed members; the IL was disassembled and folded into pseudo code with a
small metadata reader, and static tables were recovered by evaluating the
`.cctor`s). Methods are cited as `Class.Method (rva)`.

| File | sha256 | Used for |
|---|---|---|
| `Mouse/ROG Gladius II/GladiusII.dll` | `1a9948028c6d…` | the rog64 reference: `Protocol`, `Define`, `Define/KeyTable`, `Buttons`, `Performance`, `Lighting`, `performance.baml` |
| `Mouse/ROG Pugio/Pugio.dll` | `f10772364063…` | `Protocol.SetProfile` (0x1f66c) names the 50 xx types; right-side codes |
| other `Mouse/*/` modules | | per-model tables (cited in each spec's `sources`) |
| `Protocol/Interrupt/InterruptTransfer.dll` | `e2e091692a31…` | rog64 transport (native, image base 0x10000000) |
| `Mouse/ROG Spatha/SPATHALib.dll` | `3bd333c0c067…` | the whole Spatha protocol (`Functions`, `Lib`, `HIDFunction`, `Properties.Resources._277`) |
| `Mouse/ROG Spatha/Spatha.dll` | `1600d1a3933e…` | Spatha ids, key tables, which record each button uses, UI encodings |

Normal IDs also appear in the modules' Define/DeviceInfo tables. The inherited
rog64 interface-number filters and Spatha usage-page/usage guess were removed;
the source-established selectors are described below. Image-derived citations
were removed. Configuration INIs and omitted-model binaries are not
part of the current review allowlist.

The review evidence is exported on qinda under
`/mnt/storage/qindamouse-re/evidence/asus-rog/`. `INDEX.md` lists each host
module, full SHA256, exported member and RVA. The exports include folded CIL
and the raw IL for protocol classes, plus the vendor's constants, key tables
and UI pages. Update images, bootloaders and updater checks are outside this
work and were not examined in this continuation.

## rog64

### Transport

- The host's `Protocol.LoadDll` selects usage page **0xFF01**, usage 1
  (0xFF13 for Gladius II Wireless cable and Strix Carry receiver).
  `InterruptTransfer.GetHidHandle` (0x10001260) matches VID/PID and usage/page
  from `HidP_GetCaps` (0x100013cc-0x100013de); it does not filter interface 2.
  The specs now follow exactly those selectors.
- `GetHidHandle` reads the first output capability's ReportID (button caps,
  otherwise value caps; 0x10001412-0x1000147f). `InterruptTransfer_Write`
  (0x10001530) prepends that ID to a 64-byte packet in a 65-byte API buffer.
  Its read thread (0x10001600) strips the API ID byte before the module sees
  the payload. The driver derives the 64-byte output and input report IDs
  independently from the runtime HID descriptor, including global Push/Pop
  and padding fields. It refuses ambiguous/non-64-byte layouts rather than
  inheriting report ID zero. Linux unnumbered input supplies the 64-byte body;
  numbered input supplies ID plus body, and is checked before ID removal.
  Output always includes its ID byte (zero for an unnumbered report).
  The new connected native export is `/mnt/storage/qindamouse-re/evidence/asus-rog/completion-static/get-hid-handle.asm.txt`.
- Every request is answered by an input report whose first two bytes repeat the
  request's (`Protocol.InterruptTransfer_Read_CBFunc`, 0x11744, dispatches on
  them). The vendor waits up to 3 s (`TIME_OUT`), polling every 10 ms. Other
  input reports arrive in between and are skipped: `12 01` key states (after
  `51 36`), and on wireless models `12 00 04 xx` battery warnings and `12 08`
  DPI LED notices. The model data explicitly records retry nodes and intervals: Carry 18b4 uses
  500 ms (`P508.Protocol.GetKeyInfo` 0x12648); Pugio II 1908 and Gladius II
  Wireless 18a0 repeat in their 10 ms waiting loops (`GetKeyInfo` 0x24ed4/0x230f0).
  The offline transaction simulator bounds its reads and uses those minimum
  retry intervals. It does not establish the full host scheduler or framing.
  Unspecified/wired nodes do not enable wireless retry. Retries concern only
  GET requests; state-changing packets are never retransmitted by this loop.

### Commands

Packet bytes 0-1 are the command, 2-3 parameters, the rest data; unused bytes
are 0. Values are little-endian.

| Request | Answer / effect | Method (GladiusII.dll) |
|---|---|---|
| `12 00 00 00` | device info: 4-7 version bytes (host `Encoding.Default`; `0195` is a synthetic ASCII example), 8 profile count, 9 effect count, 10 active profile, 11 active DPI preset, 12 current DPI (raw) | `GetDeviceInfo` 0x125a8, `_CBFunc` 0x11f84 |
| `12 03 00 00` | lighting: area n at 4+5n: effect, brightness 0-4, R, G, B (areas 0 logo, 1 wheel, 2 base); 0x14 direction, 0x15 random, 0x16 speed | `GetEffectInfo` 0x12620, 0x12024 |
| `12 04 00 00` | performance: item k as u16 at 4+2k | `GetPerformanceInfo` 0x12710, 0x12274 |
| `12 05 pp 00` | buttons: the code of slot s as u16 at 4+2s; byte 2 echoes the page (pages 0 and 1 on the Pugio II and Chakram) | `GetKeyInfo` 0x12698, 0x12154 |
| `50 02 nn 00` | select profile n; every get and set then applies to it | `ChangeProfile` 0x12b24 |
| `50 03 00 00` | save the active profile to flash | `SaveProfile` 0x12aa8 |
| `51 21 00 00 ss ss tt tt` | bind: button with factory code s now sends code t | `ChangeKey` 0x12b9c |
| `51 28 aa 00 ee bb rr gg bb dd xx sp` | lighting: area a (3 = every area), effect e, brightness b, colour, direction d, random x, speed sp | `SetEffct` 0x129d4 |
| `51 31 kk 00 vv vv` | performance item k = v | `SetPerformance` 0x12800 |

Example: Gladius II, profile 1, back button to the A key, then save:
`00 51 21 00 00 e4 01 04 00 00 ...` and `00 50 03 00 ...` (65-byte writes).

Additional commands used by this branch (same framing):

| Request | Purpose | Host evidence |
|---|---|---|
| `12 06 00 00` | calibration: bytes 4-7 enabled, type, surface, distance; Pugio II has distance alone at byte 4 | each module's `GetCalibrationInfo_CBFunc` |
| `51 35 type 00 surface distance` | user-selected surface/LOD, or manual calibration | `SetCalibration`, `Calibration.SaveChanged` |
| `12 07 00 00` | power and battery; model-specific byte positions in spec | `GetPowerInfo_CBFunc`, `Power.Update` |
| `51 37 00 00 ...` | sleep and battery alert; model-specific payload in spec | `SetPower`, `Power.SaveChanged` |
| `51 36 00 00 01 00` | enable host key-state reports `12 01` | `SetKeyLog(0,1)`, `LoadMacroSetting` |

Manual surface calibration is a gated Device operation; it reads the current
LOD, sends `51 35 01 00 ff distance`, waits up to the vendor's 20 seconds and
saves the profile. Selecting a preset and its LOD is an ordinary setting
change. Factory defaults use the spec's recorded defaults and normal writes.

**Do not send.** Firmware-update/bootloader commands and production or factory
calibration commands are excluded. The vendor's unused factory-profile reset
commands (`50 00`, `50 01`) are also excluded; no code path sends them.

### Buttons

A button is named by its factory code, and `12 05` reports the code each slot
sends now. Codes (`Define/KeyTable` .cctor 0x1cd00, `MOUSE_KEY_CODE`,
`MULTIMEDIA_KEY_CODE`, `KEY_CODE`):

| Code | Meaning |
|---|---|
| 0x0004-0x0065, 0x00e0-0x00e6 | that keyboard usage (the vendor's key table; no Right GUI) |
| 0x00f0 0x00f1 0x00f2 0x00f3 0x00f4 0x00f5 0x00f6 | play/pause, stop, previous, next, mute, volume down, volume up |
| 0x01e1 0x01e2 | back, forward on the right side (Pugio, Pugio II) |
| 0x01e3 | double click |
| 0x01e4 0x01e5 | back, forward |
| 0x01e6 0x01e7 | DPI switch, DPI shift (hold for DPI 2); on the TUF M3 DPI up, DPI down |
| 0x01e8 0x01e9 | wheel up, wheel down |
| 0x01f0 0x01f1 0x01f2 | left, right, middle click |
| 0x01ff | disabled |
| 0x01d0-0x01d3 | Chakram joystick directions |

Key combinations, macros and Windows shortcuts are played by the vendor
software: it binds the button to 0x01ff and watches `12 01` reports
(`Buttons.SaveChanged` 0x3b7c, `Protocol.TriggerButton` 0x11cb8). The mouse
stores single keys only, so specs allow keys without modifiers. Factory codes
come from `Buttons.ResetKeyChange` (0x39c8): writing the button's own code
restores it. Slots per model (`Protocol.GetKeyInfo_CBFunc`):

| Model | Slots 0-10 |
|---|---|
| Gladius II | L R M back fwd DPI DPI-shift up down |
| Gladius II Origin / COD / PNK | L R M back fwd DPI (unused) up down |
| Pugio | L R M back fwd DPI (unused) up down right-back right-fwd |
| Gladius II Core, Wireless, Strix Impact II, Strix Carry, TUF M5 | L R M back fwd DPI up down |
| TUF M3 | L R M back fwd DPI-up DPI-down up down |
| Pugio II | page 0: L R M back fwd DPI up down; page 1: right-back right-fwd |

### Performance

`51 31` items, read back by `12 04` in the same order (`Performance.SaveChanged`,
`LoadDefault`, `DPI_ValueChanged`, `performance.baml` slider ranges):

| Model | Items | DPI value v |
|---|---|---|
| Gladius II, Origin family | 0-1 DPI, 2 polling, 3 response (UI + 2), 4 snap, 5-6 accel/decel | v x 100 + 100, 0-119 |
| Pugio, Strix Carry | same | v x 50 + 50, 0-143 |
| Gladius II Wireless | same, 7 angle tuning | v x 100 + 100, 0-159 |
| TUF M5 | 0-1 DPI, 2 polling, 3 response, 4 snap | v x 100 + 100, 0-61 |
| Gladius II Core | 0-3 DPI, 4 polling, 5 response, 6 snap, 7-8 accel/decel | v x 100 + 200, 0-60 |
| Pugio II | same | v x 100 + 100, 0-159 |
| Strix Impact II | same | v x 100 + 100, 0-61 |
| TUF M3 | 0-3 DPI, 4 polling, 5 response, 6 snap | v x 100 + 200 up to 48 (5000), then 6000, 7000 |

Polling is 0-3 for 125, 250, 500, 1000 Hz on every model. The driver also writes the performance settings declared by each model:
response time (`debounce`), angle snapping, acceleration/deceleration and
signed angle tuning. The response slider is 12-32 ms in steps of 4, encoded
as `(milliseconds - 4) / 4`; the UI uses 0-5 and adds 2 before writing.
DPI presets are fixed in number; which one is active follows the DPI key and is
not written.

### Lighting

`51 28` areas: 0 logo, 1 wheel, 2 base (Strix Impact II: front), 3 every area.
Brightness 0-4 = 0-100 % (`RBtn*Brightness_0..100`). Effect codes
(`Lighting.SetEffect`, `LoadEffectSettings`):

| Models | static | breathing | colour cycle | wave | reactive | comet | battery |
|---|---|---|---|---|---|---|---|
| Gladius II, Origin family, Pugio, Pugio II | 0 | 1 | 2 | 3 | 4 | 5 | 6 (Pugio II) |
| Gladius II Wireless | 0 | 1 | 2 | | 4 | | 6 |
| Gladius II Core, Strix Impact II, TUF M3, TUF M5 | 0 | 1 | 2 | | 3 | | |

Wave and comet are offered only with the sync box ticked, i.e. area 3; before
changing a previous wave/comet effect, including a change to another grouped
effect, the vendor sets area 3 to static at brightness 0
(`Lighting.SetEffect` 0xd1c8) and the driver does the same. Wave speed bytes:
Gladius II and Origin 0x8c/0x64/0x3f, Pugio 0x8c/0x78/0x64, Pugio II 9/7/5
(slow/normal/fast). Colour cycle and wave ignore the colour. The newer modules send the tail fields as 0 when their effect does not use
them. All physical areas are present in each spec: logo, wheel and base or
underglow where the vendor offers them; TUF mice have one area. Wave and
comet use the whole-mouse area 3 and require matching states across zones.
Comet is code 5, with its random byte distinguishing `comet-random` on the
older modules. Pugio II always passes random=false and uses 9/7/5 for wave. Its comet
low/medium/fast values are 0/7/5: the source tests Fast twice and leaves low at
zero (SetEffect 0x1a92c). Random comet is unavailable there. Its key table does not
offer DPI-cycle/shift binding codes, so those bindings remain gaps even though
DPI preset editing is implemented. Battery is code 6. PNK LTD uses 9-byte area records, inserting a two-colour flag before
RGB and a second RGB after it; only breathing accepts the second colour.

The exposed Default/Save handler determines reset bytes. Gladius II/Origin
call LoadDefaultUI then SetEffect: default wave uses medium speed 0x64, not the
standalone LoadDefault helper's 0x00. COD profile 1 is breathing orange ff6900;
PNK profile 1 is two-colour breathing d2482d/788287. Gladius II Wireless
selects cycle red, breathing magenta, reactive red; it has no ordinary
wave/comet branch. Pugio II default comet uses medium 07. `factory_packets`
records these static operands and follows SetEffect's darkening preamble.

Pugio's handler instead invokes LoadDefault directly. Its black wave/cycle
reset operands remain separate custom states because ordinary presets use
fixed colours; its reset bypasses the SetEffect preamble. TUF M5 cycle uses
black. Pugio's raw default DPI 0f/03 means 800/200 DPI with its 50+50 scale.
The literal tests cite these exact UI callchains; no managed execution is
claimed. The TUF M5 ResetKeyChange helper also has an anomalous DPI reset
(test 01e6, write 01e7): ordinary binding evidence uses the key table and
SaveChanged 0x3fd8, not that helper.

### Profiles

Three profiles (one on the TUF M3). Everything applies to the active profile, so
`read` selects each profile in turn with `50 02` and selects the original one
again at the end, as the vendor does when a profile tab is clicked
(`MainPage/<>c__DisplayClass19_0.<ChangeProfile>b__1`); writes select the
profile, send the changes, save with `50 03`, and finish on the active profile.

## spatha

### Transport

- The host configuration path looks for interface 1, top-level collection 3
  (`HIDFunction.ListForHidDevice` 0x257fc: `mi_01&col03`). Linux exposes the
  interface's collections together; the specs select interface 1 and validate
  descriptor feature IDs 0x0c and 0x10, without the inherited unproved usage
  page 0x08/usage 0x4b filter.
- `Functions.HIDSetFeature` (0x1fcc4/0x1fd54) sends nine bytes, waits 30 ms,
  and requests **33 bytes** with GetFeature even for report 0x0c. Its byte-zero
  B0 status is checked as written: `GetFeature` (0x20208, raw IL 0037-0053)
  initializes the requested ID, invokes HidD_GetFeature and returns the buffer
  verbatim. No speculative ID stripping is added to these replies.
- Bare `SetFeature` (0x1fc64) passes API length 0x805 even when its callers
  allocate only 5-7 bytes. That API argument cannot establish defined bytes
  beyond the managed array. Control packets preserve the source operands and
  zero-pad to the actual descriptor feature size; ordinary DB/DE/DF requests
  retain HIDSetFeature's defined nine-byte form. A missing or incompatible
  runtime descriptor refuses the collection before opening it. Offline
  construction without a node uses the source-defined nine-byte fixture.
- GetPowerStatus (0x1fde4) waits 50 ms and requests nine bytes, preserving its
  distinction from ordinary 33-byte status/data requests.
- Status byte0 is B0 when done. The helper repeats command/read up to 50 times;
  the driver tries 10 with bounded failure. Ordinary acknowledgement delay is
  30 ms; profile-register switching uses50 ms, another 50 ms before C4 07 and
  another 50 ms afterward, as ChangeProfile 0x2003c does.
- A Spatha in its bootloader keeps its PID and reports bcdDevice 0xD000
  (`Spatha.DeviceInfo.Query`); the driver refuses such a node.

### Commands

| Command (report 0x0C) | Status / data | Method (SPATHALib.dll) |
|---|---|---|
| `0C DB lo hi` | report 0x10: `B0 lo hi xx` (byte3 unknown) + 20 bytes from address hi:lo | `Lib.LoadDataProgress` 0x25f3c |
| `0C DE lo hi vv` | writes byte v at hi:lo; status B0 | `Lib.WriteData` 0x26814 (command 0x72) |
| `0C DF 19 00` | `B0 C0 19 xx vv`: register 0x19 = profile count (high nibble) and active profile (low) | `Lib.LoadProfileNum` 0x25db0 |
| `0C C4 14 00 02 00` / `0C C4 14 00 01 01` | session mode before / after the vendor loads the profiles (no status read) | `LoadDataProgress` |
| `0C C4 00 00` (twice, 300 ms apart) | apply the written bytes | `Functions.ENSPATHASetting` 0x20160 |
| `0C DE 19 00 6p`, then `0C C4 07 p 00` | select profile p (register 0x19 = 6 profiles, active p) | `Functions.ChangeProfile` 0x2003c |
| `0C C4 08 00 00` / `0C C4 08 02 00` | firmware / receiver version (`B0 55 xx ver`) | `GetFirmwareVer` 0x1fed0, `GetRFFirmwareVer` 0x1ff84 |
| `0C C4 11 00 00` | power: byte 4 battery % (multiple of 5) | `GetPowerStatus` 0x1fde4 |

Read: the vendor brackets 77 address-based DB reads of 20 bytes, starting at
0x0100, with `C4 14 00 02 00` / `C4 14 00 01 01`, then reads register 0x19.
The driver retains that session pair and source-established DB read primitive.
Armoury's extra host-policy initialization constants below 0x0100 and its
profile-DPI clamping are omitted from observation so reads preserve existing
settings. The final chunk reads through 0x0703; only the six requested profile
blocks are returned. Tests verify no DE memory write occurs while loading.

Normal WriteData refreshes NowProfile, writes changed bytes of that selected
profile and calls ENSPATHASetting. The driver now refreshes register 0x19
before writing, selects each edited profile through ChangeProfile, applies
that profile, and restores the requested active profile. It does the same for
raw backup restoration. Thus an inactive-profile edit follows the complete
source-established selection/commit wrapper instead of applying on whichever
profile happened to be active.

Manual sensor calibration is a gated operation, following
`Calibration.SaveChanged` and `Lib.WriteData` case 0x50: `0C C4 04 00 00 00`
starts it after a fresh register 0x19 read chooses the active profile;
surface/LOD become00/89, normal apply follows and
`0C C4 04 01 00 00` ends it after seven seconds (`Lib.Cal_Tick`).
**Do not send.** Firmware-update, bootloader and production calibration paths
are excluded. Key-statistics controls are not needed for this driver.

### Memory

Six profiles of 0x100 bytes at 0x0100 + 0x100 x p (five profiles and Default).
Profile layout (`Functions.GetbyteXxxInfo` 0x202b0-0x21428, `Lib.WriteData`):

| Offset | Field |
|---|---|
| 0x00 | wired polling: 08 125, 04 250, 02 500, 01 1000, 10 1500, 00 2000 Hz |
| 0x01 | angle snapping: 0x80 + 0-9 |
| 0x02 | lift-off: 0x89 plus `[0,3,6,9,12,15,18,21,22]` by level; level 8 is0x9f |
| 0x03 | 0x20 + active DPI setting (0, 1) |
| 0x04-0x07 | DPI 1 X, Y, DPI 2 X, Y: DPI / 50 (1-164 = 50-8200 DPI) |
| 0x0c | acceleration (low nibble), deceleration (high) |
| 0x11, 0x37, 0x5d | light zones side, wheel, logo (38 bytes each, below) |
| 0x83 | 14 button records of 5 bytes |
| 0xc9 | button response: twice the response time in milliseconds |
| 0xca, 0xcb | sleep timer, battery alert; Windows five-minute selection stores 02, not 05, and is unavailable |
| 0xcc | wireless polling (low nibble): 08 125, 04 250, 02 500, 01 1000 Hz |
| 0xd0 | calibration surface (0xff off, 0 manual, 2+ preset) |
| 0xd1 | profile name: length, UTF-16 |

Button records (`Functions.GetButtonFWKeyCode` 0x249d4):

| Record | Meaning |
|---|---|
| `01 mm` | mouse button: 01 left, 02 right, 04 middle, 08 back, 10 forward |
| `02 mods k1 k2 k3` | keys with a modifier bitmask (HID order); a modifier alone sets only its bit |
| `03 uu` | consumer usage: cd b7 b6 b5 e2 ea e9 |
| `04 01 02 0a 0a` | double click |
| `0b` | DPI switch |
| `00 00` / `00 01` / `07` / `08` | wheel up, down, left, right |
| `06 00 00 00 xx` | macro; data at 0x0800 + 0x1800 x profile + 0x200 x record (`Lib.setMacro` 0x29464), preserving the final record byte |
| `ff` | disabled |

Record per button (the vendor reads them through two lookup tables,
`Functions.GetButtonData` and `GetbyteButtonsInfo2`, that cancel out; the
factory image confirms it): 0 left, 1 right, 2 middle, 3 rear thumb key, 4 front thumb key, 5 DPI,
6-11 the remaining six side keys, 12 wheel up, 13 wheel down. These are eight
thumb keys in total. Record 13 in the factory image is `00 01 27 00 00`:
only its first two bytes determine wheel down; the retained 27 is unused. Key positions are from `buttons.baml`.

Light zone: byte 0 effect (01 static, 0a breathing, 05 colour cycle, 06
random, 0c reactive, 0b battery mode, 0e also seen), byte 1 brightness (low
nibble wired, high nibble wireless; level 0-4 stored as 0, 3, 7, 10, 14), bytes
2-37 colours (static/reactive:1, breathing:2, colour cycle:12). Entering cycle
uses the UI's `ColorCycleDefaultSetting` palette. The embedded factory profile 6
has a different palette: ff0000,b20043,800080,4300b2,...,b24300. The static
resource fixture keeps all six 256-byte profiles verbatim and compares them
with the test constructor and spec reset states.

The factory image ships in `SPATHALib.Properties.Resources._277` (32 KB): profile
1 starts `02 00 8b 20 20 20 08 08 32 32 80 80 00 00 00 00`, light zones
`0a 7e ff 00 00 ...` (breathing red, wired 100 %, wireless 50 %).

### Writes

The driver computes each profile's new bytes from the image it read and sends
`0C DE` for every byte that differs (each acknowledged), then the apply pair.
Each edited profile is selected and applied separately, using
`ChangeProfile`'s two commands and waits. Sensor,
response and power fields are edited in place, preserving every other byte.

### Macros and backup

`Functions.loadmacrofile` builds a 40-byte header: `00 repeat 00`, LE16 event
byte length, UTF-16 name byte count, then 34 name bytes. The driver uses the
name "Macro". Keys04-31 and33-65 use the usage byte with bit 7 for release;
usage 32/b2 has no return in Macro.GetKeyScanCode 0x9918 and remains opaque;
modifiers E0-E7 map to 70-77, mouse bits 1/2/4/8/10 to 78-7c. A delay is
`01 low high`. Repeat00 means once,01-fe means count minus one (2-255 plays).
The file-count-zero sentinel ff has unproved playback/stop behavior and stays
opaque; toggle and hold are unavailable. A record holds at most 472 event bytes.
Unknown encodings and wheel macro events remain raw. Key/chord bindings use at
most three input codes total, including modifier bits; modifier key slots are
not offered in chords.

The vendor expression uses a 0x1800 profile stride but 0x200 per record,
including records 12 and 13. Those final areas overlap the next profile's
first two areas. This vendor behavior is an unresolved limitation; conflicting
cross-profile wheel macro assignments must not be treated as independent.
Planning checks every assigned or preserved raw macro at its physical address,
rejects differing aliases before producing writes and emits matching aliases
once. Cached macro data is keyed by physical address.

A backup includes the 0x0100-0x06ff profile image and the contiguous macro
storage 0x0800-0x9bff. Restoring compares both regions and writes only changed
bytes, followed by the apply pair. Old backups without `macro_data` restore
only profiles. Reads use the same bounded `DB` command as profile reads.

## Mice not added

The following are inherited research notes, outside this host-only audit
and its exact vendor allowlist. No support or current verified protocol fact
is claimed for these models.

| Mouse | Why |
|---|---|
| ROG Chakram (18e3/18e5) | rog64, but slot 5 of key page 0 is never read and the joystick codes (page 1, 0x01d0-0x01d3) need their own layout; no shell draws a joystick |
| ROG Strix Evolve (185b) | the Spatha's memory protocol with another layout (`EvolveLib.Functions.GetButtonData`: buttons at +0x4f); not decoded further |
| ROG Gladius (181a), ROG Sica (181b) | native helpers (`IfGladius.dll`, `IfSica.dll`, MFC) speak an older protocol |
| ROG Strix Impact (1847) | rog64 reads, but settings are written through a flash staging scheme (`1d`, `1e`, `52`, `53` commands) next to a SONiX bootloader (0c45:7900) |

## Windows parity audit

The `windows` lists follow each module's Buttons, Performance, Lighting,
Calibration and Power pages; `sources` cites those members per model.
All 14 models remain `decoded`. Static vendor CIL/native source and offline
reference tests verify the implemented encodings; hardware ownership, native
execution and additional model review are not prerequisites. The historical
transport freezes and all-feature pending lists are removed. Only Spatha's
ambiguous five-minute sleep choice remains in `write_verification.pending`;
unsupported host features continue to appear in the parity gaps. Runtime
collection validation rejects a specific missing/malformed/ambiguous report
layout before traffic. It does not require a hardware-confirmation opt-in.

| Models | Statically decoded configuration paths | Remaining Windows features |
|---|---|---|
| Gladius II, Origin, COD, PNK LTD, Pugio | buttons/media/DPI actions, all light areas including wave/comet, performance and surface/LOD, three profiles, defaults | host macros and application profiles; firmware update excluded |
| Gladius II Core, Strix Impact II | buttons, four DPI stages, polling, light areas, response/snap/accel/decel, profiles/defaults | host macros and application profiles; firmware update excluded |
| Gladius II Wireless | buttons, DPI/polling, two light areas including battery, angle tuning, surface/LOD, sleep/alert/battery, profiles/defaults | general wave/comet configuration, hidden pairing workflow, host macros and application profiles; firmware update excluded |
| Pugio II | buttons including right thumb keys, DPI/polling, three light areas, LOD, sleep/alert/battery, profiles/defaults | DPI bindings/random comet, hidden pairing workflow, host macros and application profiles; firmware update excluded |
| Strix Carry | buttons, DPI/polling, response/snap/accel/decel, surface/LOD, sleep/battery, profiles/defaults | host macros and application profiles; firmware update excluded |
| TUF M3 / M5 | buttons, DPI/polling, one light area, response/snap, defaults; M5 profiles | host macros and application profiles; firmware update excluded |
| Spatha wired / wireless | fourteen binding records, chords, onboard macros, X/Y DPI, polling, three light areas and their colour counts, sensor/power settings, calibration, six profiles/defaults; wireless battery | five-minute sleep selection inconsistency; application profiles; wheel macro overlap above; firmware update excluded |

The rog64 host report hook is present, but the input service is separate work:
its mere presence does not close software-macro or application-profile gaps.
Pugio II and Gladius II Wireless contain hidden CkDongle controls and
Power.RBtn_DonglePairing_Check handlers (0x228ec/0x20c34). An exposed supported
pairing workflow remains unverified and unavailable; it is recorded as a gap.

## Fact table and verification state

Paths below are relative to the evidence directory. "Host only" in the
firmware column means device-side images/handlers are outside scope, not
that the package has been searched for firmware. `static` means checked from
host listings/tables; it must not be described as an emulated trace. Reference
execution observations for managed CIL are not claimed or required. Tests use literal messages and
static vendor factory bytes and literal report operands. Spec-derived simulator
round trips do not independently establish the model tables or defaults. Historical
review reports remain in the qinda evidence directory; current resolutions are
in `docs/verification/asus-rog-review-response.md`.

| Fact | Host evidence | Firmware evidence | Independent offline coverage | State |
|---|---|---|---|---|
| 64-byte packets; descriptor-selected output/input IDs and Linux framing | `InterruptTransfer/` listing, `InterruptTransfer_Write` 0x10001530 | Host only | Rog64PlanTests literals; SourceTransportTests typed/unnumbered/ambiguous descriptors | static |
| `12 xx` reply dispatch and async key reports | `GladiusII/GladiusII.Protocol.txt`, `InterruptTransfer_Read_CBFunc` 0x11744 | Host only | Rog64ReadTests with interleaved notifications | static |
| Info, profile select/save, key and performance requests | same, GetDeviceInfo 0x125a8, ChangeKey 0x12b9c, SetPerformance 0x12800, ChangeProfile 0x12b24, SaveProfile 0x12aa8 | Host only | Rog64ReadTests, Rog64PlanTests | static |
| Per-model slots, codes, factory bindings | each `*/keytable.txt`, `*.Buttons.txt` ResetKeyChange, `*.Protocol.txt` GetKeyInfo_CBFunc | Host only | spec-derived every-model round trips; selected source-cited literals | static, not traced |
| DPI tables, polling and response/snap/accel/tuning | each `*.Performance.txt`, `*/pages.txt`, `*.Protocol.txt` SetPerformance | Host only | DPI/polling, performance and TUF M3 literal tests | static |
| Effect codes, 5/9-byte area formats, colours, direction/random/speed | each `*.Lighting.txt`, SetEffect/LoadEffectSettings; `*.Protocol.txt` SetEffct | Host only | lighting and PNK/battery literal tests | static |
| Surface/LOD forms and manual wait | `*.Calibration.txt` SaveChanged/SetCalibrationThreadProc; Protocol.SetCalibration | Host only | calibration setting and operation tests | static |
| Sleep/alert layout and battery scale | wireless `*.Power.txt` Update/SaveChanged, Protocol.SetPower/GetPowerInfo_CBFunc | Host only | power settings/battery literal tests | static |
| Host mode `51 36` and key-state offsets | Protocol.LoadMacroSetting, SetKeyLog, InterruptTransfer_Read_CBFunc | Host only | host-mode hooks test | static |
| Spatha feature IDs, B0 status/30 ms poll; descriptor-sized controls | `SPATHALib/SPATHALib.Functions.txt`, HIDSetFeature 0x1fcc4; `*.HIDFunction.txt` | Host only | Spatha emulated read/write and retry checks | static |
| DB/DE address bytes, sessions, apply/profile switch | `SPATHALib/SPATHALib.Lib.txt`, LoadDataProgress 0x25f3c, WriteData 0x26814; Functions.ChangeProfile 0x2003c, ENSPATHASetting 0x20160 | Host only | Spatha plan literal writes | static |
| Profile layout, setting bytes, factory values | Functions.GetbyteXxxInfo 0x202b0-0x21428; Lib.WriteData; embedded `_277` resource/default tables | Host only | factory profiles/settings/defaults tests | static |
| Five-byte button fields and retained branch-specific tails | Functions.GetButtonFWKeyCode 0x249d4; Lib.WriteData 0x26814 case 43 IL 2504/25c7/2654; factory record `00 01 27 00 00` | Host only | literal transitions from nonzero tails, wheel records, chords, unknown preservation tests | static |
| Spatha light effects, brightness nibbles, colour counts | `Spatha/Spatha.Lighting.txt`; Functions.GetbyteLightingInfo; Lib.WriteData | Host only | wired/wireless DPI/polling/light tests | static |
| Macro header/events/repeats, per-record addresses | Functions.loadmacrofile, Lib.setMacro 0x29464 | Host only | macro literals and raw macro backup round trip | static |
| Manual surface calibration start/end and seven seconds | `Spatha/Spatha.Calibration.txt` SaveChanged; Lib.WriteData case 0x50, Cal_Tick | Host only | Spatha calibration operation test | static |

Physical-device execution is not claimed. Each connected collection supplies
its normal runtime descriptor, just as ASUS obtains HidP capabilities; no
per-model report-ID guess or external hardware-confirmation record is needed.
Malformed descriptor records and unsupported command choices are refused
individually. Static source comparisons and simulator coverage remain distinct
from actual execution traces.

Host profile labels remain a `setting:profile-name` gap on every model. Each
MainPage.ProfileName_TextChanged saves the label to the vendor INI (for example
Spatha0x1724c); this is host state, separate from the decoded hardware profile
selector. QindaMouse currently has no profile-label editor.

The Spatha five-minute choice is deliberately absent: Power.SaveChanged 0x1f6ec
passes UI index 3 for five minutes (LoadSettings 0x1f7f8), but WriteData 0x26814
IL 1712/1728 stores 02, which is also the two-minute byte. Other supported
choices retain their static mappings; no invented 05 encoding is used.

Button record updates also preserve the vendor's unused slots. For example,
double click 0401020a0a changed to left click becomes 010100000a, retaining the
last 0a. With canonical modifiers first, one modifier leaves the final slot,
two leave the final two, while ordinary keys and double click replace all
five. This is static branch fidelity, not a claim about hardware semantics.
