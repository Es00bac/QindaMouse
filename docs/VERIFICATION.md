# Verifying protocols without the mice

No mouse is on the desk while a protocol is decoded, so every protocol fact
is checked against sources that are independent of QindaMouse's own code
before the app offers to write it. A fact the driver relies on needs at
least two of the oracles below to agree, and every byte QindaMouse sends
must be reproduced by an oracle that is not the driver.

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
2. **The mouse's firmware (device side).** Where the vendor ships the
   mouse's firmware in its update package, the firmware's report handlers
   show what the mouse accepts, stores and answers. Statically: the handler
   decompilation, cited by address. Dynamically, in `lab/`: the handler runs
   in the emulator on the bytes the driver plans, and the test checks that
   the firmware accepts them, stores the intended values and answers what
   the driver expects to read back.
3. **A second model's review.** GPT 6 Astra (through the Codex CLI,
   read-only) independently checks each family's protocol document, driver
   and tests against the exported evidence and the vendor files
   (`lab/astra_review.py`). Every critical or major finding is fixed, or
   answered with evidence in the protocol document, and the review is run
   again until none remain. The final review is kept in
   `docs/verification/<family>-astra.md`.
4. **The Linux path.** Enumeration, report-descriptor matching, hidraw
   ioctls and the udev rule are tested against the report descriptors taken
   from the firmware or the vendor's device files (`tests/test_hidraw.py`,
   `tests/test_udev.py`). A virtual HID device for end-to-end runs belongs
   in a throwaway virtual machine, never on a desktop session.

## What each family keeps

- **A fact table** in its protocol document: one row per fact (report id,
  length, command, field, encoding, checksum, sequence, timing), with the
  vendor evidence (file and address), the firmware evidence (file and
  address, or "no firmware in the package"), the test that covers it, and
  its status: `static` (read from decompiled code), `traced` (reproduced by
  an emulated reference trace), `firmware` (accepted by the emulated
  firmware), `reviewed` (confirmed by the second model).
- **Evidence exports** for the review: the REA/Ghidra listings of every
  cited function, tables and excerpts, as text under
  `/mnt/storage/qindamouse-re/evidence/<family>/` on qinda. Evidence stays
  out of git; it is vendor material.
- **Reference fixtures** in `tests/fixtures/<family>/`: the inputs and the
  report bytes of each reference trace (protocol messages, not vendor
  code). Driver tests compare `plan()` with them byte for byte.
- **Lab cases** in `lab/cases/<family>.json`: which binary, function and
  inputs produce each reference trace, and which firmware image and handler
  check each write, so the lab can regenerate everything.

## Support levels

A spec stays `decoded` until an owner confirms it on hardware, whatever the
lab says. The lab decides what the app may offer at all: a feature whose
writes are not reproduced by a reference trace (or, where no vendor code
builds them, accepted by the firmware) is listed as a gap, not offered.

## Firmware updates

Firmware updates follow the vendor's own update path and nothing else:

- the image comes from the vendor's official update package, which the
  owner supplies; QindaMouse does not redistribute images;
- the image is checked exactly as the vendor's updater checks it (model,
  version, size, checksum or signature fields), and an image the updater
  would refuse is refused;
- the whole update sequence (entering update mode, every transfer,
  verification, restart) must match the vendor updater's reference trace
  for that image byte for byte, and its device side must be understood well
  enough to document recovery when an update is interrupted;
- it needs its own opt-in, separate from experimental writes, with the
  vendor's conditions (cable, battery level) enforced;
- QindaMouse never sends anything to a bootloader that the vendor's updater
  would not send, and never touches devices other than the one being
  updated.
