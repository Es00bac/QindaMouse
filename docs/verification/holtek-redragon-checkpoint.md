# Redragon checkpoint — 2026-10-17 (resumed and closed)

The r3 resumption is complete. Both critical findings are fixed with
regressions: Combo modifier usages fold into the record mask exactly as
RDCfg 0x45d280 builds them (`8f 03 00 00` for Ctrl+Shift, decoded back to an
editable action), and Fire keyboard targets are restricted to the 104-entry
conversion domain of 0x430a70/0x4b36c0 (0x66 and other out-of-table usages
are refused, in the driver and in every spec's `fire.usage` choices).

The remaining Windows-parity items are implemented: `action:browser` (a
binding kind writing `8e 01 ff 1f..25`, decoded by `host_action` for the
input service), `setting:pointer-speed` (the host-side `mousespeed` of
DefaultProfile.prof, default 10; RDCfg applies it with
SystemParametersInfo at Apply, so the driver plans no bytes for it),
`setting:macro-capacity` (specs advertise the editor's 62-entry capacity and
the codec validates by encoded step count), and the Legend/Legend2 side keys
13-16 (records 20-23, drawn on the new `mmo-16-side` shell). Only
`software-macros` remains a gap, credited project-wide by the input-service
branch.

`write_verification.pending` was re-audited under the corrected policy —
pending holds only unresolved protocol problems — and is now empty for all
35 models: every write layout is source-derived and offline-tested. The
unproven mixed read pass keeps `read_verification`, so read, status, backup
and restore stay refused and the session's backup-before-write prerequisite
still blocks real-hardware writes. The r3 minor findings are answered in
`docs/protocols/holtek-redragon.md` (macro capacity wording, PMW3327's
12400 + 200 step, provenance rows split by execution, macro decode guard).

Validation: the full offscreen suite (core, hidraw, udev, art, UI, the
Redragon driver module) passes; no real device access occurred; the
canonical r3 review stays in `docs/verification/holtek-redragon-astra.json`.
