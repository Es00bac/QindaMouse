# Holtek, Redragon RDCfg (`holtek-redragon`)

The 04d9 (Holtek) gaming mice configured by Redragon's multi-model tool
"REDRAGON Gaming Mouse" 1.0.58, `RDCfg.exe`. Driver:
`qindamouse/drivers/holtek_redragon.py`; specs: `qindamouse/devices/redragon-*.json`.

## Current availability

These 35 models remain `decoded`. Vendor source analysis and offline checks
establish their configuration paths without hardware confirmation, native
execution or another model review. The incorrect universal memory reader
has been replaced by the exact mixed report-02/report-03 field readers.
Read, status and typed partial backup are available on registered specs;
the session can save that snapshot before a source-backed setting write.

The snapshot contains only fields actually returned by vendor-shaped reads.
It explicitly omits macro bodies, scroll speed, lift-off, polling for profiles
4–5, and type-4 lighting selector/header bytes. Missing fields are not
zero-filled or inferred from factory defaults. Raw and partial-snapshot restore
are separately refused because a complete field-specific restore transaction
is not implemented. Unknown buttons/effects and unread macros survive unrelated
edits. Source-backed button, DPI, ordinary lighting and profile changes remain
usable; grouped polling and scroll writes require five explicitly known values.
Type-4 lighting edits remain specifically unavailable without the missing
selector/header snapshot. Browser dispatch and OS pointer speed remain host
integration gaps; their wire facts are documented below without offering
actions that the current service cannot perform.

## Sources

| File | Identity |
|---|---|
| `app/RDCfg.exe` (PE32, Qt5 Widgets, MinGW, hidapi) | sha256 `9e8c21b190a7a7e36016aabb5fa80126d13a085fb601cbb1441509cf78e11257`, built 2022-07-27 |
| `userappdata/REDRAGON Gaming Mouse/Config.ini` | `[Mouse_List]`: 54 models with VID, PID, two usage pages, bcdDevice range, name |
| `app/REDRAGON Gaming Mouse/<model>/Profile/DefaultProfile.prof` | each model's factory profile (button functions, DPI indices, polling, lighting) |

Addresses below are RDCfg.exe virtual addresses. Facts came from objdump,
Ghidra (through REA) and `tools/rdcfg_trace.py`, which interprets RDCfg's own
report builders over its disassembly with a model name filled in and records
the reports they hand to `hid_send_feature_report`. RDCfg keeps per-model data
(button slots, sensor, lighting table) in code branches on the model name, so
the per-model tables are its output. The interpreter executes the *selected
builders listed as traced* in the fact table; other test vectors in
`tests/test_driver_holtek_redragon.py` are static transcriptions of the
disassembly, and functions that were never executed (the Fire dialog's
conversion 0x4664a0, the sniper slider setup 0x4860b0, the alternative
lighting writer 0x459230, the macro editor 0x443700/0x445e80/0x446750 —
macro triples are seeded inputs, not interpreter output) are marked static
per fact below. Nothing was run on Windows and no mouse was attached.

## Related family

The separate `holtek` driver serves Venus MMO models. Its protocol is audited
in its own branch; no statement about that vendor binary is part of this
RDCfg evidence review.

## Transport

Interface 2 has two top-level collections (Config.ini `USAGEPAGE_0 = 0x000c`,
`USAGEPAGE_1 = 0xffa0`, usage 1; device paths `&mi_02&col01` / `&col02`,
0x4b20b0). RDCfg (0x456a50, 0x4577e0) opens both: every request goes to the
0xffa0 collection; it reads input reports from the consumer collection in a
thread (0x485ae0: byte 1 = `ff`, byte 2 = `1f`..`26` dispatch browser
or mail functions on the host). QindaMouse matches interface 2 with
usage page 0xffa0 and a bcdDevice range when models share a PID.

Reports (ID first, then the bytes below, zero padded):

| Report | Size | Use |
|---|---|---|
| 02 | 16 | small writes and selected reads; read data starts at offset 8 |
| 03 | 64 | RDCfg's scroll-speed write (0x458580) and some reads (0x45b3a0, 0x45b960) |
| 04 | 1024 | macro upload (0x45a9f0) |

RDCfg's read builders use different request and response IDs and lengths.
For example, active-profile and ordinary-light reads use report 02, but DPI
0x45b3a0 sends a 16-byte report-03 request asking for 32 data bytes,
then receives a 64-byte report-03 reply; button
0x45b960 sends a short report-02 request and receives report 03. The old
generic reader does not reproduce this. Complete-area and macro-slot reads
have no qualifying vendor equivalent. Their presence in a synthetic test
responder does not establish a device capability.

## Commands

