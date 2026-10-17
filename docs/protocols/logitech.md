# Logitech: HID++ 2.0 gaming mice and the G600

Drivers: `qindamouse/drivers/hidpp.py` (family `logitech-hidpp`) and
`qindamouse/drivers/logitech_g600.py` (family `logitech-g600`). Tests:
`tests/test_driver_logitech.py`.

Everything below comes from Logitech's own documents and software. Nothing
was taken from other Linux projects. Source tags used in this document:

| Tag | What it is |
|---|---|
| **[spec2012]** | `logitech_hidpp_2.0_specification_draft_2012-06-04.pdf`, from Logitech's public HID++ Google Drive folder (linked from github.com/Logitech/cpg-docs) |
| **[x0000]**, **[x0001]**, **[x0003]**, **[x0005]**, **[x8060]**, **[x8061]**, **[x8070]**, **[x8071]**, **[x2202]** | the per-feature PDFs in the same folder (`x0000_root_v2.pdf`, ..., `x8071_rgbeffects_v4.pdf`) |
| **[usages]** | `logitech_hidpp_hid_vendor_collection_usages.pdf` (same folder) |
| **[hidpp10]** | `Logitech_hidpp10_specification_draft_for_unifying_receivers.docx` (same folder) |
| **[soc]** | `240 mAh battery - soc conversion table.txt` (same folder) |
| **[dll 0x…]** | `logi_nethidppio.dll`, Logitech's native HID++ library inside Onboard Memory Manager 2.6.1749 (`OnboardMemoryManager_2.6.1749.exe`, sha256 `aec76587…`; the DLL is the embedded C++/CLI image at file offset 0x16d3fc, sha256 `a7f30b8c…`). Addresses are virtual addresses (image base 0x180000000), read with Ghidra (REA) and objdump. |
| **[enum X]** | the managed enum `logi.hidppio.X` in that DLL's .NET metadata (names and values read from the metadata tables) |
| **[omm IL]** | the C# of Onboard Memory Manager (IL read from its .NET metadata) |
| **[lcore 0x…]** | `LCore.exe` from Logitech Gaming Software 9.04.49 x64 (sha256 `10438585…`), objdump |
| **[manifest X]** | LGS 9.04.49 `Resources/X/Manifest/Device_Manifest.xml` |

Additional parity evidence is exported on qinda under
`/mnt/storage/qindamouse-re/evidence/logitech/`: `omm/` contains managed OMM
members and enum tables, `omm-dll/` native record/component/request builders,
`lgs/` G600 accessors and device manifests, `ghub/` G HUB 2026.6.981214
`lghub_agent.exe` listings, model capability tables and action enumerations,
and `hidpp-docs/` Logitech's public feature documents as text. The historical
G HUB device-depot `default_configurations.json`/`defaults_override.json` and
`battery.xml` files are absent from both the evidence and current source tree.
Their uncheckable values and source claims have been removed. G600 defaults
remain independently supported by the preserved LGS host manifest. Firmware images, update modes,
bootloaders and updater checks are outside this continuation's scope.

## Transport

HID++ lives in vendor collections of the configuration interface **[usages]**:
legacy page **0xFF00** (usage 1 short, 2 long) or modern page **0xFF43**
(usage 0xNN01 / 0xNN02 / 0xNN04, NN a bitmask of the report types present).
Specs match the node with `usage_page` ff00 or ff43; the driver takes the
report ids the descriptor declares (`HidNode.report_ids`) and sends each
request in the shortest of them that fits.

| Report id | Bytes | Parameters |
|---|---|---|
| 0x10 short | 7 | 3 |
| 0x11 long | 20 | 16 |
| 0x12 very long | 64 | 60 |

Request: `id, device index, feature index, function << 4 | software id,
parameters` **[spec2012]** "Requests". Device index 0xFF addresses a corded
device or a receiver, 1..6 a device behind a receiver **[hidpp10]** "Device
Index". The software id is 1..15 (0 marks notifications) **[spec2012]**;
QindaMouse uses 0x0D. A reply repeats bytes 1-3 (device, feature, fn|swid);
the report id can differ because a short request may get a long reply
**[spec2012; dll 0x180115f30 checks exactly those bytes]**. Matching, as
Logitech's library does it **[dll 0x180115f30]**:

```
reply   [rid, dev, feature, fn|swid, payload...]          dev, feature, fn|swid equal the request
2.0 err [rid, dev, 0xFF, feature, fn|swid, code, ...]     code: 1 unknown, 2 invalid argument,
                                                          3 out of range, 4 hardware, 5 Logitech
                                                          internal (newer feature documents call
                                                          it NOT_ALLOWED), 6 invalid feature index,
                                                          7 invalid function, 8 busy, 9 unsupported
                                                          [spec2012 error codes; x2202 "Errors"]
1.0 err [0x10, dev, 0x8F, sub-id, register, code, 0]      [hidpp10 ERROR_MSG; dll 0x180155820]
```

Busy (8) means the device cannot answer now **[spec2012]** — it does not
promise the request was not carried out. Retries are therefore QindaMouse
policy, kept strictly separate from the protocol facts: reads are re-asked
after a Busy reply or a timeout; every state-changing request (sector writes,
mode switches, pairing, tuning) is sent once and surfaces the error.

HID++ 1.0 register access (receivers) **[hidpp10]**: `10 dev 81 reg p0 p1 p2`
(read short), `10 dev 83 reg p0 p1 p2` (read long; reply `11 dev 83 reg r0..r15`),
`80`/`82` writes. QindaMouse sends only the documented pairing-related0xB2
short-register writes on explicitly identified LS1 models; other register
writes are unavailable.

## Root 0x0000 and FeatureSet 0x0001

The root is always feature index 0 **[x0000]**.

| Call | Request params | Reply |
|---|---|---|
| Root fn 0 getFeature | feature id MSB, LSB | index (0 = absent), type, version **[x0000]** |
| Root fn 1 getProtocolVersion | 0, 0, ping | major, minor (or target SW), ping **[x0000]**; HID++ 1.0 devices answer ERR_INVALID_SUBID **[spec2012; dll 0x180112c90]** |
| FeatureSet fn 0 getCount | – | count (root not included) **[x0001]** |
| FeatureSet fn 1 getFeatureID | index | id MSB, LSB, type, version **[x0001]** |

