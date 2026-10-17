# Holtek Venus MMO host configuration protocol

Family `holtek`, UtechSmart Venus MMO wired, `04d9:fc55`, interface 2.
This is the candidate Windows-parity driver on `parity-small-holtek`.
The device remains read-verified; the new writes have no hardware report.

## Sources and scope

The source is UtechSmart's Windows configuration utility 1.3.4:
`/mnt/storage/qindamouse-vendor-extra/utechsmart-venus-mmo/unpacked/` on qinda.
`app/hid.exe` SHA256 is
`7fae6f5b6f7f18fa95444a3b531f15de4750e77b44a87c204696af50463de88d`.
Addresses below use its preferred image base, `0x400000`; addresses in
`ldcfg.exe` name the separate configuration UI. Vendor defaults come from
`userdocs/UtechSmart Venus Gaming Mouse/RSProfile1-5.pfd`; English labels
come from `app/images/0409/strings/general.ini`.

Exported host-function listings are kept outside git under
`/mnt/storage/qindamouse-re/evidence/holtek/`. Protocol fixtures contain
messages and their provenance, never vendor code. No update image,
bootloader, updater check, or firmware execution is part of this work.

## Reports and memory

There is no checksum. Requests are feature reports; their eight-byte
header is `[report_id, command, address_lo, address_hi, count, 0, 0, 0]`.
`F2` reads return data at offset 8; `F3` writes carry it there. Short reports
are ID 2, 16 bytes, with at most eight data bytes. Long reads use ID 3,
64 bytes, with at most 56 data bytes. Macro uploads use ID 4, 1024 bytes,
with a 200-byte slot payload and zero padding. These lengths include the ID.

| Address | Contents | Host evidence |
|---|---|---|
| `0x2c` | Active profile, zero based; writer sends `[profile, 0]` | `hid.exe 0x40eef0`, `0x410140` |
| `0x32 + 2p` | Profile polling code, with a spare byte | `0x40f990`, `0x410230` |
| `B[p] + 2` | Current DPI stage, zero based, and a spare byte | `0x40f800`, `0x40fc60` |
| `B[p] + 4 + 6s` | DPI stage: enabled, raw DPI, range, three spare bytes | `0x40f800`, `0x40fb00` |
| `B[p] + 0x42 + 4i` | Four-byte button record | `0x40efb0`, `0x412f10` |
| `0x446` | Two zero bytes sent before a lighting update | `0x40fe30` |
| `0x449 + 8p` | R, G, B, mode1, level, mode2, brightness | `0x40f5c0`, `0x40fe30` |
| `0x478 + 200m` | Macro slot `m`, 0 through 14 | `0x411f00`, `0x412b50` |

`B = [0x40, 0x100, 0x1b0, 0x260, 0x310]`, the five 32-bit values at
`hid.exe 0x47e5bc`. The vendor UI's wheel entries 18/19 map to hardware
record indices 22/23; the other UI indices are unchanged (`0x40efb0`,
`0x412f10`). The captured legacy profile-switch button remains index 19.

## Button records

`hid.exe 0x47d470` is the UI-function/record table; `0x412f10` builds the
record and `0x40efb0` reads it.

| Bytes | Meaning |
|---|---|
| `00 00 00 00` | Disabled |
| `81..85 00 00 00` | Left, right, middle, back, forward |
| `88/89/8a 00 00 00` | DPI cycle/down/up |
| `8b/8c 00 00 00` | Wheel up/down |
| `8d/94/95 00 00 00` | Profile cycle/up/down |
| `8e 01 usage_lo usage_hi` | Media action; table contains CD/B7/B6/B5/E9/EA/E2 |
| `8f mods usage 00`, `90 00 usage 00` | Key with left modifiers, or plain key |
| `91 slot count_lo count_hi` | Macro; slot flag 80 means held, 40 means toggle |
| `97/98 00 00 00` | Polling up/down |
| `99 target count interval` | Repeated press; interval is in 10 ms units |
| `9b 04 00 00` | Cycle lighting |

Repeat targets are `81` left, `82` right, `84` middle, or a key usage.
Toggle macros store count `ffff`; the current candidate limits other play
counts to 255 pending a complete UI-limit audit. The captured factory fire
record `92 03 01 00` is absent from the vendor table. It and host-function
records such as `8e 01 ff nn` read as Factory default and retain their raw
bytes; unchanged records are not rewritten. A new repeat binding uses the
vendor's `99` format and does not reinterpret the captured `92` record.

