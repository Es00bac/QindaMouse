# Holtek Venus MMO host configuration protocol

Family `holtek`, UtechSmart Venus MMO wired, `04d9:fc55`. Interface2 and
the old `read-verified` label had historical hardware provenance; the original USB
capture is not among the current independent review artifacts.

## Sources

Host configuration utility1.3.4 is under
`/mnt/storage/qindamouse-vendor-extra/utechsmart-venus-mmo/unpacked/` on qinda.
`app/hid.exe` SHA256:
`7fae6f5b6f7f18fa95444a3b531f15de4750e77b44a87c204696af50463de88d`.
Addresses use preferred image base0x400000. `ldcfg.exe` is the separate UI;
`userdocs/UtechSmart Venus Gaming Mouse/RSProfile1-5.pfd` contain Windows
reset defaults. The reviewed `app/images/0409/strings/general.ini` contains
Korean labels despite its locale-directory name; it is not a lighting-label
source. Exported function listings live in
`/mnt/storage/qindamouse-re/evidence/holtek/`. No updater, update image,
bootloader or firmware analysis belongs to this work.

## Availability

Historical captures and static record encoders are retained, and live reads
stay available: reads follow the host reader's established request shapes
(active profile at 0x2c, the DPI block as report 3/count 0x20 at base+2, the
button records the host traversal requests — hardware record 19 is never
requested — the polling bytes, LED records and macro slots). The second
independent review's unproved sweep (contiguous 8-byte F2 requests over the
whole image, a short ID-2 status read and the record-19 request) was removed
rather than kept as an unestablished transaction; with no vendor raw-image
reader and no restore transaction, `backup()` returns no image. The revised
spec is decoded. **Complete Apply,
macro upload, raw restore and Windows reset are unavailable.** `plan()`
refuses a changed configuration; `execute()` refuses a nonempty transaction.
There is no blanket gate for missing hardware tests or native traces. The
missing transaction code must be implemented from the vendor utility; clearing
metadata alone does not implement it. These specific implementation gaps,
rather than hardware ownership, explain the remaining unavailable operations.

The inherited old-app sequence used F1 category masks, reset/reconnection and
delays that have not been established by the host utility. In particular its
DPI mask04 disagreed with the standalone builder's02; its lighting mask08
disagreed with wrapper0x410940's04. That transaction has been removed, rather
than treating the old implementation as an oracle. Vendor Apply0x413430 and
each setting wrapper need complete bounded reference traces before their
transaction code can be implemented. The isolated profile payload/commit
traces do not establish a complete session or reset behavior.

## Reports and fields

Host readers/builders use feature reports with header
`[id, command, address_lo, address_hi, count, 0, 0, 0]`. F2 requests read data
at response offset8; F3 records carry data there. Short reports are id2,
16bytes, up to8data bytes; long reads are id3,64bytes. These lengths include
the report id. No checksum is established on these host records.

| Field | Host evidence | Independent check/status |
|---|---|---|
| Active profile at0x2c, `[profile,0]`, optional F1 02 01 | hid.exe0x40eef0/0x410140 | Two native profile3 fixtures, with/without commit; traced for that input only |
| Five profile bases40/100/1b0/260/310 | hid.exe0x47e5bc | Static field/address assertions; independent reader framing proof pending |
| Current DPI stage atB+2, two bytes | 0x40f800/0x40fc60 | Literal stage-change record; static |
| Five DPI stages atB+4+6s | 0x40f800/0x40fb00 | Reader fixture and five-byte record vectors; static |
| Button record atB+42+4i | 0x40efb0/0x412f10 | Literal record vectors; static |
| UI wheel indices18/19 map to hardware22/23 | 0x40efb0/0x412f10 | Literal addresses; static |
| Polling codes at32+2p | 0x40f990/0x410230 | Synthetic read fixture; complete read/write transaction proof pending |
| RGB/mode at449+8p, brightness at44f+8p | 0x40fe30/0x40f5c0 | Literal lighting records and mode-change regression; static |
| F5 00/F5 01 and100ms sleep | 0x410420 | Static wrapper; full transactions pending |
| Macro slots478+200m, m0..14 | 0x412b50/0x411f00 | Slot payload/reader fixture; static |
| Full Apply/reset/restore | 0x413430 and legacy comparison | Unavailable; no complete independent trace |