`read` asks the ping, then walks FeatureSet once and keeps the table **and
each feature's type byte**. The type bitfield **[x0000 Table 2]** marks
obsolete (0x80), hidden (0x40), engineering (0x20) and deactivatable
manufacturing/compliance features; "the host should ignore" hidden ones, and
OMM skips the hidden bit before offering options **[omm IL
Controllers.Lighting.Add8070Options, rva 0x1ec60, IL_0022-0030]**. QindaMouse
treats a hidden or engineering feature as absent from every configuration
path; obsolete features stay usable.

## Identity

| Call | Reply |
|---|---|
| 0x0003 fn 0 getDeviceInfo | entityCnt, unitId[4], transport[2] (bit 0 BT, 1 BLE, 2 eQuad, 3 USB), modelId[6] (one 16-bit PID per transport bit, from bit 0), extended model id, capabilities **[x0003]** |
| 0x0003 fn 1 getFwInfo(entity) | type (0 main application), prefix[3], number (BCD), revision (BCD), build[2] (BCD), active, transport PID[2], extra[5] **[x0003]**. Shown as e.g. `RQK40.00 B0008`, the form of **[spec2012]**'s example |
| 0x0005 fn 0 getDeviceNameCount | length **[x0005]** |
| 0x0005 fn 1 getDeviceName(index) | the name from `index`, as much as the reply holds **[x0005]** |

## Battery

| Feature | Call | Reply as used |
|---|---|---|
| 0x1000 | fn 0 getBatteryLevelStatus | level %, next level %, status (1 recharging, 2 final stage, 3 complete, 4 slow) **[spec2012 0x1000; enum Feature1000/BATTERY_STATUS]** |
| 0x1001 | fn 0 getBatteryInfo | voltage mV (MSB first), flags: bit 7 external power, bits 0-2 charge state (0 charging, 1 end of charge, 2 stopped, 7 error) **[dll 0x1800a99f0; enum Feature1001/BATTERY_INFO]**; model percentage conversion pending |
| 0x1004 | fn 0 getCapabilities | supported levels; flags bit 0 rechargeable, bit 1 state of charge, bit 5 removable **[dll 0x1800abd50]** |
| 0x1004 | fn 1 getStatus | state of charge %, level (1 critical, 2 low, 4 good, 8 full), charging status (0 discharging, 1 charging, 2 slow, 3 complete, 4 error, 5 wireless), …, byte 5 bit 0 battery removed **[dll 0x1800acf50; enum Feature1004]** |

The historical per-model discharge curves could not be verified without their
cited host battery files. A voltage-only model with that gap returns raw
millivolts and charging state, not a substituted percentage. Native percentage
features 0x1000/0x1004 remain available. The standalone `voltage_percent` helper's
12 public 240 mAh anchors interpolate an approximation; it is not exact at every
row of [soc] (4156 mV is about97%, versus99% in the full table), and it is not
claimed as a model-specific conversion.

## DPI: 0x2201

Function numbers from Logitech's request builders **[dll 0x180121dc0,
0x180121b00, 0x180121880, 0x1801220f0]**:

| fn | Name | Params | Reply |
|---|---|---|---|
| 0 | getSensorCount | – | count |
| 1 | getSensorDpiList | sensor | sensor, 16-bit values MSB first until 0 **[dll 0x180121010]** |
| 2 | getSensorDpi | sensor | sensor, DPI[2], default DPI[2] **[dll 0x1801216c0]** |
| 3 | setSensorDpi | sensor, DPI[2], (4th byte 0) | – |

List encoding: a value with bits 15-13 all set is a step (`0xE000 | step`)
between the values before and after it, 0 ends the list **[x2202]
getSensorDpiRanges** (Logitech's decoder for the same encoding:
**[dll 0x1801241d0]**). Example `0064 E032 6400 0000` = 100-25600 in steps of
50. Adjacent ranges can share their endpoint: the published x2202 example
`0064 E001 03E8 E064 7D00 0000` means 100-1000 step 1 and 1000-32000 step 100.
The parser retains 1000 for the second range. Shown in the device info; on mice with onboard profiles DPI lives in the
profile (below), so fn 3 is only planned for mice without0x8100. Its fourth zero
parameter is retained: sensor 0/DPI 800 produces the complete 20-byte request
`11 ff 05 3d 00 03 20 00 00 00 00 00 00 00 00 00 00 00 00 00` for feature index 5.

### Sensor capabilities: 0x2202

When a mouse advertises ExtendedAdjustableDpi, `read` also asks **[x2202]**:

| fn | Name | Reply as used |
|---|---|---|
| 1 | getSensorCapabilities(0) | numDpiLevels, flags: bit 0 Y-DPI, bit 1 LOD, bit 2 calibration, bit 3 profile |
| 2 | getSensorDpiRanges(0, direction, page) | 13 list bytes per reply (Table 5), a value may straddle replies, 0x0000 ends |
| 4 | getSensorLodList(0) | per-level LOD, 0 unsupported, 1 low, 2 medium, 3 high |

A profile layout that *can store* X/Y or LOD bytes does not prove the sensor
offers them: OMM's `get_SupportsAdvancedDPI` **[omm IL rva 0x8a88]** requires
the 0x2202 feature, the capabilities read and the Y or LOD bit before it
edits either. QindaMouse keeps the flags and ranges from this read and
validates every planned DPI edit against them: each X stage must be one of
the sensor's X values or inside an X range on its step grid; an asymmetric Y
stage additionally needs the Y capability and the Y ranges; a LOD edit needs
the LOD bit. A mouse without 0x2202 falls back to 0x2201's list for X values
and refuses Y-asymmetric and LOD edits. The 0x2202 fns 8-10 (DPI calibration
information, start, set — G HUB's DPI tuning, agent.exe 0x141df8870/0x141df8a70/
0x141df8c20) are a separate host feature QindaMouse does not implement; the
models whose G HUB tables carry `dpiCalibrationLimits` list it as
`dpi-calibration` in their windows audit.

## Report rate: 0x8060, 0x8061

