# Corsair mice (iCUE 4): NXP and Bragi protocols

Decoded from CORSAIR iCUE 4.33.138 (offline MSI, catalogue entry
`corsair-icue4`, sha256 `67331160...fe206`), without hardware. Driver:
`qindamouse/drivers/corsair.py`; specs `corsair-*.json` (33 models).

**Verification status (2026-10-17): live reads and all hardware writes are pending.**
The existing command encoder and its recording-device tests establish
static consistency, not emulated vendor output. Each model now records a
manifest-backed Windows feature inventory and `driver.write_verification`.
The shared gate refuses writes even after experimental opt-in. Registry specs
also carry `driver.read_verification.pending`: `read` returns unknown state,
`status` sends nothing, and receiver probes return no candidate until complete
model-specific transport is proved. Offline staging and pure encoders remain
available. Three native constructor records reproduce empty NXP messages;
they do not prove payload fields, HID framing, timing or complete transactions.

The per-model source facts and Windows lists are in
`docs/verification/corsair-windows-audit.json`. The audit includes the host
action vocabulary, software macros and application profiles; per-model
DPI, axis and colour controls; hardware-profile capability; angle snapping,
lift height, calibration, tilt gestures/calibration, wireless power and
pairing controls; handedness, weight tuning, DPI-indicator brightness, NXP
button-response optimization and version-conditioned debounce; and every
advertised lighting zone/effect. Exact capability objects and version
conditions are retained in the audit JSON. A manifest's
generic RGB registry alone does not establish that a model has lighting;
the inventory also checks layout LEDs and explicit nonprotected QuickGroups.
Harpoon RGB/Pro and Katar Pro XT explicitly expose `MouseDpi` as a lighting
group despite sharing that LED with DPI indication. Dark Core Pro/SE expose
six separate side-accent groups, and Glaive RGB/Pro expose an edge group.
Unresolved hardware profile files, live lighting, host action handling,
sensor/power commands and framing remain visible gaps. Model-specific
factory configuration has not been fully decoded, so no partial factory
reset is advertised as complete.

## Sources

| Binary | sha256 (first 8) | Image base | What it holds |
|---|---|---|---|
| `modules/LegacyProtocols.dll` | `903cdc5e` | `0x180000000` | the NXP ("Nxp2000") protocol, exported C++ names |
| `iCUE.dll` | `42f8146c` | `0x180000000` | the Bragi protocol (`bragiprotocol`), device features, manifest registry |
| `UniversalKey.dll` | | `0x180000000` | key and LED ids (`UniversalKey::Id`) |
| `DeviceCommands.dll` | | | command enums (`DpiIndex`, `DeviceStorageMode`) |
| `modules/<model>.dll` | | | one per model: the JSON device manifest (`:/devices/<model>_manifest.cuebmf`) |

`binary <file> 0xADDR` below is a virtual address in that binary. Enum names
and values come from the Qt meta-object tables (`Q_ENUM_NS`), which list
every key with its value; the meta-object address is given once per enum.
LegacyProtocols.dll and the iCUE.dll functions named here were decompiled
with Ghidra (REA). Earlier notes below contain historical updater
attributions; those paths were not inspected or emulated during this
handoff and are excluded as current verification oracles. The current
review is restricted to host configuration DLLs, extracted manifests and
their exported host function listings. Firmware/update images, updater
checks and bootloader paths are outside scope.

## Fact and oracle status

