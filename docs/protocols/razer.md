# Razer HyperSpeed mice (USB 1532)

Decoded from Razer's own firmware updaters, without the hardware. Driver:
`qindamouse/drivers/razer.py` (read only). Specs: `razer-naga-pro`,
`razer-naga-v2-pro`, `razer-naga-v2-hyperspeed`, `razer-basilisk-v3-pro`,
`razer-deathadder-v3-pro`.

## Sources

| Updater (catalogue entry) | Files used |
|---|---|
| Naga Pro v2.03.02_r1 (`razer-naga-pro-fwupdater`) | `WirelessSetFWU.exe`, `FWUpdaterDLL.dll`, `DeviceUpdater.resources` |
| Naga V2 Pro v1.03.00_r1 (`razer-naga-v2-pro-fwupdater`) | same family |
| Basilisk V3 Pro v2.01.01_r1 (`razer-basilisk-v3-pro-fwupdater`) | same family |
| DeathAdder V3 Pro v2.02.00_r2 (`razer-deathadder-v3-pro-fwupdater`) | same family |
| Naga V2 HyperSpeed v1.01.00_r2 (`razer-naga-v2-hyperspeed-fwupdater`) | `NagaV2HyperSpeedCustomerFWU.exe`, its own `FWUpdaterDLL.dll` build, `DeviceUpdater.resources` |

- `FWUpdaterDLL.dll` (native MFC, FWUpdate.dll 1.0.0.17, sha256 `c22de7a9…`, the
  same file in the first four updaters; image base 0x10000000) builds every report.
  Addresses below without a file name are in this DLL. The HyperSpeed build
  (sha256 `5389180c…`) has the same functions and command bytes (transfer
  0x1000ad30, checksum 0x1000acd0).
- The .NET front ends were read as CIL (P/Invoke table and call sites):
  `WirelessSetFWU.DeviceInterface` wraps the DLL exports, and `FormFWUStep1` calls
  them.
- `DeviceUpdater.resources` holds the device table (VIDn/PIDn, DevTypeN 4 =
  receiver, 1 = mouse, FeatureReportLenN 91, BLVID/BLPID 1532:110e) and both
  firmware images as Intel HEX lines (Dev1FWLine* receiver, Dev2FWLine* mouse;
  DockFWLine* and the Nordic package FWPKTData for the Naga V2 HyperSpeed). They
  carry the device side of every command (Keil-built, raw, no symbols). To
  reproduce the addresses: join a group's lines in key order, load them as Intel
  HEX (the receivers start at 0x10000, the mice at 0x27000, the DeathAdder V3 Pro
  mouse at 0x20010000; FWPKTData is a raw image for 0x27000), and import the
  binary into Ghidra with the raw-binary loader, language ARM:LE:32:Cortex and
  that base address. Firmware addresses are labelled with the image they belong
  to.

## Transport

- The reports live on **USB interface 0**, the boot-mouse interface. Its report
  descriptor (a mouse collection, usage 0x0001/0x0002, no report IDs) ends with
  a 90-byte vendor feature report (usage page 0xff00, `95 5a b1 01`). Every
  firmware image lists it first in its descriptor table, bound to the interface
  object for interface 0 / endpoint 0x81 (Naga Pro mouse: object 0x54b10, record
  0x548a8 -> descriptor 0x54848; receiver: 0x1be0c, 0x1b9ac -> 0x1b94c; the
  other images are cited in their specs). The receiver's interface 2 also has a
  mouse collection (report ID 10) without the feature report, so specs match
  interface 0 and usage 0x0001/0x0002.
