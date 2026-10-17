# Verifying protocols without the mice

The vendor's configuration utilities and drivers are the reference for the
computer/device transaction. Physical-device tests and owning the hardware
are never prerequisites for verifying, enabling or integrating a protocol.
Use their model tables, disassembly/decompilation, captured output and offline
emulation to establish exact behavior independently of QindaMouse's own code.
Check report IDs, lengths, checksums, field domains, ordering, timing, replies,
model variants and preservation of unchanged bytes. A native execution trace
of every path is not mandatory when source analysis and focused offline
comparisons establish that behavior.

## Oracles

1. **The vendor software's own output (host side).** The vendor's
   configuration tool is what the mouse expects to talk to, so its bytes
   are the reference:
   - tables and constants in the vendor files (model tables, default
     profiles, manifests);
   - the decompiled code that builds each report (REA/Ghidra), cited by file
     and address;
   - **emulated execution** of the function that builds a report, in
     Ghidra's p-code emulator (`lab/`): the function runs on emulated memory
     with no operating system, network or device behind it, is given the
     inputs (say, DPI 800 for stage 2), and the buffer it hands to the HID
     write call is captured. The result is a *reference trace*: inputs, and
     the exact reports the vendor software sends for them.
2. **Source and fixture review.** Check the driver, protocol document and tests
   against the exact exported vendor functions and tables, including model
   branches and error paths. Fix concrete defects or answer them with cited
   evidence. Use the user's selected model: no subagents, external reviewers
   or model switching without a fresh, direct request. Existing archived
   reviews remain useful evidence, not a mandatory model-worker workflow.
3. **The Linux path.** Enumeration, report-descriptor matching, hidraw
   ioctls and the udev rule are tested against the report descriptors taken
   from existing captures or the vendor's host device files (`tests/test_hidraw.py`,
   `tests/test_udev.py`). A virtual HID device for end-to-end runs belongs
   in a throwaway virtual machine, never on a desktop session.

## What each family keeps

- **A fact table** in its protocol document: one row per fact (report id,
  length, command, field, encoding, checksum, sequence, timing), with the
  host vendor evidence (file and address), the test that covers it, and
  its status: `static` (read from decompiled code), `traced` (reproduced by
  an emulated host reference trace), `reviewed` (confirmed by the second
  model). Record `firmware evidence: out of scope` where older tables have
  that column; never inspect an update image to populate it.
- **Evidence exports** for the review: the REA/Ghidra listings of every
  cited function, tables and excerpts, as text under
  `/mnt/storage/qindamouse-re/evidence/<family>/` on qinda. Evidence stays
  out of git; it is vendor material.
- **Reference fixtures** in `tests/fixtures/<family>/`: the inputs and the
  report bytes or clearly identified encoded records of each reference
  trace (protocol messages, not vendor code). A family test must load the
  fixture and compare the corresponding plan or encoder bytes to establish
  driver agreement. `tests.test_reference_trace` validates lab provenance;
  it does not establish driver-plan coverage by itself. Record-only cases
  do not establish HID framing or transport sequences.
- **Lab cases** in `lab/cases/<family>.json`: which binary, function and
  inputs produce each host reference trace, so the lab can regenerate it.
  `lab/README.md` documents the native p-code runner, execution boundaries,
  helper stubs and SHA256 provenance. Cases for other instruction sets or
  managed languages remain pending until a suitable emulator exists.

## Support levels

Support labels describe provenance; they do not control write permission.
`decoded` and `read-verified` devices may use their implemented vendor-derived
configuration paths without a hardware opt-in. A `verified` designation can
be supported by exact vendor behavior and offline comparisons; a physical
test is optional corroboration. Do not relabel a static comparison as a
native trace or a self-consistency test as independent evidence.

An audited spec may record a concrete unresolved protocol defect in its data:
`"write_verification": {"pending": ["buttons", "dpi"], "reason": "..."}`.
The pending items must appear in the spec's `windows` list and the reason
must name the actual protocol problem. Prefer refusing only the affected
operation or encoding; a model-wide block is appropriate only for a defect
in the shared transaction path. Missing hardware tests, native trace coverage
or an additional model review are not defects and must not create this gate.
Record incomplete native coverage as `driver.verification_notes` or in the
fact table. Static source analysis can establish framing, ordering and save
behavior that record-only traces do not cover. Keep exact limits and reject
unknown encodings rather than guessing them.

An audited spec records missing host proof in its driver data:
`"write_verification": {"pending": ["buttons", "dpi"], "reason": "..."}`.
The pending items must appear in the spec's `windows` list and the reason
must explain the missing evidence. `parity.gaps()` includes those items even
when a codec exists. While any item is pending, `WriteGate` refuses all
hardware writes, operations and restores for that model; experimental
hardware opt-in cannot bypass this prerequisite. The Device page explains
the block. Reading, staging, inspecting plans and the in-memory demo remain
available. Clear an item only when its complete write path has the required
independent proof; a trace of one record does not prove the surrounding
transport, save sequence or other features. Specs without this metadata
retain their prior behavior until their family is audited.

## Firmware updates

QindaMouse does not update firmware, and the update paths are not part of
this work: update images, update modes, bootloaders and the updaters' image
checks are not examined. A model whose vendor software offers updates lists
`firmware-update` in `windows`, and it stays a gap ("not supported by
QindaMouse"); owners update with the vendor's own tool. Protocol documents
keep their "do not send" notes, and `registry.BOOTLOADERS` keeps every
known bootloader id unmatched.
