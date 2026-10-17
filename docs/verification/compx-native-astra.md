> Historical review snapshot. Current source-audit resolutions and availability
> are documented in `../protocols/compx.md` and `compx-controller-resolution.json`.
> Missing hardware/native replay alone is not a protocol restriction.

# compx native record cases: second-model review
Reviewer: gpt-6-astra (Codex, read-only), 2026-10-17.
All three partial encoder observations match their case digests, static derivations and Qt codec outputs. No critical or major findings; two notes below. Hardware parity remains unestablished. Inspection and Python checks were read-only; no devices or vendor executables were run.
## Findings
- **note** lab/cases/compx.json:23,134,211: All three synthetic entry stacks violate normal Win64 entry alignment.
  - evidence: RSP=0x20008000 is zero modulo 16; ordinary function entry after CALL is eight modulo 16. The inspected paths do not depend on aligned stack accesses, so this does not change the confirmed observation bytes, but the caller state is not fully ABI-faithful.
  - fix: Use an entry RSP eight modulo 16, move the return sentinel accordingly, and regenerate the case digests and fixture helper addresses.
- **note** qindamouse/drivers/compx.py:394 and :419: The Qt encoder accepts control-character names that its decoder rejects.
  - evidence: In-memory calls successfully encoded names containing newline, NUL and DEL, but decode_macro returned None for each resulting image. Printable ASCII names and the three reference examples pass; this is an acceptance/round-trip inconsistency outside the documented printable subset.
  - fix: Reject nonempty, non-printable Qt names during encoding, consistently with the decoder and documented support.
## Confirmed
- The permitted HIDUsb.dll SHA256 is abbc0a8175fe91471ae6e082abacd69137ac725f22079104478e6ff0b7a9e6e1. All three fixtures match their canonical source-plus-case digests, semantic inputs, observation addresses and lengths.
- For 0x180007720, RCX points to the caller's vector header, RDX to payload RAM, R8 supplies address and R9 supplies length. The fifth argument at entry RSP+0x28 and the declared global at 0x18002851d are zero. The preallocated queue has room for the 20-byte record and takes the branch that avoids allocation. The observation starts three bytes into that record.
- The shortcut queue observation is 0807000180080281050041050087000068; the macro-tail queue observation is 080700032803000089000000000000008f. Their payload lengths are eight and three respectively, while each observed frame remains 17 bytes. Both have empty reports arrays: neither is a HID sink capture.
- MacroKeyToBuffer receives RCX=0x10000000 and RDX=0x10001000. The 592-byte input has name length at offset 0, name storage at 1–30, count at 31 and eight-byte events beginning at 32. Its two events match the declared state/type/value fields and little-endian 32-bit zero delays. The 43-byte output is 024142 followed by 28 ff bytes, then 028104000000410400000089.
- The macro case supplies 384 ff bytes before encoding; MacroKeyToBuffer does not create that padding. The related ProtocolDataUpdate static export corroborates memset(...,0xff,0x180) before macro construction. This is static provenance for caller initialization, not execution of that caller.
- The final-frame and checksum static exports match the permitted DLL's instruction bytes. The memcpy thunk resolves to VCRUNTIME140.dll memcpy; its declared argument and return semantics fit the observed calls. The cookie check follows queue construction and does not supply packet bytes. The runner explicitly zeroes register storage before applying case overrides.
- Static branch-path counts match 131 instructions/134 dispatches for each queue case and 144/145 for the macro case. The paths stay within the declared builder/checksum intervals plus the named helper stubs. These counts were reconstructed without rerunning Ghidra or executing vendor code.
- In-memory checks reproduce the comparison in tests/test_driver_compx.py from usage-5 shortcut input and the AB usage-4 down/up macro with zero delays. All four Delux/Pulsar specs select the Qt branch and name_length=30. Empty and 1-, 29- and 30-byte printable ASCII names round-trip; 31-byte names are refused. Non-ASCII encoding is refused and non-ASCII raw names remain opaque.
- The four Qt specs retain pending read/write metadata. Read, backup, status and execution gates refused access even with experimental opt-in, without touching the rejecting test transport. The reviewed documentation correctly labels encoder/queue records. Supplied addresses, payloads and lengths do not independently prove caller selection, shortcut construction, macro slot addressing, upload order, readback, Pulsar vendor equivalence or hardware parity. The single native macro case also does not establish general name/event bounds or local-code-page support.

Both notes were corrected after review: entry RSP now has the normal Win64
eight-modulo-sixteen alignment and all three fixtures were regenerated;
nonempty control-character Qt macro names are rejected. Captured bytes are
unchanged and family/provenance checks pass.
