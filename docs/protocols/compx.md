# CompX host configuration protocol

Driver: `qindamouse/drivers/compx.py`; 18 represented ATK/VXE, Delux and
Pulsar specs. All remain `decoded`. No complete model/vendor transaction has
passed the required independent trace checks, so every offered hardware write
feature is pending in `driver.write_verification`. Experimental hardware
opt-in cannot bypass that requirement. Firmware updates are outside this
work and remain unsupported.

Readback, live status and backup are unavailable on registered specs pending
controller-level proof of profile selection, complete replies and macro
scope. The old full-memory restore is unavailable as well: vendor builders
write specific records, and no source establishes arbitrary changed chunks
through 0x1aff. Demo, pure plans and explicitly synthetic transport tests
remain available for inspection. A synthetic responder is not a protocol
oracle or a device capability check.

## Sources and scope

Host-only evidence is on qinda under
`/mnt/storage/qindamouse-re/evidence/compx/`. Vendor code stays outside git.
The first independent Astra findings are preserved in
`docs/verification/compx-astra-first.json`.

| Source | Identity and scope |
|---|---|
| ATK HUB 3.2.28 | `static/filter-B6RHekbD.js`; exact SHA256 below; allowlisted configuration classes and two reset methods only |
| Delux Gaming Driver 1.0.1.2, `HIDUsb.dll` | SHA256 `abbc0a8175fe91471ae6e082abacd69137ac725f22079104478e6ff0b7a9e6e1`; named configuration exports and `ProtocolDataUpdate` worker 0x1800079c0 |
| Delux `DELUX Gaming Driver.exe` | SHA256 `fa2d44b7bc61e421970205ab3b4e80b3dd98602815751a9e9d25896154ff0a52`; configuration controls and local-byte macro-name parser |
| Pulsar Hub 1.32r2, `HIDUsb.dll` | SHA256 `4629f26b3d69aef37bdfffe44a0feef51421562e4897495e75dcfa00b014fe9b`; configuration records and packetizer |
| Pulsar `Pulsar.exe` | SHA256 `2c720dbef8ed531800e937e00f39f8abfda6a919db36f8e562158ef0b7046aba`; model-name branches beginning 0x14000e115 |
| Delux/Pulsar `usersetting/Config.ini` | base64-decoded model/MID, PID, sensor, stage count and DPIRange records exported separately |

The exact ATK source SHA256 is
`e62a7f70c49ed277fa7b4f850edd4c86cb88c824b48f6e79da997ff4c75fa3e6`.
Only the exported allowlisted configuration classes and reset methods were
reviewed. The full module initializer and all firmware/update paths are
excluded. Tecknet, Venus transport comparisons, installer equivalence and
other-product claims are outside this evidence review.

The vendors share substantial framing and EEPROM structure, but differ in
macro names, final packet lengths, reset sequences and some receiver
commands. Addresses below are Delux unless explicitly labelled otherwise.

## Framing

A configuration request is an output report, 17 bytes including ID 08:

```
08 cmd 00 addr_hi addr_lo len d0 d1 d2 d3 d4 d5 d6 d7 d8 d9 check
check = (0x55 - sum(bytes 0..15)) & 0xff
```

Delux checksum worker 0x18000f060, identify builder 0x18000f160 and writer 0x180012190,
plus ATK `Ke`, establish this framing. Input replies use ID 08. Delux matches
pending commands and compares all 17 bytes for write acknowledgements
(0x180011c8d–0x180011cc5). The driver also validates read address/length.

Delux uses an eight-clock-tick pause, normal timeout 1000 ms and reset timeout
5000 ms. Its writer counts **five sends without an intervening checksum-valid input packet** (initial plus
at most four resends); any such input resets that counter. QindaMouse currently uses three total attempts; ATK retry-controller
code and timing execution have not been supplied. The 500 ms selector wait
and one-second/30-second pairing loop are implementation assumptions pending
controller proof, not established by report-class captures.

Static configuration constructors establish identify 01 (length 8 with four
challenge bytes), battery 04, pair 05/status 06, EEPROM write/read 07/08,
reset 09, get/set profile 0e/0f, version 12, simple receiver light 14/15 and
long-range 16/17. ATK receiver RGB uses 18/19. Delux receiver RGB 18 has six
colour/effect fields and an enable condition, without ATK's sleep field;
Delux slave-version is b3. These vendor differences must not be inferred from
one common class. Update/bootloader commands are deliberately omitted.

## Static record layout

Delux `MouseConfigParser` 0x180007060 and `ProtocolDataParser` 0x1800074a0
establish the following common locations. A scalar field is `[value, check]`;
a three-byte record appends `check`, so each complete record sums to 0x55.