0x8060 **[x8060]**: fn 0 rate list (bit n = n+1 ms supported), fn 1 rate (ms),
fn 2 setReportRate(ms), host mode only. 0x8061 **[x8061]**: fn 0
capabilities(connection 0 wired / 1 wireless) bitmap, fn 1 actual list, fn 2
getReportRate(connection) → index, fn 3 setReportRate(index); index 0 125 Hz,
1 250, 2 500, 3 1000, 4 2000, 5 4000, 6 8000 (**[enum ReportRateExtended]**).
Direct setters are planned only without onboard profiles. Advanced profile
rate edits update one connection byte, leaving the other unchanged. Before a
rate edit, the driver requires the spec limit, fn 0's connection bitmap and
fn 1's actual-connection bitmap to include it (BE16 bit 0=125 Hz through bit 6=8 kHz).
The actual bitmap is applied conservatively even for an inactive connection's
stored setting; an unread or unsupported bitmap refuses the edit. Spec rate
indexes alone do not establish device/receiver support.

## LED effects: 0x8070 / 0x8071

On G mice the effects live in the onboard profile (below) in 0x8070's effect
format: an effect id and ten parameter bytes **[x8070 setZoneEffect, Table 7]**;
0x8071 uses the same ids and parameters **[x8071]**. Parameter positions
(0-based in the 10 bytes), confirmed by Logitech's accessors
**[dll managed Feature8070/EffectData*: get_color 0x3367c, get_speed 0x3382c,
get_period 0x3402c/0x3388c, get_intensity 0x34124/0x33940]**:

| id | Effect | Parameters |
|---|---|---|
| 0 | disabled | – |
| 1 | fixed | 0-2 RGB, 3 animation (0 default, 1 ramp, 2 none) |
| 2 | pulsing/breathing | 0-2 RGB, 3 speed |
| 3 | colour cycling | 5-6 period ms (MSB first), 7 intensity 1-100 (0 = 100) |
| 4 | colour wave | 0-5 start/stop RGB, 6 speed/period LSB, 7 direction, 8 intensity, 9 period MSB |
| 10 | breathing (waveform) | 0-2 RGB, 3-4 period ms, 5 waveform, 6 intensity |

What QindaMouse writes follows Onboard Memory Manager **[omm IL
HIDProfile::SetGenericEffectFixed/Breathing/Cycling, rva 0xa6e4/0xa550/0xa62c]**:
fixed uses id1/animation2, breathing id10, cycle id3 and off zero. The
vendor's mode-selection defaults are 5000 ms/intensity 100. QindaMouse's speed
control maps 1-100 (100 fastest) to 1-20 s using
`round(1000 + (100-speed)*19000/99)`; brightness maps to intensity.
Periods are then snapped onto the grid the device itself reports: x8070
**[x8070 getZoneEffectInfo, Table 7]** (fn 0 zone count, fn 1 zone info with
the effect count in byte 3, fn 2 each effect's id, capabilities and
`effectPeriod`) and the same walk over x8071's getInfo **[x8071 Table 7:
(0xFF,0xFF,0) the cluster count, (cluster,0xFF,0) the effect count in byte 4,
(cluster,effect,0) the effect's id, capabilities, period in bytes 2-7]**.
Table 7 requires cycling and wave periods to be multiples of that
`effectPeriod`; the capability-valid bit 0x0001 must be set before any capability is used;
bit 0x8000 says the effect takes a 16-bit
period at all (without it the slot stores an 8-bit speed QindaMouse cannot
produce, and the edit is refused). Capabilities are retained separately for
each zone/cluster. A shared record requires every target to support the
effect, requires the advertised wave-direction bit when changing direction,
and uses the least common multiple of their positive period grids;
values stay within the 16-bit field. An effect whose information was never read
keeps its stored period: mode and speed edits that would write period bytes
are refused rather than guessed. For an unchanged mode, only explicitly
edited fields are patched. A colour change preserves exact period, waveform,
animation, direction and reserved bytes; it does not round-trip those raw
operands through a percentage. Other effects read as `custom` (or are left out of the zone list)
and their 11 bytes are written back unchanged.

## Onboard profiles: 0x8100

Functions **[dll request builders: 0x1800e96a0 info, 0x1800ebb10 set mode,
0x1800e9420 get mode, 0x1800eb6f0 set profile, 0x1800e8f10 get profile,
0x1800eaeb0 read, 0x1800ebd00 start write, 0x1800ebf30 write, 0x1800e89e0
end write, 0x1800e8b90 execute macro, 0x1800e90e0 / 0x1800eb900 DPI index]**:

| fn | Name | Params | Reply |
|---|---|---|---|
| 0 | getInfo | – | see below |
| 1 | setOnboardMode | mode (1 onboard, 2 host **[enum Feature8100/ONBOARD_MODE]**) | – |
| 2 | getOnboardMode | – | mode **[dll 0x1800e6d90]** |
| 3 | setActiveProfile | sector MSB, LSB | – |
| 4 | getActiveProfile | – | sector MSB, LSB **[dll 0x1800e6a60]** |
| 5 | memoryRead | sector[2], offset[2], 0x10 | 16 bytes **[dll 0x1800e6510]** |
| 6 | memoryWriteStart | sector[2], offset[2], length[2] | – |
| 7 | memoryWrite | 16 bytes | – |
| 8 | memoryWriteEnd | – | – (the mouse checks the CRC) |
| 9 | executeMacro | sector[2], address[2] | never sent |
| 0x0B | getActiveDpiIndex | – | index **[dll 0x1800e6d90]** |
| 0x0C | setActiveDpiIndex | index | not planned |

getInfo reply **[dll 0x1800da560; field names: managed Feature8100/OnboardProfilesInfo]**:

| Byte | Field |
|---|---|
| 0 | memory model (1) **[enum MEMORY_MODEL]** |
| 1 | profile format (1..8, see layouts) **[enum PROFILE_FORMAT, dll 0x1800e7810]** |
| 2 | macro format (1) |
| 3 | profile count |
| 4 | out-of-box (ROM) profile count |
| 5 | button count |
| 6 | sector count |
| 7-8 | sector size, MSB first |
| 9 | mechanical layout (G-shift, DPI shift, M-keys bits) |
| 10 | bits 0-2 connection (1 corded, 2 cordless, 4 both), bit 3 sectors survive firmware updates |
| 11 | sector count rule |
| 12 | low nibble supported layers, high nibble supported hosts |