| Bytes | Meaning | RDCfg |
|---|---|---|
| `02 f5 00` | start session | before every read pass and write pass |
| `02 f5 01` | end session | after them |
| `02 f2 lo hi n` | selected short reads at `hi:lo`; response layout is builder-specific | 0x45aed0, 0x45af80, 0x45b1f0 |
| `02 f3 lo hi n 00 00 00 d0..d7` | write `n` (1-8) bytes | all writers |
| `02 f1 02 m` | commit category `m` | see below |

Commits RDCfg sends: `01` after the active profile, `02` after DPI records and
current stages, `04` after per-profile lighting (0x459230), `08` after polling
and lift-off, `10` after the current stages and to close. Its full write
(0x45f260, the Apply button) ends with `f1 02 04`, `01`, `02`, `08`, `10`
(0x459c90). RDCfg never sends an F1 reset or any other F1 sub-command.

Examples (M908, from the builders):

    02 f5 00                                  start
    02 f3 9a 00 04 00 00 00 90 00 1e 00       profile 1 record 6 (side 1): key '1'
    02 f3 44 00 05 00 00 00 01 0b 00 0b 00    profile 1 DPI stage 1: 500 DPI (PMW3327)
    02 f3 32 00 06 00 00 00 02 00 02 00 02 00 polling of profiles 1-3: 500 Hz
    02 f3 46 04 02 00 00 00 00 00             lighting select
    02 f3 49 04 07 00 00 00 ff 00 00 02 04 00 02   profile 1 lighting: red wave, speed 5, brightness 2
    02 f1 02 04 / 01 / 02 / 08 / 10           commit
    02 f5 01                                  end

## Memory map

| Address | Bytes | Contents | Written by RDCfg |
|---|---|---|---|
| 0x0020 + 2p | 2 | scroll speed of profile p, `[v, 00]` (profile field +0x57) | 0x458580 (report 03) |
| 0x002a | 2 | lift-off distance (2903 3399/3395, 2935 3395, 2915, 2761-F) | 0x458e20, commit 08 |
| 0x002c | 2 | active profile `[p, 00]` | 0x459160, commit 01 |
| 0x0032 + 2p | 2 | polling code of profile p `[code, 00]` | 0x458350 |
| 0x003c | 1 | `1f` (`07` for 2713 3325: three profiles) | 0x45bf60 |
| 0x003e | 2 | `00 00` | 0x457970 |
| base | 2 | not written (base = 0x40, 0x100, 0x1b0, 0x260, 0x310) | - |
| base + 2 | 1 | current DPI stage 0-4 | 0x458670, commits 02, 10 |
| base + 4 + 6i | 5 of 6 | DPI stage i `[used, X lo, X range, Y lo, Y range]` | 0x4587c0 |
| base + 0x42 + 4r | 4 | button record r | 0x45d280 |
| 0x0446 | 2 | lighting select; `00 00` except lighting type 4 | 0x457a20 |
| 0x0448 + 8p | 8 | lighting of profile p; RDCfg writes bytes 1-7 | 0x457a20, 0x459230 |
| 0x0478 + 200n | 200 | macro n (report 04) | 0x45a9f0 |

The offline model reads and backs up 0x0000-0x0477 and only ever writes the
records in this table that RDCfg writes for a setting it changed: lighting
select and records, polling, current stages, DPI records, active profile,
button records, scroll speed and model-specific lift-off. It also backs up
macro slots referenced by button records and writes edited slots in report 04.
Addresses 0x3c and 0x3e are left alone.

## Button records

`[type, b1, b2, b3]`; RDCfg's function table at 0x4bb320 maps its menu ids to
records, the menu slot (0x4756d0) maps QActions to ids, 0x45d280 builds them.

