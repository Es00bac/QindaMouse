# ASUS ROG Astra review response

The first review inspected pre-proof-gate commit e044a9c and reported seven
critical, twelve major, five minor and two note findings. Its JSON and Markdown
are preserved outside Git in the qinda evidence directory as
`review-r1.json`/`review-r1.md`. The review itself independently checked the host
DLLs; it confirmed static agreement, not managed reference execution.

| Findings | Resolution |
|---|---|
| Pugio reset DPI; TUF M5 cycle RGB; Pugio II comet speed | Corrected 800/200 DPI, black RGB, and per-model comet speed. Added complete literal packet comparisons. |
| Ordinary presets substituted for reset operands | Exact `LoadDefault -> SetEffct` packets are recorded separately for seven models, including reset-only speed/direction/colour values. |
| Spatha profile-six factory palette | Kept the UI cycle palette separate; copied all six host resource profiles into a static, SHA256-attributed fixture and compared each byte. Corrected both wired/wireless spec palettes. |
| Calibration selected stale profile | Fresh register 0x19 read before the operation; successful profile switches update cached state. Tested application and external profile changes. |
| Overlapping Spatha macros | Cache and validate physical addresses across all assigned and opaque preserved macros. Reject differing aliases before a write plan; identical aliases are written once. |
| Missing independent execution | Shared proof gate and all 14 spec annotations refuse writes even after opt-in. No managed host-function traces are claimed. |
| Circular every-model checks | Marked spec-derived simulator tests as round trips. Added literal per-model slot/code comparisons, reset packets and complete resource excerpts. These remain static comparisons. |
| Pugio II unsupported DPI bindings/random comet | Removed choices and encoders; retained Windows gaps. DPI preset editing stays available in offline plans. |
| Gladius II Wireless default-only wave/comet | Removed general modes. Reads preserve them as custom, and exact known reset packets remain a separate path; arbitrary custom edits are refused. |
| Spatha macro usage32; ff toggle behavior | Writer rejects usage32; undecodable32/b2 or ff records remain opaque. Once/count up to255 are consistent; toggle/hold are not offered. |
| Spatha chord domain | At most three inputs total, including modifiers. Removed modifier usages from chord key slots and added refusal checks. |
| Grouped effect transitions | Darkening preamble also precedes grouped-to-grouped ordinary edits; reset packets follow their separate LoadDefault path. |
| Profile switch timing | 50 ms acknowledgement, 50 ms before C4 07, 50 ms afterward, tested in transport sequence. |
| Feature API lengths and descriptor assumptions | Status requests use observed 33-byte host API length. Nine-byte command normalization, control-helper 0x805 padding, actual report IDs, Linux framing/selectors and omitted initialization writes are explicitly unresolved. All hardware writes remain blocked. |
| Documentation and retry claims | Corrected LOD level8 exception, unknown DB byte3, PNK format exception, hidden pairing controls. Added bounded busy/retry checks. Reads resend only on explicitly identified wireless nodes. |

No device was opened. Vendor binaries were read statically; none were executed.
No updater, bootloader or device image was used for these corrections.