**Sectors.** Each is `sector size` bytes; the last two are a CRC-16/CCITT
(poly 0x1021, init 0xFFFF, no reflection, no final xor) over the rest, MSB
first **[dll 0x1800e76f0 CRC, 0x1800e3f70 read and check]**. User sectors
(< 0x0100) are checked on read; ROM sectors (0x0100 + n) are not.
Reading takes 16 bytes at a time; when the size is not a multiple of 16 the
last read starts at `size - 16` **[dll 0x1800e3f70]**. Writing is start
(sector, offset 0, the whole length), 16-byte chunks with the last one padded
with 0xFF, end **[dll 0x1800e4330]**. QindaMouse always writes whole sectors
with a fresh CRC and only the sectors whose content changed.

**Directory** (sector 0) **[dll 0x1800d9ed0 writer, 0x1800e7d30 dump]**:
4-byte entries `sector MSB, sector LSB, enabled (bit 0, plus reserved byte 1),
reserved byte 2`, then `FF FF`, the rest 0xFF, the CRC. It must have at least
one enabled entry. A mouse whose directory is erased or fails its CRC uses its
ROM profiles 0x0101..; Onboard Memory Manager loads ROM profile `0x0100 + n`
for profile n **[omm IL HIDProfile LoadOOBProfile, `ldc.i4 256`]** and writes
each profile back through its own directory entry's sector
**[omm IL HIDProfile.Write rva 0x1cca4 → Feature8100::WriteProfileData, then
Controllers.ProfileDirectory.Write rva 0x1f538]**. No exported vendor code
shows how a fresh user sector is *chosen* for a ROM-backed entry, so
QindaMouse's allocation is its own policy, on the safe side of that gap: an
edit to a profile still in ROM takes the lowest user sector that no directory
entry and no other edit in the same plan claims, **and which was read as
entirely erased (all FF)**. Unreferenced sectors may hold opaque macro data,
so a missing directory reference alone never establishes free space. The
read checks candidate sectors within the profile capacity, the directory is rewritten
to the selected blank sector, and the plan refuses when no such sector is left — an occupied or
ambiguous target is never written. A user sector that fails its CRC keeps its
place as the slot's target (the ROM copy is only shown); an edit repairs the
sector in place instead of relocating it.

**Profile layouts** (offsets in the sector), Logitech's component table
**[dll 0x1800e7810 switches on the format and calls 0x1800ea2b0, 0x1800ea4b0,
0x1800ea590, 0x1800ea780, 0x1800eab60; component ids enum
onboard_profiles.ComponentId]**:

| Format | Layout |
|---|---|
| 1 | base: 0x00 report rate, 0x01 DPI (default index, shift index, 5 × 16-bit LE), 0x0D colour (3), 0x10 power mode, 0x11 angle snapping, 0x20 buttons 16 × 4, 0x60 G-shift buttons 16 × 4, 0xA0 name (0x30) |
| 2, 3 | base + LED "logo" 0xD0 and "side" 0xDB (11 bytes each, 0x8070 effects) |
| 4 | as 2 + write counter 0x12 (2), power-save timeout 0x1C (2), power-off timeout 0x1E (2), power-save LED effects 0xE6, 0xF1 |
| 5 | base + write counter, timeouts, 0x8071 clusters: 0xD0 cluster 0 active, 0xDB cluster 1 active, 0xE6 cluster 0 passive, 0xF1 cluster 1 passive, 0xFC lighting flags |
| 6 | 0x00 wireless report rate, 0x01 wired report rate (0x8061 indexes), 0x02 DPI (default, shift, 5 × [x LE16, y LE16, lift-off]), 0x1D DPI delta (4), 0x21 power mode, 0x22 angle snapping, 0x23 write counter, 0x2C/0x2E timeouts, 0x30 buttons 12 × 4, 0x70 G-shift 12 × 4, 0xA0 name, clusters as 5, 0xFC flags |
| 7 | 6 + bunny-hopping 0x25 |
| 8 | 7 + analog buttons 0x26 (6) |

Field formats: report rate (1-5) is the period in ms, 1 = 1000 Hz, 2, 4, 8
**[enum ReportRate; dll 0x18006cb10]**. DPI values are little-endian, unused
stages 0 **[dll 0x18006c3d0 get, 0x18006d5d0 set]**; format 6+ entries are
`x, y, lift-off` **[dll 0x18006c530, 0x18006d6e0]**. The colour component is
3 bytes RGB **[dll 0x18006c280]**. The name is UTF-16LE, at most 23
characters, 0xFFFF in the first unit means unset **[dll 0x18006cc00,
0x18006dd50]**; the native setter truncates to 23 code units and NUL-pads the
24-unit field, the getter reads to the first NUL unit — QindaMouse exposes it
as the profile-scope `profile-name` setting. LED slots are `effect id,
10 parameters` copied as is
**[dll 0x18006c720/0x18006d8c0 (0x8070), 0x18006c7b0 (0x8071)]**.

QindaMouse edits report rate, X/Y DPI stages and default stage, the shift
stage, both button layers, the profile name and the declared LED slots. DPI
slots retain their physical order, including disabled slots: default/shift
indexes and each entry's LOD continue to refer to the same position.
Disabling an earlier stage does not compact later entries. Every DPI value
and any asymmetric Y value are checked against the sensor's own advertised
ranges (0x2202 above, else 0x2201); LOD edits additionally require the
sensor's LOD capability, as OMM's own gate does **[omm IL rva 0x8a88]**. It
also edits profile enabled flags in the directory and the settings below.
Unexposed fields and unknown records are kept. A profile edit never switches
the on-board/host mode by itself: OMM's write path sends the sector and the
directory only, and mode changes go through the `onboard-mode` setting or the
host-mode hooks. For formats with passive LED slots,
lighting changes write the corresponding power-save copy as OMM does:
OMM `set_SelectedColor`0x9954 halves fixed/breathing RGB in the passive copy.
Selecting breathing via `SetGenericEffectBreathing`0xa550 keeps its RGB and
sets passive intensity 50 instead. Partial edits preserve untouched passive
operands. G502 X PLUS's host table advertises COLORWAVE under ZONE_ALL;
`SetGenericEffectColorWave`0xa440 writes both clusters, and
`SetLightingFlag`0xa19c sets flags 3 for that multi-cluster effect. Ordinary
cluster-one effects use flags 0. Other unknown multi-cluster effects stay raw.