| Record | Function (RDCfg id) | QindaMouse action |
|---|---|---|
| `00 00 00 00` | Button Off (0x10) | disabled |
| `81`/`82`/`83`/`85`/`84` | Left/Right/Middle/Forward/Back (1-5) | mouse |
| `90 00 uu 00` | Single key (6); uu = HID usage (0x430a70 converts) | key |
| `8f mm uu 00` | Combo key (7) and the Windows shortcuts (0x11-0x1e, e.g. `8f 01 1b` Cut); mm = Ctrl 1, Shift 2, Alt 4, Win 8 | key with mods |
| `8e 01 lo hi` | media and mail (0x26-0x2e): `cd`, `b7`, `b6`, `b5`, `e9`, `ea`, `e2`, `0183`, `018a` | consumer (those usages) |
| `8e 01 ff 1f`..`25` | browser home/back/forward/stop/refresh/search/favourites (0x1f-0x25) | browser action; the mouse reports `[id, ff, code]` and the host performs it (`host_action`, input service) |
| `88` / `8a` / `89` | DPI switch / DPI + / DPI - (0x2f-0x31) | dpi cycle/up/down |
| `97` / `98` | Rate + / Rate - (0x32, 0x33) | polling-up / polling-down |
| `8b` / `8c` | Scroll up / down (0x34, 0x35) | scroll up/down |
| `9b 04 00 00` | LED switch (0x36; `9b 08` on 2850 and lighting type 4) | lighting-cycle |
| `9a 01 xx yy` | Sniper (0x37): X/Y codes of the sniper DPI | dpi shift; model-specific values |
| `94` / `95` / `8d` | Profile + / - / switch (0x39-0x3b) | profile up/down/cycle |
| `99 tt cc dd` | Fire key (0x0c): target (`81` left, `82` right, `84` middle, or key usage), clicks, delay/10 ms; factory `99 81 03 00` | fire, 1-255 presses, 10-250 ms in 10 ms steps |
| `91 nn ll hh` | Macro (200): slot in low six bits; bit 7 hold / bit 6 toggle, otherwise 16-bit little-endian loop count (`ff ff` with a mode) | macro; normal Windows dialog 1-255, wire 16-bit |
| `9d ...` | Gun file (0x1fe), same slot/play-mode fields as `91` | recoil macro |

A record is decoded only if encoding the decoded action gives the same four
bytes; anything else reads as factory default and is written back unchanged.
A spec button whose factory record has no exact action (for example the 0 ms fire key)
carries it as `driver.factory`.

The per-model writer 0x45e2f0 sends profile slot s (0-41 in the .prof) to a
record index; 0x45d280 remaps a few positions per model (e.g. M719: fire 5,
forward 3, back 4; Legend: side keys at 8-23). The resulting indices are in
each spec's buttons and in the table at the end.

## DPI

Five records per profile; byte 0 is 1 when the stage is in the cycle (DPI-ON
in RDCfg), the current stage is base + 2. RDCfg works in slider indices; the
index range per sensor is set in 0x437960, index to DPI in 0x432cb0, and the
writer 0x4587c0 turns an index into register code and range bytes. The
sensor comes from the model name (0x431fd0; the ids are the PixArt part
numbers):

| Sensor | Index | DPI | X code (`lo`, `range`) |
|---|---|---|---|
| 3325 | 1-75 | v x 100 to 5000, then +200 to 10000 | table 0x4bb2df[v], 0; above 50: [v-25], 1 |
| 3327 | 1-92 (Mammoth 106) | (v+1) x 100 to 6200, +200 to 12400 at 92, then 12300 + 300 x (v-92) to 16200 (12600 at 93), 16400 at 106 | table 0x4bb1dc[v], 0; [v-31], 1; [v-52], 4 |
| 3360 | 1-180 | v x 100 to 12000, +200 to 24000 | v-1, 0; above 120: v-61, 1 |
| 3389 | 2-480 | v x 50 to 16000, +100 to 32000 | v (16 bit); above 320: v-160 with bit 7 of the high byte |
| 3399 | 0-599 | (v+1) x 50 to 20000, +100 to 40000 | v; from 400: v-200, bit 7 (Y from 401) |
| 3395 | 0-779 | (v+1) x 50 to 26000, +100 to 52000 | v; from 520: v-260, bit 7 (Y from 521) |
| 3212, 3104, 3335, 3333 | | | not supported: rounded display values, X/Y swapped (3104), X only with duplicate codes (3335) |

The Y code uses the same rule; the 3399/3395 writers switch Y to the high
range one index later than X, and the driver reproduces that. A requested
DPI snaps to the nearest table value. Undecodable codes make that profile's DPI opaque (`None`), retaining the
exact block in its field snapshot; unrelated settings never rewrite it.

## Polling

