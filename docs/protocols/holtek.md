# Holtek Venus MMO host configuration protocol

Family `holtek` covers the wired UtechSmart Venus MMO (`04d9:fc55`). The
current spec is `decoded`; vendor source analysis and offline checks establish
configuration without hardware confirmation, native execution or extra review.
Historical interface-2 reads and the former `read-verified` label have older
hardware provenance; their capture is outside the current artifact set.

## Source identity

The vendor utility 1.3.4 lives on qinda under
`/mnt/storage/qindamouse-vendor-extra/utechsmart-venus-mmo/unpacked/`.
`app/hid.exe` SHA256 is
`7fae6f5b6f7f18fa95444a3b531f15de4750e77b44a87c204696af50463de88d`,
preferred image base `0x400000`. `ldcfg.exe` supplies the UI and macro recorder;
`userdocs/UtechSmart Venus Gaming Mouse/RSProfile1-5.pfd` supply Windows defaults.
Listings are under `/mnt/storage/qindamouse-re/evidence/holtek/` on qinda.
The locale `0409/strings/general.ini` has Korean labels; its locale name alone
does not establish English lighting names. No updater or firmware is involved.

## Reports and reads

Feature headers are `[id,command,address_lo,address_hi,count,0,0,0]`.
F2 reads return data at offset 8; F3 writes carry data there. Short reports are
ID 2 and 16 bytes; long reports ID 3 and 64 bytes, including the report ID.
The inspected builders add no checksum.

The reader uses the source-established shapes: active profile at `0x2c`
(ID 2/count 1, `0x40eef0`), seven LED bytes at `0x449+8p` (`0x40f5c0`), polling
at `0x32`/count 5 and `0x38`/count 3 (`0x40f990`), ID 3/count `0x20` DPI blocks
at `B+2` (`0x40f800`), and four-byte button records at `B+0x42+4i`
(`0x40efb0`). UI indices 18/19 map to hardware 22/23; hardware 19 is not read.
Five profile bases are `0x40,0x100,0x1b0,0x260,0x310` (`0x47e5bc`). Invalid
active profile/stage or unknown DPI encoding raises a read error.

`0x412830` traverses twenty macro slots, each at `0x478+200m`, with four
ID-3/count-50 reads (`0x411f00`). Only slots 0–14 have established binding
allocation (`0x412850`); extra slots are read but not exposed as bindable.
Offline tests include a populated slot and literal first/last read requests.

The reader brackets a full read in F5 00/F5 01, sleeping 100 ms after each
(`0x410420`, caller `0x413830`). No raw-image sweep is established; backup
returns no raw image. Wheel lines have an established writer but no vendor
read path, so they display the host-profile default rather than issuing an
invented read. Pointer speed, double-click speed and acceleration are host
Windows settings and likewise display defaults until implemented.

## Available setting writes

The standalone message wrappers, established by bounded static disassembly of
`hid.exe 0x410830..0x4109c0`, operate without F5 sessions or reconnect/reset:

| Edit | Exact vendor sequence |
|---|---|
| Polling (`0x410830` → `0x410230(...,1)`) | all five `[code,0]` pairs, F3/count 6 at `0x32` then count 4 at `0x38`; F1 02 08 |
| Active profile (`0x410860` → `0x410140(...,1)`) | F3/count 2 `[profile,0]` at `0x2c`; F1 02 01 |
| DPI stage (`0x410890` → `0x40fb00(stage,1)`) | selected physical stage across all five profiles, five-byte `[enabled,raw,range,0,0]` at `B+4+6s`; F1 02 02 |
| Active DPI (`0x4108c0` → `0x40fc60(...,1)`) | all five `[stage,0]` records at `B+2`; F1 02 02 then F1 02 10 |
| Wheel lines (`0x410920` → `0x410070`) | ID 3/F3/count 10 at `0x20`, five `[lines,0]` pairs; no F1 |
| Lighting (`0x410940` → `0x40fe30`) | clear two bytes at `0x446`; all five RGB/mode/count-6 records at `0x449+8p` and count-1 brightness at `0x44f+8p`; F1 02 04 |

The wrappers reload a host profile (`0x40eeb0`) before sending; this is host
memory/file work, not another device request. Plans preserve the other four
profiles, refuse unknown whole-block encodings and validate before I/O.
Two native profile-3 fixtures also confirm `0x410140` with/without commit.
Other sequence tests are static transcriptions and synthetic transport checks.

## Encodings and specific limitations

DPI UI indices 1–106 follow `ldcfg.exe 0x4176ae`: 200–6200 by 100,
6400–12400 by 200, 12600–16200 by 300, then 16400. Raw-table bytes at
`hid.exe 0x47e4c8` and range selection at `0x40fb00` encode index 106 as
`7c/04`; `81/04` is invalid. The encoder refuses values outside this ladder
rather than silently snapping them. UI metadata still uses a 100-DPI grid.

Established lighting names are breathing `(2,1)`, steady `(1,1)`, off `(0,0)`.
Other pairs remain custom because their spectrum/wave meanings lack a label
source. Brightness raw 0/1/2/3 displays 0/33/67/100 percent. BreathState raw
8/5/2 displays slow/medium/fast (`ldcfg 0x40e030/0x40f2e0`); raw 0 is another
vendor choice with unresolved semantics. Flash uses separate FlashState data;
its speed is not replaced with BreathState. Custom/flash writes are refused.

Button table `0x47d470` and builder `0x412f10` establish disabled, mouse,
keyboard/left-modifier, media/browser, DPI/profile/polling/lighting-cycle,
repeat and macro binding records. Unknown/noncanonical records remain opaque.
The `RSProfile` defaults assign side 1–10 to usages 1e–27, side11 to 57 and
side12 to 56; historical keypad defaults differ. Vendor default fire
`99 81 03 00` has no represented zero-interval action; historical `92 03 01 00`
also stays opaque. Hardware record19 has no matching configuration writer.
Complete button Apply additionally clears/reallocates macro state and commits
several categories (`0x413430`); this transaction is not implemented. Button
edits are refused without blocking the established setting wrappers above.

Macro slot codecs use key `84/04`, mouse `81/01` (masks 1/2/4) and delay `06`
with little-endian 10-ms units (`ldcfg 0x424a30/0x428790`). Sub-10-ms delays
produce no record; the recorder caps elapsed milliseconds at 65535 before
division. The candidate's 63-record limit is conservative: the vendor recorder
can cross that boundary when appending a delay plus key, while serialization
uses 189-byte blocks. A padded 200-byte slot does not establish upload framing.
`hid.exe 0x412b50` clears 1024 bytes starting one byte before the transmitted
report, leaving its final byte uninitialized/aliasing filename storage.
Complete macro upload, raw restore and full vendor reset remain refused for
these concrete unresolved transactions. Missing hardware is not the reason.

`parity.gaps()` records those unavailable operations, host pointer settings,
mail/microphone functions and unimplemented lighting semantics. Historical
Astra JSON files in `docs/verification/` retain their original findings;
this document and `small-families-resolution.json` record current resolutions.
