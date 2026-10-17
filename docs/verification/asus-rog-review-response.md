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


## Source-based completion (2026-10-17)

The current user policy supersedes the hardware/native-trace gates described
in the historical responses above. Exact vendor CIL/native source, tables
and independent offline references suffice. All 14 transport freezes and
all-feature pending lists were removed. Specific unsupported encodings stay
refused: Spatha five-minute sleep, unsupported macro usages/modes and
conflicting macro aliases; rog64 unsupported DPI/effect forms and hidden
pairing controls. Host profile labels/macros/application profiles remain
explicit parity gaps. No hardware-confirmation opt-in is required after the
shared integration policy is applied.

The source audit found and repaired actual collection/wrapper defects:

| Source fact | Result |
|---|---|
| InterruptTransfer.GetHidHandle 0x10001260 compares VID/PID and HidP usage/page, then copies the first output-cap ReportID at 0x1000147b-0147f | Removed inherited interface-2 filters. Select separate 64-byte output/input IDs from the runtime descriptor, with malformed and ambiguous layouts refused; do not hardcode ID zero. Unnumbered Linux input keeps its body; numbered input is checked and stripped. |
| SPATHALib.HIDFunction.ListForHidDevice 0x257fc selects mi_01&col03 | Preserve interface 1; remove the unproved usage 08/4b filter. Validate descriptor feature IDs 0x0c/0x10. |
| HIDSetFeature 0x1fcc4/1fd54 passes nine bytes; bare SetFeature 0x1fc64 passes 0x805 despite short caller arrays | Keep the defined nine-byte DB/DE/DF form. Preserve bare control operands and zero-pad to the descriptor's actual feature size; do not manufacture bytes beyond the managed array or infer wire length from unsafe API arguments. |
| GetFeature 0x20208 raw IL 0037-0053 initializes the requested ID, calls HidD_GetFeature and returns the API buffer verbatim | Keep B0 at status byte zero exactly as HIDSetFeature tests it. No speculative report-ID removal is applied. Folded pseudo code is not reliable for side-effect ordering; raw IL was checked. |
| Lib.WriteData 0x26814 starts with LoadProfileNum, writes the selected profile's changed bytes and invokes ENSPATHASetting | Refresh active register before writes; select/apply each edited profile and restore the desired active profile. Backup restoration uses the same wrapper. Previously inactive-profile writes applied whichever profile was active. |
| LoadDataProgress 0x25f3c supplies address-based DB reads and a C4 14 session pair, alongside host-policy initialization and DPI clamping | Keep the read primitive/session pair while preserving existing settings; an observational load performs no DE initialization/clamping writes. This is an explicit policy difference from Armoury's application setup, not an unresolved transport codec. |

`/mnt/storage/qindamouse-re/evidence/asus-rog/completion-static/get-hid-handle.asm.txt` exports every connected normal/error
block from 0x10001260 through 0x100014d4. It includes source binary SHA256
`e2e091692a3123256cfce4c77eb3523a8277986b27f1b9afb6b7dfff1cf48fda`;
the text artifact SHA256 is
`3c6e031f8eac4393df0177b6bd705f7b450868eed91134697413e928ffbf92b6`.
All vendor trees were read-only.

No model-wide transport fact is left waiting for a hardware test or native
execution. Runtime descriptor retrieval/format errors refuse that collection
before opening; this is ordinary framing validation, not a support label or
confirmation requirement. Bare control padding is bounded descriptor-based
policy; undefined native wrapper bytes are not claimed as reproduced vendor
output.

Validation: `python3 -m unittest tests.test_driver_asus_rog tests.test_core
 tests.test_hidraw -q` passed 82 tests (47 ASUS, 27 core/registry, eight HID
metadata tests; 0.942 s). Added literal typed/unnumbered descriptor and padding
checks, byte-zero B0 status checks, selector checks, and a simulator that
rejects profile writes/commits unless that profile is selected, including an
external profile change and backup restoration. Existing static factory,
macro-alias, retry, lighting, calibration and preservation regressions pass.
`git diff --check` passed. No UI code changed; the integration task runs the
combined UI sweep. No mouse/event/uinput device was opened, no vendor code
was executed, no package was installed and no model review/worker launched.