| Fact group | Host configuration evidence | Test coverage | Status |
|---|---|---|---|
| NXP 64-byte empty message and type/command fields | `LegacyProtocols.dll` `NxpMessage` constructor `0x1800ff0c0`; `lab/cases/corsair.json` | `VerificationTests.test_nxp_templates_match_native_constructor_records`; three `tests/fixtures/corsair/nxp-message-*.json` records | traced constructor only; payload, report-ID prefix and complete sink sequence remain pending |
| NXP report number and HID framing | `LegacyProtocols.dll` `NxpReport::build` `0x180065560`, HID adapters `0x1800ea2e0` / `0x1800e79e0` | `tests.test_driver_corsair` NXP read/plan cases | static; complete sink trace pending |
| NXP DPI subcommands, storage byte, XY/colour fields, mask/current-stage mapping | `0x180078de0`, `0x180079010`, `0x180078970`, `0x18005a220` | NXP DPI plan tests | static; trace pending |
| NXP polling interval and stored LED fields | `0x18009e120`, `0x18009dd10`, `0x180092300` | NXP polling/lighting plan tests | static; trace pending |
| NXP replies, P00/P04/P05 transport distinction | `0x180061180`, `0x180063580`, `0x18005d970` | NXP P00/P04 recording tests | static; descriptor-based selection is an inference |
| Bragi property identifiers, scalar/colour encoding, update order | `iCUE.dll` tables `0x1828a9a98` / `0x1828a91f8`, setters `0x180c23620`, `0x180c23410`, `0x1815a0b80` | Bragi read/plan tests | static; trace pending |
| Bragi header form, report number, 64-byte report size and receiver bitmap mapping | header `0x181537e90`; unresolved model-level choices below | Bragi recording tests use the stated assumptions | pending independent host trace; writes blocked |
| Bragi reply status/error and property timeouts | `0x181530a70`, `0x181530c05`–`0x181530c29`, enum tables; error names `0x181510360` | `BragiTransportTests` timeout/header errors, optional status and invalid-stage regressions | static; synthetic failure tests, trace pending |
| Per-model capabilities, USB identities, keys and factory DPI tables | exact `modules/<model>.dll` embedded host manifest; audit JSON links each model | registry/art tests and NXP factory-read test | static; hardware unconfirmed |

Firmware evidence for every row is out of scope. A recording-device test
is a hand-authored simulator of the documented protocol, never firmware or
vendor-code execution. Its synthetic specs explicitly clear read and write
proof only inside the test; registry specs remain blocked and have no-I/O
read/status/probe/restore and opt-in regressions covering all 33 models.

## Which mice use which protocol

