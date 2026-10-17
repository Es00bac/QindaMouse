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
