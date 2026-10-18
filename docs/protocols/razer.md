# Razer Synapse3 configuration host (USB1532)

The wired [Basilisk V3](razer-basilisk-v3.md) now has a separate source-derived
Protocol 25 implementation. It is PID 0099 and configuration interface 3.
The five models below retain their existing feature scope. Their exact
Synapse 4 clients additionally establish a 91-byte API buffer/report ID 0 and
default interface 0; [hashes and offsets](../verification/razer-collections-20261018.json)
record that collection audit. All six models now match the 90-byte feature
capability and prefer the vendor interface, without imposing Mouse usage or
guessing new feature/receiver codecs.

Five models are audited against their actual Synapse3 device packages:
NagaPro, NagaV2Pro, NagaV2HyperSpeed, DeathAdderV3Pro and BasiliskV3Pro.
All specs stay `decoded`; support labels require no hardware opt-in.
NagaPro wired polling can be read and written through the configuration
host's GetFeature/SetFeature path. Four complete91-byte sender buffers
match isolated vendor emulation; static host listings independently establish
reply validation. Runtime feature descriptors select report0 with90 body
bytes. Other model/feature codecs, including receiver routing and battery,
remain specific implementation gaps and send no guessed traffic.

Historical updater/image claims were removed from the driver, tests and
spec sources. Update images, bootloaders, modes and updater checks are
outside this audit. Known registry exclusions remain unchanged; no update,
mode-switch, erase or production command is sent.

## Primary sources and reproduction

`docs/verification/razer-windows-audit.json` records the exact package URL,
SHA256, model-specific configuration paths and file hashes, native DLL
hashes, UI controls, default facts, assignment menu and Windows inventory.
These are host configuration facts, never reference execution fixtures.

| Model | Exact default ID / primary native module | Package version |
|---|---|---|
| NagaPro |143 / `RzCtl_008F.dll` (receiver0090) |3.9.0331.030402 |
| NagaV2Pro |167 / `RzCtl_00A7.dll` (receiver00a8) |3.9.0331.030402 |
| NagaV2HyperSpeed |180 / `RzCtl_00B4.dll` |3.9.0331.030402 |
| DeathAdderV3Pro |182 / `RzCtl_00B6.dll` (receiver00b7) |3.9.1130.101413 |
| BasiliskV3Pro |170 / `RzCtl_00AA.dll` (receiver00ab) |3.9.1130.101506 |

On qinda, selected sources and function exports live under
`/mnt/storage/qindamouse-re/evidence/razer/host/`:

- `vendor/<model>/$APPDATA/Razer/Synapse3/Service/Staging/Devices/Defaults/<ID>/`
  contains the exact model's XML defaults. Generic template directories do
  not establish model capability.
- `vendor/<model>/WPFUI/Razer.<ID>_0.UI/ButtonAssignmentList.txt` gives each
  control's assignment menu; `Defaults/<ID>/DeviceInstance.json` supplies
  UI flags. All files were extracted statically; no installer or DLL ran.
- `vendor/<model>/middleware/RzCtl_*.dll` are configuration middleware,
  statically extracted from the package's nested PID middleware archive.
- `<address>.json` are REA/Ghidra native host listings. Current traced
  NagaPro source SHA256 is
  `216060f0602ed21e7487685df3de1bc5eaef1728e8d2aafb87850f835ef0920a`.
- `manuals/` retains vendor masterguides, text where extractable, URLs and
  SHA256. Guides document user-visible configuration, not report bytes.