While a button's base record is G-shift, its shifted row is locked to the
same G-shift action: OMM's OnAssignmentChanged disables that row and assigns
it the G-shift record **[omm IL rva 0x9244, IL_0191-01e7]**; QindaMouse
mirrors the record when the base becomes G-shift and rejects any plan whose
final layers break the lock. A `Default` binding is written only where a
source established the factory value (a preserved raw record, or per-model
factory data): for models whose static defaults are still pending, Default on
a decoded binding is refused instead of substituting a guess.

**Button records** (4 bytes, Logitech's decoder **[dll 0x18006bf90]** and
encoder **[dll 0x18006d280]**; values from **[enum Feature8100/BUTTON_BEHAVIOR,
REMAPPING_OPCODES, FUNCTION_OPCODES, MOUSE_BUTTONS, MODIFIER_KEYS]**):

| Bytes | Meaning |
|---|---|
| `0 s ss aa aa` | execute macro: behavior 0x00 (0x10 stop macro), sector = 12 bits of byte 0-1, address 2-3. Kept raw. |
| `90 00 ff ff` | OMM No Action: disabled (older `80 00 ff ff` reads as disabled too) |
| `80 01 mm mm` | mouse buttons, 16-bit mask MSB first: 1 left, 2 right, 4 middle, 8 back, 0x10 forward |
| `80 02 mods key` | keyboard key: HID modifier bitmask (1 LCtrl … 0x80 RGui; OMM sums these **[omm IL Assignment::onKeyPressCallback]**) and HID usage |
| `80 03 0c uu` | consumer page 0x0c and 8-bit usage; OMM `Assignment.onKeyPressCallback` IL_0251-0260 stores page << 8 \| usage and the native encoder keeps the whole word (dll 0x18006c046-0x18006c05f), so a record with any other page byte — page 0 included — is unknown, kept raw and written back unchanged |
| `90 fn ff ff` | function: 0 none, 1 tilt left, 2 tilt right, 3 next DPI, 4 previous DPI, 5 cycle DPI, 6 default DPI, 7 DPI shift, 8 next profile, 9 previous profile, 0x0A cycle profiles, 0x0B G-shift, 0x0C battery indicator, 0x0D profile n, 0x0E performance mode, 0x0F host button, 0x10 scroll down, 0x11 scroll up |
| `ff ff ff ff` or `00 00 ..` | invalid / unset |

Mapped to actions: mouse (5 buttons), key, consumer, disabled, scroll
(1/2/0x10/0x11), dpi up/down/cycle/default/shift (3/4/5/6/7), profile
up/down/cycle (8/9/0x0A), G-shift (0x0B) and battery indicator (0x0C).
Bindings with `@shift` use the G-shift component (0x60 in formats 1-5,
0x70 in 6-8), as OMM `populateFields` IL_0963 and `OnAssignmentChanged`
IL_0066 select it. G-shift/DPI-shift are refused in the shifted layer.
Everything else reads as `default` and keeps its bytes. PRO Wireless's
borrowed G900 right-side/DPI offsets remain unverified: those three bindings
are opaque on read and refused on edit until per-model mapping evidence exists.
The G502 X/X PLUS's inherited G502 assignment maps likewise remain opaque;
DPI, lighting and other decoded records do not prove their binding offsets. Unused
bytes are 0xFF, as Logitech's encoder leaves them.

## Receivers

A mouse behind a LIGHTSPEED (046d:c539 **[usb.ids; manifest G900 probes it
with page 0xFF00 usages 1 and 2]**) or Unifying receiver shares the receiver's
USB id. Specs list the receiver in `usb` with `"receiver": true` and the
model's wireless PID(s) in `driver.wpid` (and `driver.names` for models
without a known PID). `HidppDriver.probe`:

1. Reads the receiver's pairing register: HID++ 1.0 long register 0xB5,
   sub-address 0x20 + slot (slot 0..5 = device 1..6): reply
   `nn, destination id, report interval, wireless PID MSB, LSB, …, device type`
   **[hidpp10 "0xB5 Pairing information"]**. This works while the mouse sleeps.
   An empty slot answers an error; a receiver without the register answers
   error 2 (invalid address) or nothing, and then
2. each device index 1..6 is asked directly: ping, 0x0003 getDeviceInfo
   (model id PIDs) and 0x0005 name. This needs the mouse awake.

A spec matches when the pairing PID, one of the model-id PIDs, or the name
matches. `open()` repeats this to find the device index it then addresses.

Model ids used for `driver.wpid` and wired PIDs: Onboard Memory Manager's name
table keyed by the 0x0003 model id **[omm IL HIDMouse::GetDeviceNameOverride,
rva 0x74fc]** (e.g. `4079 c088` PRO Wireless, `407f c08d` G502 LIGHTSPEED,
`4086 c090` G703, `4087 c091` G903, `4074` G305, `40a9 c09b` PRO X SUPERLIGHT 2)
and the inherited LGS model table annotations (`0x4053` G900,
`0x405d` G403 wireless, `0x4067` G903, `0x4070` G703, `0x4074` G305 "G204",
`0x4079` PRO Wireless). Ids marked "unconfirmed" in a spec's `sources` have
no Logitech source here yet.

## G600 (046d:c24a)

Its own feature-report protocol on the interface with collection page
**0xFF80** **[manifest G600 hid_probe]**, from LGS's `G600Device::cG600Device`.

| Report | Bytes | Use |
|---|---|---|
| 0xF0 | 4 | get: byte 1 bits 1-2 active profile **[lcore 0x14060b060]**, bit 3 must be set before a profile write **[lcore 0x14060a8d0]**. Set `F0 (0x40 | p << 1) 00 00` activates profile p **[lcore 0x14060b160]** |
| 0xF1 | 8 | get: current LED colour 1-3, effect 4 bits 0-1 **[lcore 0x140608550, 0x140608440]** (not needed) |
| 0xF2 | 5 | get: unknown state byte 4 **[lcore 0x1406086b0]** (not sent) |
| 0xF3, 0xF4, 0xF5 | 154 | profile 1-3: get-feature to read, set-feature `[id] + 153 bytes` to write **[lcore 0x14060a770, 0x14060a8d0]** |

Profile bytes after the report id (LGS keeps them at `this+0x48`; offsets
from its accessors):