Only0x2c is used for active profile reads. An out-of-range value is an error;
there is no guessed fallback through0x3d or clamping to the last profile.

## Button records and defaults

hid.exe0x47d470 is the function table;0x412f10 builds records and0x40efb0
reads them. Static four-byte vectors cover disabled, mouse, keyboard with
left modifiers, media, DPI/profile functions, scrolling, polling step,
lighting cycle, repeated press and macro modes. Unknown/noncanonical records
read as `default` and remain in the driver's raw cache; they are never
replayed by a write builder. Hardware record19 remains readable, with
rebinding explicitly unsupported: vendor Apply's UI18/19 remap to22/23,
so the reviewed configuration writer does not write hardware19.

Windows reset files assign side1..10 to usages1e..27, side11 to57, side12
to56. The older hardware capture has keypad bindings59..62 and56/57 instead.
The spec's defaults now describe the Windows side keys; the read fixture
keeps the historical values distinct. The vendor reset fire branch emits
`99 81 03 00`. QindaMouse has no supported zero-interval fire action, so that
button's default stays opaque and full Windows reset is unavailable. It is
not replaced with a10ms approximation. The old captured fire record
`92 03 01 00` also remains opaque.

## DPI, lighting and macro codecs

ldcfg.exe0x4176ae maps indices1..106 to the DPI ladder:200..6200 in100s,
6400..12400 in200s,12600..16200 in300s, then16400. hid.exe0x40fb00 uses its
raw table, and0x40f800 reads raw/range pairs. RSProfile index106 produces
raw7c/range04, not81/04. The latter decodes past the supported ladder and is
a read error. Unknown flags and invalid active stages likewise produce
errors rather than estimated values. Changed DPI records use the vendor's
five-byte `[enabled,raw,range,0,0]` payload; untouched records are not written.

Known semantic mappings are breathing(2,1), steady(1,1) and off(0,0). The other raw pairs are preserved as custom; the cited host evidence does not establish the spectrum/wave labels. Brightness steps0/1/2/3 map to0/33/67/100percent.
BreathState speed8/5/2 maps to slow/medium/fast, shown as0/50/100percent
(ldcfg0x40e030/0x40f2e0). A steady-to-breathing change re-encodes speed even
if the displayed percentage is unchanged. Unknown modes/speeds/brightness
read as custom and have no write builder. Flash has its own FlashState path
(hid0x40fe30, configuration load0x40b840); its speed has not been audited and
its write builder is refused. The common BreathState table is not applied
to flash.

The candidate accepts at most63 three-byte macro records, including delays; this conservative subset is not an unconditional vendor capacity limit
(ldcfg0x424a30/0x428790). Keys use84/04, mouse buttons81/01, and delay06 with
a16bit little-endian count in10ms units. Positive delays below10ms round to
zero and add no delay record. The candidate refuses delays above65535ms;
it does not invent larger or split-delay records. The vendor recorder clamps
elapsed milliseconds to65535 before division by10. A200byte slot is padded
with zeros; this does **not** prove the complete1024byte upload report.

In hid.exe0x412b50 the1024byte clear starts one byte before the transmitted
report id. The final transmitted byte lies outside that clear and can alias
filename storage. Full upload equivalence therefore remains unresolved;
QindaMouse neither copies incidental stack data nor emits a guessed complete
report. Only the200byte slot codec is retained.

## Windows gaps and review

The audit names buttons/actions, onboard macros, DPI, polling, lighting,
five profiles, reset and software macros. Browser, mail and microphone host
functions are distinct gaps. General Windows pointer settings and complete
macro/count limits remain unimplemented. All configuration writes remain
pending independent full-transaction proof, even where a static codec exists.

The first Astra review and its resolutions are kept in `docs/verification/`.
Expected bytes now come from identified static host facts or the two native
fixtures; legacy implementation comparisons are not described as independent
protocol proof. These offline tests make no new hardware verification claim.

The DPI metadata uses a 100-DPI UI grid. The supported ladder is nonuniform; the isolated encoder refuses values outside `DPI_VALUES` rather than snapping them. BreathState raw0 is a fourth vendor choice not represented by the three-speed subset. Fifteen bindable macro slots do not establish the vendor reader traversal limit. These remain explicit gaps; writes stay unavailable while Apply is not implemented.
