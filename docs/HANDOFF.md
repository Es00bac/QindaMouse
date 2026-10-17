# Completed integration — 2026-10-17

The family and input-service continuations are combined on
`finish/integration-20261017`, pushed to `qinda:~/git/QindaMouse.git`.
The tested runtime snapshot is `fad8004bded5dc5eb9d4000b89887abe599d3b21`.
Later commits contain the package recipe, documentation and validation evidence.
Main remains at `724f7d1`; QindaVenusPro is unchanged.

The Portage candidate is `app-misc/qindamouse-0.1.0_p20261017-r1`, on
QindaGentoo's `finish/qindamouse-package-20261017` branch. It pins that exact
runtime snapshot. Its install phase stages an image only; no package has been
merged into the running system and the input service has not been started.

[Completion evidence](verification/completion-20261017.md) records the final
offline suite, GUI sweep and package checks. The former unfinished handoff is
preserved as a [historical checkpoint](verification/handoff-checkpoint-20261017.md).
The website under `status-report-20261017/` is also a historical snapshot.

## Implemented and corrected

- Integrated the emulation lab, all family branches and the input service.
  Fixed shared action/schema conflicts and scoped configuration/operation
  checks to the features actually being changed. Support labels never impose
  a hardware-confirmation opt-in.
- Corrected input-service acquisition/release races, nested macro timing,
  configuration validation and Qt argument handling.
- Finished source-backed Logitech and ASUS transport/codec repairs, Corsair
  USB-string/descriptor transport selection, CompX field reads, Holtek
  standalone configuration, Sinowealth macro allocation and the Redragon
  mixed-ID field reader. Preserved Venus Pro's established writes.
- Added Naga Pro wired polling read/write with descriptor, reply and checksum
  validation. Other Razer operations retain their actual codec/model gaps.
- Made Redragon field backups explicitly partial and non-restorable. Removed
  advertised browser bindings and OS pointer-speed settings whose host
  dispatch was not implemented. These paths now refuse unsupported edits.

## Current limits

[DEVICES.md](DEVICES.md) reports 127 audited models: one at full Windows parity
and 126 with named gaps. Integration completion does not mean universal vendor
parity. Firmware updates remain excluded by design.

Specific unresolved operations include CompX receiver lighting, Holtek full
button/macro Apply, unknown Logitech codecs/defaults and LS2 pairing, Corsair
hardware-profile/host-trigger serialization, and Razer operations beyond the
implemented wired Naga polling path. Redragon has no source read for macro
bodies, scroll/LOD, the last two polling values or type-4 lighting headers;
incomplete grouped edits and partial/raw restore are refused. ASUS Spatha's
ambiguous five-minute sleep choice remains unavailable.

These are implementation or encoding gaps. Physical-device tests, native
execution of every path and another model review are not prerequisites for
using the implemented configuration paths or integrating this branch.

Vendor source exports remain outside git at
`qinda:/mnt/storage/qindamouse-re/evidence/`. Per-family completion reports
link exact functions, tables, fixture comparisons and remaining limitations.
The continuation used three Sol workers and one Luna documentation worker,
with no Astra work and no worker fan-out.
