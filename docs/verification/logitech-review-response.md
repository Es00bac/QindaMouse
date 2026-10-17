# Logitech Astra review response

The first review inspected commit 583fdaa and reported ten critical, seven
major, five minor and three note findings. The original JSON/Markdown are
preserved in the external evidence bundle as `review-r1.json`/`.md`.

| Findings | Resolution |
|---|---|
| Wireless polling clobbers wired byte | Edits update only the selected connection byte. Independent 03/02 ->06/02 regression. |
| DPI compaction moves shift/LOD/default indexes | Retain physical slots, including disabled entries, and their LOD bytes. Require an enabled target for DPI-shift bindings. Test disables stage 0 while shift/default remain at stage 2. |
| Colour edit normalizes period/waveform | Patch only edited fields in raw active/passive records. Literal 5000 ms/waveform 2 test preserves them during a colour-only edit. |
| X PLUS wave scope/flags | Exported host capability table establishes ZONE_ALL; wave writes both active/passive clusters and flags 3. Ordinary effects use flags 0. |
| Direct DPI misses fourth parameter | Retained trailing 00, giving a 20-byte long request; full literal comparison. |
| G600 166/142 Hz rates | Explicit eight-entry integer rate table; every code round trips. |
| Adjacent DPI ranges | Preserve shared endpoint; published 0064/e001/03e8/e064/7d00 example yields both ranges. |
| LS2 uses LS1 pairing | Pair/unpair require explicit LS1 model-table metadata. Both SUPERLIGHT generations and X PLUS have LS2-pending metadata and no pairing operation. |
| Restore uses list position | Preserve existing target sector; choose matching ROM sector or vendor fallback 1. Test directory [3,1] with distinct ROM data. Refuse unproved ROM-backed target mappings. |
| G600 uses profile 1 defaults everywhere | Store source-derived three-byte defaults per profile/layer from the preserved LGS manifest. Profile 2 NUM1 and profile 3 DPI-up regressions. Missing profile 3 G-shift defaults refuse a Default edit. |
| Tuning setter retries | All state-changing tuning calls disable timeout retransmission, including enter/exit; tested lost acknowledgements. |
| Rate index mistaken for capability | Read x8061 connection and actual-rate bitmaps, intersect them with model limits before planning. Unread/missing/excluded bits refuse writes. |
| Circular expected bytes | Simulator CRC uses stdlib binascii independently of driver CRC. Added literal CRC tail, complete direct-DPI/active-profile frames, report periods and source-cited record comparisons. Simulator sectors remain synthetic, not host traces. |
| Missing default-depot files | Exact cited files are absent from current source/evidence trees. Removed uncheckable HID++ factory fields and their source claims; static factory staging is unavailable. G600 manifest defaults remain; ROM restoration is a distinct pending-proof path. |
| Missing battery-curve files | Removed uncheckable model curves/source claims. Voltage-only models report raw millivolts/charging, not a substituted percentage; conversion remains a parity gap. Native percentage features are unaffected. |
| Borrowed PRO Wireless slot map | PRO Wireless right-side/DPI mappings and inherited G502 X/X PLUS binding maps stay opaque and edits are refused until model-specific evidence exists. |
| G600 onboard-mode audit omission | Added setting:onboard-mode as an explicit unsupported Windows gap. |
| Documentation and source annotations | Corrected pairing register writes, G-shift/light availability, proof-lock wording and wired PID table citations. Unknown receiver/WPID selectors remain explicitly unverified. |
| Semantic no-op writes | Compare serialized sectors before scheduling; a Default resolving to existing bytes produces no write. |
| Breathing passive colour semantics | Mode selection keeps RGB/intensity 50; colour editing halves passive RGB while retaining other raw operands. |
| Public voltage approximation | Documented interpolation from 12 anchors as approximate, not exact/vendor-model equivalence. |
| Traces cover records only | Four qualifying native fixtures continue to prove only their four-byte records. Every complete write/operation path remains proof-locked after opt-in. |
| Truncated native exports | Added complete exact .pdata function exports for 0x18006c3d0/0x1801220f0 and full 0x141dfb2f0 event-decoder export, with SHA256 provenance. |

No hardware was opened or vendor code executed. Host data and function listings
were read statically; all updater/device-image paths remained excluded.


## Checkpoint after second review

Work stopped at the user's request to conserve the remaining weekly budget.
The second Astra review inspected 514550e and returned 22 confirmed statements,
19 findings, including 13 critical/major. The complete result is committed as
logitech-astra.json/.md and copied to the evidence directory as review-r2.
It is an unresolved review, not approval of this branch.

The current checkpoint freezes all hardware communication for all 13 models,
including node open, receiver probing, reads/status and driver-owned channels.
The receiver registry guard also runs before opening a collection. This
prevents the incomplete codecs below from producing real traffic. Demos and
offline plans remain usable. The existing independent fixtures still prove
four exact four-byte records only.

Outstanding review work:

1. Prevent ROM-backed edits from allocating an occupied user sector; retain
   original user targets when damaged records display a ROM fallback.
2. Remove the implicit host-to-onboard switch during an unrelated edit.
3. Enforce the locked shifted row when its base button is G-shift.
4. Preserve enabled flags during ROM restoration (enable only the first row
   when none are enabled, as the vendor directory writer does).
5. Keep page-zero consumer records opaque; fix the handcrafted Volume Up sample.
6. Refuse or establish effect period support and quantum; 10596 ms is a
   QindaMouse percentage calculation and is not vendor reference evidence.
