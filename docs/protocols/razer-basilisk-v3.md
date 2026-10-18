# Wired Razer Basilisk V3

The wired V3 is **1532:0099**, distinct from the V3 Pro's 00aa/00ab. Its exact
Synapse middleware selects interface 3. Firmware 1.2 exposes input on interfaces
0–2 and configuration on 3: an unnumbered 90-byte Feature report with top-level
Consumer Control usage. QindaMouse selects this capability, preferring the
vendor's interface when multiple collections qualify, rather than Mouse usage.

The [source receipt](../verification/basilisk-v3-source.json) records immutable
hashes and source offsets. Originals reside on qinda in
`/mnt/storage/qindamouse-re/basilisk-host-20261018/`. Primary sources are the
[exact model middleware](https://apps.razer.com/synapse/products/153/mw/) and
[wired V3 masterguide](https://dl.razerzone.com/master-guides/RazerSynapse3/BASILISKV3-00000153-en.pdf).
The metadata's erroneous V2 manual link is not used.

## Framing

Protocol 25 has a 90-byte body plus zero report-ID prefix in the 91-byte hidraw
API buffer. Body fields: status at 0, transaction at 1, reserved zero at 2–4,
payload size at 5, class/command at 6–7, payload at 8–87, XOR of 2–87 at 88,
and reserved zero at 89. WebUSB uses SET_REPORT 09 / GET_REPORT 01, value 0300,
interface 3. Hidraw performs the equivalent feature ioctls without USB resets
or driver detachment.

The driver rotates valid wired transaction IDs 1–30, correlates command and
transaction, validates length/checksum/status, and uses the source's 5 ms
pacing. Status 0/1 and stale replies cause bounded reads; 2 succeeds and
3/4/5 fail. Reply reads are bounded to approximately one second. Mutating
requests are never resent after ambiguous replies. Setter acknowledgements
need not echo payloads. Complete operations hold the shared physical-device
thread/process mutex.

## Implemented fields

Selectors below are source storage/class arguments, **not onboard slot IDs**.
Selector 1 targets current persistent state; current sensitivity uses 0.

| Feature | Get / set | Payload |
|---|---|---|
| Firmware | 0081 / — | Two version bytes; no serial query |
| Polling | 0085 / 0005 | Interval 8/2/1 for UI rates 125/500/1000 Hz |
| Live X/Y DPI | 0485 / 0405 | Selector 0, BE16 X/Y/Z; opaque Z retained |
| DPI stages | 0486 / 0406 | Selector 1, 1-based active stage, count, then ID/BE16 X/Y/Z records |
| Button assignment | 028c / 020c | Selector 1, button ID, normal 0/Hypershift 1, function, data size, five data bytes; SDK length override 10 |
| Active onboard slot | 0584 / — | Snapshot/write consistency check; no slot switch |
| Tactile/free-spin mode | 0294 / 0214 | Selector 1, mode 0/1 |
| Scroll acceleration | 0296 / 0216 | Selector 1, boolean |
| Smart Reel | 0297 / 0217 | 80-byte request: selector 1, boolean, zero padding |

DPI supports 1–5 stages, 100–26000 in steps of 50, separate X/Y. Existing stage
IDs and opaque Z values survive edits; table changes also apply live X/Y.
Mouse/scroll/key/modifier, disabled, double-click, DPI up/down/cycle/clutch and
Hypershift bindings use the original assignment converters. Per-button defaults
use model 153's own defaults. Opaque bindings show **Keep device binding** and
survive unrelated edits. Snapshot bytes are hidden from normal Device info.
Writes reread state before committing the GUI snapshot. Connection, discovery
and status paths never change settings.

Firmware 1.2 returns mode zero for both binding layers. The request selects the
layer; class/button, command, transaction and checksum still validate the reply.
The logical request mode is retained for future writes. Binding getters return
10 bytes, and Smart Reel returns two bytes despite its 80-byte request. Tests
cover these behaviors. Generic SDK presence is insufficient: the unsupported
LKScrollWheel command is not used on the V3.

Other onboard slots, full profile/RGB serialization, macros, application
profiles, calibration and advanced assignments remain explicit codec gaps,
independent of hardware ownership or opt-in. Complete factory reset is absent;
backups identify a readable-field snapshot with full restore unavailable.
Raw execution validates the complete batch before I/O and cannot send reset,
slot-switch, firmware/update or arbitrary SDK commands.

`tests/test_driver_razer_basilisk.py` uses captured sensor reads, an independent
device-state emulator, malformed/busy/stale replies and eight complete framing
fixtures. `tools/analyze_razer_webhid.cjs` indexes the vendor bundle statically;
`tools/razer_webhid_reference.cjs` executes only three pure original framing
methods in an isolated Node VM. No installer or full vendor bundle executes.
Physical verification used reads only, preserving the user's settings.

The SVG uses this wired model's own manual top/side/base drawings, sloping cap
joint, thumb trigger, wheel controls and underside profile button.