| Offset | Field |
|---|---|
| 0-2 | LED colour RGB **[lcore 0x140612870, 0x140618d10]** |
| 3 | bits 0-1 effect: 0 steady, 1 breathing, 2 colour cycle (3 kept as `custom`) **[lcore 0x140618d10; 0x140608440 treats 1 and 2 as animated]** |
| 4 | lighting speed byte, 0-100: LGS passes it between its UI and the profile unconverted **[lcore 0x140618d10 (UI → profile byte 4), 0x140618bd0 (profile → UI)], the control's maximum is 100 [lcore 0x14060bb4d], restore-defaults writes 63 for the animated default [lcore 0x140617f3c, 0x1406180fb] and 0 for steady [0x140617f4f and the other branches]**; LGS persists it host-side as `backlight_device/<model>/M<n>/speed` **[lcore 0x14060da08]**. The firmware's byte→time scale is not published, so QindaMouse stores and edits the byte itself (`lighting-speed` setting) and claims no conversion |
| 10 | rates by code 0..7:1000,500,333,250,200,166,142,125 Hz; integer division, not rounding **[lcore 0x14060b490/b4e0/b4e7]** |
| 11 | DPI shift: DPI / 50, 0 off **[lcore 0x14060b520 encoder, restore-defaults 0x140617e40]** |
| 12 | default DPI stage, 1-based |
| 13-16 | DPI stages: `(dpi + 25) / 50`, decoded `n * 50` for 1..164 (to 8200), 0 off **[lcore 0x14060b520, 0x14060b550]** |
| 30-89 | buttons 1-20, 3 bytes: function, modifiers, key **[lcore 0x140613de0]** |
| 90-92 | G-shift colour (LGS sets it together with the main colour) **[lcore 0x140612870]** |
| 93-152 | G-shift layer, 20 records **[lcore 0x140613de0]** |
| 5-9, 17-29 | unknown, written back unchanged |

The factory record follows the mouse's own restore-defaults, not LGS's
first-run host initialization: the native routine clears profile offset 10 in
all three profiles **[lcore 0x140617f77-0x140617f82, 0x140618136-0x140618141,
0x1406182dc-0x1406182e7]** and offset 10 value 0 decodes as 1000 Hz
**[lcore 0x14060b490]**, so `factory` polling is 1000 Hz; the manifest's
`<reportrate default="500"/>` is the host-side pointer setting LGS writes
when it first configures, and is not part of the onboard record.

Button functions: code → LGS's function enum **[lcore 0x140618550; reverse map
0x1406186c0]**, meanings from LGS's factory defaults **[lcore 0x14060f8b0]**
checked against the manifest's defaults: `00` none (a key when the modifier or
usage byte is set), `01` left, `02` right, `03` middle, `04` back, `05` forward,
`06`-`10` buttons 6-16, `11` DPI up, `12` DPI down, `13` DPI cycle, `14` mode
switch (profile cycle), `15` DPI shift, `16` default DPI, `17` G-shift,
`18`/`19` unknown. The modifier byte is the HID bitmask (LGS sets bit 7 for
right GUI **[lcore 0x140615f50]**).

Button order **[manifest G600 onboardmetadata Button1-20]**: left, right,
wheel click, tilt left, tilt right, G-shift (ring finger), G7, G8 mode switch,
side keys 1-12. Factory profile 1 defaults: back/forward on the tilts,
Shift+B on G7, keys1-0 - = on the side keys. Profile2 uses keypad usages
(NUM1=0x59 etc.); profile 3 substitutes DPI shift/cycle/up/down/default and
back/forward functions. The manifest's shiftstates 1-3 are normal profiles;
4-5 provide G-shift defaults for profiles 1-2. Missing profile 3 G-shift defaults
stay opaque and refuse a Default edit. `driver.profile_defaults` and the
SHA256-attributed static fixture keep these records separately from profile 1
**[manifest G600 generic_assignment]**. The Windows onboard/host-mode switch
is advertised but undecoded and remains a `setting:onboard-mode` gap.

A write plans `get-feature F0` (refused unless bit 3 is set), the profile
report, and 50 ms (LGS starts a 50 ms timer after the write **[lcore
0x14060ab0b]**).

## Additional parity paths

### Settings and factory profiles

| Setting / action | Storage or request | Host source |
|---|---|---|
| Onboard mode | 0x8100 fn 1, 1 onboard / 2 host | OMM `HIDProfile`, enum ONBOARD_MODE; G HUB host-mode paths |
| Profile enabled | directory entry byte 2 bit 0; refuse disabling every profile | OMM ProfileDirectory.Write; native directory builder 0x1800d9ed0 |
| Angle snapping | profile component byte 0x11 (formats 1-5) / 0x22 (6-8), boolean | native base/advanced component builders 0x1800ea2b0/0x1800ea780 |
| Wired polling | format 6+ byte 1, extended rate index, wired 125-1000 Hz | OMM UpdateReportRate and native advanced component builder |
| Main / shift LOD | fifth byte in each format 6+ DPI entry, levels 1-3 | OMM DPI.InitializeDPI / UpdateDpiAdvancedTable |
| Bunny hopping | format 7+ byte 0x25, 10 ms units; exposed 0-1000 ms in 100 ms steps | OMM BunnyHoppingHelper, HIDProfile.get/set_BunnyHoppingTimeout |
| LIGHTFORCE hybrid / optical | 0x8090 fn 1 payload `00 value 00 01` (bit 0) | Logitech x8090; G HUB ToProtoModeStatus 0x1418458f0 |
| Gaming surface auto / on / off | 0x8090 fn 1 payload `00 (mode<<1) 00 06`, mode 0/1/2 | same; only masked bits change |
| Restore factory profiles | directory sector s gets ROM 0x0100+s when s≤OOB count, otherwise ROM 0x0101; preserve target sector s and each entry's enabled state, enabling the first entry only when none is enabled | OMM LoadOOBProfile 0x1c9b4, ProfileDirectory.Write 0x1f538 IL_0062-0073 |

Factory restore is a gated operation. It reads the ROM bytes and preserves
them apart from the fresh user-sector CRC. OMM LoadOOBProfile0x1c9b4 chooses
its source from the existing directory sector, not the list position, and
writes back to that same user sector. ROM-backed directory entries currently
refuse restoration because their writable target mapping is unproved.
Uncheckable static HID++ factory fields have been removed; factory staging
refuses them instead of inventing replacements. G600's LGS manifest defaults
are retained. Restoration keeps the source/target checks above; no native execution or
physical-device confirmation is required for these source-derived paths.