Official guides: [NagaPro](https://dl.razerzone.com/master-guides/RazerSynapse3/NAGAPRO-00000143-en.pdf),
[NagaV2Pro](https://dl.razerzone.com/master-guides/RazerSynapse3/NAGAV2PRO-00000167-en.pdf),
[NagaV2HyperSpeed](https://dl.razerzone.com/master-guides/NagaV2%20HyperSpeed/NAGAV2HYPERSPEED-00000180-en.pdf),
[DeathAdderV3Pro](https://dl.razerzone.com/master-guides/RazerSynapse3/DEATHADDERV3PRO-00000182-en.pdf),
[BasiliskV3Pro](https://dl.razerzone.com/master-guides/RazerSynapse3/BASILISKV3PRO-00000170-en.pdf).
The [NagaPro support page](https://mysupport.razer.com/app/answers/detail/a_id/3260)
also advertises host pairing utilities; a scoped offline excerpt is retained
as `support-naga-pro-pairing.json` in the host evidence directory. Update
procedures are excluded.

## Windows feature audit and gaps

Each exact assignment menu offers keyboard functions and turbo, mouse
functions, sensitivity actions, macros, inter-device actions, profile
switching, Hypershift, launch program/URL, multimedia, Windows shortcuts,
text and disable. Lit models additionally offer lighting switching;
NagaV2Pro adds scrolling actions. Native NagaPro profile parser
`0x1005cfd0` independently contains Disabled/Button/ButtonEx, KeyTurbo,
KeyDelay, Hypershift, multimedia and macro playback options RunMultiple,
RepeatWhileDown, RepeatUntilPressedAgain and Sequence. This generic parser
is not evidence that every model exposes every parsed type.

All models offer up to 5 X/Y DPI stages, polling, host/app-linked profiles,
Hypershift, host macros, battery/power controls and calibration. Exact
`DPIStages.xml` / `DPI.xml` defaults are 400/800/1600/3200/6400, active index 2,
current 1600×1600; `PollingRate.xml` defaults 1000 Hz, power idle 300 seconds,
low-power-mode threshold 5% except DeathAdder/Basilisk 30%. The separate
`BlinkLedPercentage` warning threshold defaults to 5% for every model. These are vendor
initial profile facts; they are never reported as current hardware state.
No incomplete factory reset is offered as a complete restore.

| Model | Model-specific Windows controls and conditions | Current QindaMouse gap |
|---|---|---|
| NagaPro |3 swappable 2/6/12-button plates; 5 onboard profiles; logo/side RGB, static/breathing/spectrum/reactive/audiometer, brightness and idle/display-off lighting; smart/surface calibration; charging/power | Wired polling read/write; other hardware codecs pending |
| NagaV2Pro |Same plate/profile family; haptic scroll presets/reordering, tension/steps/custom curves, browser detection and high-resolution scrolling; smart/asymmetric calibration; RGB | All live transactions pending |
| NagaV2HyperSpeed |19 programmable controls, manual dual-mode wheel; unlit, AA battery; smart/asymmetric calibration; host profiles | All live transactions pending; generic scroll/haptic XML defaults do not establish software wheel controls |
| DeathAdderV3Pro |Unlit; one onboard memory configuration; smart/asymmetric calibration; optional HyperPolling accessory/high-rate path | All live transactions pending; no multi-profile switch inferred from single storage |
| BasiliskV3Pro |5 onboard profiles; stored-macro capability explicitly enabled; notched/free-spin/smart-reel wheel, scroll acceleration; logo/wheel/underglow RGB with extra starlight/fire/wave and circular wave direction; smart/asymmetric calibration; optional high-rate path | All live transactions pending |

`SupportedEffects` is generic in unlit models' UI JSON and is ignored when
model LED configuration/UI does not expose lighting. NagaV2HyperSpeed's
`IsChromaEnabled=false` excludes RGB; DeathAdder has no lighting subtab or
LED-brightness default. `IsOBMSupported=false` hides the multi-slot profile
UI and does not establish that all persistent single-setting storage is
absent. Basilisk explicitly enables stored macros. NagaPro printed page17 and
NagaV2Pro page16 show a STORED MACROS panel, while their JSON omits that
capability flag; usability remains unresolved. Their onboard macros are
therefore retained as explicit gaps, without assuming storage support.
The other macro menus establish host macros.

Missing hardware features remain in `parity.gaps()` via absent codecs or
`driver.write_verification.pending`. The input service has a host macro
library, but these opaque Razer button maps cannot yet supply its required
unique triggers or application-linked profile switches; those integrations
remain gaps too. Firmware-update stays a gap by design.
Accessory/high-speed polling, pairing, calibration, lighting, macros and
profile serialization have no guessed wire implementation.

## Native NagaPro host framing

`RzCtl_008F.dll` `CMouseSensitivity::SetFeature 0x10021ec0` reads the Hz value
at input+0x18. With capability flag 0x1000 clear, it divides 1000 by that value
and dispatches protocol vtable+0xe4. The selected function `0x1002e080`
constructs descriptor command 0005, size 1, interval byte. `CProtocol25::SetFeature
0x1002bc10` constructs and checksums the 91-byte buffer and reaches the
HID-device virtual call at `0x1002be4a`. The lab captures that call, before
any operating-system/device API.

| Buffer offset | Meaning | Source/status |
|---|---|---|
|0 |report ID 0 |SetFeature native trace |
|1 |initial status 0 |SetFeature native trace |
|2 |transaction=`route-base \| 0x1f`; wired base 0 gives 1f |SetFeature trace for base 0 only; receiver base/routing unproved |
|3–5 |zero header bytes |SetFeature trace |
|6 |argument length 1 |SetFeature trace |
|7–8 |command class 00/id 05 |descriptor builder+SetFeature trace |
|9 |poll interval 08/04/02/01 for 125/250/500/1000 |sensitivity arithmetic+descriptor+SetFeature traces |
|10–88 |zero padding |native trace |
|89 |XOR of buffer bytes 3..88 |native XOR/SSE instructions executed |
|90 |zero reserved |native trace |

The table's transaction expression is code notation; the vertical bar is
bitwise OR. The protocol uses no updater transaction 00/80 assumption.
The native high-rate capability branch instead calls vtable+0x104 with
8000/Hz (`0x1002c6d0`), but it is not emulated and not offered. The ordinary
UI exposes125/500/1000 Hz;250 Hz is an additional isolated native encoder case
and is absent from the spec's picker.

`lab/cases/razer.json` supplies source SHA, x86 thiscall stack/object state,
execution ranges, one HID boundary hook and explicitly described CRT,
lock and Sleep stubs. No report field or checksum is stubbed. Each case
executes 256 native instructions before stopping just after the HID call;
all four fixtures under `tests/fixtures/razer/` are complete sender buffers.
`HostPollingTests` compares both `polling_report` and applicable plan bytes
to those fixtures. No timing or reply-completion claim follows from them.

## Host reads and transaction checks

These NagaPro configuration-host listings replace historical image-derived
claims. Only the wired NagaPro polling getter and transaction code are
implemented; fields requiring an unresolved storage selector remain unused.

| Host function | Descriptor / decoded fields | Status |
|---|---|---|
|`0x10029900` |polling read through protocol vtable+0x5c4, command0085/size1 |implemented, offline reply-model tests |
|`0x100266b0`, wrapper`0x100244c0` |battery read 0780, size 2, storage/route argument, returned argument 1; percent conversion truncates raw×100/255 |static; disabled |
|`0x10026900`, wrapper`0x10024540` |charging-status read 0784, size 2, returned argument 1 |static raw value; disabled |
|`0x1002aaf0` / `0x1002ec30` |sleep read 0783 / set 0703, two-byte big-endian value |static; disabled |
|`0x100271d0` / `0x1002b990` |current X/Y sensitivity read 0485 / set 0405, size 7: storage byte, BE16 X, BE16 Y, zero16 |static; disabled |
|`0x10027510` |generic GetFeature builds host transaction route\|1f and validates returned routing, command, status, size and checksum before decode |implemented for polling, malformed/busy/timeout tests |

The setter0x1002bc10 polls replies because its caller0x1002e080 passes1.
Statuses0/1 remain busy,2 succeeds only after correlation and checksum
validation, and other statuses fail. QindaMouse additionally requires the
expected payload size before decoding a scalar. Its100ms pacing and39 reply
attempts bound one exchange to4 seconds of scheduled waits; these are
conservative policy values, not a claim about vendor-object initialization.
Mutating requests are sent once, including after timeout or malformed replies.
The wired registry entry uses `feature_report: [0, 90]`, so a changed interface
number is accepted only when the actual feature descriptor still matches.
Exact PID identity is independently present in each configuration middleware
module/export name; the lab does not prove Linux collection selection.
Bluetooth, alternative receiver slots and optional accessories remain gaps.

## Fact table

| Fact | Host evidence | Independent check | Status |
|---|---|---|---|
|Exact model defaults and assignment menu |versioned primary package XML/JSON/TXT, hashes in Windows audit |spec/audit consistency tests |static |
|NagaPro wired polling sender, padding/checksum |`0x10021ec0`→`0x1002e080`→`0x1002bc10`→HID boundary`0x1002be4a` |4 native fixtures and encoder/plan comparisons |traced sender only |
|Other native command fields |functions in static table above |saved Ghidra exports |static, codec/storage selector gaps |
|Wired polling replies |GetFeature0x10027510, SetFeature0x1002bc10 |independent reply model and malformed/busy/timeout tests |source-derived, implemented |
|Linux wired collection filtering |host91-byte buffer contract plus runtime report descriptor |correct/wrong/moved-interface matching regressions |implemented |
|Receiver/model routing |no complete model-specific routing implementation |explicit no-traffic refusal |unsupported |

## Art and remaining implementation

The current generic shells cover the 12-button grid/basic thumb controls,
wheel rotation and common DPI/profile controls, but are schematic. Naga
models need a tilting-wheel MMO shell; V2Pro additionally needs the haptic
scroll-stage button and alternative 2/6-button plates. DeathAdder's underside
DPI/power button needs an underside view. Basilisk's underside profile
button is currently explicitly labelled at a schematic top location;
its shape and 13 lighting zones need a dedicated shell. These are recorded
layout gaps, not evidence of extra controls in the current drawing.

No hardware was opened and no native vendor executable was run.