Code per profile at 0x0032 + 2p: `08` 125 Hz, `04` 250, `02` 500, `01` 1000
(RDCfg's refresh 0x461420). RDCfg writes profiles 1-3 (6 bytes at 0x32) and
4-5 (4 bytes at 0x38), then commit 08. The reader `0x45b1f0` has a concrete
bug: it sends `02 f2 32 00 05 ...` twice, assigning the repeated response to
profiles4–5 rather than requesting0x38. QindaMouse uses the first reply for
profiles1–3 and reports the other two as unknown. A polling edit must supply
all five rates explicitly; no unknown profile is silently reset to a default.

## Lighting

One record per profile at 0x0448 + 8p; RDCfg writes bytes 1-7
`[R, G, B, mode, 9 - speed, flag, brightness]` with speed 1-8 and brightness
1-3 (0x43be80 sliders), and writes `00 00` to 0x0446 first. Speed byte is 0
for full lighted and off. The mode bytes depend on the model's lighting type
(0x432550) and the effect menu (0x43b6f0):

| Effect (RDCfg index) | Type 0 / 2: mode, flag | Type 3: mode, flag | QindaMouse |
|---|---|---|---|
| Breathing (0) | 2, 1 | 1, 4 | breathing |
| Rainbow (1) | 3, 1 | 1, 8 | cycle |
| Full lighted (2) | 1, 1 | 1, 2 | steady |
| Wave (3) | 5, 1 (type 2 menu) | 2, 0 | wave |
| Go without trace (4) | - | 6, 0 | trail |
| Reactive (5) | - | 7, 0 | reactive |
| Flash (6) | 4, 1 | 1, 0x10 | flash |
| Off (7) | 0, 0 | 0, 0 | off |
| 7-colour breathing (8) | 2, 3 (type 0 menu) | - | spectrum-breathing |

Lighting type 4 (2928, 2931-A V1) keeps one record per effect at 0x448..0x46f
and selects it with a bit mask at 0x0446. The driver supports breathing,
cycle, steady, flash and off there. One lighting state is shared across all
five profiles; conflicting edits are refused. Inactive effect records are
preserved when an exact complete host snapshot is supplied. The established
reader fetches only seven bytes from0x449+8p; it does not establish reads of
selector0x446 or record-header bytes0x448+8i. Type-4 live lighting therefore
reads as custom and edits requiring those unknown bytes are refused. Other
fields on these models remain usable. The2850 has its own branch and remains
outside these specs.

## Macros

Report 04 (1024 bytes including ID): `04 f3 lo hi c8 00 00 00`, followed by
200 slot bytes at 0x0478 + 200 x slot, then padding (RDCfg 0x45a9f0). The last transmitted padding byte lies outside
the builder's cleared stack span and is unspecified. Candidate reports use 0
there, but this is an unverified choice; uploads remain unavailable.
The slot has triples `[type, lo, hi]` until a zero type:

| Type | Fields |
|---|---|
| 84 / 04 | key down / up, HID usage in lo, hi = 0 |
| 81 / 01 | mouse button down / up, mask 1/2/4/8/16 in lo |
| 02 | signed movement X/Y, one signed byte each |
| 06 | delay in 10 ms units, little-endian 16-bit |

The macro editor (0x443700, 0x445e80, 0x446750) checks the list count
against 61 before each insert (0x443722) and against 39 when pauses are
off, so the editor holds at most 62 entries with pauses (the delay-and-key
insertion path at 0x443700 can still reach 63) or 40 without. QindaMouse
enforces the conservative codec limits 62 encoded steps with pauses and 40
entries without; the specs advertise the 62-entry capacity and the encoder
refuses anything beyond what it can reproduce. When no step is a pause, the
writer inserts `06 01 00`
after every fourth step and at the end, including a second pause after an
exact multiple of four. Macro names remain host metadata. Counts of 300
and above use both count bytes (`91 05 2c 01` = slot 5, 300 repeats).
The macro-limit table (0x47806c/0x477e55) gives 7 or 20 slots per model;
the spec records it. No source macro-slot reader is established. QindaMouse keeps existing
bindings but does not invent F2 macro requests; macro bodies are absent from
the returned editable library and partial backup. Unrelated edits leave the
stored slots untouched. The isolated codec also rejects key steps outside
the104-entry conversion table. The writer's clear argument (`0x45a9f0(macro, 1)`) writes a zeroed 200-byte
slot; this is independently reproduced by the native Ghidra p-code fixture.

## Settings and remaining parity gaps

Scroll speed is a profile setting, range 1-20 (factory 1), written for all
five profiles in one 64-byte report 03 at 0x20 (0x458580). Lift-off is a
device setting on2903 3399/3395,2935 3395 and2915:0=3mm,1=2mm,
2=1mm(0x458e20), followed by commit08. Neither field has an established device
reader in the inspected caller/wrappers, so read configs omit them. A scroll
write requires all five values explicitly supplied; a lift-off edit writes
its independently established two-byte field. Other models expose no lift-off.
RDCfg Reset reloads DefaultProfile.prof and writes it like Apply; QindaMouse
stages the same factory records (all of them are source-derived, the type-4
lighting models additionally need a read-back effect snapshot first).

**Pointer speed** is the settings dialog's host-side slider (labels at
0x45fef0, slider loaded from the model struct at 0x460960). It is the
`mousespeed` field of DefaultProfile.prof (factory 10 in all 54 profiles),
and Apply sends nothing to the mouse with it: 0x45f260 calls 0x45bd70, which
applies the byte through `SystemParametersInfoW(SPI_SETMOUSESPEED)` — a
Windows system setting in the1-20 domain. QindaMouse's input service does
not yet apply that host setting, so `setting:pointer-speed` remains a parity
gap. The slider is not offered and injected edits are refused. A vendor
factory value is not reported as the user's current OS pointer speed.

