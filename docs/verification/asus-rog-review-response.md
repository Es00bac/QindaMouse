# ASUS ROG Astra review response

The first review inspected pre-proof-gate commit e044a9c and reported seven
critical, twelve major, five minor and two note findings. Its JSON and Markdown
are preserved outside Git in the qinda evidence directory as
`review-r1.json`/`review-r1.md`. The review itself independently checked the host
DLLs; it confirmed static agreement, not managed reference execution.

| Findings | Resolution |
|---|---|
| Pugio reset DPI; TUF M5 cycle RGB; Pugio II comet speed | Corrected 800/200 DPI, black RGB, and per-model comet speed. Added complete literal packet comparisons. |
| Ordinary presets substituted for reset operands | Superseded by r2: use each exposed Default/Save callchain. Six invoke LoadDefaultUI -> SetEffect; Pugio alone invokes its helper directly. |
| Spatha profile-six factory palette | Kept the UI cycle palette separate; copied all six host resource profiles into a static, SHA256-attributed fixture and compared each byte. Corrected both wired/wireless spec palettes. |
| Calibration selected stale profile | Fresh register 0x19 read before the operation; successful profile switches update cached state. Tested application and external profile changes. |
| Overlapping Spatha macros | Cache and validate physical addresses across all assigned and opaque preserved macros. Reject differing aliases before a write plan; identical aliases are written once. |
| Missing independent execution | Shared proof gate and all 14 spec annotations refuse writes even after opt-in. No managed host-function traces are claimed. |
| Circular every-model checks | Marked spec-derived simulator tests as round trips. Added literal per-model slot/code comparisons, reset packets and complete resource excerpts. These remain static comparisons. |
| Pugio II unsupported DPI bindings/random comet | Removed choices and encoders; retained Windows gaps. DPI preset editing stays available in offline plans. |
| Gladius II Wireless unavailable wave/comet | Removed general modes. R2 corrected its actual UI defaults to cycle/breathing/reactive; unrecognized old effects stay custom. |
| Spatha macro usage32; ff toggle behavior | Writer rejects usage32; undecodable32/b2 or ff records remain opaque. Once/count up to255 are consistent; toggle/hold are not offered. |
| Spatha chord domain | At most three inputs total, including modifiers. Removed modifier usages from chord key slots and added refusal checks. |
| Grouped effect transitions | Darkening preamble also precedes grouped-to-grouped ordinary edits; the exposed UI reset also has that preamble; only Pugio uses direct LoadDefault. |
| Profile switch timing | 50 ms acknowledgement, 50 ms before C4 07, 50 ms afterward, tested in transport sequence. |
| Feature API lengths and descriptor assumptions | Ordinary status requests use observed 33-byte host API length; power uses 9 bytes/50 ms. Nine-byte command normalization, control-helper 0x805 padding, actual report IDs, Linux framing/selectors and omitted initialization writes are explicitly unresolved. All hardware traffic, including node open and reads, is now blocked until complete framing/sequence proof. |
| Documentation and retry claims | Corrected LOD level8 exception, unknown DB byte3, PNK format exception, hidden pairing controls. Added bounded busy/retry checks. Retries use explicit model PID/interval data; all live reads are frozen. |

No device was opened. Vendor binaries were read statically; none were executed.
No updater, bootloader or device image was used for these corrections.

## Second review

R2 reviewed 14486c9 and found four critical and four major issues, plus citation
and evidence notes. Reports are preserved as review-r2.json/.md outside Git.

| Finding | Resolution |
|---|---|
| Wrong exposed reset path | Follow Default/Save -> LoadDefaultUI -> SetEffect for Gladius II, Origin, COD, PNK, Wireless and Pugio II; correct colours/modes/speeds and include darkening. Pugio direct helper remains separate. |
| Pugio II low comet speed | Separate comet 0/7/5 from wave 9/7/5, preserving the duplicated Fast test in source. |
| Spatha five-minute sleep | Refuse the inconsistent choice and record setting:sleep-5m; source writes 02, not an invented 05. |
| Spatha record tails | Patch branch-specific fields into the previous record; literal nonzero-tail transitions verify retained bytes. |
| Carry retry omitted | Explicit PID18b4/500 ms policy, plus model-specific wireless policies and a fake-clock test. |
| Unknown ID/framing and incomplete Spatha sequences | Freeze node open, direct reads/commands/sessions and execution for every real spec. Synthetic tests explicitly clear both gates. No emulator response is treated as proof. |
| Spatha power status exception | Preserve 9-byte GetFeature and 50 ms wait; ordinary status remains 33/30 in offline fixtures. |
| Copied RVAs/legacy citations | Correct addresses per exported binary, remove device-image/INI claims from source lists, mark omitted-model notes outside audit. |
| Version encoding | Document host Encoding.Default and label 0195 a synthetic ASCII example. |
| TUF M5 reset anomaly | Ordinary 01e6 evidence cites key table/SaveChanged, not the anomalous reset helper. |

Complete managed host traces remain absent. All 14 specs retain pending write
features and a transport freeze; these corrections do not make hardware
communication available. No hardware was opened and no vendor binary was
executed natively.