### Host input

`software_steps(True)` uses 0x8100 host mode and 0x8110 fn 1 startSpy;
leaving uses fn 2 stopSpy and onboard mode. G HUB also installs per-assignment
remapping tables, which these hooks do not implement. Evidence: G HUB
`feature_8110_button_spy` 0x1421ad8c0 / 0x1421a7c50 and host remap
0x141866ae0. Spy notification parameters 0-1 are a big-endian 16-bit button
mask, bit n matching profile button slot n (OMM 0x18018b38f, G HUB event
decoder 0x141e45238). Host hooks alone do not close software-macro or
application-profile gaps.

### User surface tuning

When 0x2240 is advertised, a gated operation follows G HUB's ordinary user
surface-tuning flow: fn 2 enter, fn 3 shutter calibration until event 0,
fn 4 surface-quality calibration until event 1, fn 6 exit, fn 1 store
`shutter, quality_a, quality_b, 01`. Timeout stops the current phase (fn 5)
and exits. Failure exits without saving. These are user sensor settings;
production calibration and firmware paths are excluded. Source: G HUB
0x1421af420, onShutterCalibrationDone 0x1421af9d0,
onSqualCalibrationDone0x1421afd80, event decoder0x141dfb2f0. State-changing
enter/start/stop/exit/save calls never retry a timeout and never retry a
Busy reply either: the 2012 specification does not promise the request was
not carried out (see Transport).

### Receiver pairing

