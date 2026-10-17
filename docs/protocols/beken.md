# Beken BK3633 mouse protocol

Driver: `qindamouse/drivers/beken.py` (family `beken`). Mice on Beken BK3633
2.4 GHz/BLE controllers configured through the "5 Profile-BK3633" HID library
(PDB `E:\Work\Hiddriver\Wirless(5 Profile-BK3633_stdcall_...)\HidDriver.pdb`):
the Mad Catz M.M.O. 7+ and the Attack Shark mice of the "R1 SOFT" and "X3
SOFT" tools. USB vendor 1d57 is the Beken reference design's; rebrands use
their own (Mad Catz 0738).

## Sources

| Tool | What was read |
|---|---|
| Mad Catz H.U.D. 1.0.38 (.NET 8 WPF), M.M.O. 7+ package 2026-09-14-B | `mcz.allinone.devices.dll` 1.0.1.1, namespace `MOJO7`: `Api.DriverApi` (P/Invoke declarations, structs `PROFILE`, `RATE`, `SENSOR`, `LIGHT`, `KEYS`, `BUTTON_INFO`, `MACRO`, `MACRO_KEY_INFO`, enums `BUTTON_FUNCTION_TABLE`, `KEY_SETTING_INDEX`, `LIGHT_MODE`, `RATE_ENUM`, `MACRO_CODE_TYPE`, `MACRO_ACTION_TYPE`), `Constant` (factory records), `Device`, `Model.*`, `ViewModel.*`, `Service.DeviceService`; the WPF resources (BAML views, pictures). Read with REA's managed-metadata tools and a metadata/CIL reader written for this work. |
| `MOJO7/Api/hiddriver.dll` (= `hidDriver_dongle.dll`), the H.U.D.'s native HID layer | Exports `Set_VIDPID`, `Open_FeatureDevice`, `Send*`/`Query*`, decompiled with REA/Ghidra (addresses below are its image base 0x10000000). |
| M.M.O. 7+ "Ver1.22 Upgrade" `Update.exe` (MFC, hidapi) | Device ids and the update entry; see "Do not send". |
| Attack Shark Software 1.0.0.2 (`AttackShark.exe`, duilib), package "ATTACK SHARK R1 SOFT" setup 1.1 | 18 model pages `CMS_1_Page` .. `CMS_18_Page`; `res/main.xml` names them; `res/MS/MS_n/*.xml` per-model pages. `hiddriver_1..18.dll` are one generic build (`SetFeature`/`GetFeature` only); the records are built in the exe. |
| Attack Shark X3 1.0 (`X3.exe`, duilib), package "ATTACK SHARK X3 SOFT" | The older single-model tool for the X3 (PDB path `...\G9\3395\X3\`). |
| Quick Start Guide (M.M.O.7+) web version, M.M.O. 7+ Troubleshooting guide v3.1 | Control layout, DPI defaults (800/1600/3200/6400, 4 levels, max 26000), re-pairing. |

The Attack Shark tools use the same report ids and lengths
(`04 38`, `05 0f`, `06 09`, `09 83`, `0c 0a`), the same read request
(`A0 id length 00 head`, then polling `A0` for byte 1 = 1: AttackShark.exe
0x499220), the same key-function codes (X3.exe key table 0x41c4a8) and the
same notifications (X3.exe 0x4132d0) as the Mad Catz library. What differs per
model is data: the key table length and slot count, the DPI encoding of the
sensor record and the packing of the lighting record.

## Transport

The configuration interface is a vendor HID collection: top-level usage page
`000a` usage 0 carries the input notifications and usage page `000b` usage 0
the feature reports. The library opens the HID device whose
`HIDP_CAPS.UsagePage` is 0x000b (feature) or 0x000a (notifications) with
`Usage` 0 and the configured VID/PID (hiddriver.dll 0x10002950; Attack Shark
`hiddriver_1.dll` 0x10001e0f/0x10001e72). Specs match `usage_page` `000b`.

| Record | Id | Report bytes | Notes |
|---|---|---|---|
| read request / ready | `a0` | 8 | `a0 id length 00 head 00 00 00`; reading `a0` back gives byte 1 = 1 when the record is ready |
| sensor (DPI, lift, angle snap, ...) | `04` | 56 (`0x38`) | per profile |
| lighting | `05` | 15 (`0x0f`) | per profile |
| polling rate | `06` | 9 | per profile, value + complement |
| wake mode | `07` | 8 | device-wide (Mad Catz) |
| key table | `08` | Mad Catz 95 written in two chunks, 93 read; Attack Shark 59 (`0x3b`) | per profile |
| macro | `09` | 131 (`0x83`) logically, written in three 64-byte chunks | per macro slot |
| one profile, everything | `0a` | 255 | read only (Mad Catz firmware 1.19+) |
| firmware version | `0b` | 8 | read only |
| active profile | `0c` | 10 | `id ~id count ~count` |
| key table, shift layer | `18` | as `08` | Mad Catz |
| notifications | `03` (input) | | see below |

### Records

A record is `[id, length, head, body..., sum_hi, sum_lo]` padded with zeros to
the report length. `head` is the profile number (1-5, 1-based) or the macro
index; the sum is the 16-bit sum of the body (it excludes id, length and head),
high byte first (hiddriver.dll `SendSensorSetting` 0x10004070,
`SendLight` 0x10003a50; AttackShark.exe 0x4970d0). Example, the Mad Catz
factory sensor record of profile 1 (`Constant.SENSOR_DEFAULT`):

    04 38 01  00 00 0f 00 00  04 08 10 20 00 00 00 00  04 08 10 20 00 00 00 00  02
    ff 00 00 ff 40 00 ff ff 00 00 ff 00 00 ff ff ff 00 00 00 ff 00 00 00 ff  03  0a c2  00 00 00 00

Rate, profile and wake records carry values followed by their complements and
no sum: `06 09 p code ~code`, `0c 0a id ~id count ~count`,
`07 08 mode ~mode 01 fe` (hiddriver.dll `SendPRate` 0x10003e40,
`SendProfileId` 0x10003f60, `SendWakeMode` 0x10004240).

Key tables and macros are longer than one report and are sent in chunks:
`[id, 4 + n, head, chunk, n payload bytes]`, 60 payload bytes per chunk, where
the payload is the record's body followed by its sum. Mad Catz key tables
(90 + 2 bytes) go as two 95-byte reports `08 40 p 00 ...` and `08 24 p 01 ...`
(`SendKeys` 0x10003510; shift layer `18`, `SendKeys_Fn` 0x100037b0); macros
(126 + 2 bytes) as three 64-byte reports `09 40 i 00`, `09 40 i 01`,
`09 0c i 02` (`SendMacro` 0x10003ba0). X3.exe sends `09 40` for the last chunk
too when on the cable (0x413570).

### Reading

`QueryX` (hiddriver.dll 0x100031d0-0x100034c0) sends `a0 id length 00 head`
(up to five times, 100 ms apart), reads feature `a0` until byte 1 is 1 (twice,
100 ms apart), waits 200 ms (100 ms for the version and wake records) and
reads feature `id` with that length. The reply is the record as written:
`[id, length, head, body ...]`.

| Query | Request | Reply |
|---|---|---|
| sensor | `a0 04 38 00 p` | 56 bytes, body from byte 3 |
| lighting | `a0 05 0f 00 p` | 15 bytes |
| rate | `a0 06 09 00 p` | 9 bytes: `06 09 p code ~code` |
| keys / shift keys | `a0 08 5d 00 p` / `a0 18 5d 00 p` | 93 bytes: 90 key bytes from byte 3 |
| macro | `a0 09 83 00 i` | 131 bytes |
| one profile | `a0 0a ff 00 p` | 255 bytes, see below |
| firmware | `a0 0b 08 00 00` | 8 bytes |
| active profile | `a0 0c 0a 00 00` | 10 bytes |
| wake mode | `a0 07 08 00 00` | 8 bytes |

### Notifications and acknowledgements

The mouse sends input report `03 id type b3 b4` on the 0x000a collection.
Byte 1 is the model id on Attack Shark firmware (R1 `10`, X3 `4d`; the X3
tool's firmware sends `00` on DPI notices and `10` on battery and acks); the
Mad Catz library posts bytes 1-2 and 3-4 as two 16-bit values
(hiddriver.dll 0x10002630), so its battery notice `0x4010` is type `40` with
byte 1 `10`. AttackShark.exe 0x496710 and X3.exe 0x4132d0 switch on byte 2:

| Type | Meaning | b3, b4 |
|---|---|---|
| `10` | DPI stage changed on the mouse | stage 1-8 |
| `20` | (stored as the polling value) | 1-8 |
| `40` | battery | b3 state (receiver: 3 charging; cable: 2 full), b4 level 0-10 (x 10 %) |
| `50` | write result | b3 0 = accepted |
| `60` | battery level | 1-10 |
| `70` | lighting mode changed | b3 >> 4 |
| `80` | profile changed on the mouse | profile 1-5 |

On the Attack Shark receiver the notifications and the feature collection
are opened by the same device path (AttackShark.exe 0x4130c0), so on Linux
they arrive on the configuration hidraw node.

Acknowledgements and resends: every Mad Catz `Send*` export sends its reports,
waits 400 ms after each one the OS accepted and repeats the whole record up to
ten times until an acknowledgement arrives (`SendSensorSetting` 0x10004070);
the H.U.D. adds 200 ms between records. The Attack Shark tools send once on
the cable (the R1 page repeats a report the OS refused up to five times, 200 ms
apart) and resend up to ten times on the receiver until the `50` ack (R1 every
300 ms; X3 every 500 ms, macro chunks 1000 ms). The driver does the same per
link, re-sends a rejected record, and counts a record as written after ten
sends without an acknowledgement, as the vendor libraries do.

## Key records

Each key is three bytes `[function, b1, b2]` (H.U.D. `BUTTON_INFO`:
`ButtonFunction`, `ModifyKeyCodeType`, `KeyIndex`). Function codes
(`BUTTON_FUNCTION_TABLE`; X3.exe's picker table 0x41c4a8 maps onto the same
codes):

| Code | Function | QindaMouse action |
|---|---|---|
| 00 | blocked; the Mad Catz "Disable" | `disabled` (Mad Catz) |
| 01 | off; the Attack Shark "Button Off" | `disabled` (Attack Shark) |
| 02 03 04 | left, right (menu), middle (universal scrolling) | `mouse` |
| 05 06 | back (IE backward), forward (IE forward) | `mouse` |
| 07 | double click | `double-click` |
| 08 | fire button | `fire` |
| 09 0a 0b 0c | scroll up, down, tilt left, right | `scroll` |
| 0d 0e 0f | DPI cycle, up, down | `dpi` |
| 10 | easy-aim DPI: `00 dpi/50` up to 12750, `01 dpi/100` above (H.U.D.); the Attack Shark picker writes `00 03` | `dpi` shift |
| 11 | shortcut: `b1` modifiers (1 Ctrl, 2 Shift, 4 Alt, 8 Win), `b2` HID usage | `key` |
| 12 | macro | `macro` |
| 14 | Windows key | `key` (Left GUI) |
| 15-26 | player, previous, next, play/pause, stop, mute, volume up, down, calculator, e-mail, favourites, browser forward, back, stop, my computer, refresh, home, search | `consumer` (AL/AC usages) |
| 27 | Fn (shift layer) | — |
| 28 | report-rate cycle | `polling-cycle` |
| 34 35 36 | profile cycle, up, down | `profile` |
| 3c | RF mode keying | — |
| 3d 3e | left / right "action" button | — |

## Mad Catz M.M.O. 7+ (`madcatz-mmo-7-plus`)

The H.U.D. plugin is `MOJO7` (model name "M.O.J.O 7+"). Cable `0738:0c19`,
2.4 GHz receiver `0738:1c02` (`Service.DeviceService` constants); Update.exe
also looks for `1d57:fa61`, the BK3633 reference id the mouse can show up as.
Five onboard profiles (`Device.LoadProfiles`); records 04, 05, 06, 08, 18 exist
per profile, 07 is global. Firmware 1.19 and later are read with one `0a`
record per profile; older firmware with the per-record queries.

### Key table (08 normal layer, 18 shift layer)

30 three-byte slots (`KEYS.ButtonSetting`, `KEY_SETTING_INDEX`;
`KeysModel.SetValue` names them). Slots 3, 4, 20, 24, 25 are unused and written
as `00 00 00`; 21-23 are mapped but never shown.

| Slot | Control (H.U.D. name) | Factory (`KEYS_DEFAULT`) | Spec id (mmo-12-side) |
|---|---|---|---|
| 0 | left button (LeftClick) | `02` | `left` |
| 1 | right button (RightClick) | `03` | `right` |
| 2 | wheel click (WheelClick) | `04` | `middle` |
| 5 | profile button, outer edge of the left button (SwitchProfile) | `34` cycle | `fire` |
| 6 | left action pad, left of the DPI button (LeftActive) | `3d` | `dpi-down` |
| 7 | right action pad, right of the DPI button (RightActive) | `3e` | `profile` |
| 8 | DPI button behind the wheel (DpiLoop) | `0d` cycle | `dpi-up` |
| 9 | shift button, right side (FN) | `27 FnType 00` | — |
| 10 | lower front thumb key (Button1) | `11 00 22` "5" | `side-10` |
| 11 | forward, front of the thumb panel's top edge (ForwardClick) | `06` | `side-1` |
| 12 | back, rear of the top edge (BackwardClick) | `05` | `side-3` |
| 13 | lower rear thumb key (Button2) | `11 00 23` "6" | `side-12` |
| 14 | thumb-rest tip key (Button3) | `11 00 24` "7" | `side-11` |
| 15 | 5D button forward (Button4) | `11 00 20` "3" | `side-4` |
| 16 | 5D button down (Button5) | `11 00 1f` "2" | `side-8` |
| 17 | 5D button up (Button6) | `11 00 1e` "1" | `side-2` |
| 18 | 5D button back (Button7) | `11 00 21` "4" | `side-6` |
| 19 | 5D button press, precision aim (AccurateClick) | `10 00 07` aim 350 | `side-5` |
| 26 | thumb wheel left (WheelLeft) | `0b` | `side-7` |
| 27 | thumb wheel right (WheelRight) | `0c` | `side-9` |
| 28 | wheel down (WheelDown) | `0a` | `wheel-down` |
| 29 | wheel up (WheelUp) | `09` | `wheel-up` |

Positions come from the callouts of `keyassignpageview.baml` on the H.U.D.'s
top and side pictures; the 5D directions are relative to the thumb (forward
= toward the cable, up = toward the top of the mouse).

Functions the H.U.D. offers (`KeyAssignPageViewModel` .cctor): Disable
(`00 00 00`), left/right/middle/back/forward, scroll up/down/left/right, DPI
cycle/up/down, precision-aim DPI (`10 00 dpi/50` up to 12750, `10 01 dpi/100`
up to 25500), keyboard key with Ctrl/Shift/Alt/Win (`11 mods usage`), macro
(`12 00 id`), profile cycle (`34`), left/right action (`3d`/`3e`), media
(`16`-`1c`), e-mail, favourites, browser forward/back/stop/refresh/home/search
(`1e`-`22`, `24`-`26`), and "Word"/"System" entries that are fixed shortcuts
(cut `11 01 1b`, copy, paste, new tab `11 01 17`, delete `11 00 4c`, Win+E
`11 08 08`, desktop `11 08 07`, Alt+F4 `11 04 3d` ...). Not offered for this
mouse: `01`, `07`, `08`, `14`, `15`, `1d`, `23`, `28`, `35`, `36`.

The shift button's record is `27 t 00`: `t` 0 = hold to shift, `5a` = press to
toggle (`KeysModel.SetFnType`, FnType HoldPress/ShortPress).

### Sensor record body (47 bytes, `SENSOR` minus `ProfileId`)

| Byte | Field | Values |
|---|---|---|
| 0 | Lift | lift-off distance: 0 = 1 mm, 1 = 2 mm |
| 1 | AngleSnap | `11` on, `01` off |
| 2 | DpiFlag | enabled stages, always `(1 << n) - 1` |
| 3 | Reserve | |
| 4 | CenterOffset | sensor rotation 0-4 = −30°, −10°, 0°, +10°, +30° |
| 5-12 | DpiX[8] | DPI / 200 (1-130: 200-26000); the H.U.D. uses stages 1-4 |
| 13-20 | DpiY[8] | as X unless X/Y is split |
| 21 | CurrentDpiLevel | 1-based |
| 22-45 | DpiLevelIndication | RGB per stage (round-tripped; no colour picker) |
| 46 | DpiIndicationType | 1 or 3 (no control) |

### Lighting record body (8 bytes)

`mode, speed, brightness, R, G, B, sleep, 0`: mode 0 off, 1 on, 2 breathing,
3 spectrum cycling, 4 colourful breathing (the H.U.D. reads the low nibble:
`LIGHT_DEFAULT` holds `22`); speed 1 (fastest) to 5, shown as `6 - speed`;
brightness 1-8. Off shows no controls, on brightness and colour, breathing all
three, the cycling modes brightness and speed. The sleep byte has no control
and is written back as read.

### Macro record (09)

`head` is the macro id (1, 2, ...: the H.U.D. gives each bound button the
lowest free id); body (126 bytes): loop type (0 count, 1 until pressed again,
2 while held), 3 reserved bytes, repeat count, name (20 bytes UTF-8, zero
padded), number of entries used, 50 entries `(attr, key)`:

| Entry | attr | key |
|---|---|---|
| key down / up | `01` / `81` (release bit 7; the H.U.D. always writes delay 1) | HID usage |
| mouse button | as keys | `f0` left, `f1` right, `f2` middle, `f3` back, `f4` forward, `f5`/`f6` tilt, `f7`/`f8` wheel |
| delay | count | `01` = 25 ms, `02` = 50 ms, `03` = 100 ms units |
| link | next macro id | `fe`, ends a record whose macro continues in that id |

The key that plays it is `12 00 id`; the H.U.D. reads only the macros the key
tables refer to. QindaMouse offers ids 1-20 (the tool states no limit) and
writes macros of up to 49 entries (one record); linked macros are read.

### Write order

Key save: every changed macro, the normal key table twice (identical), then
the shift layer. Profile apply and restore: keys, keys again, shift keys,
lighting, sensor, rate, 200 ms after each (`Device.SendProfile`). The active
profile is written with `0c 0a id ~id 05 fa` when it differs.

### Restore defaults

`Device.ResetToFactory` sends the `Constant` records with the current profile
number: `KEYS_DEFAULT` (twice), the same table for the shift layer,
`LIGHT_DEFAULT`, `SENSOR_DEFAULT`, `RATE_DEFAULT` (1000 Hz). These are ordinary
record writes, so QindaMouse restores defaults through the spec's `factory`
values and button defaults instead of a command: DPI 800/1600/3200/6400 at
level 2, 1000 Hz, breathing red at full brightness. Two differences: the
H.U.D. resets the current profile only, and its restore record sets the
rotation byte to 0 while its new profiles use 2 (0°); the spec's default is 2.

### Settings (spec `settings`)

| Id | Record, byte | Values |
|---|---|---|
| `lod` | 04 byte 0 | 0 = 1 mm, 1 = 2 mm |
| `angle-snapping` | 04 byte 1 | `11` on, `01` off (`00` reads as off) |
| `rotation` | 04 byte 4 | 0-4 = −30°, −10°, 0°, +10°, +30° |
| `shift-mode` | 08 and 18, slot 9 byte 1 | 0 hold, `5a` press to toggle |
| `wake` | 07 | 1 movement, 0 key press; device-wide, firmware 1.19+ (`Device.LoadWakeMode`) |

## Attack Shark R1 and X3 (`attackshark-r1`, `attackshark-x3`)

Attack Shark Software 1.0.0.2 has 18 model pages; `res/main.xml` names them
(`option_device_N` = `res/MS/MS_N` = class `CMS_N_Page`, vftable RTTI) and each
page stores its cable id with the shared 2.4 GHz receiver `1d57:fa60`
(AttackShark.exe 0x40d8a7 ...):

| Page | Model | Cable | Model id | Page | Model | Cable | Model id |
|---|---|---|---|---|---|---|---|
| 1 | X6 | 2055 | `85` | 10 | X11 SE | 2125 | `07` |
| 2 | X3 | 201b | `4d` | 11 | X8 SE | 2120 | `02` |
| 3 | R1 | fa61 | `10` | 12 | X8 Plus | 2124 | `06` |
| 4 | X11 | fa55 | `55` | 13 | X8 PRO | 2126 | `08` |
| 5 | X3 MAX | 201c | `4e` | 14 | G3 | 2122 | `04` |
| 6 | X1 | 2111 | `b1` | 15 | G3 PRO | 212c | `0e` |
| 7 | X11 PRO | 211d | `be` | 16 | V3 PRO | 2155 | `e5` |
| 8 | X3 PRO | 211f | `01` | 17 | V6 | 2224 | `24` |
| 9 | V5 SE | 2121 | `03` | 18 | V3 | 215a | `ea` |

The older X3 tool (X3.exe) uses `1d57:fa61` for the X3 (0x4080a3), the id
the newer tool gives the R1, and Mad Catz Update.exe also looks for it: it is
the BK3633 reference id. The tool tells mice behind the receiver apart by
byte 1 of the first notification (0x4137b0); the R1 page also checks the
firmware version's high byte against the model id (0x498b55). The driver's
`probe` does both, read-only; the R1 spec refuses a mouse whose version names
another model. Bluetooth (`045e:0040` R1, `045e:004d` X3) goes through the
Windows GATT API and is not supported.

Only these are specs so far: the other 16 pages differ in sensor tables and
key layouts that were not decoded.

### Reading

The R1 page reads (0x4989f0, request 0x499220: 100 ms, `a0`, on the receiver
500 ms): version `0b`; if its high byte is the model id, the rate, lighting,
sensor (then 50 ms) and key records (`a0 08 3b 00 01`) and the macro of every
key bound to one; otherwise one `0a` record of 0x80 bytes with the rate at
byte 3, sensor fields from 5, lighting from 55 and keys from 65 (the Mad Catz
offsets). The X3 pages and X3.exe never read the mouse: they keep the profile
on the PC and write whole records. The X3 spec reads like the R1; when the
mouse does not answer, it starts from the tools' factory records
(AttackShark.exe 0x48f380) and says so in the device info, and no raw backup
is taken.

### Key table (08, 59 bytes)

`08 3b 01` + 18 slots + sum, one report (R1 0x497740, X3 0x48e630).
`btn_key_N` is slot N-1 (0x492b50).

| Slot | R1 control | X3 control | Factory | Spec id (sym-6) |
|---|---|---|---|---|
| 0 | left | left | `02` | `left` |
| 1 | right | right | `03` | `right` |
| 2 | wheel click | wheel click | `04` | `middle` |
| 3 | DPI key behind the wheel | (hidden) | `0d` | `dpi` (R1) |
| 4, 5 | (hidden) | (hidden) | `3c`, `0f` | — |
| 6 | front side button | front side button | `06` | `forward` |
| 7 | rear side button | rear side button | `05` | `back` |
| 8-15 | (hidden) | (hidden) | `01` (X3 slot 8: `3c`) | — |
| 16, 17 | (hidden) | (hidden) | `09`, `0a` (X3: `0a`, `09`) | — |

The picker table (R1 0x4eba08, X3 0x4eb058, X3.exe 0x41c4a8) offers: Button
Off `01`, left/right/wheel/forward/backward, DPI cycle/up/down, double click
`07`, fire `08`, scroll up/down, shortcut `11 mods usage` (with Ctrl+X/C/V/O/
S/F/Y/A/P, Alt+F4, Alt+Tab, Win+D/R/L, Shift+Win+S entries), macro
`12 00 slot+1`, Easy Aim `10 00 03`, media player/play/stop/previous/next/
volume/mute (`15`-`1c`), browser home/forward/back/stop/refresh/search,
e-mail, calculator, my computer (`1d`-`26`), favourites (`11 03 12`). Table
only, not offered: `13`, `14` Windows key, `2b`, `29 00 03` (LED loop), `3c`
(RF mode), `34`-`36` (profile). A reply key matches a picker row only when
the row has no extra data; other `11` keys read as shortcuts and `12` as the
button's macro.

### Macros (09, one per button)

Head = key slot + 1 (R1 0x4974b0, X3 0x485d30). Body: repeat mode (0 play
N times, 1 until any key is pressed, 2 while held), 3 bytes, count 1-255,
20 zero bytes (no name on the mouse), entries used, 50 entries
`(attr, code)`: `attr` = delay / 10 with bit 0 set (so 20 ms reads back as
30 ms) and bit 7 for release; `code` = HID usage or `f1` left, `f2` right,
`f3` middle, `f4` forward, `f5` back. Delays of 1271 ms and more put
`(delay % 200) / 10` in the event and add `(delay / 200, 03)`. The reader
(0x499af0) also takes extension entries `01` x 50 ms, `02` x 100 ms,
`03` x 200 ms, `f6` (a pure delay of attr x 10 ms) and `fe` (continue in the
next macro). The editor allows 46 events. Three 64-byte reports `09 40 id c`;
on the receiver the last one is `09 0c`.

### Sensor record (04)

`04 38 01` + body + sum (R1 0x4970d0 / 0x4993c0; X3 0x4859d0; X3.exe 0x413fe0):

| Body byte | R1 | X3 (Attack Shark Software) | X3.exe |
|---|---|---|---|
| 0 | angle snap | angle snap (again) | lift-off |
| 1 | ripple | ripple | ripple |
| 2 | stage enable mask (`3f`) | mask | mask |
| 3 | range bits: stage i at v >= 221 | angle snap | angle snap |
| 4 | copy of byte 3 | motion sync | motion sync |
| 5-12 | PAW3311 code per stage | low byte of v - 1 | low byte of v - 1 |
| 13-20 | 1 for v 201-220 | high byte of v - 1 | high byte of v - 1 |
| 21 | current stage + 1 | current stage + 1 | current stage + 1 |
| 22-45 | 8 x RGB stage colours | colours | colours |
| 46 | `02` | `01` | `01` |

Options (0x495060): lift-off 0 = 1 mm, 1 = 2 mm; ripple, angle snap and
motion sync 0 off / 1 on. R1 DPI = 50 v up to v = 200 (10000), then
100 (v - 100) up to v = 280 (18000) (0x49393c); codes from the tables at
0x4eb674 (v 1-220) and 0x4eb4e4 (v 221-300). X3 DPI = 50 v, v 1-520 (26000).
Six stages are always on; the tools offer no stage switch, the driver enables
stages 1 to n like the Mad Catz record. Factory: 800/1600/2400/3200/5000 and
18000 (R1) or 26000 (X3), stage 2, colours red, green, blue, yellow, cyan,
magenta, orange, white; ripple on; motion sync off (R1) / on (X3).

### Lighting, sleep and debounce record (05)

`05 0f 01 [mode << 4] [(deep sleep & f0) | (9 - speed)]
[((deep sleep & 0f) << 4) | (brightness if mode is 1 or 5 else 8)] R G B
[sleep minutes] [debounce ms] sum` (R1 0x496da0, parser 0x4996e0; X3.exe
uses modes 1 and 9). R1 modes: 0 off, 1 static, 2 breathing, 3 neon, 4 colour
breathing, 5 static DPI, 6 breathing DPI (the DPI stage colour); brightness
1-8, speed 4-8; the page shows brightness and colour for 1, speed and colour
for 2, speed for 3, 4 and 6, brightness for 5. Sleep 1-60 min ("Sleep Time"),
deep sleep 1-60 min ("Deep Sleep Time"), key response time 2-25 ms. The X3
pages hide the lighting controls but send this record for its timers.

### Rate, profile, order

`06 09 01 code ~code` (125/250/500/1000 Hz = 8/4/2/1; never over Bluetooth);
`0c 0a 01 fe 01 fe` (onboard profile 1 of 1, sent only on a full rewrite).
Records go in the order 0c, 04, 05, 06, 08, 09, only the ones that changed
(0x496da0, diff 0x485320).

### Settings (spec `settings`)

| Id | R1 | X3 | Values |
|---|---|---|---|
| `angle-snapping` | 04 byte 0 | 04 byte 3 | 0/1 |
| `ripple-control` | 04 byte 1 | 04 byte 1 | 0/1 |
| `lod` | — | 04 byte 0 (X3.exe) | 0 = 1 mm, 1 = 2 mm |
| `motion-sync` | — | 04 byte 4 | 0/1 |
| `debounce` | 05 byte 7 | 05 byte 7 | 2-25 ms |
| `sleep` | 05 byte 6 | 05 byte 6 | 1-60 min |
| `deep-sleep` | 05 bytes 1-2, high nibbles | same | 1-60 min |

Restoring defaults writes the factory values above (the tools' "Reset
Profile" rewrites the factory records).

### Factory records (test vectors)

    R1 04: 04 38 01 00 01 3f 20 20 12 25 38 4b 75 d3 00 00 00 00 00 00 00 00 00 00 02
           ff 00 00 00 ff 00 00 00 ff ff ff 00 00 ff ff ff 00 ff ff 40 00 ff ff ff 02 0f b9
    X3 04: 04 38 01 00 01 3f 00 01 0f 1f 2f 3f 63 07 00 00 00 00 00 00 00 02 00 00 02
           ff 00 00 00 ff 00 00 00 ff ff ff 00 00 ff ff ff 00 ff ff 40 00 ff ff ff 01 0e 7f
    05:    05 0f 01 00 03 a8 00 ff 00 01 04 01 af
    R1 08: 08 3b 01 02 00 00 03 00 00 04 00 00 0d 00 00 3c 00 00 0f 00 00 06 00 00 05 00 00
           (01 00 00 x 8) 09 00 00 0a 00 00 00 87

### Not decoded

Notice type `20`; whether X3 firmware answers reads; Bluetooth requests
`a1 08`, `a2 08`, `a9 08 n`; the R1 factory keys of slots 16-17 (read past
the end of a 12-entry table); the other 16 pages.

## Windows features and QindaMouse support

Each spec's `windows` list records what the vendor software offers;
`python3 -m qindamouse.cli parity <id>` lists what is still missing. "Kept"
means the driver reads the field and writes it back unchanged.

### M.M.O. 7+ (H.U.D. 1.0.38)

| Feature | QindaMouse | Record / evidence |
|---|---|---|
| 21 bindable controls, normal layer | done (mmo-12-side ids, real labels) | 08; `KeysModel.SetValue` |
| Disable, mouse buttons, scroll 4 ways, DPI cycle/up/down | done | `KeyAssignPageViewModel` .cctor |
| Precision-aim DPI (value) | done (`dpi` shift, 50-12750 in 50s, then 100s to 25500) | `10 b1 b2`, `SetKeyAssignItem` |
| Keyboard key with Ctrl/Shift/Alt/Win; Word and System entries | done (`key`) | `11 mods usage` |
| Media, browser and e-mail functions (15) | done (`consumer`) | `16`-`26` |
| Profile cycle | done | `34` |
| Left/right action functions (`3d`/`3e`) | **missing**: no action kind for them; kept, and "Factory default" restores them | `KEYS_DEFAULT` |
| Shift layer (a second binding for every control) | **missing**: the core has no button layers; record 18 is kept | `SendKeys_Fn` |
| Shift button: hold or press to toggle | done (setting `shift-mode`) | 08/18 slot 9 `27 00/5a 00` |
| Macros: record/edit, delays, name, 3 repeat modes and count | done (ids 1-20, up to 49 entries) | 09, `MacroModel.ToStruct` |
| Macros longer than one record (linked) | read; written only up to 49 entries | `fe` link entry |
| DPI: 1-4 stages, 200-26000 in 200s, X/Y, current stage | done | 04 bytes 2, 5-21 |
| DPI stage colours | kept (the H.U.D. has no colour picker either) | 04 bytes 22-45 |
| Polling 125/250/500/1000 Hz | done | 06 |
| Lighting: 5 effects, colour, brightness 1-8, speed 1-5 | done | 05 bytes 0-5 |
| Lift-off distance 1/2 mm | done (setting `lod`) | 04 byte 0 |
| Angle snapping | done (setting `angle-snapping`) | 04 byte 1 (`11`/`01`) |
| Rotation angle −30°..+30° | done (setting `rotation`) | 04 byte 4 |
| Wake on movement / key | done (setting `wake`, firmware 1.19+) | 07 |
| Five onboard profiles, switching the active one | done | 0c |
| Profile names, import/export | host-side; QindaMouse has its own export and import | — |
| Profiles linked to programs | **missing** (`app-profiles`, the input service's job) | `AppLinkServiceBase` |
| Battery level; DPI/profile changes on the mouse | done (`status`) | notices `40`, `10`, `80` |
| Restore defaults | done (spec `factory`: the `Constant` records, written like edits) | `Device.ResetToFactory` |
| Firmware update | **missing** by design: do not send | below |

### Attack Shark R1 (Attack Shark Software 1.0.0.2, page 3)

| Feature | QindaMouse | Record / evidence |
|---|---|---|
| 6 bindable controls | done (sym-6) | 08 slots 0-3, 6, 7 |
| Button Off, mouse buttons, DPI cycle/up/down, double click, fire, scroll up/down | done (fire uses the firmware's own rate) | picker 0x4eba08 |
| Shortcut keys incl. the Word/System entries | done (`key`) | `11 mods usage` |
| Media, browser, e-mail, calculator, my computer (17) | done (`consumer`) | `15`-`26` |
| Easy Aim | done (`dpi` shift; the tool offers only 150, other values use the same encoding) | `10 00 03` |
| Macro per button: delays, 3 repeat modes, count, 46 events | done | 09, 0x4974b0 |
| DPI: 6 stages, 50-18000 (50s to 10000, then 100s), current stage, colours | done | 04 |
| Polling 125/250/500/1000 Hz | done | 06 |
| Lighting off, static, breathing, neon, colour breathing; colour, brightness, speed | done | 05 |
| Lighting static DPI / breathing DPI | **missing**: no effect names for them; read as "custom" and kept | 05 modes 5, 6 |
| Key response time 2-25 ms | done (setting `debounce`) | 05 byte 7 |
| Ripple control, angle snap | done (settings) | 04 bytes 0, 1 |
| Sleep time and deep sleep time, 1-60 min | done (settings `sleep`, `deep-sleep`) | 05 bytes 6 and 1-2 |
| Battery and charging | done (`status`) | notice `40` |
| PC-side profiles; one onboard profile | done (one profile; QindaMouse export/import) | 0c |
| Reset profile | done (spec `factory`) | 0x49a380 |
| Bluetooth mode | **missing**: the tool writes through the Windows GATT API | 0x40acd0 |

### Attack Shark X3 (Attack Shark Software page 2, X3.exe)

| Feature | QindaMouse | Record / evidence |
|---|---|---|
| 5 bindable controls | done (sym-6) | 08 slots 0-2, 6, 7 |
| Actions and macros as the R1 | done | as above |
| DPI: 6 stages, 50-26000 in 50s, current stage, colours | done | 04 |
| Polling | done | 06 |
| Lift-off 1/2 mm, ripple, angle snap, motion sync | done (settings; lift-off where X3.exe puts it) | 04 bytes 0, 1, 3, 4 |
| Key response time, sleep timers | done (settings) | 05 |
| Lighting | not offered by the tools | — |
| Battery and charging | done (`status`) | notice `40` |
| Reset profile | done (spec `factory`) | 0x48f380 |
| Bluetooth mode | **missing** (GATT) | 0x48b187 |

## Do not send

- `10 08 00 00 00 00 00 00` (feature report 10): the M.M.O. 7+ Update.exe
  sends it up to ten times, 100 ms apart, and waits 1 s (0x403073-0x4030bf);
  the mouse then re-enumerates as `a745:0033`, the BK3633 bootloader
  (`registry.BOOTLOADERS`).
- Anything to `a745:0033`: Update.exe erases and programs flash with 65-byte
  output reports `01 e0 fc ff ...` (0x403242, hid_write 0x4032d7, read
  0x403308) after checking the flash id (0x5006 / 0x2b00a, 0x40320f).
- The H.U.D. "check for update" path downloads an updater from
  `https://mcz_global.gitlab.io/allinone/MMO7+/fwupdate.json` and runs it.