| Address | Contents |
|---|---|
| 0x0000 | polling code field |
| 0x0002 / 0x0004 | stage count / current stage fields |
| 0x000a | lift-off field |
| 0x000c + 4i | eight DPI register records `[x,y,flags,check]` |
| 0x002c + 4i | eight stage colours `[r,g,b,check]` |
| 0x004c | DPI light mode/brightness/speed/enable, four scalar fields |
| 0x0060 + 4i | sixteen button records `[class,v1,v2,check]` |
| 0x00a0 / 0x00a7 | decoration light seven-byte record / enable field |
| 0x00a9..0x00b9 | debounce, motion sync, light timeout, angle snapping, ripple control, movement light suppression, sensor sleep enable/time, performance mode |
| 0x0100 + 0x20i | shortcut blocks |
| 0x0300 + 0x180i | sixteen macro slots |

`ProtocolDataUpdate` supports two-byte scalar and four-byte DPI/colour/button
writes in the Qt tools. This does not establish every ATK-specific short
write. In particular ATK `ct` builds the combined four-byte rotation/enable
record at 0xbd. The previous independent two-byte writes at 0xbd/0xbf are
refused; both settings remain gaps. Unreviewed auxiliary offsets and bit
meanings are hypotheses in the implementation, unavailable for hardware.

Light timeout at 0xad, sensor timeout at 0xb7 and sensor-enable at 0xb5 are
independent. The ATK/VXE `sleep` UI now changes only the light timeout.
Independent sensor sleep fields remain explicit Windows gaps rather than
forcing enable=1 or overwriting a separate timeout.

The DPI-light mode checksum is validated. An invalid mode field uses the
vendor default breathing (2); other fields likewise use their documented
fallbacks. Delux brightness has ten levels and speed five; ATK has three.

## Shortcuts and macros

Shortcut blocks are `[count, count*3 event bytes, check]`. State/type masks,
three-byte events and check placement are statically supported by Delux
0x1800096b0/0x180009790. The current offline ATK shortcut codec assumes padding to ten or twenty bytes; Qt tools
send the actual `3n+2` length. Delux 0x180007830/0x180007720 and Pulsar
0x180008120/0x180008010 preserve the actual final remainder. For forward→B,
the static Qt report is `0807000180080281050041050087000068`.

Macros have a 31-byte name field, count at 0x1f, five-byte events
`[state|type,v1,v2,delay_hi,delay_lo]`, then check over count and events.
Delux 0x180009890/0x180009970 copy name bytes without Unicode conversion;
the UI uses `QString::fromLocal8Bit`. QindaMouse currently handles printable
ASCII names (up to 30 bytes) for Qt tools. Non-ASCII raw names stay opaque;
encoding such a new name is refused while the Windows code page is unknown.
This reduced name support is an explicit gap. The current offline ATK name codec assumes UTF-16LE with a
30-byte limit; the historical empty-name header is retained for ATK only.

Qt tools accept 2–70 encoded events and preserve zero delays. ATK's current
codec uses 1–70 and a one-millisecond minimum; controller-level semantic
proof remains pending. Qt macro packet tails use actual `5n+0x21` length;
The offline ATK codec assumes padded tails. Unequal-delay scroll pairs stay opaque instead of
losing the first delay. Unknown names/events are not decoded into an editable
slot and are not rewritten by an unrelated edit.

The source-class fixture takes already-encoded button triples: it proves
serialization, not user-level action semantics, shortcut construction, macro
mode meanings or factory assignments. Those ATK semantic tables/callers are
missing from the allowed evidence and remain pending proof. The macro image
scope (global versus per-profile) is also unestablished. The current offline
model reads macros from the initially active profile and writes them there;
registered read and write paths stay unavailable until scope is resolved.

## Identification, DPI and profile selectors

The reviewed Delux/Pulsar Config.ini files establish their represented PIDs,
MID-to-sensor assignments and six-stage limits. Pulsar DPIRange contains
10-DPI values through 10000, then 50/100-DPI ranges. Its UI bounds now start
at 10 with step 10; the codec validates the piecewise encodable values and
rejects unsupported intermediate values. Both specs retain pending DPI proof.

ATK PID/CID/MID/link filters, model feature/version gates, UI value tables and
DPI conversion functions/tables `de`, `ue`, `le`, `ge` are not in the exported
configuration-class evidence. Literal vectors and Python codec tests do not
establish their truth or the historical exhaustive-comparison claim. All
model-specific write capabilities remain pending for that reason. No current
source run exercises input decoding or complete identification behavior.

Selector 0f/index framing is supported by the record classes and Delux
SetCurrentConfig 0x180010db0. The earlier offline traversal now requires a
valid original selector before visiting any profile; failure or an out-of-
range reply raises without switching. It records an attempted switch before
sending and restores the original selector in `finally`, including a lost
selection reply. These tests establish driver error behavior only. They do
not prove that selection is transient rather than persistent, or establish
macro scope, so registered multi-profile reads/backup are unavailable.

## Verification facts and lab cases

`static` means a host listing/table was inspected. `source VM` means the
allowlisted JavaScript builder ran with captured input/output. Neither means
a device result or native Ghidra execution. Every complete hardware operation
remains unavailable pending qualifying independent reference traces.