All 35 represented models offer the vendor's full **macro capacity**: the
specs advertise the editor's 62-entry list capacity, and the codec validates
by encoded step count — 62 firmware steps with pauses, 40 entries without
(0x443722 checks the count against 61 before each insert; with pauses
enabled the delay-and-key insertion at 0x443700 can still reach 63 entries,
so 62 encoded steps is QindaMouse's conservative codec limit, and a macro
that exceeds either limit is refused with the vendor's numbers). **Browser
bindings** are the `browser` action kind writing `8e 01 ff 1f..25` (see the
button table): the mouse reports `[id, ff, code]` on the consumer collection
and the host performs the function. `host_action` decodes those reports for
offline analysis, but the input service does not yet connect that consumer
reader to action execution. New browser bindings are therefore not offered;
existing records remain opaque and unchanged. The **Legend/Legend2 side keys 13-16** are bound through records
20-23 and drawn on the `mmo-16-side` shell (a 4x4 round-key grid; the vendor
panel image shows the same layout).

The input service supplies software macros through unique onboard triggers.
Readback limitations and the type-4 complete-snapshot requirement above remain
specific protocol implementation gaps; a populated UI spec is not a claim of
complete device readback or rollback. RDCfg offers no firmware update, so no `firmware-update` gap
is recorded.

## Verification facts

The vendor evidence is exported under
`/mnt/storage/qindamouse-re/evidence/holtek-redragon/` on qinda. Firmware,
update images and updater validation are outside this audit. `static` means
a host listing or config was inspected; `traced` means a host builder ran
under an instruction interpreter with captured output, not on a device.

| Fact | Vendor evidence | Independent check | Status |
|---|---|---|---|
| mixed field requests and replies, payload at8 |0x45aed0 active02/16;0x45af80 lighting02/16;0x45b1f0 polling02/16;0x45b3a0 DPI03/request16/reply64;0x45b960 buttons02/request16/03reply64 | literal vectors and strict field responder | static source/offline |
| actual read call order and F5 brackets |0x45f6d0 and0x4578d0 | session/failure tests | static source/offline |
| partial field backup, no universal memory/macro read | same bounded builders | snapshot key/range assertions; no-read macro preservation | driver behavior |
| F5 session begin/end; F1 category order 04/01/02/08/10 | 0x4578d0, 0x459c90, 0x45f260 | `controls` source captures for both F5 values and commit builder; Apply caller listing | traced builders; static caller |
| model VID/PID/release and button remap | Config.ini; 0x45e2f0, 0x45d280 | static identity parse; executed model button builders | static identity; traced remaps |
| button classes, 16-bit repeat count, sniper and fire records | 0x45d280, 0x4664a0, 0x4860b0 | strict `vectors` fixture (0x45d280 samples); Fire dialog conversion 0x4664a0 and sniper setup 0x4860b0 are static transcriptions, not executed | traced builder samples; static dialog conversion |
| key/combo/fire usage domain (104 outputs of table 0x4b36c0) | 0x430a70, 0x4b36c0, 0x46655a | binding tests over the exported table; boundary tests | static |
| DPI record sizes and supported sensor range samples | 0x4587c0; tables 0x4bb2df/0x4bb1dc; 0x432cb0 | `dpi boundaries` source captures for six sensors (five indices each); static formulas | traced samples |
| poll codes 8/4/2/1 and grouped writes | 0x458350; default profiles | model captures exercise code02 only; other codes statically supported | traced 02; other codes static |
| scroll report 03, 64 bytes, five speeds | 0x458580 | strict `vectors` fixture plus native Ghidra p-code fixture | traced |
| lift-off models/codes; commit 08 | 0x458e20 | captures 2903 3399/3395 values 0/1/2 and negative IMPACT | traced samples; others static |
| lighting types 0/2/3/4, field maps and masks | 0x457a20, 0x459230, 0x432550 | strict `vectors` fixture (0x457a20 type-0/4 samples) and lighting tests; the alternative writer 0x459230 is a static transcription | traced samples; 0x459230 static |
| macro report 04, 1024 bytes, slot 200, padding and clear | 0x45a9f0; macro editor 0x443700/0x445e80/0x446750 | strict `vectors` fixture (0x45a9f0 upload and native clear trace); the editor's list limits and step triples are static transcriptions | traced writer; editor static |
| pointer speed is host-side, factory 10, applied at Apply | 0x45fef0, 0x460960, 0x45bd70, 0x45f260; DefaultProfile.prof `mousespeed` | spec setting defaults and the no-byte plan test | static |
| browser functions are host actions | 0x485ae0, 0x45f940 | host_action tests; host service integration is the input service's | static |
| factory values / complete reset | each model DefaultProfile.prof; 0x457a20, 0x45d280 | model exports; the complete reset transaction is not captured (a provenance note: reset writes the same verified records) | static values |

## Lab cases

`tests/fixtures/holtek-redragon/rdcfg-vectors.json` contains the strict
instruction-interpreter captures and vendor binary SHA256. It is generated
without importing the driver. `tools/rdcfg_trace.py` pins the binary digest
and fails on unknown instructions or dependencies. Explicit stubs cover
model lookup, Qt comparisons/colour access, memcpy, strlen, macro lookup,
HID capture and host-only logging/path/lifetime calls. The latter do not
supply HID bytes; native Ghidra p-code cases provide another implementation
of the interpreter for selected builders. Input setups are in
`lab/cases/holtek-redragon-x86.json` and native p-code cases in
`lab/cases/holtek-redragon.json`. None opens a device or executes native
vendor code. Byte fixtures remain protocol data; vendor code stays out of git.

## Do not send

RDCfg has no firmware update or factory-reset protocol operation. Its
"Reset" reloads DefaultProfile.prof and writes it like Apply. The Venus
reset `f1 00 00` is not used here. Known Holtek ISP USB id 04d9:8022 stays
excluded by `registry.BOOTLOADERS`; no bootloader or update path is examined.

## Models

From `rdcfg_trace.py models` (record = function and index; "N keys a-b" are
single-key side buttons). Spec ids are under `qindamouse/devices/`.

| RDCfg model | PID | bcdDevice | Sensor | Light | Records | Spec |
|---|---|---|---|---|---|---|
| IMPACT | fc4d | any | 3327 | 3 | L0 R1 M2 Fire3 DPI+4 DPI-5, 12 keys 6-17, wheel 22/23 | redragon-m908-impact |
| LEGEND | fc41 | 0100-01ff | 3360 | 3 | L0 R1 M2 Fire3 DPI+4 DPI-5 LED6, 16 keys 8-23, wheel 24/25 | redragon-m990-legend |
| LEGEND2 | fc41 | 0200-02ff | 3389 | 3 | as LEGEND | redragon-legend-2 |
| INVADER | fc4f | 0100-01ff | 3325 | 2 | L0 R1 M2 Fwd3 Back4 Fire5 DPI6 LED7, wheel 10/11 | redragon-m719-invader |
| 2776 3327 | fc4f | 0300-03ff | 3327 | 2 | as INVADER | redragon-2776-3327 |
| M711 | fc30 | 0001-02ff | 3325 | 3 | L0 R1 M2 Fwd3 Back4 DPI+5 DPI-6 LED7, wheel 10/11 | redragon-m711-cobra |
| M711-FPS-1 | fc30 | 0300-05ff | 3360 | 3 | as M711, wheel 22/23 | redragon-m711-cobra-fps |
| M711-FPS-2 | fc30 | 0600-06ff | 3389 | 3 | as M711-FPS-1 | redragon-m711-cobra-fps-2 |
| 2710-H | fc30 | 0700-07ff | 3327 | 3 | as M711-FPS-1 | redragon-2710-h |
| 2710-G | fc62 | 0200-02ff | 3389 | 3 | as M711-FPS-1 | redragon-2710-g |
| M808-RGB | fc5f | 0100-01ff | 3327 | 3 | as M711-FPS-1 | redragon-m808-rgb |
| M998-RGB | fc5f | 0200-02ff | 3389 | 3 | as M711-FPS-1 | redragon-m998-rgb |
| PERDITION | fc40 | 0001-01ff | 3360 | 0 | as IMPACT | redragon-perdition |
| PERDITION3 | fc40 | 0200-02ff | 3327 | 0 | as IMPACT | redragon-perdition-3 |
| 2858 | fc5e | any | 3327 | 3 | L0 R1 M2 Fire3 DPI+4 DPI-5 LED6, 12 keys 7-18, wheel 22/23 | redragon-2858 |
| RANGER | fc49 | 0300-03ff | 3327 | 3 | L0 R1 M2 Fwd3 Back4 Fire5 DPI+6 DPI-7 LED8, wheel 22/23 | redragon-m910-ranger |
| M721-RGB | fc5c | 0200-02ff | 3325 | 3 | as RANGER | redragon-m721-rgb |
| 2819 | fc5c | 0700-07ff | 3327 | 3 | as RANGER | redragon-2819 |
| 2890 | fc65 | 0200-02ff | 3399 | 3 | as RANGER | redragon-2890 |
| M716 | fc3a | any | 3325 | 3 | L0 R1 M2 Fwd3 Back4 DPI+5 DPI-6, wheel 10/11 | redragon-m716 |
| EMPEROR | fc4c | any | 3327 | 2 | as M716 | redragon-emperor |
| 2866 3327 | fc60 | 0200-02ff | 3327 | 2 | as M716 | redragon-2866-3327 |
| 2732 3327 | fc3b | 0300-03ff | 3327 | 2 | as M716 | redragon-2732-3327 |
| M720-RGB | fc5d | any | 3325 | 3 | as M716, Off7, wheel 22/23 | redragon-m720-rgb |
| 2915 | fc75 | 0100-01ff | 3327 | 3 | as M716, wheel 22/23 | redragon-2915 |
| M715 | fc39 | 0100-01ff | 3325 | 3 | L0 R1 M2 Fwd3 Back4 DPI5 LED6 Fire7, wheel 10/11 | redragon-m715 |
| LAVAWOLF | fc3e | any | 3325 | 3 | L0 R1 M2 Fwd3 Back4 DPI5 LED6, wheel 10/11 | redragon-lavawolf |
| TIGER | fc2a | any | 3325 | 0 | L0 R1 M2 DPI4 Fwd6 Back7, wheel 20/21 | redragon-tiger |
| 2903-1 | fc69 | 0100-01ff | 3327 | 2 | L0 R1 M2 Fwd3 Back4 DPI5, wheel 10/11 | redragon-2903-1 |
| 2903 3389 | fc6b | 0200-02ff | 3389 | 3 | as 2903-1, wheel 22/23 | redragon-2903-3389 |
| 2903 3399 | fc6b | 0300-03ff | 3399 | 3 | as 2903 3389 | redragon-2903-3399 |
| 2903 3395 | fc6b | 0500-05ff | 3395 | 3 | as 2903 3389 | redragon-2903-3395 |
| 2935 3395 | fc71 | 0200-02ff | 3395 | 0 | as 2903 3389 | redragon-2935-3395 |
| 2928 | fc6e | 0200-02ff | 3327 | 4 | as 2903-1 | redragon-2928 |
| 2931-A V1 | fc70 | 0100-01ff | 3327 | 4 | as 2903-1 | redragon-2931-a-v1 |
| TITANOBOA2/3/4 | fc42 | 0001-02ff / 0300-03ff / 0400-04ff | 3360 / 3333 / 3389 | 3 | L0 R1 M2 Alt3 Ctrl4 Shift5 Fire6 DPI+7 DPI-8 LED9 | - (three extra keys, no shell) |
| MAMMOTH | fc56 | 0100-01ff | 3327 | 0 | L0 R1 M2 Alt3 Ctrl4 Shift5 Fire6 DPI+7 DPI-8 | - (same) |
| M912-RGB, 2805-P3333 | fc58 | 0200-02ff / 0500-05ff | 3327 / 3333 | 3 | L0 R1 M2 Fire3 Alt4 Ctrl5 Shift6 DPI+7 DPI-8 | - (same) |
| 2805 | fc58 | 0300-03ff | 3335 | 3 | as M912-RGB | - (sensor) |
| SAMSARA2 | fc3f | any | 3327 | 3 | L0 R1 M2 Fire3 Vol+4 Vol-5 DPI+6 DPI-7 Alt8 Ctrl9 Shift10 Fwd11 Back12 | - (layout) |
| INSPIRIT2 | fc3c | 0600-06ff | 3327 | 3 | L0 R1 M2 Fwd3 Back4 DPI+5 DPI-6 Fire7 | - (layout) |
| PHOENIX | fc2f | any | 3325 | 3 | L0 R1 M2 Fwd3 Back4 Fwd5 Back6 DPI+7 DPI-8 LED9 | - (four thumb keys) |
| 2722 3327 | fc39 | 0700-07ff | 3327 | 3 | as M715 plus Profile8; wheel 22/23 | - (layout) |
| 2913-A | fc6d | 0100-01ff | 3327 | 3 | as M716, 8 keys 8-15 | - (8-key panel) |
| 2713 3325 | fc6f | 0100-01ff | 3325 | 2 | L0 R1 M2 Fwd3 Back4 DPI5 LED6 | - (three profiles, four stages) |
| GRIFFIN | fc38 | any | 3212 | 3 | L0 R1 M2 Fwd3 Back4 DPI5 LED7 | - (sensor) |
| M721-PRO | fc5c | 0001-01ff | 3335 | 3 | as RANGER; 2761-F wheel 10/11 | - (sensor) |
| M721-RGB2, 2761-F | fc5c / fc49 | 0600-06ff / 0400-04ff | 3104 | 3 / 2 | as RANGER; 2761-F wheel 10/11 | - (sensor) |
| 2850 | fc61 | any | 3104 | 0 | L0 R1 M2 Fire3 Fwd4 Back5 DPI+6 DPI-7 LED8 | - (sensor, lighting) |
| 2825-A | fc66 | 0100-01ff | 3104 | 0 | (no DefaultProfile.prof) | - |

Display names: RDCfg's own names, with Redragon's retail numbers where the
name is the product (Impact M908, Invader M719, Cobra M711, Legend M990,
Ranger M910, and the M7xx/M8xx/M9xx names RDCfg carries).

## Reproducing

    python3 tools/rdcfg_trace.py models app/RDCfg.exe "app/REDRAGON Gaming Mouse" \
        "userappdata/REDRAGON Gaming Mouse/Config.ini" > models.json
    python3 tools/rdcfg_trace.py sensors app/RDCfg.exe > sensors.json

## Independent review corrections

The first Astra review found eleven critical/major issues. Ordinary lighting
restore now starts at byte 1, writable button records are explicit model
sets (including undrawn Legend records), macro backup indices are validated
before I/O, macro delays truncate in 10 ms units like 0x443700 (positive
pauses below 10 ms are refused because they cannot round-trip), and DPI edits
require all five records with explicit enabled flags. Polling, active-profile
and lift-off builders write zero companion bytes; restore rejects nonzero
companions. Source captures now include session, commit, active-profile and
sensor range samples, while missing full transactions remain gaps.

The unsupported universal reader and raw-image assumptions have been removed.
The current reader and partial field snapshots are described above. Factory
staging uses source-derived values; type-4 lighting still requires its complete
known effect snapshot. The native macro-clear trace proves 0x45a9f0's clear branch, and reset
from a synthetic configuration with macros no longer fails during encoding.
Browser code0x24 returns Ctrl+F rather than a consumer Search key; the
input-service consumer reader supplies that host integration.

The first review is preserved as `docs/verification/holtek-redragon-astra-first.json`.
No hardware confirmation or full family parity is claimed.

The second review found a fresh type-4 cache that invented inactive effect
records; such plans now require a complete effect snapshot. Single-key
choices and encoders use the 104 actual outputs from RDCfg 0x430a70's table,
and unsupported existing records stay raw. The normal macro dialog permits
1–255 repeats (0x4820b0), independently of the 16-bit builder. The count 300
fixture is a seeded wire-format extension, not a normal Windows UI input.
`macro-clear-slot-2-nonzero-stack-tail` poisons the uninitialized final
transmitted byte with 0xa5 and captures that unchanged value, so the earlier
zero-stack trace no longer implies that every padding byte is defined.

The third review (`docs/verification/holtek-redragon-astra.json`) left two
critical findings, both fixed with regressions: Combo bindings no longer
write a modifier usage into the ordinary-key byte — RDCfg 0x45d280 folds it
into the mask (Ctrl+Shift is `8f 03 00 00`, and the folded record decodes to
an editable action) — and Fire keyboard targets are restricted to the same
104-entry conversion domain as single keys (0x46655a stores 0x430a70's
output; usage 0x66 is refused). Its minor findings are answered above and in
the spec data: the macro editor's capacity is described from its own checks
(61/39 pre-insertion, the possible 63-entry tail) with QindaMouse's 62-step
codec limit stated as such; the PMW3327 table now shows the 12400 + 200
transition at index 93; the provenance rows split traced builder samples
from static transcriptions; and macro decoding keeps key steps outside the
conversion table raw instead of offering an unencodable macro. The
`write_verification` audit itself was redone under the corrected policy —
pending holds only unresolved protocol problems, and with every write layout
source-derived and offline-tested none remain. The source-established mixed
read pass now removes `read_verification`; backup-before-write saves an honest
partial field snapshot and does not claim an implemented complete rollback.

## Field reader continuation — 2026-10-17

`docs/verification/redragon-field-read-resolution.json` records exact request
forms, source identity, source defects and tests. The first five fields read
by the vendor caller are active profile, ordinary lighting, polling and DPI
(the fifth call is host-side setup). Per-button requests use the separate
`0x45b960` builder and only the model's explicit writable record set. No
record holes, macro range, raw-memory sweep, scroll or lift-off read is sent.

`backup()` returns format `rdcfg-fields-v1`, a map of actual address/payload
replies plus the partial decoded config and an explicit unread-field list.
`restore_supported` is false. Invalid/short replies and invalid active
selectors raise errors; failed full reads still close their F5 session.
`status()` uses active-profile count1 and the complete ID03/count32 DPI field,
not a guessed one-byte current-stage read.
