# Sinowealth OEM host configuration protocol

`qindamouse/drivers/sinowealth.py` represents the wired Glorious Model O/O-
(first generation, 258a:0036) and Trust GXT 970 Morfix (145f:02b9). Both stay
`decoded`. Implemented vendor-derived settings writes are available without
hardware confirmation or opt-in. Missing native traces are provenance notes,
not write restrictions. No device or native vendor executable was used in
the offline verification. Firmware/update paths remain excluded.

The candidate can read the settings block and show static byte previews.
`write()` performs a fresh settings read and applies only requested changes;
immutable previews cannot supply that reply, so direct `execute(plan)` is
refused before any report. Normal macro upload and bindings follow the vendor's binding-driven sequential
allocation, including shared references and sparse local library slots. Existing button
and macro contents are not established by the decoded reader; settings
backups are incomplete and cannot promise a rollback of those tables.

## Sources and observed scope

Host evidence lives on qinda in
`/mnt/storage/qindamouse-re/evidence/sinowealth/{mo,gxt}/`. MO means
`glorious-model-o-v1/unpacked/software.d/app/OemDrv.exe` (1.0.0.6), SHA256
`74d822f9cfd0b229b6612cd46cc8aeb26574311d27b05cc294cd39d66d5380c9`.
GXT means `trust-gxt970/unpacked/inno/app/Trust GXT 970.exe` (1.0.0.7), SHA256
`cb03ad030f514429b5a4107135a07877e247f3c499b4ebabfb41629d05d78769`.
Both configuration builds use CDrv8948 (`Cfg.ini` MsFw=0x002). Their host
transport Lowerdev.dll has SHA256
`f565b735a294bcf647efbb82566b8d3257c0539177495406cb2150a7295fe13f`.

The configuration Cfg.ini files establish USB IDs, sensor/DPI tables and
logical factory button slots. Physical side-plate placement is outside the
current evidence. Trust text.xml confirms ordinary effect names and names
`tc_ms2_led13` Response; ShowReaction=1 exposes effect 10, called Reaction
in QindaMouse.

## Reports and reads

The host opens configuration handles for usage page ff00, usage 0001,
distinguished by feature lengths (MO 0x412f60/0x412f80; Lowerdev 0x10001489).
Report ID 05 is six bytes; report ID 04 is 520 bytes. Linux access to both
reports on the selected node still needs descriptor evidence. The driver
rejects known nonempty report-ID metadata missing 04 or 05; empty metadata
does not establish descriptor compatibility.

| Outgoing request | Host use |
|---|---|
| `05 01 00 00 00 00` | product-signature query, sent by both vendors |
| `05 11 00 00 00 00` | profile-1 settings request, then get-feature 04 |
| `04 11 00 7b 00 00 00 00 <0x8c bytes>` | settings write, declared length 0x7b |
| `04 12 00 50 00 00 00 00 <80 bytes>` | twenty button records |
| `04 30 02 00 00 00 00 00 <id> <0x1fe bytes>` | normal macro buffer, sequentially allocated through bindings |

Outgoing data reports are zero padded to 520 bytes and add no checksum
(MO 0x413f10/0x413fc0/0x414060). This does not prove every returned byte's
meaning or a universal response checksum rule. The host readers copy settings
from offset 8 and do not validate the echoed command/length/reserved fields
claimed by older notes. Synthetic replies in the tests are not evidence of
those fields. Declared length 0x7b versus copied 0x8c does not establish what
the device persists.

MO waits 40 ms between a read command and get-feature; GXT waits 20 ms
(constructors 0x412e07/0x4127c7). Both query the signature; configured PSD
controls comparison, not whether the query is sent. MO compares V103. The
driver expects settings marker 0x64 and rejects a mismatch. MO's historical
retry loop has a defective marker-rejection branch, so this driver check is
stronger than that particular vendor path rather than a vendor guarantee.

## Settings layout and preservation

MO 0x4158f0 and GXT 0x415410 fill the following fields:

| Offset | Meaning |
|---|---|
| 00 | expected marker 64 |
| 01 | sensor code masked with 3f: 06 PMW3360; 0b PMW3325; 0e PMW3327 |
| 02 | low-nibble polling 1/2/3/4 =125/250/500/1000; bit 0x80 explicit XY mode |
| 03 | enabled count in low nibble; current enabled ordinal in high nibble |
| 04 | disabled-stage bit mask |
| 05–14 | up to eight scalar DPI registers, or eight X/Y pairs |
| 15–2c | eight stage RGB triples |
| 2d | selected lighting effect |
| 7a | lighting-off value (MO3, GXT0) |

MO's exact table is 400–12000 by 100, raw 3–119. GXT PMW3325 maps 200–5000
by 100 then 5500–10000 by 500 to raw 1–59. PMW3327 maps 200–6200 by 100,
6500–12000 by 500, then 12400, to raw 1–74 (0x46dc50). GXT factory lists are
800/1600/2400/3200/4000/5000 for sensor1 and
800/1600/2400/3200/4000/6200 for sensor2. The UI conservatively offers the
PMW3325 range; broader capabilities remain gaps.