| Fact | Evidence | Actual execution coverage |
|---|---|---|
| output frame/check | ATK Ke; Delux checksum/writer | Ke source VM; static input framing |
| exact write echo and address matching | Delux writer | static; synthetic reply tests only |
| selector, pairing request, long-range/simple receiver builders | Le/Dt/Tt/Ge/Xe | source VM serialization only |
| receiver RGB payload ordering | Ne | source VM ATK form only; Qt differs |
| button four-byte serialization | Ae/rt | source VM with pre-encoded triples; semantic gap |
| DPI/colour record serialization | Je/et | classes exported/hashed but not invoked by the source runner; static only |
| composite settings and DPI light | at/st/ct/tt/Ze/ht | source VM builder only; shorter/controller writes unproved |
| reset09 + sixteen ATK slot clears | resetDevice/_resetMacro | exact 65-report source VM capture; controller/device effects unproved |
| Qt record maps, names, count/delay rules and tails | named HIDUsb exports and ProtocolDataUpdate | two isolated native encoder/queue paths and regression tests; other branches static |
| model filters, DPI tables, semantic encoders, macro scope, retries/selector/pairing timing | missing controller/table exports | gaps; not established by class fixtures |
| full read/backup/restore/Apply/reset | missing complete transactions | gaps; unavailable |

`tools/compx_trace.js` evaluates only allowlisted verbatim configuration
classes and two reset methods from the pinned source in a JS VM, with no
imports, network or HID API. Inputs, class/method source ranges, hashes and
reports are stored in `tests/fixtures/compx/atk-report-classes.json`; recipe
`lab/cases/compx-js.json`. Symbolic UI enums are stubbed. Module initializers
and updater code never run. These are source-VM captures, distinct from native
Ghidra p-code traces. The original literal vectors have no retained execution
provenance and are labelled static regression data.

## Windows parity and review corrections

All 18 models retain a Windows audit, including firmware-update and
application-profile gaps. The four Qt grouped specs additionally retain
lift-off, debounce, sleep, performance-mode and macro-name limitations.
Grouped Delux buttons use the neutral label “DPI button” because some model
entries place it on top and others underneath. Legend-like assumptions or
unrepresented hardware are not inferred from a shared USB identifier.

The first Astra review identified six critical codec/read defects and twelve
major evidence/availability issues. Corrected code now separates Qt name and
packet rules, preserves Qt zero delays, refuses one-event Qt macros, preserves
unequal scroll delays as opaque, validates DPI-light mode check and refuses
an unknown original selector. Raw restore and short rotation writes are
unavailable. Independent sleep fields are no longer coupled. All remaining
controller/model proof gaps are explicit metadata that blocks hardware.
No spec is promoted above `decoded`, and no full parity or hardware
confirmation is claimed.

## Native Qt encoder cases

`lab/cases/compx.json` runs the Delux DLL's own x86-64 instructions in the
strict Ghidra p-code runner. `qt-shortcut-final-eight-bytes` observes the
17-byte frame at offset 3 of a preallocated host queue record built by
0x180007720. `qt-macro-final-three-bytes` exercises that same helper for the
last three macro bytes at 0x328. Vendor checksum 0x18000f060 executes in both.
`qt-macro-ascii-ab-zero-delays` executes MacroKeyToBuffer 0x180009890 with
ASCII name AB, key A down/up and zero delays, observing its 43-byte image.
Only memcpy and the post-construction MSVC cookie check are stubbed.

Fixtures under `tests/fixtures/compx/` record the binary and canonical case
SHA256, ABI inputs, Ghidra version, instruction count, helper calls and bytes.
These are encoder/queue **record** observations, not HID sink captures or
complete transactions. No device, worker thread or native vendor code runs.
They independently reproduce the corrected Qt name/delay and final-length
examples; they do not resolve macro scope, controller order, model filters or
other outstanding proof. Hardware availability remains unchanged.

The third review snapshot further restricts registered ATK candidate plans:
short DPI/colour writes, short composite-setting writes, shortcut padding and
populated macro name/tail paths are refused until actual ATK caller proof
exists. Their old code remains usable only in explicitly synthetic fixture
specs without verification metadata, and is not an established vendor form.
Discovery preserves unresolved ATK candidates without speculative identify
traffic while filter/decoder proof is pending. Qt audits now explicitly
retain onboard-profile selection as a gap while their represented profile
count remains one.

A selector reply must declare exactly one payload byte. Lossy macro forms
(including nonzero second values on keys) remain opaque, and an editable
macro must reproduce its captured name/event prefix byte for byte. Qt version
major bytes format in decimal, minor in hexadecimal (Delux reply handler);
the offline ATK formatting remains an assumption.

The frame diagram and native queue cases cover the unflagged length branch.
Delux 0x1800077ac/0x18000f188 and the Pulsar equivalent can set length bit 7
under another host configuration flag. Its meaning and controller path remain
unresolved; no mode is inferred from that bit.