7. Retain sensor DPI capabilities/ranges and constrain edits; extended X/Y/LOD
   support cannot be inferred from profile storage format.
8. Retain feature-type flags and exclude hidden/engineering features.
9. Refuse per-button Default when model defaults lack provenance.
10. Resolve G600 manifest 500 Hz versus native onboard reset 1000 Hz context.
11. Add the distinct host DPI calibration/tuning gap for applicable models.
12. Disable mutating Busy retries until the no-side-effect assumption is proved.
13. Correct pairing-timeout attribution, incomplete function exports, static
    coverage/source annotations, reply-header wording and error-code attribution.

R2's spy-mapping issue was already corrected by e5c6a62 after the reviewed
snapshot; the regression excludes every unverified physical binding.

## Second-review remediation

All 13 critical/major findings of the second review were addressed on this
branch; the preliminary `review-r2-codec-wip.patch` was reviewed, partly
adopted and partly replaced (its disposition is noted per finding). The
minor documentation findings were fixed alongside.

| Finding | Resolution |
|---|---|
| ROM-backed edit can overwrite an occupied sector | Adopted the patch's CRC-fallback fix (the damaged user sector stays the slot's writable target) but replaced the blanket refusal with a guarded allocation: an edit to a ROM-backed profile takes the lowest user sector no directory entry and no other edit claims, the directory is rewritten through the vendor's own write path, and the plan refuses when no such sector exists. The absence of an exported vendor allocation rule is documented as policy, provenance, not pending. |
| Ordinary edit silently switches to onboard mode | Adopted: the implicit `setOnboardMode` is gone; mode changes only through the `onboard-mode` setting or the host-mode hooks, as OMM's write path does. |
| Shifted row of a G-shift button can be overwritten | Adopted with a final-state validation: while a button's base record is G-shift its shifted row must hold the same record; plans that break the lock are rejected (OMM OnAssignmentChanged IL_0191-01e7). |
| ROM restoration enables every profile | Adopted exactly: each entry keeps its enabled state and the first is enabled only when none is (ProfileDirectory.Write IL_0062-0073). |
| Page-zero records decoded as consumer actions | Adopted: only page 0x0C decodes; the fabricated test record became the vendor-backed `80030ce9` and a separate test keeps `800300e9` raw. |
| Lighting periods without capability/quantum | Replaced the patch's blanket refusal with the vendor path: x8070 getZoneEffectInfo / x8071 getInfo are read, period writes require the 16-bit-period capability bit and snap onto the reported `effectPeriod` grid (Table 7), and unread effects keep their stored periods. |
| DPI/LOD writes unconstrained by the sensor | Replaced the blanket refusal with capability reads: x2202 fn 1 flags, per-direction fn 2 ranges and the LOD gate of OMM's `get_SupportsAdvancedDPI`; X values must lie in the advertised ranges, asymmetric Y and LOD edits need their capability bits, and 0x2201-only mice fall back to X checking. |
| Feature-type restrictions discarded | Adopted with the doc's bit values: hidden (0x40) and engineering (0x20) features are absent from every configuration path; obsolete (0x80) stays usable. |
| Spy decoding used unverified mappings | Already fixed by e5c6a62 before the remediation; regression retained. |
| Per-button Default bypassed default verification | Adopted: Default on a decoded binding is refused while a model's factory defaults are pending; only a preserved raw record is restored. |
| G600 factory polling 500 vs 1000 | Resolved by context: the factory record follows the mouse's own restore-defaults (offset 10 cleared → 1000 Hz); the manifest's 500 Hz is LGS's host-side initialization value. Spec and tests updated. |
| Missing DPI calibration/tuning gap | Added `dpi-calibration` to the windows audit of G502 X PLUS and PRO X SUPERLIGHT 2 with the G HUB `dpiCalibrationLimits` provenance and the 0x2202 fn 8-10 citations. |
| Busy retry guarantee too strong | Adopted: mutating requests are never resent (neither after Busy nor timeout); reads keep their retries. The document labels the retry rule as QindaMouse policy. |
| Pairing timeout attribution; incomplete exports; coverage table; source annotations; reply-header/error wording | Fixed in the document and specs: 25 s is policy with the G HUB timeout-0 opener cited; the static coverage table moves G502 X / X PLUS buttons to remaining gaps; G600's absent-depot claim and the 4099/4093 "unverified" labels were corrected against the G HUB tables; the reply repeats bytes 1-3 with the report id free to differ, and error 5 carries both wordings. The two truncated evidence exports are re-exportable from the preserved binaries; noted for the evidence bundle. |

Under the corrected verification policy, `write_verification.pending` now
names only genuinely unresolved encodings per model (onboard macro records
everywhere; the opaque G502 X / X PLUS binding maps and their extra effects;
the decomposition effect; the DPI indicator; the five unknown battery curves;
the G600 onboard/host switch). Everything else decoded from vendor sources
and covered by offline reference tests is verified; the missing hardware
traces remain provenance in the protocol document, and the transport freeze
stays as explicit checkpoint policy. A third Astra review of these changes
has not been run yet.

Validation of the transport checkpoint: 49 targeted Logitech/registry tests
pass in 0.247 s. The previous full 104-test run at 514550e passed in 108.188 s;
that predates this checkpoint. No new full UI sweep or Astra review was
launched after the budget instruction. No hardware was opened or vendor
binary executed natively.