Unknown enabled DPI registers cause an error rather than nearest-entry
"decoding". Unknown disabled slots use a display placeholder and retain their
raw values while disabled. Omitted configurable stages are explicitly
disabled. Colour-only changes preserve the explicit XY bit even when axes
are equal; the current model cannot separately switch an existing XY mode
off. Requested numeric values still snap to the candidate's sensor table.
GXT stage colour (1,1,1) is a sentinel and writes (0,0,0).

Effect 2 uses its first colour at 31–33; effect 3 has a count at 35 and all 21
palette bytes at 36–4a. Selecting one-colour GXT breathing sets count 1 and
clears the other 18 palette bytes before copying the chosen RGB. MO effect 10
uses 76–78. MO effect colours are R,B,G; GXT is R,G,B. Brightness and speed
nibbles and inactive effect fields stay as freshly read unless represented
by an explicit supported edit. Most lighting controls remain gaps.

## Buttons, domains and macros

Button records are four bytes. MO 0x4147c0/0x4145e0 and GXT
0x414180/0x413f80 establish mouse masks, scroll records, key/media records,
DPI operations and special functions. The unused record is `50 01 00 00`.
The host builds the complete twenty-record table from its own configuration;
QindaMouse's candidate does likewise and warns that bindings absent from its
local state will be replaced. This is no claim that device readback is
impossible; only that it is not established through this decoded path.

The identical 108-entry HID/VK tables at MO 0x5df160 and GXT 0x5e73c0 bound
accepted keyboard usages. Usage 0x68, for example, is absent and refused for
keys and macros. Model parameter restrictions are checked at the driver
boundary; horizontal scroll is accepted only for GXT. Macro modes/counts and
fire values must fit the established one-byte domains.

MO 0x414e80 and GXT 0x414950 establish isolated macro event encoding: a
big-endian count, three bytes per event, high-nibble type (mouse 1/key 5/
modifier 6), pressed bit 0x80, 12-bit delay after each event, and low-byte-zero
substitution. The candidate caps at 168 events. Literal examples are static
transcriptions, never emulated vendor traces. In the Ctrl+A example with
A-down delay 30 and A-up delay 300, the hold is 30 ms followed by a 300 ms pause.

The vendor apply path discovers macros through logical K1..K20 bindings and
assigns each referenced library macro one buffer, sequentially starting at 1
(MO 0x415b40; GXT 0x4157c0 disassembly 0x415840..0x415969). Shared references
reuse the same buffer even with different playback modes. The hardware matrix
slot receives the assigned buffer ID in byte 1. QindaMouse rebuilds this table
and uploads the unique referenced macros before it, rather than using local
slot+1. An unbound macro has no vendor wire allocation and is refused. Bullet/recoil records are also unimplemented:
the provisional 60 record becomes 61,62,etc after sequential record-index
post-processing, and its buffer ID is separately ORed with 0x80 into byte 1.

## Transactions and timing

MO 0x417730 reads settings before applying table/settings changes. Its button
and macro writes wait 22 ms afterward; settings wait 20 ms afterward. GXT
0x417710 handles macro/table writes before its settings read/modify/write.
Normal macro writes have 20 ms before and 38 ms after. Buttons wait 38 ms afterward. Settings read and write calls have
38 ms before them, in addition to the low-level 20 ms read wait; no equivalent
post-settings sleep is claimed.

`write()` validates the candidate before I/O, rereads at the relevant point,
checks the sensor is unchanged, then merges only the requested settings into
the fresh block. A change made externally after the first read is preserved.
These sequences are source-backed and checked offline. Native trace coverage
and Linux descriptor captures remain provenance gaps; complete rollback is
unavailable because button/macro readback is not established.

## Verification and remaining gaps

Neither hardware tests nor complete native execution are prerequisites.
Trust offers effect 10 as Reaction (ShowReaction=1 and text.xml
`tc_ms2_led13` Response). Full button/macro backup, missing lighting controls, LOD, reset and other
Windows gaps remain visible. Model O debounce uses command 1a.

| Fact/path | Independent evidence | Current status |
|---|---|---|
| report IDs/sizes/outgoing headers | host wrappers and Lowerdev | static |
| settings/DPI tables/colour sentinel | both fills and Cfg.ini | static; edge regressions |
| finite keyboard domains/model restrictions | both converters and 108-entry table | static; boundary regressions |
| one-colour breathing palette | GXT 0x415b50 | static; full 21-byte vector |
| explicit XY/enable masks/unknown DPI | both fills | static; preservation regressions |
| fresh settings RMW and distinct delays | MO 0x417730/GXT 0x417710 | static; behavioral transaction checks |
| normal macro allocation/upload | MO 0x415b40; GXT 0x4157c0/0x417710 | static; sparse/shared-reference and timing regressions |
| Linux descriptor and complete sequences | no supplied capture | gap |

The first Astra findings are preserved in
`docs/verification/sinowealth-astra-first.json`. Tests use a deliberately
synthetic settings block with non-default effects, LOD and tail bytes, not a
factory oracle. No independent vendor-function execution fixture exists for
this family yet, and no hardware confirmation or full parity is claimed.