The classic receiver operation opens register 0xB2 for 25 seconds:
`10 ff 80 b2 01 00 19`. The 25 s window is QindaMouse policy: the receiver
document permits it, the native builder copies its caller's timeout
**[dll 0x18010ab20]**, and the inspected G HUB opener sends timeout 0 (the
receiver's default) instead **[agent.exe 0x14201d490]**. Unpair uses action 3
and the device slot; action 2
closes a timed-out lock. It watches receiver 0x4A lock-change and 0x41
connection notifications. Host sources: Logitech HID++ 1.0 receiver document,
OMM HIDReceiver.Pair, native request builders 0x18010ab20 and 0x1801000d0.
Only models whose exported G HUB table explicitly identifies LS1 expose
this codec. G502 X PLUS and both SUPERLIGHT generations identify LS2, so
pair/unpair are unavailable there. The LS2 opener differs (`10 ff 80 b2 07 00 00`
in G HUB0x14201d960-995); no LS1 fallback is sent for it. No generation is
considered independently traced merely because its table identifies it.

## Windows parity audit and write availability

All models stay `decoded`. The branch records a host-software feature audit,
not hardware confirmation. Under the project's verification policy, a
source-derived byte layout that offline tests reproduce against vendor
references is verified; a missing hardware trace or a pending re-review is
provenance, not a gate. `driver.write_verification.pending` therefore names
only encodings that are actually unresolved. Each unsupported operation is
refused individually; these metadata entries do not freeze the other
configuration paths:

- G502 X PLUS and both SUPERLIGHT generations: LS2 pairing/unpairing;
- every HID++ model: onboard macro sector records (kept raw, edits refused);
- G502 X / X PLUS: all binding offsets of the model (every button edit is
  refused) and, on X PLUS, the signature and per-LED animation effects;
- G203: the host "decomposition" lighting effect;
- PRO Wireless / G903: the separate DPI indicator control;
- G403 / G502 LS / G703 / G903 / PRO Wireless: the battery voltage-to-charge
  curve (these report millivolts only);
- G600: the Windows onboard/host-mode switch.

The historical `hardware_transport_pending` freeze has been removed from all
13 models and both drivers. Source-backed reads, receiver discovery and
configuration use their regular paths. The shared policy permits decoded
models without a hardware-confirmation opt-in; missing execution traces are
recorded below as provenance.

The table lists decoded configuration paths and remaining feature gaps.

| Models | Decoded configuration paths | Remaining Windows features |
|---|---|---|
| G203 | buttons/G-shift, DPI/polling, logo effects including wave, profile names, onboard mode, surface tuning | decomposition lighting, onboard macros, host macros and app profiles |
| G305 | buttons/G-shift, DPI/polling, profile names, onboard mode, battery, classic receiver pairing | onboard macros, host macros, app profiles |
| G403 / G703 | buttons/G-shift, DPI/polling, wheel/logo light areas, angle snap, profile names, onboard mode, battery/receiver paths | onboard macros, host macros, app profiles, battery percentage curve; surface tuning where advertised |
| G502 HERO / LIGHTSPEED | buttons/G-shift, tilt, DPI/polling, two light slots, profile names, profile enable/mode, factory-copy operation; battery/receiver on wireless | onboard macros, host macros, app profiles, battery percentage curve (wireless) |
| PRO Wireless / G903 | supported button slots/G-shift, DPI/polling, logo lighting, profile names, profiles/mode, percentage-feature battery/LS1 paths; G903 angle snap | PRO Wireless right/DPI mapping, voltage curve, separate DPI indicator, onboard macros, host macros, app profiles |
| G502 X / X PLUS | DPI/polling, profile mode/enable; X PLUS X/Y DPI, wired rate, strip effects | all button mappings (opaque, edits refused), wheel-up/down assignment audit, onboard/host macros, app profiles; X PLUS signature/per-LED animation and DPI calibration |
| PRO X SUPERLIGHT | buttons/G-shift, DPI/polling, profile names, profile mode/enable, native percentage battery | LS2 pairing, static defaults, onboard/host macros, app profiles |
| PRO X SUPERLIGHT 2 | buttons/G-shift, X/Y DPI (sensor-gated), wired/wireless rates, LOD (sensor-gated), bunny hopping, profile names, LIGHTFORCE/surface mode, profile mode/enable, battery/receiver paths | DPI calibration, onboard/host macros, app profiles; newest receiver pairing proof |
| G600 | both 20-record button layers and G-shift, DPI/default/shift, polling, side lighting and its speed byte, three profile defaults | onboard/host-mode switch, host macros, app profiles; profile 3 G-shift defaults stay absent |

All HID++ models also retain static-default gaps while the cited device-depot
files are absent (`Default` on a decoded binding is refused there). The
G HUB model tables confirm wired c095/c099/c094 IDs and the 4099/4093 WPIDs;
inherited receiver selectors and unproved record mappings stay separately
annotated.

Firmware-update entries remain explicit gaps wherever the audited host
software offers them. QindaMouse does not implement firmware updates.
Unrecognized macro/function/effect bytes and unrelated sector fields remain
raw; no feature is marked hardware verified.

## Fact table

Evidence paths below are relative to the exported `logitech/` directory.
All device-side images/handlers are outside scope. `static` is host listing or
published-document evidence only. `traced` is reserved for actual native
p-code output in `tests/fixtures/logitech/`, with binary and case SHA256.
Record traces do not prove transport framing or a whole write sequence.

| Fact | Vendor host evidence | Firmware evidence | Independent offline coverage | State |
|---|---|---|---|---|
| Report IDs/lengths, device/feature/function/software bytes, errors | hidpp-docs/spec2012, usages, x0000; native reply matching 0x180115f30 | Outside scope | FramingTests literal messages/errors | static |
| Root/feature discovery with type flags, identity/name, battery/status/rate fields | listed Logitech feature documents; native request/accessor citations above | Outside scope | emulated discovery/read and hidden-feature exclusion tests | static |
| 0x8100 info, directory/profile reads and writes | omm-dll 0x1800e96a0, e3f70, e4330, d9ed0; managed enums | Outside scope | sector-tail, ROM, write/gate, CRC and directory tests; free-sector allocation and enabled-flag regressions | static |
| 0x2202 sensor capabilities, per-direction ranges, LOD support | hidpp-docs/x2202 fn 1/2/4; OMM get_SupportsAdvancedDPI 0x8a88 | Outside scope | capability-gated X/Y/LOD planning tests | static |
| CRC CCITT-FALSE, big-endian tail | omm-dll/dll_0x1800e76f0.txt; reader 0x1800e3f70 | Outside scope | standard vector123456789=29b1 and emulated sector checks | static |
| Profile component offsets formats1-8 | omm-dll/dll_0x1800e7810.txt and ea2b0/ea4b0/ea590/ea780/eab60 | Outside scope | legacy and format 7 X/Y/LOD/rate/bunny tests | static |
| Profile names: UTF-16LE, 23 usable units, 0xFFFF unset, NUL padding | native accessors 0x18006cc00/0x18006dd50 | Outside scope | profile-name round trip and bound tests | static |
| ROM-backed edits take an unoccupied sector; damaged sectors keep their target | vendor write path 0x1cca4/0x1f538 (no allocation rule exported); QindaMouse policy | Outside scope | occupied-target, free-sector and damaged-sector regressions | policy, guarded |
| Key, consumer, G-shift and No Action records for four exact inputs | native encoder0x18006d280; OMM Assignment/HIDAction; lab/cases/logitech.json | Outside scope | FramingTests compares four genuine p-code observations | traced (records only) |
| Other button function/mouse records, two binding layers, G-shift lock | native encoder/decoder0x18006d280/0x18006bf90; managed enum; OMM populateFields/OnAssignmentChanged IL_0191-01e7 | Outside scope | layer/function, lock and unknown-preservation tests | static |
| Active/passive light effect records; period capability and quantum walk | hidpp-docs/x8070 (Tables 5/7), x8071 (Table 7); native EffectData accessors; OMM SetGenericEffect*, set_SelectedColor | Outside scope | quantized lighting literals, capability refusals and preservation tests | static |
| 0x8090 masks, host spy commands/status | hidpp-docs/x8090; ghub/0x1418458f0_ToProtoModeStatus_bits.txt, 8110 builders/decoder | Outside scope | ExtendedProfileTests mode masks/host spy literals | static |
| Receiver identity and classic pairing sequence | hidpp-docs/hidpp10_receivers.txt; OMM HIDReceiver.Pair; native10ab20/1000d0 | Outside scope | ReceiverTests identity routing; pairing request builders | static, generation coverage pending |
| User surface-tuning sequence and events | ghub/0x1421af420*, 0x1421af9d0*, 0x1421afd80*, 0x141dfb2f0*.complete.txt | Outside scope | timeout and Busy non-retry regressions | static |
| G600 IDs/sizes, status gate and50 ms timer | lgs/manifest_G600.xml; lcore0x14060a770/a8d0/ab0b/b060/b160 | Outside scope | G600 emulated read/write tests | static |
| G600 profile fields, three-byte records, second table, speed byte and factory polling | lcore0x140613de0,612870,618550,6186c0,618d10,60b520/550; speed pass-through 618bd0/618d10, control maximum 60bb4d, default 617f3c, factory rate 617f77-6182e7 + 60b490 | Outside scope | G600 literal button/light/DPI/layer/speed/factory tests | static |

## Never sent or not confirmed

The driver retains its firmware-update denylist and discovery retains its
existing excluded IDs. They are guards only; no update paths were examined
or added here. Execute-macro requests, non-volatile LED binning writes and
production calibration are also excluded.

Onboard macros, arbitrary host remapping tables, the G502 X / X PLUS binding
maps, model-specific DPI indicator control, G600 effect 3, the decomposition /
signature / per-LED animation effects, the G600 onboard/host switch and newer
receiver pairing are unfinished. The G600 speed byte's firmware time scale is
not published, so its setting stores the byte itself. Unconfirmed
USB/receiver selectors remain marked in each spec's sources.

The first Astra review and its remediation notes are preserved in the evidence
bundle (`review-r1.json`/`.md`) and `docs/verification/logitech-review-response.md`;
the second review (`review-r2.json`/`.md`) and its remediation are recorded in
the same response document. The generic simulator uses an independent stdlib
CCITT-FALSE oracle for sectors; it is not a captured vendor transaction. Only
the four native record fixtures in the fact table qualify as Logitech
execution observations; everything else is source-derived layout verified
offline, and the absence of hardware traces is provenance, not a pending item.

Profile names are read and written through the profile-scope
`profile-name` setting (23 code units, UTF-16LE, NUL-padded, 0xFFFF unset);
the Performance page edits them for the profile being staged.

The offline suite uses recording transports and vendor-reference simulators;
no test opens a mouse, event device or uinput device. The four native fixtures
remain record-level observations; the remaining protocol facts have static
vendor-source/disassembly proof and offline regressions.