Each model's manifest names its protocol in `HidProto` (`config
modules/<model>.dll` manifest). What QindaMouse does with each:

| Protocol | Models (USB PID) | Spec |
|---|---|---|
| `Nxp2000_mouse`, settings stored with mode Permanent | Scimitar (1b1e), M65 RGB (1b12), M65 Pro RGB (1b2e), Sabre (1b32), Sabre RGB Optical (1b14), Sabre RGB Laser (1b19), Sabre RGB (1b2f), Harpoon RGB (1b3c), Harpoon RGB Pro (1b75), Katar (1b22) | DPI stages, polling, stored logo/wheel colour (write only) |
| `Nxp2000_mouse` with hardware profiles | Scimitar Pro RGB (1b3e), Scimitar RGB Elite (1b8b), M65 RGB Elite (1b5a), M65 RGB Elite IG (1b88), Glaive RGB (1b34), Glaive RGB Pro (1b74), Ironclaw RGB (1b5d), Nightsword RGB (1b5c) | polling only (profile files not decoded) |
| `Bragi_mouse` | Dark Core RGB Pro (1b80), Dark Core RGB Pro SE (1b7e), Harpoon RGB Wireless (1b5e), Ironclaw RGB Wireless (1b4c), Katar Pro (1b93), Katar Pro XT (1bac), Katar Pro Wireless (1bae), Katar Elite Wireless (1bba), M55 RGB Pro (1b70), M65 RGB Ultra (1b9e), M65 RGB Ultra Wireless (1bb5, white 1bd6), Sabre Pro Champion Series (1b7a), Sabre RGB Pro Champion Series (1b79), Sabre RGB Pro Wireless (1b98) | DPI stages and colours, polling, battery (read and write) |
| `Bragi_dongle` | receivers 1b81, 1b7f, 1b65, 1b66, 1b94 (each model's `NativeDongle`) and the SLIPSTREAM receiver 1ba6 | `receiver` usb entries of the mice above |
| `Nxp2000_mouse_rf` | Dark Core RGB (1b35, 1b64), Dark Core RGB SE (1b4b, 1b51) | not added (NxpRfHidIo framing not decoded) |

## NXP

### Transport

- The configuration collection has usage page `0xffc2`
  (`binary LegacyProtocols.dll 0x1800628c0`, `NxpMouseHidIo::collection`).
- A message is 64 bytes: byte 0 is the message type, byte 1 the command, the
  rest arguments (`NxpReport::build 0x180065560`, message constructor
  `0x1800ff0c0`, `NxpReport::cmdId 0x180065730` reads byte 1,
  `NxpReport::reportId 0x180066000` byte 0).
- The message is sent as an unnumbered HID report. `createFuture
  0x18005d970` passes report id 0 to the HID layer, whose `setFeature`
  (`0x1800ea2e0` -> `0x1800e79e0`), `write` (`0x1800ea600`) and `getFeature`
  (`0x1800e72b0`) put the report id in front of the buffer. On hidraw that is
  `00` followed by the 64-byte message, for writes, `HIDIOCSFEATURE` and
  `HIDIOCGFEATURE` alike (a feature read returns `00` then the message).
- Message types (`nxp_msg::ReportId`, meta-object rva `0x1398a0`): `07` set,
  `0e` get, `7f` write-buffer block, `ff` read-buffer block, `03`
  switchboard (key) events, `04` state events.
- The firmware reports a protocol version in USB string descriptor 4, "P0n"
  (`initProtocolVersion 0x18005edd0`). Mice use P00, P04 or P05; 1-3 are
  "Not implemented" for mice (`0x1800628c0`).
  - P00: feature reports on usage 2, both directions
    (`NxpMouseHidIo::reportType 0x180063580`, `createFuture 0x18005d970`).
  - P04/P05: output reports to usage 4, input reports from usage 3.
- A get (`sendGetReport 0x180061180`) sends the `0e` request, then reads the
  answer up to three times. P00 accepts the first feature report read back;
  P04/P05 accept the first input report that starts with the request's
  bytes (trailing zeros trimmed). A set has no reply.
- The offline NXP codec picks P04/P05
  handling when the node's report descriptor has a `(0xffc2, 4)` collection,
  P00 otherwise.

### Commands (`nxp_msg::CommandId`)

| Id | Name | Used here |
|---|---|---|
| 00 | GetDeviceStatus | |
| 01 | GetDeviceInfo | read (firmware version) |
| 02 | ResetDevice | **do not send** |
| 04 | SetDeviceMode | **do not send** (operating modes) |
| 05 | SetDeviceInfo / GetDeviceInfoV2 | no |
| 06 | SaveCurrentPerformanceAsDef | no |
| 0a | SetPollingRate | write |
| 0b | SetFactoryDefault | **do not send** |
| 0c | EraseStorage | **do not send** |
| 0d | ReadWriteStorage | **do not send** |
| 0e | StorageStatus | no |
| 13 | MousePerformanceAsFunc | write (DPI, stored LED colours) |
| 14 | KeyboardPerformanceAsFunc | no |
| 15/16 | ProfileModeGuid / ProfileModeName | no |
| 17 | FileOperations | no (hardware profiles) |
| 22, 25, 27, 28 | MappedRgb, RgbZoneData, RgbStream, RgbColor | no (live lighting) |
| 30 | ButtonDebounceAlgorithm | no |
| 40 | Mapping | no |

Update, mode-switch and erase commands remain outside this audit and are never sent.

### GetDeviceInfo (`0e 01`)

Request `00 0e 01` (zero-padded). Reply, mouse parser `binary
LegacyProtocols.dll 0x18006c3e0`: when both words are nonzero, bytes 8-9
are the first version and bytes 10-11 the second. Otherwise the first result
is zero and the second gets the sole nonzero word; bytes 6-7 supply only the
second result when both primary words are zero. QindaMouse labels the first
firmware and second bootloader, without inventing a firmware fallback. Versions are
BCD, high byte major, low byte minor (`0x1800ecca0`): `05 03` is "3.05".

### DPI (`07 13 ...`, `NxpDpiFeature::runCommand 0x180078350`)

`DeviceStorageMode` (DeviceCommands.dll): Temporary 0, Permanent 1. The
storage byte is 1 for Permanent (`0x18005a220`). `DpiIndex`: Dpi1..Dpi5 =
0..4, SniperDpi 5.

| Bytes | Meaning | Source |
|---|---|---|
| `07 13 <sub> <st> <xy> <x lo> <x hi> <y lo> <y hi> <r> <g> <b>` | stage record; sub d1..d5 for stages 1-5, d0 for sniper; `xy` copies the independent-XY flag at `DpiData+0x0c`, even for equal coordinates | `0x180078de0`, copy `0x180078f2f`–`0x180078f38` |
| `07 13 05 <st> <mask>` | enabled stages: bit 1..5 = stages 1..5, bit 0 = sniper | `0x180079010` |
| `07 13 02 <st> <n>` | current stage: 1..5 for stages 1..5, 0 for sniper; host builder refuses permanent sniper selection | `0x180078970`, map `0x180078040` |

Example: stage 2 = 1600 x 3200 DPI, colour 112233, permanent:
`07 13 d2 01 01 40 06 80 0c 11 22 33` (zero-padded to 64 bytes).

iCUE commits changed stage records first, then the mask, then the current
stage (`CommitDpis 0x180077710`, `0x180079530`). QindaMouse cannot read the
records back. The codec refuses a DPI plan unless old config
`info.nxp_dpi_state` explicitly supplies authoritative `sniper_enabled` and
per-stage `independent_xy` booleans. Production reads do not supply them.
Synthetic tests supply both states explicitly. The codec preserves an
independent flag when X equals Y and sets it for unequal axes; the model
cannot independently edit an equal-valued flag. It preserves sniper bit 0
and never writes the sniper record. Model limits, increments and axis
capabilities are checked before constructing reports.
`07 13 d8..dd` (`0x1800792e0`) is a temporary
DPI-indicator colour command and is not used.

### Polling (`07 0a 00 00 <interval>`)

`0x18009e120`, map `0x18009dd10`: 125 Hz 08, 250 Hz 04, 500 Hz 02, 1000 Hz 01.
`NxpPollingRateFeature` is attached for every manifest with
`PollingRateSupport` (StandardProperty `0xbf`, `0x18007d890`).

The DPI, polling and stored-colour builders specify a 10 ms post-command
interval (`ReportOptions`, scheduler `0x18005ff80` / `0x180060c60`). NXP
plans include a full 10 ms delay after every command; the vendor scheduler
waits for the interval remaining on its elapsed clock. This conservative
policy has a recording-clock test; timing has not been traced.

### Stored LED colours (`07 13 <sub> 01 <r> <g> <b>`)

`NxpMouseBacklightFeature` stores one colour per LED (`0x180092300`, the
Backlight interface of vtable `0x180127c78`): MouseFrontLed 10, MouseLogoLed
11, MouseScrollLed 12, MouseSideLed 13 (UniversalKey ids c4, c5, cc, cd).
Specs offer the LEDs the art can show (`logo`, `wheel`) as off/steady;
brightness scales the colour, off writes `00 00 00`. The Katar's logo LED is
single-coloured (manifest `LedColors: Red`); the value iCUE stores for it was
not traced, so its spec has no lighting.

### What iCUE keeps on the mouse

`attachFeatures 0x18007b6d0`: a manifest with `SupportsHardwareProfiles`
(StandardProperty `0x110`) gets `NxpFileOperationsFeature` and, without
`HasOnboardMemory` (`0x58`, set by no mouse), the
`NxpRestrictedHardwareProfileStorageFeature` (`writeProfilePackage
0x1800a24b0`: serialized profile files written through FileOperations); the
profile file format is not decoded. Every other NXP mouse gets
`NxpPermanentStorageProfileFeature` (`0x18009d160`), whose "write profile"
stores the LED colours, side light, lift height, angle snapping and DPI with
storage mode Permanent (`0x18009d7b0`) and whose "read" logs "Read hardware
profile not implemented". iCUE never reads these settings back, so
QindaMouse cannot either. Synthetic codec reads show the manifest's factory
DPI presets (`Performances.defaultDpi`) explicitly as assumed; lighting and
polling remain unknown. Live registry reads are frozen as described above.

## Bragi

### Transport

- iCUE opens three collections on usage page `0xff42` (`getCollection
  0x1808adc30` called from `0x180bff9ae`; `0x180c027d0` tests the page):
  usage 1 input and output (the command channel, `0x180c00b30`,
  `0x180c007f0`) and usage 2 input (notifications, `0x180c01dc0`).
- A message starts at byte 0 of the report buffer (IO adapter vtable
  `0x181987918`, allocator `0x180c38b00`, offset 0, zero-filled
  `0x180c38cf0`). The report-ID prefix remains unproved in permitted host
  evidence. The offline QindaMouse codec assumes
  unnumbered output reports (`00` + 64 bytes) and reads 64-byte input
  reports. iCUE sizes the report from the HID caps; 64 is assumed here.
- Request header (two bytes, writer `0x181537e90`, bitfields
  address/reply/command/error fields initialized at `0x18041e4e0`,
  `0x18041e4a0`, `0x18041e4c0`, `0x18041e480` respectively): byte 0 bits 0-2
  address, bit 3 "reply expected", bits 4-7 zero; byte 1 command (bit 7
  zero). Every request here sets bit 3: `08` for the mouse itself or a
  receiver, `09`-`0f` for subdevices 1-7. A three-byte form (address byte,
  flag byte, command) exists for devices whose protocol flag (byte 5,
  `0x180bdc720`, codec choice `0x181537f40`) is set; the mice here are
  assumed to use the two-byte form.
- Reply header (`0x181537d50`): byte 0 bits 0-2 address, bits 4-7 error
  (`iCUE.dll 0x181510360`: 1 "Device is busy", 0f "Malformed report");
  byte 1 the command echoed; byte 2 status. Every sender checks command,
  address, error and status (SetProperty `0x181530a70`, checks at
  `0x181530c05`-`0x181530c29`).
- Status (`bragiprotocol::Status`, meta-object rva `0x1c766e0`): 0 Success,
  1 InvalidArgument, 2 InsufficientBufferSize, 3 InvalidState,
  4 CommandNotSupported, 5 PropertyNotSupported, 6 InvalidDeviceAddress,
  7 HardwareError, 9 InvalidOperation, 0a InvalidFirmwareFile.

### Commands (`bragiprotocol::CommandId`)

| Id | Name | Payload | Used here |
|---|---|---|---|
| 01 | SetProperty | u16 property, 4-byte value (`0x18152ea70`, `0x18151cea0`) | write |
| 02 | GetProperty | u16 property (`0x1815353e0`); reply status + 4 bytes (`0x18151cde0`) | read, probe |
| 03 | GetMultipleProperties | | no |
| 05 | UnbindBuffers | count, buffer ids (`0x181514ed0`) | no |
| 06 | WriteBufferBegin | buffer, u32 total, data (`0x181515130`) | no |
| 07 | WriteBuffer | buffer, data (`0x181515180`) | no |
| 08 | ReadBuffer | buffer; reply status + data (`0x1815150f0`) | no |
| 09 | DescribeBuffer | buffer; reply status + 6 bytes | no |
| 0a | CalibrationControl | | **do not send** |
| 0b | CreateFile | u16 file | **do not send** |
| 0c | RemoveFile | u16 file | **do not send** |
| 0d | OpenFile | buffer, u16 file (`0x18151cf00`) | no |
| 0f | ResetDefault | set u8, u16 (`0x1815151c0`) | **do not send** |
| 10, 16 | ApplyFirmware, ApplyFirmwareExtended | | **do not send** |
| 11 | PairingControl | | **do not send** |
| 12 | Ping | | no |
| 14, 15 | LightingChannelAutodetectionControl, ApplySubsystemSettings | | no |

Also **do not send**: SetProperty OperatingMode (03) with Bootloader (3) or
McuBootloader (5) (`bragiprotocol::Properties::OperatingMode`, meta-object
rva `0x1c79258`), and any
write to the files Firmware 3, Bootloader 4, PairingId 5,
WirelessEncryptionKey 6 or PairingIdV2 35 (`bragiprotocol::FileId`).
QindaMouse never sets OperatingMode at all.

### Properties (`bragiprotocol::PropertyId`)

Values are 4 bytes, little endian.

| Id | Name | Encoding | Source | Used here |
|---|---|---|---|---|
| 01 | PollingRate | 1-based position in 125, 250, 500, 1000, 2000, 4000, 8000 Hz | table `0x1828a91f8` (built `0x18022f840`), set `0x180c10f70` case 0x1d (lower bound + 1), get `0x180c0f800` | read, write |
| 03 | OperatingMode | SelfOperated 1, HostControlled 2, Bootloader 3, Sleep 4, McuBootloader 5, LimitedHostControlled 6, Esports 7 | `0x180c0dc10` | never |
| 0f | BatteryLevel | per mille | `0x1815a0800` (used by `0x180c19a80`) | status |
| 10 | BatteryStatus | enum not decoded | | no |
| 12 | UsbPid | u16 | `0x180c0dc10` (DeviceUsbId for the manifest lookup) | probe |
| 13 | FirmwareVersion | major, minor, u16 build | `0x180c138b0`, reader `0x180c0b120` | read |
| 18+n | StoredMouseSensorResolutionStage(n+1) | u16 DPI (both axes) | table `0x1828a9a98` | read, write |
| 1d | ...StageSniper | u16 DPI | | no |
| 1e | CurrentStoredMouseSensorResolutionStageIndex | 0-based stage (identity map `0x1828eebf0`) | set `0x180c21940` case 0x13, get case 0x16 | read, write |
| 1f | EnabledStoredMouseSensorResolutionStages | bit n = stage n+1, bit 31 = sniper | `0x180c23410`, bits `0x181524080`/`0x181524070` | read, write |
| 23+2n, 24+2n | ...Stage(n+1)X, ...Stage(n+1)Y | u16 DPI | table `0x1828a9a98` | read, write |
| 2d, 2e | ...StageSniperX/Y | u16 | | no |
| 2f+n | ...StageColor(n+1) | B, G, R, 00 | `0x1815a0b80`, reverse `0x1815a0510` | read, write |
| 34 | ...StageColorSniper | B, G, R, 00 | | no |
| 36 | ConnectedSubdevicesBitmap | bit n = subdevice n (`0x1815a0440`) | `0x180c08af0` | probe |
| 4f-51 | HardwareProfile1-3ActiveMouseSensorResolutionStageIndex | | `0x180c21940` case 0x14 | no |

Stage n uses the X and Y properties when the manifest sets
`SupportsIndependentXYDpi` (StandardProperty `0x112`), the single property
otherwise (read `0x180c23bb0`: single `0x180c23fb8`, X/Y
`0x180c241e2`-`0x180c2420c`; write `0x180c23620`: X/Y `0x180c237f3`,
`0x180c23833`, single `0x180c23935`).

### Reading

`read` sends only GetProperty: firmware 13, then the mask 1f, each stage's
DPI (single or X and Y) and colour, the current stage 1e, the polling rate 01
and, on wireless models, the battery 0f. This is the order of iCUE's
GetStoredDpiMode (`0x180c23bb0`): mask, per stage values and colour, then
the current stage. A colour property the mouse does not support
(status 5) reads as no colour and is never written.
Only PropertyNotSupported is optional: hardware/state/argument failures
propagate. An invalid active-stage value fails the read instead of becoming
stage 1. Planning and restore require each property to have been read
successfully in the current driver instance.

The codec's 750 ms response timeout is a conservative QindaMouse policy.
Host options vary: ordinary property/DPI calls use the 20-valued constant
at `iCUE.dll 0x181c77790`, the normal subdevice hook `0x180c13ed0` raises
the response timeout to at least 200 ms, and the enabled-mask setter uses
750 from `0x181c77798`. No universal vendor 750 ms claim is made.

Example (wired, firmware 2.5.16):
`00 08 02 13 00` -> `00 02 00 02 05 10 00`.

### Writing

`plan` sets only the properties that changed, in iCUE's order: stage values
and colours (CommitDpis `0x180c23620`), then the mask (`0x180c23410`), then
the current stage (SetCurrentDpiIndex, property 1e), then the polling rate.
The mask keeps every bit QindaMouse does not show (the sniper stage, bit 31,
and bits above the model's stages). `execute` checks each answer and stops
at the first error or non-zero status.
Integer DPI values must meet each model's minimum, maximum and increment.
For the M65 Ultra models whose swapped-axis workaround is unresolved,
unequal coordinates are rejected and both X/Y fields are sent together
with equal values. Restore applies the same numeric and paired-axis limits,
rejects unknown colour padding or invalid active/polling values, and orders
each stage's values then its colour before proceeding to the next stage.

| Change | Request (after the `00` report number) |
|---|---|
| polling 500 Hz | `08 01 01 00 03 00 00 00` -> `00 01 00` |
| stage 2 X = 1000 | `08 01 25 00 e8 03 00 00` |
| stage 1 colour #563412 | `08 01 2f 00 12 34 56 00` |
| stage 3 disabled (sniper kept) | `08 01 1f 00 1b 00 00 80` |
| stage 4 current | `08 01 1e 00 03 00 00 00` |
| stage 3 = 2400 (single value) | `08 01 1a 00 60 09 00 00` |

iCUE switches every Bragi mouse it configures to HostControlled
(`0x180c0dc10`: modes 1/2/4/6 -> `0x1815a1230`). QindaMouse leaves the mouse
in the mode it is in (SelfOperated without iCUE), so a firmware that refuses
stored-setting writes outside host control answers InvalidState, which is
reported and stops the write. `backup` saves the writable properties read
(stage values, colours, mask, current stage, polling); `restore` sets them
again.

### Receivers

Behind a receiver (`Bragi_dongle`) the mouse is a subdevice. The receiver
itself is address 0; subdevices are numbered 1-7
(`WirelessEncryptionStatusSubdevice1`-`7`), which is what the 3-bit address
field holds. `probe` asks the receiver for ConnectedSubdevicesBitmap, then
each connected subdevice for its UsbPid, which is the mouse's own wired PID
(iCUE looks the manifest up by it, `0x180c0dc10`; the receiver manifests
list it as `NativeSubDevices`):

    00 08 02 36 00  ->  00 02 00 02 00 00 00     subdevice 1 connected
    00 09 02 12 00  ->  01 02 00 ba 1b 00 00     subdevice 1 is 1bba (Katar Elite Wireless)

The driver then addresses that subdevice (`09 ...`) for everything else.
Specs list each model's `NativeDongle` and, for models with a SLIPSTREAM
pairing wizard (`SlipstreamWizardConnectDeviceImage`), the SLIPSTREAM
receiver 1ba6, as `receiver` entries.

## Keys and LEDs

`UniversalKey::Id` values (`binary UniversalKey.dll` table builder
`0x18001b000`-`0x180022000`, `mov edx,<id>` / `lea rdx,<name>` pairs):
Mouse1..Mouse15 `9c`..`aa`, MouseG1..MouseG12 `ab`..`b6`, MouseDpiToggle
`b7`, MouseProfileSwitch `b8`, MouseProfileUp `b9`, MouseProfileDown `ba`,
MouseRightForward `bb`, MouseRightBack `bc`, MouseOption `bd`,
MouseWheelTiltLeft/Right `be`/`bf`, MouseFrontLed `c4`, MouseLogoLed `c5`,
MouseDpiLed `c6`, MouseScrollLed `cc`, MouseSideLed `cd`.

Key groups (`getKeySection(EKeyGroup) 0x18000ebb0`, built at `0x18000dae0`):
MouseSniperButtons = {Mouse8}; MouseDpiButtons = {MouseDpiToggle, Mouse6,
Mouse7}; MouseCoreButtons = {Mouse1-3, tilt, Mouse6, Mouse7, ProfileUp,
ProfileDown, DpiToggle}; MouseSideAndTiltGestures = {side keys, Mouse5,
Mouse4, gestures}; MouseGButtons = {G1-G12}.

So the specs use: Mouse1 left, Mouse2 right, Mouse3 wheel click, Mouse4 back,
Mouse5 forward (the rear and front thumb buttons), Mouse6/Mouse7 the front
and rear DPI buttons, MouseDpiToggle the single DPI button, Mouse8 sniper,
MouseProfileSwitch/ProfileUp the profile button, G1-G12 the side panel.
Each button's `driver` data names its iCUE key and UniversalKey id. All
buttons read as `default`, meaning their records are unknown. Permanent-storage
NXP models use host remapping; NXP hardware-profile models have a separate
action serializer (`NxpHwpActionsSerializer::serialize 0x1800ba8a0`, profile
package `0x1800a24b0`). Those files and Bragi profile files are not decoded.

Each model's manifest lists its keys and LEDs (`Layouts.US.keyItems`) with
pixel positions per view (`AttachmentPoints`). The Scimitar's
`GKeysBlockDimensions` is 4 wide by 3 high: G1-G3, G4-G6, G7-G9 and
G10-G12 form four columns from front to rear, each numbered from the bottom
(G1 at 850,605, G3 at 786,375, G10 at 1289,510 in the side view).

## Art

| Shell | Models | Not on the drawing |
|---|---|---|
| `mmo-12-side` | Scimitar, Scimitar Pro RGB, Scimitar RGB Elite | the shell's grid is 3 wide x 4 high, the Scimitar's 4 x 3: G<n> sits on `side-<n>` |
| `ergo-7` | M65 RGB, M65 Pro RGB, M65 RGB Elite (IG), M65 RGB Ultra (Wireless, white), Sabre, Sabre RGB (Optical, Laser), Dark Core RGB Pro (SE), Ironclaw RGB (Wireless), Nightsword RGB, Glaive RGB Pro | Sabre Mouse9; Ironclaw RGB Wireless MouseProfileDown, MouseOption; Nightsword MouseProfileDown; M65 Ultra tilt gestures |
| `ergo-6` | Harpoon RGB (Pro, Wireless), Sabre Pro and Sabre RGB Pro (Wireless), Glaive RGB | |
| `sym-6` | Katar, Katar Pro, Katar Pro XT, Katar Pro Wireless, Katar Elite Wireless | |
| `ambi-5` | M55 RGB Pro | |

## Excluded commands

Mode transitions, update paths and images are outside this audit. Existing
known bootloader exclusions remain in the registry; no new update-path
claim or identifier is derived here. QindaMouse sends none of the mode,
erase, update or factory commands noted above.

## Gaps

- NXP settings cannot be read back; DPI plans require authoritative hidden
  sniper/independence state that current live reads cannot supply.
- NXP P00 versus P04/P05 is chosen from the report descriptor, not from the
  "P0n" string descriptor iCUE reads.
- NXP hardware-profile files (FileOperations 17) and the Dark Core RGB's RF
  framing are not decoded.
- The manifest flag `IsSwapedDpiWorkaroundNeeded` (M65 RGB, Sabre, Sabre RGB
  Optical and Laser, Katar, M65 RGB Ultra models) has no consumer found in
  iCUE.dll or LegacyProtocols.dll; those specs always set X and Y together.
- The Katar's `DpiStorageType: Additional` is not used by LegacyProtocols'
  DPI commit (`0x180077710`); it is treated like the others.
- Bragi report size (64), the two-byte header form and report id 0 are
  assumptions (see Transport); subdevice n = bitmap bit n is inferred.
- Bragi buttons, macros and lighting live in hardware-profile files
  (`bragiprotocol::hwp`, LayoutHeader Profile f11e, AssignmentMap ac3d,
  RemapAction 076e, MacroAction 30ac, lightings); not decoded. On mice with
  hardware profiles a profile switch may load other DPI settings.
- Bragi BatteryStatus (10) is not decoded, so charging is not shown.