## DPI, lighting, macros

The five DPI slots are independently enabled. `ldcfg.exe 0x4176ae` displays
slider indices 1..106 as 200..6200 in 100s, 6400..12400 in 200s,
12600..16200 in 300s, then 16400. `hid.exe 0x47e4c8` contains the 61 raw
values; `0x40fb00` selects raw/range from the index. Its `0x40f800` reader
has a special range-4/raw-5c case. Values outside the ladder snap to its
nearest entry. Invalid range flags remain unknown. Enabling a stage without
changing its DPI preserves the raw value, range and spare bytes. Moving the
active stage does not rewrite the other stage records.

Lighting mode pairs are breathing `(2,1)`, steady `(1,1)`, spectrum `(2,3)`,
wave `(3,1)`, flash `(4,1)`, off `(0,0)` (`hid.exe 0x40fe30`). UI brightness
steps 0/1/2/3 are represented as 0/33/67/100 percent; speed levels
8/5/2 as slow/medium/fast, represented as 0/50/100 percent (`ldcfg.exe
0x40e030`, `0x40f2e0`). These are UI mappings, not measured light output or
animation rates. Unknown modes and unedited raw brightness/speed bytes are
preserved.

Macros have at most 63 three-byte records, delays included (`ldcfg.exe
0x424a30`, `0x428790`): key down/up `[84/04, usage, 00]`, mouse down/up
`[81/01, mask, 00]`, delay `[06, units_lo, units_hi]`, in 10 ms units.
Example A down, 50 ms, A up: `84 04 00 06 05 00 04 04 00`.
`hid.exe 0x412b50` uploads the complete padded slot; `0x411f00` reads it in
four 50-byte pieces. Names live on the host, not in the slot. Backup covers
the complete settings and slot range `0x0000..0x102f`.

## Verification status and outstanding work

`F5 00`/`F5 01` bracket sessions and each is followed by 100 ms in
`hid.exe 0x410420`. The candidate still inherits the legacy application's
F1 transaction and reconnect/reset sequence. This sequence has **not** been
reproduced as a complete vendor trace. In particular, the vendor's DPI
writer `0x40fb00` uses optional commit `02 f1 02 02`, whereas the legacy
driver calls `02 f1 02 04` its DPI commit. The vendor's complete Apply at
`0x413430` emits several commit masks in sequence. Their category semantics
and the need for the legacy reset must be resolved before writes are enabled.
No partial record trace proves this transaction sequence.

| Fact/path | Vendor evidence | Independent check | Status |
|---|---|---|---|
| Active-profile payload and optional commit | `hid.exe 0x410140` | `lab/cases/holtek.json`, two SHA-bound Ghidra fixtures; `PlanTests.test_active_profile_uses_vendor_address_and_commit` | traced for profile 3 |
| Report sizes/address header | Readers/writers cited above | Literal vectors in `tests/test_driver_holtek.py` | static |
| Button encodings/indices | `0x47d470`, `0x412f10`, `0x40efb0` | `RecordTests.test_vendor_action_vectors`, legacy capture-backed cases | static |
| DPI table and stage records | `0x47e4c8`, `0x40fb00`, `0x40f800` | `PlanTests.test_dpi_uses_vendor_stage_records`, preservation regressions | static |
| Lighting fields | `0x40fe30`, `0x40f5c0`; UI functions above | `PlanTests.test_lighting` | static |
| Macro slot/event formats | `0x412b50`, `0x411f00`; UI functions above | `MacroTests` | static |
| Full write/restore transactions | Legacy code versus `0x413430` | Complete vendor trace still required | pending; unavailable for writes |
| Defaults | `RSProfile1-5.pfd`, captured button table | Read/default fixtures | static plus historical hardware reads |

The Windows audit includes buttons and binding kinds, macros, DPI, polling,
lighting, five profiles, reset and software macros. Host-side browser/mail
and microphone functions remain unavailable. General Windows pointer options
and the full macro/play-count audit remain incomplete. The write-proof gate
keeps all configuration writes unavailable while the transaction and alternate
builder paths are pending; experimental opt-in does not clear this requirement.
Reads, demo inspection and pure plans remain available. No claim of full
Windows parity or hardware write verification is made.