- On hidraw a request is a 91-byte buffer: byte 0 is the report ID (0), then
  the 90-byte report (the DLL's 0x5b-byte buffers; FeatureReportLen 91). The
  updater finds the interface by its feature report length (HidP_GetCaps check
  at 0x10002760, OpenDevice 0x10002e00), not by interface number.
- Exchange (transfer 0x10002550): fill the checksum, SET_REPORT (HidD_SetFeature,
  up to three tries), then repeatedly wait `delay` ms and GET_REPORT until the
  answer carries the same transaction id, class and id with status 02. Status
  00 or 01 means keep polling; anything else ends the round, and the whole
  request is sent again, up to three rounds (return 6). Each export picks its
  own poll count and delay (below). The firmware works on the report in place:
  the answer is the request with the status, arguments and checksum replaced.

## Report (90 bytes, as the firmware sees it)

| Offset | Field | Notes |
|---|---|---|
| 0 | status | host sends 00 |
| 1 | transaction id | 00 in every updater request; receivers route by bit 7 |
| 2-3 | caller field | SendCmd 0x10003c20 copies two caller bytes here; 00 00 everywhere except the HyperSpeed updater's Nordic programming packets (ff ff) |
| 4 | protocol type | always 00 |
| 5 | data size | argument bytes in use; most firmware handlers leave it as sent |
| 6 | command class | |
| 7 | command id | in the firmware handlers, ids with bit 7 set read and the others write |
| 8-87 | arguments | 80 bytes |
| 88 | checksum | XOR of bytes 2-87 (0x100024f0) |
| 89 | reserved | 00 |

Status (mouse dispatcher, Naga Pro firmware 0x49534; receiver 0x190b4):

| Status | Meaning |
|---|---|
| 00 | new request |
| 01 | busy: set before the handler runs, and while the receiver waits for the mouse |
| 02 | done |
| 03 | failed: checksum wrong (XOR of 2-88 is not 0), or an argument a handler refuses |
| 04 | receiver only: no mouse linked in the addressed slot |
| 05 | class or id not supported |

The firmware recomputes the checksum of every answer (0x49534) before it sets
02. A receiver only takes reports whose status is 00 or 01.

## Receiver routing

A HyperSpeed receiver runs the same dispatcher shape (Naga Pro receiver 0x190b4;
Naga V2 Pro 0x197d4, Basilisk V3 Pro 0x19cb0, DeathAdder V3 Pro 0x19924, Naga V2
HyperSpeed 0x197e8). Requests of class 00, 0f and fe first go to its own
handlers (Naga Pro receiver 0x18cfc, 0x18b64, 0x19198); a request they leave at
status 01, and every other class, is copied (88 bytes) to the radio link
`transaction id >> 7` (slot 0 or 1).
If that slot's bit is clear in the link mask (RAM 0x200000a8 + 0x0c) the status
becomes 04; otherwise the mouse's answer comes back through the same report.
The updater itself never relays: it asks the receiver for its own version (00 93)
and updates the mouse on the cable.

## Commands QindaMouse sends

Request bytes are the 91-byte hidraw buffer (report ID first); `…` is zeros up
to the checksum at buffer byte 89. Poll timing: 20 ms before each GET_REPORT, as
GetFWVersion, up to 10 polls per round, three rounds.

| Request | Bytes | Answer | Source |
|---|---|---|---|
| mouse firmware version | `00 00 00 00 00 00 08 00 87 … 8f 00` | args 0-3 = major, minor, patch, 0; shown as `{0}.{1:02}.{2:02}` | GetFWVersion 0x10002a20 (5 polls, 20 ms; reads args 0-7, the .NET GetDevFWVer formats 0-2); Naga Pro firmware 0x4700c, constant 0x54738 = `02 03 02 00` |
| receiver firmware version | `00 00 00 00 00 00 08 00 93 … 9b 00` | args 0-3 as above | GetFWVersion with DevType 4; receiver 0x18cfc (00 91 is the same), constant 0x1d023 = `02 03 02 00` |
| linked slots (receiver) | `00 00 00 00 00 00 03 00 ba … b9 00` | args = 02, slot 0 linked, slot 1 linked | receiver 0x18cfc |
| serial number | `00 00 00 00 00 00 16 00 82 … 94 00` | args 0-21: the 22-byte serial buffer (the driver reads ASCII up to the first NUL) | Naga Pro firmware 0x4700c (22 bytes from RAM 0x20003445; the factory handler at 0x30ce8 has its own read and write ids for that buffer); Naga V2 HyperSpeed mouse reads them from flash 0x8b000 (0x3912c) |
| battery | `00 00 00 00 00 00 02 07 80 … 85 00` | args 1 = level, 0-255 | Naga Pro firmware 0x49674; 0x29610 stores percent x 255 / 100 (255 at 100 %), 0x2cce0 converts back with x 100 / 255 |
| charging | `00 00 00 00 00 00 02 07 84 … 81 00` | args 1 = 1 on external power | 0x49674 (input 0x1a, the one the battery monitor at 0x2c9e8 checks before its low-battery shutdown); absent on the AA-powered Naga V2 HyperSpeed (0x3a1ac answers 05) |
| active onboard profile | `00 00 00 00 00 00 01 05 84 … 80 00` | args 0 = profile number (1-based) | Naga Pro firmware 0x4998c (RAM 0x20003498 + 2); DeathAdder V3 Pro (0x2001f8a4) and Naga V2 HyperSpeed (0x3a3ec) answer 03 |

On a receiver the driver first reads 00 93 and 00 ba, then addresses slot 0
(transaction 00) or, if only slot 1 is linked, slot 1 (transaction 80; byte 1
is outside the checksum). Over the cable the transaction id is 00.

Example answer, Naga Pro firmware 2.03.02 on the cable:
`00 02 00 00 00 00 08 00 87 02 03 02 00 … 8c 00`.

## Other commands in the updaters

| Command | Export / caller | Bytes | Status |
|---|---|---|---|
| 00 04 set device mode | EnterDeviceMode 0x100029a0 (5 polls, 2 ms), sent with mode 01 by `buttonUpdate_Click` before an update | args `mode, 00` | **Do not send.** Mode 01 restarts into the bootloader (receiver 0x18cfc writes 0xaaaaaaaa to 0x20007ffc and requests a reset through AIRCR 0x05fa0004); the device re-enumerates as 1532:110e. |
| 00 0b restore defaults | BackToDefult 0x10003ba0 (2 polls, 200 ms), sent after a mouse update when `BacktoDefault2` is 1 (Naga Pro, Naga V2 Pro) | args `01` | **Do not send** (resets the mouse's settings). The receiver relays it. |
| 00 86 edition | GetEditionID 0x10004f20 (2 polls, 20 ms), never called by the .NET app | answer args 1 | Not used. |
| 05 04 set active profile | SetActiveProfile 0x100043b0 (3 polls, 200 ms), never called by the .NET app | args `profile` | Firmware 0x4998c: 1-based, 0 answers 03, a profile missing from the profile mask (RAM 0x20003498 + 4) answers 03 (switch routine 0x50bf8). Not implemented. |
| 10 01 erase, 10 02 program, 10 83 verify, 10 05 exit, 10 80 product id | DFUErase 0x100037b0, DFUProgram 0x10003910, DFUVerify 0x10003a20, DFUExit 0x10003b40, GetDevPIDInBootloader 0x10002820 | addresses and lengths big-endian | **Do not send.** Bootloader only (1532:110e, listed in `registry.BOOTLOADERS`). |
| 0a 00 enter Nordic DFU, 0a 02 program, 0a 80 region information, 0c 00 finish | `backgroundWorkerNordicENTERBL/NordicProgram/GetRegionInfor/VerifyNordicFW` through SendCmd 0x10003c20 | | **Do not send** (radio chip firmware update). |
| WinUSB control and pipe transfers | ControlIn 0x10003ee0, ControlOut 0x10003f70, OutData, ReadData, CheckPipeID; GetBLFWVERInBootloader 0x10003690 reads a string descriptor | | **Do not send.** They talk to the bootloader's WinUSB interface during an update. |
| PS4 controller paths | GetPS4FWVerion, EnterPS4Bootloader (DevType 7, PIDs 1000/1100) | | Not used by these mice. |

The HyperSpeed updater updates the Naga V2 HyperSpeed mouse over Bluetooth LE
DFU (`MouseDfuNam` DfuNagaV2HS), outside HID. `MouseVID/MousePID` 068e:00b5 in
its resources picks pictures and texts (`ConectDFUMS_Load`, `FormSummary_Load`)
and is never used to open a HID device.

## Firmware command map (decoded, not implemented)

Naga Pro mouse firmware 0x49534 dispatches by class: 00 (0x4700c), 02 (0x452e4),
04 (0x476c4), 05 (0x4998c), 06 (0x48cdc), 07 (0x49674), 0b (0x49b10), 0f (0x466cc),
fe (0x46f1c); anything else answers 05. The Naga V2 Pro adds class 15; the
DeathAdder V3 Pro answers 03 to class 0f (no lighting); the Naga V2 HyperSpeed
mouse has no class 06 or 0f.

- Class 04 (0x476c4) holds X/Y stage values, DPI stages by their shape.
  Argument 0 selects the storage: 00, or a profile
  number (profile records of 0x2a1 bytes from RAM 0x200034b5). 84: args 1 =
  active stage (1-based). 85: args 1-4 = X, Y (big-endian). 82: args 1 = stage
  -> args 2-5 = X, Y. 86: args 1 = active stage, args 2 = stage count, then 7
  bytes per stage: number, X, Y, one more 16-bit value. Writes 00-06 go through
  the TBH table at 0x476e2 (targets 0x47710, 0x48c0a, 0x47fd4, 0x47996, 0x48918,
  0x48b8a, 0x482dc), not decoded. How storage 00 relates to the active profile is
  not established.
- Class 00: 85 reads a byte of the active profile (+0xb4 or +0xb5 depending on
  RAM 0x20002752), 8e/0e read and write it per storage; what it controls is not
  decoded. 84 reads a byte at RAM 0x2000274e, 81 the first two bytes of the version
  constant, 8d the four bytes before the serial buffer.
- Class 05, profiles: 81 lists the profile numbers in the mask, 84/04 above,
  02/03/08/88 manage profile data (not decoded).
- Class 07, power: 80, 84 above; 81/01, 82/02, 83/03 read and write power
  settings (a byte at +9, a byte at +10, a 16-bit value at +7 of RAM 0x20003474;
  the meaning is not decoded); 8d/0d per-profile records.
- Classes 02, 0b and 0f were not analysed (0f is refused by the DeathAdder V3
  Pro and absent from the Naga V2 HyperSpeed mouse, the two models without
  lighting).
- Class 06 (0x48cdc) runs storage (flash) operations, class fe (0x46f1c)
  writes sensor registers and runs factory functions. **Do not send.**
- Receiver class 00 (0x18cfc) also has 92/12 and 95/15 (stored records),
  9f (reads 0xf000), b8 (link mask), bf (link mask and the paired device ids at
  RAM 0x20002350 + 6 and + 8), bc/3c, 8d/0d, c3, c5, c6, and pairing control:
  41 and 46 set pairing flags, 42 forgets the paired id it is given
  (**do not send**). Ids it does not handle, including 04 with a mode other than
  01, 05 or 08 and 0b with an argument other than 05, are relayed to the mouse.

## Quirks

- The USB string table holds a 15-digit `000000000000000` serial placeholder
  (Naga Pro firmware 0x5515b); the driver treats an empty, erased or all-zero
  serial as absent.
- Answers keep the request's data size byte except where a handler sets it
  (05 81 does).
- 1532:110e is the bootloader of every one of these devices (BLVID/BLPID);
  discovery skips it.

## Gaps

- No writes: buttons, DPI, polling, lighting, macros and profile switching are
  not implemented. Synapse 3/4, which configures these mice, is a web
  installer only (catalogue entry 67), so the host side of those commands is
  not available; the firmware side is listed above.
- Bluetooth connections (bus 5) are not matched.
- Button layouts in the specs come from the shells, not from firmware: button
  records are not decoded, so every button reads as factory default.
